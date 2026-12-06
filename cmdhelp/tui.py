"""Interactive TUI: type a command, get live suggestions + explanations."""
import os
import re
import sys

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.completion import Completer, Completion, PathCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.filters import has_completions, completion_is_selected
from prompt_toolkit.formatted_text import ANSI, HTML
from prompt_toolkit.mouse_events import MouseEventType
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, HSplit, Window, FloatContainer, Float
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.styles import Style

from .kb import MODES, PREFIX_CMDS
from .explain import tokenize, split_segments, render_text, render_command, explain, unsupported_long_opts, \
    resolve_sub, man_sub_flags
from .context import Context, suggestions as ctx_suggestions, fill as ctx_fill, render_context
from .kb import mask_secrets

MODE_LABEL = {"min": "MINIMAL", "normal": "NORMAL", "verbose": "VERBOSE"}


class State(object):
    def __init__(self, mode, ctx=None):
        self.mode = mode
        self.ctx = ctx or Context()
        self.view = "explain"     # explain | sheet | help
        self.scroll = 0
        self.on_kb_change = None  # set to app.invalidate once the app exists


def _real_cmd(words):
    i = 0
    while i < len(words) and (words[i] in PREFIX_CMDS or re.match(r"^[A-Za-z_]\w*=", words[i]) or (i > 0 and words[i].startswith("-") and words[0] in PREFIX_CMDS)):
        i += 1
    return (words[i], i) if i < len(words) else (None, i)


