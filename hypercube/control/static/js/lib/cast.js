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

const OPTS = { controls: false, theme: 'hypercube', terminalFontFamily: '"JetBrains Mono", ui-monospace, Menlo, Consolas, monospace', terminalLineHeight: 1.3, preload: true, autoPlay: false, poster: 'npt:0' };

// A screen showing one recording. `seek(c)` takes seconds on the recording's own clock; calls made while the
// terminal is still drawing collapse into the latest one, so a fast scrub never queues up behind itself.
export async function mountRecording(el, text, { cols, rows, fit = 'width' }) {
  const AP = await loadPlayer();
  const player = AP.create({ data: text }, el, { ...OPTS, cols, rows, fit });
  let busy = false, want = null, at = -1, dead = false;
  const pump = async () => {
    busy = true;
    while (want != null && !dead) { const c = want; want = null; try { await player.seek(c); at = c; } catch { /* a seek past either end */ } }
    busy = false;
  };
  return {
    seek(c) { c = Math.max(0, c); if (Math.abs(c - at) < 0.02 && want == null) return; want = c; if (!busy) pump(); },
    dispose() { dead = true; try { player.dispose(); } catch { /* already gone */ } },
  };
}

// A screen following a recording that is still being made (a console run in progress).
export async function mountLive(el, id, { cols, rows, fit = 'width' }, onEnd) {
  const AP = await loadPlayer();
  const player = AP.create({ driver: 'eventsource', url: api.resolve(`/api/runs/${encodeURIComponent(id)}/console/stream`), bufferTime: 0.2 }, el, { ...OPTS, cols, rows, fit, autoPlay: true });
  player.addEventListener('ended', () => onEnd && onEnd());
  return { seek() {}, dispose() { try { player.dispose(); } catch { /* already gone */ } } };
}
