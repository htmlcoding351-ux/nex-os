"""Drive a QEMU machine for tests.

The ISO under test is never modified. systemd reads a unit from SMBIOS strings
(systemd.system-credentials(7)), and that unit gives the test a root shell on a
virtio port. The port exists only in this virtual machine.
"""
import base64
import http.server
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

OVMF = [("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"), ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd")]
OVMF_SECURE = ("/usr/share/OVMF/OVMF_CODE_4M.ms.fd", "/usr/share/OVMF/OVMF_VARS_4M.ms.fd")
UNIT = """[Unit]
DefaultDependencies=no
After=basic.target
[Service]
StandardInput=file:/dev/virtio-ports/nex.test
StandardOutput=file:/dev/virtio-ports/nex.test
StandardError=null
ExecStartPre=/usr/bin/udevadm wait --timeout=120 /dev/virtio-ports/nex.test
ExecStart=/bin/bash
Restart=always
"""


def serve(folder):
    """Offer a folder of packages to the test machine only; returns the APT source."""
    with open(f"{folder}/Packages", "w") as f:
        subprocess.run(["dpkg-scanpackages", "--multiversion", "."], cwd=folder, stdout=f, stderr=subprocess.DEVNULL, check=True)

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args):
            super().__init__(*args, directory=folder)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"deb [trusted=yes] http://10.0.2.2:{server.server_port} ./"


