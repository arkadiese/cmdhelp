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
#   SETV_LINE=1            prompt line: 1 = show once when vars change (default, quiet),
#                          2 = show on every prompt, 0 = never (vars still tracked)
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

# All internal locals use a reserved _sv_ prefix so they never collide with the variable
# the user is setting: `setv name`, `setv val`, `setv n` etc. must assign the user's var,
# not shadow one of ours (bash locals are dynamically scoped, and ${!_sv_name} would
# otherwise resolve back into this function's own locals).
setv() {
  local _sv_secret=0 _sv_exp=1 _sv_opt OPTIND _sv_val
  while getopts "sl" _sv_opt; do
    case $_sv_opt in
      s) _sv_secret=1 ;;
      l) _sv_exp=0 ;;
      *) echo "usage: setv [-s] [-l] NAME [prompt]" >&2; return 2 ;;
    esac
  done
  shift $((OPTIND-1))
  local _sv_name=${1-} _sv_prompt=${2:-"${1-}: "}
  if [[ $_sv_name == *=* ]]; then          # `setv NAME=value` would leak the value to history; read it instead
    echo "setv: don't pass the value. Run 'setv ${_sv_name%%=*}' and type it at the prompt." >&2; return 1
  fi
  [[ $_sv_name =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { echo "setv: bad name '$_sv_name'" >&2; return 1; }

  if (( _sv_secret )); then
    IFS= read -rsp "$_sv_prompt" _sv_val || { echo; return 1; }
    echo
  else
    IFS= read -rep "$_sv_prompt" -i "${!_sv_name-}" _sv_val || return 1   # prefilled with current value
  fi

  printf -v "$_sv_name" '%s' "$_sv_val" || return 1    # e.g. readonly variable
  if (( _sv_exp )); then export "$_sv_name"; else export -n "$_sv_name"; fi
  if (( _sv_secret )); then _SETV_KIND[$_sv_name]=s; else _SETV_KIND[$_sv_name]=p; fi
  _SETV_TIME[$_sv_name]=$SECONDS
}

unsetv() {
  local _sv_n
  for _sv_n in "$@"; do
    [[ $_sv_n =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || { echo "unsetv: bad name '$_sv_n'" >&2; continue; }
    unset "$_sv_n" "_SETV_KIND[$_sv_n]" "_SETV_TIME[$_sv_n]"
  done
}

vars() {
  local _sv_n _sv_flag _sv_v
  for _sv_n in "${!_SETV_KIND[@]}"; do
    _setv_isset "$_sv_n" || continue
    if [[ $(declare -p "$_sv_n" 2>/dev/null) =~ ^declare\ -[a-zA-Z]*x ]]; then _sv_flag=exp; else _sv_flag=loc; fi
    if [[ ${_SETV_KIND[$_sv_n]} == s ]]; then
      printf '%-20s %-4s %s\n' "$_sv_n" "$_sv_flag" "$_SETV_MASK"
    else
      _sv_v=${!_sv_n}; _sv_v=${_sv_v//[[:cntrl:]]/?}   # never send control/escape characters to the terminal
      printf '%-20s %-4s %s\n' "$_sv_n" "$_sv_flag" "$_sv_v"
    fi
  done | sort
}

_setv_prompt() {
  local _sv_st=$?                               # keep the last command's exit status for PS1 / other hooks
  local _sv_n _sv_v _sv_out="" _sv_plain="" _sv_e=$'\e'
  for _sv_n in "${!_SETV_KIND[@]}"; do
    # forget vars removed with plain `unset`
    _setv_isset "$_sv_n" || { unset "_SETV_KIND[$_sv_n]" "_SETV_TIME[$_sv_n]"; continue; }
    if [[ ${_SETV_KIND[$_sv_n]} == s ]]; then
      if (( SETV_SECRET_TTL > 0 && SECONDS - _SETV_TIME[$_sv_n] >= SETV_SECRET_TTL )); then
        unsetv "$_sv_n"; printf '%s[setv] %s expired%s\n' "$_sv_e[2m" "$_sv_n" "$_sv_e[0m"; continue
      fi
      _sv_out+=" $_sv_n=$_sv_e[33m$_SETV_MASK$_sv_e[0m"; _sv_plain+=" $_sv_n=$_SETV_MASK"
    else
      _sv_v=${!_sv_n}; _sv_v=${_sv_v//$'\n'/$_SETV_NL}; _sv_v=${_sv_v//[[:cntrl:]]/?}
      (( ${#_sv_v} > 24 )) && _sv_v="${_sv_v:0:23}$_SETV_ELL"
      _sv_out+=" $_sv_n=$_sv_e[36m$_sv_v$_sv_e[0m"; _sv_plain+=" $_sv_n=$_sv_v"
    fi
  done
  # SETV_LINE=1 (default): only reprint when the set changed, so idle prompts stay clean.
  # SETV_LINE=2: show on every prompt.
  if (( SETV_LINE )) && [[ -n $_sv_out ]] && { (( SETV_LINE != 1 )) || [[ $_sv_plain != ${_SETV_LAST-} ]]; }; then
    if (( ${#_sv_plain} + 4 > ${COLUMNS:-80} )); then
      _sv_out=" ${#_SETV_KIND[@]} vars set (type 'vars')"
    fi
    printf '%s[%s%s %s]%s\n' "$_sv_e[2m" "$_sv_e[0m" "$_sv_out" "$_sv_e[2m" "$_sv_e[0m"
  fi
  _SETV_LAST=$_sv_plain          # remember the current set for next prompt's change check
  return $_sv_st
}

[[ $PROMPT_COMMAND == *_setv_prompt* ]] || \
  PROMPT_COMMAND="_setv_prompt${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
