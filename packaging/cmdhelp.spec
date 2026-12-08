%{!?pkg_version: %global pkg_version 0.6.0}
# Install on EL7 (rpm 4.11) and newer: Fedora's default zstd payload is unreadable for rpm < 4.14,
# so force gzip and SHA-256 file digests no matter which distro builds the package.
%global _binary_payload w9.gzdio
%global _source_payload w9.gzdio
%global _binary_filedigest_algorithm 8
%global _source_filedigest_algorithm 8
# EL6 has /bin/sh but no /usr/bin/sh (no UsrMove). Fedora rewrites #!/bin/sh to #!/usr/bin/sh and then
# auto-requires /usr/bin/sh, which nothing on EL6 provides. Keep the shebang and require /bin/sh.
%global __brp_mangle_shebangs %{nil}
%global __requires_exclude ^/usr/bin/sh$

Name:           cmdhelp
Version:        %{pkg_version}
Release:        1%{?dist}
Summary:        Interactive shell command helper with explained options and ready-made use cases
License:        MIT AND CC-BY-4.0 AND BSD-3-Clause
URL:            https://github.com/arkadiese/cmdhelp
Source0:        cmdhelp.pyz
Source1:        cmdhelp.sh
Source2:        cmdhelp.bash
Source3:        cmdhelp.zsh
Source4:        setv.bash
BuildArch:      noarch

Requires:       /usr/bin/python3
Requires:       /bin/sh
Provides:       bundled(python3-prompt-toolkit) = 3.0.36
Provides:       bundled(python3-wcwidth) = 0.2.13

%description
Start typing a command (tar, awk, grep, tcpdump, iptables...) and cmdhelp
suggests options and ready-made combinations, each with an explanation in
minimal, normal or verbose mode. The chosen line is placed in your prompt,
never executed. Shell keybindings are opt-in per user (cmdhelp --enable):
Ctrl+Space, Alt+h or Ctrl+X h open it from bash or zsh, and ?? explains the
previous command. Knowledge: 40 hand-curated core tools, 6,830 tldr-pages
commands, and local man pages parsed on demand.

%prep

%build

%install
install -Dpm 0644 %{SOURCE0} %{buildroot}%{_datadir}/cmdhelp/cmdhelp.pyz
install -Dpm 0644 %{SOURCE2} %{buildroot}%{_datadir}/cmdhelp/cmdhelp.bash
install -Dpm 0644 %{SOURCE3} %{buildroot}%{_datadir}/cmdhelp/cmdhelp.zsh
install -Dpm 0644 %{SOURCE4} %{buildroot}%{_datadir}/cmdhelp/setv.bash
install -Dpm 0644 %{SOURCE1} %{buildroot}%{_sysconfdir}/profile.d/cmdhelp.sh
install -d %{buildroot}%{_sysconfdir}/cmdhelp
install -d %{buildroot}%{_bindir}
cat > %{buildroot}%{_bindir}/cmdhelp <<'EOF'
#!/bin/sh
# Use the newest Python 3 on the box: EL6 may have EPEL python34 AND IUS/SCL python3.6 (3.6+ = full menu).
for py in python3.13 python3.12 python3.11 python3.10 python3.9 python3.8 python3.7 python3.6 python3; do
  if command -v "$py" >/dev/null 2>&1; then exec "$py" /usr/share/cmdhelp/cmdhelp.pyz "$@"; fi
done
echo "cmdhelp: no python3 found" >&2
exit 127
EOF
chmod 0755 %{buildroot}%{_bindir}/cmdhelp

%files
%{_bindir}/cmdhelp
%dir %{_datadir}/cmdhelp
%{_datadir}/cmdhelp/cmdhelp.pyz
%{_datadir}/cmdhelp/cmdhelp.bash
%{_datadir}/cmdhelp/cmdhelp.zsh
%{_datadir}/cmdhelp/setv.bash
%config(noreplace) %{_sysconfdir}/profile.d/cmdhelp.sh
%dir %{_sysconfdir}/cmdhelp

%changelog
* Tue Dec 08 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.6.8-1
- setv no longer wraps PS1 when it loads. On a login shell that happens before /etc/bashrc sets the
  prompt, and RHEL's /etc/bashrc then leaves PS1 alone, so the prompt stayed a bare "-bash-4.2#".
  The prefix is now added on the first prompt instead (tracked variables still show as before)

* Sun Dec 06 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.6.7-1
- Explanations show shell brace expansion: {acc,mlai} and {1..3} are listed as the words bash makes

* Sun Dec 06 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.6.6-1
- New combos for several locations and several patterns: find, grep, ls, tar, rsync
- A second Enter (or a held key) no longer raises "Return value already set"

