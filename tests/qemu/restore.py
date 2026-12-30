#!/usr/bin/env python3
"""Make a restore point, damage the system and go back, on an installed system.

restore.py DISK VARS {bios|uefi} [--encrypted] [--recovery]

DISK is a disk made by install.py. It is not changed. With --recovery the desktop
is broken too, and the restore starts from "NEX OS Recovery" in the boot menu.
"""
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vm import VM  # noqa: E402

PASSWORD, PASSPHRASE = "nextest2026", "luks2026nex"
base, nvram, firmware = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3]
encrypted, recovery = "--encrypted" in sys.argv, "--recovery" in sys.argv
name = f"restore-{firmware}" + ("-luks" if encrypted else "") + ("-recovery" if recovery else "")
disk, own = base.with_name(f"{name}.qcow2"), base.with_name(f"{name}-vars.fd")
subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(disk)], check=True)
if firmware == "uefi":
    own.write_bytes(nvram.read_bytes())
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[-900:] if detail else ''}", flush=True)
    return ok


def bootid():
    try:
        return vm.sh("cat /proc/sys/kernel/random/boot_id", 2)[1].strip()
    except (TimeoutError, OSError):
        return ""


def start(old=""):
    """Wait for the next start of the system, and open the encrypted disk on the way."""
    end = time.time() + 900
    while old and time.time() < end and bootid() == old:  # still the system before the restart
        time.sleep(3)
    if encrypted:
        time.sleep(12)
        vm.shot("passphrase")
        vm.type(PASSPHRASE + "\n")
    vm.wait_shell(400)


vm = VM(name, firmware, disk=disk, ram=3072, vars_file=own if firmware == "uefi" else None)
try:
    start()
    vm.wait_for("pgrep -x slick-greeter", 200)
    code, out = vm.sh("LANG=C.UTF-8 nex-backup create --comment Test", 1500)
    check("a restore point is made", code == 0, out)
    point = vm.sh("nex-backup list | grep -oE '[0-9]{4}-[0-9-]+_[0-9-]+' | tail -1")[1]
    before = vm.sh("dpkg-query -W | md5sum; md5sum /usr/bin/nex-doctor /etc/fstab")[1]
    # What must go back, and what must stay.
    vm.sh("rm /usr/bin/nex-doctor; echo broken > /etc/fstab.new; echo later > /etc/later; dpkg --purge --force-all mousepad hunspell-id; "
          "echo mine > /home/next/later; chown next: /home/next/later")
    if recovery:
        vm.sh("rm -r /usr/share/xfce4 /usr/lib/x86_64-linux-gnu/xfce4; rm /usr/sbin/lightdm")
        old = bootid()
        vm.sh("grub-reboot nex-recovery; sync; systemctl --no-block reboot")
        start(old)
        menu = "pgrep -f '^/bin/bash /usr/lib/nex/rescue' >/dev/null"
        check("the recovery menu starts", vm.wait_for(f"{menu} && pgrep -x su", 120))
        time.sleep(2)
        vm.type(PASSWORD + "\n")
        vm.wait_for(f"{menu} && ! pgrep -x su", 30)
        time.sleep(3)
        vm.type("1\n")
        time.sleep(8)
        vm.shot("points")
        vm.type(point + "\n")
        time.sleep(4)
        vm.shot("question")
        old = bootid()
        vm.type("y\n")
        time.sleep(20)
        vm.shot("working")
    else:
        old = bootid()
        # The question is answered on a terminal; a pipe is refused.
        vm.sh(f"(sleep 5; echo y; sleep 900) | LANG=C.UTF-8 nohup script -qec 'nex-backup restore {point}' /var/tmp/r.log >/dev/null 2>&1 &")
        time.sleep(15)
        print(vm.sh("tail -c 500 /var/tmp/r.log")[1], flush=True)
    begin = time.time()
    start(old)
    check("the computer restarts by itself", bootid() not in ("", old), f"{time.time() - begin:.0f} s")
    check("programs and settings are back", vm.sh("dpkg-query -W | md5sum; md5sum /usr/bin/nex-doctor /etc/fstab")[1] == before)
    check("later changes of the system are gone", vm.sh("! ls /etc/later /etc/fstab.new")[0] == 0)
    check("files of the user stay", vm.sh("grep -qx mine /home/next/later")[0] == 0)
    check("packages are consistent", vm.sh("test -z \"$(dpkg --audit)\"")[0] == 0)
    check("login screen appears", vm.wait_for("pgrep -x slick-greeter", 240))
    time.sleep(25)
    vm.type(PASSWORD + "\n")
    check("password login opens the desktop", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel", 240))
    time.sleep(15)
    vm.shot("desktop")
    check("no failed services", vm.sh("test -z \"$(systemctl --failed --plain --no-legend)\"")[0] == 0, vm.sh("systemctl --failed --plain --no-legend")[1])
    old = bootid()
    vm.sh("systemctl --no-block reboot")
    start(old)
    check("it starts once more", bootid() not in ("", old))
    vm.sh("systemctl --no-block poweroff")
    check("shutdown", vm.wait_exit(150))
finally:
    vm.close()
    disk.unlink(missing_ok=True)
print(f"\n{name}: {'all tests passed' if not fails else f'{fails} failed'}")
sys.exit(bool(fails))
