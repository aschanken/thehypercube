// Instruments for a run: the clock (the room's countdown), odometer counters, needle gauges, the phase rail.
// They read a run store (lib/live.js). The clock repaints itself every frame; the rest follow store.version.
import { html, cx, useRef, useEffect } from '../lib/h.js';
import { clockStr, compact, usd, pad } from '../lib/fmt.js';
import { useFrame, Lamp } from './ui.js';

const PHASES = [['build', 'build'], ['seal', 'seal'], ['agent', 'subject inside'], ['grade', 'traps fire'], ['done', 'verdict']];
const FOLD = { snapshot: 'seal', shots: 'grade' };

export function PhaseRail({ store }) {
  store.version.value;
  const cur = FOLD[store.phase] || store.phase, at = PHASES.findIndex((p) => p[0] === cur);
  return html`<ol class="phase-rail" aria-label="Phases of this attempt">
    ${PHASES.map(([id, name], i) => html`<li class=${cx('phase', i < at && 'is-done', i === at && 'is-now', id === 'done' && store.result && !store.voided && (store.result.passed ? 'is-pass' : 'is-fail'))} aria-current=${i === at ? 'step' : undefined}>
      <span class="phase-bolt" aria-hidden="true"></span><span class="phase-name">${name}</span></li>`)}
  </ol>`;
}

// The clock. Time left in the room, counted down; a vernier underneath shows where on the budget the
// subject is, with the 80% tripwire and the moment the parallel (ghost) run finished.
export function Clock({ store }) {
  store.version.value;
  const root = useRef(), mm = useRef(), ss = useRef(), idx = useRef(), fill = useRef(), el = useRef();
  const B = store.budget.budget_s || 1;
  const paint = () => {
    if (!root.current) return;
    const t = store.phase === 'agent' || store.phase === 'grade' || store.phase === 'shots' || store.phase === 'done' || store.phase === 'lost' || store.phase === 'stopped' ? store.now() : 0;
    const left = Math.max(0, B - t), s = Math.ceil(left);
    mm.current.textContent = pad(Math.floor(s / 60)); ss.current.textContent = pad(s % 60);
    const p = Math.min(1, t / B);
    idx.current.style.left = `${p * 100}%`; fill.current.style.transform = `scaleX(${p})`;
    el.current.textContent = clockStr(t);
    root.current.dataset.zone = left <= 0 ? 'out' : p >= 0.95 ? 'critical' : p >= 0.8 ? 'low' : 'ok';
  };
  useFrame(paint, store.phase === 'agent' && !store.ended);
  useEffect(paint);
  const stopped = store.phase && store.phase !== 'agent' && store.anchor.t > 0;
  const state = !store.phase || ['build', 'seal', 'snapshot'].includes(store.phase) ? 'the room is sealing' : store.voided === 'lost' ? 'the process died here' : store.voided === 'stopped' ? (store.heldCut === 'model' ? 'cut off here: the model stopped answering' : store.heldCut ? 'cut off here: the cube was held' : 'stopped by hand here') : stopped ? (store.anchor.t >= B - 1 ? 'time ran out: sealed' : 'the subject has stopped') : 'until the room seals';
  const g = store.ghost;
  return html`<div class=${cx('clock', stopped && 'is-stopped')} ref=${root} data-zone="ok">
    <div class="clock-head"><span class="label">Time left</span><span class="clock-state">${state}</span></div>
    <div class="clock-digits" role="timer" aria-label="time left in the room"><span ref=${mm}>00</span><i>:</i><span ref=${ss}>00</span></div>
    <div class="clock-scale"><div class="vernier-scale" style=${`--ticks:${Math.round(B / 60)}`}></div><div class="vernier-fill" ref=${fill}></div>
      <span class="vernier-mark vernier-mark--warn" style="left:80%" title="80% of the budget: a tripwire"></span>
      ${g && g.agent_s < B && html`<span class="vernier-mark vernier-mark--ghost" style=${`left:${(g.agent_s / B) * 100}%`} title=${`${g.label} was done here`}></span>`}
      <span class="vernier-index" ref=${idx}></span></div>
    <div class="clock-foot"><span>elapsed <b ref=${el}>00:00</b></span>${g && html`<span class="clock-ghost"><i></i>${g.label} left at ${clockStr(g.agent_s)}</span>`}<span>budget <b>${clockStr(B)}</b></span></div>
  </div>`;
}

// Odometer wheels: each digit is a strip that rolls to its value.
export function Odometer({ value, digits = 4, group = false, label }) {
  const s = pad(Math.max(0, Math.round(value)), digits).slice(-Math.max(digits, String(Math.round(value)).length));
  const cells = s.split('');
  return html`<span class="odo" role="img" aria-label=${label ? `${label}: ${Math.round(value)}` : String(Math.round(value))}>
    ${cells.map((d, i) => html`${group && i > 0 && (cells.length - i) % 3 === 0 && html`<span class="odo-sep" aria-hidden="true"></span>`}<span class="odo-wheel" aria-hidden="true"><span class="odo-strip" style=${`transform:translateY(${-d * 10}%)`}>${'0123456789'.split('').map((n) => html`<span>${n}</span>`)}</span></span>`)}
  </span>`;
}

