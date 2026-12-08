"""cmdhelp entry point.

  cmdhelp                         interactive TUI
  cmdhelp tar -xzvf x.tgz         TUI pre-filled with a line
  cmdhelp -e 'tar -xzvf x.tgz'    explain a line (no TUI, no dependencies)
  cmdhelp -s tar                  cheat sheet for a command
  cmdhelp -m verbose ...          minimal | normal | verbose
  cmdhelp --init bash|zsh         print shell integration code
"""
import argparse
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODE_ALIASES = {"min": "min", "minimal": "min", "m": "min", "1": "min",
                "normal": "normal", "n": "normal", "2": "normal",
                "verbose": "verbose", "v": "verbose", "full": "verbose", "3": "verbose"}

# Shell integration. Context goes to the helper through the ENVIRONMENT of a subshell (not argv,
# so the last command line, which may contain a password, never shows up in `ps`):
#   CMDHELP_LAST_CMD     last history entry        (fc -ln -1)
#   CMDHELP_LAST_STATUS  its exit status           ($?)
#   CMDHELP_LINE         what is typed right now
#   CMDHELP_HISTORY      this session's last 300 commands (bash writes ~/.bash_history only on exit)
#   CMDHELP_SETV         names and kinds of setv variables ("DBPASS:s DBUSER:p"), never their values
# Command OUTPUT is never captured.
SHELL_INIT = {
    "bash": r"""# cmdhelp bash integration: Ctrl+Space, Alt+h (Esc h) or Ctrl+X h opens the helper with the current line
# (bash 4.0-4.2 on EL6/EL7: Ctrl+Space or Ctrl+]).
# The helper gets the last command, its exit status and the current line via the environment. Output is never read.
_cmdhelp_widget() {
  local st=$? f last
  last=$(fc -ln -1 2>/dev/null | sed 's/^[[:space:]]*//')
  f=$(mktemp "${TMPDIR:-/tmp}/cmdhelp.XXXXXX") || return
  local sv="-" n                                   # "-" = setv not loaded
  if declare -p _SETV_KIND >/dev/null 2>&1; then
    sv=""
    for n in "${!_SETV_KIND[@]}"; do sv+="$n:${_SETV_KIND[$n]} "; done   # names + kind only, never values
  fi
  ( export CMDHELP_LAST_STATUS="$st" CMDHELP_LAST_CMD="$last" CMDHELP_LINE="$READLINE_LINE" \
           CMDHELP_HISTORY="$(fc -ln -300 2>/dev/null | sed 's/^[[:space:]]*//')" CMDHELP_SHELL=bash CMDHELP_SETV="$sv"
    _cmdhelp_run --result-file "$f" </dev/tty >/dev/tty 2>&1 )
  if [ -s "$f" ]; then READLINE_LINE=$(cat "$f"); READLINE_POINT=${#READLINE_LINE}; fi
  rm -f "$f"
}
if [ "${BASH_VERSINFO[0]}" -gt 4 ] || { [ "${BASH_VERSINFO[0]}" -eq 4 ] && [ "${BASH_VERSINFO[1]}" -ge 3 ]; }; then
  # bash 4.3+: keys run the widget, then readline's redraw-current-line
  bind -x '"\C-x%w": _cmdhelp_widget'
  bind '"\C-x%r": redraw-current-line'
  bind '"\C-@": "\C-x%w\C-x%r"'
  bind '"\eh": "\C-x%w\C-x%r"'
  bind '"\C-xh": "\C-x%w\C-x%r"'
else
  # bash 4.0-4.2 (EL6, EL7) can run bind -x only from single keys of the main keymap: multi-key
  # sequences (Ctrl+X h, Esc h) fail with "cannot find keymap for command". Ctrl+Space and Ctrl+].
  bind -x '"\C-@": _cmdhelp_widget'
  bind -x '"\C-]": _cmdhelp_widget'
fi
# ?? <line> explains a line; ?? alone explains the previous command, its exit status and what to try next
cmdexplain() {
  local st=$?
  if [ $# -eq 0 ]; then
    local sv="-" n
    if declare -p _SETV_KIND >/dev/null 2>&1; then
      sv=""
      for n in "${!_SETV_KIND[@]}"; do sv+="$n:${_SETV_KIND[$n]} "; done
    fi
    ( export CMDHELP_LAST_STATUS="$st" CMDHELP_LAST_CMD="$(fc -ln -2 -2 | sed 's/^[[:space:]]*//')" \
             CMDHELP_SHELL=bash CMDHELP_ORIGIN=explain CMDHELP_SETV="$sv"
      _cmdhelp_run -e --context )
  else
    _cmdhelp_run -e "$*"
  fi
}
alias '??'='cmdexplain'
""",
    "zsh": r"""# cmdhelp zsh integration: Ctrl+Space, Alt+h (Esc h) or Ctrl+X h opens the helper with the current line.
# The helper gets the last command, its exit status and the current line via the environment. Output is never read.
[[ -n ${_CMDHELP_LOADED:-} ]] && return 0
_CMDHELP_LOADED=1
_cmdhelp_widget() {
  local st=$? f last
  last=$(fc -ln -1 2>/dev/null)
  f=$(mktemp "${TMPDIR:-/tmp}/cmdhelp.XXXXXX") || return
  ( export CMDHELP_LAST_STATUS="$st" CMDHELP_LAST_CMD="$last" CMDHELP_LINE="$BUFFER" \
           CMDHELP_HISTORY="$(fc -ln -300 2>/dev/null)" CMDHELP_SHELL=zsh
    _cmdhelp_run --result-file "$f" </dev/tty >/dev/tty 2>&1 )
  if [[ -s $f ]]; then BUFFER=$(<"$f"); CURSOR=${#BUFFER}; fi
  rm -f "$f"
  zle reset-prompt
}
zle -N _cmdhelp_widget
bindkey '^@' _cmdhelp_widget
bindkey '\eh' _cmdhelp_widget
bindkey '^Xh' _cmdhelp_widget
# ?? <line> explains a line; ?? alone explains the previous command, its exit status and what to try next
cmdexplain() {
  local st=$?
  if [[ $# -eq 0 ]]; then
    ( export CMDHELP_LAST_STATUS="$st" CMDHELP_LAST_CMD="$(fc -ln -1)" CMDHELP_SHELL=zsh CMDHELP_ORIGIN=explain
      _cmdhelp_run -e --context )
  else
    _cmdhelp_run -e "$*"
  fi
}
alias '??'='noglob cmdexplain'
""",
}
STATIC_RUN = '_cmdhelp_run() { /usr/bin/cmdhelp "$@"; }\n'


