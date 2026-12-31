#!/usr/bin/env python3
"""Use an installed system hard: many starts, power cuts, full memory, many windows.

stability.py DISK VARS {bios|uefi} [--cycles N]

DISK and VARS come from "test-qemu.sh install"; they are not changed.
"""
import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vm import VM  # noqa: E402

PASSWORD = "nextest2026"
DESKTOP = ("xfce4-session", "xfwm4", "xfdesktop", "xfce4-panel")
APPS = ("thunar", "xfce4-terminal", "mousepad", "xfce4-settings-manager", "nex-taskbar", "nex-control", "nex-move", "nex-ai-model", "nex-check", "nex-assistant")

ap = argparse.ArgumentParser()
ap.add_argument("disk")
ap.add_argument("vars")
ap.add_argument("firmware", choices=["bios", "uefi"])
ap.add_argument("--cycles", type=int, default=8)
a = ap.parse_args()
name = f"stability-{a.firmware}"
work = Path("build/qemu")
disk, nvram = work / f"{name}.qcow2", work / f"{name}-vars.fd"
subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", str(Path(a.disk).resolve()), str(disk)], check=True)
if a.firmware == "uefi":
    shutil.copy(a.vars, nvram)
fails = 0


def check(label, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {label}{': ' + str(detail).strip()[:500] if detail else ''}", flush=True)
    return ok


def guest(label, script, show=False, timeout=60):
    code, out = vm.sh(script, timeout)
    return check(label, code == 0, out if show or code else "")


def login(label):
    if not check(f"{label}: login screen", vm.wait_for("pgrep -x slick-greeter", 300)):
        vm.shot("no-login")
        raise SystemExit(1)
    time.sleep(25)
    for _ in range(3):
        vm.keys("esc")
        time.sleep(1)
        vm.type(PASSWORD + "\n")
        if vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -x xfce4-panel", 120):
            break
    else:
        vm.shot("no-desktop")
        check(f"{label}: desktop", False)
        raise SystemExit(1)
    check(f"{label}: desktop", True)


def healthy(label):
    guest(f"{label}: no failed services", "x=$(systemctl --failed --plain --no-legend); test -z \"$x\" || { echo \"$x\"; false; }")
    guest(f"{label}: no crash or kernel error", "x=$(journalctl -b -q -o cat -g 'segfault|dumped core|BUG:|Oops|Call Trace|EXT4-fs error|I/O error'); test -z \"$x\" || { echo \"$x\" | head -5; false; }")


def pids():
    return vm.sh("for p in " + " ".join(DESKTOP) + "; do echo $p $(pgrep -u next -x $p | sort -n | head -1); done")[1]


def memory():
    """Memory of the desktop itself in MiB."""
    return int(vm.sh("t=0; for p in $(pgrep -u next -x 'xfwm4|xfdesktop|xfce4-panel') $(pgrep -x Xorg); do t=$((t + $(awk '/^Pss:/{print $2}' /proc/$p/smaps_rollup))); done; echo $((t / 1024))")[1])


vm = VM(name, a.firmware, disk=disk, ram=3072, vars_file=nvram)
try:
    vm.wait_shell(900)
    login("start 1")
    healthy("start 1")
    vm.sh("pkill -f /usr/bin/nex-welcome")

    # Every second start follows a power cut in the middle of writing.
    for i in range(2, a.cycles + 1):
        cut = i % 2 == 0
        label = f"start {i} after a {'power cut' if cut else 'normal shutdown'}"
        vm.sh(f"echo important-{i} > /home/next/file-{i}; sync")
        if cut:
            vm.sh("(update-initramfs -u; dd if=/dev/zero of=/home/next/big bs=1M count=3000) >/dev/null 2>&1 &")
            time.sleep(9)
            vm.qmp("system_reset")
        else:
            seconds = vm.leave("reboot")
            check(f"{label}: it starts again in time", seconds is not None and seconds < 90, f"{seconds:.0f} s" if seconds is not None else "not in 180 s")
        time.sleep(20)
        vm.wait_shell(900)
        login(label)
        healthy(label)
        guest(f"{label}: files are still there", " && ".join(f"grep -qx important-{n} /home/next/file-{n}" for n in range(2, i + 1)))
        guest(f"{label}: disk is writable and packages are fine", "touch /var/tmp/w && test -z \"$(dpkg --audit)\"; rm -f /home/next/big")
    vm.sh("pkill -f /usr/bin/nex-welcome")

    time.sleep(20)
    before, old = memory(), pids()
    for _ in range(3):  # fill the caches once before measuring
        for app in APPS:
            vm.user(f"setsid -f {app} >/dev/null 2>&1", name="next")
        time.sleep(15)
        for app in APPS:
            vm.sh(f"pkill -u next -f '(^|/){app}( |$)'")
        time.sleep(4)
    warm = memory()
    for _ in range(7):
        for app in APPS:
            vm.user(f"setsid -f {app} >/dev/null 2>&1", name="next")
        time.sleep(15)
        for app in APPS:
            vm.sh(f"pkill -u next -f '(^|/){app}( |$)'")
        time.sleep(4)
    after = memory()
    check("80 windows opened and closed: same desktop is running", pids() == old, "" if pids() == old else f"{old} -> {pids()}")
    check("80 windows opened and closed: memory does not keep growing", after - warm < 60, f"{before}, {warm}, {after} MiB")

    # A program that takes all memory must die, not the desktop.
    vm.user("setsid -f python3 -c 'x=[]\nwhile True: x.append(bytearray(b\"1\")*(1<<24))' >/dev/null 2>&1", name="next")
    gone = False
    end = time.time() + 400
    while time.time() < end and not gone:
        time.sleep(5)
        try:
            gone = vm.sh("! pgrep -u next -f 'x.append'", 60)[0] == 0
        except TimeoutError:
            vm.wait_shell(300)
    check("a program that takes all memory is stopped", gone)
    time.sleep(10)
    check("and the desktop survives it", pids() == old, "" if pids() == old else f"{old} -> {pids()}")
    vm.shot("after-memory")

    vm.sh("for i in 1 2 3 4; do timeout 120 sh -c 'while :; do :; done' & done; wait", 200)
    check("the desktop survives 2 minutes of full load", pids() == old)
    guest("no failed services at the end", "x=$(systemctl --failed --plain --no-legend); test -z \"$x\" || { echo \"$x\"; false; }")
    guest("system clock runs", "a=$(date +%s); sleep 3; test $(($(date +%s) - a)) -ge 3")
    # Rarely, these two miss the request to stop (one in a hundred, when the computer
    # is switched off while it starts). SIGCONT does nothing, so here they always miss it.
    vm.sh("for d in udisks2 user@; do mkdir -p /run/systemd/system/$d.service.d; "
          "printf '[Service]\\nKillSignal=SIGCONT\\n' > /run/systemd/system/$d.service.d/lost.conf; done; systemctl daemon-reload")
    vm.sh("systemctl --no-block poweroff")
    t = time.time()
    ok = vm.wait_exit(180)
    check("shutdown, although two services hang", ok and time.time() - t < 60, f"{int(time.time() - t)} s")
finally:
    vm.close()
    disk.unlink(missing_ok=True)
print(f"\n{name}: {'all tests passed' if not fails else f'{fails} failed'}")
sys.exit(bool(fails))
