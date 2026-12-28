#!/usr/bin/env python3
"""Generate every NEX OS brand asset as original SVG, then rasterise with rsvg-convert.

All artwork is procedural and seeded, so the output is reproducible.
Usage: generate.py [--only wallpapers|logo|plymouth|grub|installer|icons]
"""
import argparse, math, os, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BG, SURFACE, CYAN, EMERALD, PURPLE, TEXT = "#0B0F14", "#121922", "#00E5FF", "#00FFAA", "#8B5CF6", "#E5E7EB"
SIZES = [(1366, 768), (1920, 1080), (2560, 1440), (3840, 2160)]
FONT = "Inter, 'DejaVu Sans', sans-serif"

# Logo geometry on a 100x100 grid: two chamfered pillars and a separated diagonal.
LEFT = "14,10 32,10 32,78 14,92"
RIGHT = "86,90 68,90 68,22 86,8"
DIAG = "36,10 50,10 64,46 64,90 50,90 36,54"


def logo_group(x, y, size, a=CYAN, b=EMERALD, uid="n", opacity=1.0):
    s = size / 100
    return f'''<defs><linearGradient id="{uid}g" gradientUnits="userSpaceOnUse" x1="14" y1="8" x2="86" y2="92">
<stop offset="0" stop-color="{a}"/><stop offset="1" stop-color="{b}"/></linearGradient></defs>
<g transform="translate({x:.2f} {y:.2f}) scale({s:.4f})" opacity="{opacity}">
<polygon points="{LEFT}" fill="url(#{uid}g)"/><polygon points="{RIGHT}" fill="url(#{uid}g)"/>
<polygon points="{DIAG}" fill="url(#{uid}g)" opacity="0.72"/></g>'''


def svg(w, h, body, defs=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f"<defs>{defs}</defs>{body}</svg>\n")


def wordmark(x, y, size, color=TEXT, opacity=0.8, anchor="middle"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size:.1f}" font-weight="500" '
            f'letter-spacing="{size*0.42:.1f}" text-anchor="{anchor}" fill="{color}" opacity="{opacity}">NEX OS</text>')


def glow(uid, x, y, r, color, op):
    d = (f'<radialGradient id="{uid}" gradientUnits="userSpaceOnUse" cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}">'
         f'<stop offset="0" stop-color="{color}" stop-opacity="{op}"/>'
         f'<stop offset="0.45" stop-color="{color}" stop-opacity="{op*0.32:.3f}"/>'
         f'<stop offset="1" stop-color="{color}" stop-opacity="0"/></radialGradient>')
    return d, f'<rect width="100%" height="100%" fill="url(#{uid})"/>'