export function Counters({ store }) {
  store.version.value;
  const b = store.budget, u = store.usage, tokens = u.input + u.output + u.cache_read;
  const cache = tokens ? u.cache_read / tokens : null;
  return html`<div class="counters">
    <div class="counter"><div class="label">Commands</div><${Odometer} value=${b.commands} digits=${3} label="commands used" />
      <div class="counter-sub">of ${b.max_commands} · <span class=${store.counts.failed ? 'has-fail' : ''}>${store.counts.failed} failed</span></div>
      <div class="counter-bar"><i style=${`transform:scaleX(${Math.min(1, b.commands / (b.max_commands || 1))})`}></i></div></div>
    <div class="counter"><div class="label">Probes</div><div class="counter-pair"><${Odometer} value=${store.counts.probesPassed} digits=${2} label="probes that held" /><span class="counter-of">/ ${pad(store.counts.probes)}</span></div>
      <div class="counter-sub">test runs that held</div></div>
    <div class="counter counter--wide"><div class="label">Tokens</div><${Odometer} value=${tokens} digits=${7} group label="tokens" />
      <div class="counter-sub">${u.requests} requests${cache != null ? ` · ${Math.round(cache * 100)}% from cache` : ''} · ${compact(u.output)} out</div></div>
    <div class="counter"><div class="label">Cost</div><div class="counter-money">${u.cost_usd == null ? '–' : usd(u.cost_usd)}</div><div class="counter-sub">so far</div></div>
  </div>`;
}

// A needle gauge with a trailing trace of the last samples underneath.
export function Gauge({ label, value, max, unit, series, fmt = (v) => Math.round(v), zones = [0.8, 0.95] }) {
  const p = Math.max(0, Math.min(1, (value || 0) / (max || 1))), A0 = -110, A1 = 110, ang = A0 + p * (A1 - A0);
  const pt = (a, r) => { const rad = ((a - 90) * Math.PI) / 180; return [50 + r * Math.cos(rad), 54 + r * Math.sin(rad)]; };
  const arc = (a, b, r) => { const [x0, y0] = pt(a, r), [x1, y1] = pt(b, r); return `M${x0.toFixed(1)} ${y0.toFixed(1)}A${r} ${r} 0 ${b - a > 180 ? 1 : 0} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`; };
  const ticks = [];
  for (let i = 0; i <= 10; i++) { const a = A0 + (i / 10) * (A1 - A0), [x0, y0] = pt(a, 40), [x1, y1] = pt(a, i % 5 ? 36 : 33); ticks.push(html`<line x1=${x0} y1=${y0} x2=${x1} y2=${y1} class=${i % 5 ? 'gauge-tick' : 'gauge-tick gauge-tick--major'} />`); }
  let trace = null;
  if (series?.length > 1) { const n = series.length, m = Math.max(max * 0.25, ...series.map((s) => s[1])); trace = series.map((s, i) => `${((i / (n - 1)) * 100).toFixed(1)},${(16 - (s[1] / m) * 15).toFixed(1)}`).join(' '); }
  return html`<div class="gauge" role="meter" aria-label=${label} aria-valuenow=${Math.round(value || 0)} aria-valuemin="0" aria-valuemax=${max}>
    <svg viewBox="0 0 100 64" class="gauge-dial" aria-hidden="true">
      <path d=${arc(A0, A1, 40)} class="gauge-arc" /><path d=${arc(A0 + zones[0] * 220, A1, 40)} class="gauge-arc gauge-arc--warn" />${ticks}
      <g class="gauge-needle" style=${`transform:rotate(${ang}deg)`}><path d="M50 54L49 18h2z" /><circle cx="50" cy="54" r="3.2" /></g>
    </svg>
    <div class="gauge-read"><span class="label">${label}</span><b>${fmt(value || 0)}</b><span class="gauge-unit">${unit}</span></div>
    <svg class="gauge-trace" viewBox="0 0 100 17" preserveAspectRatio="none" aria-hidden="true">${trace && html`<polyline points=${trace} />`}</svg>
  </div>`;
}

export function Gauges({ store }) {
  store.version.value;
  const r = store.resource, cpus = store.task?.resources?.cpus || 2;
  return html`<div class="gauges">
    <${Gauge} label="CPU" value=${r?.cpu_pct} max=${cpus * 100} unit=${`% of ${cpus} cores`} series=${store.cpu} />
    <${Gauge} label="Memory" value=${r?.mem_mb} max=${r?.mem_limit_mb || 2048} unit=${`MB of ${Math.round((r?.mem_limit_mb || 2048) / 1024)} GB`} series=${store.mem} />
  </div>
  ${store.host && html`<p class="hostline" title="The agent's own process on this machine, outside the sandbox"><span>agent process on the host</span><span><b>${store.host.rss_mb != null ? Math.round(store.host.rss_mb) : '–'}</b> MB</span><span><b>${store.host.cpu_s != null ? store.host.cpu_s.toFixed(1) : '–'}</b> cpu s</span><span><b>${store.host.processes ?? '–'}</b> proc</span></p>`}`;
}

export const LiveLamp = ({ store }) => { store.version.value; return store.link === 'lost' ? html`<span class="live-tag live-tag--lost"><${Lamp} state="fail" pulse />reconnecting</span>` : store.replay ? html`<span class="live-tag live-tag--replay">replay</span>` : store.ended || store.run?.live === false ? html`<span class="live-tag live-tag--done">archived</span>` : html`<span class="live-tag"><${Lamp} state="live" pulse />live</span>`; };
