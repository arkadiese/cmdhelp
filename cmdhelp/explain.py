"""Explain a full command line token by token, in min / normal / verbose mode."""
import re

from .kb import PREFIX_CMDS

SEP_TOKENS = {"|": "pipe: send stdout of the left command to stdin of the right",
              "||": "OR: run the right side only if the left failed",
              "&&": "AND: run the right side only if the left succeeded",
              ";": "then: run the next command regardless",
              "&": "run in background",
              "|&": "pipe stdout and stderr"}
REDIR = {">": "redirect stdout to file (overwrite)", ">>": "append stdout to file",
         "<": "read stdin from file", "2>": "redirect stderr to file", "2>&1": "send stderr to wherever stdout goes",
         "&>": "redirect stdout+stderr to file", "2>/dev/null": "discard error messages", ">/dev/null": "discard output",
         "<<": "here-document", "<<<": "here-string"}
REDIR_RE = re.compile(r"^(\d*(>>?|<|>\||<<<?)|&>>?)(&[\d-]+)?$|^\d*[<>]&[\d-]+$")
PREFIX_TEXT = {"sudo": "run as root (or -u user)", "time": "measure run time", "nohup": "keep running after logout",
               "nice": "run with lower CPU priority", "ionice": "run with I/O priority", "watch": "re-run every 2s and show output",
               "env": "run with modified environment", "exec": "replace the shell with the command", "timeout": "kill after a time limit",
               "doas": "run as root", "command": "bypass aliases/functions", "strace": "trace system calls", "xargs": "build args from stdin",
               "builtin": "run a shell builtin", "chroot": "run in another root dir"}


# Longest operators first. Same behaviour on every Python version (shlex only splits
# operators glued to words, like a|b or 2>/dev/null, from Python 3.8 on).
OPERATORS = ("<<<", "&>>", "||", "&&", "|&", ";;", ">>", "<<", ">&", "<&", "&>", ">|", "|", "&", ";", "<", ">")


def tokenize(line):
    r"""Small POSIX-shell lexer: words (quotes removed, escapes resolved) and operator tokens.

    Redirect fds are glued to their operator (2>, 2>&1, &>). find's \; is kept as the word \;
    so it is not mistaken for a command separator. An unterminated quote (normal while typing)
    falls back to a plain whitespace split.
    """
    toks, cur, have = [], [], False
    i, n = 0, len(line)

    def flush():
        if have:
            toks.append("".join(cur))
        del cur[:]

    while i < n:
        c = line[i]
        if c in " \t\n":
            flush(); have = False
            i += 1
            continue
        if c == "\\":
            if i + 1 < n and line[i + 1] == ";":
                cur.append("\\;")
            elif i + 1 < n:
                cur.append(line[i + 1])
            have = True
            i += 2
            continue
        if c == "'":
            j = line.find("'", i + 1)
            if j < 0:
                return line.split()
            cur.append(line[i + 1:j]); have = True
            i = j + 1
            continue
        if c == '"':
            j, buf = i + 1, []
            while j < n and line[j] != '"':
                if line[j] == "\\" and j + 1 < n and line[j + 1] in '"\\$`':
                    buf.append(line[j + 1]); j += 2
                else:
                    buf.append(line[j]); j += 1
            if j >= n:
                return line.split()
            cur.append("".join(buf)); have = True
            i = j + 1
            continue
        op = next((o for o in OPERATORS if line.startswith(o, i)), None)
        if op:
            word = "".join(cur)
            fd = ""
            if have and word.isdigit() and op[0] in "<>":
                fd = word                      # 2> 1>> 0<
                del cur[:]; have = False
            flush(); have = False
            i += len(op)
            if op in (">&", "<&"):              # >&2  2>&1  2>&-
                k = i
                while k < n and (line[k].isdigit() or line[k] == "-"):
                    k += 1
                op += line[i:k]
                i = k
            toks.append(fd + op)
            continue
        cur.append(c); have = True
        i += 1
    flush()
    return toks


