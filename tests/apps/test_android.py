#!/usr/bin/env python3
"""Test NEX Studio on an Android phone or emulator that adb can reach: test_android.py nex-studio.apk"""
import json
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import rtmp_server
import video
from video import check

tmp = Path(tempfile.mkdtemp())
APP = "os.nex.studio"


def adb(*a, timeout=120):
    return subprocess.run(["adb", *a], capture_output=True, text=True, errors="replace", timeout=timeout).stdout


def sh(cmd):
    return adb("shell", cmd)


def screen():
    """All things on the screen with a text: (text, class, middle x, middle y)."""
    t = ""
    for _ in range(4):  # it gives up while something moves on the screen, and must not show an old state then
        sh("rm -f /sdcard/ui.xml; uiautomator dump /sdcard/ui.xml")
        t = adb("exec-out", "cat", "/sdcard/ui.xml")
        if "<hierarchy" in t:
            break
    out = []
    try:
        for n in ET.fromstring(t[t.index("<?xml"):]).iter("node"):
            b = [int(v) for v in re.findall(r"\d+", n.get("bounds", ""))]
            if len(b) == 4:
                out.append((n.get("text") or n.get("content-desc") or "", n.get("class", ""), (b[0] + b[2]) // 2, (b[1] + b[3]) // 2))
    except (ValueError, ET.ParseError):
        pass
    return out


known = {}  # where a button was when it was last seen


def tap_known(text):
    """For the page of the app while it records: the time changes every second, and then Android gives no list of the texts."""
    sh("input tap {} {}".format(*known[text]))
    time.sleep(1.5)


def tap(pattern, timeout=20):
    """Tap the first thing whose text matches; says whether it was there."""
    end = time.time() + timeout
    while time.time() < end:
        for text, _, x, y in screen():
            if re.fullmatch(pattern, text, re.I | re.S):
                known[text] = x, y
                sh(f"input tap {x} {y}")
                time.sleep(1.5)
                return True
        time.sleep(1)
    print("     not found:", pattern, "on the screen:", [t for t, *_ in screen() if t], flush=True)
    return False


def texts():
    return [t for t, *_ in screen() if t]


def front():
    sh(f"am start -W -n {APP}/.MainActivity")
    time.sleep(1.5)


def find_and_tap(pattern):
    """Tap something that may be further down on the page."""
    size = [int(v) for v in re.findall(r"(\d+)x(\d+)", sh("wm size"))[-1]]
    for _ in range(8):
        for text, _c, x, y in screen():
            if re.fullmatch(pattern, text, re.I | re.S) and y < size[1] * 0.92:
                sh(f"input tap {x} {y}")
                time.sleep(1)
                return True
        sh(f"input swipe {size[0] // 2} {size[1] * 2 // 3} {size[0] // 2} {size[1] // 3} 400")
        time.sleep(1)
    return False


def shot(label):
    data = subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True).stdout
    (tmp / "s.png").write_bytes(data)
    video.show(label, tmp / "s.png")


def allow_screen():
    """The question of Android itself. Android 14 offers a single app first."""
    time.sleep(2)
    if any(re.search("single app|one app", t, re.I) for t, *_ in screen()):
        tap(".*(single app|one app).*")
        tap("(share |record )?entire screen")
    return tap("start now|start|share screen|start recording|next")


def videos():
    return sorted(line for line in sh("ls '/sdcard/Movies/NEX Studio' 2>/dev/null").splitlines() if line.endswith(".mp4"))


def last_video():
    out = tmp / "v.mp4"
    adb("pull", "/sdcard/Movies/NEX Studio/" + videos()[-1], str(out))
    return out


api = int(sh("getprop ro.build.version.sdk"))
print("Android API", api)
print(adb("uninstall", APP), adb("install", sys.argv[1]))
wants = sh(f"dumpsys package {APP}")
check("the app is installed", APP in sh("pm list packages"))
sh("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard; settings put system screen_off_timeout 1800000")
tone = tmp / "tone.apk"
subprocess.run([str(Path(__file__).parent / "tone" / "build.sh"), str(tone)], check=True)
adb("install", str(tone))
sh(f"am start -W -n {APP}/.MainActivity")
time.sleep(3)
shot("start")

check("Record can be tapped", tap("Record"))
# Which question comes first differs between the versions of Android.
asked = [tap("While using the app|Only this time|Allow", 15)]
if api >= 33:
    asked.append(tap("While using the app|Only this time|Allow", 15))
check("Android asks for the permissions", all(asked), asked)
time.sleep(1)
tap("Cancel", 15)
time.sleep(1)
check("nothing is recorded without permission", "Not recording: you did not allow it." in texts() and not videos(), texts())


def record():
    front()
    return tap("Record") and allow_screen()


tap("Record")
shot("question")
check("the question of Android is answered", allow_screen())
time.sleep(2)
front()
check("it records", APP + "/.Recorder" in sh(f"dumpsys activity services {APP}"))
shot("recording")
check("a notification stays visible", APP in sh("dumpsys notification --noredact | grep 'pkg='"))
# Something that moves, in another app.
sh("input keyevent KEYCODE_HOME")
sh("am start -a android.settings.SETTINGS")
for _ in range(4):
    sh("input swipe 300 900 300 300 300; input swipe 300 300 300 900 300")
sh("am start -W -n os.nex.tone/.Tone")  # stands for a game with sound
time.sleep(5)
sh("am force-stop os.nex.tone")
front()
tap_known("Record")  # the same button stops
time.sleep(3)
shot("saved")
check("the video is saved in Movies/NEX Studio", len(videos()) == 1, videos())
f = last_video()
i = video.info(f)
print(sh("logcat -d | grep -E 'NexStudio|MPEG4Writer|MediaMuxer|MediaAdapter' | tail -40"))
check("the video is good and has sound", i["video"] == "h264" and i["seconds"] > 5 and i["frames"] > 20 and not i["errors"] and i["audio"] == "aac", i)
check("the sound of the game is in the video", video.loudness(f) > -25, f"{video.loudness(f)} dB")
w, h = (int(v) for v in re.findall(r"(\d+)x(\d+)", sh("wm size"))[-1])
check("the picture is not squeezed", abs(i["width"] / max(1, i["height"]) - w / h) < 0.02, f"{i['width']}x{i['height']} of {w}x{h}")
frames = [video.frame(f, s)[2] for s in (1, i["seconds"] / 2)]
check("the picture is not empty and changes", all(len(set(p[::997])) > 5 for p in frames) and frames[0] != frames[1])
video.show("video", f)

# Everything at once: microphone, camera, text; paused and stopped from the notification, which a user reaches from any app.
sh(f"appops set {APP} SYSTEM_ALERT_WINDOW allow")
sh(f"pm grant {APP} android.permission.CAMERA")
sh(f"am force-stop {APP}")
front()
for box in (".*my voice.*", ".*show my face.*"):
    check(f"{box.strip('.*')} can be chosen", find_and_tap(box))
find_and_tap("Text on the screen.*")
sh("input text HALO")
sh("input keyevent KEYCODE_BACK")
find_and_tap("720p")
for _ in range(4):
    sh(f"input swipe {w // 2} {h // 3} {w // 2} {h * 4 // 5} 200")
time.sleep(1)
check("a recording with everything starts", record())
sh("input keyevent KEYCODE_HOME")
time.sleep(4)
shot("camera-and-text")
on_top = sh("dumpsys window windows | grep -c 'Window{.*" + APP + "'").strip()
print("     cameras:", sh("dumpsys media.camera | grep -i 'number of camera'").strip(), "windows on top:", on_top)


def notification(button, word):
    """Taps a button of the notification, and looks in the log whether the program got it."""
    def count():
        return sh("logcat -d -s NexStudio").count("NexStudio: " + word)
    before = count()
    for attempt in range(1, 4):
        sh("cmd statusbar expand-notifications")
        old, now = None, screen()
        for _ in range(6):  # until nothing moves
            if now and now == old:
                break
            time.sleep(1)
            old, now = now, screen()
        if not any(re.fullmatch(button, x[0], re.I) for x in now):  # a folded notification hides its buttons
            for text, _, x, y in now:
                if text == "NEX Studio":
                    sh(f"input swipe {x} {y} {x} {y + 400} 300")
                    time.sleep(2)
        found = tap(button, 10)
        shot(f"notification-{word}-{attempt}")
        sh("cmd statusbar collapse")
        time.sleep(1)
        if count() > before:
            return True
        print(f"NOTE try {attempt}: {button} was {'tapped, but the program did not get it' if found else 'not there'}")
    return False


check("pause in the notification", notification("Pause", "paused"))
time.sleep(12)
front()
check("the app shows the pause", any(t.startswith("Paused 00:") for t in texts()), texts())
check("it goes on", tap("Continue") and "continued" in sh("logcat -d -s NexStudio"))
sh("input keyevent KEYCODE_HOME")
time.sleep(3)
check("stop in the notification", notification("Stop", "stopped"))
time.sleep(3)
front()
print("     says:", [t for t in texts() if "Saved" in t or "failed" in t])
check("a second video is saved", len(videos()) == 2, videos())
f = last_video()
i = video.info(f)
at = {}  # what the program did, and when; the last recording wins
for t, what in re.findall(r"(\d+:\d+:\d+\.\d+) .*NexStudio: (recording|paused|continued|stopped)", sh("logcat -d -s NexStudio")):
    a, b, c = t.split(":")
    at[what] = int(a) * 3600 + int(b) * 60 + float(c)
wanted = at.get("paused", 0) - at.get("recording", 0) + at.get("stopped", 0) - at.get("continued", 0)
check("the pause is cut out", i["audio"] == "aac" and not i["errors"] and len(at) == 4 and abs(i["seconds"] - wanted) < 1.5, f"{wanted:.1f} s without the pause of {at.get('continued', 0) - at.get('paused', 0):.1f} s, {i}")
check("720p is respected", min(i["width"], i["height"]) in range(700, 721), i)
video.show("everything", f)
check("the videos are listed in the app", find_and_tap("NEX 20.*"))
shot("menu")
check("a video can be deleted, after a question", tap("Delete") and tap("Delete") and (time.sleep(2) or len(videos()) == 1), videos())

# Live, to a server on this computer; the first connection is cut off after some seconds.
KEY = "nexkey-4711-abcd"
live = tmp / "live"
rtmp_server.serve(19350, live, KEY, drop_after=10)
for name in ("cert", "fake"):
    (tmp / name).mkdir()
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=10.0.2.2", "-addext", "subjectAltName=IP:10.0.2.2",
                "-keyout", str(tmp / "cert/k"), "-out", str(tmp / "cert/c")], check=True, capture_output=True)
