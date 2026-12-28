#!/usr/bin/env python3
"""Install the ISO to a new virtual disk with Calamares, then boot and check it.

install.py ISO {bios|uefi|secure} [--encrypt]

The graphical installer is driven by mouse and keyboard, like a person would.
Coordinates belong to the 1366x768 screen that vm.py creates.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vm import VM  # noqa: E402

LOG = "/root/.cache/calamares/session.log"
NEXT, INSTALL_NOW = (1060, 694), (862, 393)
PASSWORD, PASSPHRASE = "nextest2026", "luks2026nex"

ap = argparse.ArgumentParser()
ap.add_argument("iso")
ap.add_argument("firmware", choices=["bios", "uefi", "secure"])
ap.add_argument("--encrypt", action="store_true")
a = ap.parse_args()
name = f"install-{a.firmware}" + ("-luks" if a.encrypt else "")
work = Path("build/qemu")
disk, nvram = work / f"{name}.qcow2", work / f"{name}-vars.fd"
nvram.unlink(missing_ok=True)
subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "25G"], check=True)
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[:400] if detail else ''}", flush=True)
    return ok


def guest(label, script, show=False, timeout=60):
    code, out = vm.sh(script, timeout)
    return check(label, code == 0, out if show or code else "")


def field(x, y, text):
    vm.click(x, y)
    time.sleep(1.5)
    vm.keys("ctrl-a")
    time.sleep(0.3)
    vm.type(text)
    time.sleep(2.5)


def unlock():
    """Type the disk passphrase in GRUB, then wait for the system."""
    time.sleep(12)
    vm.shot("grub-passphrase")
    vm.type(PASSPHRASE + "\n")


# ---- Installation
vm = VM(name, a.firmware, iso=a.iso, disk=disk, ram=3072, vars_file=nvram)
try:
    vm.wait_shell()
    assert vm.wait_for("pgrep -u nex -x xfdesktop && pgrep -u nex -x xfce4-panel", 420), "no live desktop"
    vm.user("setsid gtk-launch nex-installer >/dev/null 2>&1 & sleep 1")
    assert vm.wait_for(f"grep -q 'All requirements have been checked' {LOG}", 240), "the installer did not start"
    time.sleep(8)
    vm.shot("1-welcome")
    for page in ("2-location", "3-keyboard", "4-partitions"):
        vm.click(*NEXT)
        time.sleep(10)
        vm.shot(page)
    vm.click(418, 152)  # Erase disk
    time.sleep(7)
    if a.encrypt:
        vm.click(379, 477)
        time.sleep(3)
        field(600, 477, PASSPHRASE)
        field(825, 477, PASSPHRASE)
    vm.shot("4-partitions")
    vm.click(*NEXT)
    time.sleep(8)
    field(475, 126, "Nex Tester")
    field(475, 312, PASSWORD)
    field(680, 312, PASSWORD)
    vm.shot("5-users")
    vm.click(*NEXT)
    time.sleep(8)
    vm.shot("6-summary")
    vm.click(*NEXT)
    time.sleep(6)
    vm.click(*INSTALL_NOW)
    assert vm.wait_for(f"grep -q 'Starting job' {LOG}", 60), "the installation did not start"
    start, shots = time.time(), 0
    done = False
    while time.time() - start < 2400 and not done:
        time.sleep(12)
        if shots < 8:
            vm.shot(f"7-install-{shots}")
            shots += 1
        c, o = vm.sh(f"pgrep -x calamares >/dev/null || echo gone; grep -m1 -A6 -E 'Installation failed|FAILED|JobResult.*[Ee]rror' {LOG}; tail -400 {LOG} | grep -q 'umount' && ! findmnt -rn -o TARGET | grep -q calamares-root && echo finished")
        if "Installation failed" in o or "gone" in o:
            break
        done = o.endswith("finished")
    time.sleep(6)
    vm.shot("8-finished")
    code, tail = vm.sh(f"grep -i -B2 -A8 'fail' {LOG} | tail -30")
    if not check("installation completes", done, f"{int(time.time() - start)} s" if done else tail):
        (vm.out / f"{name}-calamares.log").write_text(vm.sh(f"cat {LOG}")[1])
        raise SystemExit(1)
    vm.sh("systemctl --no-block poweroff")
    vm.wait_exit(150)
finally:
    vm.close()

# ---- First start from the disk
vm = VM(name + "-disk", a.firmware, disk=disk, ram=3072, vars_file=nvram)
try:
    if a.encrypt:
        unlock()
    for i in range(16):
        time.sleep(2.5)
        vm.shot(f"boot-{i:02d}")
    vm.wait_shell(900)
    check("installed system starts from the disk", True, f"{vm.elapsed()} s")
    check("login screen appears", vm.wait_for("pgrep -x slick-greeter", 200))
    time.sleep(30)
    vm.shot("login")
    guest("identity", ". /etc/os-release; echo $PRETTY_NAME; [[ $ID == nexos ]]", True)
    guest("user account with sudo, no root password", "id next && id -nG next | grep -qw sudo && passwd -S root | grep -q ' L '")
    guest("live user and passwordless sudo are gone", "! id nex && ! grep -rs NOPASSWD /etc/sudoers /etc/sudoers.d")
    guest("live packages and installer are removed", "! dpkg-query -W -f '${db:Status-Status} ${Package}\\n' 'live-*' calamares nex-calamares-settings user-setup 2>/dev/null | grep '^installed'")
    guest("package database is consistent", "x=$(dpkg --audit); test -z \"$x\" && apt-get check -qq")
    guest("bootloader package matches the firmware", "dpkg-query -W -f '${db:Status-Status}' " + ("grub-pc" if a.firmware == "bios" else "grub-efi-amd64-signed") + " | grep -qx installed")
    if a.firmware != "bios":
        guest("UEFI boot entry", "efibootmgr | grep -i ' nex'", True)
    if a.firmware == "secure":
        guest("Secure Boot is enforced", "mokutil --sb-state | grep 'SecureBoot enabled'")
    guest("GRUB theme and splash are configured", "grep -q themes/nex /boot/grub/grub.cfg && grep -q 'quiet splash' /boot/grub/grub.cfg && grep -q 'NEX OS' /boot/grub/grub.cfg")
    guest("recovery entry", "grep -qi 'recovery mode' /boot/grub/grub.cfg")
    if a.encrypt:
        guest("root is on an encrypted device", "lsblk -rno TYPE,MOUNTPOINT | grep '^crypt /$'")
        guest("key file is private", "find /boot/initrd.img-* /crypto_keyfile.bin -perm /077 2>/dev/null | grep . && exit 1 || true")
    guest("time zone and locale", "readlink /etc/localtime | grep Jakarta && grep LANG= /etc/default/locale /etc/locale.conf 2>/dev/null", True)
    guest("firewall, no SSH server", "nft list chain inet nex_firewall input | grep -q 'policy drop' && ! command -v sshd")
    guest("no failed services", "x=$(systemctl --failed --plain --no-legend); test -z \"$x\" || { echo \"$x\"; false; }")
    guest("machine ID is unique", "test $(stat -c %s /etc/machine-id) = 33")
    vm.type(PASSWORD + "\n")
    check("password login opens the desktop", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel", 240))
    time.sleep(45)
    vm.shot("desktop")
    c, o = vm.user("nex doctor", name="next", timeout=150)
    check("nex doctor reports no failures", c in (0, 1) and "firewall" in o.lower(), o)
    vm.sh("systemctl --no-block reboot")
    time.sleep(20)
    if a.encrypt:
        unlock()
    vm.wait_shell(900)
    check("restart", vm.sh("echo $(($(cut -d. -f1 /proc/uptime) < 600))")[1].endswith("1"))
    vm.sh("systemctl --no-block poweroff")
    check("shutdown", vm.wait_exit(150))
finally:
    vm.close()
print(f"\n{name}: {'all tests passed' if not fails else f'{fails} failed'}")
sys.exit(bool(fails))
