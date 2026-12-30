# shellcheck shell=bash
# Shared settings for the NEX OS build scripts.
set -euo pipefail
NEX_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
NEX_VERSION=0.10.0
NEX_SUITE=trixie
# The commit time (or a fixed date) makes repeated builds produce the same files.
SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git -C "$NEX_ROOT" log -1 --format=%ct 2>/dev/null || echo 1767225600)}
export SOURCE_DATE_EPOCH
NEX_MIRROR=${NEX_MIRROR:-http://deb.debian.org/debian}
NEX_SECURITY_MIRROR=${NEX_SECURITY_MIRROR:-http://deb.debian.org/debian-security}
NEX_WORK=$NEX_ROOT/build
NEX_CHROOT=$NEX_WORK/chroot-$NEX_SUITE
NEX_DEBS=$NEX_ROOT/output/packages
export NEX_ROOT NEX_VERSION NEX_SUITE NEX_MIRROR NEX_SECURITY_MIRROR NEX_WORK NEX_CHROOT NEX_DEBS

say() { printf '\033[36m==>\033[0m %s\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }
need_root() { [[ $EUID -eq 0 ]] || die "run this with sudo; it creates a build chroot under build/"; }

# Unmount everything below a directory inside build/, deepest first.
unmount_below() {
  local dir; dir=$(realpath -m "$1")
  [[ $dir == "$NEX_WORK"/* ]] || die "refusing to unmount outside build/: $dir"
  awk -v d="$dir/" 'index($2, d) == 1 {print $2}' /proc/mounts | sort -r | while read -r m; do umount "$m" || umount -l "$m"; done
}
