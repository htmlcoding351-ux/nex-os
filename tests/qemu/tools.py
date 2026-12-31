"""NEX Search, the focus timer and the screen recorder, in the desktop of a test machine."""
import time

QUIET = "xfconf-query -c xfce4-notifyd -p /do-not-disturb"
RECORD = """import importlib.machinery, importlib.util, signal, subprocess, sys, time
l = importlib.machinery.SourceFileLoader("rec", "/usr/bin/nex-record"); m = importlib.util.module_from_spec(importlib.util.spec_from_loader("rec", l)); l.exec_module(m)
p = subprocess.Popen(m.command((0, 0, 401, 301), "both", "/tmp/nt/sound.mp4"), stderr=subprocess.PIPE, text=True)
time.sleep(8); p.send_signal(signal.SIGINT); print(p.communicate(timeout=30)[1])
"""
PROBE = "ffprobe -v error -show_entries stream=codec_name,width,height -of csv=p=0 "


def run(vm, check):
    vm.sh("mkdir -p /tmp/nt; chmod 777 /tmp/nt")

    def window(name, timeout=60):
        ok = vm.wait_for(f"export DISPLAY=:0 XAUTHORITY=/home/nex/.Xauthority; xdotool search --onlyvisible --name '{name}'", timeout)
        time.sleep(2)
        return ok

    vm.user("mkdir -p ~/Documents/sekolah; echo isi > ~/Documents/sekolah/'Rangkuman biologi.txt'")
    vm.user("xdotool key super+s")
    ok = window("^NEX Search$")
    check("search opens with Super+S", ok)
    vm.user("xdotool type --delay 40 biologi")
    time.sleep(2)
    vm.shot("search-file")
    vm.user("xdotool key Return")
    ok = window("Rangkuman biologi")
    check("search opens a file", ok)
    vm.sh("pkill -x mousepad")
    vm.user("setsid -f nex-search >/tmp/nt/search.log 2>&1")
    window("^NEX Search$")
    vm.user("xdotool type --delay 40 '12*12'")
    time.sleep(2)
    vm.shot("search-sum")
    vm.user("xdotool key Return")
    time.sleep(3)
    o = vm.user("python3 -c \"import gi; gi.require_version(\\\"Gtk\\\", \\\"3.0\\\"); from gi.repository import Gtk, Gdk; print(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text())\" 2>/dev/null")[1]
    check("search copies the result of a sum", o.strip() == "144", o)
    c, o = vm.sh("pgrep -f /usr/bin/nex-search; cat /tmp/nt/search.log")
    check("search closes and leaves nothing running", not o.strip(), o)

    vm.user("setsid -f nex-focus >/tmp/nt/focus.log 2>&1")
    window("Focus timer")
    vm.user("xdotool key space")
    time.sleep(3)
    vm.shot("focus")
    during = vm.user(QUIET)[1].strip()
    vm.sh("pkill -f /usr/bin/nex-focus")
    time.sleep(3)
    after = vm.user(QUIET)[1].strip()
    check("focus timer silences notifications only while it runs", (during, after) == ("true", "false"), f"{during} {after}")

    vm.user("setsid -f nex-record >/tmp/nt/record.log 2>&1")
    window("Record the screen")
    vm.shot("record")
    vm.user("xdotool key space")
    started = vm.wait_for("ls /home/nex/Videos/*.mp4", 60)
    time.sleep(6)
    vm.user("xdotool key shift+super+r")
    vm.wait_for("! pgrep -x ffmpeg", 60)
    time.sleep(3)
    vm.shot("record-done")
    c, o = vm.user(PROBE + "~/Videos/*.mp4")
    check("screen recorder starts, stops with Super+Shift+R and leaves a video", started and c == 0 and o.startswith("h264"), o + vm.sh("cat /tmp/nt/record.log")[1])
    vm.sh("pkill -f /usr/bin/nex-record; rm -f /home/nex/Videos/*.mp4")
    vm.sh("cat > /tmp/nt/rec.py << 'EOF'\n" + RECORD + "EOF")
    c, o = vm.user("python3 /tmp/nt/rec.py; " + PROBE + "/tmp/nt/sound.mp4", timeout=90)
    check("screen recorder adds sound, with an even picture size", "h264,400,300" in o and "aac" in o, o)
