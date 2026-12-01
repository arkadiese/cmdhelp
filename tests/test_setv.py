"""setv (read-based variables with a prompt line) and the names-only bridges into cmdhelp."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import tests
from tests.helpers import kb
from cmdhelp.context import Context, suggestions
from cmdhelp.explain import render_text
from cmdhelp.kb import setv_vars

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETV = os.path.join(ROOT, "cmdhelp", "data", "setv.bash")


@unittest.skipUnless(shutil.which("bash"), "bash missing")
class SetvInRealBashTest(unittest.TestCase):
    """Drive setv interactively on a terminal: no echo, masked line, $? kept, history clean, TTL."""

    def test_all_promises(self):
        sys.path.insert(0, os.path.join(ROOT, "packaging"))
        try:
            import setvtest
        finally:
            sys.path.pop(0)
        self.assertEqual(setvtest.main(SETV), 0)

    def test_syntax_and_noninteractive_noop(self):
        subprocess.check_call(["bash", "-n", SETV])
        # sourced by a script (non-interactive): defines nothing, touches no PROMPT_COMMAND
        out = subprocess.check_output(["bash", "-c", '. "%s"; type setv >/dev/null 2>&1 && echo LOADED; echo "PC=$PROMPT_COMMAND"' % SETV],
                                      universal_newlines=True)
        self.assertNotIn("LOADED", out)
        self.assertIn("PC=\n", out)


class SetvVarsTest(unittest.TestCase):
    def test_parse(self):
        self.assertIsNone(setv_vars({}))
        self.assertIsNone(setv_vars({"CMDHELP_SETV": "-"}))                  # setv not loaded
        self.assertEqual(setv_vars({"CMDHELP_SETV": ""}), {})                # loaded, nothing set
        self.assertEqual(setv_vars({"CMDHELP_SETV": "DBPASS:s DBUSER:p bad-name:s"}), {"DBPASS": "s", "DBUSER": "p"})


def ctx_cmds(line, env):
    with mock.patch.dict(os.environ, env):
        return [s["cmd"] for s in suggestions(Context(line, 0, "/nonexistent", man="none"), kb())]


class SecretInHistoryTest(unittest.TestCase):
    def test_bash_widget(self):
        c = ctx_cmds("mysqldump -uroot -pS3cret appdb | gzip > a.gz", {"CMDHELP_SHELL": "bash", "CMDHELP_SETV": ""})
        self.assertEqual(c[0], "history -d $((HISTCMD-1))")
        self.assertEqual(c[1], "setv -sl DBPASS")
        self.assertEqual(c[2], 'MYSQL_PWD="${DBPASS}" mysqldump -uroot appdb | gzip > a.gz')

    def test_explain_offset_and_no_setv(self):
        c = ctx_cmds("curl -H 'Authorization: Bearer abc.def' https://api/x",
                     {"CMDHELP_SHELL": "bash", "CMDHELP_ORIGIN": "explain", "CMDHELP_SETV": "-"})
        self.assertEqual(c[0], "history -d $((HISTCMD-2))")                  # `??` is the newest entry
        self.assertEqual(c[1], "read -rsp 'Password: ' SECRET; echo")         # setv not loaded
        self.assertEqual(c[2], 'curl -H "Authorization: Bearer ${SECRET}" https://api/x')   # quotes switched so it expands

    def test_zsh_and_oracle(self):
        c = ctx_cmds("sqlplus scott/tiger@ORCL @report.sql", {"CMDHELP_SHELL": "zsh"})
        self.assertNotIn("history -d", " ".join(c))                          # bash-only fix
        self.assertIn("sqlplus scott/${DBPASS}@ORCL @report.sql", c)

    def test_unsafe_quoting_is_skipped(self):
        # the secret sits inside single quotes that also hold a literal $x: switching to double quotes
        # would change the command, so no rewrite is offered (the history fix still is)
        c = ctx_cmds("""curl -H 'Authorization: Bearer abc.def $x' https://x""", {"CMDHELP_SHELL": "bash"})
        self.assertFalse([x for x in c if "${SECRET}" in x])
        self.assertIn("history -d $((HISTCMD-1))", c)

    def test_no_secret_no_rule(self):
        self.assertNotIn("history -d $((HISTCMD-1))", ctx_cmds("ls -la", {"CMDHELP_SHELL": "bash"}))
        self.assertNotIn("history -d $((HISTCMD-1))", ctx_cmds("sqlplus / as sysdba", {"CMDHELP_SHELL": "bash"}))

    def test_the_secret_itself_never_appears_in_suggestions(self):
        c = ctx_cmds("mysql -uroot -pS3cret db; curl -u a:pw2 https://x", {"CMDHELP_SHELL": "bash", "CMDHELP_SETV": ""})
        self.assertFalse([x for x in c if "S3cret" in x or "pw2" in x])


class ExplainSetvTest(unittest.TestCase):
    def test_annotations(self):
        with mock.patch.dict(os.environ, {"CMDHELP_SETV": "DBPASS:s DBUSER:p"}):
            out = render_text(kb(), "PGPASSWORD=$DBPASS psql -U ${DBUSER} app", "normal", color=False, man="none")
        self.assertIn("$DBPASS is a setv secret", out)
        self.assertIn("$DBUSER is set via setv", out)
        with mock.patch.dict(os.environ, {"CMDHELP_SETV": "-"}):
            self.assertNotIn("setv", render_text(kb(), "echo $DBPASS", "normal", color=False, man="none"))


class PackagingTest(unittest.TestCase):
    def test_enable_disable_setv(self):
        cfg = tempfile.mkdtemp()
        try:
            env = dict(os.environ, PYTHONPATH=ROOT, XDG_CONFIG_HOME=cfg)
            subprocess.check_call([sys.executable, "-m", "cmdhelp", "--enable", "setv"], env=env, stdout=subprocess.DEVNULL)
            self.assertTrue(os.path.exists(os.path.join(cfg, "cmdhelp", "setv")))
            self.assertFalse(os.path.exists(os.path.join(cfg, "cmdhelp", "enabled")))     # keys stay as they were
            subprocess.check_call([sys.executable, "-m", "cmdhelp", "--disable", "setv"], env=env, stdout=subprocess.DEVNULL)
            self.assertFalse(os.path.exists(os.path.join(cfg, "cmdhelp", "setv")))
        finally:
            shutil.rmtree(cfg)

    def test_init_setv_is_the_shipped_file(self):
        out = subprocess.check_output([sys.executable, "-m", "cmdhelp", "--init", "setv"],
                                      env=dict(os.environ, PYTHONPATH=ROOT))
        with open(SETV, "rb") as fh:
            self.assertEqual(out, fh.read())

    def test_spec_and_profile(self):
        with open(os.path.join(ROOT, "packaging", "cmdhelp.spec")) as fh:
            self.assertIn("%{_datadir}/cmdhelp/setv.bash", fh.read())
        with open(os.path.join(ROOT, "packaging", "cmdhelp.sh")) as fh:
            prof = fh.read()
        self.assertIn("/usr/share/cmdhelp/setv.bash", prof)
        self.assertIn("cmdhelp/setv", prof)


if __name__ == "__main__":
    unittest.main()
