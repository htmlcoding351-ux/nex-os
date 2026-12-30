"""Shared by the NEX OS desktop windows: translation, style and small helpers."""
import gettext
import os
import subprocess

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

LOCALES = "/usr/share/locale"
_catalog = gettext.translation("nex-os", LOCALES, fallback=True)


def _(text):
    return _catalog.gettext(text)


def use_language(code):
    """Switch this window to "en" or "id"; "system" follows the session."""
    global _catalog
    if code == "en":
        _catalog = gettext.NullTranslations()
    else:
        _catalog = gettext.translation("nex-os", LOCALES, languages=None if code == "system" else [code], fallback=True)


def style(css):
    p = Gtk.CssProvider()
    p.load_from_data(css)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def label(text, *classes, selectable=False):
    w = Gtk.Label(label=text, xalign=0, wrap=True, selectable=selectable)
    w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    for c in classes:
        w.get_style_context().add_class(c)
    return w


def open_terminal(*argv):
    term = "xfce4-terminal" if GLib.find_program_in_path("xfce4-terminal") else "x-terminal-emulator"
    # "hold" keeps the window open until Enter, in every terminal
    subprocess.Popen([term, "-x" if term == "xfce4-terminal" else "-e", "/usr/lib/nex/hold", *argv], start_new_session=True)


def settings(*args):
    """Run nex-settings; returns (worked, output or reason)."""
    try:
        r = subprocess.run(["/usr/bin/nex-settings", *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, (r.stdout if r.returncode == 0 else r.stderr).strip()


def live():
    with open("/proc/cmdline", encoding="utf-8") as f:
        return "boot=live" in f.read().split()


def free_height(widget):
    """Height left by the panel and the dock, without the window borders."""
    display = widget.get_display()
    mon = display.get_primary_monitor() or display.get_monitor(0)
    return max(360, mon.get_workarea().height - 112) if mon else 680


def assistant_has_model():
    """Whether the "model:" section of Hermes' settings names a model."""
    import re
    home = os.environ.get("HERMES_HOME") or os.path.expanduser("~/.hermes")
    try:
        with open(os.path.join(home, "config.yaml"), encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return False
    return bool(re.search(r"""^model:[ ]*(?:['"]?[\w]|\n(?:[ ]+.*\n)*?[ ]+default:[ ]*['"]?\w)""", text, re.M))
