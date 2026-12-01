#!/bin/sh
# Install cmdhelp from a built repository directory the way a user would, then check signatures.
# Runs INSIDE a distro container (CentOS 7, Rocky 8/9, Fedora):
#
#   docker run --rm -v "$PWD:/w" centos:7 sh /w/packaging/verify_repo.sh /w/site
#
# If SITE/RPM-GPG-KEY-cmdhelp exists the repo must be signed: install with gpgcheck=1 and
# repo_gpgcheck=1, then prove a tampered RPM is rejected.
set -eu
SITE=$1

if [ -f /etc/centos-release ] && grep -q "release 6" /etc/centos-release; then
  # EL6: base from the CentOS vault, python34 from the EPEL6 archive (EPEL6 never had anything newer)
  rm -f /etc/yum.repos.d/*.repo
  cat > /etc/yum.repos.d/el6-archive.repo <<'EOF6'
[base]
name=CentOS 6.10 base (vault)
baseurl=http://vault.centos.org/6.10/os/$basearch/
gpgcheck=0
[updates]
name=CentOS 6.10 updates (vault)
baseurl=http://vault.centos.org/6.10/updates/$basearch/
gpgcheck=0
[epel]
name=EPEL 6 (archive)
baseurl=http://archives.fedoraproject.org/pub/archive/epel/6/$basearch/
gpgcheck=0
EOF6
  PM=yum
elif [ -f /etc/centos-release ] && grep -q "release 7" /etc/centos-release; then
  sed -i -e "s/^mirrorlist/#mirrorlist/" -e "s|^#baseurl=http://mirror.centos.org|baseurl=http://vault.centos.org|" \
    /etc/yum.repos.d/CentOS-*.repo
  PM=yum
else
  PM=dnf
fi

if [ -f "$SITE/RPM-GPG-KEY-cmdhelp" ]; then
  SIGNED=1
  CHECK="gpgcheck=1
repo_gpgcheck=1
gpgkey=file://$SITE/RPM-GPG-KEY-cmdhelp"
else
  SIGNED=0
  CHECK="gpgcheck=0"
fi
cat > /etc/yum.repos.d/cmdhelp-test.repo <<EOF
[cmdhelp-test]
name=cmdhelp test
baseurl=file://$SITE/rpm/
enabled=1
$CHECK
EOF

$PM -q -y install cmdhelp
rpm -q cmdhelp
cmdhelp -V
cmdhelp -e "rsync -avh --delete src/ dst/" --no-color | head -3
python3 -V
head -8 /usr/bin/cmdhelp | grep -q "python3.6" && echo "wrapper picks the newest python3.x"
# press the real keys in a real interactive bash (catches bash 4.1/4.2 keymap errors)
python3 "$(dirname "$0")/keytest.py" /usr/share/cmdhelp/cmdhelp.bash
# setv in a real interactive bash: no echo, masked line, $? kept, history clean, TTL (bash 4.1 on EL6)
python3 "$(dirname "$0")/setvtest.py" /usr/share/cmdhelp/setv.bash
# keybinding fallback path (plain menu), driven without a terminal: pick suggestion 1 after a failed tar
picked=$(printf '1\n' | CMDHELP_SIMPLE=1 CMDHELP_LAST_CMD="tar -xzf x.tgz" CMDHELP_LAST_STATUS=2 cmdhelp 2>/dev/null | tail -1)
echo "plain menu picked: $picked"
[ "$picked" = "file x.tgz" ] || { echo "plain menu failed"; exit 1; }

if [ "$SIGNED" = 1 ]; then
  echo "--- signature on the installed package:"
  rpm -q --qf '%{SIGPGP:pgpsig}\n' cmdhelp
  rpm -q --qf '%{SIGPGP:pgpsig}\n' cmdhelp | grep -qi "key id" || { echo "installed package is NOT signed"; exit 1; }
  rpm -qa 'gpg-pubkey*' | grep -q . || { echo "public key was not imported"; exit 1; }

  echo "--- tampered RPM must be rejected:"
  r=$(ls "$SITE"/rpm/*.rpm | head -1)
  cp "$r" /tmp/tampered.rpm
  size=$(wc -c < /tmp/tampered.rpm)
  printf 'X' | dd of=/tmp/tampered.rpm bs=1 seek=$((size - 200)) conv=notrunc 2>/dev/null
  if rpm -K /tmp/tampered.rpm; then
    echo "TAMPERED PACKAGE PASSED rpm -K"
    exit 1
  fi
  echo "tampered package rejected: OK"
fi
echo "verify OK (signed=$SIGNED, $PM)"
