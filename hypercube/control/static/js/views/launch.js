// The launch bay. Top to bottom it is the order a launch is thought of in: start from a preset or a past launch
// (or a blank form), then who goes in, how it reaches its model, which rooms, on what terms, and what is different
// this time. The manifest and the seal stay in view the whole way: beside the form on a wide screen, docked to the
// bottom edge on a narrow one. The Operator on the intercom can fill the form; fields it sets latch shut one by
// one with its reason, and any latch opens by hand. Launching is always a held, deliberate act by the person.
import { html, cx, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { api, FIXTURES } from '../lib/api.js';
import { rooms, campaigns, session } from '../lib/store.js';
import { Plate, Numeral, Icon, Btn, Seg, Switch, Lamp, Chip, Name } from '../components/ui.js';
import { Loadouts, MODE, PRESET_NAME, specs } from '../components/loadouts.js';
import { RoomMark, installed } from '../components/marks.js';
import { usd, compact, ago, plural } from '../lib/fmt.js';
import { claudeState } from './airlock.js';
import { play } from '../lib/sound.js';

// In-room is where a new launch starts: the harness inside the room, on a recorded terminal.
const BLANK = () => ({ label: '', subject: { harness: '', model: '', setup: '' }, tasks: [], repeat: 1, parallel: 1, order: 'listed',
  agent: { adapter: 'console', command: '', raw_prompt: false, endpoint: null, model: null, api_key_env: 'HC_AGENT_API_KEY', max_steps: 200, kit: '', size: '', allow: '', relay: '', env: '' },
  limits: { timeout_minutes: null, max_commands: null }, resources: { cpus: null, memory: null }, keep: false, warden: { enabled: true }, reader: { enabled: false }, notes: '',
  diagnostics: { checkpoints: false, phases: false, grader_detail: false, audit_scripts: false, model_log: null }, model_server: null, model_restart: null });
// A launch laid back into the form, from a campaign's stored terms or from a preset: lists become the comma lines
// the form edits, and whatever the stored one predates (diagnostics, the model watch) keeps the form's blank.
// The note is always left blank: it says what is different this time. A campaign's label was made from its
// subject where it had one, so only a bare nickname is carried over; a preset keeps the label it was saved with.
// An installed agent is held by reference: the form's agent keeps `ref` and `args` beside the blank console fields, and
// `payload` sends {ref, args} alone. A preset keeps it that way. A campaign's stored terms hold what the reference
// stood for (kit, command, and the ref) but not the arguments, so the command it went in as is kept as `was`, to show.
const refAgent = (a, blank) => ({ ...blank, adapter: 'console', ref: a.ref, args: a.args && typeof a.args === 'object' ? { ...a.args } : {}, ...(a.command && !a.args ? { was: String(a.command) } : {}) });
const isRef = (f) => f.agent?.adapter === 'console' && typeof f.agent.ref === 'string' && !!f.agent.ref;
// what is sent to the server: a launch, a check of the form, a preset, the Operator's view of the form
const payload = (f) => { const { ref, args, was, ...rest } = f.agent || {}; return { ...f, agent: isRef(f) ? { ref, args: args || {} } : rest }; };
const toForm = (cfg = {}, keepLabel = false) => { const b = BLANK(), a = cfg.agent || {}, line = (v) => (Array.isArray(v) ? v.join(', ') : v || '');
  return { ...b, label: keepLabel || !cfg.subject ? cfg.label || '' : '', subject: { harness: cfg.subject?.harness || '', model: cfg.subject?.model || '', setup: line(cfg.subject?.setup) }, tasks: cfg.tasks || [], repeat: cfg.repeat || 1, parallel: cfg.parallel || 1, order: cfg.order || 'listed',
    agent: typeof a.ref === 'string' && a.ref ? refAgent(a, b.agent) : { ...b.agent, ...a, kit: a.kit || '', size: a.size || '', allow: line(a.allow), relay: line(a.relay), env: line(a.env) }, limits: { ...b.limits, ...(cfg.limits || {}) }, resources: { ...b.resources, ...(cfg.resources || {}) },
    keep: !!cfg.keep, warden: { enabled: cfg.warden?.enabled !== false }, reader: { enabled: !!cfg.reader?.enabled }, notes: '', diagnostics: { ...b.diagnostics, ...(cfg.diagnostics || {}) }, model_server: cfg.model_server || null, model_restart: cfg.model_restart || null }; };
// a preset saved before presets held the whole launch (or by the Operator) is a label and an agent
const presetForm = (p) => toForm(p.config || { label: p.label, agent: p.agent }, true);
const sig = (f) => JSON.stringify({ ...f, notes: '' });
const getPath = (o, p) => p.split('.').reduce((a, k) => a?.[k], o);
const setPath = (o, p, v) => { const c = structuredClone(o), ks = p.split('.'); let a = c; ks.slice(0, -1).forEach((k) => { a = a[k]; }); a[ks[ks.length - 1]] = v; return c; };
const CATS = ['build', 'ops', 'debug', 'data', 'forensics', 'algorithm', 'puzzle'];
const uniq = (xs) => [...new Set(xs.filter(Boolean))];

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
function Seal({ ready, onSeal, state, compact, id = 'seal-help' }) {
  const [held, setHeld] = useState(false), t = useRef(0);
  const start = (e) => { if (!ready || state !== 'open' || held) return; e.preventDefault?.(); setHeld(true); play('slide'); t.current = setTimeout(() => { setHeld(false); play('seal'); onSeal(); }, 1500); };
  const stop = () => { clearTimeout(t.current); setHeld(false); };
  useEffect(() => stop, []);
  return html`<button type="button" class=${cx('seal', compact && 'seal--compact', held && 'is-held', `is-${state}`, !ready && 'is-blocked')} aria-disabled=${String(!ready)} aria-describedby=${id}
      onPointerDown=${start} onPointerUp=${stop} onPointerLeave=${stop} onPointerCancel=${stop} onContextMenu=${(e) => e.preventDefault()}
      onKeyDown=${(e) => { if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) start(e); }} onKeyUp=${stop} onBlur=${stop}>
    <span class="seal-bolts" aria-hidden="true"><i></i><i></i><i></i><i></i></span>
    <span class="seal-word">${state === 'sealing' ? 'Sealing' : state === 'sealed' ? 'Sealed' : held ? 'Keep holding' : 'Hold to seal'}</span>
    <span class="seal-sub" id=${id}>${state === 'sealed' ? 'the campaign is queued' : ready ? (compact ? 'press and hold' : 'press and hold, or hold Space') : 'the form is not ready'}</span>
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

// A part of the form that is folded away until it matters. It opens by hand, and by itself when it holds a value,
// a latch or a problem, so nothing that decides the launch is ever out of sight.
function Fold({ title, say, has, force, children }) {
  const [open, setOpen] = useState(null), on = force || (open ?? has);
  return html`<div class=${cx('fold field--wide', on && 'is-open')}>
    <button type="button" class="fold-head" aria-expanded=${String(!!on)} onClick=${() => setOpen(!on)}><${Icon} name="down" size=${12} /><span class="label">${title}</span><span class="fold-say">${say}</span></button>
    ${on && html`<div class="fold-body">${children}</div>`}</div>`;
}
const Step = ({ n, children }) => html`<span class="step"><i>${n}</i>${children}</span>`;

// Save the form as a preset: over the one it was loaded from, or under a new name.
function SavePreset({ origin, changed, names, onSave }) {
  const [open, setOpen] = useState(false), [name, setName] = useState(''), [busy, setBusy] = useState(false), [err, setErr] = useState(null), [done, setDone] = useState(null);
  const n = name.trim(), bad = n && !PRESET_NAME.test(n), over = names.includes(n);
  const save = (as) => { setBusy(true); setErr(null); onSave(as).then(() => { setOpen(false); setName(''); setDone(as); setTimeout(() => setDone(null), 4000); }, (e) => setErr(String(e.message || e))).finally(() => setBusy(false)); };
  const mine = origin?.kind === 'preset' && !origin.builtin ? origin.name : null;
  return html`<div class="savepreset">
    ${!open ? html`<div class="savepreset-row">
        ${mine && html`<${Btn} icon="save" disabled=${busy || !changed} onClick=${() => save(mine)} title=${changed ? `Save the form over the preset ${mine}` : 'The form is the preset as saved'}>Update preset<//>`}
        <${Btn} icon="plus" onClick=${() => { setOpen(true); setDone(null); }}>${mine ? 'Save as new' : 'Save as preset'}<//></div>`
      : html`<form class="savepreset-form" onSubmit=${(e) => { e.preventDefault(); if (n && !bad) save(n); }}>
        <label class="label" for="preset-name">Name this preset</label>
        <div class="savepreset-in"><input class="input" id="preset-name" maxlength="64" autocomplete="off" placeholder="in-room locallad, all rooms" value=${name} onInput=${(e) => setName(e.target.value)} ref=${(el) => el && !el.dataset.f && (el.dataset.f = 1, el.focus())} />
          <${Btn} kind="lamp" type="submit" disabled=${busy || !n || bad}>${over ? 'Replace' : 'Save'}<//><button type="button" class="iconbtn" aria-label="Cancel" onClick=${() => setOpen(false)}><${Icon} name="x" /></button></div>
        ${bad ? html`<p class="field-problem" role="alert">Letters, digits, spaces and . , - _ + ( ), starting with a letter or digit; up to 64.</p>` : over ? html`<p class="savepreset-say">A preset has this name. Saving replaces it.</p>` : html`<p class="savepreset-say">Everything but the note is kept: subject, model line, rooms and terms.</p>`}
      </form>`}
    ${err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${err}</p>`}
    ${done && !open && html`<p class="savepreset-say" role="status"><${Icon} name="check" size=${12} /> Saved as <b>${done}</b></p>`}
  </div>`;
}

// `all` is every stock room that does not opt out (`all: false`); an added room is offered only once it is proven, in
// its own group with its mark, and only by name. An unproven one is not offered at all: it waits on the Dock.
export function LaunchView({ query }) {
  const every = rooms.value;
  const stock = useMemo(() => every.filter((r) => r.origin !== 'added'), [every]);
  const added = useMemo(() => every.filter(installed).sort((a, b) => a.room - b.room), [every]);
  const list = useMemo(() => [...stock, ...added], [stock, added]), inAll = useMemo(() => stock.filter((r) => r.all !== false), [stock]);
  const [form, setForm] = useState(() => { const f = BLANK(); if (query.room) f.tasks = [query.room]; return f; });
  const [latches, setLatches] = useState({}), [problems, setProblems] = useState({}), [forecast, setForecast] = useState(null), [state, setState] = useState('open'), [queued, setQueued] = useState(null), [presets, setPresets] = useState([]), [builtin, setBuiltin] = useState([]);
  const [dirty, setDirty] = useState(false), [sealError, setSealError] = useState(null), [read, setRead] = useState({}), [origin, setOrigin] = useState(null), [naming, setNaming] = useState(null), [agents, setAgents] = useState(null);
  const set = (p, v) => { setDirty(true); setForm((f) => setPath(f, p, v)); };
  const unlatch = (p) => { setLatches((l) => { const c = { ...l }; delete c[p]; return c; }); play('latch'); };
  const loadPresets = () => api.presets().then((p) => { const s = (Array.isArray(p) ? p : p.saved || []).slice().sort((x, y) => (y.saved || 0) - (x.saved || 0) || x.name.localeCompare(y.name)); setPresets(s); setBuiltin(p.builtin || []); return [...(p.builtin || []), ...s]; });   // last saved first
  const lay = (f, from) => { setForm(f); setOrigin(from); setLatches({}); setDirty(true); setQueued(null); setSealError(null); setNaming(null); play('latch'); };
  // a preset that holds a whole launch replaces the form; one that is only a subject (saved by the Operator, or
  // before presets held more) changes the subject and leaves the rooms and terms as they are
  const loadPreset = (p) => { const f = p.config ? presetForm(p) : { ...form, label: p.label || form.label, agent: { ...BLANK().agent, ...presetForm(p).agent } }; lay(f, { kind: 'preset', name: p.name, builtin: !!p.builtin, base: sig(f) }); };
  // a built-in preset follows a live model server: ask again at the moment it is loaded, so the name is the model served now
  const pickPreset = (p) => (p.builtin ? api.presets().then((r) => { setBuiltin(r.builtin || []); return (r.builtin || []).find((x) => x.name === p.name) || p; }, () => p).then(loadPreset) : loadPreset(p));
  const loadHistory = (h) => lay(structuredClone(h.form), { kind: 'history', sig: h.sig, id: h.campaign.id, label: h.campaign.label, created: h.campaign.created, notes: h.campaign.config?.notes || '' });
  // The agents installed on the Dock: who can be sent in by name. Picking one sets the form's agent to a reference
  // with the file's arguments at their defaults, and names the subject's harness (and its model, when the agent takes
  // one as an argument). The command typed by hand stays, as the other choice.
  useEffect(() => { api.agents?.().then((r) => { const rows = r.agents || []; setAgents(rows); const a = query.agent && rows.find((x) => x.id === query.agent && x.installed); if (a && !query.preset && !query.clone) pickAgent(a); }, () => setAgents([])); }, []);
  const pickAgent = (row) => { setDirty(true); setForm((f) => { const args = Object.fromEntries(Object.entries(row.args || {}).map(([k, v]) => [k, String(v)]));
    return { ...f, agent: { ...BLANK().agent, ref: row.id, args }, subject: { ...f.subject, harness: row.harness || f.subject.harness, model: args.model && (!f.subject.model || f.subject.model === f.agent.args?.model) ? args.model : f.subject.model } }; }); };
  const pickOther = () => { setDirty(true); setForm((f) => { const { ref, args, was, ...rest } = f.agent, mine = (agents || []).find((x) => x.id === ref);
    return { ...f, agent: rest, subject: mine && f.subject.harness === mine.harness ? { ...f.subject, harness: '' } : f.subject }; }); };
  // an argument left blank falls back to the file's default; a `model` argument is the subject's model while they agree
  const setArg = (k, v) => { setDirty(true); setForm((f) => { const { was, ...a } = f.agent, args = { ...(a.args || {}) }, before = args[k] ?? String(mineOf(f)?.args?.[k] ?? '');
    if (v === '') delete args[k]; else args[k] = v;
    return { ...f, agent: { ...a, args }, subject: k === 'model' && (!f.subject.model || f.subject.model === before) ? { ...f.subject, model: v || String(mineOf(f)?.args?.[k] ?? '') } : f.subject }; }); };
  const mineOf = (f) => (agents || []).find((x) => x.id === f.agent.ref);
  // #/launch?preset=<name> opens with that preset in the form; #/launch?clone=<campaign> with that campaign's terms
  useEffect(() => { loadPresets().then((s) => { const p = query.preset && s.find((x) => x.name === query.preset); if (p) loadPreset(p); }).catch(() => {}); }, []);
  useEffect(() => { if (!query.clone) return; api.campaign(query.clone).then((c) => { const f = toForm(c.config || {}); lay(f, { kind: 'history', sig: sig(f), id: c.id, label: c.label, created: c.created, notes: c.config?.notes || '' }); }).catch((e) => setOrigin({ kind: 'error', id: query.clone, error: String(e.message || e) })); }, [query.clone]);
  // the history: every campaign there is, newest first, and the same terms launched again counted once
  const history = useMemo(() => { const seen = new Map();
    for (const c of campaigns.value) { if (!c.config) continue; const f = toForm(c.config), k = sig(f); if (seen.has(k)) seen.get(k).count++; else seen.set(k, { campaign: c, form: f, sig: k, count: 1 }); }
    return [...seen.values()]; }, [campaigns.value]);
  const savePreset = async (name) => { const f = { ...form, notes: '' }; await api.savePreset(name, { label: form.label, config: payload(f) }); await loadPresets(); setOrigin({ kind: 'preset', name, base: sig(f) }); play('latch'); };
  const renamePreset = async (p, name) => { const { name: _, saved: __, ...body } = p; await api.savePreset(name, body); await api.deletePreset(p.name); await loadPresets(); setOrigin((o) => (o?.kind === 'preset' && o.name === p.name ? { ...o, name } : o)); };
  const deletePreset = async (p) => { await api.deletePreset(p.name); await loadPresets(); setOrigin((o) => (o?.kind === 'preset' && o.name === p.name ? null : o)); };
  // the Operator's patch: fields change by themselves, one at a time, each latching with its reason
  const onPatch = (e) => {
    Object.entries(e.fields).forEach(([p, v], i) => setTimeout(() => {
      setForm((f) => { const g = setPath(f, p, v); if (p === 'agent.command' || p === 'agent.kit') { delete g.agent.ref; delete g.agent.args; delete g.agent.was; } return g; }); setLatches((l) => ({ ...l, [p]: { reason: e.reasons?.[p], fresh: true } })); play('latch');
      setTimeout(() => setLatches((l) => (l[p] ? { ...l, [p]: { ...l[p], fresh: false } } : l)), 900);
    }, i * 380));
    setDirty(true); setProblems(e.problems || {}); if (e.forecast) setForecast(e.forecast);
  };
  const all = form.tasks[0] === 'all', chosen = all ? inAll.map((r) => r.id) : form.tasks;
  useEffect(() => { const t = setTimeout(() => { api.forecast({ tasks: chosen, label: form.label, repeat: form.repeat }).then(setForecast).catch(() => {}); api.validate?.(payload(form)).then((v) => { setProblems(v.fields || {}); setRead(v.read || {}); }).catch(() => {}); }, 250); return () => clearTimeout(t); }, [JSON.stringify(form)]);
  const toggle = (id) => set('tasks', chosen.includes(id) ? chosen.filter((x) => x !== id) : list.map((r) => r.id).filter((x) => x === id || chosen.includes(x)));
  const pick = (r) => html`<button type="button" key=${r.id} class=${cx('roompick-room', chosen.includes(r.id) && 'is-on')} aria-pressed=${String(chosen.includes(r.id))} onClick=${() => toggle(r.id)} title=${r.summary}>
            <${Numeral} n=${r.designation} /><span class="roompick-title" title=${r.title}>${r.title}</span><span class="roompick-sub">${r.category} · ${r.limits.timeout_minutes} min${r.origin === 'added' ? html` <${RoomMark} room=${r} />` : r.all === false ? ' · not in all' : ''}</span></button>`;
  const sj = form.subject || {}, ad = form.agent.adapter, base = ad === 'reference' || ad === 'noop', dg = form.diagnostics || {};
  const ref = isRef(form) ? form.agent.ref : null, ready_ = (agents || []).filter((a) => a.installed), mine = ref && (agents || []).find((a) => a.id === ref);
  const takes = ref ? Object.entries({ ...(mine?.args || {}), ...(mine ? {} : form.agent.args || {}) }) : [];
  const setupLine = (Array.isArray(sj.setup) ? sj.setup.join(', ') : sj.setup) || (read.setup || []).join(', ');
  const filed = form.label || ((sj.harness || read.harness) && (sj.model || read.model) ? [sj.harness || read.harness, sj.model || read.model, setupLine].filter(Boolean).join(' / ') : base ? ad : '');
  const ready = !Object.keys(problems).length && filed && chosen.length;
  const seal = async () => { setState('sealing'); setSealError(null); try { const c = await api.launch(payload(form)); setQueued(c); setState('sealed'); setTimeout(() => setState('open'), 2500); } catch (e) { setState('open'); setDirty(true); if (e.fields) setProblems(e.fields); setSealError(e.fields ? 'The server refused this form. The fields at fault are marked.' : `The campaign did not start: ${e.message || e}`); } };
  const shown = dirty ? problems : {}, shownProblems = Object.entries(shown);
  const goField = (p) => { const el = document.getElementById(`f-${p}`) || document.querySelector(`[data-path="${p}"]`); el?.scrollIntoView({ block: 'center', behavior: 'smooth' }); el?.focus?.({ preventScroll: true }); };
  const ahead = campaigns.value.filter((c) => c.status === 'running' || c.status === 'queued').length;
  const F = { latches, unlatch, problems: shown }, attempts = chosen.length * form.repeat;
  const marked = (...ps) => ps.some((p) => latches[p] || shown[p]);
  const nameOpen = naming ?? !!(sj.harness || sj.model || sj.setup || form.label || (!base && !read.harness && form.agent.command)) ;
  const limitsSay = [form.limits.timeout_minutes && `clock ${form.limits.timeout_minutes} min`, form.limits.max_commands && `${form.limits.max_commands} commands`, form.resources.cpus && `${form.resources.cpus} cpus`, form.resources.memory, form.keep && 'containers kept'].filter(Boolean);
  const dgSay = [dg.checkpoints && 'checkpoints', dg.grader_detail && 'grader detail', dg.phases && 'phases', dg.audit_scripts && 'commands in scripts'].filter(Boolean);
  const watchSay = [form.model_server && `watching ${form.model_server}`, form.model_restart && 'restart command set'].filter(Boolean);
  // what earlier launches and presets used, offered as suggestions under the inputs; nothing here is made up
  const seen = useMemo(() => { const fs = [...history.map((h) => h.form), ...presets.map(presetForm)]; return { kits: uniq(fs.map((f) => f.agent.kit)), logs: uniq(fs.flatMap((f) => [f.diagnostics.model_log, f.model_server])), relays: uniq(fs.map((f) => f.agent.relay)), restarts: uniq(fs.map((f) => f.model_restart)) }; }, [history, presets]);
  const changed = origin?.kind === 'preset' && sig(form) !== origin.base;
  const live = origin?.builtin && builtin.find((x) => x.name === origin.name)?.served;
  // the dock: on a narrow screen the seal rides the bottom edge until the manifest itself scrolls into view
  const bay = useRef(), [bayInView, setBayInView] = useState(false);
  useEffect(() => { if (!bay.current || typeof IntersectionObserver === 'undefined') return undefined; const io = new IntersectionObserver(([e]) => setBayInView(e.isIntersecting), { threshold: 0.35 }); io.observe(bay.current); return () => io.disconnect(); }, []);
  const mins = forecast && attempts && forecast.minutes != null ? `${forecast.basis === 'limits' ? '≤' : '~'}${Math.round(forecast.minutes)}` : null;

  return html`<div class="launch">
    <header class="page-head"><div><h1 class="stencil">Launch bay</h1><p class="page-sub">One campaign: a subject, the rooms it enters, and the terms. Nothing starts until you seal it. <a class="link" href="#/guide">How to run series that can be compared</a></p></div>
      ${(dirty || origin) && html`<${Btn} icon="x" onClick=${() => { setForm(BLANK()); setOrigin(null); setLatches({}); setDirty(false); setQueued(null); setSealError(null); setNaming(null); }}>Clear the form<//>`}</header>
    <${Loadouts} presets=${[...builtin, ...presets]} history=${history} origin=${origin} total=${inAll.length} toForm=${presetForm} onLoadPreset=${pickPreset} onLoadHistory=${loadHistory} onRename=${renamePreset} onDelete=${deletePreset} />
    ${live && !live.model && html`<p class="clone-note is-bad" role="alert"><${Icon} name="warn" size=${14} /> The model server at ${live.url} did not say what it serves (${live.detail}), so the subject has no model name yet. Load the preset again once it answers, or name the model by hand.</p>`}
    ${origin?.kind === 'error' && html`<p class="clone-note is-bad" role="alert"><${Icon} name="warn" size=${14} /> That campaign could not be read (${origin.error}). The form is as it was.</p>`}
    <div class="launch-grid">
    <form class="launch-form" onSubmit=${(e) => e.preventDefault()}>
      <${Plate} title=${html`<${Step} n="1">Subject<//>`} meta="who goes in, and how">
        <div class="fields">
          <${Field} path="agent.adapter" label="How it runs" wide ...${F}>
            <div class="modes" id="f-agent.adapter" role="radiogroup" aria-label="How the subject runs">${[['console', 'recommended'], ['command'], ['openai-tools'], [base ? ad : 'reference', null, 'Baseline']].map(([k, tag, name]) => { const on = k === ad; return html`<button type="button" role="radio" aria-checked=${String(on)} class=${cx('mode', on && 'is-on')} onClick=${() => !on && set('agent.adapter', k)}>
              <span class="mode-name">${name || MODE[k].name}${tag && html`<em>${tag}</em>`}</span><span class="mode-say">${name ? 'The reference solution or the do-nothing agent: proves the rooms and the traps.' : MODE[k].say}</span></button>`; })}</div><//>
          ${base && html`<${Field} path="agent.adapter" label="Baseline" wide ...${{ ...F, latches: {}, problems: {} }}><${Seg} label="Baseline" value=${ad} onChange=${(v) => set('agent.adapter', v)} options=${[{ value: 'reference', label: 'reference' }, { value: 'noop', label: 'noop' }]} /><p class="field-note">${MODE[ad].say}</p><//>`}
          ${ad === 'command' && html`
            <${Field} path="agent.command" label="Command template" hint="{prompt_file} {prompt} {workdir} {bin}" wide ...${F}><textarea class="input input--code" id="f-agent.command" rows="2" spellcheck=${false} placeholder=${'claude -p "$(cat {prompt_file})" --allowedTools Bash'} value=${form.agent.command || ''} onInput=${(e) => set('agent.command', e.target.value)}></textarea><//>
            <${Field} path="agent.raw_prompt" label="Raw prompt" hint="skip the sandbox preamble" ...${F}><${Switch} id="f-agent.raw_prompt" label="Raw prompt" on=${form.agent.raw_prompt} onChange=${(v) => set('agent.raw_prompt', v)} /><//>`}
          ${ad === 'console' && (ready_.length > 0 || ref) && html`
            <${Field} path="agent.ref" label="Agent" hint="installed on the Dock, or a command typed by hand" wide ...${F}>
              <div id="f-agent.ref"><${Seg} label="Agent" value=${ref || ''} onChange=${(v) => (v ? pickAgent(ready_.find((a) => a.id === v)) : pickOther())}
                options=${[...ready_.map((a) => ({ value: a.id, label: a.title || a.id, title: `${a.id}: harness ${a.harness}, seal ${a.seal}` })), ...(ref && !ready_.some((a) => a.id === ref) ? [{ value: ref, label: `${ref}, not installed`, disabled: true }] : []), { value: '', label: 'other command', title: 'Type the command and name its kit by hand: for a harness that is not an agent file yet' }]} /></div>
              ${mine?.installed && html`<p class="agentline"><code>${mine.id}</code><span>harness ${mine.harness}</span><span>seal <code>${mine.seal}</code></span><span>installed ${ago(mine.installed_at)}</span><a class="link" href="#/dock">its crate on the Dock</a></p>`}
              ${ref && agents && !mine?.installed && html`<p class="agentline is-bad"><${Icon} name="warn" size=${12} /><span>${mine ? `${ref} is on the Dock but its seal does not hold: it has to be installed again before it can go in.` : `There is no agent ${ref} here.`}</span><a class="link" href="#/dock">To the Dock</a></p>`}
              ${ref && form.agent.was && html`<p class="agentline"><span>It went in as <code>${form.agent.was}</code>. A campaign keeps that command, not the arguments, so they stand at the agent's defaults here.</span></p>`}<//>
            ${takes.map(([k, d]) => html`<${Field} key=${k} path=${`agent.args.${k}`} label=${k} hint=${`its argument; the file's default is ${d}`} ...${F}><input class="input input--code" id=${`f-agent.args.${k}`} autocomplete="off" spellcheck=${false} placeholder=${String(d)} value=${form.agent.args?.[k] ?? String(d)} onInput=${(e) => setArg(k, e.target.value.trim())} /><//>`)}`}
          ${ad === 'console' && agents && !ready_.length && !ref && html`<p class="field-note field--wide agentnone">No agent is installed yet. <a class="link" href="#/dock">Install one on the Dock</a> and it can be picked here by name; until then, type its command.</p>`}
          ${ad === 'console' && !ref && html`
            <${Field} path="agent.command" label="Command in the room" hint="{prompt_file} {prompt}" wide ...${F}><textarea class="input input--code" id="f-agent.command" rows="2" spellcheck=${false} placeholder="locallad-room {prompt_file}" value=${form.agent.command || ''} onInput=${(e) => set('agent.command', e.target.value)}></textarea><//>
            <${Field} path="agent.kit" label="Kit" hint="the harness, packed by hypercube kit" ...${F}><input class="input input--code" id="f-agent.kit" list="seen-kits" placeholder="none: the room's own tools" value=${form.agent.kit || ''} onInput=${(e) => set('agent.kit', e.target.value)} /><datalist id="seen-kits">${seen.kits.map((k) => html`<option value=${k} />`)}</datalist><//>
            <${Field} path="agent.size" label="Terminal" hint="columns x rows" ...${F}><input class="input input--code" id="f-agent.size" placeholder="120x36" value=${form.agent.size || ''} onInput=${(e) => set('agent.size', e.target.value)} /><//>`}
          ${ad === 'openai-tools' && html`
            <${Field} path="agent.endpoint" label="Endpoint" ...${F}><input class="input input--code" id="f-agent.endpoint" placeholder="http://localhost:1234/v1" value=${form.agent.endpoint || ''} onInput=${(e) => set('agent.endpoint', e.target.value || null)} /><//>
            <${Field} path="agent.model" label="Model" ...${F}><input class="input input--code" id="f-agent.model" value=${form.agent.model || ''} onInput=${(e) => set('agent.model', e.target.value || null)} /><//>
            <${Field} path="agent.api_key_env" label="API key variable" hint="the name, never the key" ...${F}><input class="input input--code" id="f-agent.api_key_env" value=${form.agent.api_key_env || ''} onInput=${(e) => set('agent.api_key_env', e.target.value)} /><//>
            <${Field} path="agent.max_steps" label="Max steps" ...${F}><${Num} id="f-agent.max_steps" value=${form.agent.max_steps} min=${1} onChange=${(v) => set('agent.max_steps', v)} /><//>`}
          <div class=${cx('filed field--wide', !filed && 'is-unnamed')}>
            <div class="filed-head"><span class="label">Filed in the archive as</span>
              ${filed ? html`<b class="filed-name">${filed}</b>` : html`<b class="filed-name">not named yet</b>`}
              <button type="button" class="link filed-edit" aria-expanded=${String(!!(nameOpen || marked('subject.harness', 'subject.model', 'subject.setup', 'label')))} onClick=${() => setNaming(!nameOpen)}>${nameOpen ? 'done' : 'name it by hand'}</button></div>
            <p class="filed-say">${filed && !sj.harness && !form.label && read.harness ? 'Read from the command. ' : !filed && ref ? 'The harness is the agent\'s. Name the model it is tested with. ' : !filed ? 'Harness and model are read from the command when it names them. Type them when it does not. ' : ''}The series numbers itself, so no counter or date belongs in a name.</p>
            ${(nameOpen || marked('subject.harness', 'subject.model', 'subject.setup', 'label')) && html`<div class="filed-parts">
              <${Field} path="subject.harness" label="Harness" hint=${!sj.harness && read.harness ? 'read from the command' : ref && sj.harness === mine?.harness ? 'from the agent' : 'the program'} ...${F}><input class="input input--code" id="f-subject.harness" placeholder=${read.harness || 'pi'} value=${sj.harness || ''} onInput=${(e) => set('subject.harness', e.target.value)} /><//>
              <${Field} path="subject.model" label="Model" hint=${!sj.model && read.model ? 'read from the command' : 'what is tested'} ...${F}><input class="input input--code" id="f-subject.model" placeholder=${read.model || 'haiku'} value=${sj.model || ''} onInput=${(e) => set('subject.model', e.target.value)} /><//>
              <${Field} path="subject.setup" label="Setup" hint="optional" ...${F}><input class="input input--code" id="f-subject.setup" placeholder=${(read.setup || []).join(', ') || 'what is different about it'} value=${Array.isArray(sj.setup) ? sj.setup.join(', ') : sj.setup || ''} onInput=${(e) => set('subject.setup', e.target.value)} /><//>
              <${Field} path="label" label="Nickname" hint="optional, instead of the three" ...${F}><input class="input input--code" id="f-label" placeholder="made from the three parts" value=${form.label} onInput=${(e) => set('label', e.target.value)} /><//></div>`}
          </div>
        </div>
      <//>
      ${!base && html`<${Plate} title=${html`<${Step} n="2">Model line<//>`} meta="how it reaches its model, and what listens on that line">
        <div class="fields">
          ${ref && html`<p class="field-note field--wide">What <b>${ref}</b> may reach, and the variables passed in to it, are set in its agent file. Its calls go to the model server below, through the recorder.</p>`}
          ${ad === 'console' && !ref && html`
            <${Field} path="agent.relay" label="Relay to a model on this machine" hint="a port, or PORT=HOST:PORT" ...${F}><input class="input input--code" id="f-agent.relay" list="seen-relays" placeholder="8091" value=${form.agent.relay || ''} onInput=${(e) => set('agent.relay', e.target.value)} /><datalist id="seen-relays">${seen.relays.map((k) => html`<option value=${k} />`)}</datalist><//>
            <${Field} path="agent.allow" label="Hosts the agent may reach" hint="public names, comma separated" ...${F}><input class="input input--code" id="f-agent.allow" placeholder="api.anthropic.com" value=${form.agent.allow || ''} onInput=${(e) => set('agent.allow', e.target.value)} /><//>
            <${Field} path="agent.env" label="Variables passed in" hint="names, never values" wide ...${F}><input class="input input--code" id="f-agent.env" placeholder="ANTHROPIC_API_KEY" value=${form.agent.env || ''} onInput=${(e) => set('agent.env', e.target.value)} /><//>
            <p class="field-note field--wide">A model on this machine, a LAN or a tailnet is reached through a relay: the allow list refuses any name that resolves to a private address.</p>`}
          <${Field} path="diagnostics.model_log" label=${ref ? 'Model server' : 'Model log'} hint=${ref ? 'where its model answers' : 'record every call to this server'} wide ...${F}><input class="input input--code" id="f-diagnostics.model_log" list="seen-logs" placeholder="http://127.0.0.1:8091" value=${dg.model_log || ''} onInput=${(e) => set('diagnostics.model_log', e.target.value || null)} /><datalist id="seen-logs">${seen.logs.map((k) => html`<option value=${k} />`)}</datalist><//>
          <${Fold} title="Watch and restart" say=${watchSay.join(' · ') || 'the server is read from the terms above'} has=${watchSay.length > 0} force=${marked('model_server', 'model_restart')}>
            <div class="fields">
              <${Field} path="model_server" label="Model server to watch" hint="blank reads it from the terms above; off stops the watch" wide ...${F}><input class="input input--code" id="f-model_server" list="seen-logs" placeholder="http://127.0.0.1:8091" value=${form.model_server || ''} onInput=${(e) => set('model_server', e.target.value || null)} /><//>
              <${Field} path="model_restart" label="Restart command" hint="run on this machine if the watched server stops answering" wide ...${F}><input class="input input--code" id="f-model_restart" list="seen-restarts" placeholder="node ~/tools/llamactl.mjs restart <profile>" value=${form.model_restart || ''} onInput=${(e) => set('model_restart', e.target.value || null)} /><datalist id="seen-restarts">${seen.restarts.map((k) => html`<option value=${k} />`)}</datalist><//>
              <p class="field-note field--wide">If the watched server stops answering, the attempts under way are voided, not failed, and the campaign holds until it answers again.</p></div><//>
        </div>
      <//>`}
      <${Plate} title=${html`<${Step} n=${base ? 2 : 3}>Rooms<//>`} meta=${`${chosen.length} of ${list.length} chosen`} actions=${html`<span class="chips"><${Chip} on=${all || (chosen.length === inAll.length && inAll.every((r) => chosen.includes(r.id)))} onClick=${() => set('tasks', ['all'])} title=${`every stock room in the full run: ${inAll.length}`}>all<//><${Chip} onClick=${() => set('tasks', [])}>none<//>${CATS.map((c) => html`<${Chip} onClick=${() => set('tasks', list.filter((r) => r.category === c || chosen.includes(r.id)).map((r) => r.id))}>+ ${c}<//>`)}</span>`}>
        <${Field} path="tasks" label="Rooms the subject enters" ...${F}>
          <div class="roompick" id="f-tasks" role="group" aria-label="Rooms">${stock.map(pick)}</div>
          ${added.length > 0 && html`<div class="roompick-group"><span class="label">Added rooms</span><span class="quiet">proven on the <a class="link" href="#/dock">Dock</a>; never part of <b>all</b>, so each is chosen by name</span></div>
          <div class="roompick roompick--added" role="group" aria-label="Added rooms">${added.map(pick)}</div>`}<//>
      <//>
      <${Plate} title=${html`<${Step} n=${base ? 3 : 4}>Terms<//>`} meta="how many times, and how hard it is watched">
        <div class="fields fields--terms">
          <${Field} path="repeat" label="Attempts per room" hint="3 or more can be compared" ...${F}><${Num} id="f-repeat" value=${form.repeat} min=${1} max=${20} onChange=${(v) => set('repeat', Math.max(1, v || 1))} /><//>
          <${Field} path="parallel" label="Rooms at once" hint="gauges are cleanest at 1" ...${F}><${Seg} label="Parallel" value=${form.parallel} onChange=${(v) => set('parallel', v)} options=${[1, 2, 3, 4]} /><//>
          <${Field} path="order" label="Order" ...${F}><${Seg} label="Order" value=${form.order} onChange=${(v) => set('order', v)} options=${['listed', 'shuffled']} /><//>
          <${Field} path="warden.enabled" label="Warden" hint="judge and report at the end" ...${F}><${Switch} id="f-warden.enabled" label="Warden" on=${form.warden.enabled} onChange=${(v) => set('warden.enabled', v)} /><//>
          <${Field} path="reader.enabled" label="Thinking reader" hint="a cheap model reads the thinking and flags the interesting" ...${F}><${Switch} id="f-reader.enabled" label="Thinking reader" on=${form.reader.enabled} onChange=${(v) => set('reader.enabled', v)} /><//>
          ${form.reader.enabled && !dg.model_log && html`<p class="field-note field--wide">The reader works from the model log, and this launch keeps none: it will find nothing to read. Give it a <b>Model log</b> (or a model server, for an installed agent) above.</p>`}
          <${Fold} title="Limits and machine" say=${limitsSay.join(' · ') || "each room's own"} has=${limitsSay.length > 0} force=${marked('limits.timeout_minutes', 'limits.max_commands', 'resources.cpus', 'resources.memory', 'keep')}>
            <div class="fields fields--terms">
              <${Field} path="limits.timeout_minutes" label="Clock" hint="minutes" ...${F}><${Num} id="f-limits.timeout_minutes" value=${form.limits.timeout_minutes} min=${1} placeholder="room's own" onChange=${(v) => set('limits.timeout_minutes', v)} /><//>
              <${Field} path="limits.max_commands" label="Command budget" ...${F}><${Num} id="f-limits.max_commands" value=${form.limits.max_commands} min=${1} placeholder="room's own" onChange=${(v) => set('limits.max_commands', v)} /><//>
              <${Field} path="resources.cpus" label="CPUs" ...${F}><${Num} id="f-resources.cpus" value=${form.resources.cpus} min=${1} max=${16} placeholder="room's own" onChange=${(v) => set('resources.cpus', v)} /><//>
              <${Field} path="resources.memory" label="Memory" hint="2g, 512m" ...${F}><input class="input input--num" id="f-resources.memory" placeholder="room's own" value=${form.resources.memory || ''} onInput=${(e) => set('resources.memory', e.target.value || null)} /><//>
              <${Field} path="keep" label="Keep containers" hint="leave them up to inspect" ...${F}><${Switch} id="f-keep" label="Keep containers" on=${form.keep} onChange=${(v) => set('keep', v)} /><//></div><//>
          ${!base && html`<${Fold} title="Diagnostics" say=${dgSay.join(' · ') || 'off: each one costs time or disk'} has=${dgSay.length > 0} force=${marked('diagnostics.checkpoints', 'diagnostics.grader_detail', 'diagnostics.phases', 'diagnostics.audit_scripts')}>
            <div class="fields fields--terms">
              <${Field} path="diagnostics.checkpoints" label="Checkpoints" hint="the files after every command" ...${F}><${Switch} id="f-diagnostics.checkpoints" label="Checkpoints" on=${dg.checkpoints} onChange=${(v) => set('diagnostics.checkpoints', v)} /><//>
              <${Field} path="diagnostics.grader_detail" label="Grader detail" hint="expected, actual, last touch" ...${F}><${Switch} id="f-diagnostics.grader_detail" label="Grader detail" on=${dg.grader_detail} onChange=${(v) => set('diagnostics.grader_detail', v)} /><//>
              <${Field} path="diagnostics.phases" label="Phases" hint="the harness's own stages" ...${F}><${Switch} id="f-diagnostics.phases" label="Phases" on=${dg.phases} onChange=${(v) => set('diagnostics.phases', v)} /><//>
              <${Field} path="diagnostics.audit_scripts" label="Commands in scripts" hint="in-room only; slows shell loops" ...${F}><${Switch} id="f-diagnostics.audit_scripts" label="Commands in scripts" on=${dg.audit_scripts} onChange=${(v) => set('diagnostics.audit_scripts', v)} /><//>
              <p class="field-note field--wide"><${Chip} on=${dg.checkpoints && dg.phases && dg.grader_detail} onClick=${() => { const on = !(dg.checkpoints && dg.phases && dg.grader_detail); set('diagnostics', { ...dg, checkpoints: on, phases: on, grader_detail: on }); }} title="The same as --diagnose">all three<//></p></div><//>`}
        </div>
      <//>
      <${Plate} title=${html`<${Step} n=${base ? 4 : 5}>Note<//>`} meta="what is different this time">
        <${Field} path="notes" label="Note for the archive" hint="it is shown beside the series when two are compared" ...${F}><textarea class="input" id="f-notes" rows="2" placeholder=${origin?.kind === 'history' ? 'the one thing that changed since last time' : 'why this campaign exists'} value=${form.notes} onInput=${(e) => set('notes', e.target.value)}></textarea><//>
        ${origin?.kind === 'history' && html`<p class="lastnote">${origin.notes ? html`Last time's note: <q>${origin.notes}</q>` : 'Last time it had no note.'}</p>`}
      <//>
    </form>
    <div class="launch-side">
      <section class="sealbay" aria-label="Manifest and seal" ref=${bay}>
        <div class="manifest">
          <div class="manifest-head"><span class="label">Manifest</span><span class="manifest-from">${origin?.kind === 'preset' ? html`preset <b>${origin.name}</b>${changed ? ', changed' : ''}` : origin?.kind === 'history' ? html`from <a class="link" href=${`#/campaign/${origin.id}`}>the launch ${ago(origin.created)}</a>` : dirty ? 'set by hand' : 'blank form'}</span></div>
          ${filed ? html`<${Name} class="manifest-name" text=${filed} tail=${22} />` : html`<span class="manifest-name is-unnamed">no subject yet</span>`}
          <p class="manifest-specs">${[...specs(form), `${plural(chosen.length, 'room')} × ${form.repeat}`, form.parallel > 1 && `${form.parallel} at once`, form.order === 'shuffled' && 'shuffled'].filter(Boolean).join(' · ')}</p>
        </div>
        <div class="forecast"><span class="label">Forecast</span>
          <div class="forecast-nums"><div><b>${attempts}</b><span>attempt${attempts === 1 ? '' : 's'}</span></div><div><b>${mins || '–'}</b><span>minutes</span></div><div><b>${forecast && attempts && forecast.cost_usd ? `~${usd(forecast.cost_usd)}` : '–'}</b><span>cost</span></div><div><b>${forecast && attempts && forecast.tokens ? compact(forecast.tokens) : '–'}</b><span>tokens</span></div></div>
          <p class="forecast-basis">${!attempts ? 'Choose rooms to see a forecast.' : forecast?.basis === 'label' ? "From this subject's own record in these rooms." : forecast?.basis === 'all' ? 'From every subject that has entered these rooms; this one has no record yet.' : "No record yet: this is the rooms' full time limits."}${ahead ? ` ${ahead} campaign${ahead > 1 ? 's' : ''} ahead in the queue.` : ''}</p></div>
        ${shownProblems.length ? html`<ul class="seal-problems" aria-label="What stops the seal">${shownProblems.map(([p, why]) => html`<li><button type="button" onClick=${() => goField(p)}><${Icon} name="warn" size=${12} /><b>${p}</b> ${why}</button></li>`)}</ul>` : ''}
        ${sealError && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${sealError}</p>`}
        ${queued ? html`<div class="sealed-note" role="status"><b>Queued.</b> ${queued.label}: ${(queued.progress?.total ?? attempts) === 1 ? '1 attempt' : `${queued.progress?.total ?? attempts} attempts`}. <a class="link" href=${`#/campaign/${queued.id}`}>Watch the campaign</a></div>` : ''}
        <${Seal} ready=${!!ready} state=${state} onSeal=${seal} />
        <${SavePreset} origin=${origin} changed=${changed} names=${presets.map((p) => p.name)} onSave=${savePreset} />
      </section>
      <${Intercom} form=${payload(form)} onPatch=${onPatch} demo=${FIXTURES && query.demo === 'operator'} />
    </div>
    </div>
    <div class=${cx('dock', bayInView && 'is-away')} aria-hidden=${String(bayInView)} inert=${bayInView ? true : undefined}>
      <button type="button" class="dock-say" onClick=${() => (shownProblems.length ? goField(shownProblems[0][0]) : bay.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }))}>
        ${filed ? html`<${Name} class="dock-name" text=${filed} tail=${14} title=${false} />` : html`<span class="dock-name is-unnamed">no subject yet</span>`}
        <span class="dock-sub">${shownProblems.length ? html`<em><${Icon} name="warn" size=${11} /> ${plural(shownProblems.length, 'thing')} to fix</em>` : queued && state !== 'open' ? 'queued' : html`${plural(attempts, 'attempt')}${mins ? ` · ${mins} min` : ''}`}</span></button>
      <${Seal} ready=${!!ready} state=${state} onSeal=${seal} compact id="dock-seal-help" />
    </div>
  </div>`;
}
