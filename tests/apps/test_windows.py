#!/usr/bin/env python3
"""Test NEX Studio on a real Windows: test_windows.py nex-studio.exe"""
import ctypes
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import rtmp_server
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


def made(text):
    """How many pictures were really made: ffmpeg counts a picture twice where one is missing."""
    return int(re.search(r"made (\d+)", text)[1])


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
    check("works without a sound card, and says so", i["audio"] is None and "No computer sound" in text, text)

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
check("a missing picture is an error with a clear text", code == 1 and "picture cannot be opened" in text, text)

# The microphone: the virtual sound card sends back what is played. First loud, then as quiet as a built-in microphone.
def allow_microphone(yes):
    """The switch "Allow desktop apps to access your microphone" of this user."""
    import winreg
    for part in ("", r"\NonPackaged"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone" + part) as k:
            winreg.SetValueEx(k, "Value", 0, winreg.REG_SZ, "Allow" if yes else "Deny")


if sound:
    allow_microphone(True)
    subprocess.run([video.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=700:duration=20,volume=-26dB", str(tmp / "quiet.wav")], check=True)  # the sine itself has -18 dB
    for name, low, high in (("tone", -25, 0), ("quiet", -36, -20)):
        player = subprocess.Popen([sys.executable, "-c", "import sys, winsound\nwhile True: winsound.PlaySound(sys.argv[1], winsound.SND_FILENAME)", str(tmp / f"{name}.wav")])
        time.sleep(2)
        file, code, text = record(f"mic-{name}.mp4", 6, "--no-computer", "--microphone")
        clear = video.loudness(file)
        check(f"the microphone is recorded ({name})", code == 0 and low < clear <= high and "icrophone" not in text, f"{clear} dB {text}")
        file, code, text = record(f"mic-{name}-own.mp4", 4, "--no-computer", "--microphone", "--own-format")
        check(f"also in the format of the device ({name})", code == 0 and low < video.loudness(file) <= high, f"{video.loudness(file)} dB {text}")
        file, code, text = record(f"mic-{name}-raw.mp4", 4, "--no-computer", "--microphone", "--raw-voice")
        check(f"without changes ({name})", code == 0 and (video.loudness(file) < clear - 6 if name == "quiet" else video.loudness(file) > low), f"{video.loudness(file)} dB, clear {clear} dB")
        player.kill()
    allow_microphone(False)
    time.sleep(1)
    file, code, text = record("mic-blocked.mp4", 3, "--microphone")
    check("a microphone that Windows blocks is named, the video is made", code == 0 and "Windows blocks the microphone" in text and video.info(file)["seconds"] > 2, text)
    allow_microphone(True)
else:
    file, code, text = record("mic-none.mp4", 3, "--microphone")
    check("without a microphone the recording goes on, and says so", code == 0 and "no microphone that is turned on" in text and video.info(file)["seconds"] > 2, text)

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
file, code, text = record("stage.mp4", 6, "--stage", "--add-window", "NEX TEST TARGET", "0.3", "0.1", "0.4", "--text", "HALO NEX", "--text-at", "0.1", "0.72", "0.2",
                          "--picture", str(tmp / "blue.png"), "--picture-at", "0.02", "0.1", "0.2")
p = video.frame(file, 4)
video.show("stage", file)
check("virtual screen: the window is where it was put", code == 0 and video.share(p, (255, 0, 0), (0.35, 0.25, 0.65, 0.5)) + video.share(p, (0, 255, 0), (0.35, 0.25, 0.65, 0.5)) > 0.95, text)
q = video.frame(file, 0)
check("virtual screen: the window is there from the first picture", video.share(q, (255, 0, 0), (0.35, 0.25, 0.65, 0.5)) + video.share(q, (0, 255, 0), (0.35, 0.25, 0.65, 0.5)) > 0.95)
check("virtual screen: nothing else of the computer can be seen", video.share(p, (5, 8, 22), (0.75, 0, 1, 0.7), 12) > 0.995 and video.share(p, (5, 8, 22), (0, 0, 1, 0.08), 12) > 0.995,
      [video.share(p, (5, 8, 22), (0.75, 0, 1, 0.7), 12), video.share(p, (5, 8, 22), (0, 0, 1, 0.08), 12)])
check("the picture has the chosen place and size", video.share(p, (0, 0, 255), (0.03, 0.12, 0.21, 0.42)) > 0.95)
check("the text has the chosen place and size", video.share(p, (255, 255, 255), (0.1, 0.72, 0.6, 1)) > 0.08, video.share(p, (255, 255, 255), (0.1, 0.72, 0.6, 1)))
check("virtual screen: 30 pictures per second", made(text) > 6 * 25, text)
file, code, text = record("fast.mp4", 5, "--fps", "60")  # of a screen; a window alone is slower
i = video.info(file)
check("60 pictures per second", code == 0 and made(text) > 5 * 45, f"{i} {text}")
file, code, text = record("scaled.mp4", 5, "--size", "1080")
check("30 pictures per second when the size is changed", code == 0 and made(text) > 5 * 25, text)
video.show("scaled", file)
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

# Live, to a server on this computer; the first connection is cut off after some seconds.
KEY = "nexkey-4711-abcd"
os.environ["NEX_STREAM_KEY"] = KEY


def server(port, name, **more):
    folder = tmp / name
    rtmp_server.serve(port, folder, KEY, **more)
    return lambda: (folder / "log").read_text() if (folder / "log").exists() else ""


log = server(19350, "live", drop_after=6)
file, code, text = record("live.mp4", 16, "--live", "rtmp://127.0.0.1:19350/live", "--size", "1080")
print(text, log(), sep="\n")
check("the live stream comes back after the connection was cut off", code == 0 and "cut off 1" in log() and "publish 2" in log() and "deleteStream" in log(), f"code {code}")
for n in (1, 2):
    part = tmp / "live" / f"live-{n}.flv"
    i = video.info(part)
    check(f"part {n} of the live stream is good", i["video"] == "h264" and i["audio"] == "aac" and (i["width"], i["height"]) == (1920, 1080) and i["frames"] > i["seconds"] * 25 and not (n == 2 and i["errors"]), f"{i} {text}")
check("sound and pictures come sorted by time", "BACKWARDS" not in log())
p = video.frame(part, 3)
video.show("live-2", part)
check("the colours of the live stream are right", video.share(p, (255, 0, 0)) + video.share(p, (0, 255, 0)) > 0.05)
if sound:
    check("computer sound is in the live stream", video.loudness(part) > -30, video.loudness(part))
i = video.info(file)
check("the live stream is also saved as a video", abs(i["seconds"] - 16) < 1 and i["audio"] == "aac" and not i["errors"], i)
log = server(19351, "fast")
file, code, text = record("not-saved.mp4", 6, "--live", "rtmp://127.0.0.1:19351/live", "--no-file", "--size", "720", "--fps", "60")
i = video.info(tmp / "fast/live-1.flv")
check("only live, 60 pictures per second, no file", code == 0 and not file.exists() and i["frames"] > 5 * 40 and i["height"] == 720 and not i["errors"], f"{i} {text}")
os.environ["NEX_STREAM_KEY"] = "wrong-key-777"
start = time.time()
file, code, text = record("wrong.mp4", 20, "--live", "rtmp://127.0.0.1:19351/live", "--no-file")
check("a wrong key ends the stream with the reason, without showing it", time.time() - start < 12 and "live 3" in text and "***" in text and "777" not in text, text)
os.environ["NEX_STREAM_KEY"] = KEY
subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "//CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                "-keyout", str(tmp / "k.pem"), "-out", str(tmp / "c.pem")], check=True, capture_output=True)
log = server(19343, "tls", tls=(str(tmp / "c.pem"), str(tmp / "k.pem")))
file, code, text = record("forged.mp4", 20, "--live", "rtmps://localhost:19343/live", "--no-file")
check("a certificate nobody vouches for is refused", "live 3 TLS" in text and "connect" not in log(), f"{text} {log()}")
# Only on the throwaway computers of the CI: trust this certificate for the next two runs.
if os.environ.get("CI") and subprocess.run(["certutil", "-f", "-addstore", "Root", str(tmp / "c.pem")], capture_output=True).returncode == 0:
    file, code, text = record("tls.mp4", 6, "--live", "rtmps://localhost:19343/live", "--no-file")
    parts = sorted((tmp / "tls").glob("live-*.flv"))
    i = video.info(parts[-1]) if parts else {}
    check("RTMPS works", code == 0 and "live 1" in text and i.get("frames", 0) > 30 and not i["errors"], f"{text} {i}")
    file, code, text = record("name.mp4", 20, "--live", "rtmps://127.0.0.1:19343/live", "--no-file")
    check("the certificate of another server is refused", "live 3 TLS" in text, text)
    subprocess.run(["certutil", "-delstore", "Root", "localhost"], capture_output=True)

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


def texts():
    found = []

    def one(c, _):
        b = ctypes.create_unicode_buffer(300)
        user.GetWindowTextW(c, b, 300)
        found.append(b.value)
        return True
    user.EnumChildWindows(w, ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(one), 0)
    return " | ".join(found)


def green():
    """How much of the meter of the microphone is green (0 to 1)."""
    dc = user.GetDC(w)
    y = (372 + 4) * user.GetDpiForSystem() // 96
    n = sum(ctypes.windll.gdi32.GetPixel(dc, x * user.GetDpiForSystem() // 96, y) >> 8 & 255 > 150 for x in range(518, 854, 4))
    user.ReleaseDC(w, dc)
    return n / 84


if sound:
    check("the meter of the microphone is still while it is off", green() == 0, green())
    click(106)
    time.sleep(3)
    shot("microphone")
    check("the meter moves before anything is recorded", green() > 0.3, green())
    check("the window names the microphone", "Say something" in texts(), texts())
    check("microphones can be chosen", user.SendMessageW(user.GetDlgItem(w, 122), 0x0146, 0, 0) >= 2, user.SendMessageW(user.GetDlgItem(w, 122), 0x0146, 0, 0))  # CB_GETCOUNT
    click(106)
    time.sleep(1)
    check("it is off again", green() == 0, green())
click(110)
box = user.GetDlgItem(w, 100)
user.SendMessageW(box, 0x014B, 0, 0)  # CB_RESETCONTENT: an old list
user.SendMessageW(box, 0x014F, 1, 0)  # CB_SHOWDROPDOWN
names = []
for i in range(user.SendMessageW(box, 0x0146, 0, 0)):
    entry = ctypes.create_unicode_buffer(400)
    user.SendMessageW(box, 0x0148, i, entry)  # CB_GETLBTEXT
    names.append(entry.value)
user.SendMessageW(box, 0x014F, 0, 0)
check("opening the list finds the windows, with the name of their program", any(re.match(r".+: NEX TEST TARGET", n) for n in names) and not any(n.endswith("NEX Studio") for n in names), names)
user.SendMessageW(user.GetDlgItem(w, 102), 0x000C, 0, ctypes.c_wchar_p("Adegan dua é"))  # WM_SETTEXT
user.SendMessageW(w, 0x0111, 102 | 0x0300 << 16, 0)  # what the field sends when somebody types
check("a scene can be added", scenes() == (2, 1), scenes())


def mouse(*points):
    """Drags in the preview, points as parts of it."""
    c = user.GetDlgItem(w, 120)
    r = (ctypes.c_long * 4)()
    user.GetClientRect(c, r)
    at = [int(x * r[2]) | int(y * r[3]) << 16 for x, y in points]
    user.SendMessageW(c, 0x0201, 1, at[0])
    for p in at[1:]:
        user.SendMessageW(c, 0x0200, 1, p)
        time.sleep(0.3)
    user.SendMessageW(c, 0x0202, 0, at[-1])
    time.sleep(0.5)


mouse((0.12, 0.93), (0.3, 0.6), (0.5, 0.5))  # the screen is 4:3, so the picture begins at 0.13 of the preview
mouse((0.16, 0.93), (0.3, 0.6), (0.5, 0.5))
click(126)
click(126)
time.sleep(1)
shot("moved")
click(124)
time.sleep(2)
v = user.FindWindowW("NexStudioViewer", None)
check("the viewer screen opens", bool(v))
subprocess.run([video.FFMPEG, "-v", "error", "-y", "-f", "gdigrab", "-framerate", "5", "-i", "title=Viewer screen - NEX Studio", "-frames:v", "1", str(tmp / "viewer.png")])
video.show("viewer", tmp / "viewer.png")
user.PostMessageW(v, 0x0010, 0, 0)
time.sleep(1)
check("it closes, the program stays", not user.FindWindowW("NexStudioViewer", None) and user.IsWindow(w) and app.poll() is None)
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
ini = (Path(os.environ["APPDATA"]) / "NEX Studio/settings.ini").read_text("utf-16")
placed = [int(n) for n in re.findall(r'\[scene2\].*?text_at="?(\d+) (\d+) (\d+)', ini, re.S)[0]]
check("text that was moved and made larger keeps its place", 2500 < placed[0] < 7500 and 2500 < placed[1] < 6500 and 690 < placed[2] < 780, placed)
check("scenes are still there after a new start", scenes() == (2, 1) and buffer.value == "Adegan dua é", f"{scenes()} {buffer.value!r}")
user.PostMessageW(w, 0x0010, 0, 0)
try:
    app.wait(15)
except subprocess.TimeoutExpired:
    app.kill()

# Live from the window: nothing before the last question, and the key stays secret.
log = server(19352, "window")
app = subprocess.Popen([exe])
time.sleep(4)
w = user.FindWindowW("NexStudio", "NEX Studio")


def question(answer):
    """The text of the question that is open, and answers it: 6 is yes, 7 is no."""
    for _ in range(20):
        box = user.FindWindowW("#32770", "NEX Studio")
        if box:
            break
        time.sleep(0.25)
    text = ctypes.create_unicode_buffer(900)
    user.SendMessageW(user.GetDlgItem(box, 0xFFFF), 0x000D, 900, text)
    if answer:
        user.PostMessageW(user.GetDlgItem(box, answer), 0x00F5, 0, 0)
    else:
        user.PostMessageW(box, 0x0010, 0, 0)
    time.sleep(1)
    return text.value


def field(control, text):
    user.SendMessageW(user.GetDlgItem(asks, control), 0x000C, 0, ctypes.c_wchar_p(text))
    user.SendMessageW(asks, 0x0111, control | 0x0300 << 16, 0)


click(121)
asks = user.FindWindowW("NexStudioLive", None)
check("the live window opens", bool(asks))
user.SendMessageW(user.GetDlgItem(asks, 200), 0x014E, 2, 0)  # CB_SETCURSEL: own server
user.SendMessageW(asks, 0x0111, 200 | 1 << 16, 0)
field(201, "rtmp://127.0.0.1:19352/live")
user.PostMessageW(user.GetDlgItem(asks, 1), 0x00F5, 0, 0)
said = question(0)
check("without a key it does not go live", "key" in said, said)
field(202, KEY)
user.PostMessageW(user.GetDlgItem(asks, 1), 0x00F5, 0, 0)
time.sleep(1)
subprocess.run([video.FFMPEG, "-v", "error", "-y", "-f", "gdigrab", "-framerate", "5", "-i", "desktop", "-frames:v", "1", str(tmp / "ui.png")])
video.show("live-question", tmp / "ui.png")
said = question(7)
check("it asks first, and warns when the address is not encrypted", "Go live on 127.0.0.1" in said and "not encrypted" in said, said)
check("nothing was sent before the answer", log() == "" and bool(user.IsWindow(asks)), log())
before = set(folder.glob("*.mp4"))
user.PostMessageW(user.GetDlgItem(asks, 1), 0x00F5, 0, 0)  # the key is stored by now
question(6)
time.sleep(7)
shot("live")
click(107)
time.sleep(5)
shot("live-ended")
new = set(folder.glob("*.mp4")) - before
i = video.info(tmp / "window/live-1.flv") if (tmp / "window/live-1.flv").exists() else {}
check("after yes it is live, and the button ends it", i.get("frames", 0) > 30 and "deleteStream" in log() and len(new) == 1 and video.info(new.pop())["seconds"] > 3, f"{i} {log()}")
user.PostMessageW(w, 0x0010, 0, 0)
try:
    app.wait(15)
except subprocess.TimeoutExpired:
    app.kill()
stored = subprocess.run(["cmdkey", "/list"], capture_output=True, text=True).stdout
settings = (Path(os.environ["APPDATA"]) / "NEX Studio/settings.ini").read_bytes()
check("the key is in the store of Windows, not in the settings", "NEX Studio/own" in stored and KEY not in stored and KEY.encode() not in settings and KEY.encode("utf-16-le") not in settings, stored)
subprocess.run(["cmdkey", "/delete:NEX Studio/own"], capture_output=True)
t.kill()
print("all tests passed" if not video.fails else f"{video.fails} failed")
sys.exit(bool(video.fails))
