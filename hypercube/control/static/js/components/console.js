// The console: a small dark monitor set into the room's wall, showing what the subject's terminal showed at the
// moment the tape's cursor is on. It scrubs with the tape, and opens into the viewport: the same screen at
// reading size, with the tape under it and the commands beside it, all on one clock.
//
// Two kinds of console, never confused: RECORDED is the agent's own terminal, captured as it ran (console
// mode). REENACTED is rebuilt from the command log of a run that had no terminal: its commands and output are
// real, its screen is a reconstruction, and it says so wherever it is shown.
import { html, cx, render, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { consoleMeta, consoleCast, mountRecording, mountLive } from '../lib/cast.js';
import { Icon, Seg, Tape, useFrame } from './ui.js';
import { clockStr, LANE_NAME, lane } from '../lib/fmt.js';

const MODE = {
  recorded: { word: 'Recorded', title: "The subject's own terminal, recorded as it ran." },
  reenacted: { word: 'Reenacted from the log', short: 'Reenacted', title: 'This attempt had no terminal of its own. The screen is rebuilt from its command log: the commands and their output are real, the screen is a reconstruction.' },
  live: { word: 'Live', title: "The subject's terminal, as it is right now." },
};
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

// The viewport covers the whole page, top bar included, so it is drawn at the document's root, outside
// whatever view opened it.
function Portal({ children }) {
  const host = useMemo(() => document.createElement('div'), []);
  useEffect(() => { document.body.append(host); return () => { render(null, host); host.remove(); }; }, []);
  useEffect(() => { render(children, host); });
  return null;
}

// One run's console: what it is, then the recording. `fresh` asks again (a run that has just ended gains one).
function useConsole(id, fresh) {
  const [st, setSt] = useState({ meta: null, error: null });
  useEffect(() => {
    let live = true;
    setSt({ meta: null, error: null });
    if (!id) return undefined;
    consoleMeta(id, !!fresh).then((meta) => live && setSt({ meta, error: null }), (error) => live && setSt({ meta: null, error }));
    return () => { live = false; };
  }, [id, fresh]);
  return st;
}

// The glass: a terminal held at whatever moment `at()` says (seconds on the tape's clock).
function Screen({ id, meta, at, onEnded, fit }) {
  const el = useRef(), ctl = useRef(null), [state, setState] = useState('loading');
  useEffect(() => {
    let dead = false;
    setState('loading');
    const size = { cols: meta.cols, rows: meta.rows, fit };
    (meta.live ? mountLive(el.current, id, size, onEnded) : consoleCast(id).then((text) => (dead ? null : mountRecording(el.current, text, size))))
      .then((c) => { if (dead) { c?.dispose(); return; } ctl.current = c; setState('ready'); }, () => !dead && setState('error'));
    return () => { dead = true; ctl.current?.dispose(); ctl.current = null; };
  }, [id, meta.live, meta.mode, meta.bytes]);
  useFrame(() => { if (ctl.current && !meta.live) ctl.current.seek(at() - meta.lead); }, state === 'ready');
  return html`<div class=${cx('glass-term', `is-${state}`)}>
    <div class="glass-term-el" ref=${el} aria-hidden="true"></div>
    ${state === 'loading' && html`<div class="glass-note"><span class="glass-sweep" aria-hidden="true"></span>Threading the recording</div>`}
    ${state === 'error' && html`<div class="glass-note" role="alert">The recording would not load.</div>`}
  </div>`;
}

const Stamp = ({ mode, short }) => html`<span class=${cx('scope-mode', `is-${mode}`)} title=${MODE[mode].title}>${mode === 'live' && html`<i aria-hidden="true"></i>`}${(short && MODE[mode].short) || MODE[mode].word}</span>`;

// A scrub track: the tape's fingerprint (when there is one) under a cursor, with the recording's own markers.
// Position is written straight to the DOM each frame; dragging calls onSeek with seconds.
function Track({ span, at, onSeek, marks, markers, lead = 0, tall, label }) {
  const el = useRef(), cur = useRef(), fill = useRef();
  useFrame(() => {
    const p = clamp(at() / span, 0, 1) * 100;
    if (cur.current) cur.current.style.left = `${p}%`;
    if (fill.current) fill.current.style.width = `${p}%`;
    if (el.current) el.current.setAttribute('aria-valuenow', String(Math.round(at())));
  });
  const tOf = (e) => { const r = el.current.getBoundingClientRect(); return clamp((e.clientX - r.left) / r.width, 0, 1) * span; };
  const down = (e) => { if (!onSeek) return; e.preventDefault(); el.current.setPointerCapture(e.pointerId); onSeek(tOf(e)); };
  const move = (e) => { if (onSeek && el.current.hasPointerCapture(e.pointerId)) onSeek(tOf(e)); };
  const key = (e) => {
    if (!onSeek) return;
    const step = e.shiftKey ? 30 : 5, d = e.key === 'ArrowRight' ? step : e.key === 'ArrowLeft' ? -step : e.key === 'Home' ? -Infinity : e.key === 'End' ? Infinity : 0;
    if (d) { e.preventDefault(); e.stopPropagation(); onSeek(clamp(at() + d, 0, span)); }
  };
  return html`<div class=${cx('track', tall && 'track--tall', !onSeek && 'is-fixed')} ref=${el} role="slider" tabindex=${onSeek ? 0 : -1} aria-label=${label || 'Position in the attempt, in seconds'}
      aria-valuemin="0" aria-valuemax=${Math.round(span)} aria-valuetext=${clockStr(at())} onPointerDown=${down} onPointerMove=${move} onKeyDown=${key}>
    ${marks ? html`<${Tape} tape=${marks} span=${span} lanes=${tall ? 4 : 3} class="track-print" />` : html`<span class="track-rail"><i ref=${fill}></i></span>`}
    ${(markers || []).map((m) => html`<span class="track-flag" style=${`left:${clamp((m.t + lead) / span, 0, 1) * 100}%`} title=${`${clockStr(m.t + lead)}  ${m.label}`}></span>`)}
    <span class="track-cursor" ref=${cur}></span>
  </div>`;
}

// The clock a console runs on. Driven: something else owns time (a replay, a pointer over a timeline). Otherwise
// it keeps its own: play, pause, a rate, and a position anyone may set.
function useClock({ span, driven, startAt }) {
  const pos = useRef(startAt ?? 0), anchor = useRef(null), [playing, setPlaying] = useState(false), [rate, setRate] = useState(4);
  const own = !driven;
  const at = () => {
    if (driven) { const t = driven.t(); if (t != null) pos.current = t; return pos.current; }
    if (anchor.current) {
      const t = anchor.current.t + ((performance.now() - anchor.current.at) / 1000) * anchor.current.rate;
      if (t >= span) { pos.current = span; anchor.current = null; queueMicrotask(() => setPlaying(false)); return span; }
      pos.current = t;
    }
    return pos.current;
  };
  const seek = (t) => {
    t = clamp(t, 0, span);
    if (driven) { driven.seek?.(t); return; }
    pos.current = t;
    if (anchor.current) anchor.current = { t, at: performance.now(), rate: anchor.current.rate };
  };
  const play = (on) => {
    if (!own) return;
    if (on && pos.current >= span - 0.05) pos.current = 0;       // at the end: play it again from the top
    anchor.current = on ? { t: pos.current, at: performance.now(), rate } : (at(), null);
    setPlaying(on);
  };
  const speed = (n) => { setRate(n); if (anchor.current) anchor.current = { t: at(), at: performance.now(), rate: n }; };
  return { at, seek, play, speed, playing: own && playing, rate, own };
}

const Readout = ({ at, span }) => {
  const el = useRef();
  useFrame(() => { if (el.current) el.current.textContent = clockStr(at()); });
  return html`<span class="scope-time"><b ref=${el}>00:00</b><span> / ${clockStr(span)}</span></span>`;
};

// The viewport: the console at reading size. The screen, the tape under it, the commands beside it.
function Viewport({ id, meta, clock, span, marks, heading, sub, onClose }) {
  const [steps, setSteps] = useState(null), list = useRef(), curIdx = useRef(-1), box = useRef();
  useEffect(() => { let live = true; api.steps(id).then((s) => live && setSteps(s.filter((x) => x.t != null)), () => live && setSteps([])); return () => { live = false; }; }, [id]);
  const jump = (d) => { if (!steps?.length) return; const t = clock.at(); const i = d > 0 ? steps.findIndex((s) => s.t > t + 0.05) : steps.findLastIndex((s) => s.t < t - 0.3); if (i >= 0) clock.seek(steps[i].t); };
  useEffect(() => {
    const prev = document.activeElement;
    box.current?.focus();
    const key = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); onClose(); }
      else if (e.key === ' ' && clock.own && e.target.tagName !== 'BUTTON') { e.preventDefault(); clock.play(!clock.playing); }
      else if (e.key === ']') jump(1); else if (e.key === '[') jump(-1);
      else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && e.target.getAttribute('role') !== 'slider') clock.seek(clock.at() + (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 30 : 5));
    };
    addEventListener('keydown', key);
    document.documentElement.classList.add('has-viewport');
    return () => { removeEventListener('keydown', key); document.documentElement.classList.remove('has-viewport'); prev?.focus?.(); };
  }, [clock.playing, steps]);
  // the command the cursor is on: marked in the list, kept in view without stealing the scroll while reading
  useFrame(() => {
    if (!steps || !list.current) return;
    const t = clock.at();
    let i = -1;
    for (let k = 0; k < steps.length && steps[k].t <= t + 0.01; k++) i = k;
    if (i === curIdx.current) return;
    list.current.children[curIdx.current]?.classList.remove('is-now');
    curIdx.current = i;
    const row = list.current.children[i];
    if (row) { row.classList.add('is-now'); if (!list.current.matches(':hover')) list.current.scrollTop = row.offsetTop - list.current.clientHeight * 0.38; }
  });
  const walled = steps?.some((s) => s.out === '' && s.kind !== 'edit' && s.kind !== 'explore') && meta.mode === 'recorded';
  return html`<div class="viewport" role="dialog" aria-modal="true" aria-label=${`Console: ${heading}`} onClick=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="viewport-frame" ref=${box} tabindex="-1">
      <header class="viewport-head">
        <span class="scope-title">Console</span><${Stamp} mode=${meta.live ? 'live' : meta.mode} />
        <span class="viewport-what"><b>${heading}</b>${sub && html`<span>${sub}</span>`}</span>
        <button type="button" class="scope-btn" onClick=${onClose} aria-label="Close the console"><${Icon} name="x" /></button>
      </header>
      <div class="viewport-body">
        <div class="viewport-glass"><${Screen} id=${id} meta=${meta} at=${clock.at} fit="both" /></div>
        <aside class="viewport-log" aria-label="Commands">
          <div class="viewport-log-head"><span class="label">Commands</span><span class="dim">${steps ? steps.length : ''}</span>
            <span class="viewport-keys" aria-hidden="true"><kbd>[</kbd><kbd>]</kbd> step</span></div>
          <ol ref=${list}>${(steps || []).map((s) => html`<li key=${s.t + s.cmd}><button type="button" onClick=${() => clock.seek(s.t)} title=${s.cmd}>
            <time>${clockStr(s.t)}</time><i class=${`k-${lane(s.kind)}`} title=${LANE_NAME[lane(s.kind)]}></i><code>${s.cmd}</code>
            <span class=${cx('viewport-exit', s.exit ? 'is-fail' : '')}>${s.exit ? `exit ${s.exit}` : s.dur != null ? `${s.dur < 10 ? s.dur.toFixed(1) : Math.round(s.dur)}s` : ''}</span></button></li>`)}
            ${steps && !steps.length && html`<li class="viewport-empty">No commands on record.</li>`}</ol>
          ${walled && html`<p class="viewport-foot">Seen from the walls: each command, where it ran, how long it took and how it ended. Its output went to the subject, and is on the screen only if the subject printed it.</p>`}
          ${meta.mode === 'reenacted' && html`<p class="viewport-foot">${MODE.reenacted.title}</p>`}
        </aside>
      </div>
      <footer class="viewport-deck">
        ${clock.own
          ? html`<button type="button" class="scope-btn scope-btn--play" onClick=${() => clock.play(!clock.playing)} aria-label=${clock.playing ? 'Pause' : 'Play'}><${Icon} name=${clock.playing ? 'pause' : 'play'} /></button>`
          : html`<span class="scope-follow">${meta.live ? 'live' : driveNote(clock)}</span>`}
        <${Readout} at=${clock.at} span=${span} />
        ${!meta.live && html`<${Track} tall span=${span} at=${clock.at} onSeek=${clock.seek} marks=${marks} markers=${meta.markers} lead=${meta.lead} />`}
        ${clock.own && html`<${Seg} small label="Playback speed" value=${clock.rate} options=${[1, 4, 16].map((n) => ({ value: n, label: `${n}×` }))} onChange=${clock.speed} />`}
      </footer>
    </div>
  </div>`;
}
const driveNote = (clock) => clock.note || 'following the tape';

