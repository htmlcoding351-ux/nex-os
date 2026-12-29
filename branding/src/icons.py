#!/usr/bin/env python3
"""Original NEX icons; everything else is inherited from Papirus-Dark (GPL-3.0)."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent))
from generate import CYAN, EMERALD, SURFACE, logo_group, svg

OUT = Path(__file__).resolve().parent.parent / "icons" / "NEX-Cyber" / "scalable"
S = f'fill="none" stroke="{CYAN}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"'
E = S.replace(CYAN, EMERALD)
tile = lambda b: svg(64, 64, f'<rect x="3" y="3" width="58" height="58" rx="14" fill="{SURFACE}" stroke="{CYAN}" stroke-opacity=".4" stroke-width="1.5"/>{b}')
apps = {
    "nex-start": svg(64, 64, logo_group(4, 4, 56)),
    "nex-assistant": tile(f'<path d="M16 18h32a3 3 0 013 3v17a3 3 0 01-3 3H30l-9 8v-8h-5a3 3 0 01-3-3V21a3 3 0 013-3z" {S}/><path d="M23 30h.1M32 30h.1M41 30h.1" {E}/>'),
    "nex-backup": tile(f'<path d="M17 27a16 16 0 11-.6 9" {S}/><path d="M16 16v11h11" {S}/><path d="M32 24v9l6 4" {E}/>'),
    "nex-update": tile(f'<path d="M47 27a16 16 0 10.6 9" {S}/><path d="M48 16v11H37" {S}/><path d="M32 25v13M27 33l5 5 5-5" {E}/>'),
    "nex-doctor": tile(f'<path d="M12 34h10l5-13 9 24 5-11h11" {S}/>'),
    "nex-performance": tile(f'<path d="M35 11L18 35h12l-3 18 18-25H33z" {S}/>'),
    "nex-install": tile(f'<path d="M32 13v23M22 27l10 10 10-10" {E}/><path d="M14 38v9a4 4 0 004 4h28a4 4 0 004-4v-9" {S}/>'),
    "nex-settings": tile(f'<path d="M15 23h18M45 23h4M15 41h4M31 41h18" {S}/><circle cx="39" cy="23" r="5" {E}/><circle cx="25" cy="41" r="5" {E}/>'),
}
for n, s in apps.items():
    (OUT / "apps" / f"{n}.svg").write_text(s)
