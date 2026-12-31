"""Sums for the search box: "12*3", "20% dari 150.000", "akar 144", "5 km ke mil".

Only numbers, + - * / ^ ( ) and a few names are understood; no code is run.
"""
import ast
import math
import operator
import re

SIGNS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos}
NAMES = {"pi": math.pi, "e": math.e}
CALLS = {"sqrt": math.sqrt, "sin": lambda d: round(math.sin(math.radians(d)), 15), "cos": lambda d: round(math.cos(math.radians(d)), 15),
         "tan": lambda d: round(math.tan(math.radians(d)), 15), "log": math.log10, "ln": math.log}
# Unit: kind and size in the smallest common unit. Temperatures are handled apart.
UNITS = {
    "mm": ("length", .001), "cm": ("length", .01), "m": ("length", 1), "meter": ("length", 1), "km": ("length", 1000), "inch": ("length", .0254), "inci": ("length", .0254),
    "ft": ("length", .3048), "feet": ("length", .3048), "kaki": ("length", .3048), "mile": ("length", 1609.344), "miles": ("length", 1609.344), "mil": ("length", 1609.344),
    "mg": ("mass", .001), "g": ("mass", 1), "gram": ("mass", 1), "ons": ("mass", 100), "kg": ("mass", 1000), "kilo": ("mass", 1000), "kuintal": ("mass", 1e5), "ton": ("mass", 1e6),
    "lb": ("mass", 453.59237), "pound": ("mass", 453.59237), "ml": ("volume", .001), "l": ("volume", 1), "liter": ("volume", 1),
    "m2": ("area", 1), "ha": ("area", 1e4), "hektar": ("area", 1e4), "km2": ("area", 1e6),
    "detik": ("time", 1), "second": ("time", 1), "seconds": ("time", 1), "menit": ("time", 60), "minute": ("time", 60), "minutes": ("time", 60), "jam": ("time", 3600),
    "hour": ("time", 3600), "hours": ("time", 3600), "hari": ("time", 86400), "day": ("time", 86400), "days": ("time", 86400), "minggu": ("time", 604800), "week": ("time", 604800), "weeks": ("time", 604800),
    "kb": ("data", 1e3), "mb": ("data", 1e6), "gb": ("data", 1e9), "tb": ("data", 1e12), "kib": ("data", 1024), "mib": ("data", 1024 ** 2), "gib": ("data", 1024 ** 3), "tib": ("data", 1024 ** 4),
}
WARM = {"c": (1, 0), "celsius": (1, 0), "f": (5 / 9, -32), "fahrenheit": (5 / 9, -32), "k": (1, -273.15), "kelvin": (1, -273.15)}
NUMBER = r"\d[\d.,]*"


def number(text, comma):
    """Read 1.500.000 or 1,5. `comma` says that the decimal sign of the language is a comma."""
    text = text.rstrip(".,")
    dots, commas = text.count("."), text.count(",")
    if dots and commas:
        point = max(".,", key=text.rfind)
    elif dots + commas > 1:
        point = ""
    else:
        sign = "." if dots else ","
        thousands = re.fullmatch(r"[1-9]\d{0,2}[.,]\d{3}", text) and sign == ("." if comma else ",")
        point = "" if thousands else sign
    whole, _sep, rest = text.rpartition(point) if point and point in text else (text, "", "")
    clean = re.sub(r"[.,]", "", whole) + ("." + rest if rest else "")
    if point and re.search(r"[.,]", rest):
        raise ValueError(text)
    return clean


def value(node):
    if isinstance(node, ast.Expression):
        return value(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name) and node.id in NAMES:
        return NAMES[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in SIGNS:
        return SIGNS[type(node.op)](value(node.operand))
    if isinstance(node, ast.BinOp):
        a, b = value(node.left), value(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(b) > 999 or abs(a) > 1e100:
                raise ValueError("too large")
            return a ** b
        if type(node.op) in SIGNS:
            return SIGNS[type(node.op)](a, b)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CALLS and len(node.args) == 1 and not node.keywords:
        return CALLS[node.func.id](value(node.args[0]))
    raise ValueError("not a sum")


def show(x, comma, group=True):
    """The number as people write it in their language."""
    if isinstance(x, complex) or x != x or abs(x) == math.inf:
        raise ValueError("no number")
    if abs(x) >= 1e15 or 0 < abs(x) < 1e-9:
        text = f"{float(x):.10g}"
        return text.replace(".", ",") if comma else text
    if isinstance(x, int):
        text = f"{x:,}"
    else:
        digits = max(0, min(10, 12 - len(str(int(abs(x))))))
        text = f"{x:,.{digits}f}"
        text = text.rstrip("0").rstrip(".") if "." in text else text
        text = "0" if text == "-0" else text
    if not group:
        text = text.replace(",", "")
    return text.translate(str.maketrans(".,", ",.")) if comma else text


def convert(text, comma):
    m = re.fullmatch(rf"(-?)\s*({NUMBER})\s*°?\s*([a-z]+2?)\s+(?:ke|to|in|=)\s+°?\s*([a-z]+2?)", text)
    if not m:
        return None
    x, a, b = float(m[1] + number(m[2], comma)), m[3], m[4]
    if a in WARM and b in WARM:
        result = (x + WARM[a][1]) * WARM[a][0] / WARM[b][0] - WARM[b][1]
    elif a in UNITS and b in UNITS and UNITS[a][0] == UNITS[b][0]:
        result = x * UNITS[a][1] / UNITS[b][1]
    else:
        return None
    return round(result, 10), m[4].upper() if b in ("c", "f", "k") else m[4]


def calculate(text, comma=False):
    """(answer to show, answer to copy), or None when the text is not a sum."""
    text = text.strip().lower().rstrip("= ").replace("×", "*").replace("÷", "/").replace("−", "-").replace(":", "/").replace("²", "^2")
    if len(text) > 200 or not re.search(r"\d", text):
        return None
    try:
        found = convert(text, comma)
        if found:
            return f"{show(found[0], comma)} {found[1]}", show(found[0], comma, False)
        text = re.sub(r"\bakar\b", "sqrt", text)
        text = re.sub(r"\bsqrt\s+(" + NUMBER + ")", r"sqrt(\1)", text)
        text = re.sub(r"(?<=[\d)])\s*x\s*(?=[\d(])", "*", text)
        # 1.500.000 becomes 1500000 before the signs are read
        text = re.sub(NUMBER, lambda m: number(m[0], comma), text)
        plain = r"\d+(?:\.\d+)?"
        text = re.sub(rf"({plain})\s*%\s*(?:dari|of)\s+", r"(\1/100)*", text)
        # 150000 - 20% takes 20% of the 150000, as on a pocket calculator
        text = re.sub(rf"^(.+?)\s*([+-])\s*({plain})\s*%$", r"(\1)*(1\2\3/100)", text)
        text = re.sub(rf"({plain})\s*%", r"(\1/100)", text).replace("^", "**")
        if re.fullmatch(rf"\(?{plain}\)?", text) or "//" in text or not re.fullmatch(r"[\d.+\-*/() a-z]+", text):
            return None  # one number alone is a search, not a sum
        text = re.sub(r"(?<![\d.])0+(?=\d)", "", text)
        x = value(ast.parse(text, mode="eval"))
        if isinstance(x, float) and x.is_integer() and abs(x) < 1e15:
            x = int(x)
        return show(x, comma), show(x, comma, False)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError, RecursionError, MemoryError):
        return None
