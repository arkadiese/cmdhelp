_cmdhelp_run() { /usr/bin/cmdhelp "$@"; }
# cmdhelp bash integration: Ctrl+Space, Alt+h (Esc h) or Ctrl+X h opens the helper with the current line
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
