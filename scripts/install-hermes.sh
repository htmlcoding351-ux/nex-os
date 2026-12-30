#!/usr/bin/env bash
# Install Hermes Agent (MIT, Nous Research) for the current user in its own
# virtual environment. Every download is checked against a pinned SHA-256 hash.
set -euo pipefail

target=${XDG_DATA_HOME:-$HOME/.local/share}/nex/hermes
lock=
for f in /usr/share/nex/hermes-requirements.txt "$(dirname "$(readlink -f "$0")")/../agent/hermes-requirements.txt"; do
  [[ -r $f ]] && { lock=$f; break; }
done

die() { echo "install-hermes: $*" >&2; exit 1; }
[[ $EUID -ne 0 ]] || die "do not run this as root; the assistant belongs to your own account"
[[ -n $lock ]] || die "the version lock file is missing"
command -v python3 >/dev/null || die "python3 is not installed"
python3 -c 'import sys; sys.exit(sys.version_info[:2] != (3, 13))' || die "Python 3.13 is required (the version in NEX OS)"
python3 -c 'import venv, ensurepip' 2>/dev/null || die "python3-venv is missing; run: sudo apt install python3-venv"

case ${1:-} in
  --remove)
    # Only the program is removed. Conversations and settings in ~/.hermes stay.
    rm -rf -- "$target"
    echo "Hermes Agent was removed. Your data in ~/.hermes was kept."
    exit 0 ;;
  --yes) ;;
  "")
    echo "This downloads Hermes Agent and its libraries from pypi.org (about 60 MB,"
    echo "160 MB installed) into $target."
    read -r -p "Continue? [y/N] " a
    [[ ${a,,} == y || ${a,,} == yes || ${a,,} == ya ]] || { echo "Nothing was installed."; exit 0; } ;;
  *) die "usage: install-hermes.sh [--yes | --remove]" ;;
esac

umask 077
mkdir -p "$(dirname "$target")"
# Build beside the old copy, so a failed download leaves the working one in place.
# The venv is created at its final path because its scripts embed that path.
backup=
if [[ -e $target ]]; then backup=$target.old; rm -rf -- "$backup"; mv -- "$target" "$backup"; fi
restore() { rm -rf -- "$target"; [[ -z $backup ]] || mv -- "$backup" "$target"; echo "Installation failed; the previous state was restored." >&2; }
trap restore ERR INT TERM
python3 -m venv "$target"
"$target/bin/pip" install --quiet --disable-pip-version-check --no-deps --only-binary=:all: --require-hashes -r "$lock"
# No "pip check": agent/hermes-security.txt replaces versions that Hermes pins exactly.
"$target/bin/hermes" --version
trap - ERR INT TERM
[[ -z $backup ]] || rm -rf -- "$backup"
echo
echo "Installed. Next, choose a provider and model:  nex agent setup"
