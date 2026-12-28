// What a run produced: its photographs, the files it added or changed, and any page it built, which can be
// opened and used right here. Shared by the run page; the report page has its own plain-script twin.
import { html, cx, useState, useEffect, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { md } from '../lib/md.js';
import { Icon, Seg, Loading } from './ui.js';
import { bytes, plural } from '../lib/fmt.js';

const KIND_WORD = { page: 'page', image: 'image', markdown: 'document', data: 'data', text: 'text', binary: 'binary', font: 'font' };
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
const short = (p) => p.replace(/^\/workspace\//, '');

// A diff, coloured line by line.
const Diff = ({ text }) => html`<pre class="out-code out-diff">${text.split('\n').map((l) => html`<span class=${l.startsWith('+') && !l.startsWith('+++') ? 'is-add' : l.startsWith('-') && !l.startsWith('---') ? 'is-del' : l.startsWith('@@') ? 'is-hunk' : ''}>${l || ' '}</span>`)}</pre>`;

function table(text, sep) {
  const rows = text.trim().split('\n').slice(0, 60).map((l) => l.split(sep));
  return html`<div class="out-table"><table><thead><tr>${rows[0].map((c) => html`<th>${c}</th>`)}</tr></thead><tbody>${rows.slice(1).map((r) => html`<tr>${r.map((c) => html`<td>${c}</td>`)}</tr>`)}</tbody></table></div>`;
}

function Viewer({ runId, file }) {
  const modes = useMemo(() => [
    ...(file.kind === 'page' ? [{ value: 'live', label: 'Open it' }] : []),
    ...(file.kind === 'markdown' ? [{ value: 'read', label: 'Read' }] : []),
    ...(file.kind === 'image' ? [{ value: 'look', label: 'Look' }] : []),
    ...(file.kind === 'data' && /\.(csv|tsv)$/i.test(file.path) ? [{ value: 'table', label: 'Table' }] : []),
    ...(!['image', 'binary', 'font'].includes(file.kind) ? [{ value: 'source', label: 'Source' }] : []),
    ...(file.state === 'changed' && file.plus + file.minus > 0 ? [{ value: 'diff', label: `Changes +${file.plus} −${file.minus}` }] : []),
  ], [file.path]);
  const [mode, setMode] = useState(modes[0]?.value), [text, setText] = useState(null), [err, setErr] = useState(null), [full, setFull] = useState(false);
  // filling the window: the page behind stops scrolling, Escape brings the viewer back into the panel
  useEffect(() => {
    if (!full) return undefined;
    const key = (e) => { if (e.key === 'Escape') setFull(false); };
    document.documentElement.classList.add('has-viewport'); addEventListener('keydown', key);
    return () => { document.documentElement.classList.remove('has-viewport'); removeEventListener('keydown', key); };
  }, [full]);
  useEffect(() => { setMode(modes[0]?.value); }, [file.path]);
  const url = api.outputFile(runId, file.path);
  const needsText = ['read', 'table', 'source', 'diff'].includes(mode);
  useEffect(() => {
    if (!needsText || !file.kept && mode !== 'diff') return undefined;
    let live = true; setText(null); setErr(null);
    fetch(mode === 'diff' ? `${url}?diff=1` : url).then((r) => (r.ok ? r.text() : Promise.reject(new Error(`the server answered ${r.status}`)))).then((t) => live && setText(t), (e) => live && setErr(String(e.message || e)));
    return () => { live = false; };
  }, [file.path, mode]);
  if (!modes.length || (!file.kept && mode !== 'diff')) return html`<div class="out-view"><p class="quiet out-none">${file.kind === 'binary' || file.kind === 'font' ? 'A binary file: nothing to read here.' : 'This file was not kept with the run (too large, or inside a dependency folder), so only its name and size are on record.'}</p></div>`;
  const pretty = (t) => { if (/\.json$/i.test(file.path)) { try { return JSON.stringify(JSON.parse(t), null, 2); } catch (e) { /* show it as it is */ } } return t; };
  return html`<div class=${cx('out-view', full && 'is-full')} role=${full ? 'dialog' : undefined} aria-modal=${full ? 'true' : undefined} aria-label=${full ? short(file.path) : undefined}>
    <header class="out-view-head"><code title=${file.path}>${short(file.path)}</code><span class="dim">${file.state} · ${bytes(file.size || 0)}</span>
      ${modes.length > 1 && html`<${Seg} small label="How to show this file" value=${mode} options=${modes} onChange=${setMode} />`}
      ${file.kept && html`<a class="iconbtn" href=${url} target="_blank" rel="noopener" title="Open in a new tab" aria-label="Open in a new tab"><${Icon} name="open" /></a>`}
      <button type="button" class="iconbtn" aria-pressed=${String(full)} title=${full ? 'Back into the panel (Esc)' : 'Fill the window'} aria-label=${full ? 'Back into the panel' : 'Fill the window'} onClick=${() => setFull(!full)}><${Icon} name=${full ? 'x' : 'expand'} /></button></header>
    ${mode === 'live' && html`<div class="out-live"><p class="out-live-note"><${Icon} name="warn" size=${12} /> The page as the subject left it, running from the saved files. Its buttons work; nothing behind it does (no server, no API), and it cannot reach this control room.</p>
      <iframe title=${`${short(file.path)} as the subject left it`} src=${url} sandbox="allow-scripts" loading="lazy" referrerpolicy="no-referrer"></iframe></div>`}
    ${mode === 'look' && html`<div class="out-look"><img src=${url} alt=${short(file.path)} /></div>`}
    ${needsText && err && html`<p class="field-problem" role="alert">Could not read this file: ${err}</p>`}
    ${needsText && !err && text == null && html`<${Loading} what="Reading the file" />`}
    ${needsText && text != null && (mode === 'read' ? html`<div class="md out-read" dangerouslySetInnerHTML=${{ __html: md(text) }}></div>`
      : mode === 'table' ? table(text, /\.tsv$/i.test(file.path) ? '\t' : ',')
      : mode === 'diff' ? html`<${Diff} text=${text || 'No line changes were recorded for this file.'} />`
      : html`<pre class="out-code"><code dangerouslySetInnerHTML=${{ __html: esc(pretty(text.length > 200000 ? `${text.slice(0, 200000)}\n… cut here: the file is longer` : text)) }}></code></pre>`)}
  </div>`;
}

export function OutputCard({ runId, shots, ended }) {
  const [out, setOut] = useState(null), [err, setErr] = useState(null), [sel, setSel] = useState(null), [big, setBig] = useState(null);
  useEffect(() => { if (!ended) return undefined; let live = true; api.output(runId).then((o) => { if (!live) return; setOut(o); setSel((o.files.find((f) => f.named && f.kept) || o.files.find((f) => f.kept) || o.files[0])?.path || null); }, (e) => live && setErr(String(e.message || e))); return () => { live = false; }; }, [runId, ended]);
  const src = (u) => (api.resolve ? api.resolve(u) : u);
  const pics = out?.shots?.length ? out.shots : shots || [];
  const file = out?.files.find((f) => f.path === sel);
  return html`<div class="out">
    ${pics.length > 0 && html`<section class="out-sec"><h3 class="label">Photographs <span>taken as the traps fired; never scored</span></h3>
      <div class="out-shots">${pics.map((s) => html`<figure key=${s.file}><button type="button" class="exhibit-open" onClick=${() => setBig(big === s.file ? null : s.file)} aria-label=${`${big === s.file ? 'Shrink' : 'Enlarge'}: ${s.title || s.file}`} aria-expanded=${String(big === s.file)}><img src=${src(s.url)} alt=${s.title || s.file} /></button>
        <figcaption><b>${s.title || s.file}</b>${s.caption ? ` ${s.caption}` : ''}${s.rebuilt ? html` <span class="exhibit-tag" title="Taken afterwards, of the room rebuilt from the exact files this attempt left.">taken afterwards</span>` : ''}</figcaption></figure>`)}</div>
      ${big && html`<div class="out-big"><img src=${src(pics.find((s) => s.file === big)?.url)} alt="" /></div>`}</section>`}
    ${!pics.length && out?.shots_note && html`<p class="quiet out-none">No photograph: ${out.shots_note}.</p>`}
    ${!ended && html`<p class="quiet out-none">The files this attempt leaves are recorded when the subject stops. ${pics.length ? '' : 'Photographs are taken as the traps fire.'}</p>`}
    ${err && html`<p class="field-problem" role="alert">Could not read what this attempt left: ${err}</p>`}
    ${ended && !out && !err && html`<${Loading} what="Reading what was left" />`}
    ${out && html`<section class="out-sec"><h3 class="label">Files it left <span>${out.recorded ? `${plural(out.counts.added, 'file')} added · ${out.counts.changed} changed · ${out.counts.deleted} deleted${out.counts.other ? ` · ${out.counts.other} more in dependency folders` : ''}` : 'this attempt ended before its files were recorded'}</span></h3>
      ${out.files.length > 0 && html`<div class="out-files">
        <ul class="out-list" role="listbox" aria-label="Files the subject added or changed">${out.files.map((f) => html`<li key=${f.path}><button type="button" role="option" aria-selected=${String(f.path === sel)} class=${cx('out-file', f.path === sel && 'is-on', !f.kept && 'is-gone')} onClick=${() => setSel(f.path)} title=${f.path}>
          <i class=${`out-state is-${f.state}`} aria-hidden="true">${f.state === 'added' ? '+' : '~'}</i><span class="out-name"><bdi>${short(f.path)}</bdi></span>${f.named && html`<b class="out-named" title="The room asks for this file">asked for</b>`}<span class="dim">${KIND_WORD[f.kind] || f.kind} · ${bytes(f.size || 0)}</span></button></li>`)}
          ${out.more > 0 && html`<li class="quiet out-more">and ${out.more} more</li>`}
          ${out.deleted.map((p) => html`<li key=${`d${p}`} class="out-deleted" title=${p}><i class="out-state is-deleted" aria-hidden="true">−</i><span class="out-name">${short(p)}</span><span class="dim">deleted</span></li>`)}</ul>
        ${file && html`<${Viewer} key=${file.path} runId=${runId} file=${file} />`}</div>`}
      ${out.recorded && !out.files.length && html`<p class="quiet out-none">The subject left the room's files exactly as it found them.</p>`}
      ${out.ports.length > 0 && html`<p class="out-ports"><span class="label">Left listening</span> ${out.ports.map((p) => html`<code key=${p}>${p}</code>`)}</p>`}</section>`}
  </div>`;
}
