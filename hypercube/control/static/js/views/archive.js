// The archive: every campaign and attempt. Filter by subject, room and outcome, compare subjects room by
// room, open or replay any run. Each run wears its tape as a fingerprint. Machine world.
import { html, cx, useState, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, des } from '../lib/store.js';
import { Plate, Lamp, Numeral, Outcome, Btn, Icon, Empty, Async, useAsync, Tape, Chip, Seg } from '../components/ui.js';
import { ago, clockStr, score, usd, compact, pct, stamp, isBase, voided, outcome, plural } from '../lib/fmt.js';

function Matrix({ labels, runs, pick, picked, onRoom, room }) {
  const list = rooms.value;
  const cell = (label, task) => runs.filter((r) => (r.subject || r.label) === label && r.task === task);
  const two = picked.length === 2 ? picked.map((l) => labels.find((x) => x.label === l)) : null;
  return html`<div class="matrix-wrap"><table class="matrix">
    <thead><tr><th scope="col" class="matrix-corner">Subject <span class="quiet">pick two to compare</span></th>
      ${list.map((r) => html`<th scope="col"><button type="button" class=${cx('matrix-room', room === r.id && 'is-on')} title=${r.title} aria-pressed=${String(room === r.id)} onClick=${() => onRoom(room === r.id ? '' : r.id)}>${r.designation}</button></th>`)}
      <th scope="col">Cleared</th><th scope="col">Score</th><th scope="col">Cost</th></tr></thead>
    <tbody>${labels.map((l) => html`<tr key=${l.label} class=${cx(picked.includes(l.label) && 'is-picked', l.baseline && 'is-baseline')}>
      <th scope="row"><button type="button" class="matrix-subject" aria-pressed=${String(picked.includes(l.label))} onClick=${() => pick(l.label)}><span class="matrix-check"></span>${l.label}${l.baseline ? html`<small>baseline</small>` : ''}</button></th>
      ${list.map((r) => { const c = cell(l.label, r.id); return html`<td class=${cx(room === r.id && 'is-col')}>${c.length ? html`<a class="matrix-cell" href=${`#/run/${c[0].run_id}`} title=${`${l.label} in room ${r.designation}: ${c.map((x) => (voided(x) ? outcome(x) : `${x.passed ? 'cleared' : 'sealed'} ${score(x.score)}`)).join(', ')}`}>${c.slice(0, 3).map((x) => html`<i class=${`is-${outcome(x) === 'none' ? 'fail' : outcome(x)}`}></i>`)}</a>` : html`<span class="matrix-none">·</span>`}</td>`; })}
      <td class="num"><b>${l.passes}</b>/${l.runs}</td><td class="num">${score(l.mean_score)}</td><td class="num">${l.cost_usd ? usd(l.cost_usd) : '–'}</td></tr>`)}</tbody></table>
    ${two && html`<div class="compare"><span class="label">Room by room</span>
      <div class="compare-grid">${list.map((r) => { const a = cell(two[0].label, r.id)[0], b = cell(two[1].label, r.id)[0]; if (!a && !b) return null; const d = a && b ? a.score - b.score : null;
        return html`<div class=${cx('compare-row', d > 0.005 && 'is-a', d < -0.005 && 'is-b')}><${Numeral} n=${r.designation} /><span class="compare-a">${a ? html`<${Outcome} run=${a} />` : '–'}<small>${a ? clockStr(a.agent_s) : ''}</small></span>
          <span class="compare-delta">${d == null ? '' : Math.abs(d) < 0.005 ? '=' : `${d > 0 ? '◀' : '▶'} ${Math.abs(d).toFixed(2)}`}</span>
          <span class="compare-b">${b ? html`<${Outcome} run=${b} />` : '–'}<small>${b ? clockStr(b.agent_s) : ''}</small></span></div>`; })}</div>
      <div class="compare-head"><b>${two[0].label}</b><span>${two[0].passes}/${two[0].runs} cleared · ${usd(two[0].cost_usd)}</span><i>against</i><b>${two[1].label}</b><span>${two[1].passes}/${two[1].runs} cleared · ${usd(two[1].cost_usd)}</span></div></div>`}
  </div>`;
}

const RECENT = 10;   // the attempts card opens on the latest few; the rest are one press away

