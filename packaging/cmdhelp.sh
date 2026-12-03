# /etc/profile.d/cmdhelp.sh - cmdhelp keybindings for interactive bash/zsh. OPT-IN per user.
#
# Installing the package changes nobody's shell. A user turns it on with:
#     cmdhelp --enable          (creates ~/.config/cmdhelp/enabled)
# or by exporting CMDHELP_ENABLE=1. An admin can enable it for every user with:
#     touch /etc/cmdhelp/enable-all
# CMDHELP_DISABLE=1 always wins (for setv too).
# setv (read-based variables with a prompt line) is a separate opt-in: cmdhelp --enable setv
if [ -z "${CMDHELP_DISABLE:-}" ] && [ -t 0 ]; then
  case $- in
    *i*)
      # setv: its own opt-in (it runs before EVERY prompt): cmdhelp --enable setv, or /etc/cmdhelp/setv-all
      # Each feature loads at most once per shell: on Debian/Ubuntu a login shell can get here twice
      # (/etc/profile, then ~/.bashrc). The marks are plain shell variables (not exported), so child
      # shells start clean, and they are set only after a real load, so `source` after --enable works.
      if [ -z "${_CMDHELP_LOADED_SETV:-}" ] && [ -n "${BASH_VERSION:-}" ] && { [ -n "${CMDHELP_SETV_ENABLE:-}" ] \
           || [ -e "${XDG_CONFIG_HOME:-$HOME/.config}/cmdhelp/setv" ] || [ -e /etc/cmdhelp/setv-all ]; }; then
        . /usr/share/cmdhelp/setv.bash
        _CMDHELP_LOADED_SETV=1
      fi
      if [ -z "${_CMDHELP_LOADED_KEYS:-}" ] && { [ -n "${CMDHELP_ENABLE:-}" ] \
         || [ -e "${XDG_CONFIG_HOME:-$HOME/.config}/cmdhelp/enabled" ] \
         || [ -e /etc/cmdhelp/enable-all ]; }; then
        if [ -n "${BASH_VERSION:-}" ]; then
          . /usr/share/cmdhelp/cmdhelp.bash
          _CMDHELP_LOADED_KEYS=1
        elif [ -n "${ZSH_VERSION:-}" ]; then
          . /usr/share/cmdhelp/cmdhelp.zsh
          _CMDHELP_LOADED_KEYS=1
        fi
      fi
      ;;
  esac
fi