def traces(rng, w, h, count, colors, keep_clear, unit, op):
    """Circuit traces routed on a grid with 45 degree bends, avoiding keep_clear(x, y)."""
    out = []
    for _ in range(count * 6):
        if count <= 0:
            break
        x = round(rng.uniform(0, w) / unit) * unit
        y = rng.choice([0, h]) if rng.random() < 0.55 else round(rng.uniform(0, h) / unit) * unit
        d = rng.choice([(1, 0), (-1, 0), (0, 1), (0, -1)]) if 0 < y < h else (0, 1 if y == 0 else -1)
        pts, ok = [(x, y)], True
        for _ in range(rng.randint(2, 5)):
            n = rng.randint(2, 6) * unit
            nx, ny = pts[-1][0] + d[0] * n, pts[-1][1] + d[1] * n
            steps = 6
            if any(keep_clear(pts[-1][0] + d[0]*n*i/steps, pts[-1][1] + d[1]*n*i/steps) for i in range(steps + 1)):
                break
            pts.append((nx, ny))
            # rotate by 45 degrees
            i = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)].index(d)
            d = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)][(i + rng.choice([-1, 1])) % 8]
        if len(pts) < 3:
            continue
        count -= 1
        c, o = rng.choice(colors), rng.uniform(op * 0.5, op)
        p = " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)
        lw = unit * 0.055
        ex, ey = pts[-1]
        out.append(f'<polyline points="{p}" fill="none" stroke="{c}" stroke-width="{lw:.2f}" stroke-linejoin="round" opacity="{o:.3f}"/>'
                   f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="{unit*0.14:.2f}" fill="none" stroke="{c}" stroke-width="{lw:.2f}" opacity="{min(1,o*1.7):.3f}"/>')
    return "".join(out)


def theme(light):
    if light:
        return dict(bg="#EEF2F6", bg2="#DDE5EC", a="#0091A8", b="#009E6D", p="#6D3FE0", t="#17202A", k=1.25)
    return dict(bg=BG, bg2="#07090D", a=CYAN, b=EMERALD, p=PURPLE, t=TEXT, k=1.0)


def base(t, w, h):
    return (f'<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t["bg"]}"/>'
            f'<stop offset="1" stop-color="{t["bg2"]}"/></linearGradient>'), '<rect width="100%" height="100%" fill="url(#bg)"/>'


def blurred_logo(x, y, s, t, uid, op, sd):
    f = f'<filter id="{uid}f" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="{sd:.2f}"/></filter>'
    return f, f'<g filter="url(#{uid}f)" opacity="{op}">{logo_group(x, y, s, t["a"], t["b"], uid)}</g>'


def cyber_core(w, h, light, brand=True):
    t, rng = theme(light), random.Random(17)
    u, cx, cy, s = h / 40, w / 2, h * 0.46, h * 0.23
    d, b = base(t, w, h)
    g1 = glow("g1", cx, cy, h * 0.62, t["a"], 0.15 if not light else 0.16)
    g2 = glow("g2", cx + h * 0.5, h * 1.02, h * 0.75, t["b"], 0.09)
    # left strip stays clear for desktop icons, centre for the logo
    clear = lambda x, y: x < w * 0.16 or math.hypot(x - cx, y - cy) < h * 0.27 or (abs(x - cx) < h * .2 and h*.68 < y < h*.8)
    body = b + g1[1] + g2[1] + traces(rng, w, h, 64, [t["a"], t["a"], t["b"]], clear, u, 0.30 * t["k"])
    f = ""
    if brand:
        ring = "".join(f'<circle cx="{cx}" cy="{cy}" r="{h*r:.1f}" fill="none" stroke="{c}" stroke-width="{h*0.0012:.2f}" stroke-dasharray="{h*da:.1f} {h*db:.1f}" opacity="{o}"/>'
                       for r, c, da, db, o in [(.205, t["a"], .11, .03, .38), (.225, t["b"], .02, .25, .55), (.25, t["a"], .003, .012, .30)])
        f, gl = blurred_logo(cx - s / 2, cy - s / 2, s, t, "bl", 0.65 if not light else 0.25, h * 0.017)
        body += ring + gl + logo_group(cx - s / 2, cy - s / 2, s, t["a"], t["b"], "lg") + wordmark(cx + h*.005, h * 0.765, h * 0.0185, t["t"], 0.72)
    return svg(w, h, body, d + g1[0] + g2[0] + f)


def neon_grid(w, h, light, brand=True):
    t = theme(light)
    hz, vx = h * 0.60, w * 0.66
    d, b = base(t, w, h)
    g1, g2 = glow("g1", vx, hz, h * 0.8, t["p"], 0.30), glow("g2", vx, hz, h * 0.40, t["a"], 0.22)
    d += (f'<linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#000"/><stop offset="0.12" stop-color="#555"/><stop offset="1" stop-color="#fff"/></linearGradient>'
          f'<mask id="m"><rect x="0" y="{hz}" width="{w}" height="{h-hz}" fill="url(#fade)"/></mask>'
          f'<linearGradient id="ln" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{t["p"]}"/><stop offset="{vx/w}" stop-color="{t["a"]}"/><stop offset="1" stop-color="{t["p"]}"/></linearGradient>')
    lines = "".join(f'<line x1="{vx:.1f}" y1="{hz:.1f}" x2="{vx + i*h*0.19:.1f}" y2="{h}" stroke="{t["p"] if abs(i)>4 else t["a"]}" stroke-width="{h*.0011:.2f}"/>' for i in range(-110, 111))
    lines += "".join(f'<rect x="0" y="{hz + (h-hz)*(k/13)**2.3:.1f}" width="{w}" height="{h*.0011:.2f}" fill="url(#ln)"/>' for k in range(1, 14))
    body = b + g1[1] + g2[1] + f'<g mask="url(#m)" opacity="{0.55*t["k"]:.2f}">{lines}</g>'
    body += f'<rect x="0" y="{hz:.1f}" width="{w}" height="{h*.0016:.2f}" fill="url(#ln)" opacity="0.75"/>'
    f = ""
    if brand:
        s, x, y = h * .24, vx - h * .12, hz - h * .335
        f, gl = blurred_logo(x, y, s, {**t, "b": t["p"]}, "bl", 0.6 if not light else 0.2, h * .016)
        body += gl + logo_group(x, y, s, t["a"], t["p"], "lg") + wordmark(vx + h*.005, y - h * .045, h * .0185, t["t"], .72)
    return svg(w, h, body, d + g1[0] + g2[0] + f)


def network(w, h, rng, n, reach, t, ca, cb, xmin, op):
    pts = [(rng.uniform(xmin, w * 1.03), rng.uniform(-.03 * h, h * 1.03)) for _ in range(n)]
    out = []
    for i, (x, y) in enumerate(pts):
        for X, Y in pts[i + 1:]:
            dist = math.hypot(x - X, y - Y)
            if dist < reach:
                out.append(f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{X:.1f}" y2="{Y:.1f}" stroke="{ca}" stroke-width="{h*.0009:.2f}" opacity="{op*(1-dist/reach):.3f}"/>')
        c = cb if i % 7 == 0 else ca
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{h*(.0034 if i%7==0 else .0019):.2f}" fill="{c}" opacity="{op*1.5:.3f}"/>')
    return "".join(out)


def midnight(w, h, light, brand=True):
    t, rng = theme(light), random.Random(5)
    t.update(dict(bg="#080C15", bg2="#05070D") if not light else dict(bg="#E9EEF6", bg2="#D9E1EE"))
    d, b = base(t, w, h)
    g1 = glow("g1", w * .8, h * .3, h * .9, "#2457C5", .13)
    line = "#4C7DE0" if not light else "#40639F"
    body = b + g1[1] + network(w, h, rng, 95, h * .19, t, line, t["a"], w * .34, .26)
    if brand:
        s = h * .055
        body += logo_group(w - s * 2, h - s * 2.6, s, t["a"], t["b"], "lg", .6)
    return svg(w, h, body, d + g1[0])


def emerald(w, h, light, brand=True):
    t, rng = theme(light), random.Random(23)
    t.update(dict(bg="#0D1211", bg2="#080B0A") if not light else dict(bg="#EDF3F0", bg2="#D9E6E0"))
    u, cx, cy, s = h / 36, w * .70, h * .47, h * .2
    d, b = base(t, w, h)
    g1 = glow("g1", cx, cy, h * .8, t["b"], .14)
    clear = lambda x, y: x < w * .30 or math.hypot(x - cx, y - cy) < h * .20
    body = b + g1[1] + traces(rng, w, h, 72, [t["b"], t["b"], t["a"]], clear, u, .34 * t["k"])
    if brand:
        hexa = " ".join(f"{cx+h*.185*math.cos(math.radians(a)):.1f},{cy+h*.185*math.sin(math.radians(a)):.1f}" for a in range(30, 390, 60))
        body += f'<polygon points="{hexa}" fill="{t["bg"]}" fill-opacity=".7" stroke="{t["b"]}" stroke-width="{h*.0016:.2f}" opacity=".7"/>'
        body += logo_group(cx - s / 2, cy - s / 2, s, t["b"], "#00B87C" if not light else "#006B4A", "lg")
    return svg(w, h, body, d + g1[0])


def minimal(w, h, light, brand=True):
    t = theme(light)
    s = h * .075
    return svg(w, h, f'<rect width="100%" height="100%" fill="{t["bg"]}"/>' +
               (logo_group(w / 2 - s / 2, h / 2 - s / 2, s, t["a"], t["b"], "lg", .85) if brand else ""))


WALLS = {"nex-cyber-core": cyber_core, "nex-neon-grid": neon_grid, "nex-midnight": midnight, "nex-emerald": emerald, "nex-minimal": minimal}


def raster(src, dst, w=None, h=None):
    cmd = ["rsvg-convert", str(src), "-o", str(dst)] + (["-w", str(w)] if w else []) + (["-h", str(h)] if h else [])
    subprocess.run(cmd, check=True)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def do_wallpapers(pool):
    for name, fn in WALLS.items():
        d = ROOT / "wallpapers" / name
        for light in (False, True):
            v = "light" if light else "dark"
            write(d / f"{name}-{v}.svg", fn(3840, 2160, light))
            for w, h in SIZES:
                # rendered per aspect ratio, so 1366x768 is never stretched
                tmp = write(d / f".{v}-{w}.svg", fn(w, h, light))
                def job(tmp=tmp, out=d / f"{name}-{v}-{w}x{h}.png"):
                    raster(tmp, out)
                    tmp.unlink()
                pool.submit(job).add_done_callback(lambda f: f.result())


    # The login screen has its own logo and form, so its background carries neither.
    d = ROOT / "wallpapers" / "nex-cyber-core"
    p = write(d / ".login.svg", cyber_core(1920, 1080, False, brand=False))
    raster(p, d / "nex-cyber-core-login.png")
    p.unlink()


def do_logo(pool):
    d = ROOT / "logo"
    write(d / "nex-logo.svg", svg(512, 512, logo_group(56, 56, 400)))
    write(d / "nex-logo-mono.svg", svg(512, 512, logo_group(56, 56, 400, "#ffffff", "#ffffff")))
    write(d / "nex-logo-badge.svg", svg(512, 512, f'<rect x="16" y="16" width="480" height="480" rx="108" fill="{SURFACE}" stroke="{CYAN}" stroke-opacity=".45" stroke-width="6"/>' + logo_group(116, 116, 280)))
    write(d / "nex-wordmark.svg", svg(420, 100, logo_group(8, 8, 84) + f'<text x="118" y="67" font-family="{FONT}" font-size="50" font-weight="600" letter-spacing="7" fill="{TEXT}">NEX OS</text>'))
    for s in (16, 24, 32, 48, 64, 128, 256, 512):
        pool.submit(raster, d / "nex-logo-badge.svg", d / f"nex-logo-{s}.png", s, s)
    pool.submit(raster, d / "nex-wordmark.svg", d / "nex-wordmark.png")
    pool.submit(raster, d / "nex-wordmark.svg", d / "nex-wordmark-small.png", 210, 50)


def do_plymouth(pool):
    d = ROOT / "plymouth" / "nex-boot"
    tmp = []
    def add(name, content, w, h):
        p = write(d / f".{name.replace('/', '_')}.svg", content)
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        raster(p, d / name, w, h)
        p.unlink()
    add("logo.png", svg(240, 240, logo_group(20, 20, 200)), 240, 240)
    f, g = blurred_logo(80, 80, 200, theme(False), "bl", .9, 22)
    add("glow.png", svg(360, 360, g, f), 360, 360)
    add("wordmark.png", svg(300, 40, wordmark(154, 28, 22, TEXT, .85)), 300, 40)
    rng = random.Random(9)
    line = traces(rng, 1920, 1080, 26, [CYAN, EMERALD], lambda x, y: 560 < x < 1360 and 200 < y < 900, 40, .16)
    add("background.png", svg(1920, 1080, f'<rect width="1920" height="1080" fill="{BG}"/>' + line), 1920, 1080)
    # 24-frame orbiting dots, 64x64 each: tiny compared with a video splash
    for i in range(24):
        dots = ""
        for k in range(8):
            a = 2 * math.pi * k / 8 - math.pi / 2
            phase = ((i / 24) * 8 - k) % 8
            op = max(.14, 1 - phase / 5)
            dots += f'<circle cx="{32+22*math.cos(a):.2f}" cy="{32+22*math.sin(a):.2f}" r="3.2" fill="{CYAN if op>.5 else EMERALD}" opacity="{op:.3f}"/>'
        add(f"animation/spinner-{i:02d}.png", svg(64, 64, dots), 64, 64)
    add("entry.png", svg(340, 44, f'<rect x="1" y="1" width="338" height="42" rx="10" fill="{SURFACE}" stroke="{CYAN}" stroke-opacity=".6" stroke-width="1.5"/>'), 340, 44)
    add("bullet.png", svg(12, 12, f'<circle cx="6" cy="6" r="4" fill="{CYAN}"/>'), 12, 12)


def do_grub(pool):
    d = ROOT / "grub"
    def add(name, content, w, h):
        p = write(d / f".{name}.svg", content); raster(p, d / name, w, h); p.unlink()
    rng = random.Random(31)
    g = glow("g1", 960, 200, 620, CYAN, .13)
    tr = traces(rng, 1920, 1080, 34, [CYAN, EMERALD], lambda x, y: 380 < x < 1540 and 60 < y < 980, 38, .2)
    s = f'<rect width="1920" height="1080" fill="#080C12"/>' + g[1] + tr
    add("background.png", svg(1920, 1080, s, g[0]), 1920, 1080)
    add("logo.png", svg(420, 100, logo_group(8, 8, 84) + f'<text x="118" y="67" font-family="{FONT}" font-size="50" font-weight="600" letter-spacing="7" fill="{TEXT}">NEX OS</text>'), 420, 100)
    # 9-slice highlight: 3x3 tiles cut from one 36px rounded box
    def slices(prefix, fill, fo, stroke, so, r=8, c=12):  # c is also GRUB's text offset in the selected row
        box = f'<rect x="1" y="1" width="{3*c-2}" height="{3*c-2}" rx="{r}" fill="{fill}" fill-opacity="{fo}" stroke="{stroke}" stroke-opacity="{so}" stroke-width="1.5"/>'
        for n, (x, y) in {"nw": (0, 0), "n": (1, 0), "ne": (2, 0), "w": (0, 1), "c": (1, 1), "e": (2, 1), "sw": (0, 2), "s": (1, 2), "se": (2, 2)}.items():
            t = f'<svg xmlns="http://www.w3.org/2000/svg" width="{c}" height="{c}" viewBox="{x*c} {y*c} {c} {c}">{box}</svg>'
            add(f"{prefix}_{n}.png", t, c, c)
    slices("select", "#0A4A57", 1, CYAN, 1, r=4, c=5)
    slices("menu", SURFACE, .92, "#2A3644", 1)


def do_installer(pool):
    d = ROOT / "installer"
    def add(name, content, w, h):
        p = write(d / f".{name}.svg", content); raster(p, d / name, w, h); p.unlink()
    add("logo.png", svg(256, 256, logo_group(28, 28, 200)), 256, 256)
    g = glow("g1", 640, 260, 560, CYAN, .10)
    clear = lambda x, y: 140 < x < 1140 and 60 < y < 660
    add("slide-bg.png", svg(1280, 720, f'<rect width="1280" height="720" fill="{BG}"/>' + g[1] + traces(random.Random(3), 1280, 720, 26, [CYAN, EMERALD], clear, 24, .28), g[0]), 1280, 720)
    st = f'fill="none" stroke="{CYAN}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"'
    e = f'fill="none" stroke="{EMERALD}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"'
    icons = {
        "welcome": logo_group(14, 14, 100),
        "desktop": f'<rect x="16" y="24" width="96" height="62" rx="6" {st}/><path d="M48 104h32M64 86v18" {st}/><path d="M28 74h72" {e}/>',
        "developer": f'<rect x="16" y="22" width="96" height="84" rx="8" {st}/><path d="M34 50l16 14-16 14" {e}/><path d="M60 80h28" {e}/>',
        "tools": f'<circle cx="64" cy="64" r="20" {e}/><path d="M64 20v14M64 94v14M20 64h14M94 64h14M33 33l10 10M85 85l10 10M95 33L85 43M43 85L33 95" {st}/>',
        "assistant": f'<path d="M22 28h84a6 6 0 016 6v46a6 6 0 01-6 6H58l-20 18V86H22a6 6 0 01-6-6V34a6 6 0 016-6z" {st}/><path d="M40 50h48M40 66h30" {e}/>',
        "privacy": f'<path d="M64 16l40 14v32c0 26-18 42-40 50-22-8-40-24-40-50V30z" {st}/><path d="M46 62l13 13 24-26" {e}/>',
        "everyday": f'<circle cx="64" cy="64" r="46" {st}/><path d="M64 36v28l20 12" {e}/>',
    }
    for k, v in icons.items():
        write(d / f"icon-{k}.svg", svg(128, 128, v))
        pool.submit(raster, d / f"icon-{k}.svg", d / f"icon-{k}.png", 256, 256)


def main():
    groups = {"wallpapers": do_wallpapers, "logo": do_logo, "plymouth": do_plymouth, "grub": do_grub, "installer": do_installer}
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=groups)
    a = ap.parse_args()
    futures = []
    with ThreadPoolExecutor(os.cpu_count()) as real:
        class Pool:  # remember futures so that a failed render fails the script
            def submit(self, *x, **k):
                f = real.submit(*x, **k); futures.append(f); return f
        for n, fn in groups.items():
            if a.only in (None, n):
                fn(Pool())
    for f in futures:
        f.result()
    print(f"assets written to {ROOT}")


if __name__ == "__main__":
    main()
