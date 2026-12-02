"""Drive setv in a real interactive bash on a terminal and check its promises.

    python3 packaging/setvtest.py /usr/share/cmdhelp/setv.bash

Python 3.4 compatible (EL6). Exit 0 = all checks passed.
"""
import os
import pty
import re
import select
import sys
import tempfile
import time

SECRET = "hunter2-Zq9"


class Shell(object):
    def __init__(self, setv_path):
        self.tmp = tempfile.mkdtemp()
        self.hist = os.path.join(self.tmp, "hist")
        # Seed one old line, like a real ~/.bash_history. bash 4.1's `history -a` appends nothing
        # when every line in memory is from this session (it tests `<`, bash 4.2+ tests `<=`).
        with open(self.hist, "w") as fh:
            fh.write("true\n")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.tmp, "TERM": "xterm",
               "LANG": "en_US.UTF-8", "HISTFILE": self.hist, "COLUMNS": "200"}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.execvpe("bash", ["bash", "--norc", "--noprofile", "-i"], env)
        self.buf = b""
        self.send("PS1='SV$ '; set -o history; source %s; echo LOADED\n" % setv_path)
        self.expect("LOADED")

    def send(self, s):
        os.write(self.fd, s.encode() if isinstance(s, str) else s)

    def read(self, seconds):
        end, got = time.time() + seconds, b""
        while time.time() < end:
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    chunk = os.read(self.fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                got += chunk
        self.buf += got
        return got.decode("utf-8", "replace")

    def expect(self, text, timeout=5):
        end, seen = time.time() + timeout, ""
        while time.time() < end:
            seen += self.read(0.2)
            if text in seen:
                return seen
        raise AssertionError("timed out waiting for %r; got: %r" % (text, seen[-400:]))

    def run(self, cmd, until="SV$ ", timeout=5):
        self.send(cmd + "\n")
        return self.expect(until, timeout)

    def close(self):
        try:
            self.send("exit\n")
            self.read(0.5)
            os.kill(self.pid, 9)
        except OSError:
            pass
        try:
            os.waitpid(self.pid, 0)
        except OSError:
            pass


def say(text):
    """Print ASCII-safely: Python 3.4 on EL6 with LANG=C can't encode the mask glyphs to stdout."""
    sys.stdout.write(text.encode("ascii", "backslashreplace").decode("ascii") + "\n")
    sys.stdout.flush()


def annotate(title, text):
    """GitHub turns this into a public annotation (the runner reads docker's stdout)."""
    msg = text[-1500:].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    say("::error title=%s::%s" % (title, msg))


def strip(s):
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", s).replace("\r", "")


def main(path):
    sh = Shell(path)
    results = []

    state = {"bash": "?"}

    def check(name, ok, detail=""):
        results.append(ok)
        say("%-46s %s%s" % (name, "OK" if ok else "FAILED", "" if ok else "   " + detail[-300:]))
        if not ok:
            annotate("setv check failed", "bash %s: %s\n%s" % (state["bash"], name, detail))

    try:
        ver = strip(sh.run("echo V=${BASH_VERSINFO[0]}.${BASH_VERSINFO[1]}"))
        state["bash"] = re.search(r"V=(\d+\.\d+)", ver).group(1)
        say("bash " + state["bash"])

        sh.send("setv -sl DBPASS\n")
        sh.expect("DBPASS: ")
        sh.send(SECRET + "\n")
        out = strip(sh.expect("SV$ "))
        check("secret is not echoed", SECRET not in out, out)
        check("prompt line shows the secret masked", "DBPASS=\u2022\u2022\u2022\u2022\u2022\u2022" in out, out)

        sh.send("setv DBUSER\n")
        sh.expect("DBUSER: ")
        out = strip(sh.run("aviv_ro"))
        check("prompt line shows plain values", "DBUSER=aviv_ro" in out, out)

        out = strip(sh.run("echo len=${#DBPASS}"))
        check("secret is usable in the shell", "len=%d" % len(SECRET) in out, out)

        sh.run("false")
        out = strip(sh.run("echo rc=$?"))
        check("$? survives the prompt hook", "rc=1" in out, out)

        # a variable named like setv's own internals must still assign the user's var (not shadow ours)
        for tgt in ("name", "val", "n"):
            sh.send("setv %s\n" % tgt)
            sh.expect("%s: " % tgt)
            sh.run("spaced %s here" % tgt)
        out = strip(sh.run('echo "C=[$name][$val][$n]"'))
        check("names colliding with internals assign the user var",
              "C=[spaced name here][spaced val here][spaced n here]" in out, out)

        out = strip(sh.run("setv NAME='x y'"))
        check("setv NAME=value is rejected with a hint", "Run 'setv NAME'" in out, out)

        sh.send("setv GONEV\n"); sh.expect("GONEV: ")
        out = strip(sh.run("here"))
        check("prompt prefix shows a tracked var", "GONEV=here" in out, out)
        sh.run("unsetv GONEV")
        out = strip(sh.run("echo x"))        # prefix is in PS1, so it drops the var on the next prompt
        check("prompt prefix drops a var once unset", "GONEV" not in out, out)

        out = strip(sh.run("vars"))
        ok = re.search(r"DBPASS\s+loc\s+\u2022+", out) and re.search(r"DBUSER\s+exp\s+aviv_ro", out)
        check("vars: flags + masking", bool(ok), out)

        out = strip(sh.run("env | grep -c '^DBPASS=' || true"))
        check("-l secret is not exported", re.search(r"^0\s*$", out, re.M) is not None, out)

        sh.send("setv WINPATH\n")
        sh.expect("WINPATH: ")
        out = strip(sh.run("C:\\temp\\new"))
        check("backslashes shown literally", "WINPATH=C:\\temp\\new" in out, out)

        out = strip(sh.run("unset DBUSER"))
        last_line = [l for l in out.splitlines() if l.startswith("[")]
        check("plain unset is noticed", bool(last_line) and "DBUSER" not in last_line[-1], out)

        sh.run("history -a")
        with open(sh.hist, "rb") as fh:
            hist = fh.read().decode("utf-8", "replace")
        check("secret never reaches the history file", SECRET not in hist and "setv -sl DBPASS" in hist, hist)

        sh.run("SETV_SECRET_TTL=2")
        sh.send("setv -s TOKEN\n")
        sh.expect("TOKEN: ")
        out = strip(sh.run("abc123"))
        check("fresh secret shown before its TTL", "TOKEN=\u2022" in out and "TOKEN expired" not in out, out)
        time.sleep(2.3)
        out = strip(sh.run(""))
        check("secret TTL expiry", "TOKEN expired" in out, out)
        out = strip(sh.run("echo set=${TOKEN+yes}"))
        check("expired secret is really unset", "set=yes" not in out, out)
    except AssertionError as e:
        check("interactive session", False, str(e))
    finally:
        sh.close()
    if all(results):
        say("setv: all checks OK")
        return 0
    say("setv: FAILED")
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1]))
    except SystemExit:
        raise
    except BaseException:
        import traceback
        annotate("setvtest crashed", traceback.format_exc())
        sys.exit(1)
