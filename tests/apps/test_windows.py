#!/usr/bin/env python3
"""Test NEX Studio on a real Windows: test_windows.py nex-studio.exe"""
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import video
from video import check

exe = str(Path(sys.argv[1]).resolve())
tmp = Path(tempfile.mkdtemp())
user = ctypes.windll.user32
user.SetProcessDPIAware()

# A window that changes its colour every second, over a loud tone if the computer has a sound card.
TARGET = r'''
import tkinter, winsound, sys, threading
w = tkinter.Tk(); w.title("NEX TEST TARGET"); w.geometry("640x400+60+60"); w.configure(bg="#ff0000")
colors = ["#ff0000", "#00ff00"]
def turn(i=0):
    w.configure(bg=colors[i % 2]); w.after(1000, turn, i + 1)
def tone():
    try:
        while True: winsound.PlaySound(sys.argv[1], winsound.SND_FILENAME)
    except RuntimeError: pass
threading.Thread(target=tone, daemon=True).start()
turn(); w.mainloop()
'''
subprocess.run([video.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=700:duration=10,volume=8dB", str(tmp / "tone.wav")], check=True)
subprocess.run([video.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=0x0000ff:size=200x200", "-frames:v", "1", str(tmp / "blue.png")], check=True)
(tmp / "target.py").write_text(TARGET)


def target():
    p = subprocess.Popen([sys.executable, str(tmp / "target.py"), str(tmp / "tone.wav")])
    for _ in range(40):
        if user.FindWindowW(None, "NEX TEST TARGET"):
            break
        time.sleep(0.25)
    time.sleep(2)
    return p


def record(name, seconds, *more):
    file = tmp / name
    code = subprocess.run([exe, "--record", str(file), str(seconds), *more], timeout=seconds + 60).returncode
    text = Path(str(file) + ".txt").read_text("utf-8-sig") if Path(str(file) + ".txt").exists() else ""
    return file, code, " ".join(text.split())


sound = "--no-sound-card" not in sys.argv
t = target()
file, code, text = record("screen.mp4", 6, "--text", "HALO NEX", "--picture", str(tmp / "blue.png"))
check("the screen is recorded", code == 0 and file.exists(), f"code {code} {text}")
i = video.info(file)
check("video is H.264 and complete", i["video"] == "h264" and not i["errors"], i)
check("size is that of the screen", (i["width"], i["height"]) == (user.GetSystemMetrics(0) & ~1, user.GetSystemMetrics(1) & ~1), f"{i['width']}x{i['height']}")
check("length is right", abs(i["seconds"] - 6) < 0.6, f"{i['seconds']} s, the encoder took {Path(str(file) + '.start').read_text()} ms to start")
check("enough pictures", i["frames"] > 6 * 8, i["frames"])
p = video.frame(file, 3)
video.show("screen", file)
check("the picture is there", video.share(p, (0, 0, 255), (0.85, 0, 1, 0.3)) > 0.1)
check("the text is there", video.share(p, (255, 255, 255), (0, 0.88, 0.35, 1)) > 0.01)
seen = [video.frame(file, s) for s in (1.0, 2.0, 3.0, 4.0)]
check("things that move, move in the video", {max(((255, 0, 0), (0, 255, 0)), key=lambda c: video.share(f, c)) for f in seen} == {(255, 0, 0), (0, 255, 0)})
if sound:
    check("computer sound is recorded", i["audio"] == "aac" and video.loudness(file) > -30, f"{i['audio']} {video.loudness(file)} dB {text}")
else:
    check("works without a sound card, and says so", i["audio"] is None and bool(text), text)

file, code, text = record("window.mp4", 4, "--window", "NEX TEST TARGET")
i = video.info(file)
p = video.frame(file, 2)
check("only the window is recorded", code == 0 and 600 < i["width"] < 700 and 380 < i["height"] < 480, f"code {code} {i} {text}")
check("the window is not black", video.share(p, (255, 0, 0)) + video.share(p, (0, 255, 0)) > 0.8)

run = subprocess.Popen([exe, "--record", str(tmp / "lost.mp4"), "20", "--window", "NEX TEST TARGET"])
time.sleep(4)
t.kill()
start = time.time()
run.wait(30)
i = video.info(tmp / "lost.mp4")
check("a window that is closed ends the recording, the video stays good", time.time() - start < 8 and i["seconds"] > 1 and not i["errors"], i)
file, code, text = record("no-picture.mp4", 1, "--picture", str(tmp / "missing.png"))
check("a missing picture is an error with a clear text", code == 1 and bool(text), text)

# Scenes: red and green window first, then the whole screen with a text, every two seconds.
t = target()
file, code, text = record("scenes.mp4", 8, "--window", "NEX TEST TARGET", "--next-scene", "--text", "DUA", "--size", "720", "--switch-every", "2")
i = video.info(file)
check("scenes: the video has the chosen size", code == 0 and (i["width"], i["height"]) == (1280, 720) and not i["errors"], f"code {code} {i} {text}")


def window_fills(at):
    f = video.frame(file, at)
    return video.share(f, (255, 0, 0), (0.3, 0.3, 0.7, 0.7)) + video.share(f, (0, 255, 0), (0.3, 0.3, 0.7, 0.7)) > 0.95


fills = [window_fills(s) for s in (1, 3, 5, 7)]
check("scenes switch while it records", fills == [True, False, True, False], fills)
file, code, text = record("fast.mp4", 5, "--window", "NEX TEST TARGET", "--fps", "60")
i = video.info(file)
check("60 pictures per second", code == 0 and i["frames"] > 5 * 45, i)
file, code, text = record("pause.mp4", 8, "--pause", "2", "4")
i = video.info(file)
check("a pause is cut out", code == 0 and abs(i["seconds"] - 4) < 1 and not i["errors"], i)
if sound:
    file, code, text = record("quiet.mp4", 4, "--volume", "0")
    check("volume 0 is silent", video.info(file)["audio"] == "aac" and video.loudness(file) < -60, video.loudness(file))
    file, code, text = record("half.mp4", 4, "--volume", "20")
    check("volume 20 is quieter, not silent", -40 < video.loudness(file) < -18, video.loudness(file))
file, code, text = record("shot.mp4", 3, "--shot", str(tmp / "shot.png"))
p = video.frame(tmp / "shot.png", 0)
check("a screenshot is saved while it records", code == 0 and (tmp / "shot.png").exists() and p[0] == user.GetSystemMetrics(0) & ~1, p[:2])
file, code, text = record("camera.mp4", 4, "--camera")
check("without a webcam the recording goes on, and says so", code == 0 and "no camera" in text and video.info(file)["seconds"] > 3, text)

# The window, used with the mouse and the keyboard.
folder = Path(os.environ["USERPROFILE"]) / "Videos" / "NEX Studio"
before = set(folder.glob("*.mp4")) if folder.exists() else set()
app = subprocess.Popen([exe])
time.sleep(4)
w = user.FindWindowW("NexStudio", "NEX Studio")
check("the program opens", bool(w) and app.poll() is None)
user.SetForegroundWindow(w)
time.sleep(1)


def shot(label):
    subprocess.run([video.FFMPEG, "-v", "error", "-y", "-f", "gdigrab", "-framerate", "5", "-i", "title=NEX Studio", "-frames:v", "1", str(tmp / "ui.png")])
    video.show(label, tmp / "ui.png")


def press(*keys):
    for key, up in [(k, 0) for k in keys] + [(k, 2) for k in reversed(keys)]:
        user.keybd_event(key, 0, up, 0)
        time.sleep(0.05)


def ctrl_r():
    press(0x11, 0x52)


def click(control):
    user.SendMessageW(user.GetDlgItem(w, control), 0x00F5, 0, 0)  # BM_CLICK
    time.sleep(0.5)


def scenes():
    return user.SendMessageW(user.GetDlgItem(w, 109), 0x018B, 0, 0), user.SendMessageW(user.GetDlgItem(w, 109), 0x0188, 0, 0)  # count, chosen


shot("window")
click(110)
user.SendMessageW(user.GetDlgItem(w, 102), 0x000C, 0, ctypes.c_wchar_p("Adegan dua é"))  # WM_SETTEXT
user.SendMessageW(w, 0x0111, 102 | 0x0300 << 16, 0)  # what the field sends when somebody types
check("a scene can be added", scenes() == (2, 1), scenes())
user.SetForegroundWindow(user.FindWindowW(None, "NEX TEST TARGET"))
time.sleep(0.5)
press(0x11, 0x10, 0x31)
time.sleep(0.5)
check("Ctrl+Shift+1 switches the scene from another program", scenes() == (2, 0), scenes())
press(0x11, 0x10, 0x32)
press(0x11, 0x10, 0x77)
time.sleep(1.5)
check("Ctrl+Shift+F8 takes a screenshot", len(list(folder.glob("*.png"))) == 1, list(folder.glob("*.png")) if folder.exists() else "")
user.SetForegroundWindow(w)
time.sleep(0.5)
ctrl_r()
time.sleep(4)
shot("recording")
click(118)
time.sleep(3)
shot("paused")
click(118)
click(107)
time.sleep(4)
shot("saved")
new = sorted((set(folder.glob("*.mp4")) if folder.exists() else set()) - before)
check("Ctrl+R starts, the button stops, the video is in Videos", len(new) == 1 and not video.info(new[0])["errors"] and 2 < video.info(new[0])["seconds"] < 6.5, [str(n) for n in new])
ctrl_r()
time.sleep(3)
user.PostMessageW(w, 0x0010, 0, 0)  # WM_CLOSE while recording
try:
    app.wait(15)
except subprocess.TimeoutExpired:
    app.kill()
new = sorted(set(folder.glob("*.mp4")) - before) if folder.exists() else []
check("closing the program while it records saves the video", len(new) == 2 and video.info(new[-1])["seconds"] > 1 and not video.info(new[-1])["errors"], app.returncode)
app = subprocess.Popen([exe])
time.sleep(4)
w = user.FindWindowW("NexStudio", "NEX Studio")
buffer = ctypes.create_unicode_buffer(100)
user.SendMessageW(user.GetDlgItem(w, 109), 0x0186, 1, 0)  # LB_SETCURSEL
user.SendMessageW(w, 0x0111, 109 | 1 << 16, 0)
time.sleep(0.5)
user.SendMessageW(user.GetDlgItem(w, 102), 0x000D, 100, buffer)  # WM_GETTEXT
check("scenes are still there after a new start", scenes() == (2, 1) and buffer.value == "Adegan dua é", f"{scenes()} {buffer.value!r}")
user.PostMessageW(w, 0x0010, 0, 0)
try:
    app.wait(15)
except subprocess.TimeoutExpired:
    app.kill()
t.kill()
print("all tests passed" if not video.fails else f"{video.fails} failed")
sys.exit(bool(video.fails))