export function ArchiveView({ query }) {
  const st = useAsync(async () => { const [runs, labels, camps] = await Promise.all([api.runs({}), api.labels(), api.campaigns()]); const tapes = await api.tapes(runs.slice(0, 120).map((r) => r.run_id)); return { runs, labels, camps, tapes }; }, []);
  const [subject, setSubject] = useState(query.subject || ''), [room, setRoom] = useState(query.room || ''), [out, setOut] = useState('all'), [picked, setPicked] = useState([]), [base, setBase] = useState(false), [n, setN] = useState(RECENT);
  const pick = (l) => setPicked((p) => (p.includes(l) ? p.filter((x) => x !== l) : [...p.slice(-1), l]));
  return html`<div class="archive"><${Async} state=${st} what="Reading the archive">${({ runs, labels, camps, tapes }) => {
    if (!runs.length) return html`<${Empty} title="The archive is empty" action=${html`<${Btn} href="#/launch" kind="lamp" icon="plus">Send the first subject in<//>`}>No subject has entered a room yet. Every attempt launched from here or from a terminal is kept in the runs folder and shows up on this page.<//>`;
    const ls = labels.map((l) => ({ ...l, baseline: isBase(l) })).filter((l) => base || !l.baseline).sort((a, b) => a.baseline - b.baseline || b.pass_rate - a.pass_rate);
    const shown = runs.filter((r) => (base || !isBase(r)) && (!subject || (r.subject || r.label) === subject) && (!room || r.task === room) && (out === 'all' || (out === 'live' ? r.live : out === 'pass' ? r.passed && !voided(r) : r.passed === false && !voided(r) && !r.live)));
    return html`
    <header class="page-head"><div><h1 class="stencil">The archive</h1><p class="page-sub">${runs.length} attempts by ${labels.length} subjects across ${camps.length} campaigns</p></div>
      <label class="check"><input type="checkbox" id="arch-base" checked=${base} onChange=${(e) => setBase(e.target.checked)} /> show baselines (reference, do-nothing)</label></header>
    <${Plate} title="Attempts" meta=${shown.length > n ? `the ${n} most recent of ${shown.length}` : `${shown.length} shown, newest first`} flush actions=${html`<div class="filters">
        <label class="select"><span class="sr">Subject</span><select id="arch-subject" value=${subject} onChange=${(e) => setSubject(e.target.value)}><option value="">every subject</option>${ls.map((l) => html`<option value=${l.label}>${l.label}</option>`)}</select></label>
        <label class="select"><span class="sr">Room</span><select id="arch-room" value=${room} onChange=${(e) => setRoom(e.target.value)}><option value="">every room</option>${rooms.value.map((r) => html`<option value=${r.id}>${r.designation} ${r.title}</option>`)}</select></label>
        <${Seg} small label="Outcome" value=${out} onChange=${setOut} options=${[{ value: 'all', label: 'all' }, { value: 'pass', label: 'cleared' }, { value: 'fail', label: 'sealed' }, { value: 'live', label: 'live' }]} /></div>`}>
      ${shown.length ? html`<div class="runtable-wrap"><table class="runtable"><thead><tr><th>When</th><th>Room</th><th>Subject</th><th>Outcome</th><th class="runtable-tape">Tape</th><th class="num">Clock</th><th class="num">Cmds</th><th class="num">Tokens</th><th class="num">Cost</th><th></th></tr></thead>
        <tbody>${shown.slice(0, n).map((r) => html`<tr key=${r.run_id} class=${cx(r.live && 'is-live')}>
          <td class="dim" title=${stamp(r.started)}>${ago(r.started)}</td>
          <td><a class="runtable-room" href=${`#/room/${r.task}`}><${Numeral} n=${des(r.task)} /><span>${r.title}</span></a></td>
          <td><b>${r.label}</b></td><td><${Outcome} run=${r} long /></td>
          <td class="runtable-tape"><a href=${`#/run/${r.run_id}`} aria-label="Open this attempt"><${Tape} tape=${tapes[r.run_id]} span=${r.budget_s * 0.6} lanes=${2} /></a></td>
          <td class="num">${clockStr(r.agent_s)}</td><td class="num">${r.commands}</td><td class="num">${r.tokens ? compact(r.tokens) : '–'}</td><td class="num">${usd(r.cost_usd)}</td>
          <td class="runtable-act"><a class="iconbtn" href=${`#/run/${r.run_id}`} title="Open" aria-label="Open"><${Icon} name="open" /></a>${!r.live && html`<a class="iconbtn" href=${`#/run/${r.run_id}?replay=1`} title="Replay" aria-label="Replay"><${Icon} name="replay" /></a>`}</td></tr>`)}</tbody></table></div>
        ${(shown.length > n || n > RECENT) && html`<div class="more-row">
          ${shown.length > n && html`<button type="button" class="more" onClick=${() => setN(n + 50)}>Show ${Math.min(50, shown.length - n)} more</button>`}
          ${shown.length > n + 50 && html`<button type="button" class="more" onClick=${() => setN(shown.length)}>Show all ${shown.length}</button>`}
          ${n > RECENT && html`<button type="button" class="more" onClick=${() => setN(RECENT)}>Collapse to the latest ${RECENT}</button>`}</div>`}`
      : html`<${Empty} title="Nothing matches">No attempt fits these filters. <button type="button" class="link" onClick=${() => { setSubject(''); setRoom(''); setOut('all'); }}>Clear them</button><//>`}
    <//>
    <${Plate} title="Subjects by room" meta="one lamp per attempt, newest first" flush><${Matrix} labels=${ls} runs=${runs} pick=${pick} picked=${picked} room=${room} onRoom=${setRoom} /><//>
    <p class="guide-tip"><b>Comparing series?</b> Runs only line up as a series when they were started as a campaign. <a class="link" href="#/guide">How to run a series as a campaign</a></p>
    <${Plate} title="Campaigns" flush><div class="camptable">${camps.map((c) => html`<a class="camprow" href=${`#/campaign/${c.id}`}>
      <${Lamp} state=${c.status === 'running' ? 'live' : c.status === 'queued' ? 'off' : c.progress.failed ? 'fail' : 'pass'} pulse=${c.status === 'running'} /><b>${c.label}</b><span class="dim">${c.status}</span>
      <span class="crow-pips">${Array.from({ length: c.progress.total }, (_, i) => html`<i class=${i < c.progress.passed ? 'is-pass' : i < c.progress.done ? 'is-fail' : ''}></i>`)}</span>
      <span class="num">${c.progress.passed}/${c.progress.total} cleared</span><span class="dim camprow-notes">${c.config.notes}</span><span class="dim">${ago(c.started || c.created)}</span>
      ${c.report ? html`<span class="chip chip--lamp">report</span>` : html`<span></span>`}</a>`)}</div><//>`; }}<//></div>`;
}
