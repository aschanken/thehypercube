// The Dock: the cube's loading dock. Files arrive at the hatch (dropped, pasted or picked), are told apart by what
// they hold, and land as crates. A room crate that proves is installed: its gates arrive one by one, then it travels
// down the rail into the cube. Presets are checked here and proven in the antechamber. An agent is installed where it
// stands, by its own ladder, and stays in its lane with its seal: the launch bay picks from those. Machine world.
// Only added rooms and custom presets are handled here; stock rooms never appear on this page.
import { html, cx, useState, useEffect, useRef, reducedMotion } from '../lib/h.js';
import { api } from '../lib/api.js';
import { loadRooms } from '../lib/store.js';
import { ago, plural } from '../lib/fmt.js';
import { play } from '../lib/sound.js';
import { Btn, Icon, Lamp, Loading, Fault, Name } from '../components/ui.js';
import { PRESET_NAME, specs, subjectOf } from '../components/loadouts.js';
import { PresetMark } from '../components/marks.js';
import { Crate, AgentCrate, CubeCrate, GateStrip, Ladder, Next, Confirm, Fail, useAct, PAPER, AGENT_PAPER, AGENT_SAY, AGENT_STAGE, gateWord } from '../components/crate.js';

const PRESET_GATES = ['shape', 'agent', 'no-secrets', 'named', 'kit', 'environment', 'model', 'rooms', 'acts'];

