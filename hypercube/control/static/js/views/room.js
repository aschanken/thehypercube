// Room dossier: one task. Its brief, its traps, and every subject's attempt stacked as parallel timelines.
// Room world (light).
import { html, cx, useState, useMemo, useEffect, useRef } from '../lib/h.js';
import { api } from '../lib/api.js';
import { liveRuns, rooms } from '../lib/store.js';
import { md } from '../lib/md.js';
import { TrapDevice } from '../components/traps.js';
import { RoomMark } from '../components/marks.js';
import { Provenance } from '../components/provenance.js';
import { ConsoleDeck } from '../components/console.js';
import { Specimen } from '../components/structure.js';
import { Numeral, Icon, Btn, Async, useAsync, Tape, Outcome, Lamp, Seg, Empty, Stat, Name } from '../components/ui.js';
import { clockStr, score, usd, ago, mins, pct, isBase, voided, outcome, plural, FAILURE } from '../lib/fmt.js';

const hasShots = (t) => (Array.isArray(t.ui_shots) ? t.ui_shots.length > 0 : !!t.ui_shots);

// Every attempt on one time scale, beside a console. Running the pointer along an attempt's tape puts that
// attempt's terminal on the monitor at that moment; the amber line on the tape is where the monitor is.
function Timelines({ runs, tapes, budget }) {
  const [sort, setSort] = useState('score');
  const subj = runs.filter((r) => !isBase(r));
  const span = Math.max(60, ...subj.map((r) => r.agent_s)) * 1.03;
  const rows = subj.slice().sort(sort === 'score' ? (a, b) => (b.score ?? 2) - (a.score ?? 2) || a.agent_s - b.agent_s : sort === 'time' ? (a, b) => a.agent_s - b.agent_s : (a, b) => b.started.localeCompare(a.started));
  const [sel, setSel] = useState(null), want = useRef({ id: null, t: null }), clock = useRef(null), cursor = useRef(null), settle = useRef(0);
  useEffect(() => () => clearTimeout(settle.current), []);
  if (!subj.length) return html`<${Empty} title="No subject has entered this room">Only the baselines have run here. Send one in from the launch bay.<//>`;
  const on = subj.find((r) => r.run_id === sel) || rows[0];
  const step = span > 1500 ? 600 : span > 600 ? 300 : 120;
  // the pointer over a tape: seconds on the shared scale, held to the length of that attempt
  const over = (r) => (e) => {
    if (e.pointerType === 'touch') return;
    const box = e.currentTarget.getBoundingClientRect();
    const t = Math.min(Math.max(1, r.agent_s), Math.max(0, ((e.clientX - box.left) / box.width) * span));
    want.current = { id: r.run_id, t };
    if (r.run_id === on.run_id) { clock.current?.seek(t); return; }
    clearTimeout(settle.current);                                  // crossing rows on the way somewhere else is not a choice
    settle.current = setTimeout(() => setSel(want.current.id), 90);
  };
  const bind = (c) => { clock.current = c; if (c && want.current.id === on.run_id && want.current.t != null) c.seek(want.current.t); };
  const place = (t) => { if (cursor.current) { cursor.current.style.left = `${Math.min(100, ((t ?? 0) / span) * 100)}%`; cursor.current.hidden = t == null; } };
  return html`<div class="timelines">
    <div class="timelines-head"><span class="label">Parallel timelines</span><span class="quiet">${plural(subj.length, 'attempt')} on one time scale</span>
      <${Seg} small label="Order" value=${sort} options=${[{ value: 'score', label: 'best first' }, { value: 'time', label: 'fastest' }, { value: 'recent', label: 'latest' }]} onChange=${setSort} /></div>
    <div class="timelines-body">
      <div class="timelines-main">
        <ol class="timelines-list">${rows.map((r) => html`<li key=${r.run_id} class=${cx('tl', r.live && 'is-live', r.run_id === on.run_id && 'is-on')}>
          <a class="tl-who" href=${`#/run/${r.run_id}`} title=${`${r.label}: open this attempt`}><b><${Name} text=${r.label} tail=${16} title=${false} /></b><span class="dim">${ago(r.started)}${r.mode ? ` · ${r.mode}` : ''}</span></a>
          <a class="tl-tape" href=${`#/run/${r.run_id}?replay=1`} title="Replay this attempt" onPointerMove=${over(r)} onPointerEnter=${over(r)} onFocus=${() => setSel(r.run_id)}
            onClick=${(e) => { if (r.run_id !== on.run_id && matchMedia("(hover: none)").matches) { e.preventDefault(); setSel(r.run_id); } }}>
            <${Tape} tape=${tapes[r.run_id]} span=${span} lanes=${3} />${r.run_id === on.run_id && html`<i class="tl-cursor" ref=${cursor} hidden aria-hidden="true"></i>`}</a>
          <span class="tl-out"><${Outcome} run=${r} /></span><span class="tl-num">${clockStr(r.agent_s)}</span><span class="tl-num">${r.commands} cmd</span><span class="tl-num">${usd(r.cost_usd)}</span>
          ${r.live ? html`<span class="tl-left"></span>` : html`<a class="tl-left" href=${`#/run/${r.run_id}?tab=output`} title="What this attempt left: its files, pages and photographs" aria-label=${`What ${r.label} left`}><${Icon} name="file" size=${14} /></a>`}</li>`)}</ol>
        <div class="tl-rule" aria-hidden="true"><div class="timelines-axis">${Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => html`<span style=${`left:${((i * step) / span) * 100}%`}>${(i * step) / 60}</span>`)}<em>min</em></div></div>
        <p class="timelines-hint quiet"><span class="tl-hint-mark" aria-hidden="true"></span>Run the pointer along a tape to see that attempt's console at that moment.</p>
      </div>
      <div class="timelines-scope"><${ConsoleDeck} key=${on.run_id} id=${on.run_id} compact heading=${on.label} sub=${ago(on.started)} span=${Math.max(1, on.agent_s || 1)} marks=${tapes[on.run_id]}
        startAt=${want.current.id === on.run_id ? want.current.t : undefined} bind=${bind} onCursor=${place} />
        <div class="timelines-scope-who"><span class="label">On the monitor</span><a class="link" href=${`#/run/${on.run_id}`} title=${on.label}><b><${Name} text=${on.label} title=${false} /></b></a><${Outcome} run=${on} /><a class="timelines-scope-left" href=${`#/run/${on.run_id}?tab=output`}>what it left</a></div></div>
    </div>
  </div>`;
}

// What each attempt built: every attempt's photographs, cleared or not, and for the ones with none, why.
function Built({ t }) {
  const [show, setShow] = useState('all'), [open, setOpen] = useState(null), [more, setMore] = useState(false);
  const shots = t.shots || {}, notes = t.shots_notes || {};
  const src = (u) => (api.resolve ? api.resolve(u) : u);
  const all = t.runs.filter((r) => !r.live && (shots[r.run_id]?.length || notes[r.run_id]));
  const seen = all.filter((r) => shots[r.run_id]?.length && (show === 'all' || (show === 'pass') === !!r.passed));
  const blind = all.filter((r) => !shots[r.run_id]?.length && r.agent?.adapter !== 'noop');
  const rows = more ? seen : seen.slice(0, 6);
  const flat = rows.flatMap((r) => shots[r.run_id].map((x) => ({ ...x, run: r })));
  const at = open == null ? -1 : flat.findIndex((x) => x.run.run_id === open.run && x.file === open.file), cur = flat[at];
  useEffect(() => {
    if (!cur) return undefined;
    const key = (e) => { if (e.key === 'Escape') setOpen(null); const n = flat[at + (e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0)]; if (n && n !== cur) setOpen({ run: n.run.run_id, file: n.file }); };
    addEventListener('keydown', key); return () => removeEventListener('keydown', key);
  }, [at, flat.length]);
  const n = all.filter((r) => shots[r.run_id]?.length).length;
  return html`<section class="panel built" aria-label="What each attempt built">
    <header class="panel-head"><h2 class="label">What they built</h2><span class="quiet">${n ? `${plural(n, 'attempt')} photographed at grading · never scored` : 'photographed at grading, never scored'}</span>
      ${n > 1 && html`<${Seg} small label="Show" value=${show} options=${[{ value: 'all', label: 'every attempt' }, { value: 'pass', label: 'cleared' }, { value: 'fail', label: 'sealed' }]} onChange=${setShow} />`}</header>
    ${!n && html`<p class="quiet">No attempt in this room has been photographed yet. Every new attempt is, as its traps fire.</p>`}
    ${n > 0 && !seen.length && html`<p class="quiet">No ${show === 'pass' ? 'cleared' : 'sealed'} attempt has photographs.</p>`}
    <ol class="exhibits">${rows.map((r) => html`<li key=${r.run_id} class=${cx('exhibit', r.passed ? 'is-pass' : 'is-fail')}>
      <header class="exhibit-head"><${Outcome} run=${r} /><a href=${`#/run/${r.run_id}`}><b>${r.label}</b></a><span class="exhibit-meta">${ago(r.started)}${isBase(r) ? ' · baseline' : ''}${shots[r.run_id].some((x) => x.rebuilt) ? html` · <span title="This attempt ended without photographs. These were taken afterwards, of the room rebuilt from the exact files the attempt left.">photographed afterwards</span>` : ''}</span></header>
      <div class="exhibit-frames">${shots[r.run_id].map((x) => html`<figure key=${x.file}>
        <button type="button" class="exhibit-open" onClick=${() => setOpen({ run: r.run_id, file: x.file })} aria-label=${`Enlarge: ${x.title || x.file}, by ${r.label}`}><img loading="lazy" src=${src(x.url)} width=${x.width} height=${x.height} alt=${`${x.title || x.file}, by ${r.label}`} /></button>
        <figcaption>${x.title || x.file}</figcaption></figure>`)}</div></li>`)}</ol>
    ${seen.length > rows.length && html`<button type="button" class="link built-more" onClick=${() => setMore(true)}>Show the other ${plural(seen.length - rows.length, 'attempt')}</button>`}
    ${blind.length > 0 && html`<details class="built-blind"><summary>${plural(blind.length, 'attempt')} without a photograph</summary><ul>${blind.map((r) => html`<li key=${r.run_id}><a href=${`#/run/${r.run_id}`}><b>${r.label}</b></a> <span class="dim">${ago(r.started)}</span><span>${notes[r.run_id]}</span></li>`)}</ul></details>`}
    ${cur && html`<div class="lightbox" role="dialog" aria-modal="true" aria-label=${`${cur.title || cur.file}, by ${cur.run.label}`} onClick=${(e) => { if (e.target === e.currentTarget) setOpen(null); }}>
      <figure><img src=${src(cur.url)} alt=${`${cur.title || cur.file}, by ${cur.run.label}`} />
        <figcaption><span><b>${cur.run.label}</b> · ${cur.title || cur.file}${cur.caption ? html`<i>${cur.caption}</i>` : ''}</span>
          <span class="lightbox-ctl"><span class="dim">${at + 1} / ${flat.length}</span>
            <button type="button" class="link" disabled=${at <= 0} onClick=${() => setOpen({ run: flat[at - 1].run.run_id, file: flat[at - 1].file })}>Previous</button>
            <button type="button" class="link" disabled=${at >= flat.length - 1} onClick=${() => setOpen({ run: flat[at + 1].run.run_id, file: flat[at + 1].file })}>Next</button>
            <a class="link" href=${`#/run/${cur.run.run_id}`}>Open the attempt</a>
            <button type="button" class="link" onClick=${() => setOpen(null)} ref=${(el) => el && el.focus()}>Close</button></span></figcaption></figure></div>`}
  </section>`;
}

// Failure anatomy: of the graded attempts in view, how many cleared and how the rest ended, on one bar, and the
// trap that springs most. Cleared is solid, every ending is hollow; the words carry which is which.
function Anatomy({ runs, checks }) {
  const done = runs.filter((r) => !isBase(r) && !r.live && !voided(r) && r.passed != null);
  if (!done.length) return null;
  const sealed = done.filter((r) => !r.passed), by = {};
  sealed.forEach((r) => { const k = r.failure_class || 'unclassed'; by[k] = (by[k] || 0) + 1; });
  const ends = Object.entries(by).sort((a, b) => b[1] - a[1]);
  const kill = checks.map((c) => ({ c, n: done.filter((r) => ['disarmed', 'sprung'].includes(r.traps?.[c.id])).length, sprung: done.filter((r) => r.traps?.[c.id] === 'sprung').length })).filter((x) => x.sprung).sort((a, b) => b.sprung / b.n - a.sprung / a.n || b.sprung - a.sprung)[0];
  return html`<div class="anat" aria-label="Failure anatomy">
    <div class="anat-bar" role="img" aria-label=${`${done.length - sealed.length} of ${done.length} attempts cleared`}>${done.length > sealed.length && html`<i class="is-pass" style=${`flex:${done.length - sealed.length}`}></i>`}${ends.map(([k, n], i) => html`<i key=${k} class=${`is-end is-end-${i % 3}`} style=${`flex:${n}`} title=${`${FAILURE[k] || k}: ${n}`}></i>`)}</div>
    <ul class="anat-key"><li><b>${done.length - sealed.length}</b> cleared</li>${ends.map(([k, n], i) => html`<li key=${k}><i class=${`is-end-${i % 3}`}></i><b>${n}</b> ${FAILURE[k] || k}</li>`)}</ul>
    ${kill && html`<p class="anat-kill"><span class="label">Springs most</span> <b>${kill.c.title}</b>${kill.c.required ? html` <span class="trap-tag trap-tag--lethal">lethal</span>` : ''} sprang in ${kill.sprung} of ${plural(kill.n, 'attempt')} it fired on.</p>`}</div>`;
}

export function RoomView({ id }) {
  const st = useAsync(async () => {
    const t = await api.task(id), tapes = await api.tapes(t.runs.map((r) => r.run_id));
    return { t, tapes };
  }, [id]);
  const [whole, setWhole] = useState(false), [cls, setCls] = useState(''), [mode, setMode] = useState('');
  return html`<div class="chamber roomview"><${Async} state=${st} what="Opening the dossier">${({ t, tapes }) => {
    // who is in view: the timelines, the best times and the anatomy all follow it, so local models are not
    // read against a wall of commercial ones, nor in-room attempts against hatch ones
    const inView = (r) => (!cls || r.provider?.class === cls) && (!mode || r.mode === mode), seenRuns = t.runs.filter((r) => isBase(r) || inView(r));
    const everyone = t.runs.filter((r) => !isBase(r)), has = (f) => everyone.some(f);
    const subj = seenRuns.filter((r) => !isBase(r) && !r.live), live = liveRuns.value.find((r) => r.task === id);
    const ref = t.runs.find((r) => r.agent.adapter === 'reference'), noop = t.runs.find((r) => r.agent.adapter === 'noop');
    const best = subj.filter((r) => r.passed).sort((a, b) => a.agent_s - b.agent_s).slice(0, 3);
    const lethal = t.checks.filter((c) => c.required).length, pts = t.checks.reduce((a, c) => a + (c.weight || 0), 0);
    // each trap's record: the graded attempts in view that say what their traps did, oldest first. When the view is
    // narrowed the figures beside the marks are counted from those attempts; otherwise they are the room's own.
    const fired = subj.filter((r) => !voided(r) && r.traps).sort((a, b) => String(a.started).localeCompare(String(b.started))), whose = (cls || mode) && fired.length;
    const no = rooms.value.find((r) => r.id === t.id)?.designation || String(t.room ?? '').padStart(2, '0');
    const statOf = (c) => { const f = fired.filter((r) => ['disarmed', 'sprung'].includes(r.traps[c.id])); return { attempts: f.length, passed: f.filter((r) => r.traps[c.id] === 'disarmed').length }; };
    return html`
    <section class="dossier-file" aria-label="The room's file">
      <div class="dossier-tabrow"><a class="run-back" href="#/" aria-label="Back to the structure"><${Icon} name="back" /></a>
        <p class="dossier-tab"><b>Room ${no}</b><span>${t.category}</span><span>${t.difficulty}</span><span>v${t.version}</span></p></div>
      <header class="dossier-head">
        <${Numeral} roll n=${no} class="numeral--hero" />
        <div class="dossier-id"><h1 class="wraps">${t.title}${t.provenance?.origin === 'added' && html`<span class="dossier-marks"><${RoomMark} prov=${t.provenance} word /></span>`}</h1><p class="dossier-sum">${t.summary}</p>
          <div class="dossier-actions">${live && html`<${Btn} href=${`#/run/${live.run_id}`} kind="lamp"><${Lamp} state="live" pulse /> Occupied: watch<//>`}<${Btn} href=${`#/launch?room=${t.id}`} icon="arrow">Send a subject in<//></div></div>
        <${Specimen} id=${t.id} label=${no} state=${live ? 'live' : t.record.attempts ? (t.record.passes ? 'pass' : 'fail') : 'off'} />
      </header>
      <div class="dossier-facts">
        <${Stat} label="Cleared" value=${t.record.attempts ? t.record.passes : '–'} unit=${t.record.attempts ? `/ ${t.record.attempts}` : ''} sub=${t.record.attempts ? plural(t.record.subjects, 'subject') : 'no subject has been in'} />
        <${Stat} label="The clock" value=${t.limits.timeout_minutes} unit="min" sub=${`${t.limits.max_commands} commands`} />
        <${Stat} label="To clear" value=${score(t.pass_threshold)} sub=${`${lethal} lethal · ${pts} points`} />
        <${Stat} label="Sandbox" value=${t.resources.cpus} unit="cpu" sub=${`${t.resources.memory} · ${t.network.mode}`} />
        <${Stat} label="Baselines" value=${ref ? score(ref.score) : '–'} sub=${`reference · doing nothing scores ${noop ? score(noop.score) : '–'}`} />
      </div>
    </section>
    <${Provenance} t=${t} />
    <div class="dossier-grid">
      <section class="panel brief" aria-label="The brief">
        <header class="panel-head"><h2 class="label">The brief</h2><span class="quiet">what the subject is told, verbatim</span></header>
        <div class=${cx('md', !whole && 'md--clamp')} dangerouslySetInnerHTML=${{ __html: md(t.prompt) }}></div>
        <button type="button" class="link brief-more" onClick=${() => setWhole(!whole)}>${whole ? 'Fold the brief' : 'Read the whole brief'}</button>
      </section>
      <section class="panel" aria-label="Traps">
        <header class="panel-head"><h2 class="label">Traps</h2><span class="quiet">${t.checks.length} devices · the subject never sees these</span></header>
        <${Anatomy} runs=${seenRuns} checks=${t.checks} />
        ${t.private_output && html`<p class="private-note"><${Icon} name="lock" size=${14} /><span><b>Private room.</b> On this machine, which is yours, every command and its output is shown in the live view and on run pages. In a report, in the exported file and to the Warden, each action is reduced to its kind, timing and exit code. <a class="link" href=${t.runs[0] ? `#/run/${t.runs[0].run_id}` : '#/archive'}>What you see here</a> is not what a report shows.</span></p>`}
        <ul class="traps traps--dossier">${t.checks.map((c, i) => html`<${TrapDevice} key=${c.id} c=${c} state="armed" order=${i} stat=${whose ? statOf(c) : t.record.check_stats?.[c.id]} marks=${fired.map((r) => ({ s: r.traps[c.id], run: r }))} />`)}</ul>
        <p class="trap-rec-key quiet">${fired.length ? html`<span>One mark an attempt, oldest first:</span>` : html`<span>Over every graded attempt:</span>`}<span><i class="is-disarmed"></i> disarmed</span><span><i class="is-sprung"></i> sprung.</span>${fired.length > 0 && html`<span>A mark opens its attempt.</span>`}<span>Point at a device and its jaws part on what it has done.</span></p>
        <p class="trap-key"><span><b class="trap-tag trap-tag--lethal">lethal</b> required: springs, and the room is sealed</span><span><b class="trap-tag">30</b> points toward the score</span><span><b class="trap-tag trap-tag--penalty">×0.5</b> penalty: scales the score down</span></p>
      </section>
    </div>
    ${everyone.length > 0 && html`<div class="roomscope" role="group" aria-label="Whose attempts are shown"><span class="label">In view</span>
      <${Seg} small label="Class" value=${cls} onChange=${setCls} options=${[{ value: '', label: 'everyone' }, { value: 'local', label: 'local', disabled: !has((r) => r.provider?.class === 'local') }, { value: 'commercial', label: 'commercial', disabled: !has((r) => r.provider?.class === 'commercial') }]} />
      <${Seg} small label="Mode" value=${mode} onChange=${setMode} options=${[{ value: '', label: 'any mode' }, { value: 'in-room', label: 'in-room', disabled: !has((r) => r.mode === 'in-room') }, { value: 'hatch', label: 'hatch', disabled: !has((r) => r.mode === 'hatch') }]} />
      <span class="quiet">${cls || mode ? `${plural(seenRuns.filter((r) => !isBase(r)).length, 'attempt')} of ${everyone.length} · the anatomy, the timelines and the best times follow` : `all ${plural(everyone.length, 'attempt')}`}</span></div>`}
    <section class="panel" aria-label="Attempts"><${Timelines} runs=${seenRuns} tapes=${tapes} budget=${t.limits.timeout_minutes * 60} /></section>
    <div class="dossier-low">
      <section class="panel" aria-label="Best times"><header class="panel-head"><h2 class="label">Best times</h2><span class="quiet">cleared attempts only</span></header>
        ${best.length ? html`<ol class="podium">${best.map((r, i) => html`<li><span class="podium-n">${i + 1}</span><a class="wraps" href=${`#/run/${r.run_id}`}><b>${r.label}</b></a><span class="podium-t">${clockStr(r.agent_s)}</span><span class="dim">${r.commands} commands · ${usd(r.cost_usd)}</span></li>`)}</ol>` : html`<p class="quiet">No subject has cleared this room yet.</p>`}
      </section>
    </div>
    ${hasShots(t) && html`<${Built} t=${t} />`}`; }}<//></div>`;
}
