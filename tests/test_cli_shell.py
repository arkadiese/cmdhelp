"""CLI behaviour and shell integration (syntax + opt-in gating), run as real subprocesses."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import tests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "packaging")


def run(args, env=None, **kw):
    e = dict(os.environ, PYTHONPATH=ROOT, NO_COLOR="1")
    e.update(env or {})
    return subprocess.run([sys.executable, "-m", "cmdhelp"] + args, cwd=ROOT, env=e,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, **kw)


class CLITest(unittest.TestCase):
    def test_version(self):
        from cmdhelp import __version__
        r = run(["-V"])
        self.assertEqual(r.returncode, 0)
        self.assertIn(__version__, r.stdout + r.stderr)

    def test_explain(self):
        r = run(["-e", "tar -xzvf a.tgz"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("-x", r.stdout)
        self.assertNotIn("\x1b[", r.stdout)

    def test_no_color_after_line(self):
        r = run(["-e", "ls -la", "--no-color"], env={"NO_COLOR": ""})
        self.assertNotIn("--no-color", r.stdout)

    def test_explain_from_stdin(self):
        r = run(["-e"], input="grep -rn foo .")
        self.assertIn("-r", r.stdout)

    def test_sheet_modes(self):
        for m in ("min", "normal", "verbose", "v", "1"):
            r = run(["-s", "awk", "-m", m])
            self.assertEqual(r.returncode, 0, (m, r.stderr))
            self.assertIn("awk", r.stdout)

    def test_broken_pipe_is_quiet(self):
        p = subprocess.Popen("%s -m cmdhelp -s tar -m verbose | head -1" % sys.executable, shell=True, cwd=ROOT,
                             env=dict(os.environ, PYTHONPATH=ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        _, err = p.communicate()
        self.assertNotIn(b"Traceback", err)

    def test_enable_disable_marker(self):
        cfg = tempfile.mkdtemp()
        try:
            marker = os.path.join(cfg, "cmdhelp", "enabled")
            self.assertEqual(run(["--enable"], env={"XDG_CONFIG_HOME": cfg}).returncode, 0)
            self.assertTrue(os.path.exists(marker))
            self.assertEqual(run(["--disable"], env={"XDG_CONFIG_HOME": cfg}).returncode, 0)
            self.assertFalse(os.path.exists(marker))
        finally:
            shutil.rmtree(cfg)

    def test_init_output(self):
        for sh in ("bash", "zsh"):
            r = run(["--init", sh])
            self.assertIn("_cmdhelp_widget", r.stdout)
            self.assertIn("_cmdhelp_run()", r.stdout)


@unittest.skipUnless(shutil.which("bash"), "bash missing")
class ShellSnippetTest(unittest.TestCase):
    def test_syntax(self):
        subprocess.check_call(["bash", "-n", os.path.join(PKG, "cmdhelp.bash")])
        subprocess.check_call(["sh", "-n", os.path.join(PKG, "cmdhelp.sh")])
        if shutil.which("zsh"):
            subprocess.check_call(["zsh", "-n", os.path.join(PKG, "cmdhelp.zsh")])
        init = run(["--init", "bash"]).stdout
        subprocess.run(["bash", "-n"], input=init, universal_newlines=True, check=True)

    def test_bindings_include_fallback_key(self):
        with open(os.path.join(PKG, "cmdhelp.bash")) as fh:
            self.assertIn('\\C-xh', fh.read())
        with open(os.path.join(PKG, "cmdhelp.zsh")) as fh:
            self.assertIn("^Xh", fh.read())


@unittest.skipUnless(shutil.which("bash"), "bash missing")
class ProfileGatingTest(unittest.TestCase):
    """profile.d hook must do nothing unless the user (or admin) opted in."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        # relocate /usr/share/cmdhelp and /etc/cmdhelp paths into a temp tree
        share = os.path.join(self.tmp, "share")
        os.makedirs(share)
        shutil.copy(os.path.join(PKG, "cmdhelp.bash"), share)
        shutil.copy(os.path.join(ROOT, "cmdhelp", "data", "setv.bash"), share)
        with open(os.path.join(PKG, "cmdhelp.sh")) as fh:
            hook = fh.read().replace("/usr/share/cmdhelp", share).replace("/etc/cmdhelp", os.path.join(self.tmp, "etc"))
        self.hook = os.path.join(self.tmp, "hook.sh")
        with open(self.hook, "w") as fh:
            fh.write(hook)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def setv_loaded(self, extra_env=None):
        return self.loaded(extra_env, probe="_setv_prompt")

    def loaded(self, extra_env=None, probe="_cmdhelp_widget"):
        """Source the hook in an interactive bash attached to a pty (the hook requires a tty)."""
        import pty
        master, slave = pty.openpty()
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TERM": "dumb"}
        env.update(extra_env or {})
        script = '. "%s"; if type %s >/dev/null 2>&1; then echo LOADED >&3; else echo NOT >&3; fi' % (self.hook, probe)
        r, w = os.pipe()
        p = subprocess.Popen(["bash", "--norc", "--noprofile", "-i", "-c", "exec 3>&%d; %s" % (w, script)],
                             stdin=slave, stdout=slave, stderr=slave, env=env, pass_fds=(w,))
        os.close(slave)
        os.close(w)
        out = os.read(r, 100).decode()
        p.wait(10)
        os.close(r)
        os.close(master)
        return out.strip() == "LOADED"

    def probe(self, script, extra_env=None):
        """Run `script` in an interactive bash on a pty; whatever it writes to fd 3 is returned."""
        import pty
        master, slave = pty.openpty()
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TERM": "dumb"}
        env.update(extra_env or {})
        r, w = os.pipe()
        p = subprocess.Popen(["bash", "--norc", "--noprofile", "-i", "-c", "exec 3>&%d; %s" % (w, script)],
                             stdin=slave, stdout=slave, stderr=slave, env=env, pass_fds=(w,))
        os.close(slave)
        os.close(w)
        out = os.read(r, 200).decode()
        p.wait(10)
        os.close(r)
        os.close(master)
        return out.strip()

    def enable_keys(self):
        os.makedirs(os.path.join(self.home, ".config", "cmdhelp"))
        open(os.path.join(self.home, ".config", "cmdhelp", "enabled"), "w").close()

    def test_sourced_twice_loads_once(self):
        """Debian/Ubuntu login shells run the hook from /etc/profile AND from ~/.bashrc."""
        self.enable_keys()
        share = os.path.join(self.tmp, "share")
        with open(os.path.join(share, "cmdhelp.bash"), "a") as fh:      # count real loads in the temp copy
            fh.write("\n_LOADS=$(( ${_LOADS:-0} + 1 ))\n")
        out = self.probe('. "%s"; . "%s"; . "%s"; echo "n=$_LOADS" >&3' % (self.hook, self.hook, self.hook))
        self.assertEqual(out, "n=1")

    def test_load_guard_is_not_exported(self):
        """A child shell must load afresh (functions don't survive exec), so the mark can't be exported."""
        self.enable_keys()
        out = self.probe('. "%s"; bash -c \'echo "child=[${_CMDHELP_LOADED_KEYS:-}]" >&3\' 3>&3' % self.hook)
        self.assertEqual(out, "child=[]")

    def test_source_after_enable_still_loads(self):
        """cmdhelp --enable tells the user to `source` the hook: it must work in a shell that already ran it."""
        out = self.probe('. "%s"; mkdir -p "$HOME/.config/cmdhelp"; : > "$HOME/.config/cmdhelp/enabled"; '
                         '. "%s"; if type _cmdhelp_widget >/dev/null 2>&1; then echo LOADED >&3; else echo NOT >&3; fi'
                         % (self.hook, self.hook))
        self.assertEqual(out, "LOADED")

    def test_setv_leaves_default_ps1_alone_at_load(self):
        """Login shells load setv from /etc/profile BEFORE /etc/bashrc sets the real prompt, and RHEL's
        /etc/bashrc only replaces PS1 while it is still bash's default. Touching it at load left users
        with a bare '-bash-4.2#' prompt."""
        setv = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cmdhelp", "data", "setv.bash")
        out = self.probe('PS1="\\s-\\v\\$ "; D="$PS1"; . "%s"; [ "$PS1" = "$D" ] && echo SAME >&3 || echo "CHANGED:$PS1" >&3' % setv)
        self.assertEqual(out, "SAME")

    def test_setv_adds_prefix_by_first_prompt(self):
        setv = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cmdhelp", "data", "setv.bash")
        out = self.probe('. "%s"; PS1="[\\u] "; _setv_prompt; case "$PS1" in *_SETV_SEG*) echo WRAPPED >&3;; *) echo "NO:$PS1" >&3;; esac' % setv)
        self.assertEqual(out, "WRAPPED")        # a PS1 set AFTER loading (e.g. by /etc/bashrc) still gets the prefix

    def test_default_off(self):
        self.assertFalse(self.loaded())

    def test_user_marker(self):
        os.makedirs(os.path.join(self.home, ".config", "cmdhelp"))
        open(os.path.join(self.home, ".config", "cmdhelp", "enabled"), "w").close()
        self.assertTrue(self.loaded())

    def test_env_enable(self):
        self.assertTrue(self.loaded({"CMDHELP_ENABLE": "1"}))

    def test_admin_enable_all(self):
        os.makedirs(os.path.join(self.tmp, "etc"))
        open(os.path.join(self.tmp, "etc", "enable-all"), "w").close()
        self.assertTrue(self.loaded())

    def test_setv_is_a_separate_opt_in(self):
        os.makedirs(os.path.join(self.home, ".config", "cmdhelp"))
        open(os.path.join(self.home, ".config", "cmdhelp", "enabled"), "w").close()
        self.assertTrue(self.loaded())
        self.assertFalse(self.setv_loaded())                     # keys on, setv still off
        open(os.path.join(self.home, ".config", "cmdhelp", "setv"), "w").close()
        self.assertTrue(self.setv_loaded())
        self.assertFalse(self.setv_loaded({"CMDHELP_DISABLE": "1"}))

    def test_disable_wins(self):
        self.assertFalse(self.loaded({"CMDHELP_ENABLE": "1", "CMDHELP_DISABLE": "1"}))


