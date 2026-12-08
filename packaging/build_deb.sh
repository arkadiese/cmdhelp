#!/bin/sh
# Build dist/cmdhelp_<ver>-1_all.deb (Debian/Ubuntu). Usage: packaging/build_deb.sh [version]
# Lays out exactly the same files as the RPM: the pyz, the shell snippets, the /usr/bin/cmdhelp
# wrapper, the opt-in profile.d hook and /etc/cmdhelp. Architecture "all" (pure Python, no arch).
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
VER=${1:-$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/cmdhelp/__init__.py")}
REV=1
STAGE=$(mktemp -d); chmod 0755 "$STAGE"
trap 'rm -rf "$STAGE"' EXIT

python3 "$ROOT/build/make_pyz.py" "$VER"

mkdir -p "$STAGE/usr/share/cmdhelp" "$STAGE/usr/bin" "$STAGE/etc/profile.d" "$STAGE/etc/cmdhelp" "$STAGE/DEBIAN"
PYTHONPATH="$ROOT" python3 -m cmdhelp --init-static bash > "$STAGE/usr/share/cmdhelp/cmdhelp.bash"
PYTHONPATH="$ROOT" python3 -m cmdhelp --init-static zsh  > "$STAGE/usr/share/cmdhelp/cmdhelp.zsh"
PYTHONPATH="$ROOT" python3 -m cmdhelp --init-static setv > "$STAGE/usr/share/cmdhelp/setv.bash"
cp "$ROOT/dist/cmdhelp.pyz"      "$STAGE/usr/share/cmdhelp/cmdhelp.pyz"
cp "$ROOT/packaging/cmdhelp.sh"  "$STAGE/etc/profile.d/cmdhelp.sh"
chmod 0644 "$STAGE/usr/share/cmdhelp/"* "$STAGE/etc/profile.d/cmdhelp.sh"

cat > "$STAGE/usr/bin/cmdhelp" <<'EOF'
#!/bin/sh
# Use the newest Python 3 on the box (3.6+ gets the full menu; older falls back to the plain menu).
for py in python3.13 python3.12 python3.11 python3.10 python3.9 python3.8 python3.7 python3.6 python3; do
  if command -v "$py" >/dev/null 2>&1; then exec "$py" /usr/share/cmdhelp/cmdhelp.pyz "$@"; fi
done
echo "cmdhelp: no python3 found" >&2
exit 127
EOF
chmod 0755 "$STAGE/usr/bin/cmdhelp"

SIZE=$(du -k -s "$STAGE/usr" "$STAGE/etc" | awk '{t+=$1} END{print t}')
cat > "$STAGE/DEBIAN/control" <<EOF
Package: cmdhelp
Version: $VER-$REV
Architecture: all
Maintainer: Arkasha <arkadiese@users.noreply.github.com>
Section: utils
Priority: optional
Depends: python3
Installed-Size: $SIZE
Homepage: https://github.com/arkadiese/cmdhelp
Description: Interactive shell command helper with explained options and use cases
 Start typing a command (tar, awk, grep, tcpdump, iptables...) and cmdhelp
 suggests options and ready-made combinations, each explained in minimal,
 normal or verbose mode. The chosen line is placed in your prompt, never
 executed. Shell keybindings are opt-in per user (cmdhelp --enable): Ctrl+Space,
 Alt+h or Ctrl+X h open it from bash or zsh, and ?? explains the previous
 command. Bundles prompt_toolkit and wcwidth; needs only python3.
EOF
printf '/etc/profile.d/cmdhelp.sh\n' > "$STAGE/DEBIAN/conffiles"

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/cmdhelp_${VER}-${REV}_all.deb"
dpkg-deb --root-owner-group -Zgzip --build "$STAGE" "$OUT" >/dev/null
echo "wrote $OUT"
dpkg-deb -I "$OUT" | sed -n '1,4p;/Depends/p;/Installed-Size/p'
dpkg-deb -c "$OUT" | awk '{print $1, $6}'