def _import_pt():
    if sys.version_info < (3, 6) or os.environ.get("CMDHELP_SIMPLE"):
        return False                     # bundled prompt_toolkit 3 needs 3.6+ (EL6 has 3.4): use the plain menu
    try:
        import prompt_toolkit  # noqa
        v = tuple(int(x) for x in prompt_toolkit.__version__.split(".")[:2])
        if v >= (3, 0):
            return True
    except Exception:
        pass
    vend = os.path.join(HERE, "_vendor")
    sys.path.insert(0, vend)
    for m in [m for m in list(sys.modules) if m.startswith(("prompt_toolkit", "wcwidth"))]:
        del sys.modules[m]
    try:
        import prompt_toolkit  # noqa
        return True
    except Exception:
        return False


def _enable_marker(feature="keys"):
    name = "enabled" if feature == "keys" else feature
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "cmdhelp", name)


# RHEL's /etc/bashrc sources /etc/profile.d/*.sh for EVERY interactive shell. Debian/Ubuntu only read
# profile.d from login shells, so a new terminal tab or a tmux window would never load cmdhelp.
# There --enable adds a small marked block to the user's own ~/.bashrc, and --disable removes it.
_BASHRC_BEGIN = "# >>> cmdhelp (added by 'cmdhelp --enable'; 'cmdhelp --disable' removes it) >>>"
_BASHRC_END = "# <<< cmdhelp <<<"
_BASHRC_BLOCK = "%s\n[ -r /etc/profile.d/cmdhelp.sh ] && . /etc/profile.d/cmdhelp.sh\n%s\n" % (_BASHRC_BEGIN, _BASHRC_END)
_SYSTEM_BASHRCS = ("/etc/bashrc", "/etc/bash.bashrc")


