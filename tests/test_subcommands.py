"""Subcommands from man pages (tmux layout), per-subcommand options, abbreviations, key bindings."""
import os
import sys
import unittest
from unittest import mock

from tests.helpers import kb
from cmdhelp.kb import KB, parse_man_subcommands, merge_man_flags
from cmdhelp.explain import explain, resolve_sub, man_sub_flags, render_text, render_command
from cmdhelp.__main__ import _import_pt

TMUX_MAN = """\
NAME
       tmux - terminal multiplexer

CLIENTS AND SESSIONS
       attach-session [-dErx] [-c working-directory] [-t target-session]
                     (alias: attach)
               If run from outside tmux, create a new client in the current terminal and attach it to target-session.  If
               -d is specified, any other clients attached to the session are detached.

       new-session [-AdDEPX] [-c start-directory] [-s session-name] [-x width] [-y
               height] [shell-command]
                     (alias: new)
               Create a new session with name session-name.  The -A flag makes new-session behave like attach-session if
               session-name already exists.

       kill-server
               Kill the tmux server and clients and destroy all sessions.

WINDOWS AND PANES
       capture-pane [-aepP] [-b buffer-name] [-S start-line] [-t target-pane]
                     (alias: capturep)
               Capture the contents of a pane.  If -p is given, the output goes to stdout.  -S and -E specify the
               starting and ending line numbers.

       even-horizontal
               Panes are spread out evenly from left to right across the window.

OPTIONS
       aggressive-resize [on | off]
               Aggressively resize the chosen window.

       set-option [-aFgopqsuUw] [-t target-pane] option value
                     (alias: set)
               Set a pane option.

HOOKS
       client-attached
               Run when a client is attached.
"""


class ParseSubcommandsTest(unittest.TestCase):
    def test_tmux_layout(self):
        s = parse_man_subcommands(TMUX_MAN)
        self.assertEqual(s["attach-session"]["alias"], "attach")
        self.assertTrue(s["attach-session"]["desc"].startswith("If run from outside tmux"))
        self.assertEqual(s["new-session"]["alias"], "new")              # usage wrapped onto 2 lines
        self.assertEqual(s["new-session"]["desc"], "Create a new session with name session-name.")
        self.assertIn("set-option", s)                                   # real command inside OPTIONS (has flags)

    def test_not_commands(self):
        s = parse_man_subcommands(TMUX_MAN)
        for name in ("aggressive-resize", "client-attached", "even-horizontal"):
            self.assertNotIn(name, s)                                    # option, hook, layout name
        self.assertNotIn("kill-server", s)                               # bare, no alias: conservative skip

    def test_per_subcommand_flags(self):
        flags = dict((f, (arg, txt)) for f, arg, txt in parse_man_subcommands(TMUX_MAN)["capture-pane"]["flags"])
        self.assertEqual(flags["-S"][0], "start-line")
        self.assertIn("starting and ending", flags["-S"][1])
        self.assertIn("goes to stdout", flags["-p"][1])
        self.assertIsNone(flags["-a"][0])

    def test_plain_man_pages_yield_nothing(self):
        text = "OPTIONS\n       -r, --recursive\n              recurse into directories\n"
        self.assertEqual(parse_man_subcommands(text), {})
        for junk in (None, "", "\x00", "a-b [\n" * 50):
            self.assertIsInstance(parse_man_subcommands(junk), dict)

    def test_merge_and_aliases(self):
        base = {"source": "curated", "flags": [], "subcommands": {"attach-session": "curated text"}}
        e = merge_man_flags(base, [], parse_man_subcommands(TMUX_MAN))
        self.assertEqual(e["subcommands"]["attach-session"], "curated text")       # curated wins
        self.assertTrue(e["subcommands"]["attach"].startswith("= attach-session"))
        self.assertEqual(e["sub_alias"]["capturep"], "capture-pane")
        self.assertEqual(base["subcommands"], {"attach-session": "curated text"})  # not mutated


class ResolveTest(unittest.TestCase):
    def entry(self, abbrev):
        return {"subcommands": {"addr": "", "address": "", "route": "", "rule": "", "link": ""},
                "sub_alias": {}, "abbrev_subs": abbrev}

    def test_exact_alias_prefix(self):
        e = merge_man_flags({"source": "curated", "flags": [], "abbrev_subs": True}, [], parse_man_subcommands(TMUX_MAN))
        self.assertEqual(resolve_sub(e, "attach"), "attach-session")
        self.assertEqual(resolve_sub(e, "capture-pane"), "capture-pane")
        self.assertEqual(resolve_sub(e, "a"), "attach-session")

    def test_ambiguity_rules(self):
        self.assertEqual(resolve_sub(self.entry(True), "a"), "addr")            # addr/address: same family
        self.assertIsNone(resolve_sub(self.entry(True), "r"))                   # tmux-style: ambiguous -> no
        self.assertEqual(resolve_sub(self.entry("first"), "r"), "route")        # ip-style: table order
        self.assertIsNone(resolve_sub(self.entry(False), "a"))                  # no abbreviations at all


