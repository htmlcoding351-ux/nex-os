#!/usr/bin/env python3
"""Add another desktop with "nex desktop" on an installed system, log in to it and lock it.

desktops.py DISK VARS {mate|cinnamon|kde|gnome}

DISK is a disk made by install.py. It is not changed: the test writes to a
copy-on-write disk next to it. With NEX_PACKAGES=DIR the NEX packages come from
that folder instead of the published update source.
"""
import base64
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
# The emulated AVX of QEMU without KVM crashes Mesa's software renderer.
os.environ.setdefault("NEX_CPU", "Nehalem")
from vm import VM, serve  # noqa: E402

base, nvram, desktop = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3]
SHELL = {"mate": "mate-panel", "cinnamon": "cinnamon", "kde": "plasmashell", "gnome": "gnome-shell"}[desktop]
SESSION = {"mate": "mate", "cinnamon": "cinnamon", "kde": "plasma", "gnome": "gnome"}[desktop]
GREETER = "pgrep -u gdm -f gnome-shell || pgrep -u Debian-gdm -f gnome-shell" if desktop == "gnome" else "pgrep -x slick-greeter"
NAME, PATH = {"mate": ("org.mate.ScreenSaver", "/org/mate/ScreenSaver"), "cinnamon": ("org.cinnamon.ScreenSaver", "/org/cinnamon/ScreenSaver"),
              "kde": ("org.freedesktop.ScreenSaver", "/ScreenSaver"), "gnome": ("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver")}[desktop]
LOCKED = ("U=$(id -u next); runuser -u next -- env XDG_RUNTIME_DIR=/run/user/$U DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$U/bus "
          f"busctl --user call {NAME} {PATH} {NAME} GetActive | grep -q true")
PASSWORD = "nextest2026"
disk, own = base.with_name(f"desktop-{desktop}.qcow2"), base.with_name(f"desktop-{desktop}-vars.fd")
subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(disk)], check=True)
own.write_bytes(nvram.read_bytes())
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[-600:] if detail and not ok else ''}", flush=True)
    return ok


