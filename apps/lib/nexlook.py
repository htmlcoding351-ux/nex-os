"""The choices for the look of the desktop, for NEX Welcome and NEX Control Center."""
import gi

from nexui import GLib, Gtk, _, label, settings

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

WALLPAPERS = ["nex-cyber-core", "nex-neon-grid", "nex-midnight", "nex-emerald", "nex-minimal"]
CSS = b"""
.nex-wall { padding: 4px; border-radius: 10px; }
.nex-wall:checked { background: #00E5FF; }
"""


def fill(box, problem):
    """Add the choices to a box; problem(text) shows why a change failed."""
    def run(*args):
        ok, text = settings(*args)
        if not ok:
            problem(text)

    def change(key, value):
        run("set", key, value)

    row = Gtk.Box(spacing=18)
    current, group = settings("get", "variant")[1], None
    for code, name in (("dark", _("Dark")), ("light", _("Light"))):
        r = Gtk.RadioButton.new_with_label_from_widget(group, name)
        group = group or r
        r.set_active(code == current)
        r.connect("toggled", lambda w, c=code: w.get_active() and change("variant", c))
        row.add(r)
    box.add(row)
    grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, min_children_per_line=2,
                       row_spacing=8, column_spacing=8, homogeneous=True)
    current, group = settings("get", "wallpaper")[1], None
    for name in WALLPAPERS:
        r = Gtk.RadioButton.new_from_widget(group)
        group = group or r
        r.set_mode(False)  # looks like a button
        r.set_tooltip_text(name.removeprefix("nex-").replace("-", " ").title())
        r.get_accessible().set_name(r.get_tooltip_text())
        r.get_style_context().add_class("nex-wall")
        try:
            r.add(Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(
                f"/usr/share/backgrounds/nex/{name}/{name}-dark-1366x768.png", 196, 110, True)))
        except GLib.Error:
            r.add(Gtk.Label(label=r.get_tooltip_text()))
        r.set_active(name == current)
        r.connect("toggled", lambda w, n=name: w.get_active() and change("wallpaper", n))
        grid.add(r)
    box.add(grid)
    ok, current = settings("taskbar")
    if ok:
        box.add(label(_("Taskbar"), "nex-ok"))
        row, group = Gtk.Box(spacing=18), None
        for code, name in (("pill", "Floating Pill"), ("dual", "Dual-Bar"), ("edge", "Edge-to-Edge"), ("classic", _("Classic with dock"))):
            r = Gtk.RadioButton.new_with_label_from_widget(group, name)
            group = group or r
            r.set_active(code == current)
            r.connect("toggled", lambda w, c=code: w.get_active() and run("taskbar", c))
            row.add(r)
        box.add(row)
        blur = Gtk.CheckButton(label=_("Blur behind the taskbar, for faster computers"))
        blur.set_active(settings("blur")[1] == "on")
        blur.connect("toggled", lambda w: run("blur", "on" if w.get_active() else "off"))
        box.add(blur)
    perf = Gtk.CheckButton(label=_("Performance mode: no visual effects, for older computers"))
    perf.set_active(settings("get", "performance_mode")[1] == "true")
    perf.connect("toggled", lambda w: change("performance_mode", "on" if w.get_active() else "off"))
    box.add(perf)