// ---------------- what a file is ----------------
// Read by what it holds, the way the server will read it: a room has an id and a prompt (or its files) at the top; a
// preset is a launch (agent, subject, tasks); an agent file names a harness and a launcher. The name helps when it
// has one: <id>.room.yaml, <name>.agent.yaml.
const topKeys = (text) => { try { const o = JSON.parse(text); return o && typeof o === 'object' && !Array.isArray(o) ? { keys: Object.keys(o), obj: o } : { keys: [] }; } catch { return { keys: [...text.matchAll(/^([A-Za-z_][\w-]*)\s*:/gm)].map((m) => m[1]) }; } };
export function sniff(text, fileName = '') {
  const low = fileName.toLowerCase(), { keys, obj } = topKeys(text), has = (k) => keys.includes(k);
  const id = obj ? (typeof obj.id === 'string' ? obj.id : null) : (/^id:\s*["']?([^"'\s#]+)/m.exec(text)?.[1] || null);
  const stem = fileName.replace(/\.(room|agent)?\.?(ya?ml|json)$/i, '').replace(/\.$/, '');
  if (/\.agent\.(ya?ml|json)$/.test(low) || (has('harness') && has('launcher'))) return { kind: 'agent', name: id || stem || null };
  if (/\.room\.ya?ml$/.test(low) || (has('id') && (has('prompt') || has('files') || has('grading')))) return { kind: 'room', name: id };
  if (['agent', 'subject', 'tasks', 'repeat', 'label'].some(has) && !has('prompt')) return { kind: 'preset', name: PRESET_NAME.test(stem) ? stem : '' };
  return { kind: null };
}
const WHAT = { room: 'a room', preset: 'a preset', agent: 'an agent' };

// ---------------- the hatch ----------------
function Hatch({ where, onAdded }) {
  const [armed, setArmed] = useState(false), [paste, setPaste] = useState(false), [text, setText] = useState(''), [name, setName] = useState('');
  const [busy, setBusy] = useState(false), [slips, setSlips] = useState([]), pick = useRef(), depth = useRef(0), area = useRef();
  const read = text.trim() ? sniff(text) : null;
  const say = (slip) => setSlips((s) => [slip, ...s.filter((x) => x.key !== slip.key)].slice(0, 4));
  // one file through the hatch: told apart, then written by its kind's route; a name that is taken is offered to replace
  const send = async ({ text: t, zip, file = '', presetName, replace = false, key = `${file || 'pasted'}:${Date.now()}` }) => {
    if (zip) {   // a zip of a room folder: the server unpacks it in memory, checks every path and installs it like a pasted room
      setBusy(true);
      try {
        const row = await api.addZip(zip, replace);
        say({ key, file, kind: 'room', name: row.id, row });
        play('latch'); onAdded('room', row.id);
        return true;
      } catch (e) {
        const exists = e.status === 409 && (e.body?.exists || /already|exists/.test(e.message));
        say({ key, file, kind: 'room', error: e.message, exists, retry: exists ? { zip, file, key } : null });
        return false;
      } finally { setBusy(false); }
    }
    const s = sniff(t, file);
    if (!s.kind) return say({ key, file, error: `This does not read as a room, a preset or an agent${file ? ` (${file})` : ''}. A room file has id, prompt and files at the top; a preset holds a launch: agent, subject, tasks; an agent file names a harness and its launcher.` });
    const n = s.kind === 'preset' ? (presetName ?? s.name) : s.name;
    if (s.kind === 'preset' && !n) return say({ key, file, kind: 'preset', needName: true, text: t, error: file ? `${file} is not a preset name. Give it one.` : null });
    setBusy(true);
    try {
      if (s.kind === 'preset') {
        const r = await api.putPresetFile(n, t, replace);
        say({ key, file, kind: 'preset', name: n, preset: r.preset, check: r.check });
      } else {
        const row = await api.addFile(s.kind, t, replace);
        say({ key, file, kind: s.kind, name: row.id || n, row });
      }
      play('latch'); onAdded(s.kind, n);
      return true;
    } catch (e) {
      const exists = e.status === 409 && (e.body?.exists || /already|exists/.test(e.message));
      say({ key, file, kind: s.kind, name: n, error: e.status === 404 && s.kind === 'agent' ? 'This control room does not take agent files yet.' : e.message, exists, retry: exists ? { text: t, file, presetName: n, key } : null });
      return false;
    } finally { setBusy(false); }
  };
  const take = async (files) => { for (const f of [...files]) await (/\.zip$/i.test(f.name) ? send({ zip: await f.arrayBuffer(), file: f.name }) : send({ text: await f.text(), file: f.name })); };
  // the whole page takes a drop: a file let go anywhere on the Dock goes through the hatch
  useEffect(() => {
    const has = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
    const enter = (e) => { if (!has(e)) return; e.preventDefault(); depth.current++; setArmed(true); };
    const over = (e) => { if (has(e)) e.preventDefault(); };
    const leave = (e) => { if (!has(e)) return; depth.current = Math.max(0, depth.current - 1); if (!depth.current) setArmed(false); };
    const drop = (e) => { if (!has(e)) return; e.preventDefault(); depth.current = 0; setArmed(false); play('latch'); take(e.dataTransfer.files); };
    addEventListener('dragenter', enter); addEventListener('dragover', over); addEventListener('dragleave', leave); addEventListener('drop', drop);
    return () => { removeEventListener('dragenter', enter); removeEventListener('dragover', over); removeEventListener('dragleave', leave); removeEventListener('drop', drop); };
  }, []);
  const submit = async (e) => { e.preventDefault(); if (!read?.kind || busy) return; if (await send({ text, presetName: read.kind === 'preset' ? name.trim() : undefined })) { setText(''); setName(''); setPaste(false); } };
  const badName = read?.kind === 'preset' && name.trim() && !PRESET_NAME.test(name.trim());
  return html`<section class=${cx('hatch', armed && 'is-armed', paste && 'is-paste')} aria-label="The hatch: add a room, a preset or an agent">
    <div class="hatch-plate">
      <div class="hatch-doors" aria-hidden="true"><i></i><i></i></div>
      <div class="hatch-face">
        <span class="hatch-icon" aria-hidden="true"><${Icon} name="intake" size=${22} /></span>
        <div class="hatch-words"><h2 class="hatch-title">${armed ? 'Let go to load it' : 'Drop a room, preset or agent'}</h2>
          <p class="hatch-say">A room is one <code>${'<id>.room.yaml'}</code> or a <code>.zip</code> of its folder; a preset is <code>${'<name>.json'}</code> or <code>.yaml</code>; an agent is <code>${'<id>.agent.yaml'}</code>. Its gates on paper run at once. Nothing a room or an agent holds runs until you install it.</p></div>
        <div class="hatch-acts">
          <${Btn} icon="edit" onClick=${() => { setPaste(!paste); setTimeout(() => area.current?.focus(), 0); }} aria-expanded=${String(paste)}>${paste ? 'Close' : 'Paste text'}<//>
          <${Btn} icon="file" onClick=${() => pick.current?.click()}>Choose a file<//>
          <input type="file" ref=${pick} accept=".yaml,.yml,.json,.zip" multiple hidden onChange=${(e) => { take(e.target.files); e.target.value = ''; }} />
        </div>
      </div>
    </div>
    ${paste && html`<form class="hatch-paste" onSubmit=${submit}>
      <label class="label" for="hatch-text">The file's text</label>
      <textarea id="hatch-text" class="input input--code" rows="10" spellcheck=${false} ref=${area} placeholder=${'id: parcel-sort\ntitle: ...\nprompt: |\n  ...\nfiles:\n  ...'} value=${text} onInput=${(e) => setText(e.target.value)}></textarea>
      <div class="hatch-paste-foot">
        <p class=${cx('hatch-reads', read && !read.kind && 'is-bad')}>${!read ? 'Paste a room file, a preset file or an agent file.' : read.kind ? html`Reads as ${WHAT[read.kind]}${read.name ? html`: <b>${read.name}</b>` : ''}.` : 'This does not read as a room, a preset or an agent yet.'}</p>
        ${read?.kind === 'preset' && html`<label class="hatch-name"><span class="label">Preset name</span><input class="input input--code" maxlength="64" placeholder="door-opener" value=${name} onInput=${(e) => setName(e.target.value)} /></label>`}
        <${Btn} kind="lamp" type="submit" icon="arrow" disabled=${busy || !read?.kind || (read.kind === 'preset' && (!name.trim() || badName))}>Put it on the dock<//>
      </div>
      ${badName && html`<p class="field-problem" role="alert">A preset name is letters, digits, space, dot, dash or underscore, up to 64.</p>`}
    </form>`}
    ${slips.length > 0 && html`<ol class="slips" aria-live="polite">${slips.map((s) => html`<${Slip} key=${s.key} s=${s} busy=${busy} onRetry=${(r) => send(r)} onDismiss=${() => setSlips((x) => x.filter((y) => y.key !== s.key))} />`)}</ol>`}
    <p class="hatch-where">${where.rooms && html`<span>Rooms land in <code>${where.rooms}</code></span>`}${where.presets && html`<span>presets in <code>${where.presets}</code></span>`}${where.agents && html`<span>agents in <code>${where.agents}</code></span>`}</p>
  </section>`;
}

// What came of one file through the hatch, shown where it went in.
function Slip({ s, busy, onRetry, onDismiss }) {
  const [name, setName] = useState('');
  const label = s.kind ? `${s.kind === 'room' ? 'Room' : s.kind === 'agent' ? 'Agent' : 'Preset'}${s.name ? ` ${s.name}` : ''}` : s.file || 'Pasted text';
  const paperFails = s.row?.paper && !s.row.paper.ok;
  const agentGates = s.kind === 'agent' ? s.row?.gates || [] : null, agentFails = (agentGates || []).some((g) => gateWord(g) === 'fail');
  return html`<li class=${cx('slip', s.error ? 'is-bad' : 'is-ok')}>
    <header class="slip-head"><span class="slip-kind">${s.file ? html`<${Icon} name="file" size=${12} /> ${s.file}` : 'pasted'}</span>
      <b class="slip-name">${s.error ? label : s.kind === 'preset' ? html`Preset <i>${s.name}</i> is in the rack` : html`${s.kind === 'room' ? 'Room' : 'Agent'} <i>${s.name}</i> is on the dock`}</b>
      <button type="button" class="iconbtn" aria-label="Dismiss" onClick=${onDismiss}><${Icon} name="x" size=${12} /></button></header>
    ${s.needName ? html`<form class="slip-name-form" onSubmit=${(e) => { e.preventDefault(); if (PRESET_NAME.test(name.trim())) onRetry({ text: s.text, file: s.file, presetName: name.trim(), key: s.key }); }}>
        <p>${s.error || 'It reads as a preset. Name it to put it in the rack.'}</p>
        <input class="input input--code" maxlength="64" placeholder="door-opener" value=${name} onInput=${(e) => setName(e.target.value)} aria-label="Preset name" />
        <${Btn} kind="lamp" type="submit" disabled=${busy || !PRESET_NAME.test(name.trim())}>Name it<//></form>`
      : s.error ? html`${s.exists ? html`<${Confirm} say=${html`${s.error.replace(/: send .*$/, '').replace(/: send "?replace"?.*$/, '')}. Replace it with this one?`} act="Replace it" keep="Leave it" busy=${busy} onYes=${() => onRetry({ ...s.retry, replace: true })} onNo=${onDismiss} />` : html`<${Fail} text=${s.error} />`}`
      : s.kind === 'preset' ? html`<${Ladder} out=${s.check} />`
      : html`${s.row?.paper && html`<${GateStrip} gates=${s.row.paper.gates} expect=${PAPER} say=${paperFails ? `On paper ${s.row.paper.gates.filter((g) => gateWord(g) === 'ok').length} of ${s.row.paper.gates.length} pass.` : 'Every gate on paper passes. Install it from its crate below to prove it in the cube.'} />`}
        ${agentGates?.length > 0 && html`<${GateStrip} gates=${agentGates} expect=${AGENT_PAPER} says=${AGENT_SAY} stages=${AGENT_STAGE} say=${agentFails ? `On paper ${agentGates.filter((g) => gateWord(g) === 'ok').length} of ${agentGates.length} pass.` : 'Every gate on paper passes. Install it from its crate in the Agents lane: that builds its kit and tries it in the antechamber.'} />`}
        ${s.row?.broken && html`<${Fail} text=${s.row.broken} />`}
        ${paperFails && html`<${Next} text=${s.row.paper.next} />`}
        ${agentFails && s.row.next && html`<${Next} text=${s.row.next} />`}`}
  </li>`;
}

// ---------------- the presets lane ----------------
function PresetCrate({ p, onChanged }) {
  const [out, setOut] = useState(null), [smoke, setSmoke] = useState(p.checked?.smoke || null), [sure, setSure] = useState(false), act = useAct();
  const running = smoke?.state === 'running';
  // the dock's own poll can bring the end of a smoke run first: the ladder from the start of it is then out of date
  useEffect(() => { const s = p.checked?.smoke || null; setSmoke(s); if (s && s.state !== 'running') setOut((o) => (o?.smoke ? null : o)); }, [JSON.stringify(p.checked?.smoke || null)]);
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(() => api.presetCheck(p.name, smoke.campaign).then((r) => { if (r.smoke?.state !== 'running') { setSmoke(r.smoke); setOut(null); onChanged?.(); } else setSmoke(r.smoke); }).catch(() => {}), 2000);
    return () => clearInterval(t);
  }, [running, smoke?.campaign]);
  const check = () => act.run(async () => { setOut(await api.checkPreset(p.name)); onChanged?.(); });
  const prove = () => act.run(async () => { const o = await api.checkPreset(p.name, true); setOut(o); if (o.smoke) setSmoke(o.smoke); play('latch'); onChanged?.(); });
  const del = () => act.run(async () => { await api.deletePreset(p.name); onChanged?.(); });
  const broken = p.state === 'broken', cfg = p.config || {};
  const gates = (out?.gates || p.checked?.gates || []).filter((g) => g.id !== 'acts');
  const acts = running ? null : smoke?.state === 'done' ? { id: 'acts', stage: 'smoke', ok: !!smoke.acted, state: smoke.acted ? 'ok' : 'fail', detail: smoke.detail || (smoke.acted ? 'it acted in the antechamber' : 'it did not act') } : (out?.gates || []).find((g) => g.id === 'acts' && g.state !== 'skip') || null;
  const all = [...gates, ...(acts ? [acts] : [])];
  const nOk = gates.filter((g) => gateWord(g) === 'ok').length;
  const stale = p.state === 'stale';
  const say = broken ? html`<span class="is-bad">${p.problem}</span>`
    : running ? html`<span class="is-live">In the antechamber now: <a class="link" href=${`#/campaign/${smoke.campaign}`}>campaign ${smoke.campaign}</a></span>`
    : smoke?.state === 'done' ? html`${smoke.acted ? 'Acted in the antechamber' : 'Did not act in the antechamber'}${smoke.actions ? `: ${plural(smoke.actions.commands, 'command')}` : ''}.${smoke.run_id ? html` <a class="link" href=${`#/run/${smoke.run_id}`}>Its attempt</a>` : smoke.passed != null ? ' It' : ''}${smoke.passed != null ? (smoke.passed ? ' cleared the room.' : ' did not clear the room; acting is what this proves.') : ''}`
    : gates.length ? `On paper ${nOk} of ${gates.length} pass${p.checked?.at ? `, checked ${ago(p.checked.at)}` : ''}.${stale ? ' It has changed since.' : ''}` : 'Not checked yet.';
  const failed = gates.some((g) => gateWord(g) === 'fail');
  return html`<article class=${cx('crate crate--preset', broken && 'is-broken', stale && 'is-changed', running && 'is-installing is-working')} data-preset=${p.name}>
    <header class="crate-head"><span class="crate-kind">Preset · ${p.source === 'file' ? 'file' : 'saved here'}</span><span class="crate-state">${running ? html`<${Lamp} state="live" pulse /> proving` : html`<${PresetMark} p=${p} />`}</span></header>
    <div class="crate-id"><div class="crate-names"><h3 class="crate-name" title=${p.name}>${p.name}</h3>
      ${!broken && html`<p class="crate-sub"><${Name} text=${subjectOf(cfg) || 'no subject named'} tail=${18} /></p><p class="crate-specs">${[...specs(cfg), cfg.tasks?.length ? `${cfg.tasks[0] === 'all' ? 'all rooms' : plural(cfg.tasks.length, 'room')} × ${cfg.repeat || 1}` : 'no rooms named'].join(' · ')}</p>`}</div></div>
    ${!broken && html`<${GateStrip} gates=${all} expect=${PRESET_GATES} working=${running ? 'acts' : null} say=${say} label=${`Gates of ${p.name}`} />`}
    ${broken && html`<p class="crate-why">${p.problem}</p>`}
    ${p.clash && html`<p class="crate-note">${p.clash}.</p>`}
    ${out && html`<${Ladder} out=${out} />`}
    ${!out && failed && p.checked?.next && html`<${Next} text=${p.checked.next} />`}
    <${Fail} text=${act.err} />
    ${sure ? html`<${Confirm} say=${html`Delete the preset <b>${p.name}</b>? ${p.source === 'file' ? 'Its file is removed from the presets folder.' : 'It is removed from the control room\'s presets.'}`} act="Delete" busy=${act.busy} onYes=${del} onNo=${() => setSure(false)} />`
      : html`<footer class="crate-acts">
        <${Btn} disabled=${act.busy || broken || running} onClick=${check} title="Run its gates on paper">Check<//>
        <${Btn} disabled=${act.busy || broken || running} onClick=${prove} title="Its gates on paper, then one attempt in the antechamber, room 00, to see its agent act">Prove it<//>
        ${!broken && html`<${Btn} href=${`#/launch?preset=${encodeURIComponent(p.name)}`} icon="arrow">Load<//>`}
        <span class="crate-tools">
          <a class="iconbtn" href=${api.presetFileUrl(p.name)} download aria-label=${`Download the preset ${p.name}`} title="Download as one file"><${Icon} name="download" size=${14} /></a>
          <button type="button" class="iconbtn" disabled=${act.busy || running} onClick=${() => setSure(true)} aria-label=${`Delete the preset ${p.name}`} title="Delete"><${Icon} name="trash" size=${14} /></button>
        </span></footer>`}
  </article>`;
}

// ---------------- lanes ----------------
const Lane = ({ id, title, n, say, children, empty, rail }) => html`<section class=${cx('lane', `lane--${id}`, rail && 'has-rail')} aria-labelledby=${`lane-${id}`}>
  <header class="lane-head"><h2 class="lane-title" id=${`lane-${id}`}>${title}</h2><span class="lane-n" aria-label=${`${n} here`}>${n}</span><p class="lane-say">${say}</p></header>
  <div class="lane-floor">${n ? children : empty}</div></section>`;

const Vacant = ({ title, children, cmd }) => html`<div class="vacant"><span class="state-slot" aria-hidden="true"></span><div><div class="state-title">${title}</div><div class="state-text">${children}</div>${cmd && html`<code class="cmd">${cmd}</code>`}</div></div>`;

// Down the rail: the crate leaves its place on the dock, travels at constant speed, one axis at a time (down, then
// across), and stops dead in its bay in the cube. The page follows it if the bay is off the screen.
function travel(ghost, from, to) {
  return new Promise((done) => {
    const dy = to.y - from.y, dx = to.x - from.x, a = Math.abs(dy), b = Math.abs(dx), speed = 1.5;    // px per ms
    const t1 = a / speed, dwell = a && b ? 90 : 0, t2 = b / speed, total = Math.min(2200, Math.max(420, t1 + dwell + t2));
    const k = total / (t1 + dwell + t2 || 1), T1 = t1 * k, D = dwell * k, T2 = t2 * k;
    let t0 = 0;
    const step = (now) => {
      if (!t0) t0 = now;
      const t = now - t0, y = t < T1 ? dy * (t / T1) : dy, x = t < T1 + D ? 0 : t < T1 + D + T2 ? dx * ((t - T1 - D) / T2) : dx;
      ghost.style.transform = `translate(${x}px, ${y}px)`;
      const r = ghost.getBoundingClientRect(), top = 70, bottom = innerHeight - 24;
      if (r.bottom > bottom) scrollBy(0, Math.min(r.bottom - bottom, 40)); else if (r.top < top) scrollBy(0, Math.max(r.top - top, -40));
      if (t < total) requestAnimationFrame(step); else done();
    };
    requestAnimationFrame(step);
  });
}

export function DockView() {
  const [data, setData] = useState(null), [error, setError] = useState(null), [arriving, setArriving] = useState(null), [fresh, setFresh] = useState(null), [agentsDir, setAgentsDir] = useState(null);
  const load = () => api.dock().then((d) => { setData(d); setError(null); return d; }, (e) => { setError(e); });
  useEffect(() => { load(); api.agents?.().then((a) => setAgentsDir(a.local_dir || null), () => {}); }, []);   // only /api/agents says where agent files land
  // keep the page honest while something is under way elsewhere (another tab, the command line)
  useEffect(() => { const t = setInterval(() => { if (!document.hidden && !arriving) load(); }, 6000); return () => clearInterval(t); }, [arriving]);
  const changed = () => { load(); loadRooms().catch(() => {}); };
  const added = (kind, name) => { load().then(() => { setFresh(`${kind}:${name}`); setTimeout(() => setFresh(null), 1600); }); };

  // a crate proved: send it down the rail into the cube
  const installed = async (id, el) => {
    if (reducedMotion() || !el) { await load(); loadRooms().catch(() => {}); play('dock'); return; }
    const r = el.getBoundingClientRect(), ghost = el.cloneNode(true);
    ghost.classList.add('crate-ghost'); ghost.removeAttribute('data-crate');
    Object.assign(ghost.style, { left: `${r.left + scrollX}px`, top: `${r.top + scrollY}px`, width: `${r.width}px`, height: `${r.height}px` });
    ghost.setAttribute('aria-hidden', 'true'); ghost.inert = true;
    document.body.appendChild(ghost);
    setArriving(id);
    await load(); loadRooms().catch(() => {});
    await new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
    const bay = document.querySelector(`[data-cube="${CSS.escape(id)}"]`);
    if (bay) {
      const b = bay.getBoundingClientRect();
      play('slide');
      await travel(ghost, { x: r.left + scrollX, y: r.top + scrollY }, { x: b.left + scrollX, y: b.top + scrollY });
      play('dock');
    }
    ghost.remove(); setArriving(null); setFresh(`cube:${id}`); setTimeout(() => setFresh(null), 900);
  };

  if (error && !data) return html`<div class="dk"><${Fault} error=${error} retry=${load} /></div>`;
  if (!data) return html`<${Loading} what="Opening the dock" />`;
  const rooms = data.rooms || [], docked = rooms.filter((r) => !r.installed || r.id === arriving && false), inCube = rooms.filter((r) => r.installed).sort((a, b) => (a.number || 0) - (b.number || 0));
  const onDock = docked.filter((r) => r.state !== 'installed'), presets = data.presets || [], agents = data.agents;
  return html`<div class="dk">
    <header class="page-head"><div><h1 class="stencil">The dock</h1>
      <p class="page-sub">Where rooms, presets and agents arrive as files. A room is checked on paper, then installed: proven in the cube and bolted onto the structure as room 101 and up. A preset is checked, then proven in the antechamber. An agent is installed by its own ladder, and then the launch bay can send it in.</p></div></header>
    <${Hatch} where=${{ rooms: data.rooms_dir, presets: data.presets_dir, agents: Array.isArray(agents) && agentsDir }} onAdded=${added} />
    <div class="lanes">
      <${Lane} id="dock" title="On the dock" n=${onDock.length} rail say="Added rooms that are not installed, broken ones too. Install proves a room in the cube."
        empty=${html`<${Vacant} title="Nothing on the dock" cmd="hypercube room new <id> --one-file">Drop a room file on the hatch, or start one from a template. The guide is <code>hypercube room guide</code>.<//>`}>
        <div class="crates">${onDock.map((r) => html`<div key=${r.id || r.name} class=${cx('crate-slot', fresh === `room:${r.id}` && 'is-fresh')}><${Crate} row=${r} kind="room" onChanged=${changed} onInstalled=${installed} /></div>`)}</div>
      <//>
      <${Lane} id="cube" title="In the cube" n=${inCube.length} say="Installed rooms: proven, sealed, and inside the cube, which grows to hold them. Editing one breaks its seal and sends it back to the dock."
        empty=${html`<${Vacant} title="No added room is installed">Install a crate from the dock. It is proven in the cube, then takes its place inside the structure as room 101 and up.<//>`}>
        <div class="crates">${inCube.map((r) => html`<div key=${r.id} class=${cx('crate-slot', fresh === `cube:${r.id}` && 'is-docked')}><${CubeCrate} row=${r} arriving=${arriving === r.id} onChanged=${changed} /></div>`)}</div>
      <//>
      <${Lane} id="presets" title="Presets" n=${presets.length} say="Preset files and the presets saved in the launch bay. Check runs the gates on paper; Prove it sends its agent into the antechamber once."
        empty=${html`<${Vacant} title="No presets yet" cmd="hypercube preset save <name> --agent-cmd '<command>' --harness <program> --model <model>">Drop a preset file on the hatch, save one from the command line, or use <i>Save as preset</i> in the launch bay.<//>`}>
        <div class="crates">${presets.map((p) => html`<div key=${p.name} class=${cx('crate-slot', fresh === `preset:${p.name}` && 'is-fresh')}><${PresetCrate} p=${p} onChanged=${changed} /></div>`)}</div>
      <//>
      ${Array.isArray(agents) && html`<${Lane} id="agents" title="Agents" n=${agents.length} say="Agent files: a harness and how it is started. Install climbs its ladder: on paper, on the host, then one attempt in the cube. An installed agent stays here, sealed, and the launch bay can send it in."
        empty=${html`<${Vacant} title="No agent files" cmd="hypercube agent install <id> --model-server <url>">Drop an agent file (<code>${'<id>.agent.yaml'}</code>) on the hatch.<//>`}>
        <div class="crates">${agents.map((a) => html`<div key=${a.id} class=${cx('crate-slot', fresh === `agent:${a.id}` && 'is-fresh')}><${AgentCrate} row=${a} onChanged=${changed} /></div>`)}</div>
      <//>`}
    </div>
  </div>`;
}
