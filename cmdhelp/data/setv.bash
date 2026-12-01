# setv - define shell variables via `read`, show them on a line above the prompt.  Part of cmdhelp.
# Values are typed at a prompt, so they never appear on the command line or in ~/.bash_history.
#
#   setv NAME [prompt]     read a value (with line editing, prefilled with the current value), export it
#   setv -s NAME           secret: no echo, shown masked on the line, never prefilled
#   setv -l NAME           local: do not export (combine: setv -sl NAME, recommended for passwords)
#   unsetv NAME...         remove them
#   vars                   list tracked vars with exp/loc flag (secrets stay masked)
#
#   SETV_SECRET_TTL=900    optional: auto-unset secrets after N seconds (0 = off)
#   SETV_LINE=0            hide the prompt line (vars still tracked)
#
# Works on bash 4.0+ (EL6's 4.1 included). Keeps $? intact for PS1 and other PROMPT_COMMAND hooks.

[[ $- == *i* ]] || return 0                    # interactive shells only
[[ -n ${BASH_VERSION-} ]] || return 0
(( BASH_VERSINFO[0] >= 4 )) || return 0        # associative arrays need bash 4
[[ -n ${_SETV_LOADED-} ]] && return 0
_SETV_LOADED=1

# global even when sourced from inside a function; declare -g is bash 4.2+ (EL6 has 4.1)
if (( BASH_VERSINFO[0] > 4 || BASH_VERSINFO[1] >= 2 )); then
  declare -gA _SETV_KIND _SETV_TIME
else
  declare -A _SETV_KIND _SETV_TIME
fi
: "${SETV_SECRET_TTL:=0}" "${SETV_LINE:=1}"

# glyphs: fall back to ASCII when the locale isn't UTF-8 (old servers with LANG=C)
case "${LC_ALL:-${LC_CTYPE:-${LANG-}}}" in
  *UTF-8*|*utf-8*|*UTF8*|*utf8*) _SETV_MASK='••••••' _SETV_NL='⏎' _SETV_ELL='…' ;;
  *)                             _SETV_MASK='******' _SETV_NL='|' _SETV_ELL='~' ;;
esac

_setv_isset() { [[ -n ${!1+x} ]]; }            # [[ -v NAME ]] is bash 4.2+

setv() {
  local secret=0 exp=1 opt OPTIND val
  while getopts "sl" opt; do
    case $opt in
      s) secret=1 ;;
      l) exp=0 ;;
      *) echo "usage: setv [-s] [-l] NAME [prompt]" >&2; return 2 ;;
    esac
  done
  shift $((OPTIND-1))
  local name=${1-} prompt=${2:-"${1-}: "}
  [[ $name =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { echo "setv: bad name '$name'" >&2; return 1; }

  if (( secret )); then
    IFS= read -rsp "$prompt" val || { echo; return 1; }
    echo
  else
    IFS= read -rep "$prompt" -i "${!name-}" val || return 1   # prefilled with current value
  fi

  printf -v "$name" '%s' "$val" || return 1    # e.g. readonly variable
  if (( exp )); then export "$name"; else export -n "$name"; fi
  if (( secret )); then _SETV_KIND[$name]=s; else _SETV_KIND[$name]=p; fi
  _SETV_TIME[$name]=$SECONDS
}

unsetv() {
  local n
  for n in "$@"; do
    [[ $n =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { echo "unsetv: bad name '$n'" >&2; continue; }
    unset "$n" "_SETV_KIND[$n]" "_SETV_TIME[$n]"
  done
}

vars() {
  local n flag v
  for n in "${!_SETV_KIND[@]}"; do
    _setv_isset "$n" || continue
    if [[ $(declare -p "$n" 2>/dev/null) =~ ^declare\ -[a-zA-Z]*x ]]; then flag=exp; else flag=loc; fi
    if [[ ${_SETV_KIND[$n]} == s ]]; then
      printf '%-20s %-4s %s\n' "$n" "$flag" "$_SETV_MASK"
    else
      v=${!n}; v=${v//[[:cntrl:]]/?}         # never send control/escape characters to the terminal
      printf '%-20s %-4s %s\n' "$n" "$flag" "$v"
    fi
  done | sort
}

_setv_prompt() {
  local st=$?                                  # keep the last command's exit status for PS1 / other hooks
  local n v out="" plain="" e=$'\e'
  for n in "${!_SETV_KIND[@]}"; do
    # forget vars removed with plain `unset`
    _setv_isset "$n" || { unset "_SETV_KIND[$n]" "_SETV_TIME[$n]"; continue; }
    if [[ ${_SETV_KIND[$n]} == s ]]; then
      if (( SETV_SECRET_TTL > 0 && SECONDS - _SETV_TIME[$n] >= SETV_SECRET_TTL )); then
        unsetv "$n"; printf '%s[setv] %s expired%s\n' "$e[2m" "$n" "$e[0m"; continue
      fi
      out+=" $n=$e[33m$_SETV_MASK$e[0m"; plain+=" $n=$_SETV_MASK"
    else
      v=${!n}; v=${v//$'\n'/$_SETV_NL}; v=${v//[[:cntrl:]]/?}
      (( ${#v} > 24 )) && v="${v:0:23}$_SETV_ELL"
      out+=" $n=$e[36m$v$e[0m"; plain+=" $n=$v"
    fi
  done
  if (( SETV_LINE )) && [[ -n $out ]]; then
    if (( ${#plain} + 4 > ${COLUMNS:-80} )); then
      out=" ${#_SETV_KIND[@]} vars set (type 'vars')"
    fi
    printf '%s[%s%s %s]%s\n' "$e[2m" "$e[0m" "$out" "$e[2m" "$e[0m"
  fi
  return $st
}

[[ $PROMPT_COMMAND == *_setv_prompt* ]] || \
  PROMPT_COMMAND="_setv_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
