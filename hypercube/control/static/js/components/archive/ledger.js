// Lens three, campaigns and reports: each campaign on one line whatever its length, with its report one press
// away, and every report the Warden has filed. Lens four, attempts: the forensic log, every column sortable.
import { html, cx, useState } from '../../lib/h.js';
import { api } from '../../lib/api.js';
import { rooms, des, reports as reportStates } from '../../lib/store.js';
import { Lamp, Numeral, Outcome, Icon, Empty, Tape, Seg, Progress, Btn, Name } from '../ui.js';
import { ago, clockStr, score, usd, compact, stamp, voided, plural, campWord, FAILURE } from '../../lib/fmt.js';
import { BayKeys, SortTh, bySort } from './parts.js';

const campLamp = (c) => (c.status === 'running' ? 'live' : c.status === 'queued' ? 'off' : c.status === 'paused' ? 'paused' : c.status === 'stopped' && !c.progress.done ? 'stopped' : c.status === 'failed' && !c.progress.done ? 'lost' : c.progress.failed ? (c.progress.passed ? 'mixed' : 'fail') : 'pass');
const WORKING = ['judging', 'writing', 'queued'];

function WriteSubjectReport({ subs }) {
  const labels = [...new Set(subs.filter((s) => !s.baseline).flatMap((s) => s.labels || []))].sort();
  const [label, setLabel] = useState(''), [say, setSay] = useState('');
  const go = async () => { setSay('asking the Warden'); try { const r = await api.writeReport({ label }); location.hash = `#/report/${r.key}`; } catch (e) { setSay(String(e.message || e)); } };
  if (!labels.length) return null;
  return html`<div class="ax-write"><span class="label">Report on a subject</span>
    <label class="select"><span class="sr">Subject label</span><select value=${label} onChange=${(e) => { setLabel(e.target.value); setSay(''); }}><option value="">choose a label</option>${labels.map((l) => html`<option value=${l}>${l}</option>`)}</select></label>
    <${Btn} disabled=${!label || say === 'asking the Warden'} onClick=${go}>Write report<//>${say && html`<span class="dim" role="status">${say}</span>`}</div>`;
}

