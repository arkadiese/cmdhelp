"""Knowledge base: loading, tldr expansion, history ranking, man-page flag parsing.

Python 3.6+ compatible, stdlib only.
"""
import gzip
import io
import json
import os
import pkgutil
import re
import subprocess
import tempfile
import threading
from collections import Counter

MODES = ("min", "normal", "verbose")
CACHE_DIR = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "cmdhelp")
MAN_CACHE_FILE = "man_flags.v2.json"
PARSER_VERSION = 5          # bump when parse_man_text changes: invalidates every cached entry
MAN_TIMEOUT = 4
PREFIX_CMDS = {"sudo", "doas", "time", "nohup", "nice", "ionice", "watch", "env", "exec", "command", "builtin", "xargs", "timeout", "strace", "chroot"}


def _short(text, n=4):
    w = re.sub(r"[`.,:;()]", "", text).split()
    return " ".join(w[:n]).lower()


def _load_raw():
    data = pkgutil.get_data("cmdhelp", "data/kb.json.gz")
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as fh:
        return json.loads(fh.read().decode("utf-8"))


class KB(object):
    def __init__(self):
        raw = _load_raw()
        self.rank = raw["rank"]
        self.rank_pos = {n: i for i, n in enumerate(self.rank)}
        self.categories = raw["categories"]
        self._raw = raw["cmds"]
        self._expanded = {}          # name -> entry without man flags
        self._merged = {}            # name -> (flags list id, merged entry)
        self._man_lock = threading.RLock()
        self._man_disk = None        # lazily loaded disk cache {"v":..,"cmds":{name:{path,mtime,flags}}}
        self._man_valid = {}         # name -> flags, validated against the man page during this process
        self._man_longopts = {}      # name -> frozenset of every --option the local man page mentions
        self._man_subs = {}          # name -> {sub: {alias, desc, usage}} from the local man page
        self._man_pending = set()
        self.history = Counter()
        self._load_history()
        self.names = sorted(self._raw)

    # ---------- entries ----------
    def has(self, name):
        return name in self._raw

    def get(self, name, man="sync"):
        """Return the entry for a command.

        man="sync"   parse/validate the man page now if needed (CLI explain / cheat sheet)
        man="cached" use man flags only if already known; never blocks (TUI, while typing)
        man="none"   curated + tldr data only
        """
        if name not in self._raw:
            return None
        if name not in self._expanded:
            e = self._raw[name]
            if e.get("t"):
                e = self._expand_tldr(name, e)
            self._expanded[name] = e
        base = self._expanded[name]
        if man == "none" or not re.match(r"^[\w.+-]+$", name):
            return base
        flags = self.man_flags(name) if man == "sync" else self.cached_man_flags(name)
        subs = self.man_subs(name)
        if not flags and not subs:
            return base
        hit = self._merged.get(name)
        if hit and hit[0] is flags and hit[1] is subs:
            return hit[2]
        merged = merge_man_flags(base, flags or [], subs)
        self._merged[name] = (flags, subs, merged)
        return merged

    def man_subs(self, name):
        """Subcommands from the local man page (only once man data was loaded for `name`)."""
        with self._man_lock:
            if name in self._man_subs:
                return self._man_subs[name]
            rec = (self._man_disk or {}).get("cmds", {}).get(name) if self._man_disk is not None else None
            if rec is None and self._man_disk is None:
                rec = self._load_disk()["cmds"].get(name)
            subs = (rec or {}).get("subs") or None
            if subs is not None:
                self._man_subs[name] = subs
            return subs

    def _expand_tldr(self, name, e):
        desc = e.get("d") or [name]
        d0 = desc[0]
        flags, combos = {}, []
        for ex_desc, ex_cmd, ex_flags in e.get("x", []):
            for alts in ex_flags:
                names = alts.split("|")
                if names[0] not in flags:
                    takes = any(re.search(re.escape(n) + r"""(\s+["']?<|=<)""", ex_cmd) for n in names)
                    flags[names[0]] = {"names": names, "arg": "VALUE" if takes else None, "min": _short(ex_desc, 3),
                                       "normal": "Used for: %s." % ex_desc,
                                       "verbose": "Used for: %s. Example: %s" % (ex_desc, ex_cmd)}
            combos.append({"cmd": ex_cmd, "min": _short(ex_desc), "normal": ex_desc + ".", "verbose": ex_desc + ".", "tags": []})
        verbose = " ".join(desc) + ((" More: " + e["u"]) if e.get("u") else "")
        return {"summary": {"min": _short(d0), "normal": d0, "verbose": verbose},
                "flags": list(flags.values()), "combos": combos, "pitfalls": [], "oldstyle": False,
                "subcommands": e.get("s", {}), "see": e.get("se", []), "source": "tldr", "url": e.get("u"),
                "keys": [{"keys": k, "min": _short(d), "normal": d + "."} for d, k in e.get("k", [])],
                "category": e.get("category")}

    def summary(self, name, mode):
        e = self._raw.get(name)
        if e is None:
            return ""
        if e.get("t"):
            d = (e.get("d") or [name])[0]
            return _short(d) if mode == "min" else d
        return e["summary"]["min" if mode == "min" else "normal"]

    # ---------- ranking ----------
    def _load_history(self):
        """Read shell history: command counts (ranking) and whole lines (history suggestions).
        Local files only, read-only, nothing is stored. Most recent lines end up LAST."""
        self.history_lines = []
        files = [os.path.expanduser(p) for p in ("~/.local/share/fish/fish_history", "~/.zsh_history", "~/.bash_history")]
        hf = os.environ.get("HISTFILE")
        if hf and hf not in files:
            files.append(hf)
        for f in files:
            try:
                with open(f, "rb") as fh:
                    data = fh.read()[-2000000:].decode("utf-8", "replace")
            except (IOError, OSError):
                continue
            for line in data.splitlines():
                if line.startswith(": ") and ";" in line:      # zsh extended history
                    line = line.split(";", 1)[1]
                if line.startswith("- cmd: "):                  # fish
                    line = line[7:]
                elif line.startswith("  when:") or line.startswith("  paths:") or re.match(r"^#\d{9,}$", line):
                    continue                                    # fish metadata / bash HISTTIMEFORMAT stamps
                self._add_history_line(line, count=True)
        # this session's commands: bash only writes the history file on exit, so the widget passes them
        for line in (os.environ.get("CMDHELP_HISTORY") or "").splitlines():
            self._add_history_line(line, count=False)

    def _add_history_line(self, line, count):
        line = line.strip()
        if not line or len(line) > 1000 or line.endswith("\\"):
            return
        self.history_lines.append(line)
        if not count:
            return
        for seg in re.split(r"\|\|?|&&|;", line):
            toks = seg.split()
            while toks and (toks[0] in PREFIX_CMDS or "=" in toks[0]):
                toks = toks[1:]
            if toks:
                self.history[os.path.basename(toks[0])] += 1

    def history_matches(self, cmd, typed, limit=6):
        """Past full command lines for `cmd` that fit what is typed so far.

        typed = the current pipeline segment as typed ("curl -s", "curl host"). A line qualifies when it
        starts with the typed text, or (failing that) contains every typed word. Ranked: prefix matches
        first, then most recently used, then most often used. Returns [(line, uses)], de-duplicated."""
        if not cmd:
            return []
        typed_n = " ".join(typed.split())
        words = typed_n.split()[1:]
        seen, stats = {}, []
        for pos, line in enumerate(self.history_lines):
            norm = " ".join(line.split())
            if norm in seen:
                st = stats[seen[norm]]
                st[1] += 1
                st[2] = pos
                continue
            toks = norm.split()
            k = 0
            while k < len(toks) and (toks[k] in PREFIX_CMDS or re.match(r"^[A-Za-z_]\w*=", toks[k])):
                k += 1
            if k >= len(toks) or os.path.basename(toks[k]) != cmd or len(toks) == k + 1:
                continue          # other command, or the bare command name (nothing to reuse)
            seen[norm] = len(stats)
            stats.append([norm, 1, pos])
        out = []
        for norm, uses, last in stats:
            rest = " ".join(norm.split()[norm.split().index(cmd) if cmd in norm.split() else 0:])
            prefix = norm.startswith(typed_n) or rest.startswith(typed_n)
            if not prefix and not all(w.lower() in norm.lower() for w in words):
                continue
            if norm == typed_n:
                continue
            out.append((not prefix, -last, -uses, norm, uses))
        out.sort()
        return [(o[3], o[4]) for o in out[:limit]]

    def score(self, name):
        """Lower is better."""
        h = self.history.get(name, 0)
        r = self.rank_pos.get(name, 5000)
        return (-min(h, 1000) * 3) + r

    def ranked_names(self, prefix=""):
        cand = [n for n in self.names if n.startswith(prefix)] if prefix else list(self.rank)
        return sorted(cand, key=self.score)

    # ---------- man page flags (never executes the target program) ----------
    def _load_disk(self):
        if self._man_disk is None:
            data = {}
            try:
                with open(os.path.join(CACHE_DIR, MAN_CACHE_FILE)) as fh:
                    data = json.load(fh)
            except (IOError, OSError, ValueError):
                data = {}
            if not isinstance(data, dict) or data.get("v") != PARSER_VERSION or not isinstance(data.get("cmds"), dict):
                data = {"v": PARSER_VERSION, "cmds": {}}
            self._man_disk = data
            try:  # v1 cache had no invalidation; drop it
                os.unlink(os.path.join(CACHE_DIR, "man_flags.json"))
            except OSError:
                pass
        return self._man_disk

    def _save_disk(self):
        """Atomic write: temp file in the same dir, then os.replace."""
        try:
            if not os.path.isdir(CACHE_DIR):
                os.makedirs(CACHE_DIR, 0o700)
            fd, tmp = tempfile.mkstemp(prefix=".man_flags.", dir=CACHE_DIR)
            try:
                with os.fdopen(fd, "w") as fh:
                    json.dump(self._man_disk, fh)
                os.replace(tmp, os.path.join(CACHE_DIR, MAN_CACHE_FILE))
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except (IOError, OSError):
            pass

    def cached_man_flags(self, name):
        """Non-blocking: flags validated in this process, else the (unvalidated) disk copy, else None."""
        with self._man_lock:
            if name in self._man_valid:
                return self._man_valid[name]
            rec = self._load_disk()["cmds"].get(name)
            return rec.get("flags") if rec else None

    def man_flags(self, name):
        """Blocking: validate the cache against the man page's path+mtime, re-parse if stale."""
        with self._man_lock:
            if name in self._man_valid:
                return self._man_valid[name]
        path = man_path(name)
        mtime = _mtime(path)
        with self._man_lock:
            rec = self._load_disk()["cmds"].get(name)
            if rec and rec.get("path") == path and rec.get("mtime") == mtime:
                self._man_valid[name] = rec.get("flags") or []
                self._man_longopts[name] = frozenset(rec.get("longopts") or ())
                if rec.get("subs"):
                    self._man_subs[name] = rec["subs"]
                return self._man_valid[name]
        text = read_man(name) if path else ""
        flags = parse_man_text(text)
        longopts = man_longopts(text)
        subs = parse_man_subcommands(text)
        with self._man_lock:
            self._load_disk()["cmds"][name] = {"path": path, "mtime": mtime, "flags": flags, "longopts": sorted(longopts),
                                                 "subs": subs}
            self._man_valid[name] = flags
            self._man_longopts[name] = frozenset(longopts)
            if subs:
                self._man_subs[name] = subs
            else:
                self._man_subs.pop(name, None)
            self._save_disk()
        return flags

    def longopts(self, name, man="cached"):
        """Every --option the INSTALLED version's man page mentions (frozenset), or None if unknown
        (no man page, not looked up yet, or man="none"). Used to spot options that are newer than
        the local tool: tldr/curated examples are written for the latest upstream versions."""
        if man == "none" or not name:
            return None
        if man == "sync":
            self.man_flags(name)
        with self._man_lock:
            if name in self._man_longopts:
                lo = self._man_longopts[name]
            else:
                rec = self._load_disk()["cmds"].get(name)
                lo = frozenset(rec.get("longopts") or ()) if rec else None
        return lo if lo and len(lo) >= 5 else None     # too few to judge: assume nothing

    def enrich_async(self, name, callback=None):
        """Validate/parse man flags in a background thread; call callback() if they changed."""
        if not name or not re.match(r"^[\w.+-]+$", name) or name not in self._raw:
            return
        with self._man_lock:
            if name in self._man_valid or name in self._man_pending:
                return
            self._man_pending.add(name)
        before = self.cached_man_flags(name)

        def work():
            try:
                after = self.man_flags(name)
                if callback and after != before:
                    callback()
            except Exception:
                pass
            finally:
                with self._man_lock:
                    self._man_pending.discard(name)
        t = threading.Thread(target=work, name="cmdhelp-man-" + name)
        t.daemon = True
        t.start()
        return t