// The monitor. `driven`: { t(): seconds or null, seek?(t), note } when something else owns the clock.
// `bind(clock)` hands the clock out, so a tape can scrub it; `onCursor(t)` reports where it is each frame.
export function ConsoleDeck({ id, heading, sub, span, marks, driven, bind, onCursor, refreshKey, startAt, open: openAtStart, compact }) {
  const { meta, error } = useConsole(id, refreshKey);
  const total = Math.max(1, span || meta?.duration || 1);
  const clock = useClock({ span: total, driven, startAt: startAt ?? total });
  clock.note = driven?.note;
  const [open, setOpen] = useState(!!openAtStart);
  useEffect(() => { bind?.(clock); return () => bind?.(null); }, [id, !!driven, total]);
  useFrame(() => onCursor?.(clock.own ? clock.at() : null), !!onCursor);
  useEffect(() => () => onCursor?.(null), [id]);
  const ready = meta?.available, mode = ready ? (meta.live ? 'live' : meta.mode) : null;
  return html`<section class=${cx('scope', compact && 'scope--compact', mode && `scope--${mode}`, !ready && 'scope--standby')} aria-label="Console">
    <header class="scope-rail">
      <span class="scope-title">Console</span>
      ${mode && html`<${Stamp} mode=${mode} short=${compact} />`}
      ${ready && !meta.live && html`<${Readout} at=${clock.at} span=${total} />`}
      ${ready && html`<button type="button" class="scope-btn" onClick=${() => setOpen(true)} aria-label="Open the console at reading size" title="Open at reading size"><${Icon} name="expand" /></button>`}
    </header>
    <div class="scope-glass">
      ${ready && html`<button type="button" class="scope-open" onClick=${() => setOpen(true)} aria-label="Open the console at reading size"></button>`}
      ${ready && html`<${Screen} key=${id + mode} id=${id} meta=${meta} at=${clock.at} />`}
      ${!ready && html`<div class="scope-standby"><span class="scope-standby-word">${error ? 'No signal' : !meta ? 'Standby' : meta.live ? 'No terminal' : 'Nothing to show'}</span>
        <p>${error ? 'The console could not be reached.' : !meta ? 'Looking for this attempt’s console.' : meta.reason}</p></div>`}
      <span class="scope-bolt" aria-hidden="true"></span><span class="scope-bolt" aria-hidden="true"></span><span class="scope-bolt" aria-hidden="true"></span><span class="scope-bolt" aria-hidden="true"></span>
    </div>
    <footer class="scope-bar">
      ${ready && !meta.live && clock.own && html`<button type="button" class="scope-btn scope-btn--play" onClick=${() => clock.play(!clock.playing)} aria-label=${clock.playing ? 'Pause' : 'Play'}><${Icon} name=${clock.playing ? 'pause' : 'play'} /></button>`}
      ${ready && !meta.live && html`<${Track} span=${total} at=${clock.at} onSeek=${clock.own || driven?.seek ? clock.seek : null} markers=${meta.markers} lead=${meta.lead} />`}
      ${ready && !meta.live && clock.own && html`<${Seg} small label="Playback speed" value=${clock.rate} options=${[1, 4, 16].map((n) => ({ value: n, label: `${n}×` }))} onChange=${clock.speed} />`}
      ${ready && !clock.own && !meta.live && html`<span class="scope-follow">${driveNote(clock)}</span>`}
      ${ready && meta.live && html`<span class="scope-follow">streaming from the room</span>`}
      ${!ready && html`<span class="scope-follow">${meta && !meta.live ? '' : 'waiting'}</span>`}
    </footer>
    ${open && ready && html`<${Portal}><${Viewport} id=${id} meta=${meta} clock=${clock} span=${total} marks=${marks} heading=${heading} sub=${sub} onClose=${() => setOpen(false)} /><//>`}
  </section>`;
}
