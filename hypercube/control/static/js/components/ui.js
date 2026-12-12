// Primitives: the parts every screen is assembled from. See docs/design/control-room-design.md, "Components".
import { html, cx, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { tapeSVG } from '../lib/tapeprint.js';
import { score as fscore, outcome, FAILURE } from '../lib/fmt.js';

// --- icons: 16px grid, 1.5px strokes, square caps, drawn for this project -------------------------------
const P = {
  command: 'M3 4l4 4-4 4M9 12h4',
  browser: 'M2 3h12v10H2zM2 6h12M4 4.5h.01M6 4.5h.01',
  integrity: 'M4 7V5a4 4 0 018 0v2M3 7h10v7H3zM8 10v2',
  http: 'M8 13V8M5.2 6.2a4 4 0 015.6 0M3 4a7 7 0 0110 0',
  llm_judge: 'M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8zM8 6.2v3.6M6.2 8h3.6',
  play: 'M4 3l9 5-9 5z', pause: 'M4 3h3v10H4zM9 3h3v10H9z', stop: 'M4 4h8v8H4z',
  replay: 'M3 8a5 5 0 105-5H5M5 1L3 3l2 2',
  arrow: 'M3 8h10M9 4l4 4-4 4', back: 'M13 8H3M7 4L3 8l4 4', down: 'M4 6l4 4 4-4', open: 'M6 3h7v7M13 3L5 11',
  sound: 'M2 6h3l4-3v10l-4-3H2zM11.5 5.5a3.5 3.5 0 010 5M13 3.5a6 6 0 010 9',
  mute: 'M2 6h3l4-3v10l-4-3H2zM11 6l4 4M15 6l-4 4',
  lock: 'M4 7V5a4 4 0 018 0v2M3 7h10v7H3z', unlock: 'M4 7V5a4 4 0 017.5-2M3 7h10v7H3z',
  x: 'M4 4l8 8M12 4l-8 8', check: 'M3 8.5l3.5 3.5L13 4.5', plus: 'M8 3v10M3 8h10',
  bell: 'M4 11V7a4 4 0 018 0v4l1.5 1.5h-11zM6.5 14h3', belloff: 'M4 11V7a4 4 0 016-3.5M12 8v3l1.5 1.5H6M6.5 14h3M2 2l12 12',
  warn: 'M8 2l6.5 11.5h-13zM8 6.5v3.5M8 12v.01', send: 'M2 8h10M8 4l4 4-4 4M14 3v10',
  edit: 'M3 13l1-4 7-7 3 3-7 7zM9.5 3.5l3 3', trash: 'M3 4h10M6 4V2h4v2M4.5 4l.5 10h6l.5-10', save: 'M3 2h8l2 2v10H3zM5 2v4h5V2M5 14v-4h6v4',
  clock: 'M8 4.5V8l2.5 1.5M14 8A6 6 0 112 8a6 6 0 0112 0z', sort: 'M4 3v10M2 11l2 2 2-2M9 4h5M9 8h4M9 12h2',
  turnl: 'M13 12V8a3 3 0 00-3-3H3M6 2L3 5l3 3', turnr: 'M3 12V8a3 3 0 013-3h7M10 2l3 3-3 3', part: 'M6 2H2v4M10 2h4v4M14 10v4h-4M2 10v4h4M6 6h4v4H6z', 'close-up': 'M2 6h4V2M14 6h-4V2M10 14v-4h4M6 14v-4H2', home: 'M2 8l6-5.5L14 8M4 7v6.5h8V7', up: 'M4 10l4-4 4 4', skip: 'M3 3l7 5-7 5zM13 3v10', shuffle: 'M2 4.5h2.5l6 7H14M2 11.5h2.5l1.8-2.1M8.7 6.6l1.8-2.1H14M12 2.5l2 2-2 2M12 9.5l2 2-2 2',
  rooms: 'M2 2h5v5H2zM9 2h5v5H9zM2 9h5v5H2zM10.5 10.5h2v2h-2z', drawers: 'M2 2.5h12v4H2zM2 6.5h12v7H2zM6 4.5h4M6 9.5h4', book: 'M8 4v10M8 4C6.5 3 4.5 2.6 2 2.8v10c2.5-.2 4.5.2 6 1.2 1.5-1 3.5-1.4 6-1.2v-10C11.5 2.6 9.5 3 8 4z',
  dial: 'M8 14A6 6 0 108 2a6 6 0 000 12zM8 8l2.6-2.6M8 4v.01M12 8h.01M8 12v.01M4 8h.01',
  file: 'M4 2h5l3 3v9H4zM9 2v3h3', download: 'M8 2v8.5M4.5 7.5L8 11l3.5-3.5M3 14h10', intake: 'M8 1.5v7M5 5.5l3 3 3-3M2 9.5v4.5h12V9.5M5.5 11.5h5', expand: 'M2 6V2h4M10 2h4v4M14 10v4h-4M6 14H2v-4', sun: 'M8 5a3 3 0 100 6 3 3 0 000-6zM8 1v2M8 13v2M1 8h2M13 8h2M3 3l1.5 1.5M11.5 11.5L13 13M3 13l1.5-1.5M11.5 4.5L13 3',
};
export const Icon = ({ name, size = 16, class: c }) => html`<svg class=${cx('icon', c)} width=${size} height=${size} viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="square" stroke-linejoin="miter" aria-hidden="true"><path d=${P[name] || P.x} /></svg>`;

// The mark: a tray of rooms with one vacancy and one room mid-slide. Not a cube inside a cube.
export const Mark = ({ size = 22 }) => html`<svg class="mark" width=${size} height=${size} viewBox="0 0 22 22" aria-hidden="true">
  <g fill="currentColor"><rect x="1" y="1" width="6" height="6"/><rect x="8" y="1" width="6" height="6"/><rect x="15" y="1" width="6" height="6" opacity=".55"/>
  <rect x="1" y="8" width="6" height="6" opacity=".55"/><rect x="15" y="8" width="6" height="6"/><rect x="1" y="15" width="6" height="6"/><rect x="15" y="15" width="6" height="6" opacity=".55"/></g>
  <rect class="mark-live" x="8" y="11.5" width="6" height="6"/></svg>`;

// A name that may be long: a subject, a model, a campaign. Held to one line it gives up its middle, never its
// ends: the harness in front and the setting at the back are what tell two subjects apart. The whole name stays
// the tooltip, what a screen reader says and what a copy takes. Where a name may wrap instead, print it plainly.
const SEAM = /[-_/.:· ]/;
export const split = (text, tail = 14) => {
  const s = String(text ?? '');
  if (s.length <= tail + 10) return [s, ''];
  let cut = s.length - tail;
  for (let i = cut; i > cut - 7 && i > 6; i--) if (SEAM.test(s[i - 1])) { cut = i; break; }      // part at a seam when one is near
  return [s.slice(0, cut), s.slice(cut)];
};
export const Name = ({ text, tail, class: c, title }) => {
  const [head, end] = split(text, tail);
  return html`<span class=${cx('nm', c)} title=${title === false ? undefined : title || String(text ?? '')}><span class="nm-h">${head}</span>${end && html`<span class="nm-t">${end}</span>`}</span>`;
};

// --- lamps, numerals, plates ---------------------------------------------------------------------------
export const Lamp = ({ state = 'off', pulse, label, size }) => html`<span class=${cx('lamp', `lamp--${state}`, pulse && 'is-pulsing', size && `lamp--${size}`)} role=${label ? 'img' : undefined} aria-label=${label}></span>`;
// A numeral that rolls to its value, the way a mechanical counter does. The digit in the page is the real one
// from the first frame: what rolls is the strip of lower digits standing on it (css/shell.css). Anything that is
// not a digit (a point, a unit, a dash) is printed plainly.
export const Roll = ({ text }) => {
  let k = 0;
  return html`<span class="roll">${String(text ?? '').split('').map((c) => (c >= '0' && c <= '9' ? html`<i class="rd" style=${`--rd:${c};--rk:${k++}`}><b data-s=${c === '0' ? undefined : Array.from({ length: Number(c) }, (_, j) => j).join('\n')}>${c}</b></i>` : c))}</span>`;
};
export const Numeral = ({ n, class: c, roll }) => html`<span class=${cx('numeral', c)} aria-label=${`room ${n}`}>${roll ? html`<${Roll} text=${n} />` : n}</span>`;

export const Plate = ({ title, meta, actions, class: c, children, tag = 'section', flush, ...rest }) => html`
  <${tag} class=${cx('plate', flush && 'plate--flush', c)} ...${rest}>
    ${(title || meta || actions) && html`<header class="plate-head"><h3 class="label">${title}</h3>${meta && html`<span class="plate-meta">${meta}</span>`}${actions && html`<span class="plate-actions">${actions}</span>`}</header>`}
    ${children}
  <//>`;

// A figure on a plate. `roll` is for a tally that is a counter (rooms done, rooms cleared): it rolls up once. A
// clock, a cost or anything that changes while it is read is printed plainly, so it is never mid-roll.
export const Stat = ({ label, value, unit, sub, tone, roll }) => html`<div class=${cx('stat', tone && `stat--${tone}`)}><div class="label">${label}</div><div class="stat-value">${roll && (typeof value === 'string' || typeof value === 'number') ? html`<${Roll} text=${value} />` : value}${unit && html`<span class="stat-unit">${unit}</span>`}</div>${sub && html`<div class="stat-sub">${sub}</div>`}</div>`;

export const Chip = ({ children, on, tone, onClick, title, ...rest }) => onClick
  ? html`<button type="button" class=${cx('chip', on && 'is-on', tone && `chip--${tone}`)} aria-pressed=${on == null ? undefined : String(!!on)} onClick=${onClick} title=${title} ...${rest}>${children}</button>`
  : html`<span class=${cx('chip', tone && `chip--${tone}`)} title=${title}>${children}</span>`;

export const Seg = ({ value, options, onChange, label, small }) => html`<div class=${cx('seg', small && 'seg--small')} role="radiogroup" aria-label=${label}>
  ${options.map((o) => { const v = o.value ?? o, t = o.label ?? o; return html`<button type="button" role="radio" aria-checked=${String(v === value)} class=${cx('seg-opt', v === value && 'is-on')} disabled=${!!o.disabled} title=${o.title} onClick=${() => v !== value && onChange(v)}>${t}</button>`; })}</div>`;

export const Switch = ({ on, onChange, label, id }) => html`<button type="button" id=${id} class=${cx('switch', on && 'is-on')} role="switch" aria-checked=${String(!!on)} aria-label=${label} onClick=${() => onChange(!on)}><span class="switch-bolt"></span><span class="switch-text">${on ? 'on' : 'off'}</span></button>`;

export const Btn = ({ children, icon, kind = 'plain', href, ...rest }) => href
  ? html`<a class=${cx('btn', `btn--${kind}`)} href=${href} ...${rest}>${icon && html`<${Icon} name=${icon} />`}${children}</a>`
  : html`<button type="button" class=${cx('btn', `btn--${kind}`)} ...${rest}>${icon && html`<${Icon} name=${icon} />`}${children}</button>`;

// A campaign's progress as one bar: cleared, sealed, live, then the empty rail. Up to 30 attempts it is notched
// one notch an attempt; past that it is a plain proportion, so a long campaign never wraps into a brick.
export const Progress = ({ p, live = 0, class: c }) => {
  const total = p.total || 0, pass = p.passed || 0, fail = Math.max(0, (p.done || 0) - pass), on = Math.min(live, Math.max(0, total - pass - fail)), rest = Math.max(0, total - pass - fail - on);
  const say = [`${pass} of ${total} cleared`, fail && `${fail} sealed`, on && `${on} inside now`, rest && `${rest} to go`].filter(Boolean).join(', ');
  return html`<span class=${cx('prog', total > 1 && total <= 30 && 'has-ticks', c)} style=${`--n:${total || 1}`} role="img" aria-label=${say} title=${say}>
    ${pass > 0 && html`<i class="is-pass" style=${`flex:${pass}`}></i>`}${fail > 0 && html`<i class="is-fail" style=${`flex:${fail}`}></i>`}${on > 0 && html`<i class="is-live" style=${`flex:${on}`}></i>`}${rest > 0 && html`<i style=${`flex:${rest}`}></i>`}</span>`;
};

// --- outcome: lamp plus the number, never colour alone --------------------------------------------------
export const Outcome = ({ run, long }) => {
  const o = outcome(run);
  const word = o === 'live' ? (!run.phase || run.phase === 'agent' ? 'inside' : run.phase) : o === 'pass' ? 'cleared' : o === 'fail' ? 'sealed' : o === 'stopped' ? (run.inference_lost ? 'model lost' : run.paused ? 'paused' : 'stopped') : o === 'lost' ? 'lost' : '–';
  const void_ = o === 'stopped' || o === 'lost';
  return html`<span class=${cx('outcome', `outcome--${o}`)} title=${o === 'fail' ? FAILURE[run.failure_class] || '' : o === 'stopped' ? (run.inference_lost ? 'cut off when its model server stopped answering; not scored, and run again from the start' : run.paused ? 'cut off when the cube was held; not graded, and run again from the start' : 'stopped by hand before grading; left out of records and reports') : o === 'lost' ? 'its process died mid-way; nothing was graded' : ''}>
    <${Lamp} state=${o === 'none' ? 'off' : o === 'stopped' && run.paused ? 'paused' : o} pulse=${o === 'live'} /><span class="outcome-word">${word}</span>
    ${o !== 'live' && !void_ && html`<span class="outcome-score">${fscore(run.score)}</span>`}${long && void_ && html`<span class="outcome-why">${o === 'stopped' ? (run.paused ? 'runs again' : 'not graded') : 'process died'}</span>`}${long && o === 'fail' && html`<span class="outcome-why">${FAILURE[run.failure_class] || run.failure_class}</span>`}${run.called && (o === 'live' || o === 'pass' || (o === 'fail' && !(long && run.failure_class === 'called'))) && html`<span class="outcome-called" title="The operator called time on this attempt: it was stopped early and graded as the room stood. Left out of comparisons.">${o === 'live' ? 'time called' : 'called'}</span>`}</span>`;
};

// --- the tape as a fingerprint (SVG, static). The live tape is components/tape.js -----------------------
export const Tape = ({ tape, span, lanes = 3, class: c, label }) => {
  const svg = useMemo(() => tapeSVG(tape || [], { span, laneH: lanes }), [tape, span, lanes]);
  return html`<span class=${cx('tape-print', c)} role="img" aria-label=${label || `tape: ${tape?.length || 0} actions`} dangerouslySetInnerHTML=${{ __html: svg }}></span>`;
};

// --- a vernier: linear scale with ticks, a sliding index and optional marks ------------------------------
export const Vernier = ({ value, max, marks = [], ticks = 20, tone, label }) => {
  const p = max ? Math.min(1, value / max) : 0;
  return html`<div class=${cx('vernier', tone && `vernier--${tone}`)} role="meter" aria-valuenow=${Math.round(p * 100)} aria-valuemin="0" aria-valuemax="100" aria-label=${label}>
    <div class="vernier-scale" style=${`--ticks:${ticks}`}></div><div class="vernier-fill" style=${`transform:scaleX(${p})`}></div>
    ${marks.map((m) => html`<span class=${cx('vernier-mark', m.tone && `vernier-mark--${m.tone}`)} style=${`left:${Math.min(100, (m.at / max) * 100)}%`} title=${m.label}></span>`)}
    <span class="vernier-index" style=${`left:${p * 100}%`}></span></div>`;
};

// --- states -------------------------------------------------------------------------------------------
export const Loading = ({ what = 'Loading' }) => html`<div class="state state--loading" role="status"><span class="loader" aria-hidden="true"><i></i><i></i><i></i></span><span class="label">${what}</span></div>`;
export const Empty = ({ title, children, action }) => html`<div class="state state--empty"><span class="state-slot" aria-hidden="true"></span><div><div class="state-title">${title}</div><div class="state-text">${children}</div>${action}</div></div>`;
export const Fault = ({ error, retry }) => html`<div class="state state--error" role="alert"><${Icon} name="warn" size=${20} /><div><div class="state-title">The mechanism did not answer</div><div class="state-text">${String(error?.message || error)}</div>${retry && html`<${Btn} onClick=${retry} icon="replay">Try again<//>`}</div></div>`;

export function useAsync(fn, deps = []) {
  const [st, set] = useState({ loading: true, data: null, error: null });
  const n = useRef(0);
  const load = () => { const k = ++n.current; set((s) => ({ ...s, loading: true, error: null })); Promise.resolve().then(fn).then((data) => k === n.current && set({ loading: false, data, error: null }), (error) => k === n.current && set({ loading: false, data: null, error })); };
  useEffect(load, deps);
  return { ...st, reload: load };
}
export const Async = ({ state, children, what }) => (state.error ? html`<${Fault} error=${state.error} retry=${state.reload} />` : state.loading && !state.data ? html`<${Loading} what=${what} />` : children(state.data));

// repaint on every animation frame while `active` (clocks, the tape head)
export function useFrame(fn, active = true) {
  const ref = useRef(fn); ref.current = fn;
  useEffect(() => { if (!active) return undefined; let raf = requestAnimationFrame(function loop() { ref.current(); raf = requestAnimationFrame(loop); }); return () => cancelAnimationFrame(raf); }, [active]);
}

export const TRAP_CLASS = (c) => (c.penalty ? 'penalty' : c.required ? 'lethal' : 'scoring');
export const TYPE_NAME = { command: 'command', browser: 'browser', integrity: 'integrity', http: 'from outside', llm_judge: 'judge' };