@mock.patch.object(KB, "man_subs", return_value=parse_man_subcommands(TMUX_MAN))
class ExplainSubTest(unittest.TestCase):
    def rows(self, line):
        return [r for s in explain(kb(), line, "normal", man="cached")["segments"] for r in s.get("rows", [])]

    def test_subcommand_options_not_global_ones(self, _):
        r = dict((t, (k, x)) for t, k, x in self.rows("tmux capture-pane -p -S -100"))
        self.assertIn("goes to stdout", r["-p"][1])
        self.assertIn("starting and ending", r["-S"][1])        # NOT tmux's global -S socket-path
        self.assertEqual(r["-100"], ("arg", "value for -S"))

    def test_alias_and_abbreviation(self, _):
        r = self.rows("tmux a -d -t work")
        self.assertEqual(r[1][1], "sub")
        self.assertIn("attach-session", r[1][2])
        self.assertIn("detached", dict((t, x) for t, _, x in r)["-d"])


class KeysTest(unittest.TestCase):
    def test_tmux_keys_are_hints_not_combos(self):
        e = kb().get("tmux", man="none")
        self.assertTrue(e["keys"])
        self.assertFalse([c for c in e["combos"] if c["cmd"].startswith("<")])

    def test_tldr_keypress_examples_moved_out_everywhere(self):
        k = kb()
        bad = [n for n in k.names[:3000] if any(c["cmd"].startswith("<Ctrl") for c in k.get(n, man="none")["combos"])]
        self.assertEqual(bad, [])

    def test_build_detector(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "build"))
        try:
            from keys import is_keypress
        finally:
            sys.path.pop(0)
        for keyish in ("<Ctrl b><d>", "<Alt Enter>", "<q>", "<F10>", "<Esc>:wq<Enter>"):
            self.assertTrue(is_keypress(keyish), keyish)
        for cmd in ("tmux ls", "<path/to/file>", "cat <file>"):
            self.assertFalse(is_keypress(cmd), cmd)

    def test_rendering(self):
        self.assertIn("Keys inside tmux:", render_text(kb(), "tmux", "normal", color=False, man="none"))
        self.assertNotIn("Keys inside tmux:", render_text(kb(), "tmux ls", "normal", color=False, man="none"))
        self.assertIn("Keys inside tmux:", render_command(kb(), "tmux", "min", color=False, man="none"))


HAVE_PT = _import_pt()


@unittest.skipUnless(HAVE_PT, "prompt_toolkit not importable")
@mock.patch.object(KB, "man_subs", return_value=parse_man_subcommands(TMUX_MAN))
@mock.patch.object(KB, "enrich_async", return_value=None)
class CompleterSubTest(unittest.TestCase):
    def comps(self, text):
        from prompt_toolkit.document import Document
        from prompt_toolkit.completion import CompleteEvent
        from cmdhelp.tui import HelperCompleter, State
        from cmdhelp.context import Context
        return list(HelperCompleter(kb(), State("normal", Context(None, None, "/nonexistent"))).get_completions(
            Document(text, len(text)), CompleteEvent()))

    def test_use_cases_before_subcommands_after_space(self, *_):
        cs = self.comps("tmux ")
        kinds = ["combo" if "combo" in (c.style or "") else "sub" if "sub" in (c.style or "") else "x" for c in cs]
        self.assertEqual(kinds[0], "combo")
        self.assertLess(max(i for i, k in enumerate(kinds) if k == "combo"), min(i for i, k in enumerate(kinds) if k == "sub"))
        self.assertNotIn("capturep", [c.text for c in cs])          # aliases hidden on a bare space

    def test_prefix_finds_subcommand_first(self, *_):
        self.assertEqual(self.comps("tmux cap")[0].text, "capture-pane")

    def test_subcommand_flags(self, *_):
        texts = [c.text.strip() for c in self.comps("tmux capture-pane -")]
        self.assertIn("-p", texts)
        self.assertNotIn("-L", texts)                                # global-only option not offered here

    def test_summary_line(self, *_):
        from cmdhelp.tui import summary_line
        line = summary_line(kb(), "tmux ")
        self.assertIn("use cases", line)
        self.assertIn("subcommands", line)
        self.assertIn("keys", line)


if __name__ == "__main__":
    unittest.main()
