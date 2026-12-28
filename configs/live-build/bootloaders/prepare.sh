#!/bin/sh
# Assemble the ISO's GRUB menu: prepare.sh BUILD_CHROOT TARGET_DIR
set -eu
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd)
target=$2/grub-pc
mkdir -p "$target/nex"
cp "$here"/grub-pc/*.cfg "$target/"
cp "$root"/branding/grub/theme.txt "$root"/branding/grub/background.png "$root"/branding/grub/logo.png "$root"/build/grub-slices/* "$target/nex/"
cp "$1/usr/share/grub/unicode.pf2" "$target/nex/unicode.pf2"