source = serve(os.environ["NEX_PACKAGES"]) if os.environ.get("NEX_PACKAGES") else ""
vm = VM(f"desktop-{desktop}", "uefi", disk=disk, ram=3584, vars_file=own)
try:
    vm.wait_shell(300)
    vm.wait_for("systemctl is-active -q network-online.target || ip route | grep -q default", 60)
    if source:
        vm.sh(f"rm -f /etc/apt/sources.list.d/nex.sources; echo '{source}' > /etc/apt/sources.list.d/nex-test.list")
    # Test the program as it is in the source tree now.
    tool = base64.b64encode(Path("configs/system/nex-desktop").read_bytes()).decode()
    vm.sh(f"base64 -d > /usr/bin/nex-desktop <<'X'\n{textwrap.fill(tool, 900)}\nX")
    # Restore points have their own test and are slow here; administrator questions need a person.
    vm.sh("printf '#!/bin/sh\\necho test: no restore point\\n' > /usr/local/bin/nex-backup; chmod +x /usr/local/bin/nex-backup; "
          "echo 'next ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/test; chmod 440 /etc/sudoers.d/test")
    vm.sh(f"nohup runuser -u next -- env HOME=/home/next LANG=id_ID.UTF-8 script -qec 'yes 2>/dev/null | nex desktop install {desktop}; echo RESULT=$?' /var/tmp/d.log >/dev/null 2>&1 &")
    end = time.time() + 2400
    while time.time() < end and vm.sh("grep -aq '^RESULT=[0-9]' /var/tmp/d.log")[0]:
        time.sleep(10)
    log = vm.sh("tr -d '\\r' < /var/tmp/d.log | tail -n 14 | cut -c1-200")[1]
    if not check("desktop installs", "RESULT=0" in log, log):
        raise SystemExit(1)
    print(vm.sh("grep -aE 'unduh|Pasang' /var/tmp/d.log | head -3; df -h / | tail -1")[1], flush=True)
    check("packages are consistent", vm.sh("test -z \"$(dpkg --audit)\" && apt-get check -qq")[0] == 0)
    check("XFCE is still there", vm.sh("dpkg-query -W nex-desktop-xfce xfce4-panel && test -e /usr/share/xsessions/xfce.desktop")[0] == 0)
    check("nothing listens on the network", vm.sh("x=$(ss -Hltnu | awk '{print $1,$5}' | grep -Ev '127\\.|\\[::1\\]|%lo|:(68|546|5353)$'); test -z \"$x\" || { echo \"$x\"; false; }")[0] == 0,
          vm.sh("ss -Hltnup")[1])
    vm.sh("systemctl --no-block reboot")
    time.sleep(25)
    vm.wait_shell(400)
    check("login screen appears", vm.wait_for(GREETER, 240))
    # Without a graphics card GNOME needs minutes to draw its login screen.
    time.sleep(240 if desktop == "gnome" else 35)
    vm.shot("login")
    if desktop == "gnome":
        vm.keys("ret")
        time.sleep(15)
    vm.type(PASSWORD + "\n")
    if not check(f"{desktop} opens after login", vm.wait_for(f"pgrep -u next -x {SHELL}", 300)):
        vm.shot("no-desktop")
        print(vm.sh("ps -u next -o args | head -30; tail -n 30 /home/next/.xsession-errors; journalctl -b --no-pager -p warning | tail -30")[1])
    time.sleep(200 if desktop == "gnome" else 100)
    vm.shot("desktop")
    print(vm.sh("ps -u next -o comm= | sort -u | tr '\\n' ' '; free -m | sed -n 2p")[1], flush=True)
    check(f"{desktop} keeps running", vm.sh(f"pgrep -u next -x {SHELL} && ! dmesg | grep -i segfault")[0] == 0, vm.sh("dmesg | grep -i segfault")[1])
    check("no failed services", vm.sh("x=$(systemctl --failed --plain --no-legend); echo \"$x\"; test -z \"$x\"")[0] == 0, vm.sh("systemctl --failed --plain --no-legend")[1])
    check("one screen locker, no picom", vm.sh("pgrep -u next light-locker || pgrep -x picom")[0] != 0)
    vm.sh("loginctl lock-sessions")
    check("screen locks", vm.wait_for(LOCKED, 40))
    vm.keys("shift")
    time.sleep(10)
    vm.shot("locked")
    vm.type("wrong\n")
    time.sleep(8)
    check("wrong password does not unlock", vm.sh(LOCKED)[0] == 0)
    vm.type(PASSWORD + "\n")
    check("password unlocks", vm.wait_for(f"! {{ {LOCKED}; }}", 40))
    time.sleep(5)
    vm.shot("unlocked")

    vm.sh("systemctl restart display-manager")  # logged out: a desktop in use is not removed
    time.sleep(10)
    asuser = "runuser -u next -- env HOME=/home/next LANG=C.UTF-8 nex desktop"
    before = vm.sh("cat /etc/X11/default-display-manager; readlink -f /etc/systemd/system/display-manager.service; dpkg-query -W | md5sum")[1]
    vm.sh(f"echo n | {asuser} remove {desktop}", 120)
    check("answering no to the removal changes nothing", vm.sh("cat /etc/X11/default-display-manager; readlink -f /etc/systemd/system/display-manager.service; dpkg-query -W | md5sum")[1] == before)
    code, out = vm.sh(f"echo y | {asuser} remove {desktop}", 900)
    check("desktop is removed", code == 0 and vm.sh(f"dpkg-query -W -f '${{db:Status-Status}}' nex-desktop-{desktop} | grep -qx installed")[0] != 0, out)
    check("packages are consistent after the removal", vm.sh("test -z \"$(dpkg --audit)\" && apt-get check -qq && dpkg-query -W nex-desktop-xfce lightdm slick-greeter light-locker mate-polkit network-manager-gnome")[0] == 0)
    old, begin = vm.sh("cat /proc/sys/kernel/random/boot_id")[1], time.time()
    vm.sh("systemctl --no-block reboot")
    new = old
    while new in ("", old) and time.time() - begin < 400:  # the old system may still answer for a while
        time.sleep(3)
        try:
            new = vm.sh("cat /proc/sys/kernel/random/boot_id", 5)[1]
        except (TimeoutError, OSError):
            vm.wait_shell(400)
            new = ""
    took = time.time() - begin
    check("restart after the removal", new not in ("", old), f"{took:.0f} s")
    if took > 60:
        print(vm.sh("journalctl -b -1 --no-pager -o short-monotonic | grep -iE 'timed out|SIGKILL|killing|Stopp|Reached target' | tail -40")[1], flush=True)
    check("the login screen of NEX OS is back", vm.wait_for("pgrep -x slick-greeter", 240), vm.sh("journalctl -b -u display-manager -u lightdm --no-pager | tail")[1])
    time.sleep(30)
    vm.shot("removed-login")
    vm.type(PASSWORD + "\n")
    check("login opens XFCE again", vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel", 240))
    time.sleep(20)
    vm.shot("removed-desktop")
    check("no failed services after the removal", vm.sh("x=$(systemctl --failed --plain --no-legend); echo \"$x\"; test -z \"$x\"")[0] == 0, vm.sh("systemctl --failed --plain --no-legend")[1])
finally:
    vm.close()
print(f"desktop {desktop}: {'all tests passed' if not fails else str(fails) + ' failed'}")
sys.exit(bool(fails))
