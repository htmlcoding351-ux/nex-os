#!/usr/bin/env bash
# Remove build results. Only touches build/ and output/ inside this repository.
#   (no option)  live-build work tree and staging files
#   --all        also the build chroot and downloaded packages
#   --output     also finished packages and ISO files
. "$(dirname "$0")/common.sh"
all=0 output=0
for a in "$@"; do case $a in --all) all=1 ;; --output) output=1 ;; *) die "usage: clean-build.sh [--all] [--output]" ;; esac; done
[[ ${NEX_WORK:?} == "${NEX_ROOT:?}/build" ]] || die "unexpected build path"
unmount_below "$NEX_CHROOT"
if grep -q " $NEX_WORK/" /proc/mounts; then die "something is still mounted below build/"; fi
rm -rf --one-file-system "${NEX_CHROOT:?}/srv/nex-live" "${NEX_WORK:?}/grub-slices" "${NEX_WORK:?}/qemu"
((all)) && rm -rf --one-file-system "${NEX_CHROOT:?}" "${NEX_WORK:?}/apt-cache"
((output)) && find "${NEX_ROOT:?}/output" -mindepth 1 -maxdepth 1 ! -name .gitkeep -exec rm -r {} +
say "Clean"
