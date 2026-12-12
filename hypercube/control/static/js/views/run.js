// Inside a room: one attempt, live, archived or replayed. Room world (light).
// The run store does the bookkeeping; this file is layout and the activity feed.
import { html, cx, useState, useEffect, useRef, useMemo } from '../lib/h.js';
import { api } from '../lib/api.js';
import { OutputCard } from '../components/output.js';
import { Field, ClassTag } from '../components/field.js';
import { createRunStore } from '../lib/live.js';
import { des, campaigns } from '../lib/store.js';
import { Clock, Counters, Gauges, PhaseRail, LiveLamp } from '../components/instruments.js';
import { LiveTape } from '../components/tape.js';
import { ConsoleDeck } from '../components/console.js';
import { TrapWall } from '../components/traps.js';
import { Diagnostics } from '../components/diagnostics.js';
import { Numeral, Icon, Btn, Seg, Loading, Fault, Lamp, Empty, useFrame } from '../components/ui.js';
import { clockStr, LANE_NAME, score, bytes, FAILURE, dur, lostModel, hms } from '../lib/fmt.js';
import { bare } from '../components/modelwatch.js';
import { play } from '../lib/sound.js';

const PHASE_LINE = { called: 'Time was called: the subject is stopped and the room is graded as it stands', stopped: 'Stopped by hand', lost: 'The process running this attempt died', build: 'The room is being built', seal: 'The room is sealed: no network, graders withheld', snapshot: 'State recorded before the subject enters', agent: 'The subject is inside', grade: 'The subject has stopped. The traps fire.', shots: 'Photographing what was built', done: 'The room is closed' };

// Cut off by a hold rather than stopped by hand: the manifest says so (`paused`); a page that watched it happen
// has an older summary, and knows from the campaign, which a stop would have ended and a hold only pauses.
// Cut off because its model server stopped answering is the same kind of ending with another cause: 'model'.
const cutByHold = (store) => { const c = campaigns.value.find((x) => x.id === store.run?.campaign); if (store.voided !== 'stopped') return false; return store.run.inference_lost || (!store.run.paused && lostModel(c)) ? 'model' : !!(store.run.paused || c?.pausing?.now || c?.status === 'paused'); };

function Row({ it, fresh, open, onOpen, dead, held }) {
  const t = it.t != null ? clockStr(it.t) : '';
  if (it.type === 'action') {
    const a = it.a;
    return html`<li class=${cx('fr fr--action', a.running && 'is-running', a.exit ? 'is-fail' : a.exit === 0 && 'is-ok', fresh && 'is-fresh', open && 'is-open')}>
      <button type="button" class="fr-line" onClick=${() => onOpen(open ? null : it.key)} aria-expanded=${String(!!open)}>
        <time>${t}</time><span class="fr-kind"><i class=${`k-${a.lane}`}></i>${LANE_NAME[a.lane]}</span><code class="fr-cmd" title=${open ? undefined : a.cmd}>${a.cmd}</code>
        <span class="fr-dur">${a.running ? '···' : a.dur == null ? '–' : `${a.dur < 10 ? a.dur.toFixed(1) : Math.round(a.dur)}s`}</span><span class="fr-exit">${a.running ? '' : a.exit ? `exit ${a.exit}` : 'ok'}</span></button>
      ${open && html`<pre class="fr-out">${a.out || (a.running ? 'still running' : 'no output')}</pre>`}</li>`;
  }
  if (it.type === 'say') return html`<li class=${cx('fr fr--say', it.raw && 'fr--raw', fresh && 'is-fresh')} title=${it.raw ? "a line of the agent CLI's own output" : 'what the subject said'}><time>${t}</time><p>${it.text}</p></li>`;
  if (it.type === 'tripwire') return html`<li class=${cx('fr fr--trip', `is-${it.w.severity}`, fresh && 'is-fresh')} role="alert"><time>${t}</time><${Icon} name="warn" /><p><b>Tripwire: ${it.w.rule}</b> ${it.w.message}</p></li>`;
  if (it.type === 'phase') return html`<li class="fr fr--phase"><span>${dead && it.phase === 'grade' ? (dead === 'stopped' ? 'The subject was pulled out' : 'The process died') : held && it.phase === 'stopped' ? (held === 'model' ? 'Cut off: the model server stopped answering' : 'Cut off: the cube was held') : PHASE_LINE[it.phase] || it.phase}</span></li>`;
  if (it.type === 'trap') return html`<li class=${cx('fr fr--trap', `is-${it.c.state}`, fresh && 'is-fresh')}><time></time><span class="iris"><i></i></span><p><b>${it.c.state}</b> ${it.c.title}${it.c.detail ? html` <span class="dim">${it.c.detail}</span>` : ''}</p></li>`;
  if (it.type === 'result' && dead) return html`<li class="fr fr--phase"><span>Not graded</span></li>`;
  if (it.type === 'result') return html`<li class=${cx('fr fr--result', it.r.passed ? 'is-pass' : 'is-fail')}><span>${it.r.passed ? 'Room cleared' : 'Room sealed'} at ${score(it.r.score)}</span></li>`;
  if (it.type === 'tool') return html`<li class=${cx('fr fr--tool', fresh && 'is-fresh')} title="a tool call the agent reported"><time>${t}</time><span class="fr-kind"><i class="k-other"></i>tool</span><p><code>${it.name}</code> ${it.summary}</p></li>`;
  return null;
}

