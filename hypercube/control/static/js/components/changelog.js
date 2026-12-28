// The version stamp beside the mark, and the changelog it opens: one entry per merged pull request, read from
// changelog.json (the same file the tests hold the package version to).
import { html, cx, useState, useEffect } from '../lib/h.js';
import { Icon } from './ui.js';

let cache = null;
const load = () => (cache ||= fetch('changelog.json', { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`the server answered ${r.status}`)))).catch((e) => { cache = null; throw e; }));
const day = (d) => new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' });

export function Version() {
  const [log, setLog] = useState(null), [err, setErr] = useState(null), [open, setOpen] = useState(false);
  useEffect(() => { load().then(setLog, (e) => setErr(String(e.message || e))); }, []);
  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === 'Escape') setOpen(false); };
    document.documentElement.classList.add('has-viewport'); addEventListener('keydown', key);
    return () => { document.documentElement.classList.remove('has-viewport'); removeEventListener('keydown', key); };
  }, [open]);
  const entries = log?.entries || [], v = entries[0]?.version;
  if (!v && !err) return null;
  const days = []; entries.forEach((e) => { const last = days[days.length - 1]; if (last && last.date === e.date) last.items.push(e); else days.push({ date: e.date, items: [e] }); });
  return html`<button type="button" class="ver" aria-haspopup="dialog" title="What changed, version by version" onClick=${() => setOpen(true)}>${v ? `v${v}` : 'v?'}</button>
    ${open && html`<div class="changelog" role="dialog" aria-modal="true" aria-label="Changelog" onClick=${(e) => { if (e.target === e.currentTarget) setOpen(false); }}>
      <div class="changelog-frame">
        <header class="changelog-head"><div><p class="label">TheHypercube</p><h2>Changelog</h2></div><b class="changelog-now">${v ? `v${v}` : ''}</b>
          <button type="button" class="iconbtn" aria-label="Close" onClick=${() => setOpen(false)} ref=${(el) => el && el.focus()}><${Icon} name="x" /></button></header>
        <div class="changelog-body">
          ${err && html`<p class="field-problem" role="alert">Could not read the changelog: ${err}</p>`}
          ${days.map((d) => html`<section key=${d.date}><h3 class="label">${day(d.date)}</h3>
            <ol>${d.items.map((e, i) => html`<li key=${e.version} class=${cx('changelog-item', e === entries[0] && 'is-now')}>
              <b class="changelog-v">${e.version}</b><span class=${`changelog-kind is-${e.kind}`}>${e.kind === 'fix' ? 'fix' : 'new'}</span>
              <span class="changelog-title">${e.title}</span>${e.pr ? html`<span class="changelog-pr">#${e.pr}</span>` : ''}</li>`)}</ol></section>`)}
          ${log?.scheme && html`<p class="quiet changelog-scheme">${log.scheme}</p>`}
        </div></div></div>`}`;
}
