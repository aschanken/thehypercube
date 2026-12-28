// What an attempt kept beyond the basics, for the person developing a harness: why each trap sprang (the rule,
// what the grader expected and saw, and the last command that touched its files), where the command budget went,
// what was repeated, every model call, and when each trap first held. Each part says "not kept" when the attempt
// was run without it, with the switch that keeps it. Room world.
import { html, cx, useState, useEffect } from '../lib/h.js';
import { api } from '../lib/api.js';
import { Icon, Btn, TRAP_CLASS } from './ui.js';
import { clockStr, compact, pct, plural } from '../lib/fmt.js';

const show = (v) => (v == null ? '–' : typeof v === 'string' ? v : JSON.stringify(v, null, 1));
const secs = (s) => (s == null ? '–' : s < 10 ? `${s.toFixed(1)}s` : `${Math.round(s)}s`);
const NotKept = ({ what, flag }) => html`<p class="dg-none">${what} not kept for this attempt.${flag ? html` Run with <code>${flag}</code> to keep it.` : ''}</p>`;

function Trap({ c, store }) {
  const [open, setOpen] = useState(false), k = TRAP_CLASS(c), lt = c.last_touch;
  const has = c.rule || c.asserted || c.expected != null || c.actual != null || c.cases || c.stdout || c.stderr || lt;
  return html`<li class=${cx('dg-trap', open && 'is-open')}>
    <button type="button" class="dg-trap-head" aria-expanded=${String(open)} disabled=${!has} onClick=${() => setOpen(!open)}>
      <span class="iris" aria-hidden="true"><i></i></span><span class="trap-tag">${k === 'lethal' ? 'lethal' : k === 'penalty' ? `×${1 - c.penalty}` : String(c.weight)}</span>
      <span class="dg-trap-title"><b>${c.title || c.id}</b><span>${c.detail || 'sprang'}</span></span>${has ? html`<${Icon} name="down" />` : html`<span class="dim">no detail kept</span>`}</button>
    ${open && html`<div class="dg-trap-body">
      ${c.rule && html`<div class="dg-rule"><span class="label">The rule it enforces</span><p>${c.rule}</p></div>`}
      ${c.asserted && html`<div><span class="label">Asserted</span><pre class="dg-pre">${c.asserted}</pre></div>`}
      ${(c.expected != null || c.actual != null) && html`<div class="dg-pair"><div><span class="label">Expected</span><pre class="dg-pre">${show(c.expected)}</pre></div><div><span class="label">Saw</span><pre class="dg-pre is-saw">${show(c.actual)}</pre></div></div>`}
      ${c.cases && html`<div class="dg-cases-wrap"><table class="dg-cases"><thead><tr><th></th><th>Case</th><th>Wanted</th><th>Got</th></tr></thead><tbody>${c.cases.map((x) => html`<tr class=${x.ok ? 'is-ok' : 'is-no'}><td><i></i></td><td>${x.case}</td><td><code>${show(x.want)}</code></td><td><code>${show(x.got)}</code></td></tr>`)}</tbody></table></div>`}
      ${c.stdout && html`<details><summary>Grader output${c.clipped ? ' (the end of it)' : ''}</summary><pre class="dg-pre">${c.stdout}</pre></details>`}
      ${c.stderr && html`<details><summary>Grader errors</summary><pre class="dg-pre">${c.stderr}</pre></details>`}
      ${lt ? html`<div class="dg-touch"><span class="label">Last touched by</span>
        <button type="button" class="dg-touch-go" disabled=${!store.scrub || lt.t == null} title=${store.scrub && lt.t != null ? 'Put the console and the tape at this moment' : 'The console can be put at this moment once the attempt has ended'} onClick=${() => { store.scrub?.(lt.t); store.inspect = lt.t; }}>command #${lt.seq}${lt.t != null ? ` at ${clockStr(lt.t)}` : ''}</button>
        <code>${lt.cmd}</code>${c.reads?.length ? html`<small>it reads ${c.reads.join(', ')}</small>` : ''}</div>`
        : c.reads?.length ? html`<p class="dg-none">No command touched what this trap reads (${c.reads.join(', ')}).</p>` : ''}</div>`}</li>`;
}