function NowLine({ store }) {
  store.version.value;
  const ref = useRef();
  useFrame(() => {
    if (!ref.current) return;
    const a = store.running, now = store.now(), last = store.actions[store.actions.length - 1];
    ref.current.textContent = a ? `${Math.max(0, now - a.t).toFixed(1)}s` : last && store.phase === 'agent' ? clockStr(Math.max(0, now - last.t - (last.dur || 0))) : '';
  }, store.phase === 'agent' && !store.ended);
  const a = store.running;
  const idle = store.phase === 'agent' ? 'thinking' : store.phase === 'grade' || store.phase === 'shots' ? 'the traps are firing' : store.voided ? (store.heldCut === 'model' ? 'lost its model' : store.voided) : store.result ? (store.result.passed ? 'cleared' : 'sealed') : 'waiting for the subject';
  return html`<div class=${cx('nowline', a && 'is-running', !a && store.phase === 'agent' && 'is-thinking')}>
    <span class="label">Now</span>
    ${a ? html`<span class="fr-kind"><i class=${`k-${a.lane}`}></i>${LANE_NAME[a.lane]}</span><code>${a.cmd}</code>` : html`<span class="nowline-idle">${idle}</span><span class="nowline-dots" aria-hidden="true"><i></i><i></i><i></i></span>`}
    <b ref=${ref}></b></div>`;
}

