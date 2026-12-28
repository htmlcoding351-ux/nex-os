#!/usr/bin/env bash
# Turn output/packages into a signed APT repository in output/apt. All files sit
# in one folder, because they are published as the files of one GitHub release.
# The private key comes from $NEX_SIGNING_KEY (ASCII armor) and is never stored.
. "$(dirname "$0")/common.sh"
[[ -n ${NEX_SIGNING_KEY:-} ]] || die "NEX_SIGNING_KEY is empty; it must hold the private signing key"
command -v dpkg-scanpackages >/dev/null || die "install dpkg-dev"
repo=$NEX_ROOT/output/apt
mkdir -p "$repo"
find "$repo" -maxdepth 1 -type f -delete
cp "$NEX_DEBS"/nex-*_"$NEX_VERSION"_*.deb "$repo/"
cd "$repo" || exit 1
dpkg-scanpackages --multiversion . 2>/dev/null | sed 's|^Filename: \./|Filename: |' > Packages
gzip -9nk Packages
{
  printf 'Origin: NEX OS\nLabel: NEX OS\nSuite: alpha\nVersion: %s\nArchitectures: amd64 all\nDate: %s\nSHA256:\n' "$NEX_VERSION" "$(LC_ALL=C date -u -R)"
  for f in Packages Packages.gz; do printf ' %s %s %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$(stat -c %s "$f")" "$f"; done
} > Release
GNUPGHOME=$(mktemp -d); export GNUPGHOME
trap 'gpgconf --kill all; rm -rf "${GNUPGHOME:?}"' EXIT
gpg --batch --quiet --import <<< "$NEX_SIGNING_KEY"
gpg --batch --quiet --yes --clearsign -o InRelease Release
# Installed systems must accept it with the public key they already have.
gpg --batch --quiet --dearmor < "$NEX_ROOT/configs/system/nex-archive-keyring.asc" > "$GNUPGHOME/public.gpg"
gpgv --quiet --keyring "$GNUPGHOME/public.gpg" InRelease 2>/dev/null || die "the key does not match configs/system/nex-archive-keyring.asc"
say "Signed repository: $repo ($(grep -c ^Package: Packages) packages, $NEX_VERSION)"
