"""NEX Studio: its engine, its preview without a GPU, and a recording made with the window."""
import base64
import io
import pathlib
import time

PROBE = "ffprobe -v error -show_entries stream=codec_name:format=duration -of csv=p=0 "


def frame_lines(shot):
    """Rows of the screenshot with the long line that only the engine draws around the selected source."""
    from PIL import Image
    with Image.open(shot) as im:
        im = im.convert("RGB")
        w, h = im.size
        data = im.tobytes()
    rows = 0
    for y in range(h):
        row = data[y * w * 3:(y + 1) * w * 3]
        rows += sum(1 for x in range(0, w * 3, 3) if row[x] < 12 and row[x + 1] > 215 and row[x + 2] > 240) > 250
    return rows


def run(vm, check):
    vm.sh("mkdir -p /tmp/st; chmod 777 /tmp/st; rm -f /tmp/st/t.b64")
    for name in ("studio/test_engine.py", "apps/rtmp_server.py"):
        file = pathlib.Path(__file__).parent.parent / name
        code = base64.b64encode(file.read_bytes()).decode()
        vm.sh(": > /tmp/st/t.b64")
        for i in range(0, len(code), 2000):
            vm.sh(f"printf %s {code[i:i + 2000]} >> /tmp/st/t.b64")
        vm.sh(f"base64 -d /tmp/st/t.b64 > /tmp/st/{file.name}")
    c, o = vm.user("python3 /tmp/st/test_engine.py", timeout=240)
    print(o, flush=True)
    check("the engine of NEX Studio passes its tests", c == 0 and "all tests passed" in o and "sound of the computer" in o and "it goes live" in o, "" if c == 0 else o[-600:])

    vm.user("setsid -f nex-studio >/tmp/st/studio.log 2>&1")
    seen = vm.wait_for("export DISPLAY=:0 XAUTHORITY=/home/nex/.Xauthority; xdotool search --onlyvisible --name '^NEX Studio$'", 60)
    time.sleep(6)
    rows = frame_lines(vm.shot("studio"))
    check("NEX Studio opens and shows a preview without a GPU", seen and rows >= 2, f"{rows} lines")
    vm.user("xdotool key ctrl+r")
    started = vm.wait_for("ls /home/nex/Videos/NEX*.mkv", 30)
    time.sleep(6)
    vm.user("timeout 20 xdotool windowactivate --sync $(xdotool search --class nex-studio | tail -1); sleep 1; xdotool key ctrl+r")
    vm.wait_for("ls /home/nex/Videos/NEX*.mp4 && ! ls /home/nex/Videos/NEX*.mkv", 60)
    time.sleep(3)
    vm.shot("studio-saved")
    c, o = vm.user(PROBE + "~/Videos/NEX*.mp4")
    log = vm.sh("cat /tmp/st/studio.log")[1]
    check("NEX Studio records with Ctrl+R and saves an MP4", started and c == 0 and "h264" in o and "aac" in o, o + log[-300:])
    # Closing the window during a recording must keep the video.
    vm.user("timeout 20 xdotool windowactivate --sync $(xdotool search --class nex-studio | tail -1); sleep 1; xdotool key ctrl+r")
    time.sleep(6)
    vm.sh("pkill -TERM -f '^/usr/bin/python3 -I /usr/bin/nex-studio'")
    gone = vm.wait_for("! pgrep -f '/usr/bin/[n]ex-studio|[s]tudio-engine'", 40)
    n, o = vm.user("for f in ~/Videos/NEX*; do " + PROBE + "\"$f\" >/dev/null || exit 1; done; ls ~/Videos | grep -c '^NEX Studio.*mp4'")
    check("closing NEX Studio finishes the video, and nothing keeps running", gone and n == 0 and o.strip() == "2", o)
    check("NEX Studio reports no errors", "Traceback" not in log + vm.sh("cat /tmp/st/studio.log")[1], log[-300:])
    vm.sh("rm -f /home/nex/Videos/NEX*")
    live(vm, check)


def live(vm, check):
    """Live from the window, to a server in the machine itself: nothing before the last question, and the key stays secret."""
    key = "nexkey-4711-abcd"
    vm.user("setsid -f python3 /tmp/st/rtmp_server.py 19360 /tmp/st/ui " + key + " >/dev/null 2>&1")
    # An own server is chosen beforehand; everything else is done with the keyboard.
    vm.user("""python3 -c 'import json, os; p = os.path.expanduser("~/.config/nex/studio.json"); d = json.load(open(p)); """
            """d["choices"].update(service="own", server="rtmp://127.0.0.1:19360/live", keep=True, minimize=False); json.dump(d, open(p, "w"))'""")
    vm.user("setsid -f nex-studio >/tmp/st/live.log 2>&1")
    vm.wait_for("export DISPLAY=:0 XAUTHORITY=/home/nex/.Xauthority; xdotool search --onlyvisible --name '^NEX Studio$'", 60)
    time.sleep(6)
    vm.user("xdotool key ctrl+l; sleep 2; xdotool type " + key + "; xdotool key Return; sleep 2")
    shots = [vm.shot("studio-live-question")]
    c, _o = vm.sh("ls /tmp/st/ui/log")
    _c, o = vm.sh("ss -ltn | grep 127.0.0.1:19360 || ss -ltn")
    check("NEX Studio asks before it goes live, and sends nothing before the answer", c != 0 and "19360" in o, o)
    vm.user("xdotool key Tab; sleep 1; xdotool key Return")
    seen = vm.wait_for("grep -q publish /tmp/st/ui/log", 40)
    time.sleep(8)
    shots.append(vm.shot("studio-live"))
    # The live session has no key ring yet, so the desktop asks for its password; the stream goes on meanwhile.
    vm.user("xdotool key Escape; sleep 2; xdotool key ctrl+r")
    vm.wait_for("grep -q deleteStream /tmp/st/ui/log && ls /home/nex/Videos/NEX*.mp4", 40)
    time.sleep(3)
    shots.append(vm.shot("studio-live-ended"))
    good, o = vm.user("for f in /tmp/st/ui/live-1.flv ~/Videos/NEX*.mp4; do " + PROBE + '"$f" || exit 1; done')
    log = vm.sh("cat /tmp/st/ui/log /tmp/st/live.log")[1]
    good = seen and good == 0 and o.count("h264") == 2 and o.count("aac") == 2 and "deleteStream" in log
    check("NEX Studio goes live, ends the stream and saves the video beside it", good, o + log[-400:])
    if not good:
        for f in shots:  # so that the log alone shows what went wrong
            from PIL import Image
            small = io.BytesIO()
            Image.open(f).convert("RGB").resize((800, 500)).save(small, "JPEG", quality=60)
            print("PICTURE", f.stem, base64.b64encode(small.getvalue()).decode())
    c, o = vm.sh("grep -rl " + key + " /home/nex /tmp/st/live.log 2>/dev/null")
    check("the stream key is in no file", o.strip() == "", o)
    vm.sh("pkill -TERM -f '^/usr/bin/python3 -I /usr/bin/nex-studio'; pkill -f /tmp/st/rtmp_server.py; rm -f /home/nex/Videos/NEX*")
    vm.wait_for("! pgrep -f '/usr/bin/[n]ex-studio|[s]tudio-engine'", 40)