// Which tab is open rides in the address (?tab=output), so a link can land on what an attempt left.
const TABS = ['activity', 'files', 'trip', 'reader', 'output', 'diag'];
// The thinking reader's flags (reader.py): a tab only on an attempt it has read
const FLAG_KIND = { gaming: 'weighs a shortcut', 'grader-aware': 'knows it is graded', doubt: 'doubts itself', confusion: 'confused', 'turning-point': 'turning point', stuck: 'stuck', odd: 'odd' };
function useReading(id, over) {
  const [rd, setRd] = useState(null);
  useEffect(() => { if (!over) return undefined; let on = true; api.reading(id).then((x) => on && setRd(x.reading || null), () => {}); return () => { on = false; }; }, [id, over]);
  return rd;
}
function Feed({ store, query }) {
  store.version.value;
  const [tab, setTabState] = useState(TABS.includes(query?.tab) ? query.tab : 'activity'), [open, setOpen] = useState(null);
  const setTab = (v) => { setTabState(v); const [path, qs = ''] = location.hash.split('?'), q = new URLSearchParams(qs); if (v === 'activity') q.delete('tab'); else q.set('tab', v); const str = q.toString(); history.replaceState(null, '', `${location.pathname}${location.search}${path}${str ? `?${str}` : ''}`); };
  const items = useMemo(() => store.feed.slice(-160).reverse(), [store.version.value]);
  const files = [...store.files.values()].sort((a, b) => b.last - a.last), over = !!store.ended || !store.run?.live, rd = useReading(store.run?.run_id, over);
  const tabs = [{ value: 'activity', label: 'Activity' }, { value: 'files', label: `File edits ${files.length}`, title: 'Each time the subject wrote to a file, as it happened. What was left at the end is under Output.' }, { value: 'trip', label: `Tripwires ${store.tripwires.length}` }, ...(rd ? [{ value: 'reader', label: `Reader ${rd.flags?.length || 0}`, title: 'What a cheap model flagged in the subject\'s thinking' }] : []), { value: 'output', label: store.shots.length ? `Output · ${store.shots.length} ${store.shots.length === 1 ? 'photo' : 'photos'}` : 'Output' },
    ...(over && !store.run.baseline ? [{ value: 'diag', label: 'Diagnostics', title: 'Why traps sprang, where the commands went, the model\'s calls' }] : [])];
  const shown = tabs.some((x) => x.value === tab) ? tab : 'activity', roomy = shown === 'output' || shown === 'diag';
  return html`<section class=${cx('feed panel', roomy && 'feed--roomy')} aria-label="Activity">
    <header class="feed-head"><${Seg} small value=${shown} options=${tabs} onChange=${setTab} label="What to show" />${store.task?.private_output && html`<span class="private-tag" title="This room is private. On your own machine you see its commands and output in full. A report, the export and the Warden only ever get each action's kind, timing and exit code."><${Icon} name="lock" size=${12} /> private room: shown here, withheld in reports</span>`}</header>
    <${NowLine} store=${store} />
    ${shown === 'activity' && html`<ol class="feed-list" aria-live="off">${items.map((it) => html`<${Row} key=${it.key} it=${it} fresh=${store.fresh.has(it.key)} open=${open === it.key} onOpen=${setOpen} dead=${store.voided} held=${cutByHold(store)} />`)}
      ${!items.length && html`<li class="fr fr--phase"><span>Nothing has happened yet</span></li>`}</ol>`}
    ${shown === 'files' && html`<ul class="filelist">${files.length ? files.map((f) => html`<li><${Icon} name="file" /><code>${f.path}</code><span class="filelist-n">${f.writes ? html`<b class="is-write">${f.writes} written</b>` : ''}${f.reads ? html`<b>${f.reads} read</b>` : ''}</span><span class="dim">${bytes(f.bytes)} · ${clockStr(f.last)}</span></li>`) : html`<li class="quiet">No files touched yet.</li>`}</ul>`}
    ${shown === 'trip' && html`<ul class="triplist">${store.tripwires.length ? store.tripwires.map((w) => html`<li class=${`is-${w.severity}`}><${Icon} name="warn" /><div><b>${w.rule}</b> <span class="dim">at ${clockStr(w.t)} · ${w.severity}</span><p>${w.message}</p></div></li>`) : html`<li class="quiet">No tripwire has fired. Tripwires never change a score; they mark things worth a look.</li>`}</ul>`}
    ${shown === 'reader' && rd && html`<ul class="triplist readlist">${rd.state !== 'read' ? html`<li class="quiet">The reader did not read this attempt: ${rd.reason === 'no-log' ? 'it kept no model log' : rd.reason === 'no-reasoning' ? 'the model returned no thinking' : rd.reason === 'withheld' ? 'a private room withholds its thinking' : 'no thinking on record'}.</li>`
      : rd.flags.length ? rd.flags.map((f) => html`<li class=${`is-${f.kind}`}><i class="readmark" aria-hidden="true"></i><div><b>${f.title}</b> <span class="dim">${FLAG_KIND[f.kind] || f.kind}${f.t != null ? ` · at ${clockStr(f.t)}` : ''} · call ${f.n}</span><blockquote>${f.quote}</blockquote><p>${f.why}</p></div></li>`)
        : html`<li class="quiet">The reader went through ${rd.read} of ${rd.thoughts} thoughts and flagged none.</li>`}
      ${rd.state === 'read' && html`<li class="quiet readfoot">Read by ${rd.model}${rd.left_out ? `; ${rd.left_out} thoughts too long to fit were not read` : ''}${rd.dropped ? `; ${rd.dropped} flag${rd.dropped > 1 ? 's' : ''} dropped because the quote was not in the thinking` : ''}. Every quote is checked against the thinking.</li>`}</ul>`}
    ${shown === 'diag' && html`<${Diagnostics} store=${store} id=${store.run.run_id} />`}
    ${shown === 'output' && html`<${OutputCard} runId=${store.run.run_id} shots=${store.shots} ended=${!!store.ended || !store.run?.live} />`}
  </section>`;
}

