#!/usr/bin/env python3
"""Update an installed older version to the packages of this source tree.

update.py DISK VARS PACKAGES VERSION

DISK comes from "test-qemu.sh install uefi" with an older ISO. It is not changed.
"""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from recovery import audit, recovery  # noqa: E402
from vm import VM, serve  # noqa: E402

PASSWORD = "nextest2026"
base, nvram, packages, version = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
disk, own = base.with_name("update.qcow2"), base.with_name("update-vars.fd")
subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(disk)], check=True)
own.write_bytes(nvram.read_bytes())
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[-900:] if detail else ''}", flush=True)
    return ok


def guest(label, script, show=False, timeout=60):
    code, out = vm.sh(script, timeout)
    return check(label, code == 0, out if show or code else "")


source = serve(packages)
vm = VM("update", "uefi", disk=disk, ram=3072, vars_file=own)
try:
    vm.wait_shell(400)
    vm.wait_for("ip route | grep -q default", 60)
    guest("old version", "dpkg-query -W -f '${Version}' nex-base", True)
    vm.sh("echo mine > /home/next/file; systemctl stop packagekit unattended-upgrades apt-daily.timer apt-daily-upgrade.timer")
    vm.sh(f"rm -f /etc/apt/sources.list.d/nex.sources; echo '{source}' > /etc/apt/sources.list.d/nex-test.list")
    guest("update installs", "export DEBIAN_FRONTEND=noninteractive; apt-get update -q && apt-get -y upgrade --with-new-pkgs </dev/null", timeout=1500)
    guest("every NEX package is new", f"dpkg-query -W -f '${{db:Status-Status}} ${{Package}} ${{Version}}\\n' 'nex-*' | grep ^installed | grep -v ' {version}$' && exit 1; dpkg-query -W nex-base", True)
    guest("package database is consistent", "x=$(dpkg --audit); test -z \"$x\" && apt-get check -qq")
    guest("boot menu is complete", "grep -q \"^menuentry 'NEX OS\" /boot/grub/grub.cfg && grub-script-check /boot/grub/grub.cfg")
    vm.sh("sync; systemctl --no-block reboot")
    time.sleep(20)
    vm.wait_shell(600)
    check("login screen appears", vm.wait_for("pgrep -x slick-greeter", 240))
    time.sleep(25)
    vm.type(PASSWORD + "\n")
    check("password login opens the desktop", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel", 240))
    time.sleep(15)
    vm.shot("desktop")
    guest("no failed services", "x=$(systemctl --failed --plain --no-legend); test -z \"$x\" || { echo \"$x\"; false; }")
    guest("files of the user are still there", "grep -qx mine /home/next/file")
    audit(vm, check)
    recovery(vm, check, guest, PASSWORD)
    guest("files of the user are still there after the recovery", "grep -qx mine /home/next/file")
    vm.sh("systemctl --no-block poweroff")
    check("shutdown", vm.wait_exit(150))
finally:
    vm.close()
    disk.unlink(missing_ok=True)
print(f"\nupdate: {'all tests passed' if not fails else f'{fails} failed'}")
sys.exit(bool(fails))
