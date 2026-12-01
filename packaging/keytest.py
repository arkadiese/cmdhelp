"""Press the real keys in a real interactive bash and check the cmdhelp widget fires.

    python3 packaging/keytest.py /usr/share/cmdhelp/cmdhelp.bash

Catches things only a live readline shows, like bash 4.1/4.2's
"bash_execute_unix_command: cannot find keymap for command". Python 3.4 compatible (EL6).
"""
import os
import pty
import select
import sys
import tempfile
import time

KEYS = {
    "Ctrl+Space": b"\x00",
    "Ctrl+]": b"\x1d",
    "Ctrl+X h": b"\x18h",
    "Esc h": b"\x1bh",
}


def bash_version():
    out = os.popen("bash -c 'echo ${BASH_VERSINFO[0]} ${BASH_VERSINFO[1]}'").read().split()
    return int(out[0]), int(out[1])


def expected_keys(ver):
    if ver >= (4, 3):
        return ["Ctrl+Space", "Ctrl+X h", "Esc h"]
    return ["Ctrl+Space", "Ctrl+]"]


def read_for(fd, seconds):
    buf, end = b"", time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
    return buf


def main(snippet):
    ver = bash_version()
    tmp = tempfile.mkdtemp()
    marker = os.path.join(tmp, "hit")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": tmp, "TERM": "xterm", "PS1": "KT$ "}
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe("bash", ["bash", "--norc", "--noprofile", "-i"], env)
    try:
        os.write(fd, ('source %s; _cmdhelp_run() { echo HIT >> %s; }; echo READY\n' % (snippet, marker)).encode())
        out = read_for(fd, 3)
        failures = []
        for name in expected_keys(ver):
            if os.path.exists(marker):
                os.unlink(marker)
            os.write(fd, KEYS[name])
            got = read_for(fd, 2)
            out += got
            hit = os.path.exists(marker)
            err = b"cannot find keymap" in got
            print("bash %d.%d  %-11s %s" % (ver[0], ver[1], name, "OK" if hit and not err else "FAILED"))
            if not hit or err:
                failures.append(name)
            os.write(fd, b"\x15")              # Ctrl+U: clear the line
            read_for(fd, 0.3)
        os.write(fd, b"exit\n")
        read_for(fd, 1)
        if b"cannot find keymap" in out:
            failures.append("keymap error printed")
        if failures:
            sys.stdout.write("--- terminal output ---\n%s\n" % out.decode("utf-8", "replace")[-2000:])
            msg = ("bash %d.%d: %s\n%s" % (ver[0], ver[1], ", ".join(failures),
                   out.decode("utf-8", "replace")[-1200:])).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print("::error title=keytest failed::%s" % msg)
            print("FAILED: %s" % ", ".join(failures))
            return 1
        print("all keys OK")
        return 0
    finally:
        try:
            os.kill(pid, 9)
        except OSError:
            pass
        try:
            os.waitpid(pid, 0)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
