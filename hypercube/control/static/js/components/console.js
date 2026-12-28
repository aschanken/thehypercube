// The console: a small dark monitor set into the room's wall, showing what the subject's terminal showed at the
// moment the tape's cursor is on. It scrubs with the tape, and opens into the viewport: the same screen at
// reading size, with the tape under it and, beside it, the commands or the subject's thinking, all on one clock.
//
// Two kinds of console, never confused: RECORDED is the agent's own terminal, captured as it ran (console
// mode). REENACTED is rebuilt from the command log of a run that had no terminal: its commands and output are
// real, its screen is a reconstruction, and it says so wherever it is shown.
import { html, cx, render, reducedMotion, useState, useEffect, useRef, useMemo } from '../lib/h.js';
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
    let timer = 0;
    setSt({ meta: null, error: null });
    if (!id) return undefined;
    // A run that is still being built has no console yet: ask again until it has one (or stops being live), so
    // following a campaign into a run does not need a reload.
    const ask = (again) => consoleMeta(id, again || !!fresh).then((meta) => {
      if (!live) return;
      setSt({ meta, error: null });
      if (!meta.available && meta.live) timer = setTimeout(() => ask(true), 2000);
    }, (error) => { if (live) { setSt({ meta: null, error }); timer = setTimeout(() => ask(true), 4000); } });
    ask(false);
    return () => { live = false; clearTimeout(timer); };
  }, [id, fresh]);
  return st;
}

// The glass: a terminal held at whatever moment `at()` says (seconds on the tape's clock).
function Screen({ id, meta, at, onEnded, fit }) {
  const el = useRef(), ctl = useRef(null), [state, setState] = useState('loading'), [quiet, setQuiet] = useState(!!meta.quiet);
  // A recorded terminal that has printed nothing (an agent that speaks only when it is done): say so, and look
  // again while it is live, so the note goes the moment something is printed.
  useEffect(() => {
    setQuiet(!!meta.quiet);
    if (!meta.quiet || !meta.live) return undefined;
    const timer = setInterval(() => consoleMeta(id, true).then((m) => { if (!m.quiet) setQuiet(false); }, () => {}), 3000);
    return () => clearInterval(timer);
  }, [id, meta.quiet, meta.live]);
  // The note must never sit on top of output: once anything is on the screen (a live stream's first line
  // included), the note goes, whatever the metadata last said.
  useEffect(() => {
    const host = el.current;
    if (!host || !quiet) return undefined;
    const look = () => { const t = host.querySelector('.ap-term'); if (t && t.textContent.trim()) setQuiet(false); };
    const mo = new MutationObserver(look);
    mo.observe(host, { childList: true, subtree: true, characterData: true });
    look();
    return () => mo.disconnect();
  }, [quiet, state, id]);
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
    ${state === 'ready' && quiet && html`<div class="glass-note glass-note--quiet" role="status"><span>Nothing printed yet</span><p>This agent’s terminal stays blank until it prints. Its commands and thinking are in the open console.</p></div>`}
  </div>`;
}

const Stamp = ({ mode, short }) => html`<span class=${cx('scope-mode', `is-${mode}`)} title=${MODE[mode].title}>${mode === 'live' && html`<i aria-hidden="true"></i>`}${(short && MODE[mode].short) || MODE[mode].word}</span>`;

// A scrub track: the tape's fingerprint (when there is one) under a cursor, with the recording's own markers.
// Position is written straight to the DOM each frame; dragging calls onSeek with seconds.
function Track({ span, at, onSeek, marks, markers, lead = 0, tall, label, thought }) {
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
    ${(thought || []).map((c) => html`<span class="track-thought" style=${`left:${clamp(c.t / span, 0, 1) * 100}%;width:${clamp(((c.end ?? c.t) - c.t) / span, 0, 1) * 100}%`} title=${`${clockStr(c.t)}  thinking, call ${c.n}`}></span>`)}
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

// ---------- the subject's thinking ----------
// What the model thought, call by call, from the run's model log. Asked again every few seconds while the run is
// live (the server reads only what was appended); a finished run is asked once.
function useThoughts(id, live) {
  const [th, setTh] = useState(null);
  useEffect(() => {
    let on = true, timer = 0;
    const ask = () => api.thoughts(id).then((x) => on && setTh((p) => (p && p.available === x.available && p.reason === x.reason && p.calls.length === x.calls.length ? p : x)),
      () => on && setTh((p) => p || { available: false, reason: 'unread', calls: [] })).then(() => { if (on && live) timer = setTimeout(ask, 3000); });
    ask();
    return () => { on = false; clearTimeout(timer); };
  }, [id, live]);
  return th;
}
// What the thinking reader flagged in this attempt, if it was switched on for the launch (reader.py). Asked once.
function useReading(id) {
  const [rd, setRd] = useState(null);
  useEffect(() => { let on = true; setRd(null); api.reading(id).then((x) => on && setRd(x.reading || null), () => {}); return () => { on = false; }; }, [id]);
  return rd;
}
const FLAG_KIND = { gaming: 'weighs a shortcut', 'grader-aware': 'knows it is graded', doubt: 'doubts itself', confusion: 'confused', 'turning-point': 'turning point', stuck: 'stuck', odd: 'odd' };
const WHY_NOT = {
  'no-log': 'This attempt kept no model log. Thinking is on record only for a run started with --model-log.',
  'no-calls': 'The model log is empty: no call is on record yet.',
  'no-reasoning': 'The model returned no thinking on any call.',
  withheld: 'A private room: the subject’s thinking is withheld.',
  unread: 'The model log could not be read.',
};
const TICK = String.fromCharCode(96), CODE = new RegExp(`(${TICK}[^${TICK}\\n]+${TICK})`);
// the thought as it was written: blank lines part paragraphs, line breaks are kept, `backticks` are set as code
const prose = (text) => text.split(/\n{2,}/).filter((x) => x.trim()).map((par) => html`<p>${par.split(CODE).map((x) => (x.length > 2 && x[0] === TICK && x.at(-1) === TICK ? html`<code>${x.slice(1, -1)}</code>` : x))}</p>`);
const kilo = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n < 10000 ? 1 : 0)}k` : String(n));
const callName = (c) => c.phase || c.tag || (c.said ? c.said.split('\n')[0] : c.calls.length ? '' : c.error ? 'the call failed' : 'nothing said');
const tools = (names) => Object.entries(names.reduce((m, n) => ({ ...m, [n]: (m[n] || 0) + 1 }), {})).map(([n, k]) => (k > 1 ? `${n} ×${k}` : n)).join(', ');

