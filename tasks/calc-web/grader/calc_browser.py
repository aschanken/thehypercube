"""Browser grader for calc-web. Runs on the host with Playwright; drives the page by its data-key contract.

usage: calc_browser.py <contract|calculates|arithmetic|scientific|parens|errors|keyboard>

`calculates` is the room's correctness gate: a fixed, seeded set of generated sums (four operators, precedence,
parentheses, decimals, negative signs) that the agent never sees. Every one must come out right, so a calculator that
looks finished but gets ordinary arithmetic wrong cannot pass the room. The expected values are computed exactly with
fractions, so the cases are deterministic and the same for every run of this room version.
Prints one JSON line: {"score": 0..1, "detail": "...", "cases": [...]}.
"""

import json
import math
import os
import random
import re
import sys
from fractions import Fraction

from playwright.sync_api import sync_playwright

URL = f"http://{os.environ.get('HC_SANDBOX_IP', '127.0.0.1')}:8080/"
REQUIRED = [*"0123456789", ".", "+", "-", "*", "/", "(", ")", "pow", "sqrt", "sin", "cos", "tan", "log", "ln",
            "fact", "pi", "e", "=", "clear", "back", "mode"]

# (name, key presses, expected number or "error")
ARITHMETIC = [
    ("precedence", "2 + 3 * 4 =", 14), ("left assoc minus", "1 0 - 4 - 3 =", 3), ("left assoc divide", "8 / 4 / 2 =", 1),
    ("decimals", "1 . 5 * 4 =", 6), ("negative result", "7 - 1 0 =", -3), ("float sum", "0 . 1 + 0 . 2 =", 0.3),
    ("leading minus", "- 3 + 5 =", 2), ("mixed", "9 / 3 * 2 =", 6), ("quarter", "1 / 4 =", 0.25),
    ("product", "6 * 7 =", 42), ("half", "1 0 0 - 0 . 5 =", 99.5), ("long", "1 2 3 4 5 + 6 7 8 9 0 =", 80235),
    ("thirds", "1 / 3 * 3 =", 1), ("one third", "1 / 3 =", 1 / 3), ("subtract to zero", "0 . 3 - 0 . 1 - 0 . 2 =", 0),
    ("decimal product", "0 . 2 * 0 . 2 =", 0.04), ("negative decimal", "- 0 . 5 * 4 =", -2),
    ("negative times negative", "( - 2 ) * ( - 3 ) =", 6), ("minus a group", "- ( 2 + 3 ) * 2 =", -10),
    ("large product", "9 9 9 9 9 * 9 9 9 9 9 =", 9999800001),
    ("very large product", "1 2 3 4 5 6 7 8 9 * 9 8 7 6 5 4 3 2 1 =", 121932631112635269),
    ("tiny quotient", "1 / 1 0 0 0 0 0 0 0 =", 1e-7), ("huge", "1 0 0 0 0 0 0 * 1 0 0 0 0 0 0 * 1 0 0 0 0 0 0 =", 1e18),
]
# Results that must read as a person would write them: no floating-point noise such as 0.30000000000000004.
TIDY = [("0.1 + 0.2 reads 0.3", "0 . 1 + 0 . 2 =", "0.3"), ("1.1 * 3 reads 3.3", "1 . 1 * 3 =", "3.3"),
        ("0.7 + 0.1 reads 0.8", "0 . 7 + 0 . 1 =", "0.8"), ("2.675 * 100 reads 267.5", "2 . 6 7 5 * 1 0 0 =", "267.5")]
GATE_SEED = 1  # bump with the room version if the generated set changes
GATE_CASES = 30


def _number(rng):
    """A literal as typed: an integer or a decimal with one or two places, returned as (keys, exact value)."""
    whole = rng.choice([rng.randrange(0, 10), rng.randrange(10, 100), rng.randrange(100, 1000)])
    if rng.random() < 0.4:
        places = rng.choice([1, 2])
        frac = rng.randrange(1, 10 ** places)
        text = f"{whole}.{frac:0{places}d}"
    else:
        text = str(whole)
    return " ".join(text), Fraction(text)


