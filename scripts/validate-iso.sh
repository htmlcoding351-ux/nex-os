#!/usr/bin/env bash
# Inspect an ISO without booting it: checksums, boot records, contents, licences.
# Usage: validate-iso.sh [ISO]
. "$(dirname "$0")/common.sh"
iso=${1:-$NEX_ROOT/output/nex-os-$NEX_VERSION-alpha-xfce-amd64.iso}
[[ -r $iso ]] || die "cannot read $iso"
for c in xorriso unsquashfs lsinitramfs identify; do command -v $c >/dev/null || die "missing tool: $c (xorriso, squashfs-tools, initramfs-tools-core, imagemagick)"; done
work=$(mktemp -d); trap 'chmod -R u+rwX "${work:?}"; rm -rf "${work:?}"' EXIT
fails=0
t() { local n=$1; shift; if "$@" >"$work/out" 2>&1; then echo "ok   $n"; else echo "FAIL $n"; sed 's/^/     /' "$work/out" | head -8; fails=$((fails + 1)); fi; }
q() { grep -q -- "$1" "$2"; }
no() { ! "$@"; }

[[ ! -r $iso.sha256 ]] || t "SHA-256 checksum" bash -c "cd '$(dirname "$iso")' && sha256sum -c '$(basename "$iso").sha256'"
t "smaller than 2 GiB, the limit of GitHub Releases" test "$(stat -Lc %s "$iso")" -lt 2147483648
xorriso -indev "$iso" -report_el_torito plain > "$work/boot" 2>/dev/null
t "BIOS boot image" q "BIOS" "$work/boot"
t "UEFI boot image" q "UEFI" "$work/boot"
[[ $(od -An -tx1 -j510 -N2 "$iso" | tr -d ' ') == 55aa ]] && mbr=0 || mbr=1
t "bootable from USB (hybrid MBR)" test "$mbr" = 0
xorriso -osirrox on -indev "$iso" -extract /boot/grub "$work/grub" -extract /sha256sum.txt "$work/sums" >/dev/null 2>&1 || true
t "boot menu: try" q '"Try NEX OS"' "$work/grub/grub.cfg"
t "boot menu: install" q "nex.mode=install" "$work/grub/grub.cfg"
t "NEX boot theme and fonts" test -s "$work/grub/nex/theme.txt" -a -s "$work/grub/nex/nex-sans-18.pf2"
t "no unreplaced placeholders" no grep -E '@[A-Z_]+@' "$work/grub/grub.cfg"
xorriso -osirrox on -indev "$iso" -extract /live "$work/live" >/dev/null 2>&1
chmod -R u+rwX "$work"   # files on the medium are read-only, also for their owner
fs=$work/live/filesystem.squashfs
unsquashfs -lls "$fs" > "$work/files" 2>/dev/null
initrd=$(find "$work/live" -name 'initrd*' | head -1)
lsinitramfs "$initrd" > "$work/initrd" 2>/dev/null
t "boot splash in the live initramfs" q "themes/nex-boot/nex-boot.script" "$work/initrd"
t "splash script plugin in the initramfs" q "plymouth/script.so" "$work/initrd"
for f in usr/bin/nex-fetch usr/bin/nex-doctor usr/bin/nex-update usr/bin/nex-agent usr/bin/nex-settings usr/bin/nex-hwinfo usr/bin/nex-assistant usr/bin/nex-ai-model usr/lib/nex/assistant/bridge.py usr/bin/nex-copytext usr/bin/nex-files usr/bin/nex-search usr/bin/nex-focus usr/bin/nex-record usr/bin/nex-studio usr/lib/nex/studio-engine usr/lib/x86_64-linux-gnu/obs-plugins/linux-capture.so usr/bin/ffmpeg usr/bin/slop usr/lib/nex/python/nexcalc.py usr/lib/nex/python/nexpages.py usr/lib/nex/night-light usr/bin/xfce4-clipman usr/bin/tesseract usr/bin/plank usr/bin/nex-gpu usr/bin/switcherooctl usr/bin/boltctl usr/lib/nex/taskbar usr/lib/nex/blur usr/bin/picom usr/bin/nex-quick usr/bin/nex-check usr/bin/nex-taskbar usr/bin/nex-control usr/bin/nex-boot usr/bin/nex-move usr/bin/deja-dup usr/bin/ntfs-3g usr/lib/nex/python/nexlook.py usr/bin/nex-desktop etc/skel/.config/nex/taskbar usr/bin/nex-welcome usr/bin/nex-backup usr/bin/timeshift usr/bin/gnome-software usr/bin/flatpak usr/bin/libreoffice usr/sbin/cupsd usr/bin/simple-scan usr/share/locale/id/LC_MESSAGES/nex-os.mo usr/share/nex/nex.sources usr/lib/tmpfiles.d/nex-base.conf usr/lib/nex/hermes/bin/hermes \
  usr/bin/calamares usr/lib/nex/installer/lib/libcalamares.so.3.3 etc/calamares/branding/nexos/show.qml usr/share/grub/themes/nex/theme.txt etc/nex/firewall.nft usr/bin/firefox-esr usr/bin/gcc; do
  t "contains /$f" q "squashfs-root/$f\( ->.*\)\?\$" "$work/files"
