#!/usr/bin/env python3
"""NEX Laptop Check with an invented laptop: what is found, and what stays private."""
import importlib.machinery
import importlib.util
import sys
import tempfile
import types
import wave
from pathlib import Path

root = Path(__file__).resolve().parents[2]
# The report needs no window system, so the test runs without GTK.
nexui = types.ModuleType("nexui")
for n in ("Gdk", "GLib", "label"):
    setattr(nexui, n, None)
nexui.Gtk = types.SimpleNamespace(ApplicationWindow=object)
nexui._ = lambda t: t
gi, repo = types.ModuleType("gi"), types.ModuleType("gi.repository")
repo.Gio = None
sys.modules.update({"nexui": nexui, "gi": gi, "gi.repository": repo})
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("nex_check", str(root / "apps/check/nex-check"))
c = importlib.util.module_from_spec(importlib.util.spec_from_loader("nex_check", loader))
loader.exec_module(c)


def put(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


with tempfile.TemporaryDirectory() as tmp:
    t = Path(tmp)
    c.SYS, c.PROC, c.DEV = f"{t}/sys", f"{t}/proc", f"{t}/dev"
    empty = c.report({})
    assert "Wi-Fi: not in this computer" in empty and "Fn keys: not tested" in empty, empty

    s = t / "sys"
    (s / "drivers/iwlwifi").mkdir(parents=True)
    (s / "class/net/wlp2s0/wireless").mkdir(parents=True)
    (s / "class/net/wlp2s0/device").mkdir()
    (s / "class/net/wlp2s0/device/driver").symlink_to(s / "drivers/iwlwifi")
    put(s / "class/net/wlp2s0/address", "aa:bb:cc:dd:ee:ff")
    put(s / "class/video4linux/video0/name", "HD Webcam")
    put(s / "class/video4linux/video0/index", "0")
    put(s / "class/video4linux/video1/name", "HD Webcam")
    put(s / "class/video4linux/video1/index", "1")
    for k, v in (("type", "raw"), ("max_brightness", "100"), ("brightness", "40")):
        put(s / "class/backlight/intel_backlight" / k, v)
    for k, v in (("type", "Battery"), ("capacity", "80"), ("energy_full", "30"), ("energy_full_design", "50"), ("serial_number", "SECRET1")):
        put(s / "class/power_supply/BAT0" / k, v)
    put(s / "class/power_supply/mouse/type", "Battery")
    put(s / "class/power_supply/mouse/scope", "Device")
    for k, v in (("sys_vendor", "ACME"), ("product_name", "Book 14"), ("product_serial", "SECRET2"), ("product_uuid", "SECRET3")):
        put(s / "class/dmi/id" / k, v)
    put(s / "power/state", "freeze mem disk")
    put(s / "power/mem_sleep", "s2idle [deep]")
    put(t / "proc/bus/input/devices", 'N: Name="AT Keyboard"\nN: Name="ELAN Touchpad"\n')
    put(t / "proc/asound/card1/id", "PCH")
    put(t / "dev/snd/pcmC1D0p")
    text = c.report({"wifi": c.GOOD, "camera": c.BAD})
    for want in ("Computer: ACME Book 14", "Wi-Fi: works (iwlwifi)", "Camera: does not work (HD Webcam)", "Sound: not tested (PCH)",
                 "Microphone: not in this computer", "Brightness: not tested (intel_backlight)", "Touchpad: not tested (ELAN Touchpad)",
                 "Battery: not tested (80%, 60% of its original capacity)", "Sleep: not tested (s2idle [deep])"):
        assert want in text, (want, text)
    for private in ("SECRET", "aa:bb", "wlp2s0"):
        assert private not in text, private

    c.tone(f"{t}/tone.wav")
    with wave.open(f"{t}/tone.wav") as w:
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (2, 48000, 96000)
print("NEX Laptop Check: all tests passed")
