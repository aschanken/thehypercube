// Lens one, floor plans: a card a subject, a square a room, and a room is in the same place on every card.
// The card leads with attempts cleared, because rooms-cleared-every-time hides what a repeated series did;
// that stricter count sits beside it. The rail under the floor is the subject's series, oldest first: a bar's
// height is the share of its attempts that cleared. The A and B keys send the series shown to a compare bay.
import { html, cx, useState, useEffect, useRef } from '../../lib/h.js';
import { rooms } from '../../lib/store.js';
import { Seg, Outcome, Tape, Icon, Roll } from '../ui.js';
import { ago, usd, plural, pct, score, clockStr } from '../../lib/fmt.js';
import { realSeries, sidOf, iso, day, tally, stateOf, frac, sayCell, poolCell, poolStat, RoomCell, Stamps, BayKeys } from './parts.js';

const DAY = 86400;

// What a subject's floor shows when series `at` is the one looked at: that series' rooms, and behind them,
// dimmed, the last result of any room it did not enter.
export function floorOf(sub, at, all) {
  const sers = realSeries(sub);
  return rooms.value.map((r) => {
    if (all) { const c = poolCell(sers, r.id); return { room: r, cell: c, s: stateOf(c?.attempts) }; }
    let i = at, c = null;
    for (; i >= 0; i--) { c = sers[i]?.rooms[r.id]; if (c && (c.attempts || []).length) break; c = null; }
    if (!c) return { room: r, cell: null, s: 'never' };
    let before = null;
    for (let j = i - 1; j >= 0 && before == null; j--) before = frac(sers[j].rooms[r.id]?.attempts);
    const now = frac(c.attempts);
    return { room: r, cell: c, s: stateOf(c.attempts), old: i < at, series: sers[i], ch: i === at && before != null && now != null && now !== before ? (now > before ? 'up' : 'down') : null };
  });
}

