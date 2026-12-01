// The rack above the launch form: presets saved by hand, and the history of what was really launched. Either one
// lays a whole launch back into the form in one tap. A preset can be renamed or removed here; what it holds is
// changed by loading it, altering the form and saving over it beside the seal.
import { html, cx, useState, useEffect, useRef } from '../lib/h.js';
import { Icon, Name, Progress, Lamp, Btn } from './ui.js';
import { des } from '../lib/store.js';
import { PresetMark } from './marks.js';
import { ago, campWord, plural } from '../lib/fmt.js';

export const PRESET_NAME = /^[A-Za-z0-9][A-Za-z0-9 ._,+()-]{0,63}$/;
export const MODE = {
  console: { name: 'In-room', say: 'The harness runs inside the room on a recorded terminal. Nothing of it touches this machine.' },
  command: { name: 'Hatch', say: 'The harness runs on this machine and reaches into the room through the hatch. For agents that cannot be put in a room.' },
  'openai-tools': { name: 'API loop', say: "No harness: the suite's own tool loop, talking to a model at an OpenAI-style address." },
  reference: { name: 'Reference', say: 'Each room solved by its own solve.sh. It should clear every room: use it to prove the rooms.' },
  noop: { name: 'Noop', say: 'The do-nothing agent. It should fail every room: use it to prove the traps.' },
};
const line = (v) => (Array.isArray(v) ? v.join(', ') : v || '');

// what a launch is, in a few words: for a card here and for the manifest beside the seal. An installed agent named
// by reference ({ref, args}) reads as itself and its arguments, not as the kit and command it stands for.
export const specs = (f) => {
  const a = f.agent || {}, dg = f.diagnostics || {}, ref = typeof a.ref === 'string' && a.ref;
  return [MODE[a.adapter || (ref && 'console')]?.name.toLowerCase() || a.adapter, ref ? `agent ${ref}` : a.kit && `kit ${a.kit}`, ...(ref ? Object.entries(a.args || {}).map(([k, v]) => `${k} ${v}`) : []), a.adapter === 'openai-tools' && a.model, line(a.relay) && `relay ${line(a.relay)}`,
    dg.model_log && 'model log', (dg.checkpoints || dg.phases || dg.grader_detail) && 'diagnostics'].filter(Boolean);
};
export const subjectOf = (f) => { const s = f.subject || {}; return f.label || [s.harness, s.model, line(s.setup)].filter(Boolean).join(' / ') || (f.agent?.ref ? `agent ${f.agent.ref}` : f.agent?.command) || MODE[f.agent?.adapter]?.name || ''; };

function Rooms({ tasks = [], repeat = 1, total }) {
  const all = tasks[0] === 'all' || (total && tasks.length === total), show = tasks.slice(0, 7);
  return html`<span class="slug-rooms">${!tasks.length ? html`<em>no rooms chosen</em>` : all ? html`<b>all rooms</b>` : html`${show.map((t) => html`<i title=${t}>${des(t)}</i>`)}${tasks.length > show.length && html`<em>+${tasks.length - show.length}</em>`}`}
    <span class="slug-x" title=${plural(repeat, 'attempt')+' a room'}>×${repeat}</span></span>`;
}

