// The control room's one door to the server. Every view talks to `api`; nothing else calls fetch.
// With ?fixtures (or under /design/) the same surface is served from static/design/fixtures by fixtures.js,
// including timed event streams, so the comps are the real views.
import { fixtureApi } from './fixtures.js';

const params = new URLSearchParams(location.search);
export const FIXTURES = params.has('fixtures');

const get = async (path) => {
  const r = await fetch(path, { credentials: 'same-origin' });
  if (r.status === 401) { location.hash = '#/airlock'; throw new Error('signed out'); }
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}: ${path}`);
  return r.json();
};
const send = async (method, path, body) => {
  const r = await fetch(path, { method, credentials: 'same-origin', headers: { 'content-type': 'application/json' }, body: body == null ? undefined : JSON.stringify(body) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `${r.status} ${r.statusText}`);
  return r.json();
};
const qs = (o) => { const p = new URLSearchParams(); Object.entries(o || {}).forEach(([k, v]) => v != null && v !== '' && p.set(k, v)); const s = p.toString(); return s ? `?${s}` : ''; };

// Events arrive faster than frames (bursts of 50 a second, replays at 64x). Every stream is pumped once per
// animation frame: handlers get an array, and the DOM is touched at most once per frame.
export function framePump(onBatch) {
  let q = [], raf = 0, closed = false;
  const flush = () => { raf = 0; if (closed || !q.length) return; const b = q; q = []; onBatch(b); };
  return {
    push(type, data, backlog) { q.push({ type, data, backlog }); if (!raf) raf = requestAnimationFrame(flush); },
    pushNow(batch) { if (!closed) onBatch(batch); },
    close() { closed = true; cancelAnimationFrame(raf); },
  };
}

const RUN_EVENTS = ['hello', 'phase', 'action.start', 'action.end', 'file', 'say', 'tool', 'usage', 'resource', 'host', 'budget', 'trap', 'tripwire', 'shot', 'result', 'end'];
function sse(url, types, onBatch) {
  const pump = framePump(onBatch);
  let es;
  const open = (u) => {
    es = new EventSource(u, { withCredentials: true });
    types.forEach((t) => es.addEventListener(t, (e) => pump.push(t, JSON.parse(e.data))));
    es.onerror = () => pump.push('_error', {});
  };
  open(url);
  return { pump, reopen(u) { es.close(); open(u); }, close() { es.close(); pump.close(); } };
}

const realApi = {
  session: () => get('/api/session'),
  tasks: () => get('/api/tasks'),
  task: (id) => get(`/api/tasks/${id}`),
  runs: (q) => get(`/api/runs${qs(q)}`),
  run: (id) => get(`/api/runs/${id}`),
  steps: (id) => get(`/api/runs/${id}/steps`),
  tape: async (id) => (await get(`/api/runs/${id}/tape`)).marks,
  tapes: async (ids) => Object.fromEntries(await Promise.all(ids.map(async (id) => [id, (await get(`/api/runs/${id}/tape`).catch(() => ({ marks: [] }))).marks]))),
  labels: () => get('/api/labels'),
  campaigns: () => get('/api/campaigns'),
  campaign: (id) => get(`/api/campaigns/${id}`),
  launch: (cfg) => send('POST', '/api/campaigns', cfg),
  stop: (id) => send('POST', `/api/campaigns/${id}/stop`),
  forecast: (q) => get(`/api/forecast${qs({ tasks: (q.tasks || []).join(','), label: q.label, repeat: q.repeat })}`),
  presets: () => get('/api/presets'),
  validate: (cfg) => send('POST', '/api/campaigns/validate', cfg),
  console: (id) => get(`/api/campaigns/${id}/console`),
  reports: () => get('/api/reports'),
  writeReport: (body) => send('POST', '/api/reports', body),
  reportUrl: (key) => `report/index.html?key=${encodeURIComponent(key)}`,
  login: (key) => send('POST', '/api/login', { key }),
  stream: (onBatch) => sse('/api/stream', ['hello', 'campaign', 'run', 'pulse'], onBatch),
  runLive(id, { replay = false, speed = 1 } = {}, onBatch) {
    const url = (s) => `/api/runs/${id}/live${qs({ replay: replay ? 1 : 0, speed: s })}`;
    const s = sse(url(speed), RUN_EVENTS, onBatch);
    return { close: s.close, setSpeed(n) { speed = n; s.reopen(url(n)); }, pause() {}, seek() {}, canSeek: false };
  },
  // the intercom: POST /api/operator/{sid} with {text, form}; an event stream that ends with `done`
  operator(sid, text, form, onEvent) {
    const ctl = new AbortController();
    fetch(`/api/operator/${sid}`, { method: 'POST', credentials: 'same-origin', signal: ctl.signal, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text, form }) })
      .then(async (r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
        const rd = r.body.getReader(), dec = new TextDecoder();
        let buf = '';
        for (;;) {
          const { value, done } = await rd.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          let i;
          while ((i = buf.indexOf('\n\n')) >= 0) {
            const blk = buf.slice(0, i); buf = buf.slice(i + 2);
            const type = /^event: (.*)$/m.exec(blk)?.[1], data = /^data: (.*)$/m.exec(blk)?.[1];
            if (type) onEvent({ type, ...(data ? JSON.parse(data) : {}) });
          }
        }
      }).catch((e) => { if (e.name !== 'AbortError') { onEvent({ type: 'error', message: String(e.message || e) }); onEvent({ type: 'done', is_error: true }); } });
    return { close: () => ctl.abort() };
  },
};

export const api = FIXTURES ? fixtureApi(framePump, params) : realApi;