export function LedgerLens({ camps, reps, subs, exps = [], ctx }) {
  const live = reportStates.value;
  const expLamp = (x) => (x.status === 'running' ? 'live' : x.status === 'paused' ? 'paused' : x.status === 'queued' ? 'off' : x.status === 'done' ? (() => { const n = (x.arms?.a?.progress?.passed || 0) + (x.arms?.b?.progress?.passed || 0); return n === (x.progress?.total || 0) ? 'pass' : n ? 'mixed' : 'fail'; })() : 'stopped');
  return html`<div class="ax-ledger">
    ${exps.length > 0 && html`<section><header class="ax-sec-head"><h3>Experiments</h3><span>${plural(exps.length, 'experiment')} · two arms run back to back, room by room, so the machine's state falls on both alike</span></header>
      <div class="ax-camps">${exps.map((x) => html`<div class=${cx('ax-exp', x.status === 'running' && 'is-live')} key=${x.id}>
        <${Lamp} state=${expLamp(x)} pulse=${x.status === 'running'} />
        <div class="ax-exp-arms">${['a', 'b'].map((k) => { const arm = x.arms?.[k] || {}; return html`<a key=${k} href=${`#/campaign/${arm.campaign}`} title=${arm.notes || ''}><i class=${`ax-sw ax-sw--${k}`}></i><b><${Name} text=${arm.label || arm.name} tail=${16} /></b><span class="num">${arm.progress ? `${arm.progress.passed}/${arm.progress.done} cleared` : ''}</span></a>`; })}</div>
        <span class="ax-camp-prog"><${Progress} p=${{ total: x.progress?.total || 0, done: x.progress?.done || 0, passed: (x.arms?.a?.progress?.passed || 0) + (x.arms?.b?.progress?.passed || 0) }} live=${x.status === 'running' ? 1 : 0} /><span class="num">${x.status} · ${x.progress?.done ?? 0} of ${x.progress?.total ?? 0} attempts${x.progress?.next ? ` · next ${x.progress.next.arm.toUpperCase()} in ${x.progress.next.task}` : ''}</span></span>
        <p class="ax-camp-note">${x.notes || html`<span class="dim">no hypothesis written</span>`}</p>
        <span class="ax-camp-act">${x.compare_route && html`<a class="chip" href=${x.compare_route}>set A against B</a>`}</span></div>`)}</div></section>`}
    <section><header class="ax-sec-head"><h3>Campaigns</h3><span>${plural(camps.length, 'campaign')}, newest first · a campaign is one series</span></header>
      ${camps.length ? html`<div class="ax-camps">${camps.map((c) => { const st = live[c.id]?.state, has = c.report || ctx.reportKeys.has(c.id), over = ['done', 'stopped', 'failed'].includes(c.status);
        return html`<div class=${cx('ax-camp', c.status === 'running' && 'is-live')} key=${c.id}>
          <${Lamp} state=${campLamp(c)} pulse=${c.status === 'running'} />
          <a class="ax-camp-name" href=${`#/campaign/${c.id}`} title=${c.label}><b><${Name} text=${c.label} tail=${16} title=${false} /></b><span class=${c.status === 'paused' || c.pausing ? 'ax-camp-held' : ''}>${campWord(c)} · ${ago(c.ended || c.started || c.created)}</span></a>
          <span class="ax-camp-prog"><${Progress} p=${c.progress} live=${c.status === 'running' ? (c.current || []).length : 0} /><span class="num">${c.progress.passed}/${c.progress.total} cleared${c.score != null ? html` · mean ${score(c.score)}` : ''}</span></span>
          <p class="ax-camp-note">${c.config?.notes || html`<span class="dim">no note</span>`}</p>
          <span class="ax-camp-act">${WORKING.includes(st) ? html`<a class="chip chip--lamp" href=${`#/report/${c.id}`}>Warden ${st}</a>` : has ? html`<a class="chip" href=${`#/report/${c.id}`}>read report</a>` : over && c.progress.done ? html`<a class="chip" href=${`#/campaign/${c.id}`} title="The campaign page writes its report">no report yet</a>` : ''}
<a class="iconbtn" href=${`#/launch?clone=${c.id}`} title="Run it again: the launch bay with these terms" aria-label="Run it again"><${Icon} name="replay" /></a>
            ${ctx.bySid.has(c.id) && html`<${BayKeys} sids=${[c.id]} dock=${ctx.dock} what=${'this campaign'} />`}</span></div>`; })}</div>`
      : html`<${Empty} title="No campaign fits this scope">Loose runs are not campaigns. <a class="link" href="#/guide">How to run a series as a campaign</a><//>`}</section>
    <section><header class="ax-sec-head"><h3>Reports</h3><span>${plural(reps.length, 'report')} filed</span></header>
      ${reps.length ? html`<div class="ax-reps">${reps.map((r) => { const st = live[r.key]?.state || r.status, t = r.totals || {};
        return html`<div class="ax-rep" key=${r.key}>
          <span class=${cx('ax-stamp', 'ax-stamp--kind')}>${r.kind || 'report'}</span>
          <a class="ax-rep-name" href=${`#/report/${r.key}`}><b>${r.label || r.key}</b><span>${r.author === 'warden' ? 'by the Warden' : r.author ? `by ${r.author}` : ''} · ${ago(r.generated)}</span></a>
          <p class="ax-rep-verdict">${r.verdict?.headline ? html`<${Lamp} state=${r.verdict.tone === 'pass' ? 'pass' : r.verdict.tone === 'fail' ? 'fail' : 'mixed'} /> ${r.verdict.headline}` : html`<span class="dim">figures only, no verdict written</span>`}</p>
          <span class="num ax-rep-tot">${t.attempts != null ? `${t.passed}/${t.attempts} attempts` : ''}${t.rooms != null ? ` · ${t.rooms_cleared}/${t.rooms} rooms` : ''}${t.mean_score != null ? ` · mean ${score(t.mean_score)}` : ''}</span>
          <span class="ax-camp-act">${WORKING.includes(st) ? html`<span class="chip chip--lamp">Warden ${st}</span>` : ''}<a class="chip" href=${`#/report/${r.key}`}>read</a><a class="chip" href=${api.exportUrl(r.key)}>export</a></span></div>`; })}</div>`
      : html`<p class="ax-empty">No report has been filed. A campaign's page writes its report; a subject's is written here.</p>`}
      <${WriteSubjectReport} subs=${subs} /></section></div>`;
}

const STEP = 50;
export function AttemptsLens({ runs, subs, camps, ctx, init }) {
  const [subject, setSubject] = useState(init.subject || ''), [room, setRoom] = useState(init.room || ''), [out, setOut] = useState('all'), [why, setWhy] = useState(''), [camp, setCamp] = useState(''), [diag, setDiag] = useState(false);
  const [sort, setSort] = useState({ k: 'when', d: -1 }), [n, setN] = useState(STEP);
  const shown = runs.filter((r) => (!subject || r.who?.key === subject || (r.subject || r.label) === subject) && (!room || r.task === room) && (!camp || r.campaign === camp) && (!why || r.failure_class === why)
    && (!diag || Object.values(r.diag || {}).some(Boolean)) && (out === 'all' || (out === 'live' ? r.live : out === 'pass' ? r.passed && !voided(r) : r.passed === false && !voided(r) && !r.live)));
  const get = { when: (r) => r.started_ts, score: (r) => r.score, clock: (r) => r.agent_s, cmds: (r) => r.commands, tokens: (r) => r.tokens, cost: (r) => r.cost_usd }[sort.k];
  const rows = bySort(shown, get, sort.d).slice(0, n);
  ctx.want(rows.map((r) => r.run_id));
  const whys = [...new Set(runs.map((r) => r.failure_class).filter((x) => x && x !== 'pass'))].sort();
  const clear = () => { setSubject(''); setRoom(''); setOut('all'); setWhy(''); setCamp(''); setDiag(false); };
  const th = (k, label, first) => html`<${SortTh} k=${k} sort=${sort} setSort=${setSort} num first=${first}>${label}<//>`;
  const DIAG = { checkpoints: 'checkpoints', model_log: 'model log', phases: 'phases', grader_detail: 'grader detail', timeline: 'timeline', audit_scripts: 'commands in scripts' };
  return html`<div class="ax-attempts">
    <div class="ax-bar-row">
      <label class="select"><span class="sr">Subject</span><select value=${subject} onChange=${(e) => { setSubject(e.target.value); setN(STEP); }}><option value="">every subject</option>${subs.map((x) => html`<option value=${x.key}>${x.name}</option>`)}</select></label>
      <label class="select"><span class="sr">Room</span><select value=${room} onChange=${(e) => { setRoom(e.target.value); setN(STEP); }}><option value="">every room</option>${rooms.value.map((r) => html`<option value=${r.id}>${r.designation} ${r.title}</option>`)}</select></label>
      <label class="select"><span class="sr">Campaign</span><select value=${camp} onChange=${(e) => { setCamp(e.target.value); setN(STEP); }}><option value="">every campaign</option>${camps.map((c) => html`<option value=${c.id}>${c.label} · ${ago(c.started || c.created)}</option>`)}</select></label>
      <${Seg} small label="Outcome" value=${out} onChange=${(v) => { setOut(v); setN(STEP); }} options=${[{ value: 'all', label: 'all' }, { value: 'pass', label: 'cleared' }, { value: 'fail', label: 'sealed' }, { value: 'live', label: 'live' }]} />
      <label class="select"><span class="sr">Why it was sealed</span><select value=${why} onChange=${(e) => { setWhy(e.target.value); setN(STEP); }}><option value="">any ending</option>${whys.map((w) => html`<option value=${w}>${FAILURE[w] || w}</option>`)}</select></label>
      <label class="check"><input type="checkbox" checked=${diag} onChange=${(e) => setDiag(e.target.checked)} /> has diagnostics</label>
      <span class="ax-bar-say">${shown.length > rows.length ? `${rows.length} of ${shown.length} shown` : plural(shown.length, 'attempt')}</span></div>
    ${rows.length ? html`<div class="runtable-wrap"><table class="runtable ax-runtable"><thead><tr><${SortTh} k="when" sort=${sort} setSort=${setSort}>When<//><th>Room</th><th>Subject</th><th>Outcome</th><th class="runtable-tape">Tape</th>${th('score', 'Score')}${th('clock', 'Clock', 1)}${th('cmds', 'Cmds', 1)}${th('tokens', 'Tokens', 1)}${th('cost', 'Cost', 1)}<th></th></tr></thead>
      <tbody>${rows.map((r) => { const d = Object.entries(r.diag || {}).filter(([, v]) => v).map(([k]) => DIAG[k] || k);
        return html`<tr key=${r.run_id} class=${cx(r.live && 'is-live', r.comparable === false && 'is-out')}>
          <td class="dim" title=${stamp(r.started)}>${ago(r.started)}</td>
          <td><a class="runtable-room" href=${`#/room/${r.task}`}><${Numeral} n=${des(r.task)} /><span title=${r.title}>${r.title}</span></a></td>
          <td class="runtable-who" title=${r.label ? `filed as ${r.label}` : ''}><b><${Name} text=${r.who?.model || r.label} title=${false} /></b><span>${r.who ? [r.who.harness, ...r.who.setup].join(' · ') : ''}${r.comparable === false ? ' · development run' : ''}</span></td><td><${Outcome} run=${r} long /></td>
          <td class="runtable-tape"><a href=${`#/run/${r.run_id}`} aria-label="Open this attempt"><${Tape} tape=${ctx.tapes[r.run_id]} span=${r.budget_s * 0.6} lanes=${2} /></a></td>
          <td class="num">${voided(r) || r.live ? '–' : score(r.score)}</td><td class="num">${r.agent_s != null ? clockStr(r.agent_s) : '–'}</td><td class="num">${r.commands ?? '–'}</td><td class="num">${r.tokens ? compact(r.tokens) : '–'}</td><td class="num">${usd(r.cost_usd)}</td>
          <td class="runtable-act">${d.length > 0 && html`<span class="ax-diag" title=${`Diagnostics kept: ${d.join(', ')}`}>${d.length}</span>`}<a class="iconbtn" href=${`#/run/${r.run_id}`} title="Open" aria-label="Open"><${Icon} name="open" /></a>${!r.live && html`<a class="iconbtn" href=${`#/run/${r.run_id}?replay=1`} title="Replay" aria-label="Replay"><${Icon} name="replay" /></a>`}</td></tr>`; })}</tbody></table></div>
      ${shown.length > n && html`<div class="more-row"><button type="button" class="more" onClick=${() => setN(n + STEP)}>Show ${Math.min(STEP, shown.length - n)} more</button><button type="button" class="more" onClick=${() => setN(shown.length)}>Show all ${shown.length}</button></div>`}`
    : html`<${Empty} title="Nothing matches">No attempt fits these filters and this scope. <button type="button" class="link" onClick=${clear}>Clear the filters</button><//>`}</div>`;
}
