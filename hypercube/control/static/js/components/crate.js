// The Dock's crates. A file that arrives is a crate: it carries its gates as a strip of small marks, says the one thing
// to do next when a gate fails, and is installed from where it stands. A room is proven in the cube and leaves the dock
// for it; an agent climbs its own ladder (on paper, on the host, one attempt in the cube) and stays on the dock, sealed.
// Both kinds have the same routes and the same job shape, so they share the strip, the NEXT line and the confirm.
// Gate strip, ladder and the confirm in the house style are shared with the presets lane and the dossier.
import { html, cx, useState, useEffect, useRef } from '../lib/h.js';
import { api } from '../lib/api.js';
import { ago, ms } from '../lib/fmt.js';
import { play } from '../lib/sound.js';
import { Btn, Icon, Lamp } from './ui.js';
import { RoomMark } from './marks.js';

export const PAPER = ['shape', 'yours', 'rules', 'sealed-off', 'portable', 'scoring'];
export const CUBE = ['builds', 'idle-fails', 'reference-passes', 'decoys-fail', 'steady'];
export const ACTIVE = ['queued', 'waiting', 'working'];
const GATE_SAY = {
  shape: 'the room loads and has every part', yours: 'it is your own, not the template as shipped', rules: 'every check quotes its rule from the prompt',
  'sealed-off': 'nothing hidden is within the subject\'s reach', portable: 'nothing from one machine or person', scoring: 'it can be scored, and has a decoy',
  builds: 'the image builds', 'idle-fails': 'a subject that does nothing fails', 'reference-passes': 'the reference solution passes at full score',
  'decoys-fail': 'every decoy fails', steady: 'every check comes out the same each time', contained: 'nothing it holds could run outside the sandbox',
  'no-secrets': 'no key or token is written in it', named: 'the subject has a harness and a model', kit: 'its kit is built', environment: 'the variables it passes in are set',
  model: 'its model server answers', rooms: 'every room it names is ready', acts: 'its agent acted in the antechamber',
};
// An agent's ladder (hypercube/agents.py): three gates on paper, four on the host, six read off one attempt in the cube.
export const AGENT_PAPER = ['shape', 'pinned', 'secrets'];
export const AGENT_HOST = ['fetch', 'build', 'reproducible', 'self-contained'];
export const AGENT_CUBE = ['starts', 'model-line', 'acts', 'offline-clean', 'walls-intact', 'antechamber'];
export const AGENT_GATES = [...AGENT_PAPER, ...AGENT_HOST, ...AGENT_CUBE];
export const AGENT_STAGE = Object.fromEntries([...AGENT_PAPER.map((id) => [id, 'paper']), ...AGENT_HOST.map((id) => [id, 'host']), ...AGENT_CUBE.map((id) => [id, 'cube'])]);
export const AGENT_SAY = {
  shape: 'the file reads and has every part', pinned: 'what it fetches is named exactly', secrets: 'no key or token is written in it, and the variables it needs are set',
  fetch: 'its source is here', build: 'its kit builds, with the launcher laid over it', reproducible: 'a second build gives the same tree', 'self-contained': 'its program runs in a bare room from the kit alone',
  starts: 'it starts in the antechamber', 'model-line': 'its calls reach the model through the recorder', acts: 'it acts in the room', 'offline-clean': 'it reaches for nothing it is not allowed',
  'walls-intact': 'no tripwire fires', antechamber: 'it opens the antechamber\'s door',
};
const STAGE_SAY = { paper: 'on paper', host: 'on the host', cube: 'in the cube' };
export const gateWord = (g) => (!g ? 'wait' : g.state === 'skip' || g.ok === null ? 'skip' : g.ok ? 'ok' : 'fail');

// The gate the proof is on now, read off what it says it is doing. Round one decides idle, reference and decoys;
// every later round is there to see that they stay the same.
export function workingOn(job) {
  if (!job || job.state !== 'working') return null;
  const d = String(job.doing || ''), round = Number(/run (\d+) of/.exec(d)?.[1] || 1);
  if (/image|starting/.test(d)) return 'builds';
  if (round > 1) return 'steady';
  return /idle/.test(d) ? 'idle-fails' : /reference/.test(d) ? 'reference-passes' : /decoy/.test(d) ? 'decoys-fail' : null;
}

