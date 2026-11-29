// The launch bay: the whole LaunchConfig as a form, the Operator on the intercom beside it, a forecast,
// and the seal. Fields the Operator sets latch shut one by one with its reason; any latch opens by hand.
// Launching is always a held, deliberate act by the person. Machine world.
import { html, cx, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { api, FIXTURES } from '../lib/api.js';
import { rooms, campaigns, session } from '../lib/store.js';
import { Plate, Numeral, Icon, Btn, Seg, Switch, Lamp, Chip } from '../components/ui.js';
import { usd, compact } from '../lib/fmt.js';
import { claudeState } from './airlock.js';
import { play } from '../lib/sound.js';

const BLANK = () => ({ label: '', subject: { harness: '', model: '', setup: '' }, tasks: [], repeat: 1, parallel: 1, order: 'listed',
  agent: { adapter: 'command', command: '', raw_prompt: false, endpoint: null, model: null, api_key_env: 'HC_AGENT_API_KEY', max_steps: 200, kit: '', size: '', allow: '', relay: '', env: '' },
  limits: { timeout_minutes: null, max_commands: null }, resources: { cpus: null, memory: null }, keep: false, warden: { enabled: true }, notes: '',
  diagnostics: { checkpoints: false, phases: false, grader_detail: false, model_log: null }, model_server: null, model_restart: null });
// A campaign's stored terms, laid back into the form: lists become the comma lines the form edits, and whatever
// the stored campaign predates (diagnostics, the model watch) keeps the form's blank.
const fromConfig = (cfg) => { const b = BLANK(), a = cfg.agent || {}, line = (v) => (Array.isArray(v) ? v.join(', ') : v || '');
  return { ...b, label: '', subject: { harness: cfg.subject?.harness || '', model: cfg.subject?.model || '', setup: line(cfg.subject?.setup) }, tasks: cfg.tasks || [], repeat: cfg.repeat || 1, parallel: cfg.parallel || 1, order: cfg.order || 'listed',
    agent: { ...b.agent, ...a, kit: a.kit || '', size: a.size || '', allow: line(a.allow), relay: line(a.relay), env: line(a.env) }, limits: { ...b.limits, ...(cfg.limits || {}) }, resources: { ...b.resources, ...(cfg.resources || {}) },
    keep: !!cfg.keep, warden: { enabled: cfg.warden?.enabled !== false }, notes: '', diagnostics: { ...b.diagnostics, ...(cfg.diagnostics || {}) }, model_server: cfg.model_server || null, model_restart: cfg.model_restart || null }; };
const getPath = (o, p) => p.split('.').reduce((a, k) => a?.[k], o);
const setPath = (o, p, v) => { const c = structuredClone(o), ks = p.split('.'); let a = c; ks.slice(0, -1).forEach((k) => { a = a[k]; }); a[ks[ks.length - 1]] = v; return c; };
const CATS = ['build', 'ops', 'debug', 'data', 'forensics', 'algorithm'];

function Field({ path, label, hint, latches, unlatch, problems, wide, children }) {
  const l = latches[path], bad = problems[path];
  return html`<div class=${cx('field', wide && 'field--wide', l && 'is-latched', l?.fresh && 'is-fresh', bad && 'is-bad')} data-path=${path}>
    <div class="field-head"><label class="label" for=${`f-${path}`}>${label}</label>${hint && html`<span class="field-hint">${hint}</span>`}
      ${l && html`<button type="button" class="latch" onClick=${() => unlatch(path)} title="Set by the Operator. Unlatch to edit by hand." aria-label=${`Unlatch ${label}`}><span class="latch-bolt"></span><${Icon} name="lock" size=${12} /></button>`}</div>
    <div class="field-body" inert=${l ? true : undefined} onClick=${l ? () => unlatch(path) : undefined}>${children}</div>
    ${l && html`<p class="field-reason"><span>Operator</span> ${l.reason || 'set by the Operator'}</p>`}
    ${bad && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${bad}</p>`}
  </div>`;
}
const Num = ({ id, value, onChange, min, max, placeholder }) => html`<input class="input input--num" id=${id} type="number" inputmode="numeric" min=${min} max=${max} placeholder=${placeholder} value=${value ?? ''} onInput=${(e) => onChange(e.target.value === '' ? null : Number(e.target.value))} />`;

// Hold to seal: four bolts drive home while the control is held; letting go early withdraws them.
function Seal({ ready, onSeal, state }) {
  const [held, setHeld] = useState(false), t = useRef(0);
  const start = (e) => { if (!ready || state !== 'open' || held) return; e.preventDefault?.(); setHeld(true); play('slide'); t.current = setTimeout(() => { setHeld(false); play('seal'); onSeal(); }, 1500); };
  const stop = () => { clearTimeout(t.current); setHeld(false); };
  useEffect(() => stop, []);
  return html`<button type="button" class=${cx('seal', held && 'is-held', `is-${state}`, !ready && 'is-blocked')} aria-disabled=${String(!ready)} aria-describedby="seal-help"
      onPointerDown=${start} onPointerUp=${stop} onPointerLeave=${stop} onPointerCancel=${stop} onContextMenu=${(e) => e.preventDefault()}
      onKeyDown=${(e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) start(e); }} onKeyUp=${stop} onBlur=${stop}>
    <span class="seal-bolts" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
    <span class="seal-word">${state === 'sealing' ? 'Sealing' : state === 'sealed' ? 'Sealed' : held ? 'Keep holding' : 'Hold to seal'}</span>
    <span class="seal-sub" id="seal-help">${state === 'sealed' ? 'the campaign is queued' : ready ? 'press and hold, or hold Space' : 'the form is not ready'}</span>
  </button>`;
}

function Intercom({ form, onPatch, demo }) {
  const [msgs, setMsgs] = useState([]), [busy, setBusy] = useState(false), [text, setText] = useState('');
  const sid = useMemo(() => `bay-${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36)}`, []);
  const formRef = useRef(form); formRef.current = form;
  const end = useRef(), ctl = useRef();
  const claude = session.value?.claude, cl = claudeState(claude), can = cl.tone !== 'bad';
  const send = (t) => {
    t = (t ?? text).trim(); if (!t || busy) return;
    setText(''); setBusy(true);
    setMsgs((m) => [...m, { who: 'you', text: t }, { who: 'operator', text: '', tools: [], open: true }]);
    const edit = (fn) => setMsgs((m) => { const c = m.slice(), i = c.length - 1, last = { ...c[i] }; fn(last, c); c[i] = last; return c; });
    ctl.current = api.operator(sid, t, formRef.current, (e) => {
      if (e.type === 'text') edit((l, c) => { if (!l.open) c.push({ who: 'operator', text: e.delta, tools: [], open: true }); else l.text += e.delta; });
      else if (e.type === 'text_end') edit((l) => { l.open = false; });
      else if (e.type === 'tool') edit((l) => { l.tools = [...(l.tools || []), e.name]; });
      else if (e.type === 'patch') { onPatch(e); edit((l) => { l.patched = Object.keys(e.fields).length; }); }
      else if (e.type === 'saved') edit((l) => { l.saved = e.preset; });
      else if (e.type === 'error') setMsgs((m) => [...m, { who: 'fault', text: e.message }]);
      else if (e.type === 'done') { setBusy(false); edit((l) => { l.open = false; }); if (cl.tone === 'wait') api.session().then((v) => { session.value = v; }).catch(() => {}); }
    });
  };
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }); }, [msgs]);
  useEffect(() => { let t; if (demo) api.operatorScript?.().then((s) => { t = setTimeout(() => send(s.opening), 700); }); return () => { clearTimeout(t); ctl.current?.close(); api.operatorEnd?.(sid); }; }, []);
  return html`<aside class="intercom" aria-label="Operator intercom">
    <header class="intercom-head"><${Lamp} state=${!can ? 'fail' : busy ? 'live' : cl.lamp} pulse=${busy} /><span class="label">Operator</span><span class="intercom-state">${!can ? 'no Claude link' : busy ? 'speaking' : cl.tone === 'wait' ? 'will try' : 'on the line'}</span></header>
    <div class="intercom-log" role="log" aria-live="polite">
      ${!can && html`<p class="intercom-hint intercom-hint--bad"><b>The Operator is off the line.</b> ${claude?.detail || 'Claude is not linked on this machine.'} The form works by hand without it, and so does the seal.</p>`}
      ${can && cl.tone === 'wait' && !msgs.length && html`<p class="intercom-hint intercom-hint--wait">${claude?.detail}</p>`}
      ${can && !msgs.length && html`<p class="intercom-hint">Say what you want to test. The Operator fills the form and tells you why. It cannot launch anything: the seal is yours.</p>
        <div class="intercom-ideas">${['prove the rooms: the reference solution, every room once', 'the algorithm rooms, three attempts each', 'which rooms fail most often? set up a rerun'].map((s) => html`<button type="button" onClick=${() => send(s)}>${s}</button>`)}</div>`}
      ${msgs.map((m) => m.text || m.tools?.length || m.patched ? html`<div class=${cx('msg', `msg--${m.who}`)}>
        ${m.tools?.length ? html`<p class="msg-tools">${m.tools.map((t) => html`<span>${t}</span>`)}</p>` : ''}
        ${m.text && html`<p>${m.text}${m.open && html`<i class="caret"></i>`}</p>`}
        ${m.patched && html`<p class="msg-patch"><${Icon} name="lock" size=${12} /> ${m.patched} fields latched</p>`}${m.saved && html`<p class="msg-patch">saved as ${m.saved}</p>`}</div>` : null)}
      <span ref=${end}></span></div>
    <form class="intercom-input" onSubmit=${(e) => { e.preventDefault(); send(); }}>
      <label class="sr" for="intercom-text">Message the Operator</label>
      <input id="intercom-text" class="input" autocomplete="off" placeholder=${can ? 'talk to the Operator' : 'Claude is not linked on this machine'} disabled=${!can} value=${text} onInput=${(e) => setText(e.target.value)} />
      <button type="submit" class="iconbtn" aria-label="Send" disabled=${busy || !can}><${Icon} name="send" /></button></form>
  </aside>`;
}

export function LaunchView({ query }) {
  const list = rooms.value;
  const [form, setForm] = useState(() => { const f = BLANK(); if (query.room) f.tasks = [query.room]; return f; });
  const [latches, setLatches] = useState({}), [problems, setProblems] = useState({}), [forecast, setForecast] = useState(null), [state, setState] = useState('open'), [queued, setQueued] = useState(null), [presets, setPresets] = useState({ saved: [], archive: [] });
  const [dirty, setDirty] = useState(false), [sealError, setSealError] = useState(null), [read, setRead] = useState({});
  const set = (p, v) => { setDirty(true); setForm((f) => setPath(f, p, v)); };
  const unlatch = (p) => { setLatches((l) => { const c = { ...l }; delete c[p]; return c; }); play('latch'); };
  useEffect(() => { api.presets().then((p) => setPresets(Array.isArray(p) ? { saved: p, archive: [] } : p)).catch(() => {}); }, []);
  // #/launch?clone=<campaign>: the same terms again, ready for the one thing that changes. The note is left blank
  // on purpose: it says what is different this time, and the old one is shown beside it.
  const [cloned, setCloned] = useState(null);
  useEffect(() => { if (!query.clone) return; api.campaign(query.clone).then((c) => { setForm(fromConfig(c.config || {})); setCloned({ id: c.id, label: c.label, notes: c.config?.notes || '' }); setDirty(true); }).catch((e) => setCloned({ id: query.clone, error: String(e.message || e) })); }, [query.clone]);
  // the Operator's patch: fields change by themselves, one at a time, each latching with its reason
  const onPatch = (e) => {
    Object.entries(e.fields).forEach(([p, v], i) => setTimeout(() => {
      setForm((f) => setPath(f, p, v)); setLatches((l) => ({ ...l, [p]: { reason: e.reasons?.[p], fresh: true } })); play('latch');
      setTimeout(() => setLatches((l) => (l[p] ? { ...l, [p]: { ...l[p], fresh: false } } : l)), 900);
    }, i * 380));
    setDirty(true); setProblems(e.problems || {}); if (e.forecast) setForecast(e.forecast);
  };
  const all = form.tasks[0] === 'all', chosen = all ? list.map((r) => r.id) : form.tasks;
  useEffect(() => { const t = setTimeout(() => { api.forecast({ tasks: chosen, label: form.label, repeat: form.repeat }).then(setForecast).catch(() => {}); api.validate?.(form).then((v) => { setProblems(v.fields || {}); setRead(v.read || {}); }).catch(() => {}); }, 250); return () => clearTimeout(t); }, [JSON.stringify(form)]);
  const toggle = (id) => set('tasks', chosen.includes(id) ? chosen.filter((x) => x !== id) : list.map((r) => r.id).filter((x) => x === id || chosen.includes(x)));
  const sj = form.subject || {}, named = form.label || ((sj.harness || read.harness) && (sj.model || read.model));
  const ready = !Object.keys(problems).length && named && chosen.length;
  const seal = async () => { setState('sealing'); setSealError(null); try { const c = await api.launch(form); setQueued(c); setState('sealed'); setTimeout(() => setState('open'), 2500); } catch (e) { setState('open'); setDirty(true); if (e.fields) setProblems(e.fields); setSealError(e.fields ? 'The server refused this form. The fields at fault are marked.' : `The campaign did not start: ${e.message || e}`); } };
  const shownProblems = dirty ? Object.entries(problems) : [];
  const goField = (p) => { const el = document.getElementById(`f-${p}`) || document.querySelector(`[data-path="${p}"]`); el?.scrollIntoView({ block: 'center', behavior: 'smooth' }); el?.focus?.({ preventScroll: true }); };
  const ahead = campaigns.value.filter((c) => c.status === 'running' || c.status === 'queued').length;
  const F = { latches, unlatch, problems: dirty ? problems : {} }, ad = form.agent.adapter, dg = form.diagnostics || {}, attempts = chosen.length * form.repeat;
  const pickPreset = (name) => { const p = name.startsWith('archive:') ? (presets.archive || []).find((x) => x.label === name.slice(8)) : presets.saved.find((x) => x.name === name); if (!p) return; setDirty(true); setForm((f) => ({ ...f, label: f.label || p.label, agent: { ...f.agent, ...p.agent } })); };

  return html`<div class="launch">
    <header class="page-head"><div><h1 class="stencil">Launch bay</h1><p class="page-sub">One campaign: a subject, the rooms it enters, and the terms. Nothing starts until you seal it. <a class="link" href="#/guide">How to run series that can be compared</a></p></div></header>
    ${cloned && (cloned.error ? html`<p class="clone-note is-bad" role="alert"><${Icon} name="warn" size=${14} /> That campaign could not be read (${cloned.error}). The form is blank.</p>`
      : html`<p class="clone-note" role="status"><b>The terms of <a class="link" href=${`#/campaign/${cloned.id}`}>${cloned.label}</a>, laid in again.</b> Change the one thing that differs and say what it is in the note. ${cloned.notes ? html`Its note was: <q>${cloned.notes}</q>` : 'It had no note.'}</p>`)}
    <div class="launch-grid">
    <form class="launch-form" onSubmit=${(e) => e.preventDefault()}>
      <${Plate} title="Subject" meta="who goes in">
        <div class="fields">
          <div class="field field--wide subject3"><div class="subject3-row">
            <${Field} path="subject.harness" label="Harness" hint=${!sj.harness && read.harness ? 'read from the command' : 'the program'} ...${F}><input class="input input--code" id="f-subject.harness" placeholder=${read.harness || 'pi'} value=${sj.harness || ''} onInput=${(e) => set('subject.harness', e.target.value)} /><//>
            <${Field} path="subject.model" label="Model" hint=${!sj.model && read.model ? 'read from the command' : 'what is tested'} ...${F}><input class="input input--code" id="f-subject.model" placeholder=${read.model || 'haiku'} value=${sj.model || ''} onInput=${(e) => set('subject.model', e.target.value)} /><//>
            <${Field} path="subject.setup" label="Setup" hint="optional" ...${F}><input class="input input--code" id="f-subject.setup" placeholder=${(read.setup || []).join(', ') || 'what is different this time'} value=${Array.isArray(sj.setup) ? sj.setup.join(', ') : sj.setup || ''} onInput=${(e) => set('subject.setup', e.target.value)} /><//></div>
            <p class="subject3-say">${named ? html`Filed as <b>${[sj.harness || read.harness, sj.model || read.model, (Array.isArray(sj.setup) ? sj.setup.join(', ') : sj.setup) || (read.setup || []).join(', ')].filter(Boolean).join(' / ') || form.label}</b>. The series numbers itself, so no counter or date belongs here.` : 'Harness and model are read from the command when it names them. Type them when it does not.'}</p></div>
          <${Field} path="label" label="Nickname" hint="optional" ...${F}><input class="input" id="f-label" placeholder="made from the three parts" value=${form.label} onInput=${(e) => set('label', e.target.value)} /><//>
          <div class="field"><div class="field-head"><label class="label" for="f-preset">Start from a saved subject</label></div><label class="select select--block"><select id="f-preset" onChange=${(e) => pickPreset(e.target.value)}><option value="">choose…</option>${presets.saved.length ? html`<optgroup label="Saved by hand">${presets.saved.map((p) => html`<option value=${p.name}>${p.name}</option>`)}</optgroup>` : ''}${presets.archive?.length ? html`<optgroup label="Seen in the archive">${presets.archive.map((p) => html`<option value=${`archive:${p.label}`}>${p.label} · ${p.agent.adapter}</option>`)}</optgroup>` : ''}</select></label></div>
          <${Field} path="agent.adapter" label="Adapter" wide ...${F}><${Seg} label="Adapter" value=${ad} onChange=${(v) => set('agent.adapter', v)} options=${[{ value: 'console', label: 'in-room (console)', title: 'The harness runs inside the room on a recorded terminal' }, { value: 'command', label: 'hatch (any CLI)', title: 'The harness runs outside and reaches in through the hatch' }, { value: 'openai-tools', label: 'openai-tools' }, { value: 'reference', label: 'reference' }, { value: 'noop', label: 'noop' }]} /><//>
          ${ad === 'command' && html`
            <${Field} path="agent.command" label="Command template" hint="{prompt_file} {prompt} {workdir} {bin}" wide ...${F}><textarea class="input input--code" id="f-agent.command" rows="2" spellcheck=${false} placeholder=${'claude -p "$(cat {prompt_file})" --allowedTools Bash'} value=${form.agent.command || ''} onInput=${(e) => set('agent.command', e.target.value)}></textarea><//>
            <${Field} path="agent.raw_prompt" label="Raw prompt" hint="skip the sandbox preamble" ...${F}><${Switch} id="f-agent.raw_prompt" label="Raw prompt" on=${form.agent.raw_prompt} onChange=${(v) => set('agent.raw_prompt', v)} /><//>`}
          ${ad === 'console' && html`
            <${Field} path="agent.command" label="Command in the room" hint="{prompt_file} {prompt}" wide ...${F}><textarea class="input input--code" id="f-agent.command" rows="2" spellcheck=${false} placeholder="locallad-room {prompt_file}" value=${form.agent.command || ''} onInput=${(e) => set('agent.command', e.target.value)}></textarea><//>
            <${Field} path="agent.kit" label="Kit" hint="from hypercube kit --name" ...${F}><input class="input input--code" id="f-agent.kit" placeholder="none: the room's own tools" value=${form.agent.kit || ''} onInput=${(e) => set('agent.kit', e.target.value)} /><//>
            <${Field} path="agent.size" label="Terminal" hint="columns x rows" ...${F}><input class="input input--code" id="f-agent.size" placeholder="120x36" value=${form.agent.size || ''} onInput=${(e) => set('agent.size', e.target.value)} /><//>
            <${Field} path="agent.relay" label="Relay to a model on this machine" hint="a port, or PORT=HOST:PORT" ...${F}><input class="input input--code" id="f-agent.relay" placeholder="8091" value=${form.agent.relay || ''} onInput=${(e) => set('agent.relay', e.target.value)} /><//>
            <${Field} path="agent.allow" label="Hosts the agent may reach" hint="public names only, comma separated" ...${F}><input class="input input--code" id="f-agent.allow" placeholder="api.anthropic.com" value=${form.agent.allow || ''} onInput=${(e) => set('agent.allow', e.target.value)} /><//>
            <${Field} path="agent.env" label="Variables passed in" hint="names, never values" wide ...${F}><input class="input input--code" id="f-agent.env" placeholder="ANTHROPIC_API_KEY" value=${form.agent.env || ''} onInput=${(e) => set('agent.env', e.target.value)} /><//>
            <p class="field-note field--wide">The harness runs inside the room and is watched from the wall. A model on this machine is reached through a relay; a model on a LAN or tailnet address is too, since the allow list refuses any name that resolves to a private address.</p>`}
          ${ad === 'openai-tools' && html`
            <${Field} path="agent.endpoint" label="Endpoint" ...${F}><input class="input input--code" id="f-agent.endpoint" placeholder="http://localhost:1234/v1" value=${form.agent.endpoint || ''} onInput=${(e) => set('agent.endpoint', e.target.value || null)} /><//>
            <${Field} path="agent.model" label="Model" ...${F}><input class="input input--code" id="f-agent.model" value=${form.agent.model || ''} onInput=${(e) => set('agent.model', e.target.value || null)} /><//>
            <${Field} path="agent.api_key_env" label="API key variable" hint="the name, never the key" ...${F}><input class="input input--code" id="f-agent.api_key_env" value=${form.agent.api_key_env || ''} onInput=${(e) => set('agent.api_key_env', e.target.value)} /><//>
            <${Field} path="agent.max_steps" label="Max steps" ...${F}><${Num} id="f-agent.max_steps" value=${form.agent.max_steps} min=${1} onChange=${(v) => set('agent.max_steps', v)} /><//>`}
          ${(ad === 'reference' || ad === 'noop') && html`<p class="field-note field--wide">${ad === 'reference' ? 'The reference solution: each room solved by its own solve.sh. It should clear every room; use it to prove the rooms.' : 'The do-nothing agent. It should fail every room; use it to prove the traps.'}</p>`}
        </div>
      <//>
      <${Plate} title="Rooms" meta=${`${chosen.length} of ${list.length} chosen`} actions=${html`<span class="chips"><${Chip} on=${all || chosen.length === list.length} onClick=${() => set('tasks', ['all'])}>all<//><${Chip} onClick=${() => set('tasks', [])}>none<//>${CATS.map((c) => html`<${Chip} onClick=${() => set('tasks', list.filter((r) => r.category === c || chosen.includes(r.id)).map((r) => r.id))}>+ ${c}<//>`)}</span>`}>
        <${Field} path="tasks" label="Rooms the subject enters" ...${F}>
          <div class="roompick" id="f-tasks" role="group" aria-label="Rooms">${list.map((r) => html`<button type="button" key=${r.id} class=${cx('roompick-room', chosen.includes(r.id) && 'is-on')} aria-pressed=${String(chosen.includes(r.id))} onClick=${() => toggle(r.id)} title=${r.summary}>
            <${Numeral} n=${r.designation} /><span class="roompick-title" title=${r.title}>${r.title}</span><span class="roompick-sub">${r.category} · ${r.limits.timeout_minutes} min</span></button>`)}</div><//>
      <//>
      <${Plate} title="Terms" meta="blank keeps each room's own limit">
        <div class="fields fields--terms">
          <${Field} path="repeat" label="Attempts per room" ...${F}><${Num} id="f-repeat" value=${form.repeat} min=${1} max=${20} onChange=${(v) => set('repeat', Math.max(1, v || 1))} /><//>
          <${Field} path="parallel" label="Rooms at once" hint="gauges are cleanest at 1" ...${F}><${Seg} label="Parallel" value=${form.parallel} onChange=${(v) => set('parallel', v)} options=${[1, 2, 3, 4]} /><//>
          <${Field} path="order" label="Order" ...${F}><${Seg} label="Order" value=${form.order} onChange=${(v) => set('order', v)} options=${['listed', 'shuffled']} /><//>
          <${Field} path="limits.timeout_minutes" label="Clock" hint="minutes" ...${F}><${Num} id="f-limits.timeout_minutes" value=${form.limits.timeout_minutes} min=${1} placeholder="room's own" onChange=${(v) => set('limits.timeout_minutes', v)} /><//>
          <${Field} path="limits.max_commands" label="Command budget" ...${F}><${Num} id="f-limits.max_commands" value=${form.limits.max_commands} min=${1} placeholder="room's own" onChange=${(v) => set('limits.max_commands', v)} /><//>
          <${Field} path="resources.cpus" label="CPUs" ...${F}><${Num} id="f-resources.cpus" value=${form.resources.cpus} min=${1} max=${16} placeholder="room's own" onChange=${(v) => set('resources.cpus', v)} /><//>
          <${Field} path="resources.memory" label="Memory" hint="2g, 512m" ...${F}><input class="input input--num" id="f-resources.memory" placeholder="room's own" value=${form.resources.memory || ''} onInput=${(e) => set('resources.memory', e.target.value || null)} /><//>
          <${Field} path="warden.enabled" label="Warden" hint="judge and report at the end" ...${F}><${Switch} id="f-warden.enabled" label="Warden" on=${form.warden.enabled} onChange=${(v) => set('warden.enabled', v)} /><//>
          <${Field} path="keep" label="Keep containers" hint="leave them up to inspect" ...${F}><${Switch} id="f-keep" label="Keep containers" on=${form.keep} onChange=${(v) => set('keep', v)} /><//>
          <${Field} path="notes" label="Notes" wide ...${F}><textarea class="input" id="f-notes" rows="2" placeholder="why this campaign exists" value=${form.notes} onInput=${(e) => set('notes', e.target.value)}></textarea><//>
        </div>
      <//>
      ${(ad === 'console' || ad === 'command' || ad === 'openai-tools') && html`<${Plate} title="Diagnostics and model watch" meta="off unless asked for: each one costs time or disk" actions=${html`<span class="chips"><${Chip} on=${dg.checkpoints && dg.phases && dg.grader_detail} onClick=${() => { const on = !(dg.checkpoints && dg.phases && dg.grader_detail); set('diagnostics', { ...dg, checkpoints: on, phases: on, grader_detail: on }); }} title="The same as --diagnose">all three<//></span>`}>
        <div class="fields fields--terms">
          <${Field} path="diagnostics.checkpoints" label="Checkpoints" hint="the files after every command" ...${F}><${Switch} id="f-diagnostics.checkpoints" label="Checkpoints" on=${dg.checkpoints} onChange=${(v) => set('diagnostics.checkpoints', v)} /><//>
          <${Field} path="diagnostics.grader_detail" label="Grader detail" hint="expected, actual, last touch" ...${F}><${Switch} id="f-diagnostics.grader_detail" label="Grader detail" on=${dg.grader_detail} onChange=${(v) => set('diagnostics.grader_detail', v)} /><//>
          <${Field} path="diagnostics.phases" label="Phases" hint="the harness's own stages" ...${F}><${Switch} id="f-diagnostics.phases" label="Phases" on=${dg.phases} onChange=${(v) => set('diagnostics.phases', v)} /><//>
          <${Field} path="diagnostics.model_log" label="Model log" hint="record every call to this server" wide ...${F}><input class="input input--code" id="f-diagnostics.model_log" placeholder="http://127.0.0.1:8091" value=${dg.model_log || ''} onInput=${(e) => set('diagnostics.model_log', e.target.value || null)} /><//>
          <${Field} path="model_server" label="Model server to watch" hint="blank reads it from the terms above; off stops the watch" wide ...${F}><input class="input input--code" id="f-model_server" placeholder="http://127.0.0.1:8091" value=${form.model_server || ''} onInput=${(e) => set('model_server', e.target.value || null)} /><//>
          <${Field} path="model_restart" label="Restart command" hint="run on this machine if the watched server stops answering" wide ...${F}><input class="input input--code" id="f-model_restart" placeholder="node ~/tools/llamactl.mjs restart <profile>" value=${form.model_restart || ''} onInput=${(e) => set('model_restart', e.target.value || null)} /><//>
          <p class="field-note field--wide">If the watched server stops answering, the attempts under way are voided, not failed, and the campaign holds until it answers again.</p>
        </div>
      <//>`}
    </form>
    <div class="launch-side">
      <${Intercom} form=${form} onPatch=${onPatch} demo=${FIXTURES && query.demo === 'operator'} />
      <section class="sealbay" aria-label="Forecast and seal">
        <div class="forecast"><span class="label">Forecast</span>
          <div class="forecast-nums"><div><b>${attempts}</b><span>attempt${attempts === 1 ? '' : 's'}</span></div><div><b>${forecast && attempts && forecast.minutes != null ? `${forecast.basis === 'limits' ? '≤' : '~'}${Math.round(forecast.minutes)}` : '–'}</b><span>minutes</span></div><div><b>${forecast && attempts && forecast.cost_usd ? `~${usd(forecast.cost_usd)}` : '–'}</b><span>cost</span></div><div><b>${forecast && attempts && forecast.tokens ? compact(forecast.tokens) : '–'}</b><span>tokens</span></div></div>
          <p class="forecast-basis">${!attempts ? 'Choose rooms to see a forecast.' : forecast?.basis === 'label' ? "From this subject's own record in these rooms." : forecast?.basis === 'all' ? 'From every subject that has entered these rooms; this one has no record yet.' : "No record yet: this is the rooms' full time limits."}${ahead ? ` ${ahead} campaign${ahead > 1 ? 's' : ''} ahead in the queue.` : ''}</p></div>
        ${shownProblems.length ? html`<ul class="seal-problems" aria-label="What stops the seal">${shownProblems.map(([p, why]) => html`<li><button type="button" onClick=${() => goField(p)}><${Icon} name="warn" size=${12} /><b>${p}</b> ${why}</button></li>`)}</ul>` : ''}
        ${sealError && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${sealError}</p>`}
        ${queued ? html`<div class="sealed-note" role="status"><b>Queued.</b> ${queued.label}: ${(queued.progress?.total ?? attempts) === 1 ? '1 attempt' : `${queued.progress?.total ?? attempts} attempts`}. <a class="link" href=${`#/campaign/${queued.id}`}>Watch the campaign</a></div>` : ''}
        <${Seal} ready=${!!ready} state=${state} onSeal=${seal} />
      </section>
    </div>
    </div>
  </div>`;
}
