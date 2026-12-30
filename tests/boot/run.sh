#!/usr/bin/env bash
# nex-boot with an invented computer. Nothing outside a temporary folder is touched.
set -u
tool=$(realpath "$(dirname "$0")/../../configs/system/nex-boot")
r=$(mktemp -d); trap 'rm -rf "${r:?}"' EXIT
export NEX_ROOT_DIR=$r LANG=C.UTF-8 LANGUAGE=
fails=0
is() { if [[ $2 == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1: got '$2', expected '$3'"; fails=$((fails + 1)); fi; }
get() { "$tool" state | sed -n "s/^$1=//p"; }
mkdir -p "$r"/{etc,boot/grub,sys/firmware/efi,boot/efi/EFI/{Boot,nex,Microsoft/Boot}}
echo "menuentry 'NEX OS GNU/Linux' {" > "$r/boot/grub/grub.cfg"
printf '0.0 0 0.0\n0\nUTC\n' > "$r/etc/adjtime"
echo microsoft > "$r/boot/efi/EFI/Microsoft/Boot/bootmgfw.efi"
echo 'code shim.debian,1,Debian' > "$r/boot/efi/EFI/Boot/bootx64.efi"
is "firmware" "$(get firmware)" uefi
is "UTC clock" "$(get clock)" utc
is "GRUB in place of Microsoft's file is seen" "$(get spare)" ours
echo "menuentry 'Windows Boot Manager (on /dev/sda1)' {" >> "$r/boot/grub/grub.cfg"
is "Windows in the menu" "$(get windows)" menu
"$tool" status | grep -q 'nex boot fix'; is "status offers the repair" $? 0
if [[ $EUID == 0 ]]; then "$tool" restore-spare >/dev/null; else unshare -r "$tool" restore-spare >/dev/null; fi
is "spare file is Microsoft's again" "$(get spare)" microsoft
is "the old file is kept" "$(cat "$r/boot/efi/EFI/Boot/bootx64.efi.nex-backup")" 'code shim.debian,1,Debian'
is "Microsoft's own file is untouched" "$(cat "$r/boot/efi/EFI/Microsoft/Boot/bootmgfw.efi")" microsoft
echo 'another system' > "$r/boot/efi/EFI/Boot/bootx64.efi"
is "a file of another system is recognised" "$(get spare)" other
if [[ $EUID == 0 ]]; then "$tool" restore-spare >/dev/null; else unshare -r "$tool" restore-spare >/dev/null; fi
is "and left alone" "$(cat "$r/boot/efi/EFI/Boot/bootx64.efi")" 'another system'
printf '0.0 0 0.0\n0\nLOCAL\n' > "$r/etc/adjtime"
is "local clock" "$(get clock)" local
rm -r "$r/sys/firmware/efi"
is "legacy BIOS has no spare file" "$(get firmware) $(get spare)" "bios none"
"$tool" nonsense >/dev/null; is "unknown command is refused" $? 2
exit $((fails > 0))