rtmp_server.serve(19343, tmp / "fake", KEY, tls=(str(tmp / "cert/c"), str(tmp / "cert/k")))


def log(folder=live):
    return (folder / "log").read_text() if (folder / "log").exists() else ""


def top():
    for _ in range(5):
        sh(f"input swipe {w // 2} {h // 3} {w // 2} {h * 4 // 5} 200")
    time.sleep(1)


def fill(field, text):
    """Tap a field, empty it and type."""
    ok = find_and_tap(field)
    sh("input keyevent KEYCODE_MOVE_END; input keyevent " + " ".join(["KEYCODE_DEL"] * 45))
    sh(f"input text '{text}'")
    sh("input keyevent KEYCODE_BACK")
    time.sleep(1)
    return ok


def says(pattern, seconds):
    """Waits for a text of the app; while it is live the text changes too often to be read."""
    end = time.time() + seconds
    while time.time() < end:
        for t in texts():
            if re.search(pattern, t):
                return t
        time.sleep(1)
    return ""


sh(f"am force-stop {APP}")
front()
check("without a key it does not go live", tap("Go live") and says("Enter the stream key first", 8))
check("an own server can be chosen", find_and_tap("Own server") and fill("Address: .*", "rtmp://10.0.2.2:19350/live") and fill("Stream key", KEY))
top()
check("it asks before it goes live", tap("Go live") and says("Go live on rtmp://10.0.2.2:19350/live now", 8))
shot("live-question")
check("it warns when the address is not encrypted", bool(says("not encrypted", 5)))
check("nothing was sent before the answer", log() == "", log())
before = videos()
check("after yes Android asks for the screen", tap("Go live") and allow_screen())
sh("am start -W -n os.nex.tone/.Tone")
for _ in range(4):
    sh("input swipe 300 900 300 300 300")
    time.sleep(1)
