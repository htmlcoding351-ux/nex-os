#!/usr/bin/env python3
"""The sums of NEX Search."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "apps/lib"))
from nexcalc import calculate  # noqa: E402

ID, EN = True, False
CASES = [
    ("12*3", EN, "36"), ("2+3*4", EN, "14"), ("(2+3)*4", EN, "20"), ("7 x 8", ID, "56"), ("10:4", ID, "2,5"), ("2^10", EN, "1,024"), ("-3+5", EN, "2"),
    ("1.500.000 * 2", ID, "3.000.000"), ("1.500 + 1", ID, "1.501"), ("1.500 + 1", EN, "2.5"), ("1,5 + 1", ID, "2,5"), ("1,500 + 1", EN, "1,501"),
    ("1.234,56 + 0", ID, "1.234,56"), ("1,234.56 + 0", EN, "1,234.56"), ("0.1+0.2", EN, "0.3"), ("0,125*2", ID, "0,25"), ("007+1", EN, "8"),
    ("20% dari 150.000", ID, "30.000"), ("20% of 50", EN, "10"), ("150.000 - 20%", ID, "120.000"), ("100 + 11%", ID, "111"), ("50%*8", EN, "4"),
    ("akar 144", ID, "12"), ("sqrt(2)", EN, "1.4142135624"), ("sin(30)", EN, "0.5"), ("2*pi", EN, "6.2831853072"), ("1/3", EN, "0.3333333333"),
    ("5 km ke m", ID, "5.000 m"), ("1 mile to km", EN, "1.609344 km"), ("100 c ke f", ID, "212 F"), ("0 k to c", EN, "-273.15 C"), ("2 jam ke menit", ID, "120 menit"), ("1,5 kg ke gram", ID, "1.500 gram"),
    ("5 km ke kg", ID, None), ("laporan 2024", ID, None), ("2024", ID, None), ("1/0", EN, None), ("9^9^9^9", EN, None), ("firefox", EN, None), ("", EN, None),
    ("__import__('os').system('id') 1", EN, None), ("sqrt(-1)", EN, None), ("(-8)^0.5", EN, None), ("2**3", EN, "8"), ("1" * 300, EN, None), ("(" * 150 + "1", EN, None), ("2026-12-31", ID, "1.983"), ("9^999*9^999", EN, None),
]
bad = 0
for text, comma, want in CASES:
    got = calculate(text, comma)
    got = got and got[0]
    if got != want:
        bad += 1
        print(f"FAIL {text[:60]!r}: {got!r}, not {want!r}")
if calculate("1.500.000 * 2", ID)[1] != "3000000":
    bad += 1
    print("FAIL: the copied number must have no thousands signs")
print("calc:", f"{bad} failed" if bad else "all tests passed")
sys.exit(bool(bad))
