"""First login, restart at once, switch off at once; again and again. Shows what holds the system up."""
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vm import VM  # noqa: E402

base = Path("build/qemu/install-uefi.qcow2").resolve()
LOOK = "systemctl list-jobs --no-pager; ps axo pid,user,stat,wchan:20,etimes,args --sort=etimes | grep -v ' \\[' | cut -c1-170 | head -70"
LOG = "journalctl -b {} -o short-monotonic --no-pager | tail -{} | cut -c1-230"
bad = 0


def bootid():
    try:
        return vm.sh("cat /proc/sys/kernel/random/boot_id", 2)[1].strip()
    except (TimeoutError, OSError):
        return ""


def report(title, script):
    print(f"--- {title}", flush=True)
    try:
        print(vm.sh(script, 40)[1], flush=True)
    except Exception as e:
        print("no answer:", repr(e), flush=True)


begin = time.time()
n = 0
while time.time() - begin < 45 * 60:
    n += 1
    disk, nvram = base.with_name("po.qcow2"), base.with_name("po-vars.fd")
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(disk)], check=True)
    shutil.copy(base.with_name("install-uefi-vars.fd"), nvram)
    vm = VM("po", "uefi", disk=disk, ram=3072, vars_file=nvram)
    try:
        vm.wait_shell(300)
        # The state before the first login. This disk is a throwaway copy.
        vm.sh("mv /home/next /home/old; cp -a /etc/skel /home/next; chown -R next: /home/next; chmod 700 /home/next; mv /var/lib/apt/lists /var/lib/apt/lists.old")
        vm.wait_for("pgrep -x slick-greeter", 200)
        time.sleep(12)
        vm.type("nextest2026\n")
        login = vm.wait_for("pgrep -u next -x xfdesktop && pgrep -u next -f libdocklike", 120, 1)
        time.sleep(8)
        vm.user("nex doctor", name="next", timeout=60)
        old = bootid()
        t = time.time()
        vm.sh("systemctl --no-block reboot")
        shown = False
        while (new := bootid()) in ("", old):
            time.sleep(0.3)
            if not shown and new == old and time.time() - t > 12:
                shown = True
                report("still the old system after 12 s", LOOK)
            if time.time() - t > 200:
                break
        restart = time.time() - t
        t = time.time()
        vm.sh("systemctl --no-block poweroff")
        off = vm.wait_exit(45)
        good = off and restart < 40 and not shown
        print(f"{'ok  ' if good else 'SLOW'} round {n}: login {login}, restart {restart:.0f} s, off {off} after {time.time() - t:.0f} s", flush=True)
        if good:
            continue
        bad += 1
        if not off:
            report("not off after 45 s", LOOK)
            vm.shot(f"stuck-{n}")
            if not vm.wait_exit(100):
                print("still on after 145 s", flush=True)
                report("log of this system", LOG.format(0, 60))
                vm.qmp("system_reset")
                time.sleep(4)
        if vm.p.poll() is not None:
            vm.close()
            vm = VM("po", "uefi", disk=disk, ram=3072, vars_file=nvram)
        vm.wait_shell(300)
        report("log -1", LOG.format(-1, 90))
        report("log -2", LOG.format(-2, 110))
    finally:
        vm.close()
        disk.unlink()
print(f"slow: {bad} of {n}")
sys.exit(bool(bad))
