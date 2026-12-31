"""NEX Studio: its engine, its preview without a GPU, and a recording made with the window."""
import base64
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
    code = base64.b64encode((pathlib.Path(__file__).parent.parent / "studio/test_engine.py").read_bytes()).decode()
    for i in range(0, len(code), 2000):
        vm.sh(f"printf %s {code[i:i + 2000]} >> /tmp/st/t.b64")
    vm.sh("base64 -d /tmp/st/t.b64 > /tmp/st/test_engine.py")
    c, o = vm.user("python3 /tmp/st/test_engine.py", timeout=240)
    print(o, flush=True)
    check("the engine of NEX Studio passes its tests", c == 0 and "all tests passed" in o and "sound of the computer" in o, "" if c == 0 else o[-600:])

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