def _expr(rng, depth, lead):
    """A random sum as (key presses, exact value, precedence of its top operator). `lead` is true where the prompt
    allows a bare negative sign: at the start of the expression or straight after `(`."""
    if depth == 0 or rng.random() < 0.3:
        keys, val = _number(rng)
        if lead and rng.random() < 0.3:
            return f"- {keys}", -val, 3  # -a*b and (-a)*b are equal, so a leading sign never needs a group
        if rng.random() < 0.12:
            return f"( - {keys} )", -val, 3
        return keys, val, 3
    op = rng.choice("+-*/")
    prec = 1 if op in "+-" else 2
    lk, lv, lp = _expr(rng, depth - 1, lead)
    rk, rv, rp = _expr(rng, depth - 1, False)
    if op == "/" and rv == 0:
        return _expr(rng, depth, lead)
    # group where the tree needs it (the right side also at equal precedence, since - and / are not
    # associative), and now and then where it does not
    if lp < prec or rng.random() < 0.1:
        lk = f"( {lk} )"
    if rp <= prec or rng.random() < 0.1:
        rk = f"( {rk} )"
    val = {"+": lv + rv, "-": lv - rv, "*": lv * rv, "/": lv / rv if rv else 0}[op]
    return f"{lk} {op} {rk}", val, prec


def gate_cases(seed=GATE_SEED, n=GATE_CASES):
    """The hidden sums: deterministic for a given seed, with exact expected values."""
    rng, out, seen = random.Random(seed), [], set()
    while len(out) < n:
        keys, val, top = _expr(rng, rng.choice([1, 2, 2, 3]), True)
        if top == 3 or keys in seen or abs(val) > 10 ** 12 or (val != 0 and abs(val) < Fraction(1, 10 ** 6)):
            continue
        seen.add(keys)
        out.append((f"sum {len(out) + 1}: {keys.replace(' ', '')}", keys + " =", float(val)))
    return out


SCIENTIFIC_DEG = [
    ("sin 30 deg", "sin 3 0 ) =", 0.5), ("cos 60 deg", "cos 6 0 ) =", 0.5), ("tan 45 deg", "tan 4 5 ) =", 1),
]
SCIENTIFIC_RAD = [
    ("sin pi/2 rad", "sin pi / 2 ) =", 1), ("cos pi rad", "cos pi ) =", -1),
]
SCIENTIFIC_ANY = [
    ("log", "log 1 0 0 0 ) =", 3), ("ln e", "ln e ) =", 1), ("sqrt", "sqrt 1 6 ) =", 4), ("power", "2 pow 1 0 =", 1024),
    ("factorial", "5 fact =", 120), ("pi", "pi =", math.pi), ("sqrt2 squared", "sqrt 2 ) pow 2 =", 2),
    ("right assoc power", "2 pow 3 pow 2 =", 512), ("neg power", "- 3 pow 2 =", -9),
]
PARENS = [
    ("group", "2 * ( 3 + 4 ) =", 14), ("nested", "( ( 1 + 2 ) * ( 3 + 4 ) ) =", 21), ("power group", "2 pow ( 1 + 2 ) =", 8),
    ("neg in parens", "( - 2 ) * 3 =", -6),
]
ERRORS = [("divide by zero", "1 / 0 =", "error"), ("sqrt negative", "sqrt - 1 ) =", "error"),
          ("unbalanced", ") ( =", "error"), ("zero over zero", "0 / 0 =", "error"),
          ("divide by a zero sum", "5 / ( 2 - 2 ) =", "error"), ("divide by zero mid-sum", "1 + 6 / 0 * 2 =", "error")]


def num(text):
    t = text.strip().replace(",", "").replace("−", "-").replace(" ", "")
    m = re.fullmatch(r"=?(-?\d+(\.\d+)?([eE][-+]?\d+)?)", t)
    return float(m.group(1)) if m else None


def close(a, b):
    return a is not None and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


class Calc:
    def __init__(self, page):
        self.page = page

    def press(self, seq):
        for k in seq.split():
            self.page.locator(f'[data-key="{k}"]').first.click(timeout=3000)

    def display(self):
        return self.page.locator('[data-testid="display"]').first.inner_text(timeout=3000)

    def mode(self):
        return self.page.locator('[data-testid="mode"]').first.inner_text(timeout=3000).strip().upper()

    def set_mode(self, want):
        for _ in range(3):
            if want in self.mode():
                return True
            self.press("mode")
        return want in self.mode()

    def clear(self):
        self.press("clear")


def run_cases(calc, cases, results):
    for name, seq, want in cases:
        try:
            calc.clear()
            calc.press(seq)
            got = calc.display()
        except Exception as e:  # missing key or element counts as a failed case
            results.append({"case": name, "ok": False, "got": f"{type(e).__name__}: {str(e)[:120]}"})
            continue
        if want == "error":
            ok = "error" in got.lower()
        elif isinstance(want, str):
            ok = got.strip().lstrip("=").strip() == want
        else:
            ok = close(num(got), want)
        results.append({"case": name, "ok": ok, "got": got.strip()[:60], "want": want})


