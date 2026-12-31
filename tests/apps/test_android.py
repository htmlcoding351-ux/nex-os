#!/usr/bin/env python3
"""Test NEX Studio on an Android phone or emulator that adb can reach: test_android.py nex-studio.apk"""
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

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
    sh("uiautomator dump /sdcard/ui.xml")
    t = adb("exec-out", "cat", "/sdcard/ui.xml")
    out = []
    try:
        for n in ET.fromstring(t[t.index("<?xml"):]).iter("node"):
            b = [int(v) for v in re.findall(r"\d+", n.get("bounds", ""))]
            if len(b) == 4:
                out.append((n.get("text") or n.get("content-desc") or "", n.get("class", ""), (b[0] + b[2]) // 2, (b[1] + b[3]) // 2))
    except (ValueError, ET.ParseError):
        pass
    return out


def tap(pattern, timeout=20):
    """Tap the first thing whose text matches; says whether it was there."""
    end = time.time() + timeout
    while time.time() < end:
        for text, _, x, y in screen():
            if re.fullmatch(pattern, text, re.I | re.S):
                sh(f"input tap {x} {y}")
                time.sleep(1.5)
                return True
        time.sleep(1)
    print("     not found:", pattern, "on the screen:", [t for t, *_ in screen() if t], flush=True)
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
check("the app cannot use the internet", "android.permission.INTERNET" not in wants)
sh("input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard; settings put system screen_off_timeout 1800000")
sh(f"am start -W -n {APP}/.MainActivity")
time.sleep(3)
shot("start")

check("Record can be tapped", tap("Record"))
if api >= 33:
    check("the notification permission is asked for", tap("Allow"))
time.sleep(1)
tap("Cancel", 10)
check("nothing is recorded without permission", "Not recording: you did not allow it." in [t for t, *_ in screen()] and not videos())

tap("Record")
shot("question")
check("the question of Android is answered", allow_screen())
time.sleep(2)
sh(f"am start -W -n {APP}/.MainActivity")
time.sleep(2)
check("it records", any(t.startswith("Recording 00:") for t, *_ in screen()), [t for t, *_ in screen() if t])
shot("recording")
check("a notification stays visible", APP in sh("dumpsys notification --noredact | grep 'pkg='"))
# Something that moves, in another app.
sh("input keyevent KEYCODE_HOME")
sh("am start -a android.settings.SETTINGS")
for _ in range(4):
    sh("input swipe 300 900 300 300 300; input swipe 300 300 300 900 300")
sh(f"am start -W -n {APP}/.MainActivity")
tap("Stop")
time.sleep(3)
shot("saved")
check("the video is saved in Movies/NEX Studio", len(videos()) == 1, videos())
f = last_video()
i = video.info(f)
check("the video is good", i["video"] == "h264" and i["seconds"] > 5 and i["frames"] > 20 and not i["errors"] and i["audio"] is None, i)
w, h = (int(v) for v in re.findall(r"(\d+)x(\d+)", sh("wm size"))[-1])
check("the picture is not squeezed", abs(i["width"] / max(1, i["height"]) - w / h) < 0.02, f"{i['width']}x{i['height']} of {w}x{h}")
frames = [video.frame(f, s)[2] for s in (1, i["seconds"] / 2)]
check("the picture is not empty and changes", all(len(set(p[::997])) > 5 for p in frames) and frames[0] != frames[1])
video.show("video", f)

# With the microphone; stopped with the button in the notification, which a user reaches from any app.
tap("Record my voice.*")
tap("Record")
check("the microphone is asked for", tap("While using the app|Only this time"))
allow_screen()
time.sleep(4)
sh(f"am startservice -n {APP}/.Recorder -a stop")  # not exported, so this must not work
time.sleep(1)
sh("cmd statusbar expand-notifications")
time.sleep(2)
shot("notification")
if not tap("Stop", 10):  # a folded notification hides its button
    for text, _, x, y in screen():
        if text == "NEX Studio":
            sh(f"input swipe {x} {y} {x} {y + 400} 300")
    tap("Stop", 10)
sh("cmd statusbar collapse")
time.sleep(3)
check("the notification stops the recording", len(videos()) == 2, videos())
i = video.info(last_video())
check("the voice is in the video", i["audio"] == "aac" and i["seconds"] > 3 and not i["errors"], i)

crash = sh("logcat -d -b crash")
check("the app never crashed", APP not in crash, crash[-600:] if APP in crash else "")
print(sh("logcat -d -s NexStudio")[-1500:])
print("all tests passed" if not video.fails else f"{video.fails} failed")
sys.exit(bool(video.fails))
