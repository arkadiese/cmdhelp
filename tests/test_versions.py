"""Options newer than the installed tool (rsync --fsync on EL8's rsync 3.1.3)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.helpers import kb
import cmdhelp.kb as kbmod
from cmdhelp.kb import KB, man_longopts, merge_man_flags
from cmdhelp.explain import unsupported_long_opts, explain
from cmdhelp.context import Context, suggestions, raw_last_segment, remove_options
from cmdhelp.__main__ import _import_pt

# options an rsync 3.1.3 man page mentions (no --fsync, which arrived in 3.2.4)
OLD_RSYNC = frozenset("verbose archive recursive delete delete-after progress partial compress rsh exclude "
                      "dry-run checksum perms times owner group links info human-readable".split())
GIT = frozenset("version help exec-path html-path man-path info-path paginate no-pager bare git-dir".split())


def fake_longopts(name, man="cached"):
    return {"rsync": OLD_RSYNC, "git": GIT}.get(name) if man != "none" else None


class LongoptsTest(unittest.TestCase):
    def test_extract_from_man_text(self):
        text = "  -r, --recursive  recurse\n  use --no-OPTION to turn off; see also --info=FLAGS and a--b or x--y"
        self.assertEqual(man_longopts(text), {"recursive", "no-OPTION", "info"})

    def test_threshold_and_none_mode(self):
        k = KB()
        k._man_longopts["tiny"] = frozenset({"a", "b"})
        self.assertIsNone(k.longopts("tiny"))          # too few options to judge anything
        self.assertIsNone(k.longopts("rsync", man="none"))

    def test_cache_records_longopts(self):
        d = tempfile.mkdtemp()
        try:
            with mock.patch.object(kbmod, "CACHE_DIR", d), \
                    mock.patch.object(kbmod, "man_path", return_value="/x/rsync.1"), \
                    mock.patch.object(kbmod, "read_man", return_value=" ".join("--" + o for o in OLD_RSYNC)):
                KB().man_flags("rsync")
                with open(os.path.join(d, kbmod.MAN_CACHE_FILE)) as fh:
                    rec = json.load(fh)["cmds"]["rsync"]
                self.assertEqual(set(rec["longopts"]), set(OLD_RSYNC))
                self.assertEqual(KB().longopts("rsync"), OLD_RSYNC)     # from disk, no re-parse needed
        finally:
            shutil.rmtree(d)


@mock.patch.object(KB, "longopts", side_effect=fake_longopts)
class UnsupportedTest(unittest.TestCase):
    def test_flags_too_new(self, _):
        self.assertEqual(unsupported_long_opts(kb(), "rsync", "rsync -r --fsync a/ b/"), ["--fsync"])

    def test_lenient_forms(self, _):
        line = "rsync -av --del --no-perms --delete-after --info=progress2 a b"
        self.assertEqual(unsupported_long_opts(kb(), "rsync", line), [])

    def test_only_that_commands_segment(self, _):
        self.assertEqual(unsupported_long_opts(kb(), "rsync", "ls --color=auto | rsync -a x y"), [])
        self.assertEqual(unsupported_long_opts(kb(), "rsync", "sudo rsync --fsync a b"), ["--fsync"])

    def test_unknown_man_page_checks_nothing(self, _):
        self.assertEqual(unsupported_long_opts(kb(), "tar", "tar --zstd -cf x d"), [])

    def test_explain_marks_red(self, _):
        rows = [r for s in explain(kb(), "rsync -r --fsync src/ dst/", "normal")["segments"] for r in s["rows"]]
        kinds = {t: k for t, k, _ in rows}
        self.assertEqual(kinds["--fsync"], "flag!")
        self.assertEqual(kinds["-r"], "flag")

    def test_subcommands_not_judged_by_parent_man_page(self, _):
        rows = [r for s in explain(kb(), "git commit --amend", "normal")["segments"] for r in s["rows"]]
        self.assertNotIn("flag!", [k for _, k, _ in rows])

    def test_context_fix_keeps_glob_and_quotes(self, _):
        c = Context("cd /x; rsync -r --fsync /aviv/apps/acc/work26/* '/a b/'", 1, "/tmp")
        first = suggestions(c, kb())[0]
        self.assertEqual(first["cmd"], "rsync -r /aviv/apps/acc/work26/* '/a b/'")
        self.assertIn("--fsync", first["why"])
        self.assertIn("rsync --version", [s["cmd"] for s in suggestions(c, kb())])


class RawSegmentTest(unittest.TestCase):
    def test_last_segment_as_typed(self):
        self.assertEqual(raw_last_segment("cd /x; tar -xf a.tgz"), "tar -xf a.tgz")
        self.assertEqual(raw_last_segment("cat f | grep 'a|b' *.log"), "grep 'a|b' *.log")
        self.assertEqual(raw_last_segment("make 2>&1 >log"), "make 2>&1 >log")     # 2>&1 is not a separator
        self.assertEqual(raw_last_segment("cmd &>/dev/null"), "cmd &>/dev/null")
        self.assertEqual(raw_last_segment('echo "x; y" && ls -la'), "ls -la")

    def test_remove_options(self):
        self.assertEqual(remove_options("rsync -r --fsync --info=x a/* b", ["--fsync", "--info"]), "rsync -r a/* b")
        self.assertEqual(remove_options("rsync --fsyncX a", ["--fsync"]), "rsync --fsyncX a")   # whole words only

    def test_typo_fix_keeps_glob(self):
        self.assertEqual(suggestions(Context("sl -la *.log", 127, "/tmp"), kb())[0]["cmd"], "ls -la *.log")


class MergeTest(unittest.TestCase):
    def test_used_for_text_upgraded_on_curated_entries(self):
        base = {"source": "curated+tldr", "flags": [
            {"names": ["-q"], "min": "q", "normal": "Used for: some example.", "verbose": "v"},
            {"names": ["-x"], "min": "x", "normal": "Hand written.", "verbose": "v"}]}
        man = [{"names": ["-q", "--quiet"], "arg": None, "min": "q", "normal": "Suppress output.", "verbose": "Long."},
               {"names": ["-x"], "arg": None, "min": "x", "normal": "From man.", "verbose": "From man."}]
        m = merge_man_flags(base, man)
        self.assertEqual(m["flags"][0]["normal"], "Suppress output.")
        self.assertEqual(m["flags"][1]["normal"], "Hand written.")


HAVE_PT = _import_pt()


@unittest.skipUnless(HAVE_PT, "prompt_toolkit not importable")
@mock.patch.object(KB, "longopts", side_effect=fake_longopts)
@mock.patch.object(KB, "enrich_async", return_value=None)
class CompleterVersionTest(unittest.TestCase):
    def comps(self, text):
        from prompt_toolkit.document import Document
        from prompt_toolkit.completion import CompleteEvent
        from cmdhelp.tui import HelperCompleter, State
        return list(HelperCompleter(kb(), State("normal", Context(None, None, "/nonexistent"))).get_completions(
            Document(text, len(text)), CompleteEvent()))

    def test_too_new_combos_go_last_and_are_labelled(self, *_):
        cs = [c for c in self.comps("rsync ") if "combo" in (c.style or "")]
        idx = [i for i, c in enumerate(cs) if "--fsync" in c.text]
        self.assertTrue(idx, "tldr rsync --fsync example expected in the KB")
        ok = [i for i, c in enumerate(cs) if "toonew" not in (c.style or "")]
        self.assertGreater(min(idx), max(ok))
        self.assertIn("not in your rsync", str(cs[idx[0]].display_meta))

    def test_too_new_flags_labelled(self, *_):
        cs = self.comps("rsync --")
        names = [c.text.strip() for c in cs]
        if "--fsync" in names:
            c = cs[names.index("--fsync")]
            self.assertIn("toonew", c.style)


if __name__ == "__main__":
    unittest.main()