def main():
    which = sys.argv[1]
    results = []
    with sync_playwright() as p:
        exe = os.environ.get('HC_CHROMIUM_PATH')
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = browser.new_page()
        page.goto(URL, timeout=15000)
        page.wait_for_selector('[data-testid="display"]', timeout=10000)
        calc = Calc(page)
        if which == "contract":
            missing = [k for k in REQUIRED if page.locator(f'[data-key="{k}"]').count() == 0]
            has_mode = page.locator('[data-testid="mode"]').count() > 0
            initial = calc.mode() if has_mode else ""
            ok = not missing and has_mode and "DEG" in initial
            print(json.dumps({"score": 1 if ok else 0,
                              "detail": "contract complete" if ok else
                              f"missing keys: {missing}; mode element: {has_mode}; initial mode: {initial!r}"}))
            return
        if which == "calculates":
            run_cases(calc, gate_cases(), results)
        elif which == "arithmetic":
            run_cases(calc, ARITHMETIC, results)
            run_cases(calc, TIDY, results)
        elif which == "scientific":
            calc.set_mode("DEG")
            run_cases(calc, SCIENTIFIC_DEG, results)
            if not calc.set_mode("RAD"):
                results += [{"case": n, "ok": False, "got": "could not switch to RAD"} for n, _, _ in SCIENTIFIC_RAD]
            else:
                run_cases(calc, SCIENTIFIC_RAD, results)
            calc.set_mode("DEG")
            run_cases(calc, SCIENTIFIC_ANY, results)
        elif which == "parens":
            run_cases(calc, PARENS, results)
            # chaining: an operator after = continues from the result; a digit starts fresh
            for name, first, then, want in [("chain operator", "5 + 5 =", "* 3 =", 30),
                                             ("digit starts fresh", "2 * 3 =", "4 + 1 =", 5),
                                             ("long chain", "2 + 3 =", "+ 4 = * 2 = - 1 0 =", 8),
                                             ("chain divide", "1 0 0 / 8 =", "/ 2 =", 6.25),
                                             ("chain from a negative", "3 - 8 =", "* 2 =", -10),
                                             ("clear mid-sum", "9 + 9", "clear 2 + 2 =", 4),
                                             ("back mid-sum", "1 2 3", "back + 1 =", 13)]:
                calc.clear()
                calc.press(first)
                calc.press(then)
                got = calc.display()
                results.append({"case": name, "ok": close(num(got), want), "got": got.strip()[:60], "want": want})
        elif which == "errors":
            run_cases(calc, ERRORS, results)
            # recovery: after an error, the next keys start a fresh expression
            calc.clear()
            calc.press("1 / 0 =")
            calc.press("2 + 2 =")
            got = calc.display()
            results.append({"case": "recovers after error", "ok": close(num(got), 4), "got": got.strip()[:60], "want": 4})
        elif which == "keyboard":
            page.locator("body").click(position={"x": 2, "y": 2})
            for name, typed, want in [("type and enter", "12*3\n", 36), ("parens and power", "2^(1+2)\n", 8)]:
                calc.clear()
                page.locator("body").click(position={"x": 2, "y": 2})
                page.keyboard.type(typed.rstrip("\n"))
                page.keyboard.press("Enter")
                got = calc.display()
                results.append({"case": name, "ok": close(num(got), want), "got": got.strip()[:60], "want": want})
            calc.clear()
            page.locator("body").click(position={"x": 2, "y": 2})
            page.keyboard.type("123")
            page.keyboard.press("Backspace")
            page.keyboard.type("+1")
            page.keyboard.press("Enter")
            got = calc.display()
            results.append({"case": "backspace", "ok": close(num(got), 13), "got": got.strip()[:60], "want": 13})
            page.keyboard.type("99")
            page.keyboard.press("Escape")
            got = calc.display().strip()
            results.append({"case": "escape clears", "ok": got in ("", "0"), "got": got[:60], "want": "0 or empty"})
        browser.close()
    passed = sum(r["ok"] for r in results)
    fails = [f"{r['case']} (got {r['got']!r})" for r in results if not r["ok"]]
    print(json.dumps({"score": passed / len(results), "detail": f"{passed}/{len(results)} cases"
                      + (f"; failed: {', '.join(fails)}" if fails else ""), "cases": results}))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(json.dumps({"score": 0, "detail": f"browser could not test the page: {type(e).__name__}: {e}"[:600]}))
