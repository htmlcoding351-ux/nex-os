#!/usr/bin/env bash
# Set the NEX OS version everywhere: set-version.sh 0.3.1
set -euo pipefail
new=${1:-}
[[ $new =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "usage: set-version.sh MAJOR.MINOR.PATCH" >&2; exit 2; }
cd "$(dirname "$0")/.."
old=$(sed -n 's/^NEX_VERSION=//p' scripts/common.sh)
[[ $new != "$old" && $(printf '%s\n%s\n' "$old" "$new" | sort -V | tail -1) == "$new" ]] || { echo "the new version must be higher than $old" >&2; exit 1; }
o=${old//./\\.}; os=${old%.*}; ns=${new%.*}; oe=${os//./\\.}
sed -i "s/^NEX_VERSION=$o\$/NEX_VERSION=$new/" scripts/common.sh
sed -i "s/^VERSION ?= $o\$/VERSION ?= $new/" packages/c/nex-hwinfo/Makefile
sed -i "s/^version = \"$o\"\$/version = \"$new\"/" packages/rust/Cargo.toml
(cd packages/rust && cargo update --quiet --workspace --offline)
sed -i "s/$o/$new/g" docs/installation.md
sed -i "s/NEX_OS_${os//./_}/NEX_OS_${ns//./_}/" scripts/build-iso.sh
sed -i "s/NEX OS $oe/NEX OS $ns/g; s/\"$oe/\"$ns/g" configs/system/os-release configs/calamares/branding/nexos/branding.desc
sed -i "s/NEX OS $oe Alpha/NEX OS $ns Alpha/g" configs/live-build/hooks/normal/0500-nex.hook.chroot
sed -i "s/Status: $oe Alpha/Status: $ns Alpha/" README.md
echo "$old -> $new. Now commit, push and start the build on GitHub."
