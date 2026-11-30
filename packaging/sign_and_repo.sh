#!/bin/sh
# Sign the RPMs, build the yum/dnf repository, sign its metadata, write the .repo file.
#
#   packaging/sign_and_repo.sh DIST_DIR SITE_DIR SITE_URL
#
#   CMDHELP_GPG_KEY_FILE    armored PRIVATE key (RSA). Unset/empty: unsigned repo with gpgcheck=0.
#   CMDHELP_GPG_PASSPHRASE  its passphrase, if it has one.
#
# Run it on an EL8-era rpm (Rocky 8 in CI): signatures made there verify on EL7 through Fedora.
# Newer rpm (6.x) may write signature formats that rpm 4.11 (EL7) can't read.
set -eu
DIST=$1
SITE=$2
SITE_URL=${3%/}

mkdir -p "$SITE/rpm"
cp "$DIST"/*.rpm "$SITE/rpm/"
SIGNED=0
FPR=""
PPF=""

if [ -n "${CMDHELP_GPG_KEY_FILE:-}" ] && [ -s "$CMDHELP_GPG_KEY_FILE" ]; then
  GNUPGHOME=$(mktemp -d)
  export GNUPGHOME
  chmod 700 "$GNUPGHOME"
  trap 'rm -rf "$GNUPGHOME"' EXIT
  gpg --batch --quiet --import "$CMDHELP_GPG_KEY_FILE"
  FPR=$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^fpr:/ {print $10; exit}')
  ALGO=$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^sec:/ {print $4; exit}')
  BITS=$(gpg --batch --with-colons --list-secret-keys | awk -F: '/^sec:/ {print $3; exit}')
  if [ "$ALGO" != 1 ] || [ "$BITS" -lt 3072 ]; then
    echo "::error::signing key must be RSA >= 3072 bits (got algo=$ALGO bits=$BITS): rpm on EL7/EL8 can't verify Ed25519/ECC"
    exit 1
  fi
  PPF=$GNUPGHOME/passphrase
  printf '%s' "${CMDHELP_GPG_PASSPHRASE:-}" > "$PPF"
  GPG_ARGS="--batch --no-verbose --pinentry-mode loopback --passphrase-file $PPF --digest-algo sha256 --no-secmem-warning"

  for r in "$SITE"/rpm/*.rpm; do
    rpmsign --addsign \
      --define "_gpg_name $FPR" \
      --define "_gpg_digest_algo sha256" \
      --define "__gpg_sign_cmd %{__gpg} gpg $GPG_ARGS --no-armor -u $FPR -sbo %{__signature_filename} %{__plaintext_filename}" \
      "$r" >/dev/null
  done
  gpg --batch --armor --export "$FPR" > "$SITE/RPM-GPG-KEY-cmdhelp"
  echo "$FPR" > "$SITE/RPM-GPG-KEY-cmdhelp.fingerprint"

  # prove it with a clean rpm database that only knows our public key
  RDB=$(mktemp -d)
  rpm --dbpath "$RDB" --initdb
  rpm --dbpath "$RDB" --import "$SITE/RPM-GPG-KEY-cmdhelp"
  for r in "$SITE"/rpm/*.rpm; do
    out=$(rpm --dbpath "$RDB" -K "$r")
    echo "$out"
    case "$out" in
      *NOT*|*MISSING*) echo "::error::signature check failed: $out"; exit 1 ;;
      *pgp*|*signatures\ OK*|*signatures*OK*) ;;
      *) echo "::error::no signature found: $out"; exit 1 ;;
    esac
  done
  rm -rf "$RDB"
  SIGNED=1
fi

# gz metadata: readable by EL7 yum (newer createrepo_c defaults to zstd)
createrepo_c --general-compress-type=gz "$SITE/rpm" >/dev/null 2>&1 || createrepo_c "$SITE/rpm" >/dev/null

if [ "$SIGNED" = 1 ]; then
  # repo_gpgcheck: detached, armored signature of the metadata index
  # shellcheck disable=SC2086
  gpg $GPG_ARGS -u "$FPR" --armor --detach-sign --output "$SITE/rpm/repodata/repomd.xml.asc" "$SITE/rpm/repodata/repomd.xml"
  gpg --batch --verify "$SITE/rpm/repodata/repomd.xml.asc" "$SITE/rpm/repodata/repomd.xml"
  cat > "$SITE/cmdhelp.repo" <<EOF
[cmdhelp]
name=cmdhelp
baseurl=$SITE_URL/rpm/
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=$SITE_URL/RPM-GPG-KEY-cmdhelp
metadata_expire=6h
EOF
  echo "::notice::signed with RSA key $FPR"
else
  cat > "$SITE/cmdhelp.repo" <<EOF
[cmdhelp]
name=cmdhelp
baseurl=$SITE_URL/rpm/
enabled=1
gpgcheck=0
repo_gpgcheck=0
metadata_expire=6h
EOF
  echo "::warning::RPM_GPG_PRIVATE_KEY secret not set: publishing an UNSIGNED repository (gpgcheck=0)"
fi
echo "signed=$SIGNED"
