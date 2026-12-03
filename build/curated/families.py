# Groups of related commands. Each member suggests the others as "Related".
# Families are the high-quality source; same-category (top500.txt) fills the rest automatically.
from _dsl import family

# CUPS / printing: the lp* and cups* tools plus cancel all drive the same print system.
family("printing",
       "lp lpr lpstat lpq lprm cancel lpadmin lpoptions lpmove lpinfo "
       "cupsenable cupsdisable cupsaccept cupsreject cupsctl lpc cupsd")

# Disk / filesystem usage and layout.
family("diskspace", "df du ncdu lsblk findmnt mount")

# User and group administration.
family("users", "useradd usermod userdel passwd chage groupadd groupmod groupdel id groups getent")

# firewalld / nftables / iptables firewalling.
family("firewall", "firewall-cmd iptables ip6tables nft ufw")

# systemd service and log management.
family("systemd", "systemctl journalctl systemd-analyze loginctl hostnamectl timedatectl")

# Process inspection and signalling.
family("process", "ps top htop kill killall pkill pgrep pstree nice renice")

# LVM volume management.
family("lvm", "pvcreate vgcreate lvcreate pvs vgs lvs lvextend vgextend lvresize pvdisplay vgdisplay lvdisplay")

# SELinux.
family("selinux", "getenforce setenforce sestatus semanage restorecon chcon getsebool setsebool")

# Network address / routing / sockets.
family("network", "ip ss ping traceroute dig host nslookup nmcli ethtool")
