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
check("length is right", abs(i["seconds"] - 6) < 1, i["seconds"])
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


def ctrl_r():
    for key, up in ((0x11, 0), (0x52, 0), (0x52, 2), (0x11, 2)):
        user.keybd_event(key, 0, up, 0)
        time.sleep(0.05)


shot("window")
ctrl_r()
time.sleep(4)
shot("recording")
record_button = user.GetDlgItem(w, 107)
user.SendMessageW(record_button, 0x00F5, 0, 0)  # BM_CLICK
time.sleep(4)
shot("saved")
new = sorted((set(folder.glob("*.mp4")) if folder.exists() else set()) - before)
check("Ctrl+R starts, the button stops, the video is in Videos", len(new) == 1 and not video.info(new[0])["errors"] and video.info(new[0])["seconds"] > 2, [str(n) for n in new])
ctrl_r()
time.sleep(3)
user.PostMessageW(w, 0x0010, 0, 0)  # WM_CLOSE while recording
try:
    app.wait(15)
except subprocess.TimeoutExpired:
    app.kill()
new = sorted(set(folder.glob("*.mp4")) - before) if folder.exists() else []
check("closing the program while it records saves the video", len(new) == 2 and video.info(new[-1])["seconds"] > 1 and not video.info(new[-1])["errors"], app.returncode)
print("all tests passed" if not video.fails else f"{video.fails} failed")
sys.exit(bool(video.fails))
