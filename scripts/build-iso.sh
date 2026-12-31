#!/usr/bin/env bash
# Build the NEX OS live ISO with Debian live-build, inside the build chroot.
. "$(dirname "$0")/common.sh"
need_root
[[ -e $NEX_CHROOT/.nex-ready ]] || die "run scripts/setup-build-env.sh first"
compgen -G "$NEX_DEBS/nex-*.deb" >/dev/null || die "run scripts/build-packages.sh first"
src=$NEX_ROOT/configs/live-build
live=$NEX_CHROOT/srv/nex-live
iso=$NEX_ROOT/output/nex-os-$NEX_VERSION-alpha-xfce-amd64.iso
log=$NEX_ROOT/output/build-iso.log
# zstd builds and boots quickly. For a smaller, slower release image use NEX_COMPRESSION=xz.
compression=${NEX_COMPRESSION:-zstd}

cleanup() { unmount_below "$NEX_CHROOT"; }
trap cleanup EXIT
cleanup
mount -t proc proc "$NEX_CHROOT/proc"
mount -t sysfs sysfs "$NEX_CHROOT/sys"
mount -t devtmpfs devtmpfs "$NEX_CHROOT/dev" 2>/dev/null || mount --bind /dev "$NEX_CHROOT/dev"
mount -t devpts -o ptmxmode=666,newinstance devpts "$NEX_CHROOT/dev/pts"
cp /etc/resolv.conf /etc/hosts "$NEX_CHROOT/etc/"
lb() { chroot "$NEX_CHROOT" env -i HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C.UTF-8 TERM=dumb \
  SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" sh -c 'cd /srv/nex-live && exec lb "$@"' lb "$@"; }

say "Configuring live-build (log: $log)"
mkdir -p "$live"
[[ ! -d $live/config ]] || lb clean >/dev/null 2>&1   # keeps the package cache
find "$live" -mindepth 1 -maxdepth 1 -name config -exec rm -r {} +
lb config noauto \
  --distribution "$NEX_SUITE" --architectures amd64 --archive-areas "main non-free-firmware" \
  --mirror-bootstrap "$NEX_MIRROR" --mirror-chroot "$NEX_MIRROR" --mirror-chroot-security "$NEX_SECURITY_MIRROR" \
  --mirror-binary http://deb.debian.org/debian --mirror-binary-security http://security.debian.org/debian-security \
  --security true --updates true --backports false \
  --apt-recommends false --apt-indices false --firmware-chroot false --firmware-binary false \
  --debian-installer none --memtest none --win32-loader false \
  --binary-images iso-hybrid --bootloaders "grub-pc,grub-efi" --uefi-secure-boot enable \
  --chroot-squashfs-compression-type "$compression" \
  --iso-application "NEX OS" --iso-publisher "NEX OS Project" --iso-volume "NEX_OS_0_12" \
  --image-name nex-os --initramfs live-boot --system live \
  --bootappend-live "boot=live components username=nex user-fullname=NEX hostname=nex-live quiet splash" \
  --bootappend-live-failsafe "boot=live components username=nex hostname=nex-live nomodeset noapic nosplash" > "$log" 2>&1 || { tail -20 "$log"; die "lb config failed"; }
cp "$src"/package-lists/*.list.chroot "$live/config/package-lists/"
install -m755 "$src"/hooks/normal/*.hook.chroot "$live/config/hooks/normal/"
mkdir -p "$live/config/packages.chroot" "$live/config/bootloaders"
cp "$NEX_DEBS"/nex-*.deb "$live/config/packages.chroot/"
rm -f "${live:?}"/config/packages.chroot/nex-desktop-{mate,cinnamon,kde,gnome}_*.deb
"$src/bootloaders/prepare.sh" "$NEX_CHROOT" "$live/config/bootloaders" >> "$log" 2>&1

say "Building the ISO ($compression)"
lb build >> "$log" 2>&1 || { tail -40 "$log"; die "live-build failed"; }
built=$(find "$live" -maxdepth 1 -name '*.iso' | head -1)
[[ -n $built ]] || { tail -40 "$log"; die "live-build produced no ISO"; }
mv "$built" "$iso"
cp "$live/chroot.packages.live" "$NEX_ROOT/output/packages.manifest" 2>/dev/null || true
(cd "$NEX_ROOT/output" && sha256sum "$(basename "$iso")" > "$(basename "$iso").sha256")
say "Created $iso ($(du -h "$iso" | cut -f1))"
