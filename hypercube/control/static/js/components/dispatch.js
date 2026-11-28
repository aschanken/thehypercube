// Quick dispatch: one bar that goes anywhere. Press / or Ctrl+K (⌘K), type a room's number or a few letters of
// a room, a subject, a campaign or a report, and Enter. Rooms and campaigns are already in memory; subjects and
// reports are read the first time the bar opens. It belongs to the machine, so it is dark in both worlds.
import { html, cx, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, campaigns, liveRuns } from '../lib/store.js';
import { Icon } from './ui.js';
import { ago } from '../lib/fmt.js';

const PLACES = [['The cube', '#/', 'home'], ['The archive: floor plans', '#/archive', 'archive'], ['The archive: matrix', '#/archive?lens=matrix', 'archive'], ['The archive: campaigns and reports', '#/archive?lens=ledger', 'archive'], ['The archive: attempts', '#/archive?lens=attempts', 'archive'], ['Launch bay', '#/launch', 'launch'], ['Guide', '#/guide', 'guide']];

export function Dispatch() {
  const [open, setOpen] = useState(false), [q, setQ] = useState(''), [at, setAt] = useState(0), [far, setFar] = useState({ subs: [], reps: [] });
  const input = useRef(), list = useRef(), loaded = useRef(false);
  useEffect(() => {
    const key = (e) => { const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
      if ((e.key === 'k' && (e.metaKey || e.ctrlKey)) || (e.key === '/' && !typing && !e.metaKey && !e.ctrlKey && !e.altKey)) { e.preventDefault(); setOpen(true); } };
    addEventListener('keydown', key); return () => removeEventListener('keydown', key);
  }, []);
  useEffect(() => { if (!open) return; setQ(''); setAt(0); input.current?.focus(); if (!loaded.current) { loaded.current = true; Promise.all([api.subjects().catch(() => []), api.reports().catch(() => [])]).then(([subs, reps]) => setFar({ subs, reps })); } }, [open]);
  const items = useMemo(() => {
    if (!open) return [];
    const out = [];
    liveRuns.value.forEach((r) => out.push({ kind: 'live', name: `${r.label || r.subject} in room ${rooms.value.find((x) => x.id === r.task)?.designation || ''}`, sub: r.title, href: `#/run/${r.run_id}`, hay: `live now ${r.label} ${r.task}` }));
    rooms.value.forEach((r) => out.push({ kind: 'room', code: r.designation, name: r.title, sub: `${r.category} · ${r.record?.passes ?? 0}/${r.record?.attempts ?? 0} cleared`, href: `#/room/${r.id}`, hay: `${r.designation} room ${r.id} ${r.title} ${r.category}` }));
    far.subs.filter((s) => !s.baseline).forEach((s) => out.push({ kind: 'subject', name: s.model, sub: [s.harness, ...s.setup].join(' · '), href: `#/archive?q=${encodeURIComponent(s.model)}`, hay: `subject ${s.name} ${(s.labels || []).join(' ')}` }));
    campaigns.value.forEach((c) => out.push({ kind: 'campaign', name: c.label, sub: `${c.status} · ${c.progress?.passed ?? 0}/${c.progress?.total ?? 0} · ${ago(c.ended || c.started || c.created)}${c.config?.notes ? ' · ' + c.config.notes : ''}`, href: `#/campaign/${c.id}`, hay: `campaign ${c.label} ${c.id} ${c.config?.notes || ''}` }));
    far.reps.forEach((r) => out.push({ kind: 'report', name: r.label || r.key, sub: `${r.verdict?.headline || 'figures only'} · ${ago(r.generated)}`, href: `#/report/${r.key}`, hay: `report ${r.label} ${r.key} ${r.verdict?.headline || ''}` }));
    PLACES.forEach(([name, href]) => out.push({ kind: 'place', name, sub: '', href, hay: `go ${name}` }));
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return out.filter((x) => x.kind === 'live' || x.kind === 'room' || x.kind === 'place');
    const num = /^\d{1,2}$/.test(q.trim()) ? q.trim().padStart(2, '0') : null;
    return out.filter((x) => words.every((w) => x.hay.toLowerCase().includes(w)) || (num && x.code === num)).sort((x, y) => (y.code === num) - (x.code === num)).slice(0, 40);
  }, [open, q, far, campaigns.value, rooms.value, liveRuns.value]);
  useEffect(() => { list.current?.querySelector('.is-at')?.scrollIntoView({ block: 'nearest' }); }, [at]);
  if (!open) return null;
  const go = (it) => { if (!it) return; setOpen(false); location.hash = it.href.slice(1); };
  const key = (e) => { if (e.key === 'Escape') setOpen(false); else if (e.key === 'ArrowDown') { e.preventDefault(); setAt((i) => Math.min(items.length - 1, i + 1)); } else if (e.key === 'ArrowUp') { e.preventDefault(); setAt((i) => Math.max(0, i - 1)); } else if (e.key === 'Enter') { e.preventDefault(); go(items[at]); } };
  return html`<div class="qd-shade" onMouseDown=${(e) => e.target === e.currentTarget && setOpen(false)}>
    <div class="qd" role="dialog" aria-label="Quick dispatch">
      <div class="qd-in"><${Icon} name="arrow" /><input ref=${input} class="qd-input" type="text" role="combobox" aria-expanded="true" aria-controls="qd-list" aria-autocomplete="list" autocomplete="off" spellcheck=${false} placeholder="A room number, a subject, a campaign, a report" value=${q} onInput=${(e) => { setQ(e.target.value); setAt(0); }} onKeyDown=${key} /><kbd>esc</kbd></div>
      <ol class="qd-list" id="qd-list" role="listbox" ref=${list}>${items.map((it, i) => html`<li key=${it.kind + it.href} role="option" aria-selected=${String(i === at)} class=${cx('qd-item', i === at && 'is-at', `qd-item--${it.kind}`)} onMouseMove=${() => i !== at && setAt(i)} onMouseDown=${(e) => { e.preventDefault(); go(it); }}>
        <span class="qd-kind">${it.kind === 'live' ? 'live' : it.kind}</span>${it.code && html`<b class="qd-code">${it.code}</b>`}<span class="qd-name">${it.name}</span><span class="qd-sub">${it.sub}</span></li>`)}
        ${!items.length && html`<li class="qd-none">Nothing by that name. Try a room number, or part of a subject's or a campaign's name.</li>`}</ol>
      <footer class="qd-foot"><span><kbd>↑</kbd><kbd>↓</kbd> to move</span><span><kbd>enter</kbd> to go</span><span><kbd>/</kbd> or <kbd>ctrl K</kbd> opens this from anywhere</span></footer>
    </div></div>`;
}