class HelperCompleter(Completer):
    def __init__(self, kb, state):
        self.kb = kb
        self.state = state
        self.paths = PathCompleter(expanduser=True)

    def _meta(self, text):
        text = text or ""
        lim = 45 if self.state.mode == "min" else 90
        return text if len(text) <= lim else text[:lim - 1] + "~"

    def get_completions(self, document, complete_event):
        text = document.text_before_cursor
        # only look at the current pipeline segment
        seg_start = max(text.rfind("|"), text.rfind("&&"), text.rfind(";"))
        seg_text = text[seg_start + 1:] if seg_start >= 0 else text
        if seg_start >= 0 and text[seg_start:seg_start + 2] == "&&":
            seg_text = text[seg_start + 2:]
        lead = len(seg_text) - len(seg_text.lstrip())
        seg_text = seg_text.lstrip()
        words = seg_text.split()
        cur = "" if (not seg_text or seg_text.endswith(" ")) else words[-1]
        done = words if cur == "" else words[:-1]
        cmd, cmd_i = _real_cmd(done)
        mode = self.state.mode

        # ---- empty line: what the shell context suggests (last command, exit code, this folder) ----
        if not text.strip():
            kind_tag = {"fix": "fix", "next": "next", "here": "here"}
            for sg in ctx_suggestions(self.state.ctx, self.kb, limit=14):
                yield Completion(sg["cmd"], start_position=0, display=sg["cmd"],
                                 display_meta=self._meta("[%s] %s" % (kind_tag[sg["kind"]], sg["why"])),
                                 style="class:ctx")

        # ---- typing the command name ----
        if cmd is None:
            seen = set()
            names = self.kb.ranked_names(cur)[:60]
            for n in names:
                seen.add(n)
                yield Completion(n, start_position=-len(cur), display=n,
                                 display_meta=self._meta(self.kb.summary(n, "min" if mode == "min" else "normal")))
            # intent search: "compress", "firewall", "dns" ...
            if len(cur) >= 3 and len(names) < 8:
                hits = []
                lc = cur.lower()
                for n in self.kb.rank:
                    s = self.kb.summary(n, "normal").lower()
                    if n not in seen and lc in s:
                        hits.append(n)
                for n in hits[:25]:
                    yield Completion(n, start_position=-len(cur), display="%s" % n,
                                     display_meta=self._meta("[match] " + self.kb.summary(n, "normal")))
            return

        # never block typing on man(1): use what is cached, refresh in the background
        self.kb.enrich_async(cmd, self.state.on_kb_change)

        # ---- your own past lines for this command (works for unknown commands/scripts too) ----
        for line, uses in self.kb.history_matches(os.path.basename(cmd), seg_text, limit=3 if cur.startswith("-") else 6):
            yield Completion(line, start_position=-len(seg_text), display=mask_secrets(line),
                             display_meta=self._meta("[history] used %dx" % uses if uses > 1 else "[history]"),
                             style="class:hist")

        entry = self.kb.get(cmd, man="cached")
        sub_entry_name = None
        positional = [w for w in done[cmd_i + 1:] if not w.startswith("-")]
        if entry and positional and self.kb.has(cmd + "-" + positional[0]):
            sub_entry_name = cmd + "-" + positional[0]
        e = self.kb.get(sub_entry_name, man="cached") if sub_entry_name else entry
        # subcommand documented in the parent's man page (tmux capture-pane): use ITS options
        real_sub = resolve_sub(e, positional[0]) if (e and positional and not sub_entry_name) else None
        sub_flags = man_sub_flags(e, real_sub) if real_sub else None
        if not e:
            for c in self.paths.get_completions(Document(cur, len(cur)), complete_event):
                yield c
            return

        # options the installed version's man page never mentions (None = unknown, check nothing)
        local = None if sub_entry_name else self.kb.longopts(cmd, man="cached")

        def too_new(opt):
            if not local or not opt.startswith("--"):
                return False
            o = opt[2:].split("=", 1)[0]
            b = o[3:] if o.startswith("no-") else o
            return not (o in local or b in local or any(x.startswith(o) for x in local))

        # ---- flags ----
        if cur.startswith("-"):
            used = set(done)
            emitted = set()
            later = []
            for f in (sub_flags or e["flags"]):
                for n in f["names"]:
                    if n.startswith(cur) and n not in emitted:
                        emitted.add(n)
                        disp = n + ((" " + f["arg"]) if f.get("arg") else "")
                        meta = f.get(mode if mode != "verbose" else "normal")
                        comp = dict(text=n + (" " if f.get("arg") else ""), start_position=-len(cur), display=disp)
                        if too_new(n):
                            later.append(Completion(display_meta=self._meta("[not in your %s] %s" % (cmd, meta)),
                                                    style="class:toonew", **comp))
                        else:
                            yield Completion(display_meta=self._meta(meta), style="class:used" if n in used else "", **comp)
                        break
            for c in later:
                yield c
            # bundle building: -xz -> -xzv, -xzf ...
            if re.match(r"^-[a-zA-Z]+$", cur) and len(cur) >= 2:
                have = set(cur[1:])
                # learn likely next letters from the use-case corpus
                weight = {}
                for c in e.get("combos", []):
                    for tok in c["cmd"].split():
                        if tok.startswith("-") and not tok.startswith("--") and set(cur[1:]) <= set(tok[1:]):
                            for ch in tok[1:]:
                                if ch not in have:
                                    weight[ch] = weight.get(ch, 0) + 1
                cands = []
                for f in e["flags"]:
                    for n in f["names"]:
                        if re.match(r"^-[a-zA-Z]$", n) and n[1] not in have:
                            cands.append((-weight.get(n[1], 0), n[1], f))
                            break
                cands.sort(key=lambda x: x[0])
                for w, ch, f in cands:
                    yield Completion(cur + ch, start_position=-len(cur), display=cur + ch,
                                     display_meta=self._meta(("* " if w else "+ ") + f.get(mode if mode != "verbose" else "normal", "")))
            return

        # ---- subcommands (first positional) ----
        subs = e.get("subcommands") or {}
        sub_items = []
        if not positional and subs and not sub_entry_name:
            aliases = e.get("sub_alias") or {}
            for s, d in sorted(subs.items()):
                if not s.startswith(cur):
                    continue
                if not cur and s in aliases:
                    continue          # bare space: canonical names only; aliases show once you type a prefix
                sub_items.append(Completion(s, start_position=-len(cur), display=s, display_meta=self._meta(d), style="class:sub"))
        if cur:                       # typing a word: matching subcommands first
            for c in sub_items:
                yield c
            sub_items = []

        # ---- ready-made combos: filter by keywords typed after the command ----
        keywords = [w.lower() for w in (positional + ([cur] if cur else [])) if not w.startswith("-")]
        flags_typed = [w for w in done[cmd_i + 1:] if w.startswith("-")]
        count = 0
        later = []
        for c in e.get("combos", []):
            hay = (c["cmd"] + " " + c["normal"] + " " + " ".join(c.get("tags", []))).lower()
            if keywords and not all(k in hay for k in keywords):
                continue
            if flags_typed and not all(f in c["cmd"] or all(ch in c["cmd"] for ch in f[1:]) for f in flags_typed):
                continue
            count += 1
            line, filled = ctx_fill(c["cmd"], self.state.ctx)      # real file names from this folder
            meta = c["min"] if mode == "min" else c["normal"]
            bad = [] if sub_entry_name else [t.split("=", 1)[0] for t in tokenize(c["cmd"]) if too_new(t.split("=", 1)[0])]
            if bad:   # still offered, but last and labelled: the example is for a newer version
                later.append(Completion(line, start_position=-len(seg_text), display=line,
                                        display_meta=self._meta("[not in your %s: %s] %s" % (cmd, " ".join(bad), meta)),
                                        style="class:combo class:toonew"))
            else:
                yield Completion(line, start_position=-len(seg_text),     # replace only this pipeline segment
                                 display=line, display_meta=self._meta(("* " if filled else "") + meta),
                                 style="class:combo")
            if count >= 40:
                break
        for c in later:
            yield c
        for c in sub_items:           # bare space: use cases first, then the subcommand list
            yield c
        # ---- related commands: on a bare command, offer sibling tools; picking one jumps to it ----
        if cur == "" and not positional and not flags_typed and not sub_entry_name:
            for rn in (e.get("see") or [])[:8]:
                yield Completion(rn + " ", start_position=-len(seg_text), display=rn,
                                 display_meta=self._meta("[related] " + self.kb.summary(rn, "normal")),
                                 style="class:rel")
        # ---- paths ----
        if cur and ("/" in cur or cur.startswith(".") or cur.startswith("~")):
            for c in self.paths.get_completions(Document(cur, len(cur)), complete_event):
                yield c


