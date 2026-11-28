// Subjects: one floor plan each. A square per room, ten to a row, and a room is in the same place on every
// card, so a longer room list makes the cards taller and never wider. Bright squares are the series shown, dim
// ones an earlier series' result. The rail under a floor is the subject's series, oldest to newest.
import { html, cx, useState, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms } from '../lib/store.js';
import { Seg } from './ui.js';
import { ago, usd, plural } from '../lib/fmt.js';

const DAY = 86400;
const iso = (ts) => (ts ? new Date(ts * 1000).toISOString() : null);
const day = (ts) => { if (!ts) return ''; const d = new Date(ts * 1000), now = new Date(); const same = d.toDateString() === now.toDateString(); return `${same ? 'today' : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`; };
const frac = (c) => (c && c.n ? c.cleared / c.n : null);
const state = (c) => (!c ? 'never' : c.live && !c.n ? 'live' : !c.n ? 'never' : c.cleared === c.n ? 'pass' : c.cleared ? 'mixed' : 'fail');
const WORD = { pass: 'cleared', fail: 'sealed', mixed: 'cleared some attempts', never: 'never entered', live: 'inside now' };
export const realSeries = (s) => s.series.filter((x) => !x.trial);

// What a subject's floor shows when series `at` is the one looked at.
export function floorOf(sub, at, all) {
  const sers = realSeries(sub);
  return rooms.value.map((r) => {
    if (all) {
      const c = sers.reduce((a, s) => { const x = s.rooms[r.id]; return x ? { n: a.n + x.n, cleared: a.cleared + x.cleared, live: a.live || x.live, run: x.run || a.run, best: Math.max(a.best || 0, x.best || 0) } : a; }, { n: 0, cleared: 0, live: false, run: null, best: null });
      return { room: r, cell: c, s: state(c.n || c.live ? c : null), series: null };
    }
    let i = at, c = null;
    for (; i >= 0; i--) { c = sers[i]?.rooms[r.id]; if (c && (c.n || c.live)) break; c = null; }
    if (!c) return { room: r, cell: null, s: 'never' };
    let before = null;
    for (let j = i - 1; j >= 0 && before == null; j--) before = frac(sers[j].rooms[r.id]);
    const now = frac(c);
    return { room: r, cell: c, s: state(c), old: i < at, series: sers[i], ch: i === at && before != null && now != null && now !== before ? (now > before ? 'up' : 'down') : null };
  });
}