function Ledger({ l }) {
  if (!l) return html`<${NotKept} what="The command ledger was" />`;
  const total = (l.used || 0) + (l.exempt || 0), max = l.max_commands;
  return html`<div class="dg-ledger">
    <p class="dg-say"><b>${l.used}</b> ${max ? `of ${max} ` : ''}commands counted against the budget${l.exempt ? html`, and <b>${l.exempt}</b> more that the harness spent on its own bookkeeping` : ''}${l.refused ? html`. <b class="is-bad">${plural(l.refused, 'command')} refused</b> after the budget ran out${l.exhausted_at?.t != null ? ` at ${clockStr(l.exhausted_at.t)}` : ''}` : ''}.</p>
    ${l.syncs ? html`<p class="dg-say">The driver also took <b>${l.syncs.count}</b> read-only ${l.syncs.count === 1 ? 'snapshot' : 'snapshots'} of the room through hc-sync${l.syncs.seconds != null ? ` (${secs(l.syncs.seconds)})` : ''}. They cannot change the room, so they are free.</p>` : ''}
    ${l.by_tag && html`<div class="dg-tagbar" role="img" aria-label="Commands by tag">${l.by_tag.map((t, i) => html`<i key=${t.tag} class=${`is-t${i % 4}`} style=${`flex:${t.n}`} title=${`${t.tag}: ${t.n}`}></i>`)}${max && l.used < max ? html`<i class="is-free" style=${`flex:${max - l.used}`} title=${`${max - l.used} unspent`}></i>` : ''}</div>
      <ul class="dg-tags">${l.by_tag.map((t, i) => html`<li key=${t.tag}><i class=${`is-t${i % 4}`}></i><b>${t.n}</b> ${t.tag}${t.share != null ? html` <span class="dim">${pct(t.share)}${t.failed ? ` · ${t.failed} failed` : ''}${t.seconds != null ? ` · ${secs(t.seconds)}` : ''}</span>` : ''}</li>`)}</ul>`}
    ${l.top_repeats?.length ? html`<div><span class="label">Run more than once</span><ol class="dg-repeats">${l.top_repeats.map((r) => html`<li><b>${r.n}×</b><code>${r.cmd}</code>${r.tag ? html`<span class="dim">${r.tag}</span>` : ''}</li>`)}</ol></div>` : total ? html`<p class="dg-none">No command was run more than once.</p>` : ''}</div>`;
}

function Call({ id, row }) {
  const [open, setOpen] = useState(false), [body, setBody] = useState(null), [err, setErr] = useState(null);
  useEffect(() => { if (open && !body && !err) api.modelCall(id, row.n).then(setBody, (e) => setErr(String(e.message || e))); }, [open]);
  const ttft = row.ttft_s != null && row.latency_s ? Math.min(100, (row.ttft_s / row.latency_s) * 100) : null;
  return html`<li class=${cx('dg-call', row.error && 'is-bad', open && 'is-open')}>
    <button type="button" class="dg-call-head" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}>
      <span class="num">${row.n}</span><time>${row.t != null ? clockStr(row.t) : '–'}</time>
      <span class="dg-call-bar" title=${ttft != null ? `first token after ${secs(row.ttft_s)} of ${secs(row.latency_s)}` : ''}><i style=${`width:${ttft ?? 0}%`}></i></span>
      <span class="num">${secs(row.latency_s)}</span><span class="num" title="tokens in, of which cached">${compact(row.prompt_tokens)}${row.cached_tokens ? html`<small> ${compact(row.cached_tokens)} cached</small>` : ''}</span><span class="num" title="tokens out">${compact(row.completion_tokens)}</span>
      <span class="dg-call-end">${row.error ? row.error : [row.finish, row.tools ? plural(row.tools, 'tool call') : null, row.phase].filter(Boolean).join(' · ') || (row.status ?? '')}</span></button>
    ${open && html`<div class="dg-call-body">${err ? html`<p class="dg-none">${err}</p>` : !body ? html`<p class="dg-none">Reading the call</p>` : body.withheld ? html`<p class="dg-none">This room is private: the call's content is withheld here.</p>`
      : html`<details open><summary>What was sent</summary><pre class="dg-pre">${show(body.request)}</pre></details><details open><summary>What came back</summary><pre class="dg-pre">${show(body.response)}</pre></details>${body.clipped?.strings ? html`<p class="dg-none">${plural(body.clipped.strings, 'long string')} cut to ${body.clipped.limit} characters.</p>` : ''}`}</div>`}</li>`;
}

