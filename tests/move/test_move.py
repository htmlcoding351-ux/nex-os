#!/usr/bin/env python3
"""NEX Move with an invented Windows disk in a temporary folder; needs rsync, no window."""
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
import types
from pathlib import Path

root = Path(__file__).resolve().parents[2]
nexui = types.ModuleType("nexui")
nexui.GLib = nexui.label = None
nexui.Gtk = types.SimpleNamespace(ApplicationWindow=object)
nexui._ = lambda t: t
sys.modules["nexui"] = nexui
sys.dont_write_bytecode = True
loader = importlib.machinery.SourceFileLoader("nex_move", str(root / "apps/move/nex-move"))
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("nex_move", loader))
loader.exec_module(m)


def put(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    os.environ["HOME"] = str(d / "home")
    os.environ["XDG_CONFIG_HOME"] = str(d / "home/.config")
    (d / "home").mkdir()
    win = d / "win"
    budi = win / "Users/Budi"
    put(budi / "Documents/tugas 1.docx", "tugas")
    put(budi / "Documents/$aneh; rm -rf ~ `x`.txt", "aneh")
    put(budi / "Documents/desktop.ini")
    put(budi / "Documents/~$tugas 1.docx")
    put(budi / "Documents/-rf", "minus")
    put(budi / "OneDrive - Sekolah/Documents/awan.docx", "awan")
    put(budi / "Pictures/foto.jpg", "f" * 5000)
    os.symlink("/etc", budi / "Documents/My Music")
    os.symlink("/etc/passwd", budi / "Documents/link.txt")
    for other in ("Public", "Default", "All Users"):
        put(win / f"Users/{other}/Documents/x")
    marks = {"roots": {"bookmark_bar": {"type": "folder", "name": "Bar", "children": [
        {"type": "url", "name": "A & <B>", "url": "https://a.example/?q=1&r=\"2\""}, {"type": "url", "name": "js", "url": "javascript:alert(1)"},
        {"type": "folder", "name": "Sekolah", "children": [{"type": "url", "name": "C", "url": "https://c.example"}]}]}, "version": 1}}
    put(budi / "AppData/Local/Google/Chrome/User Data/Default/Bookmarks", json.dumps(marks))

    fox = budi / "AppData/Roaming/Mozilla/Firefox/Profiles/a b?.default/places.sqlite"
    fox.parent.mkdir(parents=True)
    db = sqlite3.connect(fox)
    db.executescript("""CREATE TABLE moz_places(id, url); CREATE TABLE moz_bookmarks(id, parent, type, title, fk, position, guid);
        INSERT INTO moz_places VALUES (1, 'https://f.example/'), (2, 'https://tagged.example/');
        INSERT INTO moz_bookmarks VALUES (1, 0, 2, '', NULL, 0, 'root________'), (2, 1, 2, 'menu', NULL, 0, 'menu________'),
        (4, 1, 2, 'tags', NULL, 1, 'tags________'), (5, 2, 1, 'Firefoxku', 1, 0, 'x'), (6, 4, 1, 'no', 2, 0, 'y');""")
    db.close()

    assert m.people(str(win)) == [str(budi)], m.people(str(win))
    docs = m.sources(str(budi), "Documents")
    assert len(docs) == 2, docs
    assert m.size(docs) == (len("tugas") + len("aneh") + len("minus") + len("awan"), 4), m.size(docs)
    goal = m.target("DOCUMENTS", "Documents")
    assert goal == str(d / "home/Documents/Windows"), goal
    put(Path(goal) / "tugas 1.docx", "mine")  # already there: must stay

    found = m.bookmarks(str(budi))
    assert list(found) == ["Chrome", "Firefox"]
    seen = []
    job = m.Copy([("Documents", docs, 18, goal), ("Pictures", m.sources(str(budi), "Pictures"), 5000, m.target("PICTURES", "Pictures"))],
                 list(found.items()), lambda part, text: seen.append((part, text)))
    job.start()
    job.join(60)
    assert not job.is_alive() and not job.problems, job.problems
    names = sorted(os.listdir(goal))
    assert names == ["$aneh; rm -rf ~ `x`.txt", "-rf", "awan.docx", "bookmark-chrome.html", "bookmark-firefox.html", "tugas 1.docx"], names
    assert (Path(goal) / "tugas 1.docx").read_text() == "mine"
    assert (d / "home/Pictures/Windows/foto.jpg").stat().st_size == 5000
    assert seen and seen[-1] == (1, "Pictures"), seen
    text = (Path(goal) / "bookmark-chrome.html").read_text()
    assert job.links == 3 and "A &amp; &lt;B&gt;" in text and "javascript" not in text and "&quot;2&quot;" in text, text

    text = (Path(goal) / "bookmark-firefox.html").read_text()
    assert "Firefoxku" in text and "tagged" not in text, text

    # a crash is never "everything was copied"
    path, os.environ["PATH"] = os.environ["PATH"], "/nowhere"
    job = m.Copy([("Documents", docs, 18, goal)], [], lambda *a: None)
    job.start()
    job.join(60)
    os.environ["PATH"] = path
    assert job.problems

    # a file that cannot be read is reported, and the rest is copied
    if os.geteuid():
        (budi / "Documents/tugas 1.docx").chmod(0)
        put(budi / "Documents/baru.txt")
        os.remove(Path(goal) / "tugas 1.docx")
        job = m.Copy([("Documents", docs, 18, goal)], [], lambda *a: None)
        job.start()
        job.join(60)
        assert len(job.problems) == 1 and (Path(goal) / "baru.txt").exists(), job.problems

    lsblk = {"blockdevices": [{"path": "/dev/sda", "size": 9, "children": [
        {"path": "/dev/sda1", "fstype": "vfat", "size": 10 << 30}, {"path": "/dev/sda3", "fstype": "ntfs", "label": None, "size": 300 << 30, "mountpoint": None},
        {"path": "/dev/sda4", "fstype": "ntfs", "label": "Recovery", "size": 600 << 20}, {"path": "/dev/sda5", "fstype": "BitLocker", "size": 200 << 30}]}]}
    got = m.disks(json.dumps(lsblk))
    assert [(g[0], g[3]) for g in got] == [("/dev/sda3", False), ("/dev/sda5", True)], got
print("ok   NEX Move: finds people, copies, keeps what is there, skips links, converts bookmarks")
