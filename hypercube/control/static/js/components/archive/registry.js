// The subject registry: the one place a subject's filing is corrected. A label's three parts (harness, model,
// setup) decide which card its runs are on; a subject's class (local or commercial) decides who it is measured
// against. Both used to be mended on different screens, a row at a time. Here every change is made first and
// thrown with one lever, and each row says how many attempts it moves.
import { html, cx, useState, useEffect } from '../../lib/h.js';
import { api } from '../../lib/api.js';
import { Icon, Seg, Btn } from '../ui.js';
import { plural } from '../../lib/fmt.js';

export function Registry({ runs, close, reload }) {
  const [rows, setRows] = useState(null), [classes, setClasses] = useState({}), [edit, setEdit] = useState({}), [cls, setCls] = useState({}), [err, setErr] = useState(''), [busy, setBusy] = useState(false);
  const load = () => Promise.all([api.subjectNames(), api.classes()]).then(([n, c]) => { setRows(n); setClasses(Object.fromEntries(c.map((x) => [x.key, x]))); }, (e) => setErr(e.message));
  useEffect(() => { load(); const key = (e) => e.key === 'Escape' && close(); addEventListener('keydown', key); return () => removeEventListener('keydown', key); }, []);
  const count = (label) => runs.filter((r) => r.label === label).length;
  const val = (r, k) => (edit[r.label]?.[k] ?? (k === 'setup' ? r.setup.join(', ') : r[k]));
  const set = (r, k, v) => setEdit((e) => { const row = { ...(e[r.label] || {}), [k]: v }, same = (k2) => row[k2] === undefined || row[k2] === (k2 === 'setup' ? r.setup.join(', ') : r[k2]); const all = ['harness', 'model', 'setup', 'trial'].every(same); const next = { ...e }; if (all) delete next[r.label]; else next[r.label] = row; return next; });
  const classOf = (key) => (key in cls ? cls[key] : classes[key]?.set ? classes[key].class : '');
  const setClass = (key, v) => setCls((c) => { const next = { ...c }, was = classes[key]?.set ? classes[key].class : ''; if (v === was) delete next[key]; else next[key] = v; return next; });
  const nName = Object.keys(edit).length, nClass = Object.keys(cls).length, moved = Object.keys(edit).reduce((a, l) => a + count(l), 0);
  const save = async () => {
    setBusy(true); setErr('');
    try {
      for (const [label, e] of Object.entries(edit)) { const r = rows.find((x) => x.label === label); await api.setSubjectName(label, { harness: e.harness ?? r.harness, model: e.model ?? r.model, setup: e.setup ?? r.setup.join(', '), trial: e.trial ?? r.trial }); }
      for (const [key, v] of Object.entries(cls)) await api.setClass(key, v || null);
      setEdit({}); setCls({}); await load(); reload();
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const reset = async (r) => { setBusy(true); try { await api.dropSubjectName(r.label); setEdit((e) => { const n = { ...e }; delete n[r.label]; return n; }); await load(); reload(); } catch (e) { setErr(e.message); } setBusy(false); };
  return html`<div class="ax-drawer-shade" onMouseDown=${(e) => e.target === e.currentTarget && close()}>
    <aside class="ax-drawer" role="dialog" aria-label="Subject registry">
      <header><h3>Subject registry</h3><button type="button" class="iconbtn" aria-label="Close" onClick=${close}><${Icon} name="x" /></button></header>
      <p class="ax-drawer-lede">Every label in the archive, the three parts it is filed under, and its class. Parts read from a label or a command are a guess and say so. Labels with the same three parts share a card. Change what is wrong, then save once.</p>
      ${err && html`<p class="ax-drawer-err" role="alert">${err}</p>`}
      ${!rows ? html`<p class="dim">Reading the labels</p>` : html`<div class="ax-reg-wrap"><table class="ax-reg"><thead><tr><th>Label on the runs</th><th>Harness</th><th>Model</th><th>Setup</th><th>Trial</th><th>Class</th><th></th></tr></thead><tbody>
        ${rows.map((r) => { const c = classes[r.key], dirty = !!edit[r.label], n = count(r.label);
          return html`<tr key=${r.label} class=${cx((dirty || r.key in cls) && 'is-dirty')}>
            <td class="ax-reg-label"><code>${r.label}</code><small>${plural(n, 'attempt')}${r.guessed ? html` · <em>guessed</em>` : ''}${dirty ? html` · <u>moves ${n}</u>` : ''}</small></td>
            <td><input class="input input--code" aria-label=${`Harness for ${r.label}`} value=${val(r, 'harness')} onInput=${(e) => set(r, 'harness', e.target.value)} /></td>
            <td><input class="input input--code" aria-label=${`Model for ${r.label}`} value=${val(r, 'model')} onInput=${(e) => set(r, 'model', e.target.value)} /></td>
            <td><input class="input input--code" aria-label=${`Setup for ${r.label}`} placeholder="default" value=${val(r, 'setup')} onInput=${(e) => set(r, 'setup', e.target.value)} /></td>
            <td><input type="checkbox" aria-label=${`${r.label} is a trial`} checked=${!!val(r, 'trial')} onChange=${(e) => set(r, 'trial', e.target.checked)} /></td>
            <td class="ax-reg-class"><${Seg} small label=${`Class of ${r.name}`} value=${classOf(r.key)} onChange=${(v) => setClass(r.key, v)} options=${[{ value: '', label: c && !c.set && c.class ? `as read: ${c.class}` : c?.set && c.found ? `as read: ${c.found}` : 'as read', title: c?.why }, 'local', 'commercial']} /></td>
            <td>${!r.guessed && html`<button type="button" class="link" disabled=${busy} title="Forget the correction and read the parts from the label again" onClick=${() => reset(r)}>read again</button>`}</td></tr>`; })}
      </tbody></table></div>`}
      <footer><span role="status">${nName || nClass ? `${[nName && plural(nName, 'label') + ` refiled (${plural(moved, 'attempt')} move)`, nClass && plural(nClass, 'class', 'classes') + ' set'].filter(Boolean).join(' · ')}` : 'Nothing changed yet'}</span>
        <${Btn} disabled=${busy || !(nName || nClass)} onClick=${() => { setEdit({}); setCls({}); }}>Discard<//><${Btn} kind="ink" disabled=${busy || !(nName || nClass)} onClick=${save}>${busy ? 'Saving' : 'Save all changes'}<//></footer>
    </aside></div>`;
}
