// The control room's one door to the server. Every view talks to `api`; nothing else calls fetch.
// With ?fixtures the same surface is served from docs/design/board/fixtures by fixtures.js (the design board),
// including timed event streams, so the comps are the real views.
import { fixtureApi } from './fixtures.js';

const params = new URLSearchParams(location.search);
export const FIXTURES = params.has('fixtures');

// Every address is relative to the page, so the control room works at / or under any path (/hypercube/).
const rel = (path) => (typeof path === 'string' && path.startsWith('/') && !path.startsWith('//') ? path.slice(1) : path);
const get = async (path) => {
  const r = await fetch(rel(path), { credentials: 'same-origin' });
  if (r.status === 401) { location.hash = '#/airlock'; throw new Error('signed out'); }
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}: ${path}`);
  return r.json();
};
const send = async (method, path, body) => {
  const raw = body instanceof ArrayBuffer;   // a zip goes as it is
  const r = await fetch(rel(path), { method, credentials: 'same-origin', headers: { 'content-type': raw ? 'application/zip' : 'application/json' }, body: body == null ? undefined : raw ? body : JSON.stringify(body) });
  if (!r.ok) {
    const j = await r.json().catch(() => ({})), d = j.detail;
    const e = new Error((typeof d === 'string' ? d : d?.message) || j.error || j.message || `${r.status} ${r.statusText}`);
    e.status = r.status; e.fields = j.fields || d?.fields || null;      // a 422 from the launch bay names the fields at fault
    e.body = j;                                                         // the Dock reads `exists` and `next` off a refusal
    throw e;
  }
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

const RUN_EVENTS = ['hello', 'phase', 'action.start', 'action.end', 'file', 'say', 'tool', 'usage', 'resource', 'host', 'budget', 'trap', 'tripwire', 'shot', 'result', 'caught_up', 'end'];

// One run's stream. History arrives first (flagged `backlog`, drawn without animation or sound), then
// `caught_up`, then news. If the connection drops before `end`, the store is told (`_lost`) and the stream is
// reopened with a growing delay; a replay resumes from where the page had got to.
function runStream(id, { replay = false, speed = 1, start = 0, at = () => 0 }, onBatch) {
  const pump = framePump(onBatch);
  let es = null, caught = false, ended = false, closed = false, paused = false, tries = 0, timer = 0, met = false;
  const url = (from) => `/api/runs/${encodeURIComponent(id)}/live${qs({ replay: replay ? 1 : 0, speed: replay ? speed : null, start: replay && from > 0 ? Math.floor(from) : null })}`;
  const open = (from) => {
    clearTimeout(timer); es?.close(); caught = false;
    es = new EventSource(rel(url(from)), { withCredentials: true });
    RUN_EVENTS.forEach((t) => es.addEventListener(t, (e) => {
      const d = JSON.parse(e.data);
      if (t === 'hello') { tries = 0; caught = false; met = true; }
      if (t === 'caught_up') { caught = true; pump.push('_caught', d); return; }
      if (t === 'end') { ended = true; es.close(); }
      pump.push(t, d, !caught);
    }));
    es.onerror = () => {
      es.close();
      if (ended || closed || paused) return;
      pump.push('_lost', { tries: ++tries });
      // a stream that never opened may be a run that does not exist: ask once, and stop knocking if so
      if (!met && tries === 1) fetch(rel(`/api/runs/${encodeURIComponent(id)}`), { credentials: 'same-origin' }).then((r) => { if (r.status === 404 && !closed) { closed = true; clearTimeout(timer); pump.push('_missing', {}); } }, () => {});
      timer = setTimeout(() => open(replay ? at() : 0), Math.min(8000, 800 * 2 ** Math.min(tries, 4)));
    };
  };
  open(start);
  return {
    canSeek: replay,
    close() { closed = true; clearTimeout(timer); es?.close(); pump.close(); },
    setSpeed(n) { speed = n; if (replay && !paused) { ended = false; open(at()); } },
    seek(t) { if (replay) { ended = false; paused = false; open(t); } },
    pause(p) { if (!replay) return; paused = p; if (p) { es?.close(); } else { ended = false; open(at()); } },
  };
}
function sse(url, types, onBatch) {
  const pump = framePump(onBatch);
  const es = new EventSource(rel(url), { withCredentials: true });      // the browser reconnects this one by itself
  types.forEach((t) => es.addEventListener(t, (e) => pump.push(t, JSON.parse(e.data))));
  es.onerror = () => pump.push('_lost', {});
  return { close() { es.close(); pump.close(); } };
}

const realApi = {
  session: () => get('/api/session'),
  tasks: () => get('/api/tasks'),
  task: (id) => get(`/api/tasks/${id}`),
  runs: (q) => get(`/api/runs${qs(q)}`),
  run: (id) => get(`/api/runs/${id}`),
  steps: (id, withhold) => get(`/api/runs/${id}/steps${qs({ withhold: withhold ? 1 : null })}`),
  tape: async (id) => (await get(`/api/runs/${id}/tape`)).marks,
  diagnostics: (id, withhold) => get(`/api/runs/${id}/diagnostics${qs({ withhold: withhold ? 1 : null })}`),
  reading: (id) => get(`/api/runs/${id}/reading`),
  thoughts: (id, withhold) => get(`/api/runs/${id}/thoughts${qs({ withhold: withhold ? 1 : null })}`),
  modelCall: (id, n, withhold) => get(`/api/runs/${id}/model/${n}${qs({ withhold: withhold ? 1 : null })}`),
  startBisect: (id) => send('POST', `/api/runs/${id}/timeline`),
  async tapes(ids) {
    const out = {};
    for (let i = 0; i < ids.length; i += 80) Object.entries(await get(`/api/tapes${qs({ ids: ids.slice(i, i + 80).join(',') })}`)).forEach(([k, v]) => { out[k] = v?.marks || []; });
    return out;
  },
  labels: () => get('/api/labels'),
  subjects: () => get('/api/subjects'),
  compare: (a, b) => get(`/api/compare${qs({ a: [].concat(a).join(','), b: [].concat(b).join(',') })}`),   // arms of series sids, pooled
  subjectNames: () => get('/api/subjects/names'),
  setSubjectName: (label, body) => send('PUT', `/api/subjects/names/${encodeURIComponent(label)}`, body),
  dropSubjectName: (label) => send('DELETE', `/api/subjects/names/${encodeURIComponent(label)}`),
  campaigns: () => get('/api/campaigns'),
  campaign: (id) => get(`/api/campaigns/${id}`),
  launch: (cfg) => send('POST', '/api/campaigns', cfg),
  stop: (id) => send('POST', `/api/campaigns/${id}/stop`),
  next: (id) => send('POST', `/api/campaigns/${id}/next`),                // run next: a queued campaign goes to the front of the queue
  callTime: (runId) => send('POST', `/api/runs/${encodeURIComponent(runId)}/call`),   // end the attempt under way now and grade it as it stands
  experiments: () => get('/api/experiments'),                         // paired A/B experiments, newest first
  experiment: (id) => get(`/api/experiments/${encodeURIComponent(id)}`),   // record, both arms, schedule, paired report, compare_route
  hold: () => get('/api/hold'),
  pause: (now) => send('POST', '/api/pause', { now: !!now }),      // hold the cube; `now` cuts the attempt under way off
  resume: () => send('POST', '/api/resume'),
  forecast: (q) => get(`/api/forecast${qs({ tasks: (q.tasks || []).join(','), label: q.label, repeat: q.repeat })}`),
  presets: () => get('/api/presets'),
  validate: (cfg) => send('POST', '/api/campaigns/validate', cfg),
  console: (id) => get(`/api/campaigns/${id}/console`),
  runConsole: (id) => get(`/api/runs/${encodeURIComponent(id)}/console`),
  runCast: async (id) => { const r = await fetch(rel(`/api/runs/${encodeURIComponent(id)}/console.cast`), { credentials: 'same-origin' }); if (!r.ok) throw new Error(`${r.status} ${r.statusText}`); return r.text(); },
  reports: () => get('/api/reports'),
  writeReport: (body) => send('POST', '/api/reports', body),
  report: (key) => get(`/api/reports/${encodeURIComponent(key)}`),
  reportUrl: (key) => `report/index.html?key=${encodeURIComponent(key)}`,
  exportUrl: (key) => `api/reports/${encodeURIComponent(key)}/export`,
  resolve: rel,      // addresses the server hands out (screenshots) start with /api/
  logout: () => send('POST', '/api/logout'),
  savePreset: (name, body) => send('PUT', `/api/presets/${encodeURIComponent(name)}`, body),
  deletePreset: (name) => send('DELETE', `/api/presets/${encodeURIComponent(name)}`),
  // the Dock: added rooms, custom presets and agents. A room or an agent is addressed by its kind's route;
  // an agent's install is its own word where a room's is `prove`.
  dock: () => get('/api/dock'),
  approveNeeds: (id) => send('POST', `/api/rooms/${encodeURIComponent(id)}/needs`),   // the person's click: fetch what the room lists
  addZip: (buf, replace) => send('POST', `/api/rooms/zip${replace ? '?replace=1' : ''}`, buf),   // a zip of a room: raw bytes
  addFile: (kind, text, replace) => send('POST', `/api/${kind}s`, { text, replace: !!replace }),
  // an agent's install may say where to try it and whether to build its kit first: {model_server?, build?}
  install: (kind, id, body) => send('POST', `/api/${kind}s/${encodeURIComponent(id)}/${kind === 'room' ? 'prove' : 'install'}`, body || {}),
  agents: () => get('/api/agents'),                                   // {stock_dir, local_dir, agents: [row]}: the Dock's lane and the launch bay's picker
  proof: (kind, id) => get(`/api/${kind}s/${encodeURIComponent(id)}/proof`),
  uninstall: (kind, id) => send('DELETE', `/api/${kind}s/${encodeURIComponent(id)}/seal`),
  remove: (kind, id) => send('DELETE', `/api/${kind}s/${encodeURIComponent(id)}`),
  fileUrl: (kind, id) => rel(`/api/${kind}s/${encodeURIComponent(id)}/file`),
  inspect: (id) => send('POST', `/api/rooms/${encodeURIComponent(id)}/inspect`),
  inspection: (id) => get(`/api/rooms/${encodeURIComponent(id)}/inspection`),
  putPresetFile: (name, text, replace) => send('PUT', `/api/presets/${encodeURIComponent(name)}`, { file: true, text, replace: !!replace }),
  checkPreset: (name, smoke) => send('POST', `/api/presets/${encodeURIComponent(name)}/check`, smoke ? { smoke: true } : null),
  presetCheck: (name, campaign) => get(`/api/presets/${encodeURIComponent(name)}/check${qs({ campaign })}`),
  presetFileUrl: (name) => rel(`/api/presets/${encodeURIComponent(name)}/file`),
  operatorEnd: (sid) => fetch(`api/operator/${sid}`, { method: 'DELETE', credentials: 'same-origin', keepalive: true }).catch(() => {}),
  output: (id) => get(`/api/runs/${id}/output`),
  runContext: (id) => get(`/api/runs/${encodeURIComponent(id)}/context`),   // model log: context by category, prefix breaks, tool-call failures
  field: (id, against) => get(`/api/runs/${id}/field${qs({ against })}`),
  classes: () => get('/api/classes'),
  setClass: (key, cls) => send('PUT', `/api/classes/${key.split('/').map(encodeURIComponent).join('/')}`, { class: cls }),
  outputFile: (id, path) => rel(`/api/runs/${id}/output/files/${String(path).replace(/^\//, '').split('/').map(encodeURIComponent).join('/')}`),
  claude: () => get('/api/claude'),
  setClaude: (body) => send('PUT', '/api/claude', body),
  login: (key) => send('POST', '/api/login', { key }),
  stream: (onBatch) => sse('/api/stream', ['hello', 'campaign', 'run', 'pulse', 'report', 'hold'], onBatch),
  runLive: (id, opts, onBatch) => runStream(id, opts || {}, onBatch),
  // the intercom: POST /api/operator/{sid} with {text, form}; an event stream that ends with `done`
  operator(sid, text, form, onEvent) {
    const ctl = new AbortController();
    fetch(`api/operator/${sid}`, { method: 'POST', credentials: 'same-origin', signal: ctl.signal, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text, form }) })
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