def resolve_sub(entry, word):
    """Subcommand name for `word`: exact name or alias; for tools that accept it (tmux, ip), a unique prefix."""
    subs = entry.get("subcommands") or {}
    if word in subs:
        return entry.get("sub_alias", {}).get(word, word)
    if entry.get("abbrev_subs") and word and re.match(r"^[a-z][a-z0-9-]*$", word):
        ordered = [entry.get("sub_alias", {}).get(n, n) for n in subs if n.startswith(word)]
        names = sorted(set(ordered), key=len)
        if len(names) == 1 or (names and all(n.startswith(names[0]) for n in names)):
            return names[0]                    # ip a: addr / address are the same family -> addr
        if names and entry.get("abbrev_subs") == "first":
            return ordered[0]                  # ip r -> route: ip picks by its own table order
    # tmux refuses ambiguous prefixes, so for abbrev=True an ambiguous word stays an argument
    return None


def man_sub_flags(entry, sub):
    """Flag dicts for a subcommand documented in the parent's man page (tmux, virsh), or None."""
    raw = (entry.get("sub_flags") or {}).get(sub)
    if not raw:
        return None
    usage = entry.get("sub_usage", {}).get(sub, sub)
    out = []
    for f, arg, sentence in raw:
        text = sentence or ("value: %s" % arg if arg else "option of %s (see: %s)" % (sub, usage))
        out.append({"names": [f], "arg": arg, "min": " ".join(text.split()[:4]).lower(),
                    "normal": text, "verbose": "%s  Usage: %s" % (text, usage)})
    return out


def unsupported_long_opts(kb, name, line, man="cached"):
    """Long options in `line` (for command `name`) that the installed version's man page never mentions.

    Lenient on purpose: --no-X counts as supported when --X is, and an abbreviation (--del) counts when
    some documented option starts with it. Returns [] when the local man page is unknown."""
    lo = kb.longopts(name, man=man)
    if not lo:
        return []
    bad = []
    for seg, sep in split_segments(tokenize(line)):
        if not seg:
            continue
        i = 0
        while i < len(seg) and (seg[i] in PREFIX_CMDS or "=" in seg[i].split("/")[0] and not seg[i].startswith("-")):
            i += 1
        if i >= len(seg) or seg[i].split("/")[-1] != name:
            continue
        for t in seg[i + 1:]:
            if not t.startswith("--") or len(t) < 4:
                continue
            opt = t[2:].split("=", 1)[0]
            base = opt[3:] if opt.startswith("no-") else opt
            if opt in lo or base in lo or any(x.startswith(opt) for x in lo):
                continue
            if t.split("=", 1)[0] not in bad:
                bad.append(t.split("=", 1)[0])
    return bad


def split_segments(tokens):
    seg, out = [], []
    for t in tokens:
        if t in SEP_TOKENS:
            out.append((seg, None))
            out.append(([], t))
            seg = []
        else:
            seg.append(t)
    out.append((seg, None))
    return out


class FlagIndex(object):
    def __init__(self, entry):
        self.by = {}
        for f in entry.get("flags", []):
            for n in f["names"]:
                self.by.setdefault(n, f)
            # oldstyle letters: tar 'x', ps 'a'
            for n in f["names"]:
                if len(n) == 1 and n.isalpha():
                    self.by.setdefault(n, f)

    def get(self, n):
        return self.by.get(n)


def _txt(f, mode):
    return f.get(mode) or f.get("normal") or ""


