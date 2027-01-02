#!/bin/sh
# Builds nex-studio.exe on Linux: build.sh [FOLDER]. Needs g++-mingw-w64-x86-64-posix, rsvg-convert and icotool.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/../../output/apps}
mkdir -p "$out"
out=$(cd "$out" && pwd)
version=$(sed -n 's/^NEX_VERSION=//p' "$here/../../scripts/common.sh")
version=$(printf '%s\n0.13.2\n' "$version" | sort -V | tail -1)  # the app can be newer than NEX OS
tmp=$(mktemp -d)
for size in 16 32 48 256; do
    rsvg-convert -w $size -h $size "$here/../../branding/icons/NEX-Cyber/scalable/apps/nex-studio.svg" -o "$tmp/$size.png"
done
icotool -c -o "$tmp/nex-studio.ico" "$tmp/16.png" "$tmp/32.png" "$tmp/48.png" "$tmp/256.png"
cp "$here/nex-studio.rc" "$here/nex-studio.manifest" "$tmp"
(cd "$tmp" && x86_64-w64-mingw32-windres -DNEX_NUMBERS="$(echo "$version" | tr . ,),0" -DNEX_TEXT="\\\"$version\\\"" nex-studio.rc nex-studio.res.o)
x86_64-w64-mingw32-g++-posix -std=c++17 -O2 -Wall -Wextra -Wno-missing-field-initializers -Wno-cast-function-type \
    -municode -mwindows -static -s "$here/nex-studio.cpp" "$tmp/nex-studio.res.o" -o "$out/nex-studio-$version-windows.exe" \
    -lmfplat -lmfreadwrite -lmfuuid -lmf -lole32 -luuid -lgdiplus -lgdi32 -ldwmapi -ld3d11 -ldxgi -luxtheme -lcomctl32 -lcomdlg32 -lshell32 -lshlwapi \
    -lws2_32 -lsecur32 -lcrypt32 -ladvapi32 -loleaut32 -lversion
ls -l "$out/nex-studio-$version-windows.exe"