def _finish_once(app, result):
    """Exit once. Held or double-pressed Enter/Esc/Ctrl+D queue extra key events that fire after the first
    exit() already set the result, and prompt_toolkit raises on a second exit() ("Return value already set")."""
    fut = getattr(app, "future", None)
    if fut is not None and fut.done():
        return
    app.exit(result=result)


def summary_line(kb, line):
    """'tmux: 25 use cases · 13 options (type -) · 95 subcommands · 21 keys · F3 cheat sheet' for the
    command being typed, so it's obvious there is more than the first screen of suggestions."""
    segs = [x for x, sep in split_segments(tokenize(line)) if x]
    if not segs:
        return ""
    cmd, _ = _real_cmd(segs[-1])
    e = kb.get(cmd, man="cached") if cmd else None
    if not e:
        return ""
    parts = ["%d use cases" % len(e.get("combos", []))]
    if e.get("flags"):
        parts.append("%d options (type -)" % len(e["flags"]))
    subs = e.get("subcommands") or {}
    if subs:
        real = len(set(e.get("sub_alias", {}).get(n, n) for n in subs))
        parts.append("%d subcommands" % real)
    if e.get("keys"):
        parts.append("%d keys" % len(e["keys"]))
    parts.append("F3 cheat sheet")
    return "\033[2m%s: %s\033[0m\n" % (cmd, " \u00b7 ".join(parts))


HELP = """<b>cmdhelp</b>  interactive shell command helper

  Open on an empty line: suggestions from your last command, its exit code and this folder
     ([fix] after a failure, [next] after success, [here] for files in this directory).
     Use cases marked * have real file names from this folder filled in.
  After a command name, your own past lines for it come first ([history]); passwords are masked on screen.
  Type a command name: ranked suggestions (your shell history first, then the top-500 list).
  Type a word that is not a command (e.g. <i>compress</i>, <i>firewall</i>): matching commands.
  After the command:
     <b>-</b>           options with explanations; keep typing letters to build bundles like -xzvf
     <b>space</b>       ready-made combinations (use cases), subcommands
     <b>words</b>       filter combinations: <i>tar exclude</i>, <i>find delete old</i>, <i>tcpdump syn</i>

  <b>Tab / arrows</b>  pick a suggestion          <b>Enter</b>  accept line (or apply highlighted suggestion)
  <b>F2</b>  cycle mode: minimal / normal / verbose
  <b>F3</b>  cheat sheet of the current command      <b>F1</b>  this help
  <b>PgUp/PgDn</b>  scroll the lower pane            <b>Ctrl-C / Esc</b>  quit without output
"""


