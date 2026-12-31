#!/usr/bin/env python3
"""Boot the live ISO and check it: live.py ISO {bios|uefi|secure} [--ram MIB]"""
import argparse
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import assistant  # noqa: E402
import filebackup  # noqa: E402
import studio  # noqa: E402
import tools  # noqa: E402
from vm import VM  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("iso")
ap.add_argument("firmware", choices=["bios", "uefi", "secure"])
ap.add_argument("--ram", type=int, default=4096)
ap.add_argument("--quick", action="store_true", help="only check that the desktop starts")
ap.add_argument("--safe", action="store_true", help="start the safe graphics entry")
a = ap.parse_args()
vm = VM(f"live-{a.firmware}" + (f"-{a.ram}" if a.ram != 4096 else "") + ("-safe" if a.safe else ""), a.firmware, iso=a.iso, ram=a.ram, usb=0 if a.quick else 2)
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}{': ' + str(detail).strip()[:300] if detail else ''}", flush=True)


def guest(name, script, show=False, timeout=60):
    code, out = vm.sh(script, timeout)
    check(name, code == 0, out if show or code else "")


try:
    # Boot screens: GRUB, then the splash, sampled until the shell answers.
    shots = []
    for i in range(14):
        time.sleep(2.5)
        if a.safe:
            vm.keys("g")
        shots.append(vm.shot(f"boot-{i:02d}"))
    t = vm.wait_shell()
    check("system starts from the unmodified ISO", True, f"{t} s")
    ok = vm.wait_for("pgrep -u nex -x xfdesktop && pgrep -u nex -x xfce4-panel && pgrep -u nex -x xfwm4", 420)
    check("desktop session starts automatically", ok, f"{vm.elapsed()} s")
    guest("firmware type", "test -d /sys/firmware/efi" if a.firmware != "bios" else "test ! -d /sys/firmware/efi")
    if a.safe:
        guest("safe graphics entry is used", "grep -qw nomodeset /proc/cmdline")
    if a.firmware == "secure":
        guest("Secure Boot is enforced", "test $(od -An -tu1 -j4 -N1 /sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c) = 1 && dmesg | grep -i 'secure boot'", True)
    check("wallpaper is drawn", vm.wait_painted())
    vm.shot("desktop")
    if not a.quick:
        guest("identity", ". /etc/os-release; echo $PRETTY_NAME; [[ $ID == nexos && $ID_LIKE == debian ]]", True)
        guest("kernel is Debian's", "uname -r; uname -v | grep -q Debian", True)
        guest("Plymouth theme is in the initramfs", "test \"$(plymouth-set-default-theme)\" = nex-boot; lsinitramfs /boot/initrd.img-$(uname -r) > /tmp/i; grep -q nex-boot/nex-boot.script /tmp/i && grep -q plymouth/script.so /tmp/i")
        guest("Plymouth ran during boot", "journalctl -b -u plymouth-start --no-pager | grep -qi 'Show Plymouth Boot Screen'")
        guest("no failed services", "test -z \"$(systemctl --failed --plain --no-legend)\" || { systemctl --failed --plain --no-legend; false; }")
        guest("firewall drops incoming connections", "nft list chain inet nex_firewall input | grep -q 'policy drop'")
        guest("nothing listens on the network", "x=$(ss -Hltnu | awk '{print $1,$5}' | grep -Ev '127\\.|\\[::1\\]|%lo|:(68|546|5353)$'); test -z \"$x\" || { echo \"$x\"; false; }")
        guest("no SSH server", "! command -v sshd")
        guest("compressed swap", "swapon --show=NAME --noheadings | grep -q zram0")
        guest("network connection", "ip route | grep -q default && nmcli -t -f STATE general", True)
        # "nex-settings apply" runs at login, after the panel is up.
        vm.wait_for("runuser -u nex -- env DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus xfconf-query -c xfce4-desktop -l | grep -q last-image", 240)
        c, o = vm.user("xfconf-query -c xsettings -p /Net/ThemeName; xfconf-query -c xfwm4 -p /general/theme; xfconf-query -c xfce4-desktop -lv | grep last-image")
        if not check("NEX theme and wallpaper", o.count("NEX-Cyber") == 2 and "nex-cyber-core-dark" in o, o):
            print(vm.sh("uptime; tail -n 30 /home/nex/.xsession-errors; ps -u nex -o etimes,args | tail -n 40")[1])
        c, o = vm.user("wpctl status | sed -n '/Audio/,/Video/p' | grep -i -m3 'audio\\|analog'")
        check("sound device", c == 0 and "nalog" in o, o)
        for tool in ("nex-fetch", "neofetch", "nex-hwinfo --json | python3 -m json.tool >/dev/null", "nex settings list", "nex agent status"):
            c, o = vm.user(tool)
            check(f"runs: {tool.split(' |')[0]}", c == 0, o if c else "")
        c, o = vm.user("nex doctor", timeout=150)
        check("nex doctor reports no failures", c in (0, 1) and "firewall" in o.lower(), o)
        check("taskbar is running", vm.wait_for("pgrep -u nex -f libdocklike", 60))
        c, o = vm.user("nex settings taskbar")
        check("new users get the Floating Pill", o.strip() == "pill" and vm.sh("pgrep -u nex -x plank")[0] != 0, o)
        for name in ("dual", "edge", "classic", "pill"):
            c, o = vm.user(f"nex settings taskbar {name} && nex settings taskbar")
            check(f"taskbar {name}", c == 0 and o.strip().endswith(name) and vm.wait_for("pgrep -u nex -f libwhiskermenu", 60)
                  and vm.user("! xdotool search --name 'loading failure'")[0] == 0, o)
        c, o = vm.user("nex settings blur on")
        check("blur starts", c == 0 and vm.wait_for("pgrep -u nex -x picom", 30), o)
        c, o = vm.user("nex settings set performance_mode on")
        check("performance mode stops the blur", c == 0 and vm.wait_for("! pgrep -u nex -x picom", 20), o)
        c, o = vm.user("nex settings set performance_mode off && nex settings blur off")
        check("blur stops", c == 0 and vm.wait_for("! pgrep -u nex -x picom", 20), o)
        for app, what in (("nex-taskbar", "taskbar settings"), ("nex-ai-model", "AI model settings")):
            vm.user(f"setsid -f {app} >/dev/null 2>&1")
            check(f"{what} open", vm.wait_for(f"DISPLAY=:0 XAUTHORITY=$(ls /home/nex/.Xauthority) xdotool search --onlyvisible --class {app}", 60))
            time.sleep(5)
            vm.shot(app)
            vm.user(f"pkill -f /usr/bin/{app}")
        vm.user("setsid -f nex-quick >/dev/null 2>&1")
        check("quick settings open", vm.wait_for("DISPLAY=:0 XAUTHORITY=$(ls /home/nex/.Xauthority) xdotool search --onlyvisible --class nex-quick", 60))
        time.sleep(5)
        vm.shot("quick")
        vm.user("pkill -f /usr/bin/nex-quick")
        c, o = vm.user("nex check --report")
        check("laptop check writes a report", c == 0 and "Computer: " in o and "Wi-Fi: " in o, o)
        c, o = vm.user("nex gpu")
        check("nex gpu finds the graphics card", c == 0 and "1. " in o and "Driver: " in o, o)
        c, o = vm.user("nex agent status")
        check("Hermes Agent is ready without a download", c == 0 and "/usr/lib/nex/hermes/bin/hermes" in o, o)
        c, o = vm.user("/usr/lib/nex/hermes/bin/hermes --version", timeout=120)
        check("Hermes Agent starts", c == 0 and "Hermes Agent v" in o, o.splitlines()[0] if o else "")
        guest("NEX OS update source is set up", "apt-get update --print-uris | grep -q 'nex-os/releases/latest/download/InRelease'")
        guest("assistant refuses root", "! nex-agent status")
        c, o = vm.user("nex-settings set language id && LANG=id_ID.UTF-8 nex-doctor --offline; nex-settings get language")
        check("NEX tools speak Indonesian", "Ruang disk" in o and o.endswith("id"), o)
        vm.user("nex-settings set language system")
        c, o = vm.user("env HOME=/home/nex sh -c 'mkdir -p /tmp/l/nex; echo \"language = \\\"id\\\"\" > /tmp/l/nex/settings.toml; XDG_CONFIG_HOME=/tmp/l; . /etc/X11/Xsession.d/56nex-language; echo $LANG'")
        check("chosen language is used at login", o.endswith("id_ID.UTF-8"), o)
        # That also changed the language of programs which D-Bus starts; the later tests look for English titles.
        vm.user("dbus-update-activation-environment --systemd LANG=C.UTF-8 LANGUAGE=en")
        guest("locales exist", "locale -a | grep -qi id_ID.utf8 && locale -a | grep -qi en_US.utf8")
        c, o = vm.user("gsettings get org.gnome.software allow-updates; gsettings get org.gnome.software download-updates")
        check("the app store leaves updates to NEX Update", o.split() == ["false", "false"], o)
        guest("LibreOffice makes a PDF", "cd /tmp && echo halo > t.txt && HOME=/tmp timeout 110 soffice --headless --convert-to pdf t.txt >/dev/null 2>&1 && head -c4 t.pdf | grep -q %PDF", timeout=130)
        guest("printing is local only", "! ss -Hltnu | awk '{print $5}' | grep ':631$' | grep -vE '^(127[.]|[[]::1[]])' || { ss -ltnup; false; }")
        c, o = vm.user("LANG=id_ID.UTF-8 nex-doctor --security")
        check("security check", "Firewall" in o and "Enkripsi disk" in o and "[ warn ]" not in o and "FAIL" not in o, o)
        guest("restore points are refused in live mode", "nex-backup create 2>&1 | grep -q 'live mode'")
        guest("developer tools", "for x in git curl wget python3 gcc g++ make cmake ssh rustup; do command -v $x >/dev/null || { echo missing $x; exit 1; }; done; printf '#include <stdio.h>\\nint main(void){puts(\"ok\");}' > /tmp/a.c; gcc /tmp/a.c -o /tmp/a && /tmp/a", True)
        guest("installer launcher is on the desktop", "test -x /home/nex/Desktop/nex-installer.desktop")
        guest("memory in use", "free -m | awk '/Mem/ {print $3 \" MiB used of \" $2}'", True)
        vm.user("nex-settings set performance_mode on")
        c, o = vm.user("xfconf-query -c xfwm4 -p /general/use_compositing")
        check("performance mode turns off compositing", o.strip() == "false", o)
        vm.user("nex-settings set performance_mode off")
        # Look for real windows: a process name also matches the command that searches for it.
        def opens(name, launch, window, shot, wait=6):
            vm.user(f"setsid {launch} >/dev/null 2>&1 & sleep 0.5")
            ok = vm.wait_for(f"runuser -u nex -- env DISPLAY=:0 XAUTHORITY=/home/nex/.Xauthority xwininfo -root -tree | grep -F '{window}' | grep -v ' 1x1+'", 150)
            time.sleep(wait)
            check(name, ok)
            vm.shot(shot)

        opens("control center opens", "sh -c \"exec nex-control 2>/tmp/control.log\"", '"NEX Control Center"', "control")
        for p in ("look", "devices", "files", "update", "security", "boot", "apps", "language", "about"):
            vm.user(f"nex-control {p}")  # the open window changes its page
            time.sleep(4)
            vm.shot(f"control-{p}")
        guest("control center has one window and no errors", "test $(pgrep -u nex -fc '^/usr/bin/python3 -I /usr/bin/nex-control') = 1")
        c, o = vm.sh("grep -A30 Traceback /tmp/control.log")
        check("every page of the control center is filled", c != 0, o[-280:])
        vm.sh("pkill -f /usr/bin/nex-control")
        opens("move from Windows opens", "nex-move", '"Move from Windows"', "move")
        vm.sh("pkill -f /usr/bin/nex-move")
        c, o = vm.user("gsettings get org.gnome.DejaDup exclude-list")
        check("a backup of files includes Downloads", "DOWNLOAD" not in o, o)
        filebackup.run(vm, check)
        opens("terminal opens", "xfce4-terminal --command 'bash -c \"nex fetch; exec bash\"'", '"Terminal', "terminal")
        opens("assistant window opens", "nex-assistant", '"NEX Assistant"', "apps")
        vm.sh("pkill -x nex-assistant; pkill -x xfce4-terminal")
        assistant.run(vm, check)
        tools.run(vm, check)
        studio.run(vm, check)
        opens("welcome window opens", "nex-welcome", '"Welcome to NEX OS"', "welcome")
        vm.sh("pkill -x nex-welcome")
        env = "/proc/$(pgrep -u nex -x xfwm4 | head -1)/environ"
        guest("GTK 4 programs draw without OpenGL", f"tr '\\0' '\\n' < {env} | grep -x GSK_RENDERER=cairo")
        opens("app store opens", "gtk-launch org.gnome.Software", '"gnome-software"', "store", 25)
        check("app store keeps running", vm.sh("pgrep -x gnome-software")[0] == 0)
    code, out = vm.user("systemctl --user show -P TimeoutStopUSec xdg-document-portal")
    check("a hanging document portal cannot delay the shutdown", out.strip() == "5s", out)
    check("a hanging service cannot delay the shutdown for long", "45s" in vm.sh("systemctl show -P DefaultTimeoutStopUSec")[1])
    # Not stopped by the shutdown itself: after 15 s it writes to the serial log what is still in the way.
    vm.sh("systemd-run -q -p DefaultDependencies=no -p StandardOutput=file:/dev/ttyS0 bash -c "
          "'sleep 15; echo NEX-LATE; systemctl list-jobs --no-pager; ps -eo pid,etimes,stat,wchan:20,cgroup:60,args --sort=cgroup | grep -v \\\\[; echo NEX-END'")
    vm.sh("systemctl --no-block poweroff")
    t = time.time()
    ok = vm.wait_exit(150)
    # Nothing may wait for a key or a timeout (90 s) at the end.
    seconds = int(time.time() - t)
    if not ok or seconds > 14:
        print((vm.out / f"{vm.name}-serial.log").read_text(errors="replace").rpartition("NEX-LATE")[2][:9000])
    check("shutdown", ok and seconds < 60, f"{seconds} s")
finally:
    vm.close()
print(f"\n{vm.name}: {'all tests passed' if not fails else f'{fails} failed'}")
sys.exit(bool(fails))
