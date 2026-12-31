#!/usr/bin/python3
"""The engine of NEX Studio, without its window. Needs X11, ffmpeg and nex-studio.

Usage: test_engine.py [ENGINE]
"""
import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "../apps")]
import rtmp_server  # noqa: E402

ENGINE = sys.argv[1] if len(sys.argv) > 1 else "/usr/lib/nex/studio-engine"
W, H = 640, 360
bad = 0


def check(name, ok, detail=""):
    global bad
    bad += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail != "" else ""), flush=True)


class Engine:
    def __init__(self):
        self.p = subprocess.Popen([ENGINE], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.events, self.errors, self.seen = queue.Queue(), [], []
        threading.Thread(target=lambda: [(self.seen.append(line), self.events.put(json.loads(line))) for line in self.p.stdout], daemon=True).start()
        threading.Thread(target=lambda: [self.errors.append(line) for line in self.p.stderr], daemon=True).start()

    def do(self, command, **more):
        self.p.stdin.write(json.dumps({"do": command, **more}) + "\n")
        self.p.stdin.flush()

    def wait(self, name, timeout=30, **match):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                e = self.events.get(timeout=max(.01, end - time.monotonic()))
            except queue.Empty:
                break
            if e["event"] == name and all(e.get(k) == v for k, v in match.items()):
                return e
        return {}

    def start(self):
        self.do("start", width=W, height=H, out_width=W, out_height=H, fps=30)
        return self.wait("ready", 60)

    def color(self, name, number, x, y, w, h):
        """A plain area; the number is ABGR."""
        self.do("add", id=name, kind="color", settings={"color": number, "width": 100, "height": 100 * h // w}, x=x, y=y, w=w, h=h)


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height:format=duration", "-of", "json", path], capture_output=True, text=True)
    d = json.loads(r.stdout or "{}")
    return [s["codec_name"] for s in d.get("streams", [])], [(s["width"], s["height"]) for s in d.get("streams", []) if "width" in s], float(d.get("format", {}).get("duration", 0))


def pixel(path, x, y, at=1):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", path, "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return tuple(raw[:3])


def near(a, b):
    return len(a) == 3 and all(abs(x - y) < 24 for x, y in zip(a, b))


folder = tempfile.mkdtemp(prefix="nex-studio-test-", dir=os.environ.get("TMPDIR"))
e = Engine()
ready = e.start()
check("engine starts", bool(ready), ready.get("engine", "".join(e.errors)[-300:]))
if not ready:
    sys.exit(1)
e.do("list", kind="screen")
screens = e.wait("list", kind="screen").get("items", [])
check("screens are listed", len(screens) >= 1, [s["name"] for s in screens])
e.do("add", id="screen", kind="screen", settings={"screen": 0, "show_cursor": True}, x=0, y=0, w=W, h=H)
size = e.wait("size", id="screen")
check("the screen is captured", size.get("w", 0) > 100, f"{size.get('w')}x{size.get('h')}")
e.color("red", 0xFF0000FF, 0, 0, W // 2, H)
e.color("blue", 0xFFFF0000, W // 2, 0, W // 2, H)
e.color("green", 0xFF00FF00, 0, 0, W, H)
e.do("add", id="words", kind="text", settings={"text": "NEX", "font": {"face": "Inter", "size": 60}}, x=0, y=0, w=200, h=80)
check("text has a size", e.wait("size", id="words").get("w", 0) > 20)
e.do("order", id="green", up=False)
e.do("order", id="green", up=False)
e.do("show", id="words", on=False)
e.do("add", id="red", kind="color", settings={}, x=0, y=0, w=1, h=1)
check("a name cannot be used twice", e.wait("error", what="add", timeout=10) != {})

mkv, mp4 = folder + "/a b.mkv", folder + "/a b.mp4"
e.do("record", path=mkv, mp4=mp4, crf=23)
check("recording starts", e.wait("recording") != {})
e.do("record", path=folder + "/second.mkv", mp4="", crf=23)
check("a second recording is refused", e.wait("error", what="busy", timeout=10) != {})
time.sleep(3)
e.do("order", id="green", up=True)
e.do("order", id="green", up=True)
time.sleep(3)
status = e.wait("status")
e.do("stop")
saved = e.wait("saved", 60)
check("recording is saved as MP4", saved.get("good") and saved.get("path") == mp4 and not os.path.exists(mkv), saved)
codecs, sizes, seconds = probe(mp4)
check("the video has H.264, AAC and the right size", codecs == ["h264", "aac"] and sizes == [(W, H)] and 4 < seconds < 12, f"{codecs} {sizes} {seconds:.1f} s")
left, right, later = pixel(mp4, 100, 180), pixel(mp4, 500, 180), pixel(mp4, 100, 180, max(1, seconds - .7))
check("the picture is what was arranged", near(left, (255, 0, 0)) and near(right, (0, 0, 255)), f"{left} {right}")
check("a change during the recording is in the video", near(later, (0, 255, 0)), later)
print(f"     {status.get('frames')} frames, {status.get('late')} late, {status.get('skipped')} skipped")

e.do("record", path=folder + "/x.mkv", mp4=mp4, crf=23)
check("an existing file is never overwritten", e.wait("error", what="file", timeout=10) != {})
e.p.stdin.write("nonsense\n")
e.do("remove", id="blue")
e.do("remove", id="blue")
check("wrong commands do no harm", e.wait("error", what="command", timeout=10) != {} and e.p.poll() is None)

# A picture and the window of another program
e.do("show", id="red", on=False)
e.do("show", id="green", on=False)
picture = folder + "/picture.png"
subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0xFF00FF:s=320x180", "-frames:v", "1", picture], check=True)
e.do("add", id="picture", kind="image", settings={"file": picture}, x=0, y=0, w=W // 2, h=H // 2)
other = subprocess.Popen(["python3", "-c", """import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk
w = Gtk.Window(title="NEX test window", default_width=320, default_height=180)
a = Gtk.DrawingArea()
a.connect("draw", lambda _w, c: (c.set_source_rgb(1, 1, 0), c.paint()))
w.add(a); w.show_all(); Gtk.main()"""], stderr=subprocess.DEVNULL)
found, end = [], time.monotonic() + 15
while not found and time.monotonic() < end:
    time.sleep(1)
    e.do("list", kind="window")
    found = [i["value"] for i in e.wait("list", kind="window").get("items", []) if "NEX test window" in i["name"]]
check("windows are listed", len(found) == 1)
e.do("add", id="window", kind="window", settings={"capture_window": found[0] if found else ""}, x=W // 2, y=H // 2, w=W // 2, h=H // 2)
time.sleep(2)
e.do("record", path=folder + "/both.mkv", mp4="", crf=23)
e.wait("recording")
time.sleep(3)
e.do("stop")
e.wait("saved", 30)
other.terminate()
one, two = pixel(folder + "/both.mkv", 160, 90), pixel(folder + "/both.mkv", 480, 270)
check("a picture and a window are recorded", near(one, (255, 0, 255)) and near(two, (255, 255, 0)), f"{one} {two}")

# Sound: a tone that the computer plays has to arrive in the meter and in the video
if subprocess.run(["sh", "-c", "pw-cli info 0"], capture_output=True).returncode == 0:
    tone = folder + "/tone.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=12", "-af", "volume=6", "-ac", "2", "-ar", "48000", tone], check=True)
    player = subprocess.Popen(["pw-play", tone])
    e.do("audio", what="computer", on=True, volume=1, device="default")
    loud, end = -96, time.monotonic() + 8
    while loud < -40 and time.monotonic() < end:
        loud = e.wait("levels", 5).get("computer", -96)
    e.do("record", path=folder + "/sound.mkv", mp4="", crf=23)
    e.wait("recording")
    time.sleep(3)
    e.do("stop")
    e.wait("saved", 30)
    player.terminate()
    e.do("audio", what="computer", on=False)
    o = subprocess.run(["ffmpeg", "-i", folder + "/sound.mkv", "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True).stderr
    mean = float(o.split("mean_volume:")[1].split()[0]) if "mean_volume:" in o else -99
    check("sound of the computer is measured and recorded", loud > -40 and mean > -40, f"meter {loud:.0f} dB, video {mean:.0f} dB")
else:
    print("     no sound server here, sound is not tested")

# Live, to a server on this computer; the first connection is cut off after some seconds
KEY = "nexkey-4711-abcd"


def server(port, name, **more):
    rtmp_server.serve(port, folder + "/" + name, KEY, **more)
    file = folder + "/" + name + "/log"
    return lambda: open(file).read() if os.path.exists(file) else ""


e.color("mark", 0xFF00FFFF, 0, 0, W, H)
log = server(19350, "live", drop_after=5)
e.do("live", server="http://127.0.0.1/live", key=KEY, bitrate=1500)
check("a wrong address is refused", e.wait("error", what="live", timeout=10) != {})
e.do("live", server="rtmp://127.0.0.1:19350/live", key=KEY, bitrate=1500)
check("it goes live", e.wait("live", 15, state="on") != {}, log())
e.do("record", path=folder + "/live.mkv", mp4=folder + "/live.mp4", crf=23)
check("a recording at the same time starts", e.wait("recording", 10) != {})
check("a lost connection is noticed", e.wait("live", 20, state="again") != {})
check("and comes back by itself", e.wait("live", 20, state="on") != {})
time.sleep(6)
e.do("live-stop")
end = e.wait("live", 15, state="ended")
time.sleep(1)
e.do("stop")
saved = e.wait("saved", 30)
check("sound and pictures come sorted by time", "BACKWARDS" not in log())
check("the end is said to the server", end.get("good") is True and "deleteStream" in log(), f"{end} {log()}")
for n in (1, 2):
    codecs, sizes, seconds = probe(f"{folder}/live/live-{n}.flv")
    check(f"part {n} of the live stream is good", sorted(codecs) == ["aac", "h264"] and sizes == [(W, H)] and seconds > 3 and near(pixel(f"{folder}/live/live-{n}.flv", 300, 180), (255, 255, 0)), f"{codecs} {sizes} {seconds:.1f} s")
codecs, sizes, seconds = probe(folder + "/live.mp4")
check("the video beside it is complete", saved.get("good") and codecs == ["h264", "aac"] and seconds > 10, f"{seconds:.1f} s")
e.do("live", server="rtmp://127.0.0.1:19350/live", key="wrong-key-777", bitrate=1500)
end = e.wait("live", 15, state="ended")
check("a wrong key ends the stream", end.get("good") is False, end)
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                "-keyout", folder + "/k.pem", "-out", folder + "/c.pem"], check=True, capture_output=True)
log = server(19343, "tls", tls=(folder + "/c.pem", folder + "/k.pem"))
e.do("live", server="rtmps://localhost:19343/live", key=KEY, bitrate=1500)
end = e.wait("live", 15, state="ended")
check("a certificate nobody vouches for is refused", end.get("good") is False and "connect" not in log(), f"{end} {log()}")
check("the keys are in no message", not any(k in line for line in [*e.errors, *e.seen] for k in (KEY, "wrong-key-777")))

# The window goes away in the middle of a recording and a live stream
log = server(19351, "gone")
e.do("live", server="rtmp://127.0.0.1:19351/live", key=KEY, bitrate=1500)
e.wait("live", 15, state="on")
e.do("record", path=folder + "/gone.mkv", mp4="", crf=23)
e.wait("recording")
time.sleep(3)
e.p.stdin.close()
code = e.p.wait(40)
codecs, _sizes, seconds = probe(folder + "/gone.mkv")
check("the live stream ends when the window goes away", "deleteStream" in log(), log())
check("the video is finished when the window goes away", code == 0 and codecs == ["h264", "aac"] and seconds > 1.5, f"exit {code}, {seconds:.1f} s")
leaks = [line for line in e.errors if "leak" in line.lower()]
check("nothing is left behind in memory", not leaks, "".join(leaks)[:200])

# The engine crashes: ffmpeg's helper is another process and completes the file
e = Engine()
e.start()
e.color("red", 0xFF0000FF, 0, 0, W, H)
e.do("record", path=folder + "/crash.mkv", mp4=folder + "/crash.mp4", crf=23)
e.wait("recording")
time.sleep(4)
e.p.kill()
time.sleep(3)
codecs, _sizes, seconds = probe(folder + "/crash.mkv")
check("the video survives a crash of the engine", codecs == ["h264", "aac"] and near(pixel(folder + "/crash.mkv", 100, 180), (255, 0, 0)), f"{seconds:.1f} s")
print("studio engine:", f"{bad} failed" if bad else "all tests passed")
sys.exit(bool(bad))
