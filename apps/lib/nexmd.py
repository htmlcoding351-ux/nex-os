"""Shows Markdown with GTK labels, for the answers of NEX Assistant.

parse() is plain Python and knows the parts that chat models use: paragraphs,
headings, lists, quotes, tables, code blocks and lines. View keeps the widgets of
the parts that did not change, so an answer can grow while it is written.
"""
import re
from html import escape

RUNNABLE = ("bash", "sh", "shell", "zsh", "console")
_ITEM = re.compile(r"^(\s*)(?:([-*+])|(\d{1,3})[.)])\s+(.*)$")
_RULE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")
_TABLE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")


def _cells(line):
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]


def parse(text):
    """A list of blocks: ("text"|"quote", text), ("head", level, text), ("item", depth, mark, text),
    ("code", language, text, closed), ("table", rows) and ("rule",)."""
    lines, blocks, i = text.replace("\r\n", "\n").split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        fence = re.match(r"^\s*(```+|~~~+)\s*([\w+#.-]*)", line)
        if fence:
            indent, body, i, closed = len(line) - len(line.lstrip()), [], i + 1, False
            while i < len(lines):
                if re.match(rf"^\s*{re.escape(fence[1])}\s*$", lines[i]):
                    closed = True
                    break
                body.append(lines[i][min(indent, len(lines[i]) - len(lines[i].lstrip())):])
                i += 1
            blocks.append(("code", fence[2].lower(), "\n".join(body), closed))
        elif not line.strip():
            blocks.append(None)  # ends a paragraph
        elif m := re.match(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*$", line):
            blocks.append(("head", len(m[1]), m[2]))
        elif _RULE.match(line):
            blocks.append(("rule",))
        elif "|" in line and i + 1 < len(lines) and "-" in lines[i + 1] and "|" in lines[i + 1] and _TABLE.match(lines[i + 1]):
            rows, i = [_cells(line)], i + 2
            while i < len(lines) and "|" in lines[i]:
                rows.append(_cells(lines[i]))
                i += 1
            blocks.append(("table", rows))
            continue
        elif m := _ITEM.match(line):
            blocks.append(("item", min(len(m[1].expandtabs(4)) // 2, 4), "•" if m[2] else f"{m[3]}.", m[4]))
        elif m := re.match(r"^\s*>\s?(.*)$", line):
            if blocks and blocks[-1] and blocks[-1][0] == "quote":
                blocks[-1] = ("quote", blocks[-1][1] + "\n" + m[1])
            else:
                blocks.append(("quote", m[1]))
        elif blocks and blocks[-1] and blocks[-1][0] in ("text", "item"):  # goes on with the line above
            blocks[-1] = (*blocks[-1][:-1], blocks[-1][-1] + "\n" + line.strip())
        else:
            blocks.append(("text", line.strip()))
        i += 1
    return [b for b in blocks if b]


_EMPHASIS = [(re.compile(pattern, re.S), tag) for pattern, tag in (
    (r"\*\*(?=\S)(.+?)(?<=\S)\*\*(?!\*)", "b"), (r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", "b"), (r"~~(?=\S)(.+?)(?<=\S)~~", "s"),
    (r"(?<![\w*])\*(?=[^\s*])([^*]+?)(?<=\S)\*(?![\w*])", "i"), (r"(?<!\w)_(?=[^\s_])([^_]+?)(?<=\S)_(?!\w)", "i"))]


def _emphasis(text, depth=0):
    """Escapes the text. Each part is finished before the next one starts, so tags cannot cross."""
    out = ""
    while depth < 8:
        found = [(m.start(), n, m, tag) for n, (pattern, tag) in enumerate(_EMPHASIS) if (m := pattern.search(text))]
        if not found:
            break
        _start, _n, m, tag = min(found, key=lambda f: f[:2])
        out += f"{escape(text[:m.start()], quote=False)}<{tag}>{_emphasis(m[1], depth + 1)}</{tag}>"
        text = text[m.end():]
    return out + escape(text, quote=False)


def inline(text):
    """Pango markup of one paragraph. Everything the model wrote is escaped first."""
    kept = []

    def keep(markup):
        kept.append(markup)
        return f"\0{len(kept) - 1}\0"

    def link(m):
        return keep(f'<a href="{escape(m[2])}">{escape(m[1])}</a>')

    text = text.replace("\0", "")
    text = re.sub(r"(?<!`)(`+)(?!`)(.{1,2000}?)(?<!`)\1(?!`)", lambda m: keep(f'<span font_family="monospace">{escape(m[2].strip())}</span>'), text, flags=re.S)
    text = re.sub(r"\\([\\`*_{}\[\]()#+.!|~-])", lambda m: keep(escape(m[1])), text)
    text = re.sub(r"\[([^\[\]\n]{1,300})\]\((https?://[^\s()]+)\)", link, text)
    text = re.sub(r"(https?://[^\s<>\0]+[^\s<>\0.,;:!?)\]}'\"*_])", lambda m: keep(f'<a href="{escape(m[1])}">{escape(m[1])}</a>'), text)
    text = _emphasis(text)
    for _round in range(3):  # code inside a link inside bold text
        text = re.sub("\0(\\d+)\0", lambda m: kept[int(m[1])], text)
    return text


def view(run=None, copied=None):
    """A Gtk.Box with set_markdown(text, done). `run(command, box)` adds a button to complete shell blocks."""
    import nexui
    from gi.repository import Gdk, GLib, Gtk, Pango
    _ = nexui._

    def text_label(markup, plain, *classes):
        w = nexui.label("", *classes, selectable=True)
        try:
            Pango.parse_markup(re.sub(r"</?a\b[^>]*>", "", markup), -1, "\0")  # only GtkLabel knows links
            w.set_markup(markup)
        except GLib.Error:
            w.set_text(plain)
        return w

    def code(language, body, closed):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.get_style_context().add_class("nex-code")
        box.add(nexui.label(body, selectable=True))
        row = Gtk.Box(spacing=6)
        runnable = language in RUNNABLE and body.strip()
        if runnable and closed and run:
            b = Gtk.Button(label=_("Review and run"))
            b.connect("clicked", lambda *_a: run(body.strip(), box))
            row.add(b)
        elif language and not runnable:
            row.add(nexui.label(language, "nex-dim"))
        copy = Gtk.Button.new_from_icon_name("edit-copy-symbolic", Gtk.IconSize.BUTTON)
        copy.set_tooltip_text(_("Copy"))
        copy.set_relief(Gtk.ReliefStyle.NONE)
        copy.connect("clicked", lambda *_a: (Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(body, -1), copied and copied()))
        row.pack_end(copy, False, False, 0)
        box.add(row)
        return box

    def table(rows):
        grid = Gtk.Grid(column_spacing=14, row_spacing=4)
        columns = min(max(map(len, rows)), 12)
        for y, cells in enumerate(rows):
            for x, cell in enumerate(cells[:columns]):
                markup = inline(cell)
                w = text_label(f"<b>{markup}</b>" if y == 0 else markup, cell)
                w.set_valign(Gtk.Align.START)
                w.set_line_wrap(len(cell) > 28)
                w.set_width_chars(28 if len(cell) > 28 else -1)
                grid.attach(w, x, y, 1, 1)
        scroll = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        scroll.add(grid)
        return scroll

    def widget(block):
        kind = block[0]
        if kind == "code":
            return code(*block[1:])
        if kind == "table":
            return table(block[1])
        if kind == "rule":
            return Gtk.Separator()
        if kind == "head":
            return text_label(f'<span size="{"large" if block[1] < 3 else "medium"}"><b>{inline(block[2])}</b></span>', block[2])
        if kind == "item":
            row = Gtk.Box(spacing=8, margin_start=14 * block[1])
            mark = Gtk.Label(label=block[2], valign=Gtk.Align.START)
            row.pack_start(mark, False, False, 0)
            row.pack_start(text_label(inline(block[3]), block[3]), True, True, 0)
            return row
        return text_label(inline(block[1]), block[1], *(["nex-quote"] if kind == "quote" else []))

    class View(Gtk.Box):
        def __init__(self):
            super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.blocks = []

        def set_markdown(self, text):
            new, old = parse(text), self.blocks
            same = next((i for i, (a, b) in enumerate(zip(new, old)) if a != b), min(len(new), len(old)))
            for w in self.get_children()[same:]:
                w.destroy()
            for block in new[same:]:
                w = widget(block)
                w.show_all()
                self.add(w)
            self.blocks = new

    return View()