SECRET_PATTERNS = [
    (re.compile(r"(?i)(authorization:\s*(?:bearer|basic|token)\s+)\S+?(['\"]|\s|$)"), r"\1****\2"),
    (re.compile(r"(?i)((?:--?)(?:password|passwd|pass|token|secret|api-?key)[= ]\s*)(['\"]?)[^\s'\"]+"), r"\1\2****"),
    (re.compile(r"(?i)((?:password|passwd|token|secret|api_?key|access_token)=)[^&\s'\"]+"), r"\1****"),
    (re.compile(r"((?:^|\s)-u\s+['\"]?[^\s:'\"]+:)[^\s'\"]+"), r"\1****"),                  # curl -u user:pass
    (re.compile(r"(://[^/\s:@]+:)[^@\s/]+(@)"), r"\1****\2"),                                # proto://user:pass@
    (re.compile(r"(\b(?:mysql|mysqldump|mariadb|mysqladmin)\b.*?\s-p)(?!\s)\S+"), r"\1****"),     # mysql -pSecret
    (re.compile(r"(\b(?:sqlplus|rman|expdp|impdp|exp|imp|sqlldr|sql)\s+(?:-\S+\s+)*[\w$#]+/)(?!\s)[^@\s]+"), r"\1****"),  # user/pass@db
    (re.compile(r"(\bsshpass\s+-p\s*)\S+"), r"\1****"),
    (re.compile(r"(?i)(\b(?:target|catalog|auxiliary|connect|userid=)\s*[\w$#]+/)(?!\s)[^@\s]+"), r"\1****"),  # rman/exp
    (re.compile(r"((?:^|\s)[\w$#]+/)(?!\s|\*\*\*\*)[^@\s/]+(@[\w.:/-]+)"), r"\1****\2"),  # any user/pass@tns
]