* Sun Dec 06 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.6.5-1
- Debian/Ubuntu: .deb package and a signed apt repository next to the dnf one
- cmdhelp --enable also adds a marked block to ~/.bashrc where the system bashrc skips profile.d
  (Debian/Ubuntu); --disable removes it. The profile.d hook loads each feature once per shell

* Thu Dec 03 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.6.4-1
- (0.6.1 to 0.6.4) Related commands: the explanation lists siblings (lpstat, lpadmin, cupsenable ...) and the first
  completions offer them when the line is empty after the command
- Mouse wheel scrolls the explanation pane; setv status moved into the prompt prefix; setv names
  can no longer collide with its internals; "setv NAME=value" is rejected with a hint

* Tue Dec 01 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.6.0-1
- setv: read-based shell variables with a prompt line (secrets masked, never in history);
  separate opt-in (cmdhelp --enable setv); bash 4.0+ incl. EL6; keeps $? for PS1/other hooks
- After a command put a password into history: suggest history -d, setv/read -s, and the same
  command using the variable (MYSQL_PWD for mysql); explanations mark setv variables
- Only setv variable names/kinds reach cmdhelp, never values

* Tue Dec 01 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.5.0-1
- Your own past command lines are suggested first for the command you're typing (history files
  plus this session's commands, which bash only writes on exit), ranked by recency and use
- Passwords/tokens in history lines are masked on screen (inserted text stays exact)

* Tue Dec 01 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.4.1-1
- bash 4.0-4.2 (EL6/EL7): keys are Ctrl+Space and Ctrl+] (bind -x can't run from multi-key
  sequences there: "cannot find keymap for command"); 4.3+ unchanged
- plain menu draws on the alternate screen, so the prompt is redrawn cleanly on any bash
- /usr/bin/cmdhelp runs the newest python3.x installed (e.g. IUS python3.6 on EL6: full menu)

* Tue Dec 01 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.4.0-1
- Subcommands read from local man pages (tmux, virsh layout), with aliases and per-subcommand
  options explained from the man text; prefix abbreviations for tmux and ip (tmux a, ip a, ip r)
- Key bindings (tldr <Ctrl b><d> examples, curated tmux keys) shown as hints, never inserted
- Hand-curated tmux: persistent SSH sessions, detached jobs, capture-pane/pipe-pane, version traps
- Pane summary: "N use cases, N options, N subcommands, N keys, F3 cheat sheet"
- EL6 support: requires /bin/sh (not /usr/bin/sh); runs on EPEL's python34
- Plain numbered menu when prompt_toolkit can't run (Python < 3.6) or CMDHELP_SIMPLE=1
- bash keys are macros (widget + redraw-current-line): prompt redrawn cleanly after output
- Release pipeline GPG-signs RPMs and repo metadata (RSA, signed on EL8 rpm, verified on EL6-EL9 + Fedora)

* Mon Nov 30 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.3.1-1
- Options newer than the installed tool are detected from its local man page: such use cases
  are labelled and moved last, flagged red in explanations, and after an 'unknown option'
  failure the first fix is the same command without them (e.g. rsync --fsync on rsync 3.1.3)
- Suggestions edit the command exactly as typed: globs and quotes are never re-quoted
- tldr-derived option texts are replaced by the local man page's description
- Menu refreshes when background man-page data arrives

* Thu Nov 26 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.3.0-1
- Context-aware suggestions from the last command, its exit status and the current directory
  (fix ideas after a failure, next steps after success, files in this folder); output is never read
- Exit codes explained per command (curl 7, grep 1, rsync 23, 137 = OOM kill...)
- Use cases get real file names from the current directory filled in (never output files)
- ?? with no arguments explains the previous command, its exit status and what to try next
- Context is passed to the helper via environment, never argv (not visible in ps)
- Typo fixes for "command not found" (sl -> ls), limited to installed commands
- Installs on EL7: gzip payload + SHA-256 digests instead of Fedora's zstd default

* Wed Nov 25 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.2.0-1
- Keybindings are now opt-in per user (cmdhelp --enable) or via /etc/cmdhelp/enable-all
- Ctrl+X h fallback key for terminals that swallow Ctrl+Space/Alt (MobaXterm, PuTTY)
- man-page parsing moved off the typing path; cache invalidated by man page mtime and parser version
- Unit test suite, CI on Python 3.6 (Rocky 8) through current Fedora

* Tue Nov 24 2026 Arkasha <arkadiese@users.noreply.github.com> - 0.1.0-1
- Initial package