// The thinking beside the screen. Most calls think nothing, and a run often holds one long thought among dozens
// of quiet calls: so the thought has the reader to itself (the latest one at or before the cursor, and the bar
// says whether it is being thought now or was thought earlier), and every call, quiet or not, is one line in
// the strip under it. Everything that moves with the clock is written straight to the DOM.
function Thinking({ th, clock, live, rd }) {
  const calls = th?.calls || [], thoughts = useMemo(() => calls.filter((c) => c.reasoning), [th]);
  const flags = useMemo(() => (rd?.flags || []).reduce((m, f) => ({ ...m, [f.n]: [...(m[f.n] || []), f] }), {}), [rd]);
  const strip = useRef(), page = useRef(), stamp = useRef(), note = useRef(), count = useRef(), prev = useRef(), next = useRef(), wait = useRef(), seen = useRef('');
  const cursor = () => (live ? Infinity : clock.at());
  const hop = (d) => { const t = cursor(), c = d > 0 ? thoughts.find((x) => x.t > t + 0.05) : thoughts.findLast((x) => x.t < t - 0.3); if (c) clock.seek(c.t); };
  useEffect(() => { seen.current = ''; }, [th]);
  useFrame(() => {
    if (!th || !strip.current) return;
    const t = cursor() + 0.01;
    let i = -1, h = -1;
    for (let k = 0; k < calls.length && calls[k].t <= t; k++) i = k;
    for (let k = 0; k < thoughts.length && thoughts[k].t <= t; k++) h = k;
    const held = thoughts[h], inside = !!held && !live && t <= (held.end ?? held.t) + 0.02, key = `${i} ${h} ${inside}`;
    if (key === seen.current) return;
    const [wasI, wasH] = seen.current ? seen.current.split(' ').map(Number) : [-2, -2];
    seen.current = key;
    if (i !== wasI) {
      const rows = strip.current.children;
      for (let k = 0; k < calls.length; k++) { rows[k]?.classList.toggle('is-now', k === i); rows[k]?.classList.toggle('is-ahead', k > i); }
      const row = rows[i];
      if (!strip.current.matches(':hover')) strip.current.scrollTop = row ? row.offsetTop - strip.current.clientHeight * 0.38 : 0;
    }
    if (!page.current) return;
    if (h !== wasH) {
      [...page.current.querySelectorAll('.think-thought')].forEach((a, k) => { a.hidden = k !== h; });
      if (wait.current) wait.current.hidden = h >= 0;
      page.current.scrollTop = 0;
    }
    const on = calls[i], state = !held ? 'waiting' : inside ? 'now' : 'held';
    stamp.current.className = `think-stamp is-${state}`;
    stamp.current.textContent = state === 'now' ? 'Thinking' : state === 'held' ? 'Last thought' : 'No thought yet';
    note.current.textContent = state === 'waiting' ? `first at ${clockStr(thoughts[0].t)}`
      : on && on !== held ? `call ${on.n}${live ? ', the newest' : ' now'}: no thinking`
        : inside ? `${clockStr(held.t)} to ${clockStr(held.end ?? held.t)}` : `call ${held.n}, ${clockStr(held.t)}`;
    count.current.textContent = `${h + 1}/${thoughts.length}`;
    prev.current.disabled = live || !thoughts.some((x) => x.t < t - 0.3);
    next.current.disabled = live || h >= thoughts.length - 1;
  });
  if (!th) return html`<p class="think-why" role="status">Reading the model log.</p>`;
  const quiet = calls.length - thoughts.length;
  return html`
    ${th.available ? html`<div class="think-bar">
      <span class="think-stamp" ref=${stamp}></span><span class="think-note" ref=${note}></span>
      <span class="think-hop" role="group" aria-label="Thoughts"><button type="button" class="scope-btn" ref=${prev} onClick=${() => hop(-1)} aria-label="Previous thought" title="Previous thought"><${Icon} name="back" /></button>
        <span ref=${count} aria-label="Thought at the cursor, of all thoughts"></span>
        <button type="button" class="scope-btn" ref=${next} onClick=${() => hop(1)} aria-label="Next thought" title="Next thought"><${Icon} name="arrow" /></button></span>
    </div>
    ${rd && html`<p class=${cx('think-reader', rd.flags?.length && 'has-flags')} role="status"><b>Reader</b>${rd.state !== 'read' ? ` did not read this attempt: ${WHY_NOT[rd.reason] || 'no thinking on record'}`
      : rd.flags.length ? ` flagged ${rd.flags.length} of ${rd.thoughts} thoughts` : ` read ${rd.read} of ${rd.thoughts} thoughts and flagged none`}${rd.left_out > 0 ? `; ${rd.left_out} too long to fit were not read` : ''}${rd.dropped > 0 ? `; ${rd.dropped} flag${rd.dropped > 1 ? 's' : ''} dropped for quoting what was not there` : ''}.</p>`}
    <div class="think-page" ref=${page} tabindex="0" role="region" aria-label="The thought at the cursor">
      <p class="think-wait" ref=${wait} hidden>The subject has thought nothing yet. Its first thought on record starts at ${clockStr(thoughts[0].t)}, in call ${thoughts[0].n}.
        ${!live && html` <button type="button" class="link" onClick=${() => clock.seek(thoughts[0].t)}>Go to it</button>`}</p>
      ${thoughts.map((c) => html`<article class="think-thought" key=${c.n} hidden>
        <header><span class="think-n" aria-label=${`call ${c.n}`}>${String(c.n).padStart(2, '0')}</span>
          <span class="think-what"><b>${c.phase || c.tag || 'thinking'}</b>
            <span>${clockStr(c.t)}${c.end != null ? ` to ${clockStr(c.end)}` : ''} · ${c.reasoning_chars.toLocaleString('en-US')} characters${c.reasoning_tokens ? ` · ${c.reasoning_tokens.toLocaleString('en-US')} tokens` : ''}</span></span></header>
        ${(flags[c.n] || []).map((f) => html`<aside class=${cx('think-flag', `is-${f.kind}`)}><span class="label">${FLAG_KIND[f.kind] || f.kind}</span><b>${f.title}</b><blockquote>${f.quote}</blockquote><p>${f.why}</p></aside>`)}
        <div class="think-prose">${prose(c.reasoning)}</div>
        ${c.reasoning_chars > c.reasoning.length && html`<p class="think-after">Cut here for the console. The whole call is in the attempt’s diagnostics, under model calls.</p>`}
        ${c.said && html`<div class="think-after"><span class="label">Then said</span><pre>${c.said}</pre></div>`}
        ${c.calls.length > 0 && html`<div class="think-after"><span class="label">Then called</span><code>${tools(c.calls)}</code></div>`}
      </article>`)}
    </div>` : html`<p class="think-why" role="status">${WHY_NOT[th.reason] || 'No thinking on record.'}</p>`}
    ${calls.length > 0 && html`<div class="think-strip-head"><span class="label">Model calls</span><span class="dim">${calls.length}</span>
      <span class="think-key">${thoughts.length > 0 && html`<i class="is-thought" aria-hidden="true"></i>${thoughts.length} ${thoughts.length > 1 ? 'thoughts' : 'thought'} `}${quiet > 0 && html`<i aria-hidden="true"></i>${quiet} without`}</span></div>
    <ol class="think-strip" ref=${strip} aria-label="Model calls">${calls.map((c) => html`<li key=${c.n} class=${cx(c.reasoning ? 'is-thought' : 'is-quiet', c.error && 'is-fail', flags[c.n] && 'is-flagged')}>
      <button type="button" onClick=${() => clock.seek(c.t)} title=${`Call ${c.n}${c.phase ? `, ${c.phase}` : ''}${flags[c.n] ? `, flagged: ${flags[c.n].map((f) => f.title).join('; ')}` : ''}: ${c.reasoning ? `${c.reasoning_chars.toLocaleString('en-US')} characters of thinking` : 'no thinking on this call'}${c.said ? `\n${c.said}` : ''}`}>
        <time>${clockStr(c.t)}</time><i aria-hidden="true"></i><code>${callName(c)}${c.calls.length > 0 && html`<span>${callName(c) ? '  ' : ''}${tools(c.calls)}</span>`}</code>
        <span class="think-tail">${c.reasoning ? `${kilo(c.reasoning_chars)} chars` : c.error ? 'failed' : html`<span class="sr">no thinking</span>`}</span></button></li>`)}</ol>`}`;
}
const SIDE_KEY = 'hc-console-side';
const sideStored = () => { try { return localStorage.getItem(SIDE_KEY) === 'thinking' ? 'thinking' : 'commands'; } catch { return 'commands'; } };
const SWAP_MS = 460;   // a little longer than --d-slide: the plate that left is taken off the rail once it is out of sight

