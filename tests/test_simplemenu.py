"""Plain-terminal menu (EL6 / Python < 3.6 fallback)."""
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from tests.helpers import kb
import cmdhelp.simplemenu as sm
import cmdhelp.__main__ as cm
from cmdhelp.context import Context


class FakeTTY(io.StringIO):
    def isatty(self):
        return False

    def close(self):           # the menu closes the tty it opened; keep the buffer readable for asserts
        pass


def run(answers, initial="", ctx=None):
    tin, tout = FakeTTY(answers), FakeTTY()
    with mock.patch.object(sm, "_open_tty", return_value=(tin, tout)):
        res = sm.run_simple(kb(), "normal", initial, None, ctx or Context(None, None, "/nonexistent"))
    return res, tout.getvalue()


class SimpleMenuTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        open(os.path.join(self.d, "backup-2026-12-01.tgz"), "w").close()

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_pick_context_fix(self):
        with mock.patch.object(sys, "stdout", io.StringIO()):
            res, out = run("1\n", ctx=Context("tar -xzf backup.tgz", 2, self.d, man="none"))
        self.assertEqual(res, "file backup.tgz")
        self.assertIn("exit 2: fatal error", out)

    def test_keywords_then_pick_filled_combo(self):
        with mock.patch.object(sys, "stdout", io.StringIO()):
            res, out = run("1\n", initial="tar extract", ctx=Context(None, None, self.d, man="none"))
        self.assertEqual(res, "tar -xzvf backup-2026-12-01.tgz")

    def test_enter_keeps_line_and_q_quits(self):
        with mock.patch.object(sys, "stdout", io.StringIO()):
            self.assertEqual(run("\n", initial="ls -la")[0], "ls -la")
            self.assertIsNone(run("q\n", initial="ls -la")[0])
            self.assertIsNone(run("", initial="ls -la")[0])          # EOF

    def test_free_text_refines(self):
        with mock.patch.object(sys, "stdout", io.StringIO()):
            res, out = run("exclude\n1\n", initial="tar")
        self.assertIn("--exclude", res)

    def test_result_file(self):
        f = os.path.join(self.d, "res")
        tin, tout = FakeTTY("1\n"), FakeTTY()
        with mock.patch.object(sm, "_open_tty", return_value=(tin, tout)):
            sm.run_simple(kb(), "normal", "", f, Context("tar -xzf backup.tgz", 2, self.d, man="none"))
        with open(f) as fh:
            self.assertEqual(fh.read(), "file backup.tgz")

    def test_too_new_options_last(self):
        old = frozenset("verbose archive recursive delete progress partial compress rsh exclude dry-run".split())
        with mock.patch.object(type(kb()), "longopts", side_effect=lambda n, man="cached": old if n == "rsync" else None):
            items = sm.matching_combos(kb(), "rsync ", Context(None, None, "/nonexistent", man="none"), limit=200)
        flags = [why.startswith("[not in your rsync") for _, why in items]
        self.assertIn(True, flags)
        self.assertEqual(flags, sorted(flags))          # all good ones first, too-new ones last


class FallbackSelectionTest(unittest.TestCase):
    def test_old_python_uses_plain_menu(self):
        with mock.patch.object(sys, "version_info", (3, 4, 10)):
            self.assertFalse(cm._import_pt())

    def test_env_forces_plain_menu(self):
        with mock.patch.dict(os.environ, {"CMDHELP_SIMPLE": "1"}):
            self.assertFalse(cm._import_pt())


class SpecTest(unittest.TestCase):
    def test_el6_shell_requirement(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "packaging", "cmdhelp.spec")) as fh:
            spec = fh.read()
        self.assertIn("Requires:       /bin/sh", spec)
        self.assertIn("__requires_exclude ^/usr/bin/sh$", spec)


if __name__ == "__main__":
    unittest.main()
