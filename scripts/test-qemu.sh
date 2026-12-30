#!/usr/bin/env bash
# Test the ISO in QEMU. Uses KVM when available, emulation otherwise.
#   test-qemu.sh run [bios|uefi]     open a window and use the ISO by hand
#   test-qemu.sh live [bios|uefi|secure] [--quick] [--ram MIB]   automated checks
#   test-qemu.sh install [bios|uefi|secure] [--encrypt|--dualboot]   automated installation to a virtual disk
#   test-qemu.sh desktop {mate|cinnamon|kde|gnome}   add a desktop with "nex desktop", after "install uefi"
#   test-qemu.sh update   update an older system, after "install uefi" with NEX_ISO=OLD.iso
#   test-qemu.sh restore [bios|uefi] [--encrypted] [--recovery]   damage the system and return to a restore point, after "install"
#   test-qemu.sh stability [bios|uefi]   power cuts, full memory and many windows, after "install"
# Virtual disks are files in build/qemu. No real disk is ever used.
. "$(dirname "$0")/common.sh"
iso=${NEX_ISO:-$NEX_ROOT/output/nex-os-$NEX_VERSION-alpha-xfce-amd64.iso}
[[ -r $iso ]] || die "no ISO at $iso; run scripts/build-iso.sh"
command -v qemu-system-x86_64 >/dev/null || die "install qemu-system-x86, qemu-utils, ovmf and python3-pil"
mode=${1:-live}; firmware=${2:-bios}; shift $(($# > 2 ? 2 : $#))
cd "$NEX_ROOT" || exit 1
mkdir -p build/qemu output/tests
case $mode in
  run)
    disk=build/qemu/manual.qcow2
    [[ -e $disk ]] || qemu-img create -q -f qcow2 "$disk" 25G
    # shellcheck disable=SC2054
    args=(-m 4096 -smp 4 -machine q35 -vga virtio -device intel-hda -device hda-duplex -nic user,model=virtio-net-pci
      -drive "file=$disk,if=virtio,format=qcow2" -cdrom "$iso" -boot menu=on,order=dc)
    [[ -w /dev/kvm ]] && args+=(-enable-kvm -cpu host)
    if [[ $firmware == uefi ]]; then
      cp -n /usr/share/OVMF/OVMF_VARS_4M.fd build/qemu/manual-vars.fd
      # shellcheck disable=SC2054
      args+=(-drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd -drive if=pflash,format=raw,file=build/qemu/manual-vars.fd)
    fi
    exec qemu-system-x86_64 "${args[@]}" ;;
  live | install)
    for _ in 1 2 3; do
      code=0
      python3 "tests/qemu/$mode.py" "$iso" "$firmware" "$@" || code=$?
      ((code == 75)) || exit "$code"   # 75: QEMU itself crashed
      say "Starting the test again"
    done
    exit 75 ;;
  stability)
    for _ in 1 2 3; do
      code=0
      python3 tests/qemu/stability.py "build/qemu/install-$firmware.qcow2" "build/qemu/install-$firmware-vars.fd" "$firmware" "$@" || code=$?
      ((code == 75)) || exit "$code"
      say "Starting the test again"
    done
    exit 75 ;;
  restore)   # after "install" with the same firmware and --encrypt
    file=build/qemu/install-$firmware; [[ " $* " == *" --encrypted "* ]] && file+=-luks
    for _ in 1 2 3; do
      code=0
      python3 tests/qemu/restore.py "$file.qcow2" "$file-vars.fd" "$firmware" "$@" || code=$?
      ((code == 75)) || exit "$code"
      say "Starting the test again"
    done
    exit 75 ;;
  desktop)   # after "install uefi"
    [[ -n ${NEX_PACKAGES:-} ]] || NEX_PACKAGES=$NEX_DEBS
    export NEX_PACKAGES
    for _ in 1 2 3; do
      code=0
      python3 tests/qemu/desktops.py build/qemu/install-uefi.qcow2 build/qemu/install-uefi-vars.fd "$firmware" || code=$?
      ((code == 75)) || exit "$code"
      say "Starting the test again"
    done
    exit 75 ;;
  update)   # after "install uefi" with an older ISO in NEX_ISO
    for _ in 1 2 3; do
      code=0
      python3 tests/qemu/update.py build/qemu/install-uefi.qcow2 build/qemu/install-uefi-vars.fd "$NEX_DEBS" "$NEX_VERSION" || code=$?
      ((code == 75)) || exit "$code"
      say "Starting the test again"
    done
    exit 75 ;;
  *) die "usage: test-qemu.sh {run|live|install|stability|restore} [bios|uefi|secure] | desktop {mate|cinnamon|kde|gnome} | update" ;;
esac
