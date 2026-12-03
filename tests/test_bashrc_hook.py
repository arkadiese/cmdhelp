"""--enable adds a marked block to ~/.bashrc where the global bashrc skips profile.d (Debian/Ubuntu)."""
import os
import tempfile
import unittest
from unittest import mock

import cmdhelp.__main__ as m

RHEL_BASHRC = """# /etc/bashrc
if ! shopt -q login_shell ; then
    for i in /etc/profile.d/*.sh /etc/profile.d/sh.local ; do
        if [ -r "$i" ]; then . "$i"; fi
    done
fi
"""
# Debian's own bash.bashrc never sources profile.d. A Nix install adds a line naming ONE profile.d file.
DEBIAN_BASHRC = """# System-wide .bashrc file for interactive bash(1) shells.
if [ -e '/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh' ]; then
    . '/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh'
fi
PS1='\\u@\\h:\\w\\$ '
"""


class Home(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="cmdhelp-home-")
        self.rc = os.path.join(self.d, ".bashrc")
        env = {"HOME": self.d, "XDG_CONFIG_HOME": os.path.join(self.d, ".config"), "USER": "tester"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        # pretend we are on Debian unless a test says otherwise
        q = mock.patch.object(m, "_bashrc_loads_profile_d", return_value=False)
        q.start()
        self.addCleanup(q.stop)

    def read(self, path=None):
        with open(path or self.rc, "rb") as fh:
            return fh.read().decode("utf-8", "surrogateescape")


class DetectionTest(unittest.TestCase):
    def write(self, text):
        fd, path = tempfile.mkstemp()
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        self.addCleanup(os.unlink, path)
        return path

    def test_rhel_style_loop_detected(self):
        self.assertTrue(m._bashrc_loads_profile_d([self.write(RHEL_BASHRC)]))

    def test_debian_style_not_detected_even_with_nix_line(self):
        self.assertFalse(m._bashrc_loads_profile_d([self.write(DEBIAN_BASHRC)]))

    def test_missing_files_mean_no(self):
        self.assertFalse(m._bashrc_loads_profile_d(["/nonexistent/a", "/nonexistent/b"]))


class HookTest(Home):
    def test_enable_adds_block_and_disable_removes_it(self):
        with open(self.rc, "w") as fh:
            fh.write("alias ll='ls -l'\n")
        m._toggle(True)
        txt = self.read()
        self.assertIn(". /etc/profile.d/cmdhelp.sh", txt)
        self.assertTrue(txt.startswith("alias ll='ls -l'\n"))
        m._toggle(False)
        self.assertEqual(self.read(), "alias ll='ls -l'\n")          # back to exactly what it was

    def test_idempotent(self):
        m._toggle(True)
        m._toggle(True)
        m._toggle(True, "setv")
        self.assertEqual(self.read().count(m._BASHRC_BEGIN), 1)

    def test_block_stays_while_any_feature_is_on(self):
        m._toggle(True)
        m._toggle(True, "setv")
        m._toggle(False)                                              # keys off, setv still on
        self.assertIn(m._BASHRC_BEGIN, self.read())
        m._toggle(False, "setv")
        self.assertNotIn(m._BASHRC_BEGIN, self.read())

    def test_creates_bashrc_when_missing_and_cleans_up(self):
        self.assertFalse(os.path.exists(self.rc))
        m._toggle(True)
        self.assertIn(m._BASHRC_BEGIN, self.read())
        m._toggle(False)
        self.assertEqual(self.read(), "")

    def test_no_trailing_newline_and_non_ascii_survive(self):
        original = u"# caf\u00e9 \u05e9\u05dc\u05d5\u05dd\nexport X=1".encode("utf-8")   # no final newline
        with open(self.rc, "wb") as fh:
            fh.write(original)
        m._toggle(True)
        self.assertTrue(self.read().startswith(original.decode("utf-8")))
        m._toggle(False)
        self.assertEqual(self.read().encode("utf-8", "surrogateescape"), original + b"\n")  # only a newline was added

    def test_invalid_utf8_bytes_round_trip(self):
        original = b"# latin1 \xe9\xe8\nalias a=b\n"
        with open(self.rc, "wb") as fh:
            fh.write(original)
        m._toggle(True)
        m._toggle(False)
        with open(self.rc, "rb") as fh:
            self.assertEqual(fh.read(), original)

    def test_symlinked_bashrc_stays_a_symlink(self):
        real = os.path.join(self.d, "dotfiles-bashrc")
        with open(real, "w") as fh:
            fh.write("echo hi\n")
        os.symlink(real, self.rc)
        m._toggle(True)
        self.assertTrue(os.path.islink(self.rc))
        self.assertIn(m._BASHRC_BEGIN, self.read(real))
        m._toggle(False)
        self.assertTrue(os.path.islink(self.rc))

    def test_permissions_preserved(self):
        with open(self.rc, "w") as fh:
            fh.write("x\n")
        os.chmod(self.rc, 0o600)
        m._toggle(True)
        self.assertEqual(os.stat(self.rc).st_mode & 0o777, 0o600)

    def test_user_edits_around_the_block_are_kept(self):
        m._toggle(True)
        with open(self.rc, "a") as fh:
            fh.write("export AFTER=1\n")
        with open(self.rc, "r+") as fh:
            body = fh.read()
            fh.seek(0)
            fh.write("export BEFORE=1\n" + body)
        m._toggle(False)
        self.assertEqual(self.read().strip().splitlines(), ["export BEFORE=1", "export AFTER=1"])


class RhelUntouchedTest(Home):
    def test_rhel_never_touches_bashrc(self):
        with mock.patch.object(m, "_bashrc_loads_profile_d", return_value=True):
            m._toggle(True)
            m._toggle(True, "setv")
            m._toggle(False)
        self.assertFalse(os.path.exists(self.rc))


if __name__ == "__main__":
    unittest.main()
