#!/bin/bash
# Security audit of an installed NEX OS; reads only. Run as root: tests/security/audit.sh
# Prints one line for each problem and ends with an error when there is one.
bad=0
problem() { echo "PROBLEM $1"; [[ ${2:-} ]] && sed 's/^/    /' <<< "$2"; bad=1; }
none() { [[ -z $2 ]] || problem "$1" "$(head -20 <<< "$2")"; }
skip=(-path /proc -o -path /sys -o -path /dev -o -path /run -o -path /timeshift -o -path /tmp -o -path /var/tmp)

# Programs that run with the rights of root for everybody. A new one must be looked at first.
known=' at chage chfn chsh crontab dbus-daemon-launch-helper expiry fusermount3 gpasswd mount newgrp passwd pkexec polkit-agent-helper-1 ssh-agent ssh-keysign su sudo umount unix_chkpwd utempter Xorg.wrap '
none "unknown programs with special rights" "$(find / \( "${skip[@]}" \) -prune -o -type f -perm /6000 -print 2>/dev/null | while read -r f; do [[ $known == *" ${f##*/} "* ]] || echo "$f"; done)"
none "files that everybody can change" "$(find / \( "${skip[@]}" \) -prune -o \( -type f -perm -002 -o -type d -perm -002 ! -perm -1000 \) -print 2>/dev/null)"
none "system files that do not belong to root" "$(find /usr /etc /boot -xdev ! -user root -print 2>/dev/null)"
none "readable password hashes" "$(find /etc/shadow* /etc/gshadow* -perm /007 2>/dev/null)"
none "accounts without a password" "$(awk -F: '$2 == "" {print $1}' /etc/shadow)"
none "password hashes that are not yescrypt" "$(awk -F: '$2 ~ /^\$/ && $2 !~ /^\$y\$/ {print $1}' /etc/shadow)"
none "a second root account" "$(awk -F: '$3 == 0 && $1 != "root" {print $1}' /etc/passwd)"
[[ $(passwd -S root | cut -d' ' -f2) == L ]] || problem "root has a password"
none "sudo without a password" "$(grep -rEsh '^[^#]*NOPASSWD' /etc/sudoers /etc/sudoers.d)"
visudo -c >/dev/null 2>&1 || problem "the sudo settings have an error"
for h in /home/*/; do [[ $(stat -c %a "$h") == 700 ]] || problem "other accounts can look into $h"; done
none "private keys in the system" "$(grep -rlsE '^-----BEGIN ([A-Z]+ )?PRIVATE KEY' /etc /usr/share/nex /usr/lib/nex --include='*' | grep -vE '\.pyc?$|^/etc/(ssl/private|NetworkManager)/')"

# Asking a time server opens a UDP port for at most 10 seconds. A port of a real service is still there after 12.
ports() { ss -Hltnup | awk '{print $1, $5, $7}' | grep -Ev ' (127\.[0-9.]+|\[::1\])(%lo)?:|:(68|546|5353) ' | sort -u; }
open=$(ports)
[[ -z $open ]] || { sleep 12; open=$(comm -12 <(echo "$open") <(ports)); }
none "open to the network" "$open"
nft list chain inet nex_firewall input 2>/dev/null | grep -q 'policy drop' || problem "the firewall is off"
command -v sshd >/dev/null && problem "an SSH server is installed"
[[ $(aa-status --enabled; echo $?) == 0 ]] || problem "AppArmor is off"

while read -r key want; do
    got=$(sysctl -n "$key" 2>/dev/null)
    [[ ${got:-0} -ge $want ]] || problem "$key is ${got:-missing}, not $want"
done <<'K'
kernel.kptr_restrict 1
kernel.dmesg_restrict 1
kernel.yama.ptrace_scope 1
kernel.unprivileged_bpf_disabled 1
kernel.randomize_va_space 2
fs.protected_symlinks 1
fs.protected_hardlinks 1
fs.protected_fifos 1
fs.protected_regular 1
net.ipv4.tcp_syncookies 1
K

none "package sources that are not checked" "$(grep -rEsi 'trusted=yes|^Trusted: *yes|allow-insecure' /etc/apt | grep -v nex-test)"
none "package sources without encryption or a signature key" "$(grep -rEsh '^URIs:' /etc/apt/sources.list.d | grep -vE 'https://|http://(deb|security)\.debian\.org' )"
apt-config dump | grep -qE 'Unattended-Upgrade "1"' || problem "security updates are not automatic"
[[ $(systemctl is-enabled unattended-upgrades 2>/dev/null) == enabled ]] || problem "unattended-upgrades is not enabled"

((bad)) || echo "no problems found"
exit "$bad"
