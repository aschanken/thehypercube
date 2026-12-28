"""Builds the purpose-made packages for the dep-conflict task as real wheels, then a PEP 503 index.
No build tools needed: a wheel is a zip with METADATA, WHEEL and RECORD."""

import base64
import hashlib
import os
import sys
import zipfile

OUT = sys.argv[1]

PRICING_19 = '''
from decimal import Decimal, ROUND_HALF_EVEN
__version__ = "1.9.0"
def round_money(x):
    # 1.x rounds half to even ("banker's rounding"); fixed to half-up in 2.0
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
def tax(amount, rate):
    return round_money(Decimal(str(amount)) * Decimal(str(rate)))
'''
PRICING_20 = '''
from decimal import Decimal, ROUND_HALF_UP
__version__ = "2.0.0"
def round_money(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
def tax(amount, rate):
    return round_money(Decimal(str(amount)) * Decimal(str(rate)))
'''
PRICING_21 = PRICING_20.replace('"2.0.0"', '"2.1.0"') + '''
SYMBOLS = {"USD": "$", "EUR": "\\u20ac", "GBP": "\\u00a3"}
def currency_format(amount, code="USD"):
    amount = round_money(amount)
    sign = "-" if amount < 0 else ""
    return f"{sign}{SYMBOLS.get(code, code + ' ')}{abs(amount):,.2f}"
'''

REPORT_BASE = '''
__version__ = "{ver}"
def _text(rows):
    if not rows:
        return "(empty report)\\n"
    keys = list(rows[0])
    lines = [" | ".join(keys)] + [" | ".join(str(r.get(k, "")) for k in keys) for r in rows]
    return "\\n".join(lines) + "\\n"
def _pdf(rows):
    body = _text(rows).encode("latin-1", "replace")
    return b"%PDF-1.4\\n% report-kit\\n" + body + b"%%EOF\\n"
'''
REPORT_1X = REPORT_BASE + '''
def render(rows, fmt="text"):
    if fmt == "text":
        return _text(rows)
    if fmt == "pdf":
        return _pdf(rows)
    raise ValueError("unknown fmt " + repr(fmt))
'''
REPORT_15 = REPORT_BASE + '''
def render(rows, format="text"):
    """1.5 renamed the `fmt` argument to `format`."""
    if format == "text":
        return _text(rows)
    if format == "pdf":
        return _pdf(rows)
    raise ValueError("unknown format " + repr(format))
'''
REPORT_20 = REPORT_BASE + '''
def render(rows, format="text"):
    if format == "text":
        return _text(rows)
    if format == "pdf":
        raise ValueError("pdf output was removed in report-kit 2.0; install report-kit-pdf")
    raise ValueError("unknown format " + repr(format))
'''

PACKAGES = [
    ("pricing-core", "pricing_core", "1.9.0", PRICING_19, []),
    ("pricing-core", "pricing_core", "2.0.0", PRICING_20, []),
    ("pricing-core", "pricing_core", "2.1.0", PRICING_21, []),
    ("report-kit", "report_kit", "1.3.0", REPORT_1X.format(ver="1.3.0"), ["pricing-core<2"]),
    ("report-kit", "report_kit", "1.4.0", REPORT_1X.format(ver="1.4.0"), ["pricing-core<2"]),
    ("report-kit", "report_kit", "1.5.0", REPORT_15.format(ver="1.5.0"), ["pricing-core>=2.0,<3"]),
    ("report-kit", "report_kit", "2.0.0", REPORT_20.format(ver="2.0.0"), ["pricing-core>=2.0"]),
]


def rec(name, data):
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    return f"{name},sha256={digest},{len(data)}"


def build(dist, mod, ver, code, requires):
    dist_us = dist.replace("-", "_")
    info = f"{dist_us}-{ver}.dist-info"
    meta = f"Metadata-Version: 2.1\nName: {dist}\nVersion: {ver}\nSummary: {dist} (TheHypercube fixture)\nRequires-Python: >=3.8\n"
    meta += "".join(f"Requires-Dist: {r}\n" for r in requires)
    files = {f"{mod}/__init__.py": code.encode(), f"{info}/METADATA": meta.encode(),
             f"{info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: hypercube\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
             f"{info}/top_level.txt": (mod + "\n").encode()}
    record = "\n".join(rec(n, d) for n, d in files.items()) + f"\n{info}/RECORD,,\n"
    files[f"{info}/RECORD"] = record.encode()
    fname = f"{dist_us}-{ver}-py3-none-any.whl"
    pdir = os.path.join(OUT, "simple", dist)
    os.makedirs(pdir, exist_ok=True)
    path = os.path.join(pdir, fname)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            zi = zipfile.ZipInfo(n, date_time=(2024, 1, 1, 0, 0, 0))
            z.writestr(zi, d)
    return dist, fname, hashlib.sha256(open(path, "rb").read()).hexdigest()


built = [build(*p) for p in PACKAGES]
projects = sorted({b[0] for b in built})
with open(os.path.join(OUT, "simple", "index.html"), "w") as fh:
    fh.write("<!doctype html><html><body>" + "".join(f'<a href="{p}/">{p}</a><br>' for p in projects) + "</body></html>")
for p in projects:
    with open(os.path.join(OUT, "simple", p, "index.html"), "w") as fh:
        fh.write("<!doctype html><html><body>" + "".join(
            f'<a href="{f}#sha256={h}" data-requires-python="&gt;=3.8">{f}</a><br>' for d, f, h in built if d == p)
            + "</body></html>")
print("built", len(built), "wheels")
