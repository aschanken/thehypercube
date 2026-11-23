"""Browser grader for calc-web. Runs on the host with Playwright; drives the page by its data-key contract.

usage: calc_browser.py <contract|arithmetic|scientific|parens|errors|keyboard>
Prints one JSON line: {"score": 0..1, "detail": "...", "cases": [...]}.
"""

import json
import math
import os
import re
import sys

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
]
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
          ("unbalanced", ") ( =", "error")]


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
        ok = ("error" in got.lower()) if want == "error" else close(num(got), want)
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
        if which == "arithmetic":
            run_cases(calc, ARITHMETIC, results)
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
                                             ("digit starts fresh", "2 * 3 =", "4 + 1 =", 5)]:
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
