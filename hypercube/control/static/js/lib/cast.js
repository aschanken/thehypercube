// The terminal behind the console: asciinema's player (vendored), with its own controls switched off.
// The control room keeps the clock; this file only knows how to put the screen at a moment in time.
// The player is loaded the first time a console is opened, never on a page that shows none.
import { api } from './api.js';

let loading = null;
export function loadPlayer() {
  if (window.AsciinemaPlayer) return Promise.resolve(window.AsciinemaPlayer);
  loading ||= new Promise((ok, fail) => {
    const s = document.createElement('script');
    s.src = 'vendor/asciinema-player-3.19.0.min.js';
    s.onload = () => (window.AsciinemaPlayer ? ok(window.AsciinemaPlayer) : fail(new Error('the terminal did not load')));
    s.onerror = () => { loading = null; fail(new Error('the terminal did not load')); };
    document.head.append(s);
  });
  return loading;
}

// What a run's console is (recorded or reenacted, its size, how it lines up with the tape) and the recording
// itself. Both are kept for the life of the page: scrubbing ten attempts should fetch each once.
const metas = new Map(), casts = new Map();
export const consoleMeta = (id, fresh) => { if (fresh || !metas.has(id)) metas.set(id, api.runConsole(id).catch((e) => { metas.delete(id); throw e; })); return metas.get(id); };
export const consoleCast = (id, fresh) => { if (fresh || !casts.has(id)) casts.set(id, api.runCast(id).catch((e) => { casts.delete(id); throw e; })); return casts.get(id); };

// The player sizes its font from a measured character width. Where the browser rounds glyphs differently at the
// size it lands on (font hinting, a font that arrives late), the screen can come out a little wider or taller
// than its glass and lose the ends of its lines. This keeps it inside: it shrinks the screen by exactly the
// overshoot, and only ever shrinks. `both` checks height too (the viewport); the wall monitor only checks width.
function keepInside(el, both) {
  let frame = 0;
  const check = () => {
    frame = 0;
    const t = el.querySelector('.ap-term');
    if (!t || !t.offsetWidth) return;
    const k = Math.min(1, el.clientWidth / t.offsetWidth, both ? el.clientHeight / t.offsetHeight : 1);
    t.style.transform = k < 0.999 ? `scale(${k})` : '';
    t.style.transformOrigin = 'left top';
    if (both && k < 0.999) {               // a shrunk screen would hang from its top left corner: set it in the middle of the glass
      const a = el.getBoundingClientRect(), c = t.getBoundingClientRect();
      const dx = a.left + a.width / 2 - (c.left + c.width / 2), dy = a.top + a.height / 2 - (c.top + c.height / 2);
      if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5) t.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px) scale(${k})`;
    }
  };
  const later = () => { if (!frame) frame = requestAnimationFrame(check); };
  const ro = new ResizeObserver(later);
  ro.observe(el);
  const watch = () => { const t = el.querySelector('.ap-term'); if (t) ro.observe(t); later(); };
  const mo = new MutationObserver(watch);
  mo.observe(el, { childList: true, subtree: true });
  document.fonts?.ready.then(later);
  watch();
  return () => { ro.disconnect(); mo.disconnect(); cancelAnimationFrame(frame); };
}
const fontReady = () => (document.fonts?.load ? document.fonts.load('16px "JetBrains Mono"').catch(() => null) : null);

const OPTS = { controls: false, theme: 'hypercube', terminalFontFamily: '"JetBrains Mono", ui-monospace, Menlo, Consolas, monospace', terminalLineHeight: 1.3, preload: true, autoPlay: false, poster: 'npt:0' };

// A screen showing one recording. `seek(c)` takes seconds on the recording's own clock; calls made while the
// terminal is still drawing collapse into the latest one, so a fast scrub never queues up behind itself.
export async function mountRecording(el, text, { cols, rows, fit = 'width' }) {
  const AP = await loadPlayer();
  await fontReady();                       // measure the real font, not the one standing in for it
  const player = AP.create({ data: text }, el, { ...OPTS, cols, rows, fit });
  const unguard = keepInside(el, fit === 'both');
  let busy = false, want = null, at = -1, dead = false;
  const pump = async () => {
    busy = true;
    while (want != null && !dead) { const c = want; want = null; try { await player.seek(c); at = c; } catch { /* a seek past either end */ } }
    busy = false;
  };
  return {
    seek(c) { c = Math.max(0, c); if (Math.abs(c - at) < 0.02 && want == null) return; want = c; if (!busy) pump(); },
    dispose() { dead = true; unguard(); try { player.dispose(); } catch { /* already gone */ } },
  };
}

// A screen following a recording that is still being made (a console run in progress).
export async function mountLive(el, id, { cols, rows, fit = 'width' }, onEnd) {
  const AP = await loadPlayer();
  await fontReady();
  const player = AP.create({ driver: 'eventsource', url: api.resolve(`/api/runs/${encodeURIComponent(id)}/console/stream`), bufferTime: 0.2 }, el, { ...OPTS, cols, rows, fit, autoPlay: true });
  player.addEventListener('ended', () => onEnd && onEnd());
  const unguard = keepInside(el, fit === 'both');
  return { seek() {}, dispose() { unguard(); try { player.dispose(); } catch { /* already gone */ } } };
}