class VM:
    def __init__(self, name, firmware="bios", iso=None, disk=None, ram=4096, out="output/tests", size="1366x768", vars_file=None, usb=None):
        self.name, self.out = name, Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.dir = Path(tempfile.mkdtemp(prefix="nex-vm-"))
        self.start = time.time()
        w, h = size.split("x")
        kvm = os.access("/dev/kvm", os.W_OK)
        cred = lambda n, v: ["-smbios", f"type=11,value=io.systemd.credential.binary:{n}={base64.b64encode(v.encode()).decode()}"]
        a = ["qemu-system-x86_64", "-name", name, "-m", str(ram), "-smp", str(min(4, os.cpu_count() or 1)),
             "-accel", "kvm" if kvm else "tcg,thread=multi,tb-size=1024", "-cpu", "host" if kvm else os.environ.get("NEX_CPU", "max"),
             "-machine", "q35,smm=on" if firmware == "secure" else "q35", "-display", "none", # NEX_VGA=std or vmware tests another card; VirtualBox uses a VMware one.
             *(["-vga", os.environ["NEX_VGA"]] if "NEX_VGA" in os.environ else ["-vga", "none", "-device", f"virtio-vga,xres={w},yres={h},edid=on"]),
             "-device", "qemu-xhci", "-device", "usb-tablet", "-device", "intel-hda", "-device", "hda-duplex,audiodev=a", "-audiodev", "none,id=a",
             "-netdev", "user,id=n", "-device", "virtio-net-pci,netdev=n", "-device", "virtio-rng-pci",
             "-device", "virtio-serial-pci", "-chardev", f"socket,id=t,path={self.dir}/shell,server=on,wait=off", "-device", "virtserialport,chardev=t,name=nex.test",
             "-qmp", f"unix:{self.dir}/qmp,server=on,wait=off", "-serial", f"file:{self.out}/{name}-serial.log"]
        a += cred("systemd.extra-unit.nex-test.service", UNIT) + cred("systemd.unit-dropin.sysinit.target~nex", "[Unit]\nWants=nex-test.service\n")
        if firmware != "bios":
            code, tmpl = OVMF_SECURE if firmware == "secure" else next(p for p in OVMF if Path(p[0]).exists())
            self.vars = Path(vars_file) if vars_file else self.dir / "vars.fd"
            if not self.vars.exists():
                shutil.copy(tmpl, self.vars)
            if firmware == "secure":
                a += ["-global", "driver=cfi.pflash01,property=secure,value=on"]
            a += ["-drive", f"if=pflash,format=raw,readonly=on,file={code}", "-drive", f"if=pflash,format=raw,file={self.vars}"]
        if disk:
            a += ["-drive", f"file={disk},if=none,id=d,format=qcow2,cache=unsafe,discard=unmap", "-device", "virtio-blk-pci,drive=d,bootindex=2"]
        if iso:
            a += ["-drive", f"file={iso},if=none,id=c,media=cdrom,readonly=on", "-device", "ide-cd,drive=c,bootindex=1"]
        if usb:  # an empty USB disk of this many GB
            stick = self.dir / "usb.img"
            with open(stick, "wb") as f:
                f.truncate(usb << 30)
            a += ["-drive", f"file={stick},if=none,id=u,format=raw", "-device", "usb-storage,drive=u,removable=on"]
        self.log = open(self.out / f"{name}-qemu.log", "w")
        self.p = subprocess.Popen(a, stdout=self.log, stderr=subprocess.STDOUT)
        self.q = self._connect("qmp")
        self.qf = self.q.makefile("rw")
        self.qf.readline()
        self.qmp("qmp_capabilities")
        self.s = self._connect("shell")
        self.n = 0

    def crashed(self):
        """Exit with status 75 if the emulator itself was killed by a signal.

        That says nothing about the guest, so test-qemu.sh starts the test again.
        """
        try:
            code = self.p.wait(3)
        except subprocess.TimeoutExpired:
            return
        if code < 0:
            print(f"QEMU crashed on the host (signal {-code}); the test is void", flush=True)
            os._exit(75)

    def _connect(self, name):
        for _ in range(100):
            try:
                s = socket.socket(socket.AF_UNIX)
                s.connect(str(self.dir / name))
                return s
            except OSError:
                if self.p.poll() is not None:
                    raise RuntimeError(f"QEMU stopped; see {self.log.name}")
                time.sleep(0.1)
        raise TimeoutError(name)

    def elapsed(self):
        return int(time.time() - self.start)

    def qmp(self, cmd, **args):
        try:
            return self._qmp(cmd, **args)
        except (OSError, ValueError):
            self.crashed()
            raise

    def _qmp(self, cmd, **args):
        self.qf.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
        self.qf.flush()
        while True:
            r = json.loads(self.qf.readline())
            if "return" in r or "error" in r:
                if "error" in r:
                    raise RuntimeError(r["error"])
                return r["return"]

    def shot(self, label):
        f = (self.out / f"{self.name}-{label}.png").resolve()
        self.qmp("screendump", filename=str(f), format="png")
        for _ in range(50):
            if f.exists() and f.stat().st_size:
                break
            time.sleep(0.1)
        return f

    def wait_painted(self, timeout=240):
        """Wait until the wallpaper is drawn; slow emulation shows black first."""
        from PIL import Image
        end = time.time() + timeout
        while time.time() < end:
            with Image.open(self.shot("paint")) as im:
                w, h = im.size
                box = im.convert("L").crop((w // 4, h // 5, w * 3 // 5, h * 4 // 5))  # left of notifications
                # The mouse pointer alone is bright too, but only a few pixels.
                if sum(box.histogram()[40:]) > 2000:
                    time.sleep(4)
                    return True
            time.sleep(4)
        return False

    def keys(self, *combos, pause=0.12):
        """Press key combinations such as 'ctrl-alt-t' or 'ret'."""
        for c in combos:
            self.qmp("send-key", keys=[{"type": "qcode", "data": k} for k in c.split("-")])
            time.sleep(pause)

    def type(self, text):
        m = {" ": "spc", "-": "minus", "_": "shift-minus", ".": "dot", "/": "slash", "\n": "ret"}
        for ch in text:
            self.keys("shift-" + ch.lower() if ch.isupper() else m.get(ch, ch))

    def click(self, x, y, w=1366, h=768, hold=0.1):
        pos = [{"type": "abs", "data": {"axis": a, "value": int(v * 32767 / m)}} for a, v, m in (("x", x, w), ("y", y, h))]
        self.qmp("input-send-event", events=pos)
        time.sleep(0.15)
        for down in (True, False):
            self.qmp("input-send-event", events=[{"type": "btn", "data": {"button": "left", "down": down}}])
            time.sleep(hold)

    def sh(self, script, timeout=60):
        """Run a root shell script in the guest; returns (status, output)."""
        self.n += 1
        mark = f"__nex_{self.n}_"
        code = base64.b64encode(script.encode()).decode()
        self.s.sendall(f"\necho {code} | base64 -d | timeout {timeout} bash 2>&1; echo {mark}$?_\n".encode())
        buf, end = b"", time.time() + timeout + 10
        while time.time() < end:
            self.s.settimeout(max(0.1, end - time.time()))
            try:
                d = self.s.recv(65536)
            except socket.timeout:
                break
            if not d:  # the machine is off
                break
            buf += d
            t = buf.decode(errors="replace")
            if mark in t and t.split(mark)[1].count("_"):
                out, rest = t.split(mark)[:2]
                return int(rest.split("_")[0]), out.strip()
        raise TimeoutError(f"guest shell: {script[:60]}")

    def wait_shell(self, timeout=600):
        end = time.time() + timeout
        while time.time() < end:
            if self.p.poll() is not None:
                self.crashed()
                raise RuntimeError("QEMU stopped")
            try:
                self.s.setblocking(False)
                try:
                    while self.s.recv(65536):
                        pass
                except BlockingIOError:
                    pass
                self.s.setblocking(True)
                if self.sh("echo up", timeout=1)[1].endswith("up"):
                    return self.elapsed()
            except (TimeoutError, OSError):
                pass
        raise TimeoutError("the guest did not start")

    def wait_for(self, script, timeout=300, every=3):
        end = time.time() + timeout
        while time.time() < end:
            if self.sh(script)[0] == 0:
                return True
            time.sleep(every)
        return False

    def user(self, cmd, name="nex", timeout=60):
        q = cmd.replace("'", "'\\''")
        return self.sh(f"u=$(id -u {name}); runuser -u {name} -- env HOME=/home/{name} DISPLAY=:0 XDG_CURRENT_DESKTOP=XFCE XDG_RUNTIME_DIR=/run/user/$u "
                       f"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$u/bus XAUTHORITY=/home/{name}/.Xauthority LANG=C.UTF-8 bash -c '{q}'", timeout)

    def leave(self, action, timeout=180):
        """Switch off or restart. The test shell lives until the end, so it can tell what is in the way.

        Returns the seconds until the system was gone, or None after the time limit."""
        boot = self.sh("cat /proc/sys/kernel/random/boot_id")[1]
        self.sh(f"systemctl --no-block {action}")
        start, told = time.time(), False
        while time.time() - start < timeout:
            if self.p.poll() is not None:
                return time.time() - start
            late = time.time() - start > 12
            try:
                if self.sh("cat /proc/sys/kernel/random/boot_id", 1 if late else 2)[1] != boot:
                    return time.time() - start
                if late and not told:
                    told = True
                    print(f"     {action} is slow, in the way are:", flush=True)
                    print(self.sh("systemctl list-jobs --no-pager; for u in $(systemctl list-units --state=deactivating --plain --no-legend | awk '{print $1}'); do "
                                  "systemctl status --no-pager -n 4 $u; done; for u in $(loginctl list-users --no-legend | awk '{print $1}'); do echo \"account $u\"; "
                                  "cat /sys/fs/cgroup/user.slice/user-$u.slice/cgroup.procs /sys/fs/cgroup/user.slice/user-$u.slice/*/cgroup.procs 2>/dev/null; done; "
                                  "ps -eo pid,ppid,etimes,stat,wchan:22,user:12,args | grep -v ' \\[' | cut -c1-200; journalctl -b -q -n 30 -o short-monotonic --no-pager | cut -c1-220", 20)[1], flush=True)
            except (TimeoutError, OSError):
                pass
            time.sleep(1)
        return None

    def wait_exit(self, timeout=120):
        try:
            self.p.wait(timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def close(self):
        if self.p.poll() is None:
            self.p.terminate()
            self.p.wait(20)
        for s in (self.q, self.s):
            s.close()
        shutil.rmtree(self.dir, ignore_errors=True)