def mask_secrets(line):
    """For DISPLAY only: hide obvious passwords/tokens in a history line ('/ as sysdba' stays readable)."""
    for rx, rep in SECRET_PATTERNS:
        line = rx.sub(rep, line)
    return line


def merge_man_flags(base, man, subs=None):
    """Return a NEW entry: base flags first (curated/tldr win), man flags added; tldr texts upgraded."""
    e = dict(base)
    flags = [dict(f) for f in base["flags"]]
    have = set(n for f in flags for n in f["names"])
    extra = []
    for f in man:
        fn = set(f["names"])
        if fn & have:
            for g in flags:
                # tldr-derived text ("Used for: <one example>") is a guess; the local man page is better
                if set(g["names"]) & fn and (base.get("source") == "tldr" or g.get("normal", "").startswith("Used for:")):
                    g["normal"] = f["normal"]
                    g["verbose"] = f["verbose"]
                    if f.get("arg") and not g.get("arg"):
                        g["arg"] = f["arg"]
            continue
        extra.append(f)
    e["flags"] = flags + extra
    e["man_flags"] = len(man)
    if subs:
        merged_subs = dict(base.get("subcommands") or {})
        for name, info in subs.items():
            merged_subs.setdefault(name, info["desc"])
            if info.get("alias"):
                merged_subs.setdefault(info["alias"], "= %s: %s" % (name, info["desc"]))
        e["subcommands"] = merged_subs
        e["sub_usage"] = dict((n, i["usage"]) for n, i in subs.items())
        e["sub_alias"] = dict((i["alias"], n) for n, i in subs.items() if i.get("alias"))
        e["sub_flags"] = dict((n, i.get("flags") or []) for n, i in subs.items())
        e["man_subs"] = len(subs)
    return e