def run_tui(kb, mode="normal", initial="", result_file=None, ctx=None):
    state = State(mode, ctx)
    completer = HelperCompleter(kb, state)
    buf = Buffer(completer=completer, complete_while_typing=True, multiline=False,
                 document=Document(initial, len(initial)))

    def current_target_line():
        # prompt_toolkit already writes the highlighted completion into the buffer
        cs = buf.complete_state
        return buf.text.strip(), bool(cs and cs.current_completion)

    def lower_text():
        if state.view == "help":
            return HTML(HELP)
        line, preview = current_target_line()
        if not line:
            if state.ctx.last_cmd or ctx_suggestions(state.ctx, kb, limit=1):
                return ANSI(render_context(state.ctx, kb, color=True, limit=10) +
                            "\n\n\033[2mTab/arrows pick a suggestion, or just start typing a command. F1 help.\033[0m")
            top = [n for n, _ in kb.history.most_common(12) if kb.has(n)] or kb.rank[:12]
            return ANSI("\033[2mStart typing a command (F1 for help). Your most used: \033[0m\033[1;36m" + "  ".join(top) + "\033[0m")
        if state.view == "sheet":
            words = line.split()
            cmd, _ = _real_cmd(words)
            if cmd and len(words) > 1 and kb.has(cmd + "-" + words[words.index(cmd) + 1] if words.index(cmd) + 1 < len(words) else ""):
                cmd = cmd + "-" + words[words.index(cmd) + 1]
            if cmd:
                kb.enrich_async(cmd, state.on_kb_change)
            txt = render_command(kb, cmd, state.mode, man="cached") if cmd else ""
        else:
            for seg, sep in split_segments(tokenize(line)):   # warm man flags for every command in the pipeline
                c, _ = _real_cmd(seg)
                if c:
                    kb.enrich_async(c, state.on_kb_change)
            head = ("\033[2mpreview of highlighted suggestion:\033[0m\n" if preview else "")
            head += summary_line(kb, line)
            shown = mask_secrets(line)        # explain the masked text: same meaning, no password on screen twice
            txt = head + "\033[1m$ " + shown + "\033[0m\n\n" + render_text(kb, shown, state.mode, man="cached")
        lines = txt.split("\n")
        state.scroll = max(0, min(state.scroll, len(lines) - 1))
        return ANSI("\n".join(lines[state.scroll:]))

    def toolbar():
        return HTML(" <b>[%s]</b>  F1 help  F2 mode  F3 %s  Tab complete  Enter accept  PgUp/PgDn or wheel scroll  Esc quit  "
                    % (MODE_LABEL[state.mode], "explain" if state.view == "sheet" else "cheat sheet"))

    kbind = KeyBindings()

    @kbind.add("f2")
    @kbind.add("c-t")
    def _(event):
        state.mode = MODES[(MODES.index(state.mode) + 1) % 3]
        state.scroll = 0
        if buf.complete_state:
            buf.start_completion(select_first=False)

    @kbind.add("f3")
    def _(event):
        state.view = "explain" if state.view == "sheet" else "sheet"
        state.scroll = 0

    @kbind.add("f1")
    def _(event):
        state.view = "explain" if state.view == "help" else "help"

    @kbind.add("pagedown")
    def _(event):
        state.scroll += 10

    @kbind.add("pageup")
    def _(event):
        state.scroll = max(0, state.scroll - 10)

    def finish(event, result):
        _finish_once(event.app, result)

    @kbind.add("enter")
    def _(event):
        cs = buf.complete_state
        if cs and cs.current_completion:
            c = cs.current_completion
            is_combo = any(x in (c.style or "") for x in ("combo", "ctx", "hist"))   # whole lines -> prompt
            buf.apply_completion(c)
            if is_combo:   # a whole ready-made line: hand it to the shell prompt
                finish(event, buf.text.strip())
                return
            if not c.text.endswith(" ") and not c.text.endswith("/"):
                buf.insert_text(" ")
            return
        finish(event, buf.text.strip())

    @kbind.add("c-c")
    @kbind.add("escape", eager=True)
    def _(event):
        if buf.complete_state:
            buf.cancel_completion()
        else:
            finish(event, None)

    @kbind.add("c-d")
    def _(event):
        finish(event, None)

    class ScrollControl(FormattedTextControl):
        """Wheel over the explanation pane scrolls it, instead of the terminal scrollback."""
        def mouse_handler(self, mouse_event):
            if mouse_event.event_type == MouseEventType.SCROLL_UP:
                state.scroll = max(0, state.scroll - 3)
            elif mouse_event.event_type == MouseEventType.SCROLL_DOWN:
                state.scroll += 3
            else:
                return super(ScrollControl, self).mouse_handler(mouse_event)
            return None

    input_win = Window(BufferControl(buffer=buf), height=1, get_line_prefix=lambda *a: [("class:prompt", "$ ")])
    lower = Window(ScrollControl(lower_text), wrap_lines=True, height=Dimension(min=6, preferred=20))
    body = FloatContainer(
        content=HSplit([
            input_win,
            Window(height=1, char="-", style="class:line"),
            lower,
            Window(FormattedTextControl(toolbar), height=1, style="class:toolbar"),
        ]),
        floats=[Float(xcursor=True, ycursor=True, content=CompletionsMenu(max_height=14, scroll_offset=1))],
    )
    style = Style.from_dict({
        "prompt": "bold ansigreen", "line": "ansibrightblack", "toolbar": "reverse",
        "completion-menu.completion": "bg:#262626 #d0d0d0",
        "completion-menu.completion.current": "bg:#005f87 #ffffff bold",
        "completion-menu.meta.completion": "bg:#1c1c1c #8a8a8a",
        "completion-menu.meta.completion.current": "bg:#005f87 #ffffff",
        "combo": "#87d7ff", "sub": "#d7af5f", "used": "#6c6c6c", "ctx": "#afd787", "toonew": "#d75f5f", "hist": "#d7afff",
        "rel": "#87afff",
    })

    io_kwargs = {}
    tty_in = tty_out = None
    if result_file or not sys.stdout.isatty():
        try:
            from prompt_toolkit.input import create_input
            from prompt_toolkit.output import create_output
            tty_in = open("/dev/tty", "r")
            tty_out = open("/dev/tty", "w")
            io_kwargs = {"input": create_input(stdin=tty_in), "output": create_output(stdout=tty_out)}
        except (IOError, OSError):
            pass

    app = Application(layout=Layout(body, focused_element=input_win), key_bindings=kbind, style=style,
                      full_screen=False, mouse_support=(os.environ.get("CMDHELP_NOMOUSE") is None),
                      erase_when_done=True, **io_kwargs)
    def on_kb_change():
        """Called from the man-page thread: redraw, and re-run completion so new knowledge
        (descriptions, 'not in your version' marks) shows up without another keystroke."""
        app.invalidate()
        loop = getattr(app, "loop", None)

        def refresh():
            cs = buf.complete_state
            if cs and cs.complete_index is None:          # don't yank a selection out from under the user
                buf.cancel_completion()                   # start_completion is a no-op while a menu is open
                buf.start_completion(select_first=False)
        if loop is not None:
            try:
                loop.call_soon_threadsafe(refresh)
            except RuntimeError:
                pass
    state.on_kb_change = on_kb_change
    if state.ctx.cmd:
        kb.enrich_async(state.ctx.cmd, on_kb_change)     # man data for [fix] suggestions about the last command
    if initial or ctx_suggestions(state.ctx, kb, limit=1):
        buf.start_completion(select_first=False)      # open the menu right away
    result = app.run()
    for f in (tty_in, tty_out):
        if f:
            f.close()
    if result:
        if result_file:
            with open(result_file, "w") as fh:
                fh.write(result)
        else:
            print(result)
    return result