// A strip of small marks, one a gate, grouped by stage. Ahead of a gate it is a dashed vacancy; the gate under way is
// the lamp; then filled for a pass, hollow for a fail, hatched for not tried. The line under it reads the summary, or
// the gate under the pointer or the focus. `says` and `stages` are the kind's own words and stages for a gate that
// has not reported yet (a room's by default); `staged` prints each stage's name over its group.
export function GateStrip({ gates = [], expect = [], working, say, big, focusable, label = 'Gates', says = GATE_SAY, stages, staged }) {
  const [at, setAt] = useState(null), seen = useRef(new Map()), fresh = useRef(new Set());
  const by = new Map(gates.map((g) => [g.id, g]));
  const ids = [...expect, ...gates.map((g) => g.id).filter((id) => !expect.includes(id))];
  const stage = (id) => by.get(id)?.stage || stages?.[id] || (CUBE.includes(id) ? 'cube' : id === 'acts' ? 'smoke' : 'paper');
  const groups = [];
  ids.forEach((id) => { const s = stage(id), last = groups[groups.length - 1]; if (last && last.s === s) last.ids.push(id); else groups.push({ s, ids: [id] }); });
  // a gate that was waiting and has just been decided arrives: it is drawn with a latch once
  fresh.current = new Set();
  ids.forEach((id) => { const w = gateWord(by.get(id)), was = seen.current.get(id); if (was && (was === 'wait') && w !== 'wait') fresh.current.add(id); seen.current.set(id, w); });
  const sum = ids.map((id) => `${id} ${gateWord(by.get(id)) === 'wait' ? (working === id ? 'under way' : 'not yet') : gateWord(by.get(id)) === 'ok' ? 'passes' : gateWord(by.get(id)) === 'fail' ? 'fails' : 'not tried'}`).join(', ');
  const g = at && by.get(at);
  return html`<div class=${cx('gates', big && 'gates--big', staged && 'gates--staged')} onPointerLeave=${() => setAt(null)}>
    <div class="gates-strip" role="img" aria-label=${`${label}: ${sum}`}>
      ${groups.map((gr, i) => html`${i > 0 && html`<i class="gates-sep" aria-hidden="true"></i>`}<span class=${`gates-group gates-group--${gr.s}`} data-stage=${staged ? gr.s : undefined}>${gr.ids.map((id) => { const w = gateWord(by.get(id)), on = w === 'wait' && working === id;
        return html`<span key=${id} class=${cx('gate', `is-${on ? 'work' : w}`, fresh.current.has(id) && 'is-fresh', at === id && 'is-at')} title=${`${id}: ${by.get(id)?.detail || says[id] || ''}`}
          tabindex=${focusable ? 0 : undefined} onPointerEnter=${() => setAt(id)} onFocus=${() => setAt(id)} onBlur=${() => setAt(null)}></span>`; })}</span>`)}
    </div>
    <p class=${cx('gates-read', g && 'is-gate', g && `is-${gateWord(g)}`)} aria-live="off">${at ? html`<b>${at}</b> ${g?.detail || (working === at ? 'under way' : says[at] ? `${says[at]}: not decided yet` : 'not decided yet')}` : say}</p>
  </div>`;
}

// The ladder, as `room check` and `preset check` print it: one line a gate, then exactly one NEXT, then the verdict.
export function Ladder({ out }) {
  if (!out) return null;
  return html`<div class="ladder">
    <ol>${(out.gates || []).map((g) => { const w = gateWord(g); return html`<li class=${`ladder-row is-${w}`}><span class="ladder-word">${w === 'ok' ? 'ok' : w === 'fail' ? 'FAIL' : 'skip'}</span><b>${g.id}</b><span class="ladder-detail">${g.detail}</span></li>`; })}</ol>
    ${out.next && (out.gates || []).some((g) => gateWord(g) === 'fail') && html`<${Next} text=${out.next} />`}
    ${out.verdict && html`<p class=${cx('ladder-verdict', out.exit === 0 || out.checked || out.proven ? 'is-ok' : 'is-fail')}>${out.verdict}</p>`}
  </div>`;
}

// `code` in a server's words (a NEXT line, the Warden's findings) is drawn as code; there is no other markdown in them
export const codeSpans = (text) => String(text || '').split(/`([^`]+)`/).map((x, i) => (i % 2 ? html`<code>${x}</code>` : x));
export const Next = ({ text }) => html`<p class="next"><b>Next</b><span>${codeSpans(text)}</span></p>`;

// Ask first, in the house style: what will happen in one sentence, the act in red, and the way back.
export const Confirm = ({ say, act, keep = 'Keep it', busy, onYes, onNo }) => html`<div class="confirm crate-confirm" role="group">
  <span>${say}</span><span class="crate-confirm-acts"><${Btn} kind="danger" disabled=${busy} onClick=${onYes}>${act}<//><${Btn} disabled=${busy} onClick=${onNo}>${keep}<//></span></div>`;

export const Fail = ({ text }) => (text ? html`<p class="crate-err" role="alert"><${Icon} name="warn" size=${12} /><span>${text}</span></p>` : null);

