"""Switch off again and again while NEX OS is still starting."""
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from vm import VM  # noqa: E402

part = int(sys.argv[1])
base = Path("build/qemu/install-uefi.qcow2").resolve()
bad = 0
for n in range(24):
    delay = [0, 1, 2, 3, 4, 6, 9, 14][n % 8] + part * 0.25
    disk, nvram = base.with_name("po.qcow2"), base.with_name("po-vars.fd")
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2", str(disk)], check=True)
    shutil.copy(base.with_name("install-uefi-vars.fd"), nvram)
    vm = VM(f"po{n}", "uefi", disk=disk, ram=3072, vars_file=nvram)
    try:
        vm.wait_shell(300)
        time.sleep(delay)
        up = vm.sh("cut -d' ' -f1 /proc/uptime")[1]
        t = time.time()
        said = vm.sh("systemctl --no-block poweroff 2>&1")
        ok = vm.wait_exit(60)
        print(f"{'ok  ' if ok else 'SLOW'} round {n}: uptime {up}, off after {time.time() - t:.0f} s, {said}", flush=True)
        if ok:
            continue
        bad += 1
        try:
            print(vm.sh("systemctl list-jobs; systemctl is-system-running; ps axo pid,stat,etimes,args --sort=etimes | grep -v '\\[' | head -60", 20)[1], flush=True)
        except Exception as e:
            print("shell is gone:", e, flush=True)
        ended = vm.wait_exit(120)
        print("it ended later" if ended else "it still hangs", f"{time.time() - t:.0f} s", flush=True)
        if ended:
            vm.close()
            vm = VM(f"po{n}b", "uefi", disk=disk, ram=3072, vars_file=nvram)
        else:
            vm.qmp("system_reset")
            time.sleep(5)
        vm.wait_shell(300)
        print(vm.sh("journalctl -b -1 -o short-monotonic --no-pager | tail -170 | cut -c1-230", 60)[1], flush=True)
    finally:
        vm.close()
        disk.unlink()
print("slow:", bad)
sys.exit(bool(bad))
