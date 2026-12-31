#!/usr/bin/env python3
"""Every text in the NEX OS windows must have an Indonesian translation."""
import ast
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
used = set()
for f in ("agent/desktop/nex-assistant", "agent/desktop/nex-ai-model", "apps/welcome/nex-welcome", "apps/quick/nex-quick", "apps/check/nex-check", "apps/taskbar/nex-taskbar", "apps/control/nex-control", "apps/lib/nexlook.py", "apps/lib/nexmd.py", "apps/lib/nexpages.py", "apps/studio/nex-studio", "apps/tools/nex-search", "apps/tools/nex-focus", "apps/tools/nex-record", "apps/move/nex-move", "apps/tools/nex-copytext", "apps/tools/nex-files",
          "configs/calamares/scripts/install-session"):
    tree = ast.parse((root / f).read_text())
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") in ("_", "N_") and isinstance(n.args[0], ast.Constant):
            used.add(n.args[0].value)
po = (root / "apps/po/id.po").read_text()
known = {ast.literal_eval(m) for m in re.findall(r'^msgid (".+")$', po, re.M)}
missing, unused = used - known, known - used
for t in sorted(missing):
    print("missing:", t)
for t in sorted(unused):
    print("unused:", t)
print(f"{len(used)} texts, {len(missing)} missing, {len(unused)} unused")
sys.exit(bool(missing or unused))