shot("live-other-app")
end = time.time() + 60
while time.time() < end and "publish 2" not in log():
    time.sleep(1)
time.sleep(12)
sh("am force-stop os.nex.tone")
front()
top()
shot("live")
tap_known("Record")
time.sleep(5)
shot("live-ended")
print(log())
check("the live stream comes back after the connection was cut off", "cut off 1" in log() and "publish 2" in log())
for n in (1, 2):
    if (live / f"live-{n}.flv").exists():
        i = video.info(live / f"live-{n}.flv")
        check(f"part {n} of the live stream is good", i["video"] == "h264" and i["audio"] == "aac" and i["frames"] > 20 and i["width"] == 720, i)
        video.show(f"live-{n}", live / f"live-{n}.flv")
if (live / "live-1.flv").exists():
    check("the sound of the game is in the live stream", max(video.loudness(live / f"live-{n}.flv") for n in (1, 2) if (live / f"live-{n}.flv").exists()) > -25)
check("sound and pictures come sorted by time", "BACKWARDS" not in log())
check("the end is said to the server and to the user", "deleteStream" in log() and says("The live stream has ended", 5), texts())
check("the live stream is also saved as a video", len(videos()) == len(before) + 1 and video.info(last_video())["seconds"] > 20 and not video.info(last_video())["errors"], video.info(last_video()))
adb("root")
adb("wait-for-device")
time.sleep(3)
files = sh(f"cat /data/data/{APP}/shared_prefs/*.xml")
check("the key is stored, but only encrypted", 'name="own"' in files and KEY not in files, files[:300])
find_and_tap("Key saved. Type here to replace it")
sh("input text wrong-key-777")
sh("input keyevent KEYCODE_BACK")
top()
check("a wrong key ends with the reason, without showing it", tap("Go live") and tap("Go live") and allow_screen() and "***" in (t := says("The live stream ended", 25)) and "777" not in t, texts())
shot("wrong-key")
check("a forged certificate is refused", fill("rtmp://10.0.2.2:19350/live", "rtmps://10.0.2.2:19343/live") and (top() or True) and tap("Go live") and tap("Go live") and allow_screen()
      and "TLS" in says("The live stream ended", 25) and "connect" not in log(tmp / "fake"), f"{texts()} {log(tmp / 'fake')}")