def explain_segment(kb, tokens, mode, man="sync", line=None):
    """Return list of (token, kind, text) tuples."""
    rows = []
    i = 0
    # prefixes: sudo, VAR=val, time ...
    while i < len(tokens) and (tokens[i] in PREFIX_CMDS or re.match(r"^[A-Za-z_]\w*=", tokens[i])):
        t = tokens[i]
        if "=" in t and t not in PREFIX_CMDS:
            rows.append((t, "env", "set env var " + t.split("=")[0] + " for this command"))
        else:
            rows.append((t, "prefix", PREFIX_TEXT.get(t, "wrapper")))
            # swallow wrapper's own options (sudo -u x, timeout 5)
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                opt = tokens[i]
                rows.append((opt, "prefix-opt", "option for " + t))
                if t == "sudo" and opt in ("-u", "-g") and i + 1 < len(tokens):
                    i += 1
                    rows.append((tokens[i], "arg", "user/group"))
                i += 1
            if t in ("timeout", "nice") and i < len(tokens) and re.match(r"^[\d.]+[smhd]?$", tokens[i]):
                rows.append((tokens[i], "arg", "duration" if t == "timeout" else "niceness"))
                i += 1
            continue
        i += 1
    if i >= len(tokens):
        return rows, None
    cmd = tokens[i].split("/")[-1]
    entry = kb.get(cmd, man=man)
    name_used = cmd
    i += 1
    # subcommand: git commit -> git-commit page; tmux capture-pane -> flags from tmux(1)'s description
    sub_flags = None
    if entry and i < len(tokens) and not tokens[i].startswith("-"):
        sub = tokens[i]
        if kb.has(cmd + "-" + sub):
            rows.append((tokens[i - 1], "cmd", (kb.summary(cmd, mode) if mode != "min" else kb.summary(cmd, "min"))))
            entry = kb.get(cmd + "-" + sub, man=man)
            name_used = cmd + "-" + sub
            rows.append((sub, "sub", entry["summary"][mode]))
            i += 1
        else:
            rows.append((tokens[i - 1], "cmd", entry["summary"][mode]))
            real = resolve_sub(entry, sub)
            if real:
                text = entry["subcommands"].get(sub) or entry["subcommands"].get(real, "")
                if real != sub and sub not in entry["subcommands"]:
                    text = "= %s (abbreviation): %s" % (real, entry["subcommands"].get(real, ""))
                rows.append((sub, "sub", text))
                i += 1
                sub_flags = man_sub_flags(entry, real)
    elif entry:
        rows.append((tokens[i - 1], "cmd", entry["summary"][mode]))
    else:
        rows.append((tokens[i - 1], "cmd", "(unknown command)"))
        entry = {"flags": [], "subcommands": {}, "oldstyle": False}   # still explain redirects/args
        name_used = None

    # only for plain commands: subcommand options (git commit --amend) live in other man pages
    unsupported = set(unsupported_long_opts(kb, cmd, " ".join(tokens), man)) if name_used == cmd else set()
    idx = FlagIndex({"flags": sub_flags}) if sub_flags else FlagIndex(entry)
    if name_used and name_used != cmd and kb.get(cmd, man=man):   # subcommand page: fall back to parent's global options
        parent = FlagIndex(kb.get(cmd, man=man))
        for k, v in parent.by.items():
            idx.by.setdefault(k, v)
    first_positional = True
    while i < len(tokens):
        t = tokens[i]
        if t in REDIR or REDIR_RE.match(t):
            dup = re.search(r"[<>]&[\d-]+$", t)          # 2>&1, >&2, 3>&-: no separate target
            rows.append((t, "redir", REDIR.get(t) or ("duplicate/close a file descriptor" if dup else "redirection")))
            if i + 1 < len(tokens) and not dup:
                i += 1
                rows.append((tokens[i], "arg", "target"))
            i += 1
            continue
        if t == "--":
            rows.append((t, "sep", "end of options: everything after is a plain argument"))
            for r in tokens[i + 1:]:
                rows.append((r, "arg", "argument"))
            break
        if t.startswith("--"):
            name, _, val = t.partition("=")
            f = idx.get(name)
            if f and name in unsupported:
                rows.append((t, "flag!", _txt(f, mode) + "  [not in your installed %s's man page: newer version only?]" % cmd))
                if f.get("arg") and not val and i + 1 < len(tokens):
                    i += 1
                    rows.append((tokens[i], "arg", "value for " + name))
            elif f:
                rows.append((t, "flag", _txt(f, mode)))
                if f.get("arg") and not val and i + 1 < len(tokens):
                    i += 1
                    rows.append((tokens[i], "arg", "value for " + name))
            elif name in unsupported:
                rows.append((t, "flag!", "not in your installed %s's man page: this option is from a newer version" % cmd))
            else:
                rows.append((t, "flag?", "option (not in knowledge base, see man %s)" % cmd))
            i += 1
            continue
        if t.startswith("-") and len(t) > 1 and not re.match(r"^-\d+(\.\d+)?$", t) or (
                entry.get("oldstyle") and first_positional and re.match(r"^[a-zA-Z]+$", t) and not idx.get(t)
                and all(idx.get("-" + c) or idx.get(c) for c in t)):
            f = idx.get(t)
            if f and re.match(r"^-[a-zA-Z]{2,}$", t) and all(idx.get("-" + ch) for ch in t[1:]) and t not in ("-nn", "-vv", "-vvv", "-XX"):
                f = None  # a bundle tldr recorded as one flag (-ltr): explain letter by letter
            if f:  # whole token is a flag (-nn, -name, -print0, -exec)
                rows.append((t, "flag", _txt(f, mode)))
                if f.get("arg") and i + 1 < len(tokens):
                    if t in ("-exec", "-execdir", "-ok"):
                        j = i + 1
                        parts = []
                        while j < len(tokens) and tokens[j] not in (";", "\\;", "+"):
                            parts.append(tokens[j]); j += 1
                        rows.append((" ".join(parts), "arg", "command run per file ({} = the file)"))
                        if j < len(tokens):
                            rows.append((tokens[j], "arg", "end of -exec (+ batches files, ; runs once per file)"))
                        i = j + 1
                        continue
                    i += 1
                    rows.append((tokens[i], "arg", "value for " + t))
                i += 1
                first_positional = False if not t.startswith("-") else first_positional
                continue
            letters = t[1:] if t.startswith("-") else t
            k = 0
            while k < len(letters):
                c = letters[k]
                if t.startswith("-"):
                    f = idx.get("-" + c)
                else:  # BSD/old style bundle (ps aux, tar xzf): bare letter first
                    f = idx.get(c) or idx.get("-" + c)
                label = ("-" + c) if t.startswith("-") else c
                if f:
                    rows.append((label, "flag", _txt(f, mode)))
                    if f.get("arg"):
                        rest = letters[k + 1:]
                        if rest:
                            rows.append((rest, "arg", "value for -" + c))
                        elif i + 1 < len(tokens):
                            i += 1
                            rows.append((tokens[i], "arg", "value for -" + c))
                        break
                else:
                    rows.append((label, "flag?", "unknown option"))
                k += 1
            if not t.startswith("-"):
                first_positional = False
            i += 1
            continue
        # positional
        if first_positional and t in entry.get("subcommands", {}):
            rows.append((t, "sub", entry["subcommands"][t]))
        else:
            rows.append((t, "arg", _guess_arg(t, cmd, line)))
        first_positional = False
        i += 1
    return rows, name_used


