"""NEX Assistant and the small daily tools, in the desktop of a test machine."""
import base64
import json
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "assistant"
PICTURE = """import cairo
s = cairo.ImageSurface(cairo.FORMAT_RGB24, 900, 300); c = cairo.Context(s); c.set_source_rgb(1, 1, 1); c.paint()
c.set_source_rgb(0, 0, 0); c.select_font_face("Noto Sans"); c.set_font_size(20)
c.move_to(30, 60); c.show_text("Ujian matematika hari Senin"); s.write_to_png("/tmp/nt/papan tulis.png")
"""


def put(vm, path, text):
    vm.sh(f"echo {base64.b64encode(text.encode()).decode()} | base64 -d > {path}; chmod 755 {path}")


def run(vm, check):
    vm.sh("mkdir -p /tmp/nt; chmod 777 /tmp/nt")
    for f in ("run.sh", "fake_llm.py"):
        put(vm, f"/tmp/nt/{f}", (HERE / f).read_text(encoding="utf-8"))
    c, o = vm.user("/tmp/nt/run.sh /usr/bin/nex-agent", timeout=400)
    check("assistant: safety and answers", c == 0, "" if c == 0 else "\n".join(line for line in o.splitlines() if not line.startswith("ok "))[-290:])

    # The window: an attached file, a typed question, a formatted answer
    home = "HERMES_HOME=/tmp/nt/h"
    vm.user("setsid -f python3 /tmp/nt/fake_llm.py 18099 /tmp/nt/req >/dev/null 2>&1; mkdir -p /tmp/nt/h; echo nilai rata-rata 88 > /tmp/nt/laporan.txt")
    c, o = vm.user(f"{home} nex-agent setup --local http://127.0.0.1:18099/v1 --model fake", timeout=120)
    check("assistant: a local model is chosen", c == 0, o if c else "")
    vm.user(f"{home} setsid -f nex-assistant /tmp/nt/laporan.txt >/tmp/nt/log 2>&1")
    find = "w=$(xdotool search --onlyvisible --name '^NEX Assistant$' | tail -1)"
    ok = vm.wait_for(f"export DISPLAY=:0 XAUTHORITY=/home/nex/.Xauthority; {find}; test -n \"$w\"", 90)
    time.sleep(5)
    vm.user(f"{find}; xdotool windowactivate --sync $w; sleep 1; xdotool type --delay 40 ringkas; xdotool key Return")
    ok = ok and vm.wait_for("grep -q 'nilai rata-rata 88' /tmp/nt/req", 120)
    check("assistant: the window sends the question and the file", ok, "" if ok else vm.sh("cat /tmp/nt/log")[1])
    time.sleep(6)
    vm.shot("assistant")
    c, o = vm.user(f"{home} nex-agent history --json", timeout=90)
    try:
        titles = [h["title"] for h in json.loads(o)["history"]]
    except (ValueError, KeyError):
        titles = o
    check("assistant: the conversation is in the history", len(titles) == 1 and "ringkas" in titles[0], titles)
    vm.sh("pkill -f /usr/bin/nex-assistant; pkill -f fake_llm.py")

    # Files: the results come beside the originals
    put(vm, "/tmp/nt/picture.py", PICTURE)
    vm.user("python3 /tmp/nt/picture.py; cd /tmp/nt; (timeout 60 nex-files pdf laporan.txt \"papan tulis.png\" & timeout 60 nex-files shrink \"papan tulis.png\" & wait) >/dev/null 2>&1", timeout=90)
    c, o = vm.user("cd /tmp/nt; pdftotext laporan.pdf - | grep -q rata-rata && test -s \"papan tulis.pdf\" && test -s \"papan tulis small.jpg\" && { timeout 20 nex-files merge laporan.pdf \"papan tulis.pdf\"; pdfinfo Combined.pdf | grep -E \"Pages: +2\"; } || { ls; false; }")
    check("files: make, combine and shrink", c == 0, o)
    vm.user("cd /tmp/nt; setsid -f nex-copytext \"papan tulis.png\" >/tmp/nt/log 2>&1")
    clip = "python3 -c \"import gi; gi.require_version(\\\"Gtk\\\", \\\"3.0\\\"); from gi.repository import Gtk, Gdk; print(Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text())\" 2>/dev/null"
    o = ""
    for _ in range(15):
        time.sleep(3)
        o = vm.user(clip)[1]
        if "matematika" in o:
            break
    check("copy text from a picture", "Ujian matematika hari Senin" in o, o)
    vm.shot("copytext")
    vm.sh("pkill -f /usr/bin/nex-copytext")
    time.sleep(2)
    check("clipboard history runs and keeps the text", "matematika" in vm.user(clip)[1] and vm.sh("pgrep -u nex -x xfce4-clipman")[0] == 0)
    vm.user("setsid -f xfce4-popup-clipman >/dev/null 2>&1")
    time.sleep(3)
    vm.shot("clipboard")
    vm.user("xdotool key Escape")
    c, o = vm.user("xfconf-query -c xfce4-panel -p /plugins/clipman/settings/save-on-quit")
    check("clipboard history is not written to disk", o.strip() == "false", o)
    c, o = vm.user("L=/usr/lib/nex/night-light; $L on 2>&1; $L status; $L off; $L status")
    # The screen of a test machine may have no colour tables; then it must say so.
    check("night light", o.split() == ["on", "off"] or "cannot change its colours" in o, o)