// The tray under a floor: every attempt behind one square.
function Tray({ room, cell, ctx, close }) {
  const ref = useRef(null), list = cell.attempts || [];
  useEffect(() => { ctx.want(list.map((a) => a.run)); ref.current?.focus(); const key = (e) => e.key === 'Escape' && close(), out = (e) => ref.current && !ref.current.contains(e.target) && !e.target.closest('.ax-cell') && close(); addEventListener('keydown', key); addEventListener('mousedown', out); return () => { removeEventListener('keydown', key); removeEventListener('mousedown', out); }; }, [cell]);
  const span = Math.max(60, ...list.map((a) => a.agent_s || 0));
  return html`<div class="ax-tray" role="dialog" aria-label=${`Room ${room.designation}, every attempt`} tabindex="-1" ref=${ref}>
    <header><b>${room.designation}</b><span>${room.title}</span><em>${sayCell(list)}</em><button type="button" class="iconbtn" aria-label="Close" onClick=${close}><${Icon} name="x" size=${12} /></button></header>
    <ol>${list.map((a, i) => html`<li key=${a.run} class=${cx(a.comparable === false && 'is-out')}>
      <span class="ax-tray-n">${i + 1}</span><${Outcome} run=${a} long />
      <a class="ax-tray-tape" href=${`#/run/${a.run}`} aria-label="Open this attempt"><${Tape} tape=${ctx.tapes[a.run]} span=${span} lanes=${2} /></a>
      <span class="num">${a.agent_s != null ? clockStr(a.agent_s) : '–'}</span>
      <a class="iconbtn" href=${`#/run/${a.run}`} title="Open" aria-label="Open"><${Icon} name="open" /></a>${!a.live && html`<a class="iconbtn" href=${`#/run/${a.run}?replay=1`} title="Replay" aria-label="Replay"><${Icon} name="replay" /></a>`}
      ${a.comparable === false && html`<small>a development run: shown, never counted</small>`}</li>`)}</ol></div>`;
}

function Card({ sub, at, setAt, all, hot, setHot, ctx, open, setOpen }) {
  const sers = realSeries(sub), trials = sub.series.length - sers.length, cur = sers[at];
  const floor = floorOf(sub, at, all), pool = all ? sers : cur ? [cur] : [], st = poolStat(pool);
  const fresh = Date.now() / 1000 - sub.last_ts < DAY, liveRoom = sub.live && rooms.value.find((r) => r.id === sub.live.task);
  const n = rooms.value.length, cols = n <= 20 ? Math.ceil(n / 2) : 10;
  const [wide, setWide] = useState(false);
  const mine = open && open.key === sub.key ? floor.find((f) => f.room.id === open.room) : null;
  const report = !all && cur?.campaign && ctx.reportKeys.has(cur.campaign) ? cur.campaign : (sub.labels || []).map((l) => `s-${l}`).find((k) => ctx.reportKeys.has(k));
  const revs = [...new Set(pool.flatMap((s) => s.sandbox_revs || []))];
  return html`<article class=${cx('ax-card', sub.live ? 'is-live' : fresh && 'is-fresh', sub.baseline && 'is-baseline', mine && 'has-tray')}>
    <div class="ax-card-top"><span class="ax-harness">${sub.harness}</span><${Stamps} sub=${sub} />
      <span class="ax-when">${liveRoom ? html`<a href=${`#/run/${sub.live.run_id}`}>inside room ${liveRoom.designation} now</a>` : ago(iso(sub.last_ts))}</span></div>
    <h4 class=${cx('ax-model', String(sub.model).length > 26 ? 'is-longer' : String(sub.model).length > 16 && 'is-long')} title=${sub.labels?.length ? `filed as ${sub.labels.join(', ')}` : ''}>${sub.model}</h4>
    <div class="ax-setup">${sub.setup.length ? sub.setup.map((t) => html`<span class="ax-tag">${t}</span>`) : html`<span class="ax-none">default setup</span>`}</div>
    <div class="ax-floorwrap"><div class="ax-floor" style=${`--cols:${cols}`} onMouseLeave=${() => setHot(null)}>${floor.map((f) => html`<${RoomCell} key=${f.room.id} room=${f.room} cell=${f.cell} old=${f.old} ch=${f.ch} hot=${hot === f.room.id} onHot=${setHot} onOpen=${(id) => setOpen(mine && open.room === id ? null : { key: sub.key, room: id })} />`)}</div>
      ${mine?.cell && html`<${Tray} room=${mine.room} cell=${mine.cell} ctx=${ctx} close=${() => setOpen(null)} />`}</div>
    <div class="ax-line">${st.attempts ? html`<b><${Roll} text=${st.passed} /><small>/${st.attempts}</small></b><span class="ax-line-main">attempts cleared<i>${pct(st.rate)}</i></span>
        <span class="ax-line-side" title="Clean: rooms where every attempt cleared. Mean: the mean score of the attempts."><b>${st.clean}</b> of ${st.entered} ${st.entered === 1 ? 'room' : 'rooms'} clean${st.mean_score != null ? html` · mean <b>${score(st.mean_score)}</b>` : ''}</span>`
      : html`<span class="ax-line-main">${st.live ? 'first attempt under way' : 'nothing graded in this series'}</span>`}
      <span class="ax-line-cost">${st.cost_usd != null ? usd(st.cost_usd) : ''}</span></div>
    <div class="ax-rail"><div class="ax-rail-bars" role="group" aria-label="Series, oldest first">${sers.map((s, i) => { const id = sidOf(s), bay = ctx.dock.a.includes(id) ? 'a' : ctx.dock.b.includes(id) ? 'b' : null, r = s.attempts ? s.passed / s.attempts : 0;
          return html`<button type="button" key=${id} class=${cx('ax-bar', !all && i === at && 'is-on', s.live && 'is-live', bay && `in-${bay}`)} aria-pressed=${String(!all && i === at)} title=${`Series ${s.number}: ${day(s.started_ts)}, ${s.passed ?? 0} of ${s.attempts ?? 0} attempts cleared${s.note ? ' · ' + s.note : ''}${bay ? ` · in bay ${bay.toUpperCase()}` : ''}`} onClick=${() => setAt(sub.key, i)}><i style=${`height:${s.attempts ? Math.max(4, r * 100) : 0}%`}></i>${bay && html`<u>${bay.toUpperCase()}</u>`}</button>`; })}
        ${trials > 0 && html`<span class="ax-bar-loose" title=${`${plural(trials, 'trial run series', 'trial run series')} kept aside (smoke tests and the like)`}></span>`}</div>
      <div class="ax-rail-txt">${cur ? html`<b>${all ? `${sers.length} series together` : `Series ${cur.number} of ${sers.length}`}</b><span>${all ? `${day(sers[0].started_ts)} to ${day(sers[sers.length - 1].started_ts)}` : day(cur.started_ts)}${!all && st.repeat > 1 ? ` · ${st.repeat} attempts a room` : ''}</span>` : html`<b>Trial runs only</b><span>nothing run as a series yet</span>`}</div>
      <${BayKeys} sids=${pool.map(sidOf)} dock=${ctx.dock} what=${all ? 'these series' : `series ${cur?.number}`} /></div>
    ${cur && html`<div class="ax-foot">
      ${!all && (cur.note ? html`<button type="button" class=${cx('ax-note', wide && 'is-wide')} aria-expanded=${String(wide)} title=${wide ? 'Fold the note' : 'Read the whole note'} onClick=${() => setWide(!wide)}>${cur.note}</button>` : html`<p class="ax-note ax-note--none">${cur.campaign ? 'launched with no note' : `loose runs as ${cur.label}`}</p>`)}
      <div class="ax-foot-links">${!all && cur.campaign && html`<a class="link" href=${`#/campaign/${cur.campaign}`}>campaign</a>`}${report && html`<a class="link" href=${`#/report/${report}`}>report</a>`}
        ${revs.length > 1 && html`<span class="ax-warn" title="These attempts ran under different sandbox revisions, so their conditions differ.">sandbox rev ${revs.join(' and ')}</span>`}
        ${pool.some((s) => s.comparable === false) && html`<span class="ax-warn" title="Some attempts used a development switch (replay, a fault, a mounted harness). They are shown and never counted.">development runs left out</span>`}</div></div>`}
  </article>`;
}

// The readout: one fixed bar. Point at a square and it names that room on every card in scope.
function Readout({ id, shown, at, all }) {
  const room = rooms.value.find((r) => r.id === id);
  if (!room) return html`<div class="ax-readout is-idle"><div class="ax-readout-hint">Point at a square to see that room on every card. A square with attempts along its foot opens them. A bar on the rail is a series: press it to look at that one, and press <b>A</b> or <b>B</b> to send what is shown to a compare bay.</div></div>`;
  return html`<div class="ax-readout" aria-live="polite"><div class="ax-readout-room"><b>${room.designation}</b><div><span>${room.title}</span><small>${room.category} · ${plural(shown.length, 'card')}</small></div></div>
    <div class="ax-readout-cells">${shown.map((sub) => { const f = floorOf(sub, at(sub), all).find((x) => x.room.id === id), { n, p } = tally(f.cell?.attempts); return html`<div class="ax-readout-cell" key=${sub.key}><b>${sub.model}</b><small>${[sub.harness, ...sub.setup].join(' · ')}</small>
      <span class=${f.s === 'pass' ? 'is-ok' : f.s === 'fail' ? 'is-no' : ''}>${n > 1 ? `${p}/${n} cleared` : n ? (p ? 'cleared' : 'sealed') : f.s === 'live' ? 'inside now' : 'never entered'}${f.old ? ` · series ${f.series.number}` : ''}</span></div>`; })}</div></div>`;
}

export function FloorLens({ subs, ctx }) {
  const [group, setGroup] = useState('harness'), [order, setOrder] = useState('latest'), [show, setShow] = useState('latest');
  const [hot, setHot] = useState(null), [ats, setAts] = useState({}), [open, setOpen] = useState(null);
  const all = show === 'all';
  const at = (s) => Math.min(ats[s.key] ?? 1e9, realSeries(s).length - 1);
  const setAt = (key, i) => { setAts((a) => ({ ...a, [key]: i })); setOpen(null); };
  const rate = (s) => { const sers = realSeries(s), st = poolStat(all ? sers : sers[at(s)] ? [sers[at(s)]] : []); return st.rate ?? -1; };
  const list = subs.slice().sort((a, b) => a.baseline - b.baseline || (order === 'latest' ? b.last_ts - a.last_ts : rate(b) - rate(a) || b.last_ts - a.last_ts));
  const keyOf = (s) => (s.baseline ? 'Baselines' : group === 'harness' ? s.harness : group === 'model' ? s.model : group === 'class' ? s.class || 'unclassed' : '');
  const groups = []; list.forEach((s) => { const k = keyOf(s); let g = groups.find((x) => x.k === k); if (!g) groups.push(g = { k, subs: [] }); g.subs.push(s); });
  if (!list.length) return html`<div class="ax-empty">No subject fits this scope.</div>`;
  return html`<div class="ax-floorlens">
    <div class="ax-bar-row"><span class="label">Group by</span><${Seg} small label="Group by" value=${group} onChange=${setGroup} options=${['harness', 'model', 'class', { value: 'none', label: 'nothing' }]} />
      <span class="label">Order</span><${Seg} small label="Order" value=${order} onChange=${setOrder} options=${[{ value: 'latest', label: 'latest first' }, { value: 'cleared', label: 'most cleared' }]} />
      <span class="label">Show</span><${Seg} small label="Show" value=${show} onChange=${(v) => { setShow(v); setOpen(null); }} options=${[{ value: 'latest', label: 'one series' }, { value: 'all', label: 'all time' }]} />
      <div class="ax-legend" aria-hidden="true"><span><i class="ax-cell is-pass"></i>cleared</span><span><i class="ax-cell is-fail"></i>sealed</span><span><i class="ax-cell is-mixed has-pips"><span class="ax-pips"><i class="is-pass"></i><i class="is-fail"></i><i class="is-fail"></i></span></i>one square an attempt</span><span><i class="ax-cell is-pass is-old"></i>earlier series</span><span><i class="ax-cell is-never"></i>never entered</span><span><i class="ax-cell is-pass is-up"></i>better than before</span><span><i class="ax-cell is-fail is-down"></i>worse</span></div></div>
    ${groups.map((g) => html`<section class=${cx('ax-group', hot && 'is-dimmed')} key=${g.k}>
      ${g.k && html`<div class="ax-group-head"><h3>${g.k}</h3><span>${plural(g.subs.length, 'subject')} · ${g.subs.reduce((a, s) => a + realSeries(s).length, 0)} series</span><i></i></div>`}
      <div class="ax-cards">${g.subs.map((s) => html`<${Card} key=${s.key} sub=${s} at=${at(s)} setAt=${setAt} all=${all} hot=${hot} setHot=${setHot} ctx=${ctx} open=${open} setOpen=${setOpen} />`)}</div></section>`)}
    <${Readout} id=${hot} shown=${list} at=${at} all=${all} />
  </div>`;
}
