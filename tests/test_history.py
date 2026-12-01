"""History-based suggestions: your own past lines for the command you're typing."""
import io
import os
import sys
import unittest
from unittest import mock

from tests.helpers import kb
from cmdhelp.kb import KB, mask_secrets
from cmdhelp.__main__ import _import_pt
from cmdhelp.context import Context

LINES = ["curl -skv https://host.something/api", "ls -la", "curl -I https://example.com",
         "sudo curl -skv https://host.something/api", "curl", "curl -skv https://other.host/x",
         "curl  -skv   https://host.something/api", "cat x | curl -d @- https://h", "./deploy.sh --env prod"]


def kb_with(lines):
    k = KB()
    k.history_lines = list(lines)
    return k


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.home = os.environ["HOME"]

    def tearDown(self):
        for f in (".bash_history", ".zsh_history"):
            p = os.path.join(self.home, f)
            if os.path.exists(p):
                os.unlink(p)

    def test_formats_and_session_history_last(self):
        with open(os.path.join(self.home, ".bash_history"), "w") as fh:
            fh.write("#1764600000\ncurl -skv https://a.b\nls\n")
        with open(os.path.join(self.home, ".zsh_history"), "w") as fh:
            fh.write(": 1764600000:0;rsync -avh a/ b/\n")
        with mock.patch.dict(os.environ, {"CMDHELP_HISTORY": "curl -I https://now.session\n  tar -tf x.tgz "}):
            k = KB()
        self.assertNotIn("#1764600000", k.history_lines)
        self.assertIn("rsync -avh a/ b/", k.history_lines)
        self.assertEqual(k.history_lines[-2:], ["curl -I https://now.session", "tar -tf x.tgz"])
        self.assertEqual(k.history["tar"], 0)          # session lines don't inflate the file-based ranking


class MatchTest(unittest.TestCase):
    def test_prefix_words_recency_dedupe(self):
        k = kb_with(LINES)
        m = k.history_matches("curl", "curl ")
        self.assertEqual(m[0], ("curl -skv https://host.something/api", 2))   # whitespace-normalised duplicate
        self.assertNotIn("curl", [l for l, _ in m])                             # bare command is useless
        self.assertNotIn("cat x | curl -d @- https://h", [l for l, _ in m])     # different first command
        self.assertEqual([l for l, _ in k.history_matches("curl", "curl -I")], ["curl -I https://example.com"])
        self.assertTrue(all("host" in l for l, _ in k.history_matches("curl", "curl host")))
        self.assertEqual(k.history_matches("curl", "curl zzz"), [])

    def test_sudo_and_scripts(self):
        k = kb_with(LINES)
        self.assertIn("sudo curl -skv https://host.something/api", [l for l, _ in k.history_matches("curl", "curl -s", 10)])
        self.assertEqual(k.history_matches("deploy.sh", "./deploy.sh "), [("./deploy.sh --env prod", 1)])

    def test_limit_and_exact_line_skipped(self):
        k = kb_with(["curl -a %d" % i for i in range(50)])
        self.assertEqual(len(k.history_matches("curl", "curl ", limit=6)), 6)
        self.assertEqual(k.history_matches("curl", "curl ", limit=1)[0][0], "curl -a 49")     # most recent first
        # typing a line exactly doesn't suggest that same line back, but does suggest longer ones
        got = [l for l, _ in k.history_matches("curl", "curl -a 5", 60)]
        self.assertNotIn("curl -a 5", got)
        self.assertEqual(got, ["curl -a 45", "curl -a 35", "curl -a 25", "curl -a 15"])   # word match, newest first


class MaskTest(unittest.TestCase):
    def test_secrets_hidden(self):
        cases = {
            "curl -u admin:S3cret https://x": "curl -u admin:**** https://x",
            'curl -H "Authorization: Bearer abc.def" https://x': 'curl -H "Authorization: Bearer ****" https://x',
            "mysql -uroot -pS3cret db": "mysql -uroot -p**** db",
            "sqlplus system/manager@ORCL": "sqlplus system/****@ORCL",
            "rman target sys/pw@db": "rman target sys/****@db",
            "exp userid=scott/tiger file=x.dmp": "exp userid=scott/**** file=x.dmp",
            "https://bob:pw@host/x": "https://bob:****@host/x",
            'wget "https://x/?token=abc&x=1"': 'wget "https://x/?token=****&x=1"',
            "psql --password=xyz": "psql --password=****",
            "sshpass -p hunter2 ssh h": "sshpass -p **** ssh h",
        }
        for raw, want in cases.items():
            self.assertEqual(mask_secrets(raw), want, raw)

    def test_normal_lines_untouched(self):
        for l in ("sqlplus / as sysdba", "mysql -u root -p db", "tar -czf a/b.tgz dir/", "scp f user@host:/tmp/",
                  "curl -skv https://host.something/api", "ls /var/log/messages", "grep -rn token= src/"):
            self.assertEqual(mask_secrets(l), l, l)


HAVE_PT = _import_pt()


@unittest.skipUnless(HAVE_PT, "prompt_toolkit not importable")
@mock.patch.object(KB, "enrich_async", return_value=None)
class CompleterHistoryTest(unittest.TestCase):
    def comps(self, k, text):
        from prompt_toolkit.document import Document
        from prompt_toolkit.completion import CompleteEvent
        from cmdhelp.tui import HelperCompleter, State
        return list(HelperCompleter(k, State("normal", Context(None, None, "/nonexistent"))).get_completions(
            Document(text, len(text)), CompleteEvent()))

    def test_history_first_and_masked(self, _):
        k = kb_with(LINES + ["curl -u admin:S3cret https://intranet"])
        cs = self.comps(k, "curl ")
        self.assertIn("hist", cs[0].style)
        self.assertEqual(cs[0].text, "curl -u admin:S3cret https://intranet")       # real text is inserted
        self.assertIn("admin:****", str(cs[0].display))                               # masked on screen
        self.assertIn("used 2x", str([c.display_meta for c in cs if "host.something" in c.text][0]))

    def test_with_flag_prefix_and_pipeline(self, _):
        k = kb_with(LINES)
        cs = [c for c in self.comps(k, "curl -I") if "hist" in (c.style or "")]
        self.assertEqual([c.text for c in cs], ["curl -I https://example.com"])
        text = "cat body.json | curl -s"
        c = [c for c in self.comps(k, text) if "hist" in (c.style or "")][0]
        out = text[:len(text) + c.start_position] + c.text
        self.assertTrue(out.startswith("cat body.json | curl -s"), out)

    def test_unknown_command_still_gets_history(self, _):
        k = kb_with(LINES)
        self.assertEqual(self.comps(k, "./deploy.sh ")[0].text, "./deploy.sh --env prod")


class PlainMenuHistoryTest(unittest.TestCase):
    def test_history_first(self):
        import cmdhelp.simplemenu as sm
        items = sm.matching_combos(kb_with(LINES), "curl ", Context(None, None, "/nonexistent", man="none"))
        self.assertEqual(items[0][0], "curl -skv https://host.something/api")
        self.assertTrue(items[0][1].startswith("[history]"))


if __name__ == "__main__":
    unittest.main()