def _bashrc_loads_profile_d(paths=_SYSTEM_BASHRCS):
    """True when the global bashrc runs the /etc/profile.d/*.sh loop (RHEL family)."""
    import re
    for path in paths:
        try:
            with io.open(path, "r", encoding="utf-8", errors="replace") as fh:
                if re.search(r"/etc/profile\.d/\*", fh.read()):   # the glob loop, not a lone file (e.g. Nix's)
                    return True
        except (IOError, OSError):
            continue
    return False


def _set_bashrc_hook(present, bashrc=None):
    """Add or remove the marked block in ~/.bashrc. Idempotent; leaves everything else byte for byte.
    Returns True when the file changed."""
    import re
    path = os.path.realpath(bashrc or os.path.expanduser("~/.bashrc"))   # keep a dotfiles-manager symlink intact
    try:   # utf-8 + surrogateescape round-trips any bytes (Python 3.4-3.6 under LANG=C would choke otherwise)
        with io.open(path, "r", encoding="utf-8", errors="surrogateescape", newline="") as fh:
            text = fh.read()
    except (IOError, OSError):
        text = None
    pat = re.compile(re.escape(_BASHRC_BEGIN) + r".*?" + re.escape(_BASHRC_END) + r"\n?", re.S)
    found = pat.search(text) if text else None
    has = bool(found)
    if present:
        if has:
            return False
        new = (text or "")
        if new and not new.endswith("\n"):
            new += "\n"
        new += ("\n" if new else "") + _BASHRC_BLOCK
    else:
        if not has:
            return False
        before, after = text[:found.start()], text[found.end():]
        if not after and before.endswith("\n\n"):
            before = before[:-1]        # block was last: also drop the blank separator line we added
        new = before + after
    tmp = path + ".cmdhelp.tmp"
    with io.open(tmp, "w", encoding="utf-8", errors="surrogateescape", newline="") as fh:
        fh.write(new)
    if text is not None:
        try:
            os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        except OSError:
            pass
    os.replace(tmp, path)
    return True


def _sync_bashrc_hook(note=True):
    """Keep ~/.bashrc in line with the markers: block present while ANY cmdhelp feature is enabled."""
    if _bashrc_loads_profile_d():
        return
    want = any(os.path.exists(_enable_marker(f)) for f in ("keys", "setv"))
    try:
        changed = _set_bashrc_hook(want)
    except (IOError, OSError) as e:
        print("note: could not update ~/.bashrc (%s); add this line yourself:  . /etc/profile.d/cmdhelp.sh" % e)
        return
    if changed and note:
        if want:
            print("Added a 2-line block to ~/.bashrc so new terminals and tmux windows load it too (cmdhelp --disable removes it).")
        else:
            print("Removed the cmdhelp block from ~/.bashrc.")