everything = sh("logcat -d")
check("the keys are not in the log of Android", KEY not in everything and "wrong-key-777" not in everything)

# The addresses in the program: do they exist, with a good certificate? Nothing is streamed there.
source = (Path(__file__).parents[2] / "apps/studio-android/src/os/nex/studio/Recorder.java").read_text()
try:
    with urllib.request.urlopen("https://ingest.twitch.tv/ingests", timeout=20) as r:
        listed = json.load(r)["ingests"]
    print("Twitch:", [i.get("url_template_secure") for i in listed][:4])
    official = " ".join(str(i.get("url_template_secure")) for i in listed)
except (OSError, ValueError, KeyError) as e:
    official = f"no list: {e}"
for address in re.findall(r'"(rtmps://[^"]+)"', source):
    host, port = re.match(r"rtmps://([^:/]+):(\d+)", address).groups()
    try:
        with ssl.create_default_context().wrap_socket(socket.create_connection((host, int(port)), 15), server_hostname=host) as c:
            c.sendall(b"\3" + bytes(1536))
            answer = c.recv(1)
        check(f"{host} speaks RTMPS", answer == b"\3", answer)
    except OSError as e:
        check(f"{host} speaks RTMPS", False, e)
twitch = [x for x in re.findall(r"rtmps://([^:/\"]+)", source) if "youtube" not in x]
check("the address of Twitch is in the list of Twitch", twitch and twitch[0] in official, official[:300])

crash = sh("logcat -d -b crash")
check("the app never crashed", APP not in crash, crash[-600:] if APP in crash else "")
print(sh("logcat -d -s NexStudio")[-1500:])
print("all tests passed" if not video.fails else f"{video.fails} failed")
sys.exit(bool(video.fails))