function Card({ sub, at, setAt, all, hot, setHot, picked, pick, versus }) {
  const sers = realSeries(sub), trials = sub.series.length - sers.length, cur = sers[at];
  const floor = floorOf(sub, at, all);
  const entered = floor.filter((f) => f.s !== 'never' && f.s !== 'live'), ok = floor.filter((f) => f.s === 'pass').length;
  const fresh = Date.now() / 1000 - sub.last_ts < DAY;
  const liveRoom = sub.live && rooms.value.find((r) => r.id === sub.live.task);
  const cost = all ? sers.reduce((a, s) => a + (s.cost_usd || 0), 0) || null : cur?.cost_usd;
  return html`<article class=${cx('sub', sub.live ? 'is-live' : fresh && 'is-fresh', picked && 'is-picked', sub.baseline && 'is-baseline')}>
    <div class="sub-top"><span class="sub-harness">${sub.harness}</span>
      <span class="sub-when">${liveRoom ? html`<a href=${`#/run/${sub.live.run_id}`}>inside room ${liveRoom.designation} now</a>` : ago(iso(sub.last_ts))}</span>
      <button type="button" class="sub-pick" aria-pressed=${String(!!picked)} title="Pick to compare" aria-label=${`Pick ${sub.name} to compare`} onClick=${() => pick(sub.key)}></button></div>
    <h4 class="sub-model" title=${sub.labels.length ? `filed as ${sub.labels.join(', ')}` : ''}>${sub.model}</h4>
    <div class="sub-setup">${sub.setup.length ? sub.setup.map((t) => html`<span class="sub-tag">${t}</span>`) : html`<span class="sub-none">default setup</span>`}</div>
    <div class="floor" onMouseLeave=${() => setHot(null)}>${floor.map((f) => { const cls = cx('cell', f.s, f.old && 'old', f.ch, hot === f.room.id && 'hot'); const tip = `Room ${f.room.designation} ${f.room.title}: ${f.cell && f.cell.n > 1 ? `cleared ${f.cell.cleared} of ${f.cell.n}` : WORD[f.s]}${f.old ? ', from an earlier series' : ''}`;
      return f.cell?.run ? html`<a key=${f.room.id} class=${cls} href=${`#/run/${f.cell.run}`} title=${tip} onMouseEnter=${() => setHot(f.room.id)} onFocus=${() => setHot(f.room.id)}>${f.room.designation}</a>` : html`<span key=${f.room.id} class=${cls} title=${tip} onMouseEnter=${() => setHot(f.room.id)}>${f.room.designation}</span>`; })}</div>
    <div class="sub-line"><b>${ok}<small> of ${entered.length} cleared</small></b><span>${all ? plural(sers.length, 'series', 'series') + ' together' : cur?.repeat > 1 ? `${cur.repeat} attempts a room` : 'one attempt a room'}</span><span class="r">${cost != null ? usd(cost) : ''}</span></div>
    <div class="sxrail"><div class="sxrail-bars" role="group" aria-label="Series, oldest first">${sers.map((s, i) => html`<button type="button" key=${s.id} class=${cx('sxrail-bar', !all && i === at && 'is-on', versus === i && 'is-b', s.live && 'is-live')} aria-pressed=${String(i === at)} title=${`Series ${s.number}: ${day(s.started_ts)}, ${s.cleared} of ${s.entered} cleared${s.note ? ' · ' + s.note : ''}`} onClick=${() => setAt(sub.key, i)}><i style=${`height:${s.entered ? Math.max(6, (s.cleared / s.entered) * 100) : 0}%`}></i></button>`)}
        ${trials > 0 && html`<span class="sxrail-loose" title=${`${plural(trials, 'trial run series', 'trial run series')} kept aside (smoke tests and the like)`}></span>`}</div>
      <div class="sxrail-txt">${cur ? html`<b>${all ? `${sers.length} series` : `Series ${cur.number} of ${sers.length}`}${cur.campaign && !all ? html` <a class="link" href=${`#/campaign/${cur.campaign}`}>campaign</a>` : ''}</b><em>${day(cur.started_ts)}${cur.note ? ` · ${cur.note}` : cur.campaign ? '' : ` · loose runs as ${cur.label}`}</em>` : html`<b>Trial runs only</b><em>nothing run as a series yet</em>`}</div></div>
  </article>`;
}

function Readout({ id, shown, at, all }) {
  const room = rooms.value.find((r) => r.id === id);
  if (!room) return html`<div class="sx-readout is-idle"><div class="ro-hint">Point at a square to see that room on every card. Click it to open the attempt. Click a bar to look at an earlier series; pick two cards, or one card with two series, to compare.</div></div>`;
  return html`<div class="sx-readout"><div class="ro-room"><b>${room.designation}</b><div><span>${room.title}</span><small>${room.category} · the same square on every card</small></div></div>
    ${shown.slice(0, 6).map((sub) => { const f = floorOf(sub, at(sub), all).find((x) => x.room.id === id); return html`<div class="ro-cell" key=${sub.key}><b>${sub.harness} / ${sub.model}</b><span class=${f.s === 'pass' ? 'ok' : f.s === 'fail' || f.s === 'mixed' ? 'no' : ''}>${f.cell && f.cell.n > 1 ? `cleared ${f.cell.cleared} of ${f.cell.n}` : WORD[f.s]}</span>${f.series ? ` · series ${f.series.number}` : ''}</div>`; })}</div>`;
}

function Compare({ a, b }) {
  // a and b are {sub, series}; a is the newer or the first picked
  const rows = rooms.value.map((r) => ({ r, x: frac(a.series.rooms[r.id]), y: frac(b.series.rooms[r.id]) })).filter((q) => q.x != null || q.y != null);
  const both = rows.filter((q) => q.x != null && q.y != null), up = both.filter((q) => q.x > q.y).length, down = both.filter((q) => q.x < q.y).length;
  const same = a.sub.key === b.sub.key, name = (p) => (same ? `Series ${p.series.number}` : `${p.sub.harness} / ${p.sub.model}`);
  const line = (p) => html`<b>${name(p)}</b> ${same ? '' : `series ${p.series.number} · `}${day(p.series.started_ts)}${p.series.note ? ` · ${p.series.note}` : ''}${p.series.cost_usd != null ? ` · ${usd(p.series.cost_usd)}` : ''}`;
  return html`<div class="cmp"><div><h4>${name(a)} against ${name(b).replace('Series', 'series')}</h4>${same && html`<p>${a.sub.name}</p>`}
      <div class="vs"><div class="a"><i></i><span>${line(a)}</span></div><div class="b"><i></i><span>${line(b)}</span></div></div>
      <p class="cmp-sum">${both.length ? html`<b class="ok">${plural(up, 'room')} better</b>, <b class="no">${down} worse</b>, ${both.length - up - down} the same${rows.length > both.length ? html`, ${rows.length - both.length} entered by only one` : ''}.` : 'They have no room in common.'}</p></div>
    <div class="cmp-rows">${rows.map(({ r, x, y }) => html`<div class="cmp-row" key=${r.id}><b>${r.designation}</b><span title=${r.title}>${r.title}</span>
      <div class=${cx('bar a', x == null && 'none')}><i style=${`width:${(x || 0) * 100}%`}></i></div><div class=${cx('bar b', y == null && 'none')}><i style=${`width:${(y || 0) * 100}%`}></i></div>
      <em class=${x == null || y == null ? 'eq' : x > y ? 'up' : x < y ? 'down' : 'eq'}>${x == null || y == null ? '·' : x > y ? '▲' : x < y ? '▼' : '='}</em></div>`)}</div></div>`;
}

function Names({ reload }) {
  const [rows, setRows] = useState(null), [edit, setEdit] = useState({}), [err, setErr] = useState('');
  useMemo(() => { api.subjectNames().then(setRows).catch((e) => setErr(e.message)); }, []);
  const val = (r, k) => (edit[r.label]?.[k] ?? (k === 'setup' ? r.setup.join(', ') : r[k]));
  const set = (r, k, v) => setEdit((e) => ({ ...e, [r.label]: { ...(e[r.label] || {}), [k]: v } }));
  const save = async (r) => { setErr(''); try { setRows(await api.setSubjectName(r.label, { harness: val(r, 'harness'), model: val(r, 'model'), setup: val(r, 'setup'), trial: val(r, 'trial') })); setEdit((e) => ({ ...e, [r.label]: undefined })); reload(); } catch (e) { setErr(e.message); } };
  const reset = async (r) => { setRows(await api.dropSubjectName(r.label)); setEdit((e) => ({ ...e, [r.label]: undefined })); reload(); };
  if (!rows) return html`<div class="names"><p class="dim">${err || 'Reading the labels'}</p></div>`;
  return html`<div class="names"><p class="names-lede">Every label in the archive and the three parts it is filed under. Where the parts were read from the label or the command, they are a guess: correct any row and it moves to the right card. Labels with the same three parts share a card.</p>
    ${err && html`<p class="names-err" role="alert">${err}</p>`}
    <div class="names-wrap"><table class="names-table"><thead><tr><th>label on the runs</th><th>harness</th><th>model</th><th>setup</th><th>trial</th><th></th></tr></thead><tbody>
      ${rows.map((r) => html`<tr key=${r.label}><td class="names-label"><code>${r.label}</code>${r.guessed && html`<small>guessed</small>`}</td>
        <td><input class="input input--code" aria-label=${`Harness for ${r.label}`} value=${val(r, 'harness')} onInput=${(e) => set(r, 'harness', e.target.value)} /></td>
        <td><input class="input input--code" aria-label=${`Model for ${r.label}`} value=${val(r, 'model')} onInput=${(e) => set(r, 'model', e.target.value)} /></td>
        <td><input class="input input--code" aria-label=${`Setup for ${r.label}`} placeholder="default" value=${val(r, 'setup')} onInput=${(e) => set(r, 'setup', e.target.value)} /></td>
        <td><input type="checkbox" aria-label=${`${r.label} is a trial`} checked=${!!val(r, 'trial')} onChange=${(e) => set(r, 'trial', e.target.checked)} /></td>
        <td class="names-act"><button type="button" class="btn" disabled=${!edit[r.label]} onClick=${() => save(r)}>Save</button>${!r.guessed && html`<button type="button" class="link" onClick=${() => reset(r)}>read it again</button>`}</td></tr>`)}
    </tbody></table></div></div>`;
}

export function Subjects({ subjects, showBase, reload }) {
  const [group, setGroup] = useState('harness'), [order, setOrder] = useState('latest'), [show, setShow] = useState('latest');
  const [hot, setHot] = useState(null), [ats, setAts] = useState({}), [picked, setPicked] = useState([]), [names, setNames] = useState(false);
  const all = show === 'all';
  const at = (s) => Math.min(ats[s.key] ?? 1e9, realSeries(s).length - 1);
  const setAt = (key, i) => setAts((a) => ({ ...a, [key]: i }));
  const pick = (key) => setPicked((p) => (p.includes(key) ? p.filter((x) => x !== key) : [...p, key].slice(-2)));
  const cleared = (s) => { const f = floorOf(s, at(s), all); return f.filter((x) => x.s === 'pass').length; };
  const list = subjects.filter((s) => showBase || !s.baseline).slice().sort((a, b) => a.baseline - b.baseline || (order === 'latest' ? b.last_ts - a.last_ts : cleared(b) - cleared(a) || b.last_ts - a.last_ts));
  const keyOf = (s) => (s.baseline ? 'Baselines' : group === 'harness' ? s.harness : group === 'model' ? s.model : '');
  const groups = []; list.forEach((s) => { const k = keyOf(s); let g = groups.find((x) => x.k === k); if (!g) groups.push(g = { k, subs: [] }); g.subs.push(s); });
  const ps = picked.map((k) => list.find((s) => s.key === k)).filter(Boolean);
  let cmp = null, versus = {};
  if (ps.length === 2) { const [x, y] = ps.map((sub) => ({ sub, series: realSeries(sub)[at(sub)] })); if (x.series && y.series) cmp = { a: x, b: y }; }
  else if (ps.length === 1 && at(ps[0]) > 0) { const sub = ps[0], sers = realSeries(sub); cmp = { a: { sub, series: sers[at(sub)] }, b: { sub, series: sers[at(sub) - 1] } }; versus = { [sub.key]: at(sub) - 1 }; }
  if (!list.length) return html`<div class="sx-empty">No subject has entered a room yet.</div>`;
  return html`<div class="sx">
    <div class="sx-bar"><span class="label">Group by</span><${Seg} small label="Group by" value=${group} onChange=${setGroup} options=${['harness', 'model', { value: 'none', label: 'nothing' }]} />
      <span class="label">Order</span><${Seg} small label="Order" value=${order} onChange=${setOrder} options=${[{ value: 'latest', label: 'latest first' }, { value: 'cleared', label: 'most cleared' }]} />
      <span class="label">Show</span><${Seg} small label="Show" value=${show} onChange=${setShow} options=${[{ value: 'latest', label: 'one series' }, { value: 'all', label: 'all time' }]} />
      <button type="button" class=${cx('chip', names && 'is-on')} aria-pressed=${String(names)} onClick=${() => setNames(!names)}>Correct names</button>
      <div class="sx-legend" aria-hidden="true"><span><i class="cell pass"></i>cleared</span><span><i class="cell fail"></i>sealed</span><span><i class="cell mixed"></i>some attempts</span><span><i class="cell pass old"></i>earlier series</span><span><i class="cell never"></i>never entered</span><span><i class="cell pass up"></i>better than before</span><span><i class="cell fail down"></i>worse</span></div></div>
    ${names && html`<${Names} reload=${reload} />`}
    ${groups.map((g) => html`<section class=${cx('sx-group', hot && 'dimmed')} key=${g.k}>
      ${g.k && html`<div class="sx-group-head"><h3>${g.k}</h3><span>${plural(g.subs.length, group === 'model' && g.k !== 'Baselines' ? 'harness' : 'setup', group === 'model' && g.k !== 'Baselines' ? 'harnesses' : 'setups')} · ${g.subs.reduce((a, s) => a + realSeries(s).length, 0)} series</span><i></i></div>`}
      <div class="sx-cards">${g.subs.map((s) => html`<${Card} key=${s.key} sub=${s} at=${at(s)} setAt=${setAt} all=${all} hot=${hot} setHot=${setHot} picked=${picked.includes(s.key)} pick=${pick} versus=${versus[s.key]} />`)}</div></section>`)}
    ${cmp ? html`<${Compare} ...${cmp} />` : ps.length === 1 ? html`<div class="sx-readout is-idle"><div class="ro-hint">Pick a second card to compare the two, or click a later bar on this one to compare that series with the one before it.</div></div>` : ''}
    <${Readout} id=${hot} shown=${list} at=${at} all=${all} />
  </div>`;
}
