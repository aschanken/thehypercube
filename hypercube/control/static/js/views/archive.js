// The archive: every campaign and attempt. Filter by subject, room and outcome, compare subjects room by
// room, open or replay any run. Each run wears its tape as a fingerprint. Machine world.
import { html, cx, useState, useRef, useEffect } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, des, liveRuns, campaigns } from '../lib/store.js';
import { Subjects } from '../components/subjects.js';
import { Plate, Lamp, Numeral, Outcome, Btn, Icon, Empty, Async, useAsync, Tape, Chip, Seg, Progress } from '../components/ui.js';
import { ago, clockStr, score, usd, compact, pct, stamp, isBase, voided, outcome, plural, campWord } from '../lib/fmt.js';

const RECENT = 10;   // the attempts card opens on this many

export function ArchiveView({ query }) {
  const st = useAsync(async () => { const [runs, camps, subs] = await Promise.all([api.runs({}), api.campaigns(), api.subjects()]); return { runs, camps, subs }; }, []);
  // tapes are fetched for the rows on screen, whichever they are, and kept
  const [tapes, setTapes] = useState({}), asked = useRef(new Set());
  const wantTapes = (ids) => { const need = ids.filter((id) => !asked.current.has(id)); if (!need.length) return; need.forEach((id) => asked.current.add(id)); api.tapes(need).then((t) => setTapes((old) => ({ ...old, ...t })), () => need.forEach((id) => asked.current.delete(id))); };
  // the archive follows the machine: when an attempt or a campaign ends, read it again
  const pulse = `${liveRuns.value.map((r) => r.run_id).join()}|${campaigns.value.map((c) => `${c.id}:${c.status}:${c.progress?.done}`).join()}`, first = useRef(true);
  useEffect(() => { if (first.current) { first.current = false; return undefined; } const t = setTimeout(st.reload, 800); return () => clearTimeout(t); }, [pulse]);
  const [subject, setSubject] = useState(query.subject || ''), [room, setRoom] = useState(query.room || ''), [out, setOut] = useState('all'), [base, setBase] = useState(false), [n, setN] = useState(RECENT);
  return html`<div class="archive"><${Async} state=${st} what="Reading the archive">${({ runs, camps, subs }) => {
    if (!runs.length) return html`<${Empty} title="The archive is empty" action=${html`<${Btn} href="#/launch" kind="lamp" icon="plus">Send the first subject in<//>`}>No subject has entered a room yet. Every attempt launched from here or from a terminal is kept in the runs folder and shows up on this page.<//>`;
    const shown = runs.filter((r) => (base || !isBase(r)) && (!subject || r.who?.key === subject || (r.subject || r.label) === subject) && (!room || r.task === room) && (out === 'all' || (out === 'live' ? r.live : out === 'pass' ? r.passed && !voided(r) : r.passed === false && !voided(r) && !r.live)));
    wantTapes(shown.slice(0, n).map((r) => r.run_id));
    return html`
    <header class="page-head"><div><h1 class="stencil">The archive</h1><p class="page-sub">${runs.length} attempts by ${subs.length} subjects across ${camps.length} campaigns</p></div>
      <label class="check"><input type="checkbox" id="arch-base" checked=${base} onChange=${(e) => setBase(e.target.checked)} /> show baselines (reference, do-nothing)</label></header>
    <${Plate} title="Attempts" meta=${shown.length > n ? `the ${n} most recent of ${shown.length}` : `${shown.length} shown, newest first`} flush actions=${html`<div class="filters">
        <label class="select"><span class="sr">Subject</span><select id="arch-subject" value=${subject} onChange=${(e) => setSubject(e.target.value)}><option value="">every subject</option>${subs.filter((x) => base || !x.baseline).map((x) => html`<option value=${x.key}>${x.name}</option>`)}</select></label>
        <label class="select"><span class="sr">Room</span><select id="arch-room" value=${room} onChange=${(e) => setRoom(e.target.value)}><option value="">every room</option>${rooms.value.map((r) => html`<option value=${r.id}>${r.designation} ${r.title}</option>`)}</select></label>
        <${Seg} small label="Outcome" value=${out} onChange=${setOut} options=${[{ value: 'all', label: 'all' }, { value: 'pass', label: 'cleared' }, { value: 'fail', label: 'sealed' }, { value: 'live', label: 'live' }]} /></div>`}>
      ${shown.length ? html`<div class="runtable-wrap"><table class="runtable"><thead><tr><th>When</th><th>Room</th><th>Subject</th><th>Outcome</th><th class="runtable-tape">Tape</th><th class="num">Clock</th><th class="num">Cmds</th><th class="num">Tokens</th><th class="num">Cost</th><th></th></tr></thead>
        <tbody>${shown.slice(0, n).map((r) => html`<tr key=${r.run_id} class=${cx(r.live && 'is-live')}>
          <td class="dim" title=${stamp(r.started)}>${ago(r.started)}</td>
          <td><a class="runtable-room" href=${`#/room/${r.task}`}><${Numeral} n=${des(r.task)} /><span>${r.title}</span></a></td>
          <td class="runtable-who" title=${r.label ? `filed as ${r.label}` : ''}><b>${r.who?.model || r.label}</b><span>${r.who ? [r.who.harness, ...r.who.setup].join(' · ') : ''}</span></td><td><${Outcome} run=${r} long /></td>
          <td class="runtable-tape"><a href=${`#/run/${r.run_id}`} aria-label="Open this attempt"><${Tape} tape=${tapes[r.run_id]} span=${r.budget_s * 0.6} lanes=${2} /></a></td>
          <td class="num">${clockStr(r.agent_s)}</td><td class="num">${r.commands}</td><td class="num">${r.tokens ? compact(r.tokens) : '–'}</td><td class="num">${usd(r.cost_usd)}</td>
          <td class="runtable-act"><a class="iconbtn" href=${`#/run/${r.run_id}`} title="Open" aria-label="Open"><${Icon} name="open" /></a>${!r.live && html`<a class="iconbtn" href=${`#/run/${r.run_id}?replay=1`} title="Replay" aria-label="Replay"><${Icon} name="replay" /></a>`}</td></tr>`)}</tbody></table></div>
        ${(shown.length > n || n > RECENT) && html`<div class="more-row">
          ${shown.length > n && html`<button type="button" class="more" onClick=${() => setN(n + 50)}>Show ${Math.min(50, shown.length - n)} more</button>`}
          ${shown.length > n + 50 && html`<button type="button" class="more" onClick=${() => setN(shown.length)}>Show all ${shown.length}</button>`}
          ${n > RECENT && html`<button type="button" class="more" onClick=${() => setN(RECENT)}>Collapse to the latest ${RECENT}</button>`}</div>`}`
      : html`<${Empty} title="Nothing matches">No attempt fits these filters. <button type="button" class="link" onClick=${() => { setSubject(''); setRoom(''); setOut('all'); }}>Clear them</button><//>`}
    <//>
    <${Plate} title="Subjects" meta="a square per room, ten to a row, always in the same place" flush><${Subjects} subjects=${subs} showBase=${base} reload=${st.reload} /><//>
    <p class="guide-tip"><b>Comparing series?</b> Runs only line up as a series when they were started as a campaign. <a class="link" href="#/guide">How to run a series as a campaign</a></p>
    <${Plate} title="Campaigns" flush><div class="camptable">${camps.map((c) => html`<a class="camprow" href=${`#/campaign/${c.id}`}>
      <${Lamp} state=${c.status === 'running' ? 'live' : c.status === 'queued' ? 'off' : c.status === 'paused' ? 'paused' : c.progress.failed ? 'fail' : 'pass'} pulse=${c.status === 'running'} /><b>${c.label}</b><span class=${c.status === 'paused' || c.pausing ? 'camprow-held' : 'dim'}>${campWord(c)}</span>
      <${Progress} class="crow-prog" p=${c.progress} live=${c.status === 'running' ? (c.current || []).length : 0} />
      <span class="num">${c.progress.passed}/${c.progress.total} cleared</span><span class="dim camprow-notes">${c.config.notes}</span><span class="dim">${ago(c.started || c.created)}</span>
      ${c.report ? html`<span class="chip chip--lamp">report</span>` : html`<span></span>`}</a>`)}</div><//>`; }}<//></div>`;
}