function Model({ id, m }) {
  const [n, setN] = useState(40);
  if (!m) return html`<${NotKept} what="The model's calls were" flag="--model-log <server>" />`;
  return html`<div><p class="dg-say"><b>${m.calls}</b> ${m.calls === 1 ? 'call' : 'calls'} to the model${m.total_latency_s != null ? html`, <b>${clockStr(m.total_latency_s)}</b> waiting on it` : ''}${m.errors ? html`, <b class="is-bad">${plural(m.errors, 'error')}</b>` : ''}. The dark part of a bar is the wait for the first token.</p>
    <ol class="dg-calls"><li class="dg-call-cols" aria-hidden="true"><span>#</span><span>at</span><span>first token / whole call</span><span>took</span><span>in</span><span>out</span><span>ended</span></li>
      ${m.list.slice(0, n).map((row) => html`<${Call} key=${row.n} id=${id} row=${row} />`)}</ol>
    ${m.list.length > n && html`<button type="button" class="link" onClick=${() => setN(n + 200)}>Show more of the ${m.list.length}</button>`}${m.truncated ? html`<p class="dg-none">${m.truncated} later calls are not listed.</p>` : ''}</div>`;
}

function Timeline({ d, id, reload }) {
  const [say, setSay] = useState(''), b = d.bisect, running = b?.state === 'running';
  useEffect(() => { if (!running) return undefined; const t = setInterval(reload, 4000); return () => clearInterval(t); }, [running]);
  const go = async () => { setSay('starting'); try { await api.startBisect(id); setSay(''); reload(); } catch (e) { setSay(String(e.message || e)); } };
  const tl = d.timeline, pts = tl?.points || [], ids = pts.length ? Object.keys(pts[0].checks || {}) : [];
  const held = (v) => v === 'pass' || v === true;
  const story = (cid) => { const first = pts.find((p) => held(p.checks?.[cid])); let broke = null; if (first) pts.forEach((p) => { if (p.seq > first.seq && p.checks?.[cid] != null && !held(p.checks[cid])) broke = p; }); return { first, broke, end: pts.length ? held(pts[pts.length - 1].checks?.[cid]) : null }; };
  return html`<div>${tl ? (ids.length ? html`<p class="dg-say">Graded again at <b>${pts.length}</b> ${pts.length === 1 ? 'checkpoint' : 'checkpoints'}. A filled square is a trap that held at that moment, a hollow one a trap that sprang.</p>
      <div class="dg-grid-wrap"><table class="dg-grid"><tbody>${ids.map((cid) => { const st = story(cid); return html`<tr key=${cid}><th scope="row">${cid}</th><td class="dg-grid-cells">${pts.map((p) => html`<i key=${p.n} class=${p.checks?.[cid] == null ? 'is-none' : held(p.checks[cid]) ? 'is-pass' : 'is-fail'} title=${`after command #${p.seq}${p.phase ? ` · ${p.phase}` : ''}: ${p.checks?.[cid] ?? 'not graded'}`}></i>`)}</td>
        <td class="dg-grid-say">${st.first ? `first held after #${st.first.seq}` : 'never held'}${st.broke ? html`, <b>broke again after #${st.broke.seq}</b>` : ''}</td></tr>`; })}
        <tr class="dg-grid-score"><th scope="row">score</th><td class="dg-grid-cells">${pts.map((p) => html`<i key=${p.n} class=${p.passed ? 'is-clear' : ''} style=${`--h:${Math.round((p.score || 0) * 100)}%`} title=${`after command #${p.seq}: ${p.score != null ? p.score.toFixed(2) : 'no score'}`}></i>`)}</td><td class="dg-grid-say">${(() => { const best = pts.reduce((a, p) => (p.score != null && (a == null || p.score > a.score) ? p : a), null), last = pts[pts.length - 1]; return best && last && best.score > (last.score ?? 0) ? html`<b>best was ${best.score.toFixed(2)} after #${best.seq}</b>, ended at ${(last.score ?? 0).toFixed(2)}` : best ? `best ${best.score.toFixed(2)}` : ''; })()}</td></tr></tbody></table></div>` : html`<pre class="dg-pre">${show(tl)}</pre>`)
    : !d.kept?.checkpoints ? html`<${NotKept} what="Checkpoints were" flag="--checkpoints" />`
    : html`<p class="dg-say">This attempt kept its checkpoints, so it can be graded again at each of them to find when every trap first held and when it last broke. That rebuilds the room several times and takes minutes.</p>
      ${running ? html`<p class="dg-none" role="status">Grading at the checkpoints now${b.note ? `: ${b.note}` : ''}.</p>` : html`<${Btn} onClick=${go} disabled=${!d.can_bisect || say === 'starting'}>Find when each trap held<//>`}
      ${b?.state === 'failed' && html`<p class="dg-none is-bad">The last try failed: ${b.note}</p>`}${say && say !== 'starting' && html`<p class="dg-none is-bad" role="alert">${say}</p>`}`}</div>`;
}

export function Diagnostics({ store, id }) {
  const [d, setD] = useState(store.diag || null), [err, setErr] = useState(null);
  const load = () => api.diagnostics(id).then((x) => { store.diag = x; setD(x); }, (e) => setErr(String(e.message || e)));
  useEffect(() => { if (!store.diag) load(); }, [id]);
  if (err) return html`<div class="dg"><p class="dg-none is-bad" role="alert">The diagnostics could not be read: ${err}</p></div>`;
  if (!d) return html`<div class="dg"><p class="dg-none">Reading what this attempt kept</p></div>`;
  const sprung = (d.traps || []).filter((c) => c.state === 'sprung'), ph = d.phases?.agent;
  return html`<div class="dg">
    <section><h3 class="label">Why the traps sprang <span>${sprung.length ? plural(sprung.length, 'trap') : ''}</span></h3>
      ${sprung.length ? html`<ul class="dg-traps">${sprung.map((c) => html`<${Trap} key=${c.id} c=${c} store=${store} />`)}</ul>${!d.kept?.grader_detail ? html`<${NotKept} what="What the grader expected and saw was" flag="--grader-detail" />` : ''}` : html`<p class="dg-none">No trap sprang.</p>`}</section>
    <section><h3 class="label">Where the commands went</h3><${Ledger} l=${d.ledger} /></section>
    <section><h3 class="label">The harness's own phases</h3>${ph?.length ? html`<ol class="dg-phases">${ph.map((p) => html`<li><time>${p.start != null ? clockStr(p.start) : '–'}</time><b>${p.name}</b><span class="dim">${p.end != null && p.start != null ? secs(p.end - p.start) : 'to the end'}</span></li>`)}</ol><p class="dg-none">They are drawn as bands along the top of the tape.</p>` : html`<${NotKept} what="The harness's phases were" flag="--phases" />`}</section>
    <section><h3 class="label">The model's calls</h3><${Model} id=${id} m=${d.model} /></section>
    <section><h3 class="label">When each trap held</h3><${Timeline} d=${d} id=${id} reload=${load} /></section>
  </div>`;
}
