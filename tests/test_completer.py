import unittest
from unittest import mock

from tests.helpers import kb
from cmdhelp.__main__ import _import_pt

HAVE_PT = _import_pt()
if HAVE_PT:
    from prompt_toolkit.document import Document
    from prompt_toolkit.completion import CompleteEvent
    from cmdhelp.tui import HelperCompleter, State
import cmdhelp.kb as kbmod


@unittest.skipUnless(HAVE_PT, "prompt_toolkit not importable")
class CompleterTest(unittest.TestCase):
    def setUp(self):
        # typing must never touch man(1)
        self.p = [mock.patch.object(kbmod, "read_man", side_effect=AssertionError("man rendered on typing path")),
                  mock.patch.object(kbmod.KB, "enrich_async", return_value=None)]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()

    def comps(self, text, mode="normal"):
        c = HelperCompleter(kb(), State(mode))
        return list(c.get_completions(Document(text, len(text)), CompleteEvent()))

    def apply(self, text, comp):
        cut = len(text) + comp.start_position
        return text[:cut] + comp.text

    def test_command_names(self):
        texts = [c.text for c in self.comps("tcp")]
        self.assertIn("tcpdump", texts)

    def test_intent_search(self):
        texts = [c.text for c in self.comps("compress")]
        self.assertTrue({"gzip", "xz", "zstd", "bzip2"} & set(texts), texts[:20])

    def test_flags_with_meta(self):
        cs = self.comps("tar -")
        texts = [c.text.strip() for c in cs]
        self.assertIn("-x", texts)
        self.assertTrue(all(c.display_meta for c in cs))

    def test_bundle_learns_next_letter(self):
        cs = self.comps("tar -xz")
        bundles = [c.text for c in cs if c.text.startswith("-xz") and len(c.text) == 4]
        self.assertTrue(bundles[0] in ("-xzv", "-xzf"), bundles[:5])

    def test_related_commands_jump(self):
        cs = [c for c in self.comps("lpstat ") if "rel" in (c.style or "")]
        names = [c.text.strip() for c in cs]
        self.assertTrue({"lpadmin", "cancel"} <= set(names), names)
        self.assertEqual(self.apply("lpstat ", cs[0]).split()[0], names[0])   # jumps to the sibling

    def test_related_suppressed_when_typing_flag(self):
        self.assertFalse([c for c in self.comps("lpstat -") if "rel" in (c.style or "")])

    def test_combo_keyword_filter_replaces_whole_line(self):
        text = "tar exclude"
        cs = [c for c in self.comps(text) if "combo" in (c.style or "")]
        self.assertTrue(cs)
        self.assertIn("--exclude", self.apply(text, cs[0]))
        self.assertTrue(self.apply(text, cs[0]).startswith("tar "))

    def test_combo_in_pipeline_keeps_left_side(self):
        text = "cat access.log | grep top"
        cs = [c for c in self.comps(text) if "combo" in (c.style or "")]
        self.assertTrue(cs)
        out = self.apply(text, cs[0])
        self.assertTrue(out.startswith("cat access.log | grep"), out)

    def test_subcommands(self):
        texts = [c.text for c in self.comps("systemctl ")]
        self.assertIn("restart", texts)

    def test_modes_change_meta_length(self):
        mn = self.comps("tar -", "min")[0].display_meta
        nm = self.comps("tar -", "normal")[0].display_meta
        self.assertLessEqual(len(str(mn)), len(str(nm)))

    def test_sudo_prefix(self):
        texts = [c.text.strip() for c in self.comps("sudo tcpdump -")]
        self.assertIn("-i", texts)

    def test_unknown_command_falls_back_to_paths(self):
        self.comps("nope-nope ./")   # must not raise





@unittest.skipUnless(HAVE_PT, "prompt_toolkit not importable")
class FinishOnceTest(unittest.TestCase):
    def test_second_exit_is_ignored(self):
        """Two queued Enter presses must not raise 'Return value already set' (seen on Python 3.6 over ssh)."""
        from prompt_toolkit.application import Application
        from cmdhelp.tui import _finish_once
        from cmdhelp import _vendor  # noqa: F401  (vendored path)
        import asyncio
        app = Application()
        loop = asyncio.new_event_loop()
        app.future = loop.create_future()
        _finish_once(app, "first")
        _finish_once(app, "second")                       # would raise before the guard
        self.assertEqual(app.future.result(), "first")
        loop.close()

