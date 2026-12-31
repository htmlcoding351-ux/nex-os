#!/usr/bin/env bash
# Prepare a Debian trixie chroot with live-build. Works on Debian and Ubuntu hosts.
# Everything stays inside build/; no disk or partition of this computer is touched.
. "$(dirname "$0")/common.sh"
need_root

free_gb=$(df --output=avail -BG "$NEX_ROOT" | tail -1 | tr -dc 0-9)
mem_gb=$(awk '/MemTotal/ {printf "%d", $2/1048576}' /proc/meminfo)
say "Host: $(. /etc/os-release; echo "$PRETTY_NAME"), $(nproc) CPUs, ${mem_gb} GiB RAM, ${free_gb} GiB free"
[[ $(uname -m) == x86_64 ]] || die "an x86_64 computer is required"
((free_gb >= 20)) || die "20 GiB of free disk space is required"
((mem_gb >= 3)) || die "4 GiB of RAM is required"

missing=()
for c in debootstrap:debootstrap rsvg-convert:librsvg2-bin python3:python3 gcc:gcc make:make msgfmt:gettext grub-mkfont:grub-common fc-match:fontconfig patch:patch; do
  command -v "${c%%:*}" >/dev/null || missing+=("${c##*:}")
done
[[ -r /usr/share/keyrings/debian-archive-keyring.gpg ]] || missing+=(debian-archive-keyring)
[[ $(fc-match -f '%{family}' Inter 2>/dev/null) == *Inter* ]] || missing+=(fonts-inter)
if ((${#missing[@]})); then
  say "Installing host packages: ${missing[*]}"
  apt-get update -q
  apt-get install -y -q --no-install-recommends "${missing[@]}"
fi
command -v cargo >/dev/null || say "Rust is not installed. build-packages.sh needs it: https://rustup.rs"

# Headers and libraries of Debian for the engine of NEX Studio; the compiler itself is the one of this computer.
studio_libraries() {
  [[ -e $NEX_CHROOT/usr/include/obs/obs.h && -e $NEX_CHROOT/usr/include/xcb/composite.h && -e $NEX_CHROOT/usr/include/xcb/shm.h ]] && return
  chroot "$NEX_CHROOT" apt-get update -q
  DEBIAN_FRONTEND=noninteractive chroot "$NEX_CHROOT" apt-get install -y -q --no-install-recommends gcc libc6-dev libobs-dev libx11-dev libxcb-composite0-dev libxcb-shm0-dev
}

# One library of Debian's installer with a fix that Debian does not have yet; see packages/patches.
# It is built from Debian's own source, with Debian's own options, and only for the tested version.
installer_library() {
  local version=3.3.14-1 patch=$NEX_ROOT/packages/patches/calamares-progress-thread.patch out=$NEX_CHROOT/opt/nex-installer sum work
  sum="$version $(sha256sum < "$patch")"
  [[ $(cat "$out/built" 2>/dev/null) != "$sum" ]] || return 0
  say "Building the corrected library of the installer"
  echo "deb-src $NEX_MIRROR $NEX_SUITE main" > "$NEX_CHROOT/etc/apt/sources.list.d/nex-source.list"
  chroot "$NEX_CHROOT" apt-get update -q
  DEBIAN_FRONTEND=noninteractive chroot "$NEX_CHROOT" apt-get build-dep -y -q --no-install-recommends "calamares=$version"
  mkdir -p "$out"
  work=$(mktemp -d "$out/source.XXXXXX")
  chmod 755 "$work"
  chroot "$NEX_CHROOT" sh -ec 'cd "$1"; apt-get source -q --only-source "calamares=$2"' sh "${work#"$NEX_CHROOT"}" "$version"
  patch -d "$work/calamares-${version%-*}" -p1 < "$patch"
  chroot "$NEX_CHROOT" sh -ec 'cd "$1"
    cmake -S "calamares-$2" -B b -DCMAKE_BUILD_TYPE=None -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_INSTALL_LIBDIR=lib/x86_64-linux-gnu \
      -DCMAKE_CXX_FLAGS="$(dpkg-buildflags --get CXXFLAGS) $(dpkg-buildflags --get CPPFLAGS)" -DCMAKE_SHARED_LINKER_FLAGS="$(dpkg-buildflags --get LDFLAGS)" \
      -DWEBVIEW_FORCE_WEBKIT=1 -DKDE_INSTALL_USE_QT_SYS_PATHS=ON >cmake.log || { tail -40 cmake.log; exit 1; }
    cmake --build b --target calamares --parallel "$(nproc)"' sh "${work#"$NEX_CHROOT"}" "${version%-*}"
  install -m644 "$(readlink -f "$work"/b/libcalamares.so)" "$out/libcalamares.so.3.3"
  chroot "$NEX_CHROOT" strip --strip-unneeded /opt/nex-installer/libcalamares.so.3.3
  echo "$sum" > "$out/built"
}

if [[ -e $NEX_CHROOT/.nex-ready ]]; then
  studio_libraries
  installer_library
  say "Build chroot is ready: $NEX_CHROOT"
  exit 0
fi
say "Creating a Debian $NEX_SUITE build chroot from $NEX_MIRROR"
unmount_below "$NEX_CHROOT"
[[ ! -e $NEX_CHROOT ]] || die "an unfinished chroot exists; run scripts/clean-build.sh --all first"
mkdir -p "$NEX_CHROOT"
debootstrap --variant=minbase --arch=amd64 --keyring=/usr/share/keyrings/debian-archive-keyring.gpg \
  --include=ca-certificates "$NEX_SUITE" "$NEX_CHROOT" "$NEX_MIRROR"
printf '#!/bin/sh\nexit 101\n' > "$NEX_CHROOT/usr/sbin/policy-rc.d"; chmod 755 "$NEX_CHROOT/usr/sbin/policy-rc.d"
cp /etc/resolv.conf /etc/hosts "$NEX_CHROOT/etc/"
DEBIAN_FRONTEND=noninteractive chroot "$NEX_CHROOT" apt-get install -y -q --no-install-recommends \
  live-build debootstrap squashfs-tools xorriso mtools dosfstools cpio rsync file grub-common grub-pc-bin grub-efi-amd64-bin \
  apt-utils dpkg-dev isolinux syslinux-common librsvg2-bin
studio_libraries
installer_library
touch "$NEX_CHROOT/.nex-ready"
say "Done: live-build $(chroot "$NEX_CHROOT" dpkg-query -W -f '${Version}' live-build)"
