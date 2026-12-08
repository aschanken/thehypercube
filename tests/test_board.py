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


def test_the_idle_shuffle_loses_no_room_and_takes_itself_back(site, browser):
    """The structure shifts while idle: rows and columns of rooms slide along their rails into the vacancies, up to
    three at once. Whatever it does, every room must still be there exactly once, each must travel in a straight
    line into slots that were empty, the slot kept for a docked room must stay empty, and taking the shifts back
    last first must leave every room where the order put it."""
    page = browser.new_page()
    page.goto(f"{site}/{APP}#/guide")
    out = page.evaluate("""async () => {
      const { lattice } = await import('/hypercube/control/static/js/lib/lattice.js');
      const bad = []; let shifts = 0, together = 0, lifts = 0;
      let seed = 7; const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
      for (const n of [5, 14, 18, 25, 40]) {
        const L = lattice(n), ids = [...Array(n).keys()].map((i) => 'r' + i);
        for (let trial = 0; trial < 60; trial++) {
          let cells = L.arrange(ids); const busy = new Set(trial % 2 ? [L.DOCKS[0].from] : []);
          for (const b of busy) cells[b] = null;
          const start = cells.join(), count = cells.filter((x) => x != null).length, done = [];
          for (let i = 0; i < 8; i++) {
            const m = L.shift(cells, busy, done[done.length - 1], rnd); if (!m) break;
            shifts++; if (m.trains.length > 1) together++;
            const rooms = m.cells.filter((x) => x != null);
            if (rooms.length !== count || new Set(rooms).size !== count) bad.push(`${n}: a room was lost or doubled`);
            for (const b of busy) if (m.cells[b] != null) bad.push(`${n}: a shift filled a docked room's slot`);
            for (const t of m.trains) { if (t.lift) lifts++; for (const mv of t.moves) {
              const a = L.xyz(mv.from), b = L.xyz(mv.to), d = a.map((v, k) => Math.abs(v - b[k]));
              if (cells[mv.from] !== mv.room || m.cells[mv.to] !== mv.room) bad.push(`${n}: a move names the wrong room`);
              if (d[0] + d[1] + d[2] !== t.by || Math.max(...d) !== t.by) bad.push(`${n}: a room left its rail`);
            } }
            cells = m.cells; done.push(m);
          }
          while (done.length) { const u = L.undo(cells, done.pop()); if (!u) { bad.push(`${n}: a shift could not be taken back`); break; } cells = u.cells; }
          if (cells.join() !== start) bad.push(`${n}: the rooms did not come home`);
        }
      }
      return { bad: [...new Set(bad)], shifts, together, lifts };
    }""")
    page.close()
    assert out["bad"] == [], out["bad"]
    assert out["shifts"] > 1000 and out["together"] > 100 and out["lifts"] > 100, out


def test_the_hold_pop_up_keeps_its_text_inside_in_every_browser(site, browser):
    """The top bar never wraps, and the Hold pop-up hangs inside it. Its sentences once wrapped only because Chrome
    reads `text-wrap: pretty` on a paragraph as a reason to wrap again; Firefox and Safari did not, and the text ran
    out of the card. Laid out the way those browsers do it, nothing in the pop-up may be wider than the pop-up."""
    for width in (1440, 390):
        page = browser.new_page(viewport={"width": width, "height": 800})
        page.goto(f"{site}/{APP}#/")
        page.wait_for_selector(".holdbtn", timeout=10000)
        page.add_style_tag(content="p, h1, h2, h3 { text-wrap-mode: inherit !important; text-wrap-style: auto !important; }")
        page.click(".holdbtn")
        page.wait_for_selector(".holdpop", timeout=5000)
        page.wait_for_timeout(300)
        out = page.evaluate("""() => { const pop = document.querySelector('.holdpop'), box = pop.getBoundingClientRect(), vw = document.documentElement.clientWidth;
          const wide = [...pop.querySelectorAll('*')].filter((el) => { const r = el.getBoundingClientRect(); return r.width && (r.right > box.right + 1 || r.left < box.left - 1 || (getComputedStyle(el).display !== 'inline' && el.scrollWidth > el.clientWidth + 1)); }).map((el) => el.textContent.trim().slice(0, 40));
          return { wide, off: box.left < 0 || box.right > vw + 1 }; }""")
        page.close()
        assert out == {"wide": [], "off": False}, (width, out)