def _man_env():
    return dict(os.environ, MANWIDTH="160", MANPAGER="cat", PAGER="cat", LANG="C", LC_ALL="C",
                MAN_KEEP_FORMATTING="0", GROFF_NO_SGR="1")


def _mtime(path):
    try:
        return int(os.stat(path).st_mtime) if path else None
    except OSError:
        return None


def man_path(name):
    """Path of the man page source (man -w), or None. Cheap: no rendering."""
    try:
        p = subprocess.Popen(["man", "-w", name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_man_env())
        out, _ = p.communicate(timeout=MAN_TIMEOUT)
        path = out.decode("utf-8", "replace").strip().splitlines()
        return path[0] if p.returncode == 0 and path else None
    except Exception:
        return None


def read_man(name):
    try:
        p = subprocess.Popen(["man", name], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_man_env())
        try:
            out, _ = p.communicate(timeout=MAN_TIMEOUT)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            return ""
        text = out.decode("utf-8", "replace")
    except Exception:
        return ""
    text = re.sub(r".\x08", "", text)            # overstrike bold/underline
    return re.sub(r"\x1b\[[0-9;]*m", "", text)   # SGR colors


FLAG_LINE = re.compile(r"^\s{1,14}((?:-{1,2}[\w?#][\w.+-]*(?:[= ]?\[?[<A-Za-z_][\w|<>.-]*\]?)?(?:,\s*|\s+or\s+|\s*\|\s*|\s(?=-))?)+)(?:\s{2,}|\t|$)(.*)")
NAME_RE = re.compile(r"-{1,2}[\w?#][\w.+-]*")
ARG_RE = re.compile(r"(?:=|\s)\[?(<?[A-Za-z_][\w|<>.-]*>?)\]?")


LONGOPT_RE = re.compile(r"(?<![\w-])--([A-Za-z0-9][\w-]*)")


def man_longopts(text):
    """All long option names mentioned anywhere in a man page (without the leading --)."""
    return set(LONGOPT_RE.findall(text or ""))


SUB_LINE = re.compile(r"^( {3,10})([a-z][a-z0-9]*(?:-[a-z0-9]+)+)((?: +[\[<].*)?)\s*$")
ALIAS_RE = re.compile(r"\(alias: *([a-z0-9-]+)\)")
SECTION_RE = re.compile(r"^[A-Z][A-Z0-9 ,/&()-]+$")
NOT_COMMANDS = re.compile(r"OPTION|HOOK|FORMAT|STYLE|ENVIRONMENT|FILES|EXAMPLE|SEE ALSO|BUGS|AUTHOR|NAMES|VARIABLE")


def parse_man_subcommands(text):
    """Subcommands documented in a man page in the tmux/virsh layout:
           attach-session [-dErx] [-c working-directory] [-t target-session]
                         (alias: attach)
                   If run from outside tmux, create a new client ...
    Returns {name: {"alias", "desc", "usage"}}. Conservative: hyphenated names only; inside sections that
    describe options/hooks/formats an entry must carry real flags ("[-") to count. Never raises."""
    try:
        return _parse_subs(text or "")
    except Exception:
        return {}


def _parse_subs(text):
    lines = text.splitlines()
    out, section = {}, ""
    for i, line in enumerate(lines):
        if SECTION_RE.match(line):
            section = line.strip()
            continue
        m = SUB_LINE.match(line)
        if not m:
            continue
        ind, name, usage = len(m.group(1)), m.group(2), m.group(3).strip()
        if NOT_COMMANDS.search(section) and not usage.startswith("[-"):
            continue
        if usage and not usage.startswith("[-") and not usage.startswith("<") and not usage.startswith("[") :
            continue
        if usage.startswith("[") and not usage.startswith("[-") and NOT_COMMANDS.search(section):
            continue
        j, alias, desc = i + 1, None, []
        if j >= len(lines) or not lines[j].strip() or (len(lines[j]) - len(lines[j].lstrip())) <= ind:
            continue                                   # a command is followed by an indented description
        while j < len(lines) and lines[j].strip() and (len(lines[j]) - len(lines[j].lstrip())) > ind:
            t = lines[j].strip()
            a = ALIAS_RE.search(t)
            if a and alias is None:
                alias = a.group(1)
                desc = []                              # anything before the alias line was wrapped usage
            else:
                desc.append(t)
            j += 1
            if len(" ".join(desc)) > 500:
                break
        # keep reading the whole description block (paragraphs at the same depth) for per-flag sentences
        k = j
        while k < len(lines) and (not lines[k].strip() or (len(lines[k]) - len(lines[k].lstrip())) > ind) \
                and len(" ".join(desc)) < 4000:
            if lines[k].strip():
                desc.append(lines[k].strip())
            k += 1
        d = re.sub(r"(\w)- (\w)", r"\1\2", re.sub(r"\s+", " ", " ".join(desc))).strip()
        if not d or name in out:
            continue
        if not usage and not alias:
            continue                                   # bare words: copy-mode actions, layout names, ...
        first = re.split(r"(?<=[.;])\s", d, maxsplit=1)[0]
        full_usage = (name + " " + usage).strip()
        out[name] = {"alias": alias, "desc": first[:200], "usage": full_usage[:200],
                     "flags": _sub_flags(full_usage, d)}
        if len(out) >= 300:
            break
    return out


def _sub_flags(usage, text):
    """[[flag, arg_or_None, sentence]] for one subcommand, from its usage line and description:
    'capture-pane [-aepP] [-S start-line]' + 'The -S and -E specify the starting and ending line numbers...'"""
    flags = []
    for grp in re.findall(r"\[(-[^\]]+)\]", usage):
        m = re.match(r"^-([A-Za-z0-9]+)(?:\s+([^\]]+))?$", grp.strip())
        if not m:
            continue
        letters, arg = m.group(1), m.group(2)
        if arg:                                  # [-S start-line]: one flag with a value
            letters = letters[:1]
        for ch in letters:
            flags.append(["-" + ch, (arg or "").strip() or None])
    sentences = re.split(r"(?<=[.;:])\s+", text)
    out = []
    for f, arg in flags:
        rx = re.compile(r"(?<![\w-])" + re.escape(f) + r"(?![\w-])")
        hit = next((x for x in sentences if rx.search(x)), None)
        out.append([f, arg, (hit or "")[:240]])
    return out


def parse_man(name):
    """Convenience: render + parse a man page."""
    return parse_man_text(read_man(name))


def parse_man_text(text):
    """Best-effort extraction of options from rendered man text. Never raises; [] on anything odd."""
    if not text or not text.strip():
        return []
    try:
        return _parse_lines(text.splitlines())
    except Exception:
        return []


def _parse_lines(lines):
    flags, seen = [], set()
    i = 0
    while i < len(lines):
        m = FLAG_LINE.match(lines[i])
        if m:
            spec, desc = m.group(1), m.group(2).strip()
            names = [n for n in NAME_RE.findall(spec)]
            argm = ARG_RE.search(spec[len(names[0]):] if names else "")
            j = i + 1
            ind = len(lines[i]) - len(lines[i].lstrip())
            while j < len(lines) and lines[j].strip() and (len(lines[j]) - len(lines[j].lstrip())) > ind and not FLAG_LINE.match(lines[j]):
                desc += " " + lines[j].strip()
                j += 1
                if len(desc) > 600:
                    break
            desc = re.sub(r"\s+", " ", desc).strip()
            key = tuple(names)
            if names and desc and key not in seen and len(names) <= 4:
                seen.add(key)
                first = re.split(r"(?<=[.;])\s", desc, maxsplit=1)[0]
                flags.append({"names": names, "arg": argm.group(1) if argm else None,
                              "min": _short(first, 3), "normal": first[:160], "verbose": desc[:600], "from": "man"})
            i = j
            continue
        i += 1
    return flags[:300]


def setv_vars(env=None):
    """setv variables known to the shell, from CMDHELP_SETV ("DBPASS:s DBUSER:p"): {name: "s"|"p"}.
    None when setv isn't loaded. Only names and kinds ever reach cmdhelp, never values."""
    raw = (os.environ if env is None else env).get("CMDHELP_SETV")
    if raw is None or raw.strip() == "-":
        return None
    out = {}
    for item in raw.split():
        name, _, kind = item.partition(":")
        if re.match(r"^[A-Za-z_]\w*$", name):
            out[name] = kind or "p"
    return out