BPF = {"host": "BPF: match this host (src or dst)", "net": "BPF: match a network/CIDR", "port": "BPF: match this port (src or dst)",
       "portrange": "BPF: port range a-b", "src": "BPF: source direction", "dst": "BPF: destination direction",
       "and": "BPF: logical AND", "or": "BPF: logical OR", "not": "BPF: negate", "tcp": "BPF: TCP only", "udp": "BPF: UDP only",
       "icmp": "BPF: ICMP only", "arp": "BPF: ARP only", "ip": "BPF: IPv4", "ip6": "BPF: IPv6", "vlan": "BPF: 802.1Q VLAN",
       "ether": "BPF: MAC-level match", "greater": "BPF: packet length >=", "less": "BPF: packet length <="}


_BRACE = re.compile(r"(?<![$\\])\{([^{}\s]*(?:,|\.\.)[^{}\s]*)\}")
_QUOTED = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"")


def _brace_note(t, line=None):
    """'{a,b,c}' / '{1..3}' in an unquoted word: bash expands it into several words BEFORE the command runs."""
    m = _BRACE.search(t)
    if not m:
        return None
    if line is not None and m.group(0) not in _QUOTED.sub("", line):
        return None                                   # it was inside quotes: the shell leaves it alone
    body = m.group(1)
    pre, post = t[:m.start()], t[m.end():]
    rng = re.match(r"^(-?\d+)\.\.(-?\d+)$", body)
    if rng:
        a, b = int(rng.group(1)), int(rng.group(2))
        step = 1 if b >= a else -1
        items = [str(x) for x in range(a, b + step, step)][:200]
        n = abs(b - a) + 1
    else:
        items = body.split(",")
        n = len(items)
    words = [pre + x + post for x in items[:6]]
    return "brace expansion: the shell turns this into %d words (%s%s)" % (n, " ".join(words), " ..." if n > 6 else "")


