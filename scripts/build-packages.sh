#!/usr/bin/env bash
# Build every NEX OS .deb into output/packages. Does not need root.
. "$(dirname "$0")/common.sh"
cd "$NEX_ROOT" || exit 1
command -v cargo >/dev/null || die "cargo is missing; install Rust from https://rustup.rs"
# Binaries must run on Debian 13, which has glibc 2.41.
glibc=$(getconf GNU_LIBC_VERSION | awk '{print $2}')
[[ $(printf '%s\n2.41\n' "$glibc" | sort -V | tail -1) == 2.41 ]] || die "host glibc $glibc is newer than Debian 13's 2.41; build in a Debian 13 container"

say "Artwork"
[[ -f branding/wallpapers/nex-minimal/nex-minimal-light-3840x2160.png ]] || python3 branding/src/generate.py
mkdir -p build/grub-slices
cp branding/grub/{menu,select}_*.png build/grub-slices/
font() { fc-match -f '%{file}' "$1"; }
sans=$(font 'Inter:style=Regular'); mono=$(font 'DejaVu Sans Mono')
for s in 14 18; do grub-mkfont -n "NEX Sans" -s $s -r 0x20-0x24f,0x2010-0x2027 -o "build/grub-slices/nex-sans-$s.pf2" "$sans"; done
grub-mkfont -n "NEX Mono" -s 16 -r 0x20-0x24f,0x2500-0x259f,0x2190-0x2193 -o build/grub-slices/nex-mono-16.pf2 "$mono"

msgfmt -o build/nex-os.mo apps/po/id.po

say "Rust tools"
(cd packages/rust && RUSTFLAGS="--remap-path-prefix=$NEX_ROOT=/nex --remap-path-prefix=${CARGO_HOME:-$HOME/.cargo}=/cargo" cargo build --release --locked)
say "C tools"
make -s -C packages/c/nex-hwinfo clean nex-hwinfo VERSION="$NEX_VERSION"
[[ -e $NEX_CHROOT/usr/include/obs/obs.h ]] || die "libobs is missing in the build chroot; run sudo scripts/setup-build-env.sh"
make -s -C packages/c/nex-studio-engine clean nex-studio-engine SYSROOT="$NEX_CHROOT"

mkdir -p "$NEX_DEBS"
find "$NEX_DEBS" -maxdepth 1 -name 'nex-*.deb' -delete
stage=$(mktemp -d)
trap 'rm -rf "${stage:?}"' EXIT
for dir in packages/debian/*/; do
  name=$(basename "$dir"); root=$stage/$name
  mkdir -p "$root/DEBIAN"
  while read -r src dst mode; do
    [[ -n $src ]] || continue
    if [[ -d $src ]]; then
      mkdir -p "$root$dst"; cp -r "$src/." "$root$dst/"
    else
      install -Dm644 "$src" "$root$dst"
      [[ -z ${mode:-} ]] || chmod "$mode" "$root$dst"
    fi
  done < "$dir/install"
  [[ ! -x $dir/build ]] || "$dir/build" "$root"
  [[ -e $root/usr/share/doc/$name/copyright ]] || install -Dm644 /dev/stdin "$root/usr/share/doc/$name/copyright" <<C
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: NEX OS

Files: *
Copyright: 2026 NEX OS Project
License: GPL-3.0-or-later
 On Debian systems the full text is in /usr/share/common-licenses/GPL-3.
C
  printf '%s (%s) trixie; urgency=medium\n\n  * NEX OS %s.\n\n -- NEX OS Project <maintainers@nexos.invalid>  %s\n' "$name" "$NEX_VERSION" "$NEX_VERSION" \
    "$(LC_ALL=C date -u -R -d "@$SOURCE_DATE_EPOCH")" | gzip -9n > "$root/usr/share/doc/$name/changelog.gz"
  size=$(du -sk --apparent-size "$root" | cut -f1)
  awk -v v="$NEX_VERSION" -v s="$size" '{print} /^Package:/ {print "Version: " v; print "Installed-Size: " s}' "$dir/control" > "$root/DEBIAN/control"
  for s in preinst postinst prerm postrm; do [[ ! -f $dir/$s ]] || install -m755 "$dir/$s" "$root/DEBIAN/$s"; done
  if [[ -d $root/etc ]]; then (cd "$root" && find etc -type f -printf '/%p\n' | sort) > "$root/DEBIAN/conffiles"; fi
  (cd "$root" && find . -path ./DEBIAN -prune -o -type f -printf '%P\0' | sort -z | xargs -0 md5sum) > "$root/DEBIAN/md5sums"
  find "$root" -type d -exec chmod 755 {} +
  find "$root" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
  dpkg-deb --root-owner-group -Zxz -b "$root" "$NEX_DEBS" >/dev/null
done
(cd "$NEX_DEBS" && sha256sum ./*.deb > SHA256SUMS && ls -lh ./*.deb | awk '{print "  " $5 "\t" $9}')
