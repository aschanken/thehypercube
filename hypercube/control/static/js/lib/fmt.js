// Formatting helpers shared by every view.
export const pad = (n, w = 2) => String(n).padStart(w, '0');
export const clockStr = (s) => { s = Math.max(0, Math.round(s)); return `${pad(Math.floor(s / 60))}:${pad(s % 60)}`; };
export const dur = (s) => (s == null ? '–' : s < 60 ? `${s < 10 ? s.toFixed(1) : Math.round(s)} s` : s < 3600 ? `${Math.floor(s / 60)} min ${pad(Math.round(s % 60))} s` : `${Math.floor(s / 3600)} h ${pad(Math.round((s % 3600) / 60))} min`);
export const mins = (s) => (s == null ? '–' : s < 90 ? `${Math.round(s)} s` : `${(s / 60).toFixed(s < 600 ? 1 : 0)} min`);
export const score = (x) => (x == null ? '–' : x.toFixed(2));
export const pct = (x) => (x == null ? '–' : `${Math.round(x * 100)}%`);
export const usd = (x) => (x == null ? '–' : x < 10 ? `$${x.toFixed(2)}` : `$${x.toFixed(1)}`);
export const compact = (n) => (n == null ? '–' : n < 1e3 ? String(n) : n < 1e6 ? `${(n / 1e3).toFixed(n < 1e4 ? 1 : 0)}k` : `${(n / 1e6).toFixed(n < 1e7 ? 2 : 1)}M`);
export const bytes = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
let nowFn = () => Date.now();
export const setClock = (fn) => { nowFn = fn; };
export const now = () => nowFn();
// the API sends ISO strings on runs and unix seconds on campaigns and reports; take either
export const ms = (x) => (x == null || x === '' ? null : typeof x === 'number' ? (x < 1e11 ? x * 1000 : x) : new Date(x).getTime());
export const ago = (iso) => {
  const m = ms(iso);
  if (m == null || Number.isNaN(m)) return '–';
  const s = (now() - m) / 1000;
  return s < 60 ? 'just now' : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} d ago`;
};
export const stamp = (iso) => (ms(iso) ? new Date(ms(iso)).toISOString().slice(0, 16).replace('T', ' ') + ' UTC' : '–');
// six tape lanes; the ten action kinds of the contract fold into them
export const LANES = ['explore', 'edit', 'run', 'test', 'build', 'other'];
export const LANE_NAME = { explore: 'explore', edit: 'edit', run: 'run', test: 'probe', build: 'build', other: 'other' };
export const lane = (kind) => (kind === 'install' ? 'build' : LANES.includes(kind) ? kind : 'other');
export const outcome = (r) => (r.live ? 'live' : r.lost ? 'lost' : r.stopped || r.failure_class === 'stopped' ? 'stopped' : r.passed ? 'pass' : r.passed === false ? 'fail' : 'none');
export const plural = (n, one, many) => `${n} ${n === 1 ? one : many || one + 's'}`;
export const FAILURE = { timeout: 'time ran out', agent_error: 'the agent crashed', command_budget: 'out of commands', no_action: 'did nothing', loop: 'stuck in a loop', required_check: 'a lethal trap sprang', gave_up_early: 'gave up early', partial: 'short of the threshold', infra: 'harness fault', oom: 'ran out of memory', called: 'time was called', stopped: 'stopped by hand', paused: 'cut off by a hold, runs again', pass: 'cleared' };

// the reference solution and the do-nothing agent are baselines, not subjects
export const isBase = (r) => r.baseline ?? ['reference', 'noop', 'decoy'].includes(r.agent?.adapter);
export const voided = (r) => !!(r.stopped || r.lost);
// paused because its model server stopped answering: nobody's doing, no verdict, and it resumes by itself
export const lostModel = (c) => c?.status === 'paused' && c.paused?.reason === 'inference';
// a time of day to the second, for things that are probed: 14:32:07
export const hms = (t) => (ms(t) ? new Date(ms(t)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }) : '–');
// a campaign's status as one word and one lamp. Paused is not an ending: it shows two bars, never a verdict.
export const campWord = (c) => (c.pausing ? (c.pausing.now ? 'cutting off' : 'holding') : c.stopping && c.status === 'running' ? 'stopping' : c.status === 'paused' && c.paused?.reason === 'interrupted' ? 'interrupted' : lostModel(c) ? 'model lost' : c.status);