def _guess_arg(t, cmd=None, line=None):
    note = _brace_note(t, line)
    if note:
        kind = "path" if ("/" in t or t.startswith(("./", "~"))) else "argument"
        return "%s, %s" % (kind, note)
    if cmd in ("tcpdump", "tshark", "ngrep") and t.lower() in BPF:
        return BPF[t.lower()]
    if re.match(r"^\d+\.\d+\.\d+\.\d+(/\d+)?$", t):
        return "IP address / network"
    if re.match(r"^https?://", t):
        return "URL"
    if re.search(r"\.(tar\.gz|tgz|tar\.xz|tar\.bz2|tar\.zst|tar|zip|gz|xz|bz2|zst|7z)$", t):
        return "archive file"
    if "@" in t and ":" in t:
        return "remote user@host:path"
    if "@" in t:
        return "user@host"
    if t.startswith(("/", "./", "~", "../")) or "/" in t:
        return "path"
    if "*" in t or "?" in t:
        return "glob pattern (quote it if the command should see it)"
    if t.startswith("'") or t.startswith('"'):
        return "quoted string"
    return "argument"


def _setv_note(token, sv):
    notes = []
    for name in re.findall(r"\$\{?([A-Za-z_]\w*)\}?", token):
        kind = sv.get(name)
        if kind == "s":
            notes.append("$%s is a setv secret: its value never appears on screen or in history" % name)
        elif kind:
            notes.append("$%s is set via setv" % name)
    return "; ".join(notes)


def explain(kb, line, mode="normal", man="sync"):
    """Return dict: rows per segment + related pitfalls/combos for verbose mode."""
    from .kb import setv_vars
    sv = setv_vars() or {}
    toks = tokenize(line)
    result = {"segments": [], "pitfalls": [], "related": [], "see": [], "keys": []}
    for seg, sep in split_segments(toks):
        if sep:
            result["segments"].append({"sep": sep, "text": SEP_TOKENS[sep]})
            continue
        if not seg:
            continue
        rows, name = explain_segment(kb, seg, mode, man, line)
        if sv:
            rows = [(t, k, (x + "  [" + n + "]" if x else n) if n else x)
                    for t, k, x in rows for n in [_setv_note(t, sv)]]
        result["segments"].append({"rows": rows, "cmd": name})
        if name:
            e = kb.get(name, man=man)
            result["pitfalls"] += [(name, p) for p in e.get("pitfalls", [])]
            result["see"] += e.get("see", [])
            if e.get("keys"):
                result["keys"].append((name.split("-")[0], e["keys"], len(seg) == 1))
            used = set(r[0] for r in rows if r[1] == "flag")
            scored = []
            for c in e.get("combos", []):
                ctoks = set(tokenize(c["cmd"]))
                letters = set()
                for x in ctoks:
                    if re.match(r"^-[a-zA-Z]+$", x):
                        letters |= set("-" + ch for ch in x[1:])
                s = len(used & (ctoks | letters))
                if s:
                    scored.append((s, c))
            scored.sort(key=lambda x: -x[0])
            result["related"] += [c for _, c in scored[:4]]
    return result


