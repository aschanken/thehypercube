// The Dock's crates. A file that arrives is a crate: it carries its gates as a strip of small marks, says the one thing
// to do next when a gate fails, and is installed (proven in the cube) from where it stands. One component draws a room
// and, later, an agent: both kinds have the same row shape, routes and proof job.
// Gate strip, ladder and the confirm in the house style are shared with the presets lane and the dossier.
import { html, cx, useState, useEffect, useRef } from '../lib/h.js';
import { api } from '../lib/api.js';
import { ago } from '../lib/fmt.js';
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
// the gate under the pointer or the focus.
export function GateStrip({ gates = [], expect = [], working, say, big, focusable, label = 'Gates' }) {
  const [at, setAt] = useState(null), seen = useRef(new Map()), fresh = useRef(new Set());
  const by = new Map(gates.map((g) => [g.id, g]));
  const ids = [...expect, ...gates.map((g) => g.id).filter((id) => !expect.includes(id))];
  const stage = (id) => by.get(id)?.stage || (CUBE.includes(id) ? 'cube' : id === 'acts' ? 'smoke' : 'paper');
  const groups = [];
  ids.forEach((id) => { const s = stage(id), last = groups[groups.length - 1]; if (last && last.s === s) last.ids.push(id); else groups.push({ s, ids: [id] }); });
  // a gate that was waiting and has just been decided arrives: it is drawn with a latch once
  fresh.current = new Set();
  ids.forEach((id) => { const w = gateWord(by.get(id)), was = seen.current.get(id); if (was && (was === 'wait') && w !== 'wait') fresh.current.add(id); seen.current.set(id, w); });
  const sum = ids.map((id) => `${id} ${gateWord(by.get(id)) === 'wait' ? (working === id ? 'under way' : 'not yet') : gateWord(by.get(id)) === 'ok' ? 'passes' : gateWord(by.get(id)) === 'fail' ? 'fails' : 'not tried'}`).join(', ');
  const g = at && by.get(at);
  return html`<div class=${cx('gates', big && 'gates--big')} onPointerLeave=${() => setAt(null)}>
    <div class="gates-strip" role="img" aria-label=${`${label}: ${sum}`}>
      ${groups.map((gr, i) => html`${i > 0 && html`<i class="gates-sep" aria-hidden="true"></i>`}<span class=${`gates-group gates-group--${gr.s}`}>${gr.ids.map((id) => { const w = gateWord(by.get(id)), on = w === 'wait' && working === id;
        return html`<span key=${id} class=${cx('gate', `is-${on ? 'work' : w}`, fresh.current.has(id) && 'is-fresh', at === id && 'is-at')} title=${`${id}: ${by.get(id)?.detail || GATE_SAY[id] || ''}`}
          tabindex=${focusable ? 0 : undefined} onPointerEnter=${() => setAt(id)} onFocus=${() => setAt(id)} onBlur=${() => setAt(null)}></span>`; })}</span>`)}
    </div>
    <p class=${cx('gates-read', g && 'is-gate', g && `is-${gateWord(g)}`)} aria-live="off">${at ? html`<b>${at}</b> ${g?.detail || (working === at ? 'under way' : GATE_SAY[at] ? `${GATE_SAY[at]}: not decided yet` : 'not decided yet')}` : say}</p>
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

// A crate on the dock: a room (or an agent) that is not installed. Install proves it in the cube, its gates arriving one
// by one; when it proves, `onInstalled` takes it off the dock (the page sends it down the rail).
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
    <${Fail} text=${act.err} />
    ${sure === 'delete' ? html`<${Confirm} say=${html`Delete <b>${fileOf(row)}</b>? It is removed from the ${kind === 'room' ? 'rooms' : 'agents'} folder for good.`} act="Delete" busy=${act.busy} onYes=${del} onNo=${() => setSure(null)} />`
      : html`<footer class="crate-acts">
        ${!active && html`<${Btn} kind=${row.broken || !paperOk ? undefined : 'lamp'} icon="arrow" disabled=${act.busy || !!row.broken || !paperOk} onClick=${install} title=${row.broken ? row.broken : !paperOk ? 'Its gates on paper must pass first' : kind === 'room' ? 'Prove it in the cube: build it, then the idle subject, the reference and every decoy' : 'Install it'}>${last ? 'Install again' : 'Install'}<//>`}
        ${active && html`<span class="crate-busy"><${Lamp} state=${sealed ? 'pass' : 'live'} pulse=${!sealed} />${sealed ? 'sealed' : job.state === 'working' || job.state === 'done' ? `${revealed.filter((g) => g.stage === 'cube' || CUBE.includes(g.id)).length} of ${CUBE.length} in the cube` : job.state}</span>`}
        ${kind === 'room' && !row.broken && html`<a class="link crate-read" href=${`#/room/${id}`}>Read it</a>`}
        <span class="crate-tools">
          <a class="iconbtn" href=${api.fileUrl(kind, id)} download=${`${id}${kind === 'room' ? '.room.yaml' : '.agent.yaml'}`} aria-label=${`Download ${id} as one file`} title="Download as one file"><${Icon} name="download" size=${14} /></a>
          <button type="button" class="iconbtn" disabled=${active || act.busy} onClick=${() => setSure('delete')} aria-label=${`Delete ${id}`} title="Delete"><${Icon} name="trash" size=${14} /></button>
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

