"""Back up files to a USB disk with the backup app, the way a user does, and get them back."""
import time

PASSWORD = "kucing77"
DISK = "$(readlink -f /dev/disk/by-id/usb-*-0:0)"
SETTINGS = "gsettings get org.gnome.DejaDup backend; gsettings get org.gnome.DejaDup.Drive name"


# Says whether another program holds the mouse or the keyboard at this moment.
GRAB = """import ctypes as C
x = C.CDLL("libX11.so.6"); x.XOpenDisplay.restype = C.c_void_p; x.XDefaultRootWindow.argtypes = [C.c_void_p]; x.XDefaultRootWindow.restype = C.c_ulong
x.XGrabPointer.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_uint, C.c_int, C.c_int, C.c_ulong, C.c_ulong, C.c_ulong]
x.XGrabKeyboard.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_int, C.c_ulong]; x.XCloseDisplay.argtypes = [C.c_void_p]
d = x.XOpenDisplay(None); r = x.XDefaultRootWindow(d)
print("pointer", ("free", "taken", "old", "unseen", "frozen")[x.XGrabPointer(d, r, 0, 4, 1, 1, 0, 0, 0)], "keyboard", ("free", "taken", "old", "unseen", "frozen")[x.XGrabKeyboard(d, r, 0, 1, 1, 0)])
x.XCloseDisplay(d)
"""


class Missing(Exception):
    """A window of the backup app did not come."""


def screen_text(vm):
    """The words on the screen, read by the text recognition of NEX OS."""
    return vm.user("rm -f /tmp/words.png; xfce4-screenshooter -f -s /tmp/words.png >/dev/null 2>&1; tesseract /tmp/words.png - --psm 11 2>/dev/null | xargs -d '\n' echo")[1]


def run(vm, check):
    try:
        steps(vm, check)
    except Missing as e:
        vm.shot("backup-missing")
        print(vm.user("xwininfo -root -tree | grep -i dejadup; xdotool getmouselocation getactivewindow getwindowname; ps -u nex -o etime,time,args | grep -E '[d]eja-dup|[d]uplicity'")[1], flush=True)
        print("     on the screen: " + screen_text(vm)[:900], flush=True)
        check(f"window '{e}' of the backup app opens", False, vm.user("tail -2 /tmp/deja-dup.log")[1])
    vm.sh("pkill -x deja-dup")


