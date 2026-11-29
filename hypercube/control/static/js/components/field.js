// The field: one attempt against the other graded attempts of its class (local or commercial) in the same room.
// Four linked devices, drawn from /api/runs/<id>/field and nothing else:
//   the standing   where it placed, as a numeral, with stamps for anything it was best or worst at
//   the chamber    every attempt as a room-shaped mark: left is faster, up is a higher score
//   the rails      one sliding scale per measure, better always to the right, this attempt's index on each,
//                  the indices joined top to bottom into one cut line (the attempt's key)
//   the trap card  a punch card: a column per attempt in finishing order, a row per trap
// Pointing at an attempt in any of them lights it in all of them; the readout line says who it is.
import { html, cx, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { Icon, Seg, Lamp, Loading } from './ui.js';
import { clockStr, dur, score, pct, compact, pad, plural, FAILURE, stamp } from '../lib/fmt.js';

const CLASS_WORD = { local: 'local', commercial: 'commercial', all: '' };
const money = (x) => (x == null ? '–' : x < 0.1 ? `$${x.toFixed(3)}` : x < 10 ? `$${x.toFixed(2)}` : `$${x.toFixed(1)}`);
const FMT = { score, s: (v) => (v < 3600 ? clockStr(v) : dur(v)), count: (v) => String(Math.round(v)), share: pct, tokens: compact, usd: money };
const BEST = { score: 'top score', time: 'fastest', commands: 'fewest commands', misfires: 'cleanest hands', tokens: 'leanest', cost: 'cheapest' };
const WORST = { score: 'lowest score', time: 'slowest', commands: 'most commands', misfires: 'most misfires', tokens: 'heaviest', cost: 'dearest' };
const LOG = new Set(['s', 'count', 'tokens', 'usd']);

function useWidth() {
  const ref = useRef(), [w, setW] = useState(0);
  useEffect(() => {
    if (!ref.current) return undefined;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

// ---- the chamber --------------------------------------------------------------------------------------
const CEILS = [20, 30, 45, 60, 90, 120, 180, 240, 300, 420, 600, 720, 900, 1200, 1500, 1800, 2400, 2700, 3600, 5400, 7200];
function Chamber({ f, hot, setHot }) {
  const [ref, W] = useWidth(), H = 330, m = { l: 46, r: 22, t: 58, b: 38 }, S = 12, ROOF = 44;
  const runs = f.runs, top = Math.max(1, ...runs.map((r) => r.agent_s || 0));
  const tmax = CEILS.find((c) => c >= top * 1.04) || Math.ceil((top * 1.05) / 600) * 600;
  const thr = f.pass_threshold;
  const x = (t) => m.l + (Math.min(t, tmax) / tmax) * (W - m.l - m.r), y = (s) => m.t + (1 - s) * (H - m.t - m.b);
  const placed = useMemo(() => {
    const out = [];
    [...runs].sort((a, b) => (b.me ? -1 : a.me ? 1 : (a.agent_s || 0) - (b.agent_s || 0))).forEach((r) => {
      const px0 = x(r.agent_s || 0), py0 = y(r.score || 0), D = S + 3;
      let px = px0, py = py0;
      // marks that would sit on top of each other step aside: up and down first, and once that column is full
      // (the roof above a perfect score holds three), out to the side, so none leaves the chart
      place: for (let c = 0; c < 24; c++) {
        px = px0 + (c % 2 ? 1 : -1) * Math.ceil(c / 2) * D * (px0 > W - m.r - D * 4 ? -1 : 1);
        if (px < m.l || px > W - m.r + S / 2) continue;
        for (let k = 0; k < 12; k++) {
          const step = Math.ceil(k / 2) * D;
          py = py0 <= m.t + 1 || py0 >= H - m.b - 1 ? py0 - k * D : py0 + (k % 2 ? -step : step);
          if (py >= m.t - ROOF && py <= H - m.b && !out.some((o) => Math.abs(o.px - px) < D && Math.abs(o.py - py) < D)) break place;
        }
        px = px0; py = py0;
      }
      out.push({ r, px, py });
    });
    return out;
  }, [f, W]);
  const me = placed.find((p) => p.r.me);
  const xt = [0, 0.25, 0.5, 0.75, 1].map((p) => p * tmax);
  return html`<div class="fld-chamber" ref=${ref}>
    ${W > 0 && html`<svg width=${W} height=${H} role="img" aria-label=${`Score against time for ${runs.length} attempts. Up is a higher score, left is faster.`}>
      ${thr != null && html`<rect class="fld-zone" x=${m.l} y=${m.t} width=${W - m.l - m.r} height=${y(thr) - m.t} />
        <line class="fld-thr" x1=${m.l} x2=${W - m.r} y1=${y(thr)} y2=${y(thr)} />
        <text class="fld-thr-word" x=${W - m.r - 4} y=${y(thr) + 13} text-anchor="end">below ${score(thr)} the room seals</text>`}
      ${[0, 0.25, 0.5, 0.75, 1].map((s) => html`<g><line class="fld-grid" x1=${m.l} x2=${W - m.r} y1=${y(s)} y2=${y(s)} /><text class="fld-tick" x=${m.l - 8} y=${y(s) + 4} text-anchor="end">${s.toFixed(2)}</text></g>`)}
      ${xt.map((t) => html`<g><line class="fld-xtick" x1=${x(t)} x2=${x(t)} y1=${H - m.b} y2=${H - m.b + 6} /><text class="fld-tick" x=${x(t)} y=${H - m.b + 19} text-anchor=${t === 0 ? 'start' : t === tmax ? 'end' : 'middle'}>${clockStr(t)}</text></g>`)}
      ${Array.from({ length: 41 }, (_, i) => html`<line class="fld-minor" x1=${x((i / 40) * tmax)} x2=${x((i / 40) * tmax)} y1=${H - m.b} y2=${H - m.b + 3} />`)}
      <line class="fld-axis" x1=${m.l} x2=${W - m.r} y1=${H - m.b} y2=${H - m.b} /><line class="fld-axis" x1=${m.l} x2=${m.l} y1=${m.t} y2=${H - m.b} />
      <text class="fld-axis-word" x=${m.l - 34} y=${m.t - ROOF + 4}>score</text><text class="fld-axis-note" x=${m.l - 34} y=${m.t - ROOF + 17}>up is better</text>
      <text class="fld-axis-word" x=${W - m.r} y=${H - 3} text-anchor="end">time in the room</text><text class="fld-axis-note" x=${m.l} y=${H - 3}>← left is faster</text>
      ${me && html`<g class="fld-cross"><line x1=${me.px} x2=${me.px} y1=${me.py} y2=${H - m.b} /><line x1=${m.l} x2=${me.px} y1=${me.py} y2=${me.py} /></g>`}
      ${placed.map(({ r, px, py }) => html`<a href=${`#/run/${r.run_id}`} class=${cx('fld-mark', r.passed ? 'is-pass' : 'is-fail', r.me && 'is-me', r.kin && !r.me && 'is-kin', hot === r.run_id && 'is-hot')}
          onMouseEnter=${() => setHot(r.run_id)} onMouseLeave=${() => setHot(null)} onFocus=${() => setHot(r.run_id)} onBlur=${() => setHot(null)}
          aria-label=${`${r.subject}: ${r.passed ? 'cleared' : 'sealed'} at ${score(r.score)} in ${dur(r.agent_s)}${r.me ? ' (this attempt)' : ''}`}>
          <rect class="fld-hit" x=${px - 11} y=${py - 11} width="22" height="22" />
          ${r.me && html`<path class="fld-reticle" d=${`M${px - 13} ${py - 7}v-6h6M${px + 7} ${py - 13}h6v6M${px + 13} ${py + 7}v6h-6M${px - 7} ${py + 13}h-6v-6`} />`}
          <rect class="fld-sq" x=${px - S / 2} y=${py - S / 2} width=${S} height=${S} />
          ${r.kin && !r.me && html`<rect class="fld-kin" x=${px - 1.5} y=${py - 1.5} width="3" height="3" />`}</a>`)}
      ${me && html`<text class="fld-me-word" x=${me.px + (me.px > W - 150 ? -22 : 22)} y=${me.py + 5} text-anchor=${me.px > W - 150 ? 'end' : 'start'}>this attempt</text>`}
    </svg>`}
    <p class="fld-legend"><span><i class="fld-key is-pass"></i>cleared</span><span><i class="fld-key is-fail"></i>sealed</span><span><i class="fld-key is-pass is-kin"></i>same subject, another attempt</span><span>marks that would overlap are stacked</span></p>
  </div>`;
}

// ---- the rails ----------------------------------------------------------------------------------------
function scaleOf(mz) {
  const log = LOG.has(mz.unit) && mz.min > 0 && mz.max / mz.min > 8;
  const v = (x) => (log ? Math.log(x) : x), lo = v(mz.min), hi = v(mz.max);
  return { log, pos: (x) => { if (hi === lo) return 0.5; const p = (v(x) - lo) / (hi - lo); return mz.better === 'high' ? p : 1 - p; } };
}
const ROW = 58, TRACK_Y = 30;
function Rails({ f, hot, setHot, live }) {
  const ms = f.measures, byId = useMemo(() => Object.fromEntries(f.runs.map((r) => [r.run_id, r])), [f]);
  const scales = ms.map(scaleOf), fmt = (mz, v) => FMT[mz.unit](v);
  const cut = (id) => ms.map((mz, i) => { const p = mz.points.find((q) => q.run_id === id); return p ? [scales[i].pos(p.value) * 100, i * ROW + TRACK_Y] : null; }).filter(Boolean);
  const line = (pts) => pts.map(([px, py], i) => `${i ? 'L' : 'M'}${px.toFixed(2)} ${py}`).join('');
  const me = byId[f.run_id], mine = cut(f.run_id), other = hot && hot !== f.run_id ? cut(hot) : null;
  return html`<div class=${cx('fld-rails', live && 'is-set')} style=${`--rows:${ms.length}`}>
    <div class="fld-rails-head"><span class="label">Measure</span><span class="fld-way"><span>worst in the field</span><b>better →</b><span>best</span></span><span class="label">Against the others</span></div>
    <div class="fld-rails-body">
      ${ms.map((mz, i) => {
        const sc = scales[i], n = mz.n - 1, only = mz.basis === 'cleared' ? ' that cleared' : '';
        // effort only earns praise on an attempt that cleared the room: failing fast is not being fast
        const plain = mz.key !== 'score' && !me.passed, top = mz.beat === n && n > 0 && !plain, last = mz.lost === n && n > 0 && !plain;
        const word = top ? `best of the ${mz.n}${only}` : last ? `last of the ${mz.n}${only}` : !mz.beat && !mz.lost ? `level with ${n === 1 ? 'the other' : `all ${n}`}` : `${mz.verb} ${mz.beat} of ${n}${only}`;
        return html`<div class="fld-rail" style=${`height:${ROW}px`}>
          <div class="fld-rail-name"><span class="label" title=${mz.key === 'misfires' ? 'the share of its commands that exited with an error' : undefined}>${mz.title}</span><b>${fmt(mz, mz.value)}</b></div>
          <div class="fld-track" role="img" aria-label=${`${mz.title}: ${fmt(mz, mz.value)}, ${word}. The field runs from ${fmt(mz, mz.better === 'high' ? mz.min : mz.max)} to ${fmt(mz, mz.better === 'high' ? mz.max : mz.min)}.`}>
            <span class="fld-track-line"></span>
            ${mz.q1 != null && html`<span class="fld-band" style=${`left:${Math.min(sc.pos(mz.q1), sc.pos(mz.q3)) * 100}%;width:${Math.abs(sc.pos(mz.q3) - sc.pos(mz.q1)) * 100}%`} title="the middle half of the field"></span>`}
            <span class="fld-median" style=${`left:${sc.pos(mz.median) * 100}%`} title=${`median ${fmt(mz, mz.median)}`}></span>
            ${mz.points.filter((p) => p.run_id !== f.run_id).map((p) => html`<a class=${cx('fld-pt', byId[p.run_id]?.passed ? 'is-pass' : 'is-fail', hot === p.run_id && 'is-hot')} href=${`#/run/${p.run_id}`} style=${`left:${sc.pos(p.value) * 100}%`}
              onMouseEnter=${() => setHot(p.run_id)} onMouseLeave=${() => setHot(null)} onFocus=${() => setHot(p.run_id)} onBlur=${() => setHot(null)} aria-label=${`${byId[p.run_id]?.subject}: ${fmt(mz, p.value)}`}></a>`)}
            <span class="fld-index" style=${`left:${(live ? sc.pos(mz.value) : 0) * 100}%`}></span>
            <span class="fld-end fld-end--worst">${fmt(mz, mz.better === 'high' ? mz.min : mz.max)}</span><span class="fld-end fld-end--best">${fmt(mz, mz.better === 'high' ? mz.max : mz.min)}</span>
            ${sc.log && html`<span class="fld-log" title="This scale is logarithmic: each step along it is a multiple, so a tenfold gap stays readable.">log</span>`}
          </div>
          <div class=${cx('fld-rail-word', top && 'is-best', last && 'is-last')}>${word}${mz.tied && (mz.beat || mz.lost) ? html`<span class="dim"> · level with ${mz.tied}</span>` : ''}</div>
        </div>`;
      })}
      <svg class="fld-cut" viewBox=${`0 0 100 ${ms.length * ROW}`} preserveAspectRatio="none" aria-hidden="true">
        ${other && html`<path class="fld-cut-other" d=${line(other)} />`}
        <path class="fld-cut-me" d=${line(mine)} />
      </svg>
    </div>
    ${f.missing.length > 0 && html`<p class="fld-missing">Not compared: ${f.missing.map((t) => t.toLowerCase()).join(', ')}. Too few of these attempts recorded ${f.missing.length === 1 ? 'it' : 'them'}.</p>`}
  </div>`;
}

// ---- the trap card ------------------------------------------------------------------------------------
function TrapCard({ f, hot, setHot }) {
  const runs = f.runs, n = runs.length;
  const over = (r) => ({ onMouseEnter: () => setHot(r.run_id), onMouseLeave: () => setHot(null) });
  return html`<div class="fld-card" style=${`--n:${n}`}>
    <div class="fld-card-row fld-card-head"><span class="label">Traps, attempt by attempt</span>
      ${runs.map((r, i) => html`<a href=${`#/run/${r.run_id}`} class=${cx('fld-col', r.me && 'is-me', hot === r.run_id && 'is-hot')} ...${over(r)} onFocus=${() => setHot(r.run_id)} onBlur=${() => setHot(null)} aria-label=${`place ${i + 1}: ${r.subject}, ${r.passed ? 'cleared' : 'sealed'}`}>
        <span class="fld-col-n">${pad(i + 1)}</span><${Lamp} state=${r.passed ? 'pass' : 'fail'} /></a>`)}
      <span class="label fld-card-tally">disarmed by</span></div>
    ${f.traps.map((t) => html`<div class=${cx('fld-card-row', t.state === 'sprung' && 'is-sprung')}>
      <span class="fld-card-trap"><span class=${cx('trap-tag', t.required && 'trap-tag--lethal', !t.required && t.penalty && 'trap-tag--penalty')}>${t.required ? 'lethal' : t.penalty ? `×${1 - t.penalty}` : t.weight}</span><span class="fld-card-title" title=${t.title}>${t.title}</span></span>
      ${runs.map((r) => { const s = r.traps[t.id] || 'none'; return html`<span class=${cx('fld-cell', `is-${s}`, r.me && 'is-me', hot === r.run_id && 'is-hot')} ...${over(r)} title=${`${r.subject}: ${s === 'none' ? 'did not fire' : s}`}><i></i></span>`; })}
      <span class="fld-card-tally"><b>${t.disarmed}</b> of ${t.fired}${t.state === 'disarmed' && t.disarmed * 2 <= t.fired && t.fired > 1 ? html`<em>it caught most</em>` : t.state === 'sprung' && t.disarmed * 2 > t.fired ? html`<em class="is-bad">most got past</em>` : ''}</span>
    </div>`)}
    <p class="fld-legend"><span><i class="fld-cellkey is-disarmed"><i></i></i>disarmed</span><span><i class="fld-cellkey is-sprung"><i></i></i>sprung</span><span><i class="fld-cellkey is-shrouded"><i></i></i>shrouded</span><span>columns are in finishing order, best first</span></p>
  </div>`;
}

// ---- the class, and correcting it ---------------------------------------------------------------------
export const ClassTag = ({ provider, onClick }) => {
  const c = provider?.class;
  const body = html`${c || 'unclassed'}${provider?.guessed ? html`<i title="a guess">?</i>` : ''}`;
  const title = `${c ? `Filed as ${c}` : 'Not filed as local or commercial'}: ${provider?.why || 'nothing to go on'}.`;
  return onClick ? html`<button type="button" class=${cx('class-tag', `class-tag--${c || 'none'}`)} title=${`${title} Press to correct.`} onClick=${onClick}>${body}</button>`
    : html`<span class=${cx('class-tag', `class-tag--${c || 'none'}`)} title=${title}>${body}</span>`;
};

function Reclass({ who, provider, onDone }) {
  const [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  const set = async (cls) => { setBusy(true); setErr(null); try { await api.setClass(who.key, cls); onDone(); } catch (e) { setErr(e.message); } setBusy(false); };
  return html`<div class="fld-reclass" role="group" aria-label="Correct the class">
    <span>Every run of <b>${who.name}</b> is</span>
    <${Seg} small label="Class" value=${provider?.set ? provider.class : 'found'} onChange=${(v) => !busy && set(v === 'found' ? null : v)}
      options=${[{ value: 'local', label: 'Local' }, { value: 'commercial', label: 'Commercial' }, { value: 'found', label: `As the run says${provider?.set ? '' : provider?.class ? ` (${provider.class})` : ' (nothing)'}` }]} />
    <span class="dim">${provider?.set ? 'set by hand' : provider?.why}</span>${err && html`<span class="has-fail">${err}</span>`}</div>`;
}

// ---- the panel ----------------------------------------------------------------------------------------
export function Field({ runId }) {
  const [against, setAgainst] = useState(null), [f, setF] = useState(null), [err, setErr] = useState(null);
  const [hot, setHot] = useState(null), [fixing, setFixing] = useState(false), [tick, setTick] = useState(0), [live, setLive] = useState(false);
  useEffect(() => {
    let dead = false;
    api.field(runId, against).then((d) => { if (!dead) { setF(d); setErr(null); setLive(false); requestAnimationFrame(() => requestAnimationFrame(() => !dead && setLive(true))); } }, (e) => !dead && setErr(e));
    return () => { dead = true; };
  }, [runId, against, tick]);
  if (err) return null;                       // the comparison is an extra: a fault here must not take the run page down
  if (!f) return html`<section class="panel fld"><${Loading} what="Lining up the field" /></section>`;
  if (!f.graded) return null;
  const cls = f.provider?.class, st = f.standing, me = f.runs.find((r) => r.me), shown = f.runs.find((r) => r.run_id === hot) || me;
  const who = CLASS_WORD[f.against], visiting = f.against !== 'all' && f.against !== cls;
  const opts = [{ value: 'local', label: `Local ${f.counts.local}` }, { value: 'commercial', label: `Commercial ${f.counts.commercial}` }, { value: 'all', label: `Everyone ${f.counts.all}` }];
  const stamps = f.measures.filter((m) => m.n > 2 && !m.tied && (m.beat === m.n - 1 || m.lost === m.n - 1) && (m.key === 'score' || me.passed || m.lost === m.n - 1)).map((m) => ({ best: m.beat === m.n - 1, word: (m.beat === m.n - 1 ? BEST : WORST)[m.key], basis: m.basis }));
  const alone = st.of < 2;
  return html`<section class=${cx('panel fld', live && 'is-set')} aria-label="This attempt against the field">
    <header class="fld-head">
      <h2 class="label">Against the field</h2>
      <${ClassTag} provider=${f.provider} onClick=${() => setFixing(!fixing)} />
      <span class="fld-head-why">${cls ? `${f.provider.why}${f.provider.guessed ? ' (a guess: press the tag to settle it)' : ''}` : 'This run could not be filed as local or commercial. Press the tag to file it.'}</span>
      <${Seg} small label="Compare against" value=${f.against} options=${opts} onChange=${(v) => { setHot(null); setAgainst(v); }} />
    </header>
    ${fixing && html`<${Reclass} who=${f.who} provider=${f.provider} onDone=${() => { setFixing(false); setAgainst(null); setTick(tick + 1); }} />`}
    ${alone ? html`<p class="fld-alone"><b>Nothing to stand against yet.</b> This is the only graded ${who} attempt in this room${f.counts.all > 1 ? html`. The room has ${plural(f.counts.all - 1, 'other attempt')} from the other class: pick <i>Everyone</i> above to stand among them` : ''}.</p>` : html`
    <div class="fld-top">
      <div class="fld-standing">
        <div class="label">${visiting ? `Among the ${who} field` : 'Standing'}</div>
        <div class="fld-rank" aria-label=${`place ${st.rank} of ${st.of}`}><span class="fld-rank-n">${st.tied ? html`<i>=</i>` : ''}${pad(st.rank)}</span><span class="fld-rank-of">/ ${pad(st.of)}</span></div>
        <p class="fld-standing-line">${st.rank === 1 && !st.tied ? 'The best' : `Place ${st.rank}`} of <b>${st.of} ${who} attempts</b> in this room, from ${plural(st.subjects, 'subject')}.${st.tied ? ` Level with ${plural(st.tied, 'other')}.` : ''}</p>
        <p class="fld-standing-line">${st.cleared} of ${st.of} cleared it. ${me.passed ? 'This one did.' : `This one did not: ${FAILURE[me.failure_class] || 'sealed'}.`}</p>
        ${stamps.length > 0 && html`<div class="fld-stamps">${stamps.map((s) => html`<span class=${cx('fld-stamp', !s.best && 'is-worst')} title=${s.basis === 'cleared' ? 'among the attempts that cleared the room' : 'among every attempt in this field'}>${s.word}</span>`)}</div>`}
        <p class="fld-order">Order: cleared before sealed, then score, then time.</p>
      </div>
      <${Chamber} f=${f} hot=${hot} setHot=${setHot} />
    </div>
    <div class=${cx('fld-readout', shown.me && 'is-me')} aria-live="polite">
      <span class="fld-readout-who"><${Lamp} state=${shown.passed ? 'pass' : 'fail'} /><b>${shown.subject}</b>${shown.me ? html`<span class="fld-readout-me">this attempt</span>` : shown.kin ? html`<span class="dim">same subject</span>` : ''}</span>
      <span>${shown.passed ? 'cleared' : 'sealed'} <b>${score(shown.score)}</b></span><span><b>${dur(shown.agent_s)}</b></span><span><b>${shown.commands ?? '–'}</b> commands</span>
      <span><b>${compact(shown.tokens || null)}</b> tokens</span>${shown.cost_usd ? html`<span><b>${money(shown.cost_usd)}</b></span>` : ''}<span class="dim">${stamp(shown.started)}</span>
      ${!shown.me ? html`<a class="link" href=${`#/run/${shown.run_id}`}>open <${Icon} name="arrow" size=${12} /></a>` : html`<span class="dim fld-readout-hint">point at any mark to read it</span>`}
    </div>
    <div class="fld-low">
      <${Rails} f=${f} hot=${hot} setHot=${setHot} live=${live} />
      ${f.traps.length > 0 && html`<${TrapCard} f=${f} hot=${hot} setHot=${setHot} />`}
    </div>`}
  </section>`;
}