class VersionStampTest(unittest.TestCase):
    """The .pyz inside a package must report the package (tag) version, not the hard-coded source one."""

    def test_pyz_reports_stamped_version_and_short_flag(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, os.path.join(root, "build", "make_pyz.py"), "7.8.9"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(out.returncode, 0, out.stdout)
        pyz = os.path.join(root, "dist", "cmdhelp.pyz")
        for flag in ("-V", "-v", "--version"):
            r = subprocess.run([sys.executable, pyz, flag], stdout=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(r.stdout.strip(), "cmdhelp 7.8.9", flag)
        subprocess.run([sys.executable, os.path.join(root, "build", "make_pyz.py")], stdout=subprocess.PIPE)  # restore


if __name__ == "__main__":
    unittest.main()


def _pty_shell(argv, script, env, timeout=15):
    """Run `script` in an interactive shell that owns a real controlling terminal (like a user's
    session, so </dev/tty works). Returns the shell's exit status."""
    import pty
    import select
    pid, master = pty.fork()
    if pid == 0:                                   # child: becomes session leader with the pty as ctty
        try:
            os.execvpe(argv[0], argv + [script], env)
        finally:
            os._exit(127)
    deadline = time.time() + timeout
    status = None
    try:
        while time.time() < deadline:              # drain output so the shell never blocks
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    os.read(master, 4096)
                except OSError:                    # EIO: the shell closed the terminal (exited)
                    pass
            done, st = os.waitpid(pid, os.WNOHANG)
            if done:
                status = st
                break
        if status is None:                         # hung: kill and report
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            return -1
        return os.WEXITSTATUS(status) if os.WIFEXITED(status) else -1
    finally:
        os.close(master)


class WidgetContextTest(unittest.TestCase):
    """The real widget must hand last command, exit status and current line to the helper via the
    ENVIRONMENT, never on the command line (argv is visible to every user in `ps`)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "seen")
        self.env = {"HOME": self.tmp, "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TERM": "dumb",
                    "HISTFILE": os.path.join(self.tmp, "hist"), "OUT": self.out}
        # stub replaces the real helper: records what it received
        self.stub = ('_cmdhelp_run() { { printf "ARGV:%s\\n" "$*"; env | grep "^CMDHELP_"; } > "$OUT"; '
                     'printf "picked line" > "${2}"; }; ')

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def seen(self):
        with open(self.out) as fh:
            return fh.read()

    def check(self, text):
        self.assertIn("CMDHELP_LAST_STATUS=2", text)
        self.assertIn("CMDHELP_LAST_CMD=tar -xzf secret-pass.tgz", text)
        self.assertIn("CMDHELP_LINE=half typed", text)
        self.assertIn("CMDHELP_HISTORY=", text)                   # this session's history is handed over
        self.assertIn("CMDHELP_SHELL=", text)
        self.assertIn("tar -xzf secret-pass.tgz", text.split("CMDHELP_HISTORY=", 1)[1])
        argv = [l for l in text.splitlines() if l.startswith("ARGV:")][0]
        self.assertNotIn("secret-pass", argv)        # last command NOT on argv
        self.assertNotIn("half typed", argv)

    def test_bash(self):
        snippet = os.path.join(PKG, "cmdhelp.bash")
        script = ('set -o history; . "%s" 2>/dev/null; %s history -s "tar -xzf secret-pass.tgz"; '
                  'READLINE_LINE="half typed"; (exit 2); _cmdhelp_widget; '
                  '[ "$READLINE_LINE" = "picked line" ] && exit 0 || exit 9' % (snippet, self.stub))
        rc = _pty_shell(["bash", "--norc", "--noprofile", "-i", "-c"], script, self.env)
        self.check(self.seen())
        self.assertEqual(rc, 0, "picked line was not put back into READLINE_LINE")

    @unittest.skipUnless(shutil.which("zsh"), "zsh missing")
    def test_zsh(self):
        snippet = os.path.join(PKG, "cmdhelp.zsh")
        # zle widgets can't be invoked outside the line editor, so call the function body directly
        script = ('. "%s" 2>/dev/null; %s print -s "tar -xzf secret-pass.tgz"; zle() { :; }; '
                  'BUFFER="half typed"; (exit 2); _cmdhelp_widget; '
                  '[[ "$BUFFER" == "picked line" ]] && exit 0 || exit 9' % (snippet, self.stub))
        rc = _pty_shell(["zsh", "-f", "-i", "-c"], script, self.env)
        self.check(self.seen())
        self.assertEqual(rc, 0)


class PackagedSnippetSyncTest(unittest.TestCase):
    def test_packaging_files_match_generator(self):
        for sh in ("bash", "zsh"):
            gen = run(["--init-static", sh]).stdout
            with open(os.path.join(PKG, "cmdhelp." + sh)) as fh:
                self.assertEqual(fh.read(), gen, "packaging/cmdhelp.%s is stale: python3 -m cmdhelp --init-static %s > packaging/cmdhelp.%s" % (sh, sh, sh))


class ContextCLITest(unittest.TestCase):
    def test_explain_with_context(self):
        r = run(["-e", "--context"], env={"CMDHELP_LAST_CMD": "systemctl restart nginx", "CMDHELP_LAST_STATUS": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("systemctl", r.stdout)
        self.assertIn("exit 1", r.stdout)
        self.assertIn("journalctl -xeu nginx", r.stdout)

    def test_context_alone(self):
        r = run(["--context"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Here:", r.stdout)
