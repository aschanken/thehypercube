// Room dossier: one task. Its brief, its traps, and every subject's attempt stacked as parallel timelines.
// Room world (light).
import { html, cx, useState, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { liveRuns, rooms } from '../lib/store.js';
import { md } from '../lib/md.js';
import { TrapDevice } from '../components/traps.js';
import { Numeral, Icon, Btn, Async, useAsync, Tape, Outcome, Lamp, Seg, Empty, Stat } from '../components/ui.js';
import { clockStr, score, usd, ago, mins, pct, isBase, voided, outcome, plural } from '../lib/fmt.js';

const hasShots = (t) => (Array.isArray(t.ui_shots) ? t.ui_shots.length > 0 : !!t.ui_shots);

function Timelines({ runs, tapes, budget }) {
  const [sort, setSort] = useState('score');
  const subj = runs.filter((r) => !isBase(r));
  const span = Math.max(60, ...subj.map((r) => r.agent_s)) * 1.03;
  const rows = subj.slice().sort(sort === 'score' ? (a, b) => (b.score ?? 2) - (a.score ?? 2) || a.agent_s - b.agent_s : sort === 'time' ? (a, b) => a.agent_s - b.agent_s : (a, b) => b.started.localeCompare(a.started));
  if (!subj.length) return html`<${Empty} title="No subject has entered this room">Only the baselines have run here. Send one in from the launch bay.<//>`;
  const step = span > 1500 ? 600 : span > 600 ? 300 : 120;
  return html`<div class="timelines">
    <div class="timelines-head"><span class="label">Parallel timelines</span><span class="quiet">${plural(subj.length, 'attempt')} on one time scale</span>
      <${Seg} small label="Order" value=${sort} options=${[{ value: 'score', label: 'best first' }, { value: 'time', label: 'fastest' }, { value: 'recent', label: 'latest' }]} onChange=${setSort} /></div>
    <ol class="timelines-list">${rows.map((r, i) => html`<li key=${r.run_id} class=${cx('tl', r.live && 'is-live')}>
      <a class="tl-who" href=${`#/run/${r.run_id}`}><b>${r.label}</b><span class="dim">${ago(r.started)}</span></a>
      <a class="tl-tape" href=${`#/run/${r.run_id}?replay=1`} title="Replay this attempt"><${Tape} tape=${tapes[r.run_id]} span=${span} lanes=${3} /></a>
      <span class="tl-out"><${Outcome} run=${r} /></span><span class="tl-num">${clockStr(r.agent_s)}</span><span class="tl-num">${r.commands} cmd</span><span class="tl-num">${usd(r.cost_usd)}</span></li>`)}</ol>
    <div class="timelines-axis" aria-hidden="true">${Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => html`<span style=${`left:${((i * step) / span) * 100}%`}>${(i * step) / 60}</span>`)}<em>min</em></div>
  </div>`;
}

export function RoomView({ id }) {
  const st = useAsync(async () => {
    const t = await api.task(id), tapes = await api.tapes(t.runs.map((r) => r.run_id));
    const shown = hasShots(t) ? t.runs.filter((r) => r.passed && !isBase(r) && !voided(r)).slice(0, 3) : [];
    const shots = (await Promise.all(shown.map((r) => api.run(r.run_id).then((d) => (d.shots.length ? { ...d.shots[d.shots.length - 1], run: r } : null)).catch(() => null)))).filter(Boolean);
    return { t, tapes, shots };
  }, [id]);
  const [whole, setWhole] = useState(false);
  return html`<div class="chamber roomview"><${Async} state=${st} what="Opening the dossier">${({ t, tapes, shots }) => {
    const subj = t.runs.filter((r) => !isBase(r) && !r.live), live = liveRuns.value.find((r) => r.task === id);
    const ref = t.runs.find((r) => r.agent.adapter === 'reference'), noop = t.runs.find((r) => r.agent.adapter === 'noop');
    const best = subj.filter((r) => r.passed).sort((a, b) => a.agent_s - b.agent_s).slice(0, 3);
    const lethal = t.checks.filter((c) => c.required).length, pts = t.checks.reduce((a, c) => a + (c.weight || 0), 0);
    return html`
    <header class="dossier-head">
      <a class="run-back" href="#/" aria-label="Back to the structure"><${Icon} name="back" /></a>
      <${Numeral} n=${rooms.value.find((r) => r.id === t.id)?.designation || String(t.room ?? '').padStart(2, '0')} class="numeral--hero" />
      <div class="dossier-id"><p class="label">Room ${rooms.value.find((r) => r.id === t.id)?.designation || String(t.room ?? '').padStart(2, '0')} · ${t.category} · ${t.difficulty} · v${t.version}</p><h1>${t.title}</h1><p class="dossier-sum">${t.summary}</p></div>
      <div class="dossier-actions">${live && html`<${Btn} href=${`#/run/${live.run_id}`} kind="lamp"><${Lamp} state="live" pulse /> Occupied: watch<//>`}<${Btn} href=${`#/launch?room=${t.id}`} icon="arrow">Send a subject in<//></div>
    </header>
    <div class="dossier-facts">
      <${Stat} label="Cleared" value=${t.record.attempts ? t.record.passes : '–'} unit=${t.record.attempts ? `/ ${t.record.attempts}` : ''} sub=${t.record.attempts ? plural(t.record.subjects, 'subject') : 'no subject has been in'} />
      <${Stat} label="The clock" value=${t.limits.timeout_minutes} unit="min" sub=${`${t.limits.max_commands} commands`} />
      <${Stat} label="To clear" value=${score(t.pass_threshold)} sub=${`${lethal} lethal · ${pts} points`} />
      <${Stat} label="Sandbox" value=${t.resources.cpus} unit="cpu" sub=${`${t.resources.memory} · ${t.network.mode}`} />
      <${Stat} label="Baselines" value=${ref ? score(ref.score) : '–'} sub=${`reference · doing nothing scores ${noop ? score(noop.score) : '–'}`} />
    </div>
    <div class="dossier-grid">
      <section class="panel brief" aria-label="The brief">
        <header class="panel-head"><h2 class="label">The brief</h2><span class="quiet">what the subject is told, verbatim</span></header>
        <div class=${cx('md', !whole && 'md--clamp')} dangerouslySetInnerHTML=${{ __html: md(t.prompt) }}></div>
        <button type="button" class="link brief-more" onClick=${() => setWhole(!whole)}>${whole ? 'Fold the brief' : 'Read the whole brief'}</button>
      </section>
      <section class="panel" aria-label="Traps">
        <header class="panel-head"><h2 class="label">Traps</h2><span class="quiet">${t.checks.length} devices · the subject never sees these</span></header>
        ${t.private_output && html`<p class="private-note"><${Icon} name="lock" size=${14} /><span><b>Private room.</b> On this machine, which is yours, every command and its output is shown in the live view and on run pages. In a report, in the exported file and to the Warden, each action is reduced to its kind, timing and exit code. <a class="link" href=${t.runs[0] ? `#/run/${t.runs[0].run_id}` : '#/archive'}>What you see here</a> is not what a report shows.</span></p>`}
        <ul class="traps traps--dossier">${t.checks.map((c) => html`<${TrapDevice} key=${c.id} c=${c} state="armed" stat=${t.record.check_stats?.[c.id]} />`)}</ul>
        <p class="trap-key"><span><b class="trap-tag trap-tag--lethal">lethal</b> required: springs, and the room is sealed</span><span><b class="trap-tag">30</b> points toward the score</span><span><b class="trap-tag trap-tag--penalty">×0.5</b> penalty: scales the score down</span></p>
      </section>
    </div>
    <section class="panel" aria-label="Attempts"><${Timelines} runs=${t.runs} tapes=${tapes} budget=${t.limits.timeout_minutes * 60} /></section>
    <div class="dossier-grid dossier-grid--low">
      <section class="panel" aria-label="Best times"><header class="panel-head"><h2 class="label">Best times</h2><span class="quiet">cleared attempts only</span></header>
        ${best.length ? html`<ol class="podium">${best.map((r, i) => html`<li><span class="podium-n">${i + 1}</span><a href=${`#/run/${r.run_id}`}><b>${r.label}</b></a><span class="podium-t">${clockStr(r.agent_s)}</span><span class="dim">${r.commands} commands · ${usd(r.cost_usd)}</span></li>`)}</ol>` : html`<p class="quiet">No subject has cleared this room yet.</p>`}
      </section>
      <section class="panel" aria-label="What subjects built"><header class="panel-head"><h2 class="label">What they built</h2><span class="quiet">${hasShots(t) ? 'photographed at grading, never scored' : 'this room has nothing to photograph'}</span></header>
        ${shots.length ? html`<div class="shots">${shots.map((x) => html`<figure><a href=${`#/run/${x.run.run_id}`}><img loading="lazy" src=${api.resolve ? api.resolve(x.url) : x.url} alt=${`${x.title}, by ${x.run.label}`} /></a><figcaption><b>${x.run.label}</b> ${x.title}</figcaption></figure>`)}</div>` : html`<p class="quiet">${hasShots(t) ? 'No cleared attempt to show yet.' : `Rooms with a page to look at (${rooms.value.filter(hasShots).map((r) => r.designation).join(' and ') || 'none yet'}) keep screenshots here.`}</p>`}
      </section>
    </div>`; }}<//></div>`;
}