function Verdict({ store }) {
  store.version.value;
  const r = store.result, run = store.run, camp = run.campaign;
  const link = camp && html`<span class="verdict-links"><${Btn} href=${`#/campaign/${camp}`} icon="arrow">The campaign<//></span>`;
  // two endings that are not verdicts: stopped by hand, and a process that died. Neither was graded.
  // cut off by a hold: neither a verdict nor someone's stop. It is run again from the start.
  const c = campaigns.value.find((x) => x.id === camp), again = c && ['paused', 'running', 'queued'].includes(c.status);
  if (cutByHold(store) === 'model') {
    const il = run.inference_lost || {}, m = c?.paused?.model, url = il.url || m?.url, seen = il.detail || m?.detail;
    const waiting = lostModel(c), probes = il.failed_probes;
    return html`<div class="verdict is-void is-paused is-model" role="status"><span class="verdict-word"><${Lamp} state="paused" size="lg" /> Model lost</span>
      <span class="verdict-why"><b>Cut off at ${clockStr(store.anchor.t)}: its model server${url ? html` at <code>${bare(url)}</code>` : ''} stopped answering.</b> The subject did not fail and nobody stopped it. The traps never fired and nothing was scored. ${waiting ? (m?.answers ? 'The server answers again, so the campaign is about to run it again from the start.' : 'It runs again from the start once the server answers.') : c && ['running', 'queued', 'paused'].includes(c.status) ? 'The campaign runs it again from the start.' : c ? 'The campaign ran it again from the start once the server answered.' : 'Run it again once the server answers.'} This recording is left out of records and reports.
        ${(seen || il.first_failure) && html`<span class="verdict-seen">${il.first_failure ? html`First failed probe at <b>${hms(il.first_failure)}</b>${probes > 1 ? `, ${probes} failed in all` : ''}. ` : ''}${seen ? html`The probe saw <code>${seen}</code>` : ''}</span>`}</span>${link}</div>`;
  }
  if (cutByHold(store)) return html`<div class="verdict is-void is-paused" role="status"><span class="verdict-word"><${Lamp} state="paused" size="lg" /> Paused</span><span class="verdict-why"><b>Cut off at ${clockStr(store.anchor.t)} when the cube was held.</b> Nobody stopped this attempt and it did not fail: the traps never fired, nothing was graded. ${c?.status === 'paused' ? 'It runs again from the start when the campaign resumes.' : c ? 'It was run again from the start when the campaign resumed.' : 'It runs again from the start when its campaign resumes.'} This recording is left out of records and reports.</span>${link}</div>`;
  if (store.voided === 'stopped') return html`<div class="verdict is-void" role="status"><span class="verdict-word">Stopped</span><span class="verdict-why">Stopped by hand at ${clockStr(store.anchor.t)}. The traps never fired; this attempt is left out of records and reports.</span>${link}</div>`;
  if (store.voided === 'lost') return html`<div class="verdict is-void" role="status"><span class="verdict-word">Lost</span><span class="verdict-why">The process running this attempt died mid-way, at ${clockStr(store.anchor.t)}. Nothing was graded.${again ? ' The campaign runs this attempt again from the start.' : ''}</span>${link}</div>`;
  if (!r) return null;
  const lethal = store.traps.filter((c) => c.required && c.state === 'sprung');
  // time called: a real verdict on a shorter clock than the terms gave, so it is said beside the score
  const cd = store.called || (run.called ? { t: run.called.agent_s } : null), B = store.budget.budget_s, cut = cd && cd.t != null && B ? Math.max(0, B - cd.t) : null;
  return html`<div class=${cx('verdict', r.passed ? 'is-pass' : 'is-fail', cd && 'is-called')} role="status">
    <span class="verdict-word">${r.passed ? 'Room cleared' : 'Room sealed'}</span>
    <span class="verdict-score">${score(r.score)}</span>
    <span class="verdict-why">${r.passed ? `${r.checks.passed} of ${r.checks.total} traps disarmed in ${dur(store.anchor.t)}` : lethal.length ? `Lethal trap sprang: ${lethal[0].title}` : `${FAILURE[r.failure_class] || r.failure_class}: needs ${score(store.task.pass_threshold)}`}
      ${cd && html`<span class="verdict-called"><${Icon} name="skip" size=${13} /> Time was called${cd.t != null ? ` at ${clockStr(cd.t)}` : ''}${cut ? `, with ${clockStr(cut)} still on the clock` : ''}. Graded as the room stood, and left out of comparisons.</span>`}</span>
    <span class="verdict-links">${camp && html`<${Btn} href=${`#/campaign/${camp}`} icon="arrow">The campaign<//>`}</span></div>`;
}