done
n=$(grep -cE 'root/usr/share/backgrounds/nex/nex-[a-z-]+/nex-[a-z-]+-(dark|light)-[0-9]+x[0-9]+\.png$' "$work/files")
t "40 wallpapers (5 designs, 4 sizes, dark and light)" test "$n" = 40
t "GRUB packages for BIOS and UEFI on the medium" bash -c "grep -q bootloader/bios/grub-pc_ '$work/files' && grep -q bootloader/efi/shim-signed_ '$work/files'"
t "no SSH server" no q "squashfs-root/usr/sbin/sshd\$" "$work/files"
t "no SSH host keys" no q "etc/ssh/ssh_host_" "$work/files"
t "no private home directories" no grep -E 'squashfs-root/(home|root)/.+\.(bash_history|ssh)' "$work/files"
unsquashfs -q -n -d "$work/root" "$fs" etc/shadow etc/machine-id etc/apt usr/lib/os-release usr/share/backgrounds/nex/nex-cyber-core var/lib/dpkg/status > /dev/null 2>&1 || true
chmod -R u+rwX "$work"
t "root password is locked" grep -Eq '^root:[!*]' "$work/root/etc/shadow"
t "machine ID is empty" bash -c "[[ ! -s '$work/root/etc/machine-id' ]] || grep -qx uninitialized '$work/root/etc/machine-id'"
t "identity" q '^ID=nexos' "$work/root/usr/lib/os-release"
t "/etc/os-release is the standard link" q 'squashfs-root/etc/os-release -> ../usr/lib/os-release' "$work/files"
t "no foreign repositories in /etc/apt" bash -c "grep -rhoE 'https?://[^ ]+' '$work/root/etc/apt' --include='*.list' --include='*.sources' | sort -u | grep -vxE 'https?://(deb|security)\.debian\.org/.*' && exit 1 || true"
t "security updates enabled" grep -rq "trixie-security" "$work/root/etc/apt"
for s in 1366x768 1920x1080 2560x1440 3840x2160; do
  t "default wallpaper is exactly $s" test "$(identify -format '%wx%h' "$work/root/usr/share/backgrounds/nex/nex-cyber-core/nex-cyber-core-dark-$s.png")" = "$s"
done
echo; echo "$(basename "$iso"): $(du -h "$iso" | cut -f1), $(grep -c '^Package:' "$work/root/var/lib/dpkg/status") packages"
((fails == 0)) && echo "validation passed" || { echo "$fails checks failed"; exit 1; }