def _toggle(on, feature="keys"):
    m = _enable_marker(feature)
    who = os.environ.get("USER", "you")
    if on:
        d = os.path.dirname(m)
        if not os.path.isdir(d):
            os.makedirs(d, 0o700)
        open(m, "a").close()
        _sync_bashrc_hook()
        if feature == "setv":
            print("setv enabled for %s (bash). Open a new shell, or run:  source /usr/share/cmdhelp/setv.bash" % who)
            print("  setv NAME        read a value and export it")
            print("  setv -sl DBPASS  secret: hidden input, not exported, masked on the prompt line")
            print("  vars / unsetv NAME")
        else:
            print("cmdhelp enabled for %s. Open a new shell (bash), or run:" % who)
            print("  bash: source /etc/profile.d/cmdhelp.sh")
            print("  zsh:  add 'source /usr/share/cmdhelp/cmdhelp.zsh' to ~/.zshrc")
            print("Keys: Ctrl+Space, Alt+h (or Esc then h), Ctrl+X then h (bash 4.1/4.2: Ctrl+Space, Ctrl+]).  ?? = explain last command.")
    else:
        try:
            os.unlink(m)
        except OSError:
            pass
        _sync_bashrc_hook()
        if feature == "setv":
            print("setv disabled for new shells.")
        else:
            print("cmdhelp disabled for new shells. Remove any 'source .../cmdhelp.zsh' line from ~/.zshrc too.")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="cmdhelp", description="Interactive shell command helper with explanations.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("-m", "--mode", default=os.environ.get("CMDHELP_MODE", "normal"),
                   help="minimal | normal | verbose (env CMDHELP_MODE)")
    p.add_argument("-e", "--explain", action="store_true", help="explain the given command line and exit")
    p.add_argument("-s", "--sheet", metavar="CMD", help="print a cheat sheet for CMD and exit")
    p.add_argument("--init", choices=["bash", "zsh", "setv"], help="print shell integration code (setv: the setv functions)")
    p.add_argument("--init-static", choices=["bash", "zsh", "setv"], help=argparse.SUPPRESS)   # RPM: /usr/share/cmdhelp/*
    p.add_argument("-c", "--context", action="store_true",
                   help="show suggestions from the last command, its exit status and the current folder")
    p.add_argument("--enable", nargs="?", const="keys", choices=["keys", "setv"],
                   help="turn on for your user (RPM install): keys (default) or setv")
    p.add_argument("--disable", nargs="?", const="keys", choices=["keys", "setv"],
                   help="turn off for your user: keys (default) or setv")
    p.add_argument("--initial", default=None, help=argparse.SUPPRESS)
    p.add_argument("--result-file", default=None, help=argparse.SUPPRESS)
    p.add_argument("--no-color", action="store_true")
    from . import __version__
    p.add_argument("-V", "-v", "--version", action="version", version="cmdhelp " + __version__)
    p.add_argument("line", nargs=argparse.REMAINDER, help="command line to pre-fill / explain")
    a = p.parse_args(argv)
    if "--no-color" in a.line:
        a.line.remove("--no-color"); a.no_color = True
    mode = MODE_ALIASES.get(a.mode.lower(), "normal")
    color = not a.no_color and sys.stdout.isatty() and not os.environ.get("NO_COLOR")

    if a.enable or a.disable:
        return _toggle(bool(a.enable), a.enable or a.disable)

    if a.init == "setv" or a.init_static == "setv":
        import pkgutil
        data = pkgutil.get_data("cmdhelp", "data/setv.bash")
        out = getattr(sys.stdout, "buffer", None)
        if out is not None:            # raw bytes: works even with LANG=C on Python 3.6 (EL7)
            sys.stdout.flush()
            out.write(data)
            out.flush()
        else:
            sys.stdout.write(data.decode("utf-8"))
        return 0
    if a.init_static:
        sys.stdout.write(STATIC_RUN + SHELL_INIT[a.init_static])
        return 0

    if a.init:
        me = os.path.abspath(sys.argv[0])
        if me.endswith(".pyz") or os.path.isfile(me) and not me.endswith("__main__.py"):
            run = '"%s" "%s" "$@"' % (sys.executable, me)
        else:
            run = 'PYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" "%s" -m cmdhelp "$@"' % (os.path.dirname(HERE), sys.executable)
        print("_cmdhelp_run() { %s; }" % run)
        print(SHELL_INIT[a.init])
        return 0

    from .kb import KB
    from .context import Context, render_context
    kb = KB()
    line = " ".join(a.line).strip()
    ctx = Context.from_env(man="cached")

    if a.sheet:
        from .explain import render_command
        print(render_command(kb, a.sheet, mode, color))
        return 0
    if a.explain or a.context:
        ctx.man = "sync"          # not interactive: fine to read the man page now
    if a.explain:
        from .explain import render_text
        if not line and a.context:
            line = ctx.last_cmd or ""
        elif not line:
            line = sys.stdin.read().strip()
        if line:
            print(render_text(kb, line, mode, color))
        if a.context:
            print(("\n" if line else "") + render_context(ctx, kb, color))
        return 0
    if a.context and not line:
        print(render_context(ctx, kb, color))
        return 0

    if a.initial is not None:
        initial = a.initial
    else:
        initial = line or os.environ.get("CMDHELP_LINE", "")
    if not _import_pt():
        from .simplemenu import run_simple
        ctx.man = "sync"
        r = run_simple(kb, mode, initial, a.result_file, ctx)
        return 0 if r else 1
    from .tui import run_tui
    r = run_tui(kb, mode, initial, a.result_file, ctx)
    return 0 if r else 1


def run():
    try:
        return main()
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, "w")
        except Exception:
            pass
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(run())
