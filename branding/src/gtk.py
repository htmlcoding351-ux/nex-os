#!/usr/bin/env python3
"""Assemble the NEX-Cyber GTK themes from branding/gtk/*.css.

Adwaita restyles every widget of an unfocused window with :backdrop rules, which
would win over ours. Each rule therefore gets a :backdrop twin.
"""
import re
from pathlib import Path

G = Path(__file__).resolve().parents[1] / "gtk"
IMPORT = {"gtk-3.0": '@import url("resource:///org/gtk/libgtk/theme/Adwaita/gtk-contained-dark.css");\n',
          "gtk-4.0": '@import url("resource:///org/gtk/libgtk/theme/Default/Default-dark.css");\n'}


def backdrop(css):
    def twin(sel):
        sel = sel.strip()
        if re.search(r"selection$|tooltip|popover|menuitem|(^|\\.|-)menu$|:hover", sel):
            return None
        return sel + ":backdrop"

    out = ["\n/* Unfocused windows (generated) */"]
    for sels, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        t = [x for x in map(twin, re.split(r",(?![^()]*\))", sels)) if x]
        if t:
            out.append(", ".join(t) + " {" + body + "}")
    return "\n".join(out) + "\n"


for ver, head in IMPORT.items():
    f = G / "NEX-Cyber" / ver / "gtk.css"
    old = f.read_text().splitlines()[0]
    assert old == head.strip(), f"{f}: unexpected import {old}"
    css = (G / "widgets.css").read_text() + ((G / "xfce.css").read_text() if ver == "gtk-3.0" else "")
    f.write_text(head + (G / "colors.css").read_text() + css + backdrop(css))
