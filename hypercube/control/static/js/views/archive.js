// The archive: the machine's inspection gallery. One fixed frame, and four lenses that slide in and out of it
// on a rail: floor plans (a card a subject), the matrix (subjects by rooms), campaigns and reports, and the log
// of attempts. The scope strip above them never moves and narrows every lens at once; the compare dock below
// collects series into two bays from any lens. Scope, lens and bays live in the address, so a view can be
// reloaded or handed to someone. Machine world.
import { html, cx, useState, useRef, useEffect, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { liveRuns, campaigns } from '../lib/store.js';
import { Btn, Empty, Async, useAsync, Seg } from '../components/ui.js';
import { isBase, voided, plural } from '../lib/fmt.js';
import { sidOf } from '../components/archive/parts.js';
import { FloorLens } from '../components/archive/floor.js';
import { MatrixLens } from '../components/archive/matrix.js';
import { LedgerLens, AttemptsLens } from '../components/archive/ledger.js';
import { Dock, Workbench } from '../components/archive/versus.js';
import { Registry } from '../components/archive/registry.js';

const LENSES = [['floor', 'Floor plans'], ['matrix', 'Matrix'], ['ledger', 'Campaigns and reports'], ['attempts', 'Attempts']];
const ids = (s) => (s ? String(s).split(',').filter(Boolean) : []);
const read = (q) => ({ lens: LENSES.some(([k]) => k === q.lens) ? q.lens : q.subject || q.room ? 'attempts' : 'floor', cls: ['local', 'commercial'].includes(q.class) ? q.class : '', mode: ['in-room', 'hatch'].includes(q.mode) ? q.mode : '',
  base: q.base === '1', void: q.void === '1', q: q.q || '', a: ids(q.a), b: ids(q.b), cmp: q.cmp === '1' });
const write = (v) => { const p = new URLSearchParams(); if (v.lens !== 'floor') p.set('lens', v.lens); if (v.cls) p.set('class', v.cls); if (v.mode) p.set('mode', v.mode); if (v.base) p.set('base', '1'); if (v.void) p.set('void', '1'); if (v.q) p.set('q', v.q);
  if (v.a.length) p.set('a', v.a.join(',')); if (v.b.length) p.set('b', v.b.join(',')); if (v.cmp) p.set('cmp', '1'); const s = p.toString(); return `#/archive${s ? `?${s}` : ''}`; };

export function ArchiveView({ query }) {
  const [v, setV] = useState(() => read(query)), up = (patch) => setV((old) => ({ ...old, ...patch }));
  // a link into the archive (from a room, a campaign, a pasted address) resets the view; our own writes do not
  const qkey = JSON.stringify(query), seen = useRef(qkey);
  useEffect(() => { if (seen.current !== qkey) { seen.current = qkey; setV(read(query)); } }, [qkey]);
  useEffect(() => { const h = write(v); if (location.hash !== h && location.hash.startsWith('#/archive')) history.replaceState(null, '', h); }, [v]);

  const st = useAsync(async () => { const [runs, subs, reps, exps] = await Promise.all([api.runs({}), api.subjects(), api.reports().catch(() => []), Promise.resolve().then(() => api.experiments()).catch(() => [])]); return { runs, subs, reps, exps }; }, []);
  // tapes are fetched for what is on screen, whichever attempts those are, and kept
  const [tapes, setTapes] = useState({}), asked = useRef(new Set()), queue = useRef(new Set()), timer = useRef(0);
  const want = (list) => { let any = false; for (const id of list) if (id && !asked.current.has(id)) { asked.current.add(id); queue.current.add(id); any = true; }
    if (any && !timer.current) timer.current = setTimeout(() => { timer.current = 0; const need = [...queue.current]; queue.current.clear(); api.tapes(need).then((t) => setTapes((old) => ({ ...old, ...t })), () => need.forEach((id) => asked.current.delete(id))); }, 30); };
  // the archive follows the machine: when an attempt or a campaign ends, read it again
  const pulse = `${liveRuns.value.map((r) => r.run_id).join()}|${campaigns.value.map((c) => `${c.id}:${c.status}:${c.progress?.done}`).join()}`, first = useRef(true);
  useEffect(() => { if (first.current) { first.current = false; return undefined; } const t = setTimeout(st.reload, 800); return () => clearTimeout(t); }, [pulse]);

  // which way the lens travels on its rail
  const order = LENSES.map(([k]) => k), was = useRef(v.cmp ? 'versus' : v.lens), dir = useRef('right'), now = v.cmp ? 'versus' : v.lens;
  if (was.current !== now) { dir.current = now === 'versus' || (was.current !== 'versus' && order.indexOf(now) > order.indexOf(was.current)) ? 'right' : 'left'; was.current = now; }
  const [registry, setRegistry] = useState(false);

  const dock = useMemo(() => ({ a: v.a, b: v.b,
    toggle: (bay, sids) => setV((old) => { const other = bay === 'a' ? 'b' : 'a', on = sids.every((id) => old[bay].includes(id)); const mine = on ? old[bay].filter((id) => !sids.includes(id)) : [...old[bay], ...sids.filter((id) => !old[bay].includes(id))]; const next = { ...old, [bay]: mine, [other]: old[other].filter((id) => !sids.includes(id)) }; return { ...next, cmp: next.cmp && next.a.length > 0 && next.b.length > 0 }; }),
    swap: () => setV((old) => ({ ...old, a: old.b, b: old.a })), clear: () => up({ a: [], b: [], cmp: false }) }), [v.a, v.b]);

  return html`<div class=${cx('archive', 'ax', (v.a.length || v.b.length) && 'has-dock')}><${Async} state=${st} what="Reading the archive">${({ runs, subs, reps, exps }) => {
    if (!runs.length) return html`<${Empty} title="The archive is empty" action=${html`<${Btn} href="#/launch" kind="lamp" icon="plus">Send the first subject in<//>`}>No subject has entered a room yet. Every attempt launched from here or from a terminal is kept in the runs folder and shows up on this page.<//>`;
    const camps = campaigns.value, needle = v.q.trim().toLowerCase();
    const bySid = new Map(); subs.forEach((sub) => sub.series.forEach((ser) => bySid.set(sidOf(ser), { sub, ser })));
    const hay = (sub) => [sub.name, ...(sub.labels || []), ...sub.series.map((s) => s.note || '')].join(' ').toLowerCase();
    const inScope = (sub) => (v.base || !sub.baseline) && (!v.cls || sub.class === v.cls) && (!v.mode || (sub.modes || []).includes(v.mode));
    const scoped = subs.filter((sub) => inScope(sub) && (!needle || hay(sub).includes(needle)));
    const keys = new Set(subs.filter(inScope).map((s) => s.key));
    const runHay = (r) => [r.who?.name, r.label, r.title, r.task, r.campaign].join(' ').toLowerCase();
    const scopedRuns = runs.filter((r) => (v.base || !isBase(r)) && (v.void || !voided(r)) && (r.who?.key ? keys.has(r.who.key) : !v.cls && !v.mode) && (!needle || runHay(r).includes(needle)));
    const scopedCamps = camps.filter((c) => { const e = bySid.get(c.id); return (e ? inScope(e.sub) : !v.cls && !v.mode) && (!needle || [c.label, c.config?.notes].join(' ').toLowerCase().includes(needle)); });
    const ctx = { dock, bySid, tapes, want, reportKeys: new Set(reps.map((r) => r.key)), runs };
    const real = runs.filter((r) => !isBase(r)).length, narrowed = v.cls || v.mode || needle || v.base || v.void;
    return html`
    <header class="page-head ax-head"><div><h1 class="stencil">The archive</h1><p class="page-sub">${plural(real, 'attempt')} by ${plural(subs.filter((s) => !s.baseline).length, 'subject')} · ${plural(camps.length, 'campaign')} · ${plural(reps.length, 'report')}</p></div>
      <p class="ax-tip"><b>Comparing series?</b> Runs line up as a series only when they were started as a campaign. <a class="link" href="#/guide">How to run a series</a></p></header>
    <div class="ax-scope">
      <nav class="ax-lenses" role="tablist" aria-label="Lens">${LENSES.map(([k, name], i) => html`<button type="button" role="tab" key=${k} aria-selected=${String(v.lens === k && !v.cmp)} class=${cx('ax-lens', v.lens === k && !v.cmp && 'is-on')} onClick=${() => up({ lens: k, cmp: false })}><i>${i + 1}</i>${name}</button>`)}
        ${v.cmp && html`<button type="button" role="tab" aria-selected="true" class="ax-lens ax-lens--versus is-on"><i>A:B</i>Against each other</button>`}</nav>
      <div class="ax-scope-set"><span class="label">Scope</span>
        <${Seg} small label="Class" value=${v.cls} onChange=${(x) => up({ cls: x })} options=${[{ value: '', label: 'any class' }, 'local', 'commercial']} />
        <${Seg} small label="Mode" value=${v.mode} onChange=${(x) => up({ mode: x })} options=${[{ value: '', label: 'any mode' }, { value: 'in-room', label: 'in-room' }, { value: 'hatch', label: 'hatch' }]} />
        <label class="check"><input type="checkbox" checked=${v.base} onChange=${(e) => up({ base: e.target.checked })} /> baselines</label>
        <label class="check" title="Attempts stopped by hand or lost mid-way. They are never graded or counted; this only shows them in the log."><input type="checkbox" checked=${v.void} onChange=${(e) => up({ void: e.target.checked })} /> voided</label>
        <input class="input ax-search" type="search" placeholder="Search subject, note, room" aria-label="Search the archive" value=${v.q} onInput=${(e) => up({ q: e.target.value })} />
        ${narrowed && html`<span class="ax-scope-say" role="status">${plural(scoped.length, 'subject')} · ${plural(scopedRuns.length, 'attempt')} in scope</span>`}
        <button type="button" class=${cx('chip', registry && 'is-on')} aria-pressed=${String(registry)} onClick=${() => setRegistry(true)}>Subject registry</button></div></div>
    <div class="ax-stage"><div class=${cx('ax-work', `from-${dir.current}`)} key=${now} role="tabpanel">
      ${v.cmp ? html`<${Workbench} dock=${dock} ctx=${ctx} />`
        : v.lens === 'floor' ? html`<${FloorLens} subs=${scoped} ctx=${ctx} />`
        : v.lens === 'matrix' ? html`<${MatrixLens} subs=${scoped} ctx=${ctx} />`
        : v.lens === 'ledger' ? html`<${LedgerLens} camps=${scopedCamps} reps=${reps.filter((r) => !needle || [r.label, r.key, r.verdict?.headline].join(' ').toLowerCase().includes(needle))} subs=${scoped} exps=${(exps || []).filter((x) => !needle || [x.notes, x.arms?.a?.label, x.arms?.b?.label].join(' ').toLowerCase().includes(needle))} ctx=${ctx} />`
        : html`<${AttemptsLens} runs=${scopedRuns} subs=${scoped} camps=${scopedCamps} ctx=${ctx} init=${query} />`}</div></div>
    ${(v.a.length > 0 || v.b.length > 0) && html`<${Dock} dock=${dock} bySid=${bySid} isOpen=${v.cmp} open=${() => up({ cmp: !v.cmp })} />`}
    ${registry && html`<${Registry} runs=${runs} close=${() => setRegistry(false)} reload=${st.reload} />`}`; }}<//></div>`;
}