// Run an action from a crate: busy while it runs, the server's refusal shown where it was asked.
export function useAct() {
  const [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  const run = async (fn) => { setBusy(true); setErr(null); try { return await fn(); } catch (e) { setErr(String(e.message || e)); return undefined; } finally { setBusy(false); } };
  return { busy, err, run, setErr };
}

const PLACE = { file: 'one file', folder: 'folder' };
const nameOf = (row) => row.id || row.name;
const fileOf = (row) => String(row.source || '').split('/').pop() || nameOf(row);

// A room's crate on the dock: a room that is not installed. Install proves it in the cube, its gates arriving one
// by one; when it proves, `onInstalled` takes it off the dock (the page sends it down the rail). An agent's crate is
// AgentCrate, below.
export function Crate({ row, kind = 'room', onChanged, onInstalled }) {
  const id = row.id, stray = row.state === 'unrecognised';
  const [job, setJob] = useState(row.job && ACTIVE.includes(row.job.state) ? row.job : null), [last, setLast] = useState(null);
  const [shown, setShown] = useState(() => row.job?.gates?.length || 0), [sure, setSure] = useState(null);
  const act = useAct(), el = useRef(), left = useRef(false);
  const active = !!job && (ACTIVE.includes(job.state) || shown < (job.gates || []).length || job.state === 'done');
  const sealed = job?.state === 'done' && shown >= (job.gates || []).length;
  // the last proof, when it did not prove: why, and what to change
  useEffect(() => { if (!id || stray) return; api.proof(kind, id).then((j) => { if (ACTIVE.includes(j.state)) { setShown(j.gates?.length || 0); setJob(j); } else if (j.state === 'failed') setLast(j); }).catch(() => {}); }, [id]);
  // follow a proof under way
  useEffect(() => {
    if (!job || !ACTIVE.includes(job.state)) return undefined;
    const t = setInterval(() => api.proof(kind, id).then(setJob).catch(() => {}), 900);
    return () => clearInterval(t);
  }, [job && ACTIVE.includes(job.state)]);
  // the gates arrive one at a time, however many one poll brought
  useEffect(() => {
    const all = job?.gates || [];
    if (shown < all.length) {
      const g = all[shown], cube = g?.stage === 'cube' || CUBE.includes(g?.id);
      const t = setTimeout(() => { if (cube) play(gateWord(g) === 'fail' ? 'spring' : gateWord(g) === 'ok' ? 'disarm' : 'tick'); setShown(shown + 1); }, cube ? 300 : 0);
      return () => clearTimeout(t);
    }
    if (job && job.state === 'done' && !left.current) { left.current = true; const t = setTimeout(() => onInstalled?.(id, el.current), 650); return () => clearTimeout(t); }
    if (job && job.state === 'failed') { setLast(job); setJob(null); onChanged?.(); }
    return undefined;
  }, [job, shown]);

  // tools the room depends on (task.yaml needs:): fetched on the host once the person approves, never by the room
  const needs = row.needs || [], waiting = needs.filter((n) => !n.cached), fetching = waiting.some((n) => n.fetching);
  useEffect(() => { if (!fetching) return undefined; const t = setInterval(() => onChanged?.(), 1200); return () => clearInterval(t); }, [fetching]);
  const approve = () => act.run(async () => { await api.approveNeeds(id); play('latch'); onChanged?.(); });
  const host = (u) => { try { return new URL(u).host; } catch { return u; } };
  const mb = (b) => `${(b / 1048576).toFixed(b > 1e7 ? 0 : 1)} MB`;
  const install = () => act.run(async () => { const j = await api.install(kind, id); setLast(null); setShown(0); left.current = false; setJob(j); play('latch'); });
  const del = () => act.run(async () => { await api.remove(kind, id); setSure(null); onChanged?.(); });

  const paper = row.paper?.gates || row.gates || [];
  const revealed = job ? (job.gates || []).slice(0, shown) : last ? last.gates || [] : [];
  const by = new Map(paper.map((g) => [g.id, g])); revealed.forEach((g) => by.set(g.id, g));
  const gates = [...by.values()], fails = gates.filter((g) => gateWord(g) === 'fail');
  const paperOk = row.paper ? row.paper.ok : !fails.length;
  const working = workingOn(job), word = sealed ? 'proven' : job ? (job.state === 'working' || job.state === 'done' ? 'installing' : job.state) : row.state;
  const nPaper = paper.filter((g) => gateWord(g) === 'ok').length;
  const next = job ? null : !paperOk ? row.paper?.next || row.next || null : last?.next || null;
  const say = row.broken && !job ? html`<span class="is-bad">${next ? 'It cannot be read as a room.' : codeSpans(row.broken)}</span>`
    : job?.state === 'queued' ? `Queued to install${job.waiting_for ? `: ${job.waiting_for}` : ': next in line'}.`
    : job?.state === 'waiting' ? `Waiting to install: ${job.waiting_for || 'the cube is busy'}.`
    : sealed ? html`<span class="is-live">Proven, seal <b>${job.seal}</b>. Into the cube.</span>`
    : job?.state === 'done' ? html`<span class="is-live">The gates in the cube report.</span>`
    : job ? html`<span class="is-live">${job.doing ? `In the cube: ${job.doing}` : 'In the cube: starting'}</span>`
    : last ? html`Did not install ${ago(last.ended)}${fails.find((g) => g.stage === 'cube' || CUBE.includes(g.id)) ? html`: <b>${fails.find((g) => g.stage === 'cube' || CUBE.includes(g.id)).id}</b> failed` : last.note ? `: ${last.note}` : ''}.`
    : paper.length ? `On paper ${nPaper} of ${paper.length} pass.${paperOk ? ' Not tried in the cube yet.' : ''}` : '';
  const changed = row.state === 'changed';

  if (stray) {
    return html`<article class="crate crate--stray" ref=${el}>
      <header class="crate-head"><span class="crate-kind">${row.form === 'folder' ? 'Folder' : 'File'}</span><span class="crate-state">not a room</span></header>
      <h3 class="crate-file">${row.name}</h3>
      <p class="crate-why">${codeSpans(row.broken)}</p>
      <p class="crate-path"><code>${row.source}</code></p>
    </article>`;
  }
  return html`<article class=${cx('crate', `crate--${kind}`, active && 'is-installing', job?.state === 'working' && 'is-working', row.broken && 'is-broken', changed && 'is-changed', fails.length && !job && 'has-fail')} ref=${el} data-crate=${id}>
    <header class="crate-head">
      <span class="crate-kind">${kind === 'room' ? `Room · ${PLACE[row.form] || row.form}` : 'Agent'}</span>
      <span class=${cx('crate-state', changed && 'is-seam')}>${active && !sealed && job.state !== 'queued' && job.state !== 'waiting' ? html`<${Lamp} state="live" pulse />` : ''}${changed && !job ? 'changed since it was installed' : word}</span>
    </header>
    <div class="crate-id">
      <div class="crate-names"><h3 class="crate-name" title=${id}>${id}</h3>${row.title && html`<p class="crate-title">${row.title}</p>`}</div>
      ${kind === 'room' && row.number != null && html`<span class="crate-bound" title=${`It will be room ${row.number} in the cube`}><i>bound for</i><b>${row.number}</b></span>`}
    </div>
    ${gates.length || kind === 'room' ? html`<${GateStrip} gates=${gates} expect=${kind === 'room' ? [...PAPER, ...CUBE] : []} working=${working} say=${say} label=${`Gates of ${id}`} />` : html`<p class="gates-read">${say}</p>`}
    ${next && html`<${Next} text=${next} />`}
    ${needs.length > 0 && html`<div class="crate-needs" aria-label="Tools this room needs">
      <p class="crate-needs-say">${waiting.length ? `Needs ${waiting.length === 1 ? 'a download' : `${waiting.length} downloads`} before it can be proved. Approving fetches ${waiting.length === 1 ? 'it' : 'them'} once onto this machine; the room never goes online.` : 'Its tools are on this machine.'}</p>
      <ul>${needs.map((n) => html`<li key=${n.id}><b>${n.id}</b> <span>${host(n.url)} · <code>${n.sha256.slice(0, 12)}</code></span> <i class=${cx(n.error && 'is-bad')}>${n.cached ? 'ready' : n.error ? n.error : n.fetching ? `${mb(n.done || 0)}${n.total ? ` of ${mb(n.total)}` : ''}` : 'not downloaded'}</i></li>`)}</ul>
      ${waiting.length > 0 && html`<${Btn} kind="lamp" icon="download" disabled=${act.busy || fetching} onClick=${approve}>${fetching ? 'Downloading' : 'Approve download'}<//>`}
    </div>`}
    <${Fail} text=${act.err} />
    ${sure === 'delete' ? html`<${Confirm} say=${html`Delete <b>${fileOf(row)}</b>? It is removed from the ${kind === 'room' ? 'rooms' : 'agents'} folder for good.`} act="Delete" busy=${act.busy} onYes=${del} onNo=${() => setSure(null)} />`
      : html`<footer class="crate-acts">
        ${!active && html`<${Btn} kind=${row.broken || !paperOk ? undefined : 'lamp'} icon="arrow" disabled=${act.busy || !!row.broken || !paperOk || waiting.length > 0} onClick=${install} title=${row.broken ? row.broken : waiting.length ? 'Approve its downloads first' : !paperOk ? 'Its gates on paper must pass first' : kind === 'room' ? 'Prove it in the cube: build it, then the idle subject, the reference and every decoy' : 'Install it'}>${last ? 'Install again' : 'Install'}<//>`}
        ${active && html`<span class="crate-busy"><${Lamp} state=${sealed ? 'pass' : 'live'} pulse=${!sealed} />${sealed ? 'sealed' : job.state === 'working' || job.state === 'done' ? `${revealed.filter((g) => g.stage === 'cube' || CUBE.includes(g.id)).length} of ${CUBE.length} in the cube` : job.state}</span>`}
        ${kind === 'room' && !row.broken && html`<a class="link crate-read" href=${`#/room/${id}`}>Read it</a>`}
        <span class="crate-tools">
          <a class="iconbtn" href=${api.fileUrl(kind, id)} download=${`${id}${kind === 'room' ? '.room.yaml' : '.agent.yaml'}`} aria-label=${`Download ${id} as one file`} title="Download as one file"><${Icon} name="download" size=${14} /></a>
          <button type="button" class="iconbtn" disabled=${active || act.busy} onClick=${() => setSure('delete')} aria-label=${`Delete ${id}`} title="Delete"><${Icon} name="trash" size=${14} /></button>
        </span>
      </footer>`}
  </article>`;
}

// An agent on the dock. Install climbs its ladder: its gates on paper, then on the host (the kit is fetched and built),
// then one attempt in the cube's antechamber on the model server given. Passing all of it seals it, and the launch bay
// can send it in. It stays here either way: installed with its seal, or with the gate that stopped it and what to do.
export function AgentCrate({ row, onChanged }) {
  const id = row.id, local = row.origin === 'local', changed = row.state === 'changed';
  const [job, setJob] = useState(row.job && ACTIVE.includes(row.job.state) ? row.job : null), [last, setLast] = useState(null);
  const [shown, setShown] = useState(() => row.job?.gates?.length || 0), [sure, setSure] = useState(null), [ask, setAsk] = useState(null);
  const act = useAct(), over = useRef(false);
  const live = !!job && ACTIVE.includes(job.state), all = job?.gates || [];
  const sealed = job?.state === 'done' && shown >= all.length;
  // the last install kept: its thirteen gates when it sealed, or why it did not
  useEffect(() => { if (!id) return; api.proof('agent', id).then((j) => { if (ACTIVE.includes(j.state)) { setShown(j.gates?.length || 0); setJob(j); } else if (j.state === 'failed' || j.state === 'done') setLast(j); }).catch(() => {}); }, [id]);
  useEffect(() => {
    if (!live) return undefined;
    const t = setInterval(() => api.proof('agent', id).then(setJob).catch(() => {}), 900);
    return () => clearInterval(t);
  }, [live]);
  // the gates arrive one at a time, however many one poll brought; then the crate settles where it stands
  useEffect(() => {
    if (!job) return undefined;
    if (shown < all.length) {
      const g = all[shown], slow = g.stage !== 'paper';
      const t = setTimeout(() => { if (slow) play(gateWord(g) === 'fail' ? 'spring' : gateWord(g) === 'ok' ? 'disarm' : 'tick'); setShown(shown + 1); }, slow ? 260 : 0);
      return () => clearTimeout(t);
    }
    if (live || over.current) return undefined;
    over.current = true;
    if (job.state === 'done') play('dock');
    const t = setTimeout(() => { setLast(job); setJob(null); onChanged?.(); }, job.state === 'done' ? 1600 : 0);
    return () => clearTimeout(t);
  }, [job, shown]);

  const start = (body) => act.run(async () => {
    try { const j = await api.install('agent', id, body); setAsk(null); setLast(null); setShown(0); over.current = false; setJob(j); play('latch'); }
    catch (e) { if (e.status === 422 && (e.body?.needs === 'model_server' || /model.server/i.test(e.message)) && !body?.model_server) { setAsk((v) => v ?? ''); return; } throw e; }
  });
  const uninstall = () => act.run(async () => { await api.uninstall('agent', id); setSure(null); setLast(null); onChanged?.(); });
  const del = () => act.run(async () => { await api.remove('agent', id); setSure(null); onChanged?.(); });

  // an install kept from before the seal that stands now (one made from the command line since) says nothing of it
  const kept = last && !(row.installed && last.state === 'failed' && ms(row.installed_at) > ms(last.ended)) && (last.state === 'failed' || row.installed) ? last : null;
  const paper = row.gates || [], by = new Map();
  if (job) all.slice(0, shown).forEach((g) => by.set(g.id, g));
  else { (kept?.gates?.length ? kept.gates : row.installed ? row.sealed_gates || [] : []).forEach((g) => by.set(g.id, g)); paper.forEach((g) => by.set(g.id, g)); }   // the file as it reads now over what the last install saw
  const gates = [...by.values()], fails = gates.filter((g) => gateWord(g) === 'fail'), nOk = gates.filter((g) => gateWord(g) === 'ok').length;
  const paperOk = !paper.some((g) => gateWord(g) === 'fail'), failed = kept?.state === 'failed' && !job;
  const working = job?.state === 'working' ? AGENT_GATES.find((g) => !by.has(g)) : null;
  const full = !job && row.installed && (kept?.state === 'done' || (!kept && (row.sealed_gates || []).length > 0));                // every gate of the install that sealed it
  const expect = job || failed || full || !row.installed ? AGENT_GATES : AGENT_PAPER;
  const next = job ? null : !paperOk ? row.next : failed ? kept.next : null;
  const build = failed && !local && fails[0]?.id === 'fetch' && /--build/.test(kept.next || '');
  const word = sealed ? 'installed' : job ? (job.state === 'queued' || job.state === 'waiting' ? job.state : 'installing') : row.state;
  const say = row.broken && !job ? html`<span class="is-bad">It cannot be read as an agent file.</span>`
    : job?.state === 'queued' ? `Queued to install${job.waiting_for ? `: ${job.waiting_for}` : ': next in line'}.`
    : job?.state === 'waiting' ? `Waiting to install: ${job.waiting_for || 'the cube is busy'}.`
    : sealed ? html`<span class="is-live">Installed, seal <b>${job.seal}</b>. The launch bay can send it in.</span>`
    : job && !live ? html`<span class="is-live">The gates report.</span>`
    : job ? html`<span class="is-live">${AGENT_STAGE[working] === 'cube' ? 'In the cube' : AGENT_STAGE[working] === 'host' ? 'On the host' : 'On paper'}${job.doing && job.doing !== 'starting' ? `: ${job.doing}` : ''}</span>`
    : failed ? html`Did not install ${ago(kept.ended)}${fails[0] ? html`: <b>${fails[0].id}</b> failed ${STAGE_SAY[fails[0].stage || AGENT_STAGE[fails[0].id]] || ''}` : kept.note ? `: ${kept.note}` : ''}.${row.installed ? ' The seal it had still holds.' : ''}`
    : changed ? `${row.detail ? `${row.detail.replace(/^agent [^:]*: /, '').replace(/^./, (c) => c.toUpperCase())}, so` : 'Its file or its kit changed after it was sealed, so'} the launch bay will not send it in. ${paperOk ? 'Install it again.' : ''}`
    : full ? (nOk === gates.length ? `All ${gates.length} gates passed when it was installed.` : `${nOk} of ${gates.length} gates passed when it was installed; ${gates.length - nOk - fails.length} not tried.`)
    : row.installed ? 'Sealed: its whole ladder passed when it was installed.'
    : paper.length ? `On paper ${paper.filter((g) => gateWord(g) === 'ok').length} of ${paper.length} pass.${paperOk ? ' Not tried on the host or in the cube yet.' : ''}` : '';
  const takes = Object.entries(row.args || {});

  return html`<article class=${cx('crate crate--agent', job && 'is-installing', job?.state === 'working' && 'is-working', row.broken && 'is-broken', changed && !job && 'is-changed', row.installed && !job && 'is-sealed', fails.length && !job && 'has-fail')} data-crate=${id}>
    <header class="crate-head">
      <span class="crate-kind">Agent · ${local ? 'yours' : 'stock'}</span>
      <span class=${cx('crate-state', changed && !job && 'is-seam')}>${live && job.state === 'working' ? html`<${Lamp} state="live" pulse />` : (sealed || (row.installed && !job)) ? html`<${Lamp} state="pass" />` : ''}${changed && !job ? 'changed since it was installed' : word}</span>
    </header>
    <div class="crate-id"><div class="crate-names"><h3 class="crate-name" title=${id}>${id}</h3>${row.title && html`<p class="crate-title">${row.title}</p>`}
      ${!row.broken && html`<p class="crate-specs">${[row.harness && `harness ${row.harness}`, ...takes.map(([k, v]) => `${k} ${v}`)].filter(Boolean).join(' · ')}</p>`}</div></div>
    ${row.seal && !job && html`<dl class="cube-facts">
      <div><dt>${row.installed ? 'Seal' : 'Seal, broken'}</dt><dd><code class=${cx(!row.installed && 'is-off')}>${row.seal}</code></dd></div>
      <div><dt>Installed</dt><dd>${ago(row.installed_at)}</dd></div>
    </dl>`}
    <${GateStrip} gates=${gates} expect=${expect} working=${working} say=${say} says=${AGENT_SAY} stages=${AGENT_STAGE} staged label=${`Gates of ${id}`} />
    ${next && html`<${Next} text=${next} />`}
    <${Fail} text=${act.err} />
    ${ask != null && !job && html`<form class="crate-ask" onSubmit=${(e) => { e.preventDefault(); if (/^https?:\/\/\S+$/.test(ask.trim())) start({ model_server: ask.trim() }); }}>
      <label class="label" for=${`ask-${id}`}>Which model server should it be tried on?</label>
      <div class="crate-ask-in"><input class="input input--code" id=${`ask-${id}`} inputmode="url" autocomplete="off" spellcheck=${false} placeholder="http://127.0.0.1:8080" value=${ask} onInput=${(e) => setAsk(e.target.value)} ref=${(el) => el && !el.dataset.f && (el.dataset.f = 1, el.focus())} />
        <${Btn} kind="lamp" type="submit" icon="arrow" disabled=${act.busy || !/^https?:\/\/\S+$/.test(ask.trim())}>Install<//>
        <button type="button" class="iconbtn" aria-label="Cancel" onClick=${() => { setAsk(null); act.setErr(null); }}><${Icon} name="x" size=${14} /></button></div>
      <p class="crate-ask-say">Install makes one attempt in the antechamber against it. It never loads a model: the server must be serving one.</p>
    </form>`}
    ${sure === 'uninstall' ? html`<${Confirm} say=${html`Uninstall <b>${id}</b>? Its seal is removed, and the launch bay and any preset that names it cannot send it in until it is installed again. Its file stays.`} act="Uninstall" busy=${act.busy} onYes=${uninstall} onNo=${() => setSure(null)} />`
      : sure === 'delete' ? html`<${Confirm} say=${html`Delete <b>${fileOf(row)}</b>? It is removed from your agents folder for good${row.seal ? ', and its seal with it' : ''}.`} act="Delete" busy=${act.busy} onYes=${del} onNo=${() => setSure(null)} />`
      : html`<footer class="crate-acts">
        ${!job && !row.installed && ask == null && html`<${Btn} kind=${row.broken || !paperOk ? undefined : 'lamp'} icon="arrow" disabled=${act.busy || !!row.broken || !paperOk} onClick=${() => start()} title=${row.broken ? row.broken : !paperOk ? 'Its gates on paper must pass first' : 'Climb its ladder: fetch and build its kit, then one attempt in the antechamber'}>${failed || changed ? 'Install again' : 'Install'}<//>`}
        ${build && ask == null && html`<${Btn} disabled=${act.busy} onClick=${() => start({ build: true })} title="Run the build command its file names on this machine, then install">Build its kit, then install<//>`}
        ${!job && row.installed && html`<${Btn} href=${`#/launch?agent=${encodeURIComponent(id)}`} icon="arrow" title="Open the launch bay with this agent picked">Send it in<//>`}
        ${job && html`<span class="crate-busy"><${Lamp} state=${sealed ? 'pass' : 'live'} pulse=${!sealed} />${sealed ? 'sealed' : job.state === 'queued' || job.state === 'waiting' ? job.state : `${by.size} of ${AGENT_GATES.length} gates`}</span>`}
        <span class="crate-tools">
          ${!job && row.installed && html`<button type="button" class="crate-text" disabled=${act.busy} onClick=${() => setSure('uninstall')} title="Remove its seal. Its file stays on the dock">Uninstall</button>`}
          <a class="iconbtn" href=${api.fileUrl('agent', id)} download=${`${id}.agent.yaml`} aria-label=${`Download ${id}.agent.yaml`} title="Download its file"><${Icon} name="download" size=${14} /></a>
          ${local && html`<button type="button" class="iconbtn" disabled=${!!job || act.busy} onClick=${() => setSure('delete')} aria-label=${`Delete ${id}`} title="Delete"><${Icon} name="trash" size=${14} /></button>`}
        </span>
      </footer>`}
  </article>`;
}

// A room in the cube: installed, so it has its number. From here it is opened, inspected by the Warden, carried away
// as one file, uninstalled (back onto the dock), or deleted.
export function CubeCrate({ row, onChanged, arriving, cellRef }) {
  const id = row.id, p = row.provenance || {}, w = p.warden;
  const [sure, setSure] = useState(null), [insp, setInsp] = useState(row.inspection?.state === 'working' ? { state: 'working', notes: [] } : null);
  const act = useAct();
  const working = insp?.state === 'working';
  useEffect(() => {
    if (!working) return undefined;
    const t = setInterval(() => api.inspection(id).then((s) => { setInsp(s); if (s.state !== 'working') onChanged?.(); }).catch(() => {}), 1500);
    return () => clearInterval(t);
  }, [working]);
  const ask = () => act.run(async () => { const s = await api.inspect(id); setInsp(s); });
  const uninstall = () => act.run(async () => { await api.uninstall('room', id); setSure(null); onChanged?.(); });
  const del = () => act.run(async () => { await api.remove('room', id); setSure(null); onChanged?.(); });
  const note = insp?.notes?.length ? insp.notes[insp.notes.length - 1].note : 'queued';
  const blocker = w && (w.findings || []).find((f) => f.severity === 'blocker');
  const failed = insp?.state === 'failed' ? insp.problem : null;
  return html`<article class=${cx('crate crate--cube', arriving && 'is-arriving', p.state === 'verified' && 'is-verified')} ref=${cellRef} data-cube=${id}>
    <div class="cube-cell">
      <span class="cube-tools">
        <a class="iconbtn" href=${api.fileUrl('room', id)} download=${`${id}.room.yaml`} aria-label=${`Download ${id} as one file`} title="Download as one file"><${Icon} name="download" size=${14} /></a>
        <button type="button" class="iconbtn" disabled=${working || act.busy} onClick=${() => setSure('delete')} aria-label=${`Delete ${id}`} title="Delete"><${Icon} name="trash" size=${14} /></button></span>
      <a class="cube-num" href=${`#/room/${id}`} aria-label=${`Room ${row.number}: ${row.title}`}>${row.number}</a>
      <div class="cube-names">
        <h3 class="cube-title"><a href=${`#/room/${id}`}>${row.title || id}</a></h3>
        <p class="cube-id"><code>${id}</code><${RoomMark} prov=${p} word /></p>
      </div>
    </div>
    <dl class="cube-facts">
      <div><dt>Seal</dt><dd><code>${row.seal}</code></dd></div>
      <div><dt>Proven</dt><dd>${ago(row.proved_at)}</dd></div>
      <div><dt>Attempts</dt><dd>${row.attempts}</dd></div>
    </dl>
    <${GateStrip} gates=${p.gates || []} expect=${[...PAPER, ...CUBE]} say=${`All ${(p.gates || []).length} gates passed when it was proven.`} label=${`Gates of ${id}`} />
    ${working ? html`<p class="warden-line is-working"><${Lamp} state="live" pulse /><span><b>The Warden is inspecting.</b> ${note}</span></p>`
      : w && w.current ? html`<p class=${cx('warden-line', w.verdict === 'refused' && 'is-refused')}>${w.verdict === 'verified' ? html`<span>Inspected ${ago(w.at)}: nothing blocks it.</span>` : html`<span><b>Refused by the Warden</b> ${ago(w.at)}${blocker ? html`: ${blocker.text}` : ''} <a class="link" href=${`#/room/${id}`}>What to change</a></span>`}</p>`
      : w && !w.current ? html`<p class="warden-line"><span>The Warden's verdict was for an earlier version of this room.</span></p>` : ''}
    <${Fail} text=${act.err || (failed && `The Warden filed no verdict: ${failed}`)} />
    ${sure === 'uninstall' ? html`<${Confirm} say=${html`Uninstall <b>${id}</b>? Its seal${w ? ' and the Warden\'s verdict are' : ' is'} removed and it goes back on the dock. Its file stays.`} act="Uninstall" busy=${act.busy} onYes=${uninstall} onNo=${() => setSure(null)} />`
      : sure === 'delete' ? html`<${Confirm} say=${html`Delete <b>${fileOf(row)}</b>? The room leaves the cube and its file is removed for good.`} act="Delete" busy=${act.busy} onYes=${del} onNo=${() => setSure(null)} />`
      : html`<footer class="crate-acts">
        <${Btn} href=${`#/room/${id}`}>Dossier<//>
        ${!(w?.current && w.verdict === 'verified') && html`<${Btn} disabled=${working || act.busy} onClick=${ask} title="The Warden reads every file and tries to defeat the room on paper">${working ? 'Inspecting' : w?.current ? 'Ask again' : 'Ask the Warden'}<//>`}
        <span class="crate-tools"><button type="button" class="crate-text" disabled=${working || act.busy} onClick=${() => setSure('uninstall')} title="Take it out of the cube: its seal is removed and it goes back on the dock">Uninstall</button></span>
      </footer>`}
  </article>`;
}

