#!/bin/sh
# Install cmdhelp from a built apt repository the way a user would, then run the smoke/key/setv
# tests. Runs INSIDE a Debian/Ubuntu container:
#
#   docker run --rm -v "$PWD:/w" ubuntu:22.04 sh /w/packaging/verify_deb.sh /w/site
#
# If SITE/cmdhelp-archive-keyring.gpg exists the repo must be signed: use it with signed-by and prove a
# tampered index is rejected. Otherwise install with [trusted=yes].
set -eu
SITE=$1
export DEBIAN_FRONTEND=noninteractive

LIST=/etc/apt/sources.list.d/cmdhelp.list
if [ -f "$SITE/cmdhelp-archive-keyring.gpg" ]; then
  SIGNED=1
  mkdir -p /usr/share/keyrings
  cp "$SITE/cmdhelp-archive-keyring.gpg" /usr/share/keyrings/cmdhelp.gpg     # exactly what a user downloads
  echo "deb [signed-by=/usr/share/keyrings/cmdhelp.gpg] file://$SITE/deb/ ./" > "$LIST"
else
  SIGNED=0
  echo "deb [trusted=yes] file://$SITE/deb/ ./" > "$LIST"
fi

# Normal runs use the distro's own repos too: bare images have no python3, and the package's
# "Depends: python3" must resolve from them. CMDHELP_APT_ONLY=1 limits apt to cmdhelp's repo (offline runs).
if [ -n "${CMDHELP_APT_ONLY:-}" ]; then
  APT="apt-get -o Dir::Etc::sourcelist=$LIST -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0"
else
  APT="apt-get"
fi
$APT update -qq
$APT install -y -qq cmdhelp >/dev/null
dpkg -s cmdhelp | sed -n 's/^\(Package\|Version\|Architecture\|Depends\):/  &/p'

# ---- functional checks (same as the RPM path) ----
cmdhelp -V
cmdhelp -e "rsync -avh --delete src/ dst/" --no-color | head -3
python3 -V
python3 "$(dirname "$0")/keytest.py"  /usr/share/cmdhelp/cmdhelp.bash
python3 "$(dirname "$0")/setvtest.py" /usr/share/cmdhelp/setv.bash
picked=$(printf '1\n' | CMDHELP_SIMPLE=1 CMDHELP_LAST_CMD="tar -xzf x.tgz" CMDHELP_LAST_STATUS=2 cmdhelp 2>/dev/null | tail -1)
echo "plain menu picked: $picked"
[ "$picked" = "file x.tgz" ] || { echo "plain menu failed"; exit 1; }

if [ "$SIGNED" = 1 ]; then
  # apt may read Packages or Packages.gz (whichever the Release lists and it prefers), so corrupt both
  rm -f /etc/apt/sources.list.d/cmdhelp.list
  try_update() {   # $1 = repo dir to test; prints apt's output, returns apt's status
    echo "deb [signed-by=/usr/share/keyrings/cmdhelp.gpg] file://$1/ ./" > /etc/apt/sources.list.d/cmdhelp-bad.list
    apt-get -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/cmdhelp-bad.list -o Dir::Etc::sourceparts=- \
            -o APT::Get::List-Cleanup=0 update 2>&1
  }
  expect_reject() {   # $1 = label, $2 = repo dir
    out=$(try_update "$2") && st=0 || st=$?
    if echo "$out" | grep -qiE "Hash Sum mismatch|does not match|invalid signature|not signed|BAD signature|cannot be verified|Some index files failed"; then
      echo "$1: rejected OK"
    else
      echo "$1: ACCEPTED (status=$st)"; echo "$out"; exit 1
    fi
  }

  echo "--- control: an UNTOUCHED copy of the repo is accepted the same way (so the rejections below mean something):"
  T0=$(mktemp -d); chmod 755 "$T0"; cp "$SITE"/deb/* "$T0/"
  if try_update "$T0" | grep -qiE "Hash Sum mismatch|invalid signature|not signed|BAD signature|cannot be verified|Some index files failed|^E:"; then
    echo "control FAILED: a clean repo was rejected, so the tamper results are not trustworthy"; exit 1
  fi
  echo "control: clean repo accepted OK"

  echo "--- tampered package index must be rejected (signed Release pins its hash):"
  # fresh directories every run: apt caches indexes by URL, and a cached index whose hash still
  # matches the signed Release is (rightly) never re-downloaded, which would hide the tampering
  T1=$(mktemp -d); chmod 755 "$T1"; cp "$SITE"/deb/* "$T1/"
  printf 'tampered\n' >> "$T1/Packages"
  printf 'tampered'    >> "$T1/Packages.gz"
  expect_reject "tampered Packages/Packages.gz" "$T1"

  echo "--- a Release edited after signing must be rejected (signature no longer matches):"
  T2=$(mktemp -d); chmod 755 "$T2"; cp "$SITE"/deb/* "$T2/"
  sed -i 's/^Label: cmdhelp/Label: evil/' "$T2/InRelease"
  expect_reject "edited InRelease" "$T2"
fi
echo "verify OK (signed=$SIGNED, apt)"