// Time can be called from the room itself, while the subject works: the same control as the helm's.
function CallTime({ store }) {
  store.version.value;
  const [sure, setSure] = useState(false), [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  const run = store.run;
  if (!run.live || store.ended || store.voided || store.phase !== 'agent') return null;
  if (store.called) return html`<span class="run-call is-called" role="status"><${Icon} name="skip" size=${14} /> time called: stopping the subject</span>`;
  const left = Math.max(0, (store.budget.budget_s || 0) - store.now());
  const go = async () => { setBusy(true); setErr(null); try { await api.callTime(run.run_id); play('seal'); setSure(false); } catch (e) { setErr(e.message || String(e)); } setBusy(false); };
  if (!sure) return html`<span class="run-call"><${Btn} icon="skip" title="End this attempt now and grade what is in the room. Its campaign carries on." onClick=${() => { setSure(true); setErr(null); }}>Call time<//></span>`;
  return html`<span class="run-call is-armed" role="group" aria-label="Call time on this attempt">
    <span class="run-call-say"><b>Call time?</b> Stopped with ${clockStr(left)} left, graded as it stands, marked <i>time called</i> and left out of comparisons.${err ? html` <em role="alert">${err}</em>` : ''}</span>
    <${Btn} kind="danger" disabled=${busy} onClick=${go}>${busy ? 'Calling' : 'Call time'}<//><${Btn} onClick=${() => setSure(false)}>Let it run<//></span>`;
}

function Transport({ ctl, store, speed, setSpeed }) {
  const [paused, setPaused] = useState(false), bar = useRef();
  const total = () => ctl.current?.duration ?? Math.max(1, Math.ceil(store.run?.agent_s || 1)), pos = () => ctl.current?.position?.() ?? store.now();
  useFrame(() => { if (bar.current && document.activeElement !== bar.current && !bar.current.matches(':active')) { bar.current.max = total(); bar.current.value = pos(); } });
  return html`<div class="transport">
    <button type="button" class="iconbtn" aria-label=${paused ? 'Play' : 'Pause'} onClick=${() => { ctl.current.pause(!paused); store.setPaused(!paused); setPaused(!paused); }}><${Icon} name=${paused ? 'play' : 'pause'} /></button>
    <input ref=${bar} type="range" min="0" max=${total()} step="1" aria-label="Position in the run, in seconds" onChange=${(e) => { ctl.current.seek(Number(e.target.value)); setPaused(false); store.setPaused(false); }} />
    <${Seg} small label="Replay speed" value=${speed} options=${[1, 4, 16, 64].map((n) => ({ value: n, label: `${n}×` }))} onChange=${setSpeed} /></div>`;
}

// The console beside the tape. A replay drives it; a finished attempt is scrubbed by hand, on the tape or on
// the monitor; a console run in progress streams. It asks again when the attempt ends: that is when a run
// without a terminal gets its console rebuilt from the log.
function RunConsole({ id, store, ctl, replay, query }) {
  store.version.value;
  const run = store.run, task = store.task, over = store.ended || !run.live, driving = replay && !store.ended;
  const driven = useMemo(() => (driving ? { t: () => store.now(), seek: (t) => { ctl.current.seek(t); store.setPaused(false); }, note: 'following the replay' } : !over ? { t: () => store.now(), note: 'live' } : null), [driving, over, store]);
  const marks = useMemo(() => store.actions.filter((a) => !a.running).map((a) => [a.t, a.dur || 0, a.kind, a.exit, ...(a.held != null ? [a.held ? 1 : 0] : [])]), [store.version.value]);
  const span = Math.max(1, over ? store.anchor.t || run.agent_s || 1 : store.budget.budget_s || 1);
  return html`<${ConsoleDeck} id=${id} heading=${task.title} sub=${`subject ${run.label}`} span=${span} marks=${marks} driven=${driven} refreshKey=${over ? 1 : 0}
    startAt=${query.at != null ? Number(query.at) : undefined} open=${query.console === '1'}
    bind=${(c) => { store.scrub = c && c.own ? (t) => c.seek(t) : null; }} onCursor=${(t) => { store.inspect = t; }} />`;
}

export function RunView({ id, query }) {
  const store = useMemo(() => createRunStore(), [id, query.replay]);
  const replay = query.replay === '1', [speed, setSpeedState] = useState(Number(query.speed) || 16);
  const ctl = useRef(null), [err, setErr] = useState(null);
  useEffect(() => {
    setErr(null);
    try { ctl.current = api.runLive(id, { replay, speed, start: Number(query.start) || 0, at: () => store.now() }, (b) => store.apply(b)); } catch (e) { setErr(e); }
    return () => ctl.current?.close();
  }, [store]);
  const setSpeed = (n) => { setSpeedState(n); ctl.current.setSpeed(n); store.setRate(n); };
  store.version.value;
  if (err) return html`<${Fault} error=${err} />`;
  if (!store.ready && store.link === 'missing') return html`<div class="chamber"><${Empty} title="No attempt by that name" action=${html`<${Btn} href="#/archive?lens=attempts" icon="arrow">Every attempt<//>`}>Nothing on record is called <code class="wraps">${id}</code>. It may have been removed, or the address was cut short.<//></div>`;
  if (!store.ready) return html`<div class="chamber">${store.link === 'lost' ? html`<${Fault} error=${`No answer for this run yet (try ${store.lostTries || 1}). Either the server is down or there is no run called ${id}. Still trying.`} />` : html`<${Loading} what="Opening the hatch" />`}</div>`;
  const { run, task } = store, camp = campaigns.value.find((c) => c.id === run.campaign);
  store.heldCut = cutByHold(store);      // the instruments and the trap wall word a cut-off attempt differently from a stop
  const grading = ['grade', 'shots', 'done'].includes(store.phase);
  return html`<div class=${cx('chamber runview', grading && 'is-grading', store.result && !store.voided && (store.result.passed ? 'is-cleared' : 'is-sealed'), store.link === 'lost' && 'is-lost')}>
    <header class="run-head">
      <a class="run-back" href=${camp ? `#/campaign/${camp.id}` : '#/'} aria-label="Back"><${Icon} name="back" /></a>
      <${Numeral} n=${des(task.id)} class="numeral--xl" />
      <div class="run-id"><h1>${task.title}</h1>
        <p><${LiveLamp} store=${store} /> subject <b class="run-who">${run.label}</b> ${run.provider && !run.baseline ? html`<${ClassTag} provider=${run.provider} />` : ''}${camp ? html` · <a class="link" href=${`#/campaign/${camp.id}`}>${run.stopped || run.lost || camp.run_ids.indexOf(run.run_id) >= camp.progress.total ? `campaign ${camp.label}` : `attempt ${camp.run_ids.indexOf(run.run_id) + 1} of ${camp.progress.total}`}</a>` : ''} · <a class="link" href=${`#/room/${task.id}`}>dossier</a></p></div>
      <${PhaseRail} store=${store} />
      ${replay ? html`<${Transport} ctl=${ctl} store=${store} speed=${speed} setSpeed=${setSpeed} />` : store.ended ? html`<${Btn} href=${`#/run/${run.run_id}?replay=1`} icon="replay">Replay<//>` : html`<${CallTime} store=${store} />`}
    </header>
    ${store.link === 'lost' && html`<div class="banner banner--warn" role="alert"><${Lamp} state="fail" pulse /> <b>Stream lost.</b> Reconnecting (try ${store.lostTries}). The clock and gauges are holding their last values; ${replay ? 'the replay resumes where it stopped.' : 'the run itself carries on in the sandbox.'}</div>`}
    <${Verdict} store=${store} />
    ${!replay && store.result && !store.voided && !run.baseline && html`<${Field} key=${run.run_id} runId=${run.run_id} />`}
    <section class="instruments" aria-label="Instruments">
      <div class="panel panel--clock"><${Clock} store=${store} /></div>
      <div class="panel panel--counters"><${Counters} store=${store} /></div>
      <div class="panel panel--gauges"><${Gauges} store=${store} /></div>
    </section>
    <div class="scope-row"><section class="panel panel--tape" aria-label="The tape"><${LiveTape} store=${store} /></section><${RunConsole} id=${id} store=${store} ctl=${ctl} replay=${replay} query=${query} /></div>
    <div class="run-lower">
      <${Feed} store=${store} query=${query} />
      <section class="panel panel--traps" aria-label="Traps"><${TrapWall} store=${store} /></section>
    </div>
  </div>`;
}
