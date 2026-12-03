#!/bin/sh
# Build a flat apt repository under SITE/deb, sign its Release (InRelease + Release.gpg) and
# export the public key. Usage:
#
#   packaging/deb_repo.sh DIST_DIR SITE_DIR SITE_URL
#
#   CMDHELP_GPG_KEY_FILE    armored PRIVATE key (same key as the RPM repo). Unset: unsigned (trusted=yes).
#   CMDHELP_GPG_PASSPHRASE  its passphrase, if any.
#
# A flat repo ("deb URL/deb/ ./") is the simplest layout every apt version understands.
set -eu
DIST=$1
SITE=$2
SITE_URL=${3%/}
REPO="$SITE/deb"

mkdir -p "$REPO"
cp "$DIST"/*.deb "$REPO/"

# Packages index (paths relative to the repo root => "./cmdhelp_..._all.deb")
( cd "$REPO" && dpkg-scanpackages --multiversion . 2>/dev/null > Packages )
gzip -9fk "$REPO/Packages"

# Release index for a flat repo, with checksums of the Packages files
{
  echo "Origin: cmdhelp"
  echo "Label: cmdhelp"
  echo "Suite: stable"
  echo "Codename: stable"
  echo "Architectures: all"
  echo "Components: main"
  echo "Date: $(date -Ru)"
  echo "Description: cmdhelp apt repository"
  echo "MD5Sum:"
  for f in Packages Packages.gz; do
    printf " %s %s %s\n" "$(md5sum "$REPO/$f" | cut -d' ' -f1)" "$(wc -c < "$REPO/$f")" "$f"
  done
  echo "SHA256:"
  for f in Packages Packages.gz; do
    printf " %s %s %s\n" "$(sha256sum "$REPO/$f" | cut -d' ' -f1)" "$(wc -c < "$REPO/$f")" "$f"
  done
} > "$REPO/Release"

SIGNED=0
if [ -n "${CMDHELP_GPG_KEY_FILE:-}" ] && [ -s "$CMDHELP_GPG_KEY_FILE" ]; then
  GNUPGHOME=$(mktemp -d); export GNUPGHOME; chmod 700 "$GNUPGHOME"
  trap 'rm -rf "$GNUPGHOME"' EXIT
  gpg --batch --quiet --import "$CMDHELP_GPG_KEY_FILE"
  FPR=$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^fpr:/ {print $10; exit}')
  PPF="$GNUPGHOME/pp"; printf '%s' "${CMDHELP_GPG_PASSPHRASE:-}" > "$PPF"
  G="--batch --no-verbose --pinentry-mode loopback --passphrase-file $PPF --digest-algo sha256"
  # shellcheck disable=SC2086
  gpg $G -u "$FPR" --clearsign  -o "$REPO/InRelease"  "$REPO/Release"
  # shellcheck disable=SC2086
  gpg $G -u "$FPR" --armor --detach-sign -o "$REPO/Release.gpg" "$REPO/Release"
  gpg --batch --verify "$REPO/InRelease"  >/dev/null 2>&1
  gpg --batch --verify "$REPO/Release.gpg" "$REPO/Release" >/dev/null 2>&1
  # public key (same file name the RPM side uses, so one key serves both)
  gpg --batch --armor --export "$FPR" > "$SITE/RPM-GPG-KEY-cmdhelp"
  gpg --batch --export "$FPR" > "$SITE/cmdhelp-archive-keyring.gpg"     # binary keyring for signed-by=
  SIGNED=1
  echo "::notice::deb repo signed with $FPR"
else
  echo "::warning::no GPG key: apt repo is unsigned (install needs [trusted=yes])"
fi

cat > "$SITE/cmdhelp.list" <<EOF
# /etc/apt/sources.list.d/cmdhelp.list
deb [signed-by=/usr/share/keyrings/cmdhelp.gpg] $SITE_URL/deb/ ./
EOF
echo "deb-signed=$SIGNED"
