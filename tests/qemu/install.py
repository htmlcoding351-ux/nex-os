#!/usr/bin/env python3
"""Install the ISO to a new virtual disk with Calamares, then boot and check it.

install.py ISO {bios|uefi|secure} [--encrypt] [--door] [--dualboot]

--door uses the boot entry "Install NEX OS" instead of the live desktop.
--dualboot starts with a disk that has Windows on it (see windows.py), keeps it,
and starts both systems.
The graphical installer is driven by mouse and keyboard, like a person would.
Coordinates are positions inside the installer window.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from PIL import Image  # noqa: E402
from vm import VM  # noqa: E402
import windows  # noqa: E402

LOG = "/root/.cache/calamares/session.log"
ORIGIN, SIZE = [171, 80], [1024, 600]  # of the installer window, see measure()
PASSWORD, PASSPHRASE = "nextest2026", "luks2026nex"

ap = argparse.ArgumentParser()
ap.add_argument("iso")
ap.add_argument("firmware", choices=["bios", "uefi", "secure"])
ap.add_argument("--encrypt", action="store_true")
ap.add_argument("--door", action="store_true")
ap.add_argument("--dualboot", action="store_true")
a = ap.parse_args()
name = f"install-{a.firmware}" + ("-luks" if a.encrypt else "") + ("-dualboot" if a.dualboot else "")
work = Path("build/qemu")
disk, nvram = work / f"{name}.qcow2", work / f"{name}-vars.fd"
nvram.unlink(missing_ok=True)
subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", str(disk), "40G" if a.dualboot else "25G"], check=True)
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[:400] if detail else ''}", flush=True)
    return ok


def guest(label, script, show=False, timeout=60):
    code, out = vm.sh(script, timeout)
    return check(label, code == 0, out if show or code else "")


def measure():
    """Find the installer window; it grows when a page needs more room."""
    # xdotool counts the title bar twice for some windows; xwininfo does not.
    c, o = vm.user("xwininfo -id $(xdotool search --onlyvisible --class calamares | tail -1)")
    place = dict(line.strip().split(":", 1) for line in o.splitlines() if ":" in line)
    ORIGIN[:] = int(place["Absolute upper-left X"]), int(place["Absolute upper-left Y"])
    SIZE[:] = int(place["Width"]), int(place["Height"])


def press_next():
    measure()
    press(SIZE[0] - 135, SIZE[1] - 21)


def press(x, y):
    vm.click(ORIGIN[0] + x, ORIGIN[1] + y)


def crop(im, mode, x1, y1, x2, y2):
    return im.convert(mode).crop((ORIGIN[0] + x1, ORIGIN[1] + y1, ORIGIN[0] + x2, ORIGIN[1] + y2)).tobytes()


def field(x, y, text):
    press(x, y)
    time.sleep(1.5)
    vm.keys("ctrl-a")
    time.sleep(0.3)
    vm.type(text)
    time.sleep(2.5)


def settle(limit=60):
    """Wait until the installer window stops changing."""
    last, same, end = None, 0, time.time() + limit
    while same < 3 and time.time() < end:
        time.sleep(1.5)
        with Image.open(vm.shot("now")) as im:
            data = crop(im, "L", 0, 0, 1024, 600)
        # A blinking text cursor changes a few pixels only.
        diff = 10**6 if last is None else sum(a != b for a, b in zip(data, last))
        same, last = (same + 1 if diff < 60 else 0), data


def page(number, label, click=True):
    """Go to an installer page; the active one is cyan in the sidebar."""
    y = 106 + 39 * number
    for attempt in range(4):
        if click:
            press_next()
        end = time.time() + 40
        while time.time() < end:
            time.sleep(1.5)
            measure()
            with Image.open(vm.shot("now")) as im:
                rgb = crop(im, "RGB", 29, y - 12, 169, y + 12)
            if any(r < 90 and g > 190 and b > 200 for r, g, b in zip(rgb[::3], rgb[1::3], rgb[2::3])):
                settle()
                vm.shot(label)
                return
    raise AssertionError(f"page {label} did not open")


def unlock():
    """Type the disk passphrase in GRUB, then wait for the system."""
    time.sleep(12)
    vm.shot("grub-passphrase")
    vm.type(PASSPHRASE + "\n")


def choose_alongside():
    """Shrink the big Windows partition to make room, as docs/installation.md says."""
    vm.shot("4-choices")
    press(209, 76)  # Install alongside
    settle()
    press(579, 435)  # the Windows partition in the bar "Current"
    settle()


def check_windows():
    """In the new system: is everything of the other system still there?"""
    part = "/dev/vda2" if a.firmware == "bios" else "/dev/vda3"
    left = int(vm.sh(f"blockdev --getsize64 {part}")[1]) / 2**30
    check("Windows' partition is smaller, not gone", 8 < left < 33, f"{left:.1f} GiB of 34")
    guest("its file system has no errors", f"ntfsresize --info --force {part} | grep -i 'error\\|inconsisten' && exit 1; ntfsresize --info --force {part} >/dev/null", timeout=200)
    code, now = vm.sh(f"mkdir -p /tmp/w; ntfs-3g -o ro {part} /tmp/w && cd /tmp/w && find . -type f -exec sha256sum {{}} + | sort -k2; cd /; umount /tmp/w", 300)
    check("every Windows file is unchanged", now == files, f"{files.count(chr(10)) + 1} files")
    guest("the recovery partition is still there", "blkid -t LABEL=Recovery", True)
    guest("the boot menu has NEX OS and Windows", "grep -o \"^menuentry '[^']*'\" /boot/grub/grub.cfg && grep -q \"^menuentry .Windows\" /boot/grub/grub.cfg && grep -q \"^menuentry 'NEX OS\" /boot/grub/grub.cfg", True)
    guest("the hardware clock is local time, as in Windows", "timedatectl show -p LocalRTC --value | grep -qx yes")
    if vm.sh("timedatectl show -p NTPSynchronized --value")[1] == "yes":
        off = abs(int(vm.sh("date +%s")[1]) - time.time())
        check("the time is right", off < 120, f"{off:.0f} s off")
    if a.firmware != "bios":
        guest("Windows' own boot files are unchanged", "cd /boot/efi/EFI && cmp Microsoft/Boot/bootmgfw.efi Boot/bootx64.efi && ! ls Boot | grep before-nex && ls nex")
        guest("firmware menu starts nex first and keeps Windows", "efibootmgr && efibootmgr | grep -q 'Windows Boot Manager' && first=$(efibootmgr | sed -n 's/^BootOrder: \\([0-9A-F]*\\).*/\\1/p') && efibootmgr | grep -i \"^Boot$first.* nex\"", True)


def repair_windows():
    """Break the menu, the clock and the spare boot file as NEX OS 0.6.1 did; "nex boot fix" repairs them."""
    good = "menu local " + ("none" if a.firmware == "bios" else "microsoft")
    state = "nex-boot state | sed -n 's/^\\(windows\\|clock\\|spare\\)=//p' | xargs"
    check("nex boot sees nothing to repair", vm.sh(state)[1] == good, vm.sh(state)[1])
    vm.sh("sed -i \"s/^menuentry 'Windows/menuentry 'Hidden/\" /boot/grub/grub.cfg; sed -i 's/LOCAL/UTC/' /etc/adjtime")
    if a.firmware != "bios":
        vm.sh("cp /boot/efi/EFI/nex/shimx64.efi /boot/efi/EFI/Boot/bootx64.efi")
    broken = "disk utc " + ("none" if a.firmware == "bios" else "ours")
    check("nex boot sees the damage", vm.sh(state)[1] == broken, vm.sh(state)[1])
    guest("nex boot fix works", "yes | LANG=C.UTF-8 nex-boot fix", True, timeout=200)
    check("everything is repaired", vm.sh(state)[1] == good, vm.sh(state)[1])


def move_files():
    """The window "Move from Windows", used with the keyboard: every file must arrive unchanged."""
    vm.user("setsid -f nex-move >/dev/null 2>&1", name="next")
    x = "runuser -u next -- env DISPLAY=:0 XAUTHORITY=/home/next/.Xauthority"
    vm.wait_for(f"{x} xdotool search --onlyvisible --class nex-move", 60)
    time.sleep(6)
    vm.shot("move-1")
    vm.user("xdotool search --onlyvisible --class nex-move windowactivate --sync", name="next")
    vm.keys("ret")  # the disk with Windows
    check("the password is asked before the disk is opened", vm.wait_for("ps -C mate-polkit,polkit-mate-authentication-agent-1 -o pid= >/dev/null && "
          f"{x} xwininfo -root -tree | grep -iE '\"(Authenticate|Autentikasi)'", 60))
    time.sleep(3)
    vm.shot("move-2")
    vm.type(PASSWORD + "\n")
    check("Windows' disk is opened read-only", vm.wait_for("grep -E '^/dev/vda[23] /(run/)?media/.* ro,' /proc/mounts", 60), vm.sh("grep vda /proc/mounts")[1])
    time.sleep(8)
    vm.shot("move-3")
    vm.keys("ret")  # Copy
    want = sorted(line.split()[0] for line in files.splitlines() if "/Users/Budi/Documents/" in line)
    folder = vm.user("xdg-user-dir DOCUMENTS", name="next")[1].strip() + "/Windows"
    vm.wait_for(f"! pgrep -x rsync && test $(find '{folder}' -type f | wc -l) -ge {len(want)}", 240)
    time.sleep(3)
    vm.shot("move-4")
    got = sorted(vm.sh(f"cd '{folder}' && find . -type f -user next -exec sha256sum {{}} + | cut -d' ' -f1", 120)[1].split())
    check("documents of Windows are copied unchanged", bool(want) and got == want, f"{len(got)} of {len(want)} files")
    vm.sh("pkill -f /usr/bin/nex-move; umount /dev/vda2 /dev/vda3 2>/dev/null")


def recovery():
    """The boot entry "NEX OS Recovery": a wrong password is refused, the right one opens the menu."""
    guest("recovery is in the first level of the boot menu", "grep -q \"^menuentry 'NEX OS Recovery'\" /boot/grub/grub.cfg && grub-script-check /boot/grub/grub.cfg")
    vm.sh("grub-reboot nex-recovery; sync; systemctl --no-block reboot")
    time.sleep(20)
    vm.wait_shell(600)
    menu = "pgrep -f '^/bin/bash /usr/lib/nex/rescue' >/dev/null"
    check("the recovery menu starts", vm.wait_for(f"{menu} && pgrep -x su", 120), vm.sh("systemctl status rescue emergency --no-pager | tail -20")[1])
    vm.shot("recovery-login")
    vm.type("wrongpassword\n")
    time.sleep(6)
    check("a wrong password is refused", vm.wait_for(f"{menu} && pgrep -x su", 20))
    vm.type(PASSWORD + "\n")
    check("the password of an administrator opens it", vm.wait_for(f"{menu} && ! pgrep -x su", 30))
    time.sleep(2)
    vm.shot("recovery-menu")
    vm.type("5\n")
    time.sleep(2)
    vm.type("y\n")
    check("the desktop settings are put aside", vm.wait_for("ls -d /home/next/.config/xfce4.old-* && ! test -e /home/next/.config/xfce4", 20))
    vm.type("\n")
    time.sleep(1)
    vm.type("4\n")
    time.sleep(2)
    vm.type("y\n")
    check("disk space is freed", vm.wait_for("! ls /var/cache/apt/archives/*.deb", 60))
    time.sleep(3)
    vm.shot("recovery-work")
    vm.type("\n")
    time.sleep(1)
    vm.type("8\n")
    check("then NEX OS starts normally", vm.wait_for("pgrep -x slick-greeter", 240))
    time.sleep(25)
    vm.type(PASSWORD + "\n")
    check("the desktop starts like new", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel && test -d /home/next/.config/xfce4", 240))
    time.sleep(10)
    vm.shot("recovery-desktop")


def start_windows():
    """Choose Windows in the menu once, then come back to NEX OS."""
    serial = vm.out / f"{name}-disk-serial.log"
    guest("choose Windows for the next start", "grub-reboot \"$(sed -n \"s/^menuentry '\\(Windows[^']*\\)'.*/\\1/p\" /boot/grub/grub.cfg | head -1)\" && grub-editenv list | grep next_entry", True)
    vm.sh("systemctl --no-block reboot")
    end = time.time() + 240
    while time.time() < end and windows.HELLO not in serial.read_text(errors="replace"):
        time.sleep(2)
    vm.shot("windows")
    check("Windows' boot loader starts from the menu", windows.HELLO in serial.read_text(errors="replace"))


# ---- Installation
vm = VM(name, a.firmware, iso=a.iso, disk=disk, ram=3072, vars_file=nvram)
try:
    if a.door:
        for _ in range(14):
            time.sleep(2.5)
            vm.keys("i")
    vm.wait_shell()
    if a.door:
        look = "runuser -u nex -- env DISPLAY=:0 XAUTHORITY=/home/nex/.Xauthority xwininfo -root -tree | grep -F '\"NEX OS\"'"
        check("the installer asks for the language", vm.wait_for(look, 420))
        time.sleep(5)
        vm.shot("0-language")
        vm.keys("ret")  # the first button: Bahasa Indonesia
        check("boot entry opens the installer", vm.wait_for("grep -qw nex.mode=install /proc/cmdline && pgrep -x calamares", 420))
    else:
        assert vm.wait_for("pgrep -u nex -x xfdesktop && pgrep -u nex -x xfce4-panel", 420), "no live desktop"
        if a.dualboot:
            files = windows.make(vm, a.firmware)
            check("a disk with Windows is ready", files.count("\n") > 200, f"{files.count(chr(10)) + 1} files")
        vm.user("setsid gtk-launch nex-installer >/dev/null 2>&1 & sleep 1")
    if not vm.wait_for(f"grep -q 'All requirements have been checked' {LOG}", 480):
        vm.shot("not-started")
        (vm.out / f"{name}-calamares.log").write_text(vm.sh(f"uptime; pgrep -af calamares; cat {LOG}")[1])
        raise AssertionError("the installer did not start")
    measure()
    check("installer window fits", SIZE == [1024, 600], SIZE)
    if a.door:
        guest("only the installer is open", "! pgrep -x xfce4-panel && ! pgrep -x plank && ! pgrep -x nex-welcome")
    page(0, "1-welcome", click=False)
    page(1, "2-location")
    page(2, "3-keyboard")
    page(3, "4-partitions")
    if a.dualboot:
        choose_alongside()
    else:
        press(247, 76)  # Erase disk
    settle()
    if a.encrypt:
        press(208, 401)
        settle()
        field(429, 401, PASSPHRASE)
        field(654, 401, PASSPHRASE)
        settle()
    vm.shot("4-partitions")
    page(4, "5-users")
    field(304, 50, "Nex Tester")
    field(304, 236, PASSWORD)
    field(509, 236, PASSWORD)
    settle()
    vm.shot("5-users")
    page(5, "6-summary")
    check("the summary fits on the screen", ORIGIN[1] > 0 and ORIGIN[1] + SIZE[1] <= 768 - (0 if a.door else 60),  # the taskbar is not there with --door
          f"{ORIGIN}, {SIZE}")
    press_next()
    time.sleep(3)
    settle()
    vm.shot("6-confirm")
    for attempt in range(4):
        press(SIZE[0] // 2 + 179, SIZE[1] // 2 - 3)
        if started := vm.wait_for(f"grep -q 'Starting job' {LOG}", 25):
            break
        vm.shot(f"6-confirm-retry-{attempt}")
    if not started:
        (vm.out / f"{name}-calamares.log").write_text(vm.sh(f"cat {LOG}")[1])
        raise AssertionError("the installation did not start")
    start, shots = time.time(), 0
    done = False
    while time.time() - start < 2400 and not done:
        time.sleep(12)
        if shots < 8:
            vm.shot(f"7-install-{shots}")
            shots += 1
        # Calamares releases its sleep lock once, after the last job or a failure.
        c, o = vm.sh(f"pgrep -x calamares >/dev/null || echo gone; grep -q onInstallationFailed {LOG} && echo failed; "
                     f"grep -q uninhibitSleep {LOG} && grep -Eq 'Starting job .*\\( ([0-9]+) / \\1 \\)' {LOG} && echo finished")
        if "gone" in o or "failed" in o:
            break
        done = "finished" in o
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
    if a.dualboot:
        check_windows()
    guest("package database is consistent", "x=$(dpkg --audit); test -z \"$x\" && apt-get check -qq")
    guest("bootloader package matches the firmware", "dpkg-query -W -f '${db:Status-Status}' " + ("grub-pc" if a.firmware == "bios" else "grub-efi-amd64-signed") + " | grep -qx installed")
    if a.firmware != "bios":
        guest("UEFI boot entry", "efibootmgr | grep -i ' nex'", True)
    if a.firmware == "secure":
        guest("Secure Boot is enforced", "test $(od -An -tu1 -j4 -N1 /sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c) = 1 && dmesg | grep -i 'secure boot'", True)
    guest("GRUB theme and splash are configured", "grep -q themes/nex /boot/grub/grub.cfg && grep -q 'quiet splash' /boot/grub/grub.cfg && grep -q 'NEX OS' /boot/grub/grub.cfg")
    guest("recovery entry", "grep -qi 'recovery mode' /boot/grub/grub.cfg")
    if a.encrypt:
        guest("root is on an encrypted device", "lsblk -rno TYPE,MOUNTPOINT | grep '^crypt /$'")
        guest("key file is private", "find /boot/initrd.img-* /crypto_keyfile.bin -perm /077 2>/dev/null | grep . && exit 1 || true")
    guest("time zone and locale", "readlink /etc/localtime | grep Jakarta && grep LANG= /etc/default/locale /etc/locale.conf 2>/dev/null", True)
    if a.door:
        guest("the system speaks the language of the installer", "grep -q '^LANG=id_ID' /etc/default/locale")
    guest("firewall, no SSH server", "nft list chain inet nex_firewall input | grep -q 'policy drop' && ! command -v sshd")
    guest("no failed services", "x=$(systemctl --failed --plain --no-legend); test -z \"$x\" || { echo \"$x\"; false; }")
    guest("machine ID is unique", "test $(stat -c %s /etc/machine-id) = 33")
    vm.type(PASSWORD + "\n")
    check("password login opens the desktop", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel", 240))
    check("the new user has the taskbar", vm.wait_for("pgrep -u next -f libdocklike && grep -qx pill /home/next/.config/nex/taskbar", 90))
    check("the new user has Hermes Agent", "/usr/lib/nex/hermes" in vm.user("nex agent status", name="next")[1])
    check("wallpaper is drawn", vm.wait_painted())
    vm.shot("desktop")
    seen = "runuser -u next -- env DISPLAY=:0 XAUTHORITY=/home/next/.Xauthority xwininfo -root -tree | grep -E '\"(Welcome to NEX OS|Selamat datang di NEX OS)\"'"
    check("NEX Welcome opens at the first login", vm.wait_for(seen, 120))
    vm.shot("welcome")
    guest("restore points and app store are installed", "nex backup list && dpkg-query -W timeshift gnome-software flatpak nex-welcome")
    guest("package lists are downloaded for the app store", "systemctl is-enabled nex-first-lists.timer")
    guest("Flathub is off until the user turns it on", "test -z \"$(flatpak remotes --system)\"")
    c, o = vm.user("nex doctor", name="next", timeout=150)
    check("nex doctor reports no failures", c in (0, 1) and "firewall" in o.lower(), o)
    code, out = vm.sh((Path(__file__).parents[1] / "security/audit.sh").read_text(), 120)
    check("security audit", code == 0, out if code else "")
    if not a.dualboot and not a.encrypt:
        recovery()
    if a.dualboot:
        repair_windows()
        move_files()
        check_windows()
        start_windows()
        vm.qmp("system_reset")
    else:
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
