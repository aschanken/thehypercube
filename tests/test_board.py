"""The control room's screens load without an error. The design board feeds the real app from fixtures
(docs/design/board), so every screen can be opened headless with no server behind it. Skipped where there is no
browser to open them in."""

from __future__ import annotations

import functools
import http.server
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = "hypercube/control/static/index.html?fixtures"
SCREENS = ["#/", "#/archive", "#/archive?lens=matrix", "#/archive?lens=ledger", "#/archive?lens=attempts", "#/launch", "#/guide", "#/dock",
           "#/room/calc-web"]


@pytest.fixture(scope="module")
def site():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT))
    handler.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # playwright is installed and its browser is not
            pytest.skip(f"no browser to open the screens in: {str(e).splitlines()[0]}")
        yield b
        b.close()


@pytest.mark.parametrize("screen", SCREENS)
def test_screen_loads_clean(site, browser, screen):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(f"{site}/{APP}{screen}")
    page.wait_for_selector("main#main", timeout=10000)
    page.wait_for_timeout(1200)
    text = page.inner_text("main#main")
    faults = page.locator(".state--error").count()
    page.close()
    assert not errors, errors
    assert not faults, text   # a screen whose data call failed says so in a fault plate
    assert len(text.strip()) > 40


def test_home_readout_is_the_cubes_own(site, browser):
    """The Archive's readout once overwrote the Cube's: the Cube's must keep its three-column grid."""
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(f"{site}/{APP}#/")
    page.wait_for_selector(".roomrow", timeout=10000)
    page.hover(".roomrow")
    page.wait_for_selector(".readout", timeout=5000)
    display, position = page.evaluate("(() => { const s = getComputedStyle(document.querySelector('.readout')); return [s.display, s.position]; })()")
    page.close()
    assert display == "grid" and position != "sticky"