# ---------- plain-text / ANSI rendering (used by `cmdhelp explain` and fallback mode) ----------
C = {"cmd": "\033[1;36m", "sub": "\033[1;36m", "flag": "\033[1;33m", "flag?": "\033[33m", "flag!": "\033[1;31m", "arg": "\033[32m",
     "redir": "\033[35m", "prefix": "\033[1;35m", "prefix-opt": "\033[35m", "env": "\033[35m", "sep": "\033[1;34m",
     "dim": "\033[2m", "warn": "\033[1;31m", "r": "\033[0m", "b": "\033[1m"}


def render_text(kb, line, mode="normal", color=True, man="sync"):
    c = C if color else {k: "" for k in C}
    res = explain(kb, line, mode, man)
    out = []
    if mode == "min":
        parts = []
        for s in res["segments"]:
            if "sep" in s:
                parts.append(c["sep"] + s["sep"] + c["r"])
                continue
            for tok, kind, text in s["rows"]:
                if kind == "arg" and not text.startswith("value"):
                    parts.append(c["arg"] + tok + c["r"])
                else:
                    parts.append("%s%s%s %s(%s)%s" % (c.get(kind, ""), tok, c["r"], c["dim"], text, c["r"]))
        return "  ".join(parts)
    width = 4
    for s in res["segments"]:
        for tok, kind, text in s.get("rows", []):
            width = max(width, min(len(tok), 28))
    for s in res["segments"]:
        if "sep" in s:
            out.append("%s%s%s  %s%s%s" % (c["sep"], s["sep"].ljust(width), c["r"], c["dim"], s["text"], c["r"]))
            continue
        for tok, kind, text in s["rows"]:
            indent = "" if kind in ("cmd", "prefix", "env") else "  "
            out.append("%s%s%s%s  %s" % (indent, c.get(kind, ""), tok.ljust(width - len(indent)), c["r"], text))
    # key bindings used INSIDE the program: hints only. Shown for the bare command, or always in verbose.
    for prog, keys, bare in res["keys"]:
        if not (bare or mode == "verbose"):
            continue
        out.append("")
        out.append("%sKeys inside %s:%s" % (c["b"], prog, c["r"]))
        kw = min(max(len(k["keys"]) for k in keys), 18)
        for k in keys[:(100 if mode == "verbose" else 10)]:
            out.append("  %s%s%s  %s" % (c["flag"], k["keys"].ljust(kw), c["r"], k["normal"]))
        if mode != "verbose" and len(keys) > 10:
            out.append("  %s... %d more: F3 cheat sheet or verbose mode%s" % (c["dim"], len(keys) - 10, c["r"]))
    if mode == "verbose":
        if res["pitfalls"]:
            out.append("")
            out.append(c["warn"] + "Watch out:" + c["r"])
            for name, p in res["pitfalls"]:
                out.append("  - %s" % p)
        if res["related"]:
            out.append("")
            out.append(c["b"] + "Related ready-made combos:" + c["r"])
            for r in res["related"]:
                out.append("  %s%s%s  %s" % (c["flag"], r["cmd"], c["r"], r["normal"]))
    # related commands: compact line in normal mode, with one-line descriptions in verbose
    see = list(dict.fromkeys(res["see"]))
    if see:
        out.append("")
        if mode == "verbose":
            out.append(c["b"] + "Related commands:" + c["r"])
            rw = min(max(len(n) for n in see), 16)
            for n in see:
                out.append("  %s%s%s  %s" % (c["cmd"], n.ljust(rw), c["r"], kb.summary(n, "normal")))
        else:
            out.append(c["dim"] + "Related: " + c["r"] + c["cmd"] + (c["r"] + ", " + c["cmd"]).join(see) + c["r"]
                       + c["dim"] + "  (type one to see it)" + c["r"])
    return "\n".join(out)