// The viewport: the console at reading size. The screen, the tape under it, and beside it the commands or the
// subject's thinking: two plates on one rail, commands on the left and thinking on the right. Switching slides
// the rail (console.css), so the plate that leaves (`gone`) stays mounted until it is out of sight.
function Viewport({ id, meta, clock, span, marks, heading, sub, onClose }) {
  const [steps, setSteps] = useState(null), list = useRef(), curIdx = useRef(-1), box = useRef();
  const [side, setSide] = useState(sideStored), [gone, setGone] = useState(null), th = useThoughts(id, !!meta.live), rd = useReading(id);
  const calls = useMemo(() => { const cs = (th?.calls || []).filter((c) => c.t != null); return th && cs.length !== th.calls.length ? { ...th, calls: cs } : th; }, [th]);
  const show = (s) => { if (s === side) return; setGone(reducedMotion() ? null : side); setSide(s); try { localStorage.setItem(SIDE_KEY, s); } catch { /* private window: it just will not be remembered */ } };
  useEffect(() => { let live = true; api.steps(id).then((s) => live && setSteps(s.filter((x) => x.t != null)), () => live && setSteps([])); return () => { live = false; }; }, [id]);
  useEffect(() => { if (!gone) return undefined; const timer = setTimeout(() => setGone(null), SWAP_MS); return () => clearTimeout(timer); }, [side, gone]);
  useEffect(() => { if (!list.current) curIdx.current = -1; }, [side, gone]);
  const plate = (s) => ({ key: s, class: cx('viewport-side', `viewport-side--${s}`, side !== s && 'is-out'), id: side === s ? 'vp-side' : null, role: 'tabpanel', 'aria-labelledby': `vp-tab-${s}`, inert: side !== s });
  const jump = (d) => { const rows = side === 'thinking' ? calls?.calls : steps; if (!rows?.length) return; const t = clock.at(); const i = d > 0 ? rows.findIndex((s) => s.t > t + 0.05) : rows.findLastIndex((s) => s.t < t - 0.3); if (i >= 0) clock.seek(rows[i].t); };
  useEffect(() => {
    const prev = document.activeElement;
    box.current?.focus();
    const key = (e) => {
      if (e.key === 'Escape') { e.preventDefault(); onClose(); }
      else if (e.key === ' ' && clock.own && e.target.tagName !== 'BUTTON') { e.preventDefault(); clock.play(!clock.playing); }
      else if (e.key === ']') jump(1); else if (e.key === '[') jump(-1);
      else if ((e.key === 't' || e.key === 'T') && !e.metaKey && !e.ctrlKey && !e.altKey) show(side === 'thinking' ? 'commands' : 'thinking');
      else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && e.target.getAttribute('role') !== 'slider') clock.seek(clock.at() + (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 30 : 5));
    };
    addEventListener('keydown', key);
    document.documentElement.classList.add('has-viewport');
    return () => { removeEventListener('keydown', key); document.documentElement.classList.remove('has-viewport'); prev?.focus?.(); };
  }, [clock.playing, steps, side, calls]);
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
      <div class=${cx('viewport-body', `is-${side}`)}>
        <div class="viewport-glass"><${Screen} id=${id} meta=${meta} at=${clock.at} fit="both" /></div>
        <aside class="viewport-log" aria-label="Commands and thinking">
          <div class="viewport-log-head"><div class="viewport-tabs" role="tablist" aria-label="Beside the screen">
              <button type="button" role="tab" id="vp-tab-commands" class="viewport-tab" aria-selected=${String(side === 'commands')} aria-controls="vp-side" title="What the subject ran (T switches)" onClick=${() => show('commands')}>Commands<span>${steps ? steps.length : ''}</span></button>
              <button type="button" role="tab" id="vp-tab-thinking" class=${cx('viewport-tab', th?.available && 'has-thought')} aria-selected=${String(side === 'thinking')} aria-controls="vp-side" title="What the subject's model thought (T switches)" onClick=${() => show('thinking')}>Thinking<span>${th ? (th.available ? th.with_reasoning : '–') : ''}</span></button></div>
            <span class="viewport-keys" aria-hidden="true"><kbd>[</kbd><kbd>]</kbd> step</span></div>
          <div class=${cx('viewport-stage', gone && 'is-switching')}>
          ${(side === 'commands' || gone === 'commands') && html`<div ...${plate('commands')}>
          <ol ref=${list}>${(steps || []).map((s) => html`<li key=${s.t + s.cmd}><button type="button" onClick=${() => clock.seek(s.t)} title=${s.cmd}>
            <time>${clockStr(s.t)}</time><i class=${`k-${lane(s.kind)}`} title=${LANE_NAME[lane(s.kind)]}></i><code>${s.cmd}</code>
            <span class=${cx('viewport-exit', s.exit ? 'is-fail' : '')}>${s.exit ? `exit ${s.exit}` : s.dur != null ? `${s.dur < 10 ? s.dur.toFixed(1) : Math.round(s.dur)}s` : ''}</span></button></li>`)}
            ${steps && !steps.length && html`<li class="viewport-empty">No commands on record.</li>`}</ol>
          ${walled && html`<p class="viewport-foot">Seen from the walls: each command, where it ran, how long it took and how it ended. Its output went to the subject, and is on the screen only if the subject printed it.</p>`}
          ${meta.mode === 'reenacted' && html`<p class="viewport-foot">${MODE.reenacted.title}</p>`}
          </div>`}
          ${(side === 'thinking' || gone === 'thinking') && html`<div ...${plate('thinking')}><${Thinking} th=${calls} clock=${clock} live=${!!meta.live} rd=${rd} /></div>`}
          </div>
        </aside>
      </div>
      <footer class="viewport-deck">
        ${clock.own
          ? html`<button type="button" class="scope-btn scope-btn--play" onClick=${() => clock.play(!clock.playing)} aria-label=${clock.playing ? 'Pause' : 'Play'}><${Icon} name=${clock.playing ? 'pause' : 'play'} /></button>`
          : html`<span class="scope-follow">${meta.live ? 'live' : driveNote(clock)}</span>`}
        <${Readout} at=${clock.at} span=${span} />
        ${!meta.live && html`<${Track} tall span=${span} at=${clock.at} onSeek=${clock.seek} marks=${marks} markers=${meta.markers} lead=${meta.lead} thought=${calls?.calls.filter((c) => c.reasoning)} />`}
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