def steps(vm, check):
    # Safe graphics uses the screen size of the firmware.
    screen = [int(n) for n in vm.user("xdotool getdisplaygeometry")[1].split()[-2:]]

    def window(title, timeout=150):
        """Wait for a visible window that has stopped moving; returns its position and width."""
        end, last = time.time() + timeout, None
        while time.time() < end:
            # xdotool counts the title bar twice for some windows; xwininfo does not.
            out = vm.user(f"for w in $(xdotool search --onlyvisible --name '^{title}$'); do xwininfo -id $w; done")[1]
            g = dict(line.strip().split(":", 1) for line in out.splitlines() if ":" in line)
            if int(g.get("Width", 0)) > 100:
                now = int(g["Absolute upper-left X"]), int(g["Absolute upper-left Y"]), int(g["Width"])
                if now == last:
                    return now
                last = now
            time.sleep(2)
        raise Missing(title)

    def press(x, y, wait):
        print(f"     click {x} {y}", flush=True)
        vm.click(x, y, *screen, hold=0.4)
        time.sleep(wait)

    def until(action, title, tries=4, timeout=40):
        """Repeat a click until its window comes."""
        for _ in range(tries):
            action()
            try:
                return window(title, timeout)
            except Missing:
                pass
        raise Missing(title)

    def forward(title, wait):
        x, y, width = window(title)
        for _ in range(3):
            before = page(x, y, width)
            press(x + width - 111, y + 77, wait)
            if not wait or page(x, y, width) != before:  # a click can get lost on a busy machine
                return

    def page(x, y, width):
        """What the window shows below its title."""
        from PIL import Image
        with Image.open(vm.shot("backup-page")) as im:
            return im.convert("L").crop((x + 30, y + 120, x + width - 30, y + 330)).point(lambda v: v // 32).tobytes()

    alive = lambda: vm.sh("pgrep -x deja-dup")[0] == 0

    code, out = vm.sh(f"d={DISK}; test -b $d && echo 'type=7' | sfdisk -q $d && udevadm settle && mkfs.exfat -L STICK ${{d}}1 && udevadm trigger --settle ${{d}}1")
    check("USB disk is ready", code == 0, out if code else "")
    vm.user("mkdir -p ~/Documents/sub ~/Downloads; for i in $(seq 20); do head -c $((i * 9000)) /dev/urandom > ~/Documents/f$i.bin; done; "
            "echo halo > ~/Documents/sub/'tugas sekolah.txt'; echo unduhan > ~/Downloads/a.txt; "
            "cd ~; find Documents Downloads -type f -exec md5sum {} + > /tmp/sums")
    vm.user("GSK_RENDERER=cairo setsid -f deja-dup >/tmp/deja-dup.log 2>&1")
    window("Backups")
    check("backup app opens", True)
    time.sleep(6)

    def first_backup():
        x, y, width = window("Backups")
        press(x + width // 2, y + 411, 0)  # Create Your First Backup

    until(first_backup, "Back Up")
    time.sleep(6)
    # A click can also change only the colours of the window, so look for the words of the next page.
    for _ in range(4):
        forward("Back Up", 8)
        arrived = any(word in screen_text(vm) for word in ("Location", "Storage"))
        if arrived or not alive():
            break
    check("backup app reaches the choice of a disk", alive() and arrived, vm.user("tail -2 /tmp/deja-dup.log")[1])
    if not alive():
        return
    vm.shot("backup-place")

    def places():
        x, y, _ = window("Back Up")
        vm.user("xdotool mousemove_relative -- -150 60")  # come from another place each time
        press(x + 383, y + 180, 0)

    try:
        x, y, _ = until(places, "Déjà Dup Backups", 5, 10)  # the list is a window of its own
    except Missing:
        # Now and then this one row does not answer the mouse in the test machine, for a reason not known yet.
        print("     NOTE: the list of places did not open with the mouse, trying the keyboard", flush=True)
        vm.shot("backup-list-mouse")
        print(vm.user(f"python3 - <<'E'\n{GRAB}E\nxprop -root _NET_ACTIVE_WINDOW; pgrep -a picom; xdotool getmouselocation")[1], flush=True)
        x, y, width = window("Back Up")
        press(x + 374, y + 77, 5)  # Back
        forward("Back Up", 8)
        vm.keys("tab", "tab", "spc", pause=0.5)
        x, y, _ = window("Déjà Dup Backups", 20)
    vm.shot("backup-places")
    press(x + 49, y + 162, 3)  # the fourth place, after the three on the internet
    forward("Back Up", 2)
    out = vm.user(SETTINGS)[1]
    check("USB disk can be chosen", out.split() == ["'drive'", "'STICK'"], out)
    asks = window("Require Password\\?", 240)
    check("a password is offered", True)
    time.sleep(3)
    vm.type(PASSWORD)
    press(asks[0] + 383, asks[1] + 259, 1)
    vm.type(PASSWORD)
    time.sleep(2)
    vm.shot("backup-password")
    forward("Require Password\\?", 0)
    done = "test \"$(runuser -u nex -- env HOME=/home/nex XDG_RUNTIME_DIR=/run/user/$(id -u nex) DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$(id -u nex)/bus gsettings get org.gnome.DejaDup last-backup)\" != \"''\" && ! pgrep -x duplicity"
    ok = vm.wait_for(done, 300)
    vm.shot("backup-done")
    # The app closes the disk when it is done, so that it can be pulled out.
    vm.wait_for("! grep -q /media/nex/STICK /proc/mounts", 30)
    vm.sh("mkdir -p /mnt/stick; mount /dev/disk/by-label/STICK /mnt/stick")
    code, out = vm.sh("ls /mnt/stick/*/duplicity-full.*.gpg")
    check("backup is on the USB disk, encrypted", ok and code == 0, "" if ok else out)
    vm.sh("pkill -x deja-dup")
    get = "d=$(ls -d /mnt/stick/nex-*); PASSPHRASE={} duplicity restore --archive-dir /tmp/arc-{} \"file://$d\" /tmp/back-{} 2>&1 | tail -3"
    vm.user(get.format("salah", 0, 0), timeout=120)
    vm.user(get.format(PASSWORD, 1, 1), timeout=240)
    code, out = vm.sh("cd /tmp/back-1/home/nex && md5sum --quiet -c /tmp/sums && wc -l < /tmp/sums")
    check("all files come back the same", code == 0 and out == "22", out)
    check("nothing opens with a wrong password", vm.sh("ls /tmp/back-0/home")[0] != 0)
    vm.sh("umount /mnt/stick")