def render_command(kb, name, mode="normal", color=True, limit=None, man="sync"):
    """Cheat-sheet view of one command."""
    c = C if color else {k: "" for k in C}
    e = kb.get(name, man=man)
    if not e:
        return "No entry for '%s'." % name
    out = ["%s%s%s  %s" % (c["cmd"], name, c["r"], e["summary"][mode]), ""]
    combos = e.get("combos", [])
    if limit is None:
        limit = {"min": 8, "normal": 15, "verbose": 100}[mode]
    if combos:
        out.append(c["b"] + "Use cases:" + c["r"])
        w = min(max(len(x["cmd"]) for x in combos[:limit]), 60)
        for x in combos[:limit]:
            if mode == "min":
                out.append("  %s%s%s  %s# %s%s" % (c["flag"], x["cmd"].ljust(w), c["r"], c["dim"], x["min"], c["r"]))
            elif mode == "normal":
                out.append("  %s%s%s\n      %s" % (c["flag"], x["cmd"], c["r"], x["normal"]))
            else:
                out.append("  %s%s%s\n      %s" % (c["flag"], x["cmd"], c["r"], x["verbose"]))
        out.append("")
    flags = e.get("flags", [])
    if flags and mode != "min":
        out.append(c["b"] + "Options:" + c["r"])
        flimit = 40 if mode == "normal" else 400
        for f in flags[:flimit]:
            n = ", ".join(f["names"]) + ((" " + f["arg"]) if f.get("arg") else "")
            out.append("  %s%-28s%s %s" % (c["flag"], n, c["r"], f[mode] if mode in f else f["normal"]))
        if len(flags) > flimit:
            out.append(c["dim"] + "  ... %d more (verbose mode shows all)" % (len(flags) - flimit) + c["r"])
        out.append("")
    keys = e.get("keys") or []
    if keys:
        out.append(c["b"] + "Keys inside %s:" % name.split("-")[0] + c["r"])
        kw = min(max(len(k["keys"]) for k in keys), 18)
        for k in keys[:({"min": 10, "normal": 30, "verbose": 200}[mode])]:
            out.append("  %s%s%s  %s" % (c["flag"], k["keys"].ljust(kw), c["r"], k["min"] if mode == "min" else k["normal"]))
        out.append("")
    if mode != "min" and e.get("subcommands") and mode != "verbose":
        n = len(e["subcommands"])
        out.append(c["dim"] + "%d subcommands%s: verbose mode lists them all" % (
            n, " (from your man page)" if e.get("man_subs") else "") + c["r"])
        out.append("")
    if mode == "verbose" and e.get("subcommands"):
        out.append(c["b"] + "Subcommands:" + c["r"])
        for k, v in sorted(e["subcommands"].items()):
            out.append("  %s%-18s%s %s" % (c["sub"], k, c["r"], v))
        out.append("")
    if mode == "verbose" and e.get("pitfalls"):
        out.append(c["warn"] + "Watch out (common StackOverflow/ServerFault traps):" + c["r"])
        for p in e["pitfalls"]:
            out.append("  - " + p)
        out.append("")
    if mode == "verbose" and e.get("see"):
        out.append(c["dim"] + "See also: " + ", ".join(e["see"]) + c["r"])
    return "\n".join(out).rstrip()