function PresetCard({ p, form, loaded, total, taken, onLoad, onRename, onDelete }) {
  const [edit, setEdit] = useState(false), [name, setName] = useState(p.name), [sure, setSure] = useState(false), [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  const n = name.trim(), bad = !PRESET_NAME.test(n) ? 'Letters, digits, spaces and . , - _ + ( ), starting with a letter or digit; up to 64.' : n !== p.name && taken.includes(n) ? 'Another preset has that name.' : null;
  const run = (fn) => { setBusy(true); setErr(null); Promise.resolve().then(fn).then(() => { setEdit(false); setSure(false); }, (e) => setErr(String(e.message || e))).finally(() => setBusy(false)); };
  if (edit) return html`<article class="slug slug--edit">
    <form class="slug-form" onSubmit=${(e) => { e.preventDefault(); if (!bad) (n === p.name ? setEdit(false) : run(() => onRename(p, n))); }}>
      <label class="label" for=${`pn-${p.name}`}>Preset name</label>
      <input class="input" id=${`pn-${p.name}`} value=${name} maxlength="64" autocomplete="off" onInput=${(e) => setName(e.target.value)} ref=${(el) => el && !el.dataset.f && (el.dataset.f = 1, el.focus())} />
      ${(bad && n !== p.name || err) && html`<p class="field-problem" role="alert">${err || bad}</p>`}
      <div class="slug-acts"><${Btn} kind="lamp" type="submit" disabled=${busy || !!bad}>Save name<//><${Btn} onClick=${() => { setEdit(false); setSure(false); setName(p.name); }}>Cancel<//>
        <${Btn} kind="danger" icon="trash" disabled=${busy} onClick=${() => (sure ? run(() => onDelete(p)) : setSure(true))}>${sure ? 'Really delete' : 'Delete'}<//></div>
      <p class="slug-hint">To change what it holds: load it, alter the form, then save over it beside the seal.</p>
    </form></article>`;
  // a preset file that cannot be read is shown with its reason and cannot be loaded; it is mended on the Dock
  if (p.state === 'broken') return html`<article class="slug slug--broken">
    <div class="slug-main"><span class="slug-name" title=${p.name}>${p.name}</span><${PresetMark} p=${p} />
      <span class="slug-problem">${p.problem || 'The file cannot be read as a preset.'}</span>
      <span class="slug-go"><a class="link" href="#/dock">Mend it on the Dock</a></span></div></article>`;
  const file = p.source === 'file';
  return html`<article class=${cx('slug', loaded && 'is-loaded')}>
    <button type="button" class="slug-main" onClick=${() => onLoad(p)} aria-label=${`Load preset ${p.name}`}>
      <span class="slug-name" title=${p.name}>${p.name}</span>${p.state && p.state !== 'unchecked' && html`<${PresetMark} p=${p} class="slug-mark" />`}
      ${p.builtin ? (p.served?.model ? html`<span class="slug-live" title=${`${p.served.url} is serving ${p.served.model} right now`}><${Lamp} state="pass" /><${Name} class="slug-sub" text=${p.served.model} tail=${18} title=${false} /></span>`
        : html`<span class="slug-live is-silent" title=${p.served?.detail}><${Lamp} state="fail" /><span class="slug-sub">${p.served?.url} is not answering</span></span>`)
        : html`<${Name} class="slug-sub" text=${subjectOf(form)} tail=${18} />`}
      <span class="slug-specs">${specs(form).join(' · ')}</span>
      ${p.config ? html`<${Rooms} tasks=${form.tasks} repeat=${form.repeat} total=${total} />` : html`<span class="slug-rooms" title="This preset holds a subject only. Loading it leaves the rooms and terms as they are."><em class="slug-only">subject only</em></span>`}
      <span class="slug-go">${loaded ? html`<${Icon} name="check" size=${12} /> in the form` : html`load <${Icon} name="arrow" size=${12} />`}</span>
    </button>
    ${p.builtin ? html`<span class="slug-tag" title="From this machine's live presets file. Its model is read from the server each time, never stored. Load it and save as new to keep a copy.">live</span>`
      : file ? html`<a class="iconbtn slug-tool" href="#/dock" aria-label=${`Preset ${p.name} is a file: check, change or delete it on the Dock`} title="A preset file: check, change or delete it on the Dock"><${Icon} name="intake" size=${14} /></a>`
      : html`<button type="button" class="iconbtn slug-tool" onClick=${() => setEdit(true)} aria-label=${`Rename or delete preset ${p.name}`} title="Rename or delete"><${Icon} name="edit" size=${14} /></button>`}
  </article>`;
}

function HistoryCard({ h, loaded, total, onLoad }) {
  const c = h.campaign, p = c.progress || {}, word = campWord(c), over = c.status === 'done';
  return html`<article class=${cx('slug slug--past', loaded && 'is-loaded')}>
    <button type="button" class="slug-main" onClick=${() => onLoad(h)} aria-label=${`Load the launch of ${c.label}, ${ago(c.created)}`}>
      <span class="slug-when">${ago(c.created)}${h.count > 1 && html`<em title=${`launched ${h.count} times with these terms`}>launched ${h.count}×</em>`}</span>
      <${Name} class="slug-name slug-name--mono" text=${c.label} tail=${18} />
      <span class="slug-specs">${specs(h.form).join(' · ')}</span>
      <${Rooms} tasks=${h.form.tasks} repeat=${h.form.repeat} total=${total} />
      <span class="slug-result">${p.total ? html`<${Progress} p=${p} live=${c.current?.length || 0} /><b>${p.passed ?? 0}/${p.total}</b> cleared` : ''}${!over && html`<span class="slug-status"><${Lamp} state=${c.status === 'running' ? 'live' : c.status === 'failed' ? 'fail' : 'off'} pulse=${c.status === 'running'} />${word}</span>`}</span>
      ${c.config?.notes && html`<q class="slug-note">${c.config.notes}</q>`}
      <span class="slug-go">${loaded ? html`<${Icon} name="check" size=${12} /> in the form` : html`load <${Icon} name="arrow" size=${12} />`}</span>
    </button>
    <a class="iconbtn slug-tool" href=${`#/campaign/${c.id}`} aria-label=${`Open the campaign ${c.label}`} title="Open this campaign"><${Icon} name="open" size=${14} /></a>
  </article>`;
}

export function Loadouts({ presets, history, origin, total, toForm, onLoadPreset, onLoadHistory, onRename, onDelete }) {
  const [tab, setTab] = useState(null), [all, setAll] = useState(false), [more, setMore] = useState(false), row = useRef();
  const t = tab || (presets.length || !history.length ? 'presets' : 'history'), list = t === 'presets' ? presets : history;
  // folded, the rack is one row of whatever fits (on a phone, one row that slides); "show all" is offered only when something is cut off
  useEffect(() => { const el = row.current; if (!el || all) return undefined; const see = () => setMore(el.scrollHeight > el.clientHeight + 4 || el.scrollWidth > el.clientWidth + 4); see();
    if (typeof ResizeObserver === 'undefined') return undefined; const ro = new ResizeObserver(see); ro.observe(el); return () => ro.disconnect(); }, [t, list.length, all]);
  const tabs = [['presets', 'Presets', presets.length], ['history', 'History', history.length]];
  return html`<section class="rack" aria-label="Start from a preset or a past launch">
    <header class="rack-head"><div class="rack-tabs" role="tablist">${tabs.map(([k, label, n]) => html`<button type="button" role="tab" aria-selected=${String(t === k)} class=${cx('rack-tab', t === k && 'is-on')} onClick=${() => { setTab(k); setAll(false); }}>${label}<span class="rack-n">${n}</span></button>`)}</div>
      <p class="rack-say">${t === 'presets' ? 'Launches you saved by name. One tap lays one into the form.' : 'What was really launched from here, newest first. One tap lays its terms in again.'}</p></header>
    ${!list.length ? html`<p class="rack-empty">${t === 'presets' ? html`<b>No presets yet.</b> Set the form the way you want it and use <i>Save as preset</i> beside the seal${history.length ? ', or load a past launch from History and save that' : ''}.` : html`<b>Nothing has been launched yet.</b> Every campaign sealed here is kept in this list with its terms.`}</p>`
      : html`<div class=${cx('rack-row', all && 'is-all')} ref=${row}>${list.map((x) => (t === 'presets'
        ? html`<${PresetCard} key=${`p:${x.name}`} p=${x} form=${toForm(x)} loaded=${origin?.kind === 'preset' && origin.name === x.name} total=${total} taken=${presets.map((p) => p.name)} onLoad=${onLoadPreset} onRename=${onRename} onDelete=${onDelete} />`
        : html`<${HistoryCard} key=${`h:${x.campaign.id}`} h=${x} loaded=${origin?.kind === 'history' && origin.sig === x.sig} total=${total} onLoad=${onLoadHistory} />`))}</div>
        ${(more || all) && html`<button type="button" class="rack-more" onClick=${() => setAll(!all)}>${all ? 'Show fewer' : `Show all ${list.length}`}</button>`}`}
  </section>`;
}
