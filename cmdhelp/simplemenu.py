"""Plain-terminal fallback for the keybinding: a numbered menu, no prompt_toolkit.

Used when prompt_toolkit can't run (Python < 3.6, e.g. EPEL6's python34 on EL6) or when CMDHELP_SIMPLE=1.
Same knowledge as the full TUI: context suggestions, use cases filtered by keywords, real file names
filled in, options too new for the installed version moved last. Python 3.4 compatible.
"""
import os
import re
import sys

try:
    import termios
except ImportError:          # not a POSIX tty
    termios = None

from .context import suggestions, fill, render_context, _strip_prefixes
from .explain import tokenize, split_segments, render_text, unsupported_long_opts
from .kb import mask_secrets

C = {"b": "\033[1m", "dim": "\033[2m", "num": "\033[1;36m", "cmd": "\033[1;33m", "bad": "\033[31m", "r": "\033[0m"}


def matching_combos(kb, line, ctx, limit=12):
    """[(cmd, why)] use cases for the command in the LAST pipeline segment, filtered by the other words typed."""
    segs = [s for s, sep in split_segments(tokenize(line)) if s]
    if not segs:
        return []
    seg, _ = _strip_prefixes(segs[-1])
    if not seg:
        return []
    cmd = os.path.basename(seg[0])
    hist = [(l, "[history] used %dx" % n if n > 1 else "[history]")
            for l, n in kb.history_matches(cmd, " ".join(segs[-1]), limit=5)]
    words = [w.lower() for w in seg[1:] if not w.startswith("-")]
    e = kb.get(cmd, man="sync")
    if not e and len(seg) > 1 and kb.has(cmd + "-" + seg[1]):
        e = kb.get(cmd + "-" + seg[1], man="sync")
        words = words[1:]
    if not e:
        return hist[:limit]
    good, late = [], []
    for c in e.get("combos", []):
        hay = (c["cmd"] + " " + c["normal"] + " " + " ".join(c.get("tags", []))).lower()
        if words and not all(w in hay for w in words):
            continue
        filled, did = fill(c["cmd"], ctx)
        bad = unsupported_long_opts(kb, cmd, c["cmd"], man="sync")
        why = ("* " if did else "") + c["normal"]
        if bad:
            late.append((filled, "[not in your %s: %s] %s" % (cmd, " ".join(bad), why)))
        else:
            good.append((filled, why))
    return (hist + good + late)[:limit]


def _open_tty():
    try:
        return open("/dev/tty", "r"), open("/dev/tty", "w")
    except (IOError, OSError):
        return sys.stdin, sys.stdout


def _line_mode(tin):
    """Shells may call us with the terminal still in readline's raw mode (bash keybinding macros):
    Enter then arrives as \r and nothing echoes. Switch to normal line editing; return the old state."""
    if termios is None:
        return None
    try:
        fd = tin.fileno()
        old = termios.tcgetattr(fd)
        new = termios.tcgetattr(fd)
        new[0] |= termios.ICRNL                                  # iflag: Enter -> \n
        new[3] |= termios.ICANON | termios.ECHO | termios.ISIG   # lflag: line mode, echo, Ctrl+C
        termios.tcsetattr(fd, termios.TCSANOW, new)
        return (fd, old)
    except (termios.error, ValueError, OSError, AttributeError):
        return None


def run_simple(kb, mode="normal", initial="", result_file=None, ctx=None):
    tin, tout = _open_tty()
    saved = _line_mode(tin)
    alt = hasattr(tout, "isatty") and tout.isatty()
    if alt:                       # draw on the alternate screen; the shell prompt is untouched underneath
        tout.write("\033[?1049h\033[H\033[2J")
        tout.flush()
    color = hasattr(tout, "isatty") and tout.isatty() and not os.environ.get("NO_COLOR")
    c = C if color else dict((k, "") for k in C)
    line = (initial or "").strip()
    result = None
    try:
        while True:
            out = [""]
            if line:
                shown = mask_secrets(line)
                out.append("%s$ %s%s" % (c["b"], shown, c["r"]))
                out.append(render_text(kb, shown, mode, color, man="sync"))
                items = matching_combos(kb, line, ctx)
                title = "Use cases"
            else:
                out.append(render_context(ctx, kb, color, limit=0) if ctx else "")
                items = [(s["cmd"], "[%s] %s" % (s["kind"], s["why"])) for s in suggestions(ctx, kb, limit=12)] if ctx else []
                title = "Suggestions"
            if items:
                out.append("")
                out.append("%s%s:%s" % (c["b"], title, c["r"]))
                for i, (cmd, why) in enumerate(items, 1):
                    tone = c["bad"] if why.startswith("[not in your") else c["cmd"]
                    out.append("  %s%2d)%s %s%s%s  %s# %s%s" % (c["num"], i, c["r"], tone, mask_secrets(cmd), c["r"], c["dim"], why, c["r"]))
            out.append("")
            hint = "number = put it on your prompt, Enter = %s, words = filter/explain, q = quit" % (
                "keep this line" if line else "quit")
            tout.write("\n".join(out) + "\n%s%s%s\n> " % (c["dim"], hint, c["r"]))
            tout.flush()
            ans = tin.readline()
            if not ans:                       # EOF / Ctrl+D
                break
            ans = ans.strip()
            if ans in ("q", "quit", "exit"):
                break
            if not ans:
                result = line or None
                break
            if re.match(r"^\d+$", ans) and 1 <= int(ans) <= len(items):
                result = items[int(ans) - 1][0]
                break
            # free text: a new line to explain, or more keywords for the current command
            if line and " " not in ans and not kb.has(ans):
                line = line + " " + ans
            else:
                line = ans
    except KeyboardInterrupt:
        result = None
    finally:
        try:   # back to the normal screen: cursor is where the prompt was, so the shell redraws in place
            tout.write("\033[?1049l" if alt else "\n")
            tout.flush()
        except (IOError, OSError, ValueError):
            pass
        if saved:
            try:
                termios.tcsetattr(saved[0], termios.TCSANOW, saved[1])   # give the terminal back as we found it
            except (termios.error, OSError):
                pass
        for f in (tin, tout):
            if f not in (sys.stdin, sys.stdout):
                f.close()
    if result:
        if result_file:
            with open(result_file, "w") as fh:
                fh.write(result)
        else:
            print(result)
    return result
