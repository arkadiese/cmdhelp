#!/usr/bin/env python3
"""Package cmdhelp/ (with vendored prompt_toolkit + KB) into dist/cmdhelp.pyz."""
import os, re, shutil, sys, tempfile, zipapp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp()
shutil.copytree(os.path.join(ROOT, "cmdhelp"), os.path.join(tmp, "cmdhelp"),
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
if len(sys.argv) > 1 and sys.argv[1]:        # stamp the release version (the tag) into the packaged copy only
    init = os.path.join(tmp, "cmdhelp", "__init__.py")
    with open(init) as fh:
        src = fh.read()
    src, n = re.subn(r'^__version__ = ".*"$', '__version__ = "%s"' % sys.argv[1], src, count=1, flags=re.M)
    assert n == 1, "no __version__ line to stamp"
    with open(init, "w") as fh:
        fh.write(src)
with open(os.path.join(tmp, "__main__.py"), "w") as fh:
    fh.write("import sys\nfrom cmdhelp.__main__ import run\nsys.exit(run())\n")
os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
out = os.path.join(ROOT, "dist", "cmdhelp.pyz")
try:
    zipapp.create_archive(tmp, out, interpreter="/usr/bin/env python3", compressed=True)
except TypeError:        # Python < 3.7 has no compressed=; the file is just bigger
    zipapp.create_archive(tmp, out, interpreter="/usr/bin/env python3")
os.chmod(out, 0o755)
shutil.rmtree(tmp)
print("wrote", out, os.path.getsize(out) // 1024, "KiB")
