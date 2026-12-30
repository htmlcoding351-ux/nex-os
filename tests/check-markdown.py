#!/usr/bin/python3
"""The Markdown reader of NEX Assistant: blocks, and markup that is always valid."""
import os
import random
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../apps/lib"))
from nexmd import inline, parse  # noqa: E402

T = """# Judul
Halo **dunia** dan
baris dua.

1. satu
   lanjut
2) dua
  - anak

> kutip
> lagi

| a | b |
|---|:-:|
| 1 | x\\|y |

---
```bash
ls -la

echo "*a*"
```
```python
print(1)"""
B = parse(T)
assert [b[0] for b in B] == ["head", "text", "item", "item", "item", "quote", "table", "rule", "code", "code"], B
assert B[1][1] == "Halo **dunia** dan\nbaris dua." and B[2] == ("item", 0, "1.", "satu\nlanjut") and B[4][1:3] == (1, "•")
assert B[6][1] == [["a", "b"], ["1", "x|y"]] and B[8] == ("code", "bash", 'ls -la\n\necho "*a*"', True) and B[9][3] is False
assert parse("1. x\n   ```sh\n   ls\n     a\n   ```")[1][2] == "ls\n  a"
for text, want in (("**a** *b* `<c>*d*`", '<b>a</b> <i>b</i> <span font_family="monospace">&lt;c&gt;*d*</span>'), ("2 * 3 * 4 < 5 & snake_case_name", "2 * 3 * 4 &lt; 5 &amp; snake_case_name"),
                   ("[x](https://a.b/?a=1&b=2)", '<a href="https://a.b/?a=1&amp;b=2">x</a>'), ("[x](javascript:1)", "[x](javascript:1)"), ("**a `b`**", '<b>a <span font_family="monospace">b</span></b>')):
    assert inline(text) == want, (text, inline(text))
random.seed(1)
for _ in range(20000):
    s = "".join(random.choice(["*", "**", "_", "__", "~~", "`", "``", "[", "](https://a.b)", "https://x.y/", "<b>", "&", '"', "a", " ", "\\", "\n", "\0", "1"]) for _ in range(random.randint(1, 14)))
    try:
        ET.fromstring(f"<x>{inline(s)}</x>")
    except ET.ParseError as e:
        sys.exit(f"invalid markup for {s!r}: {inline(s)!r} ({e})")
    parse(s)
print("markdown: all tests passed")
