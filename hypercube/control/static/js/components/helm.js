// The helm: the running campaign and its controls, on the cube page. What used to need the campaign page or the
// top bar is here beside the structure: where the subject is on its path, what is left, and four keys.
//   Call time    end the attempt under way now and grade it as it stands (new; the server marks it, see docs/control-room.md)
//   Hold after   the attempt finishes, then the campaign pauses
//   Hold now     the attempt is cut off and runs again after release
//   Stop         the campaign ends
// A key that throws work away arms first and says what will be lost; nothing destructive happens on one press.
// The queue below it can be re-ordered (run next) and thinned (drop).
// The helm points at the structure: a mark on the strip, or the occupied room, pointed at here is pointed at there
// (onHot), so the room rides out of the lattice while its attempt is under the pointer.
import { html, cx, useState, useEffect, useRef } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, campaigns, liveRuns, hold, onPulse, des, holdCube, releaseCube } from '../lib/store.js';
import { Plate, Lamp, Numeral, Btn, Icon, Empty, Vernier, Name, useAsync } from './ui.js';
import { ago, clockStr, lane, ms, now, plural, campWord, lostModel, outcome, score } from '../lib/fmt.js';
import { modelLine, bare } from './modelwatch.js';
import { pathOf } from '../lib/path.js';
import { play } from '../lib/sound.js';

// a stretch of time to the minute: nobody plans by the second
const rough = (s) => { const m = Math.max(1, Math.round(s / 60)); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min`; };
function useAct() {
  const [busy, setBusy] = useState(null), [err, setErr] = useState(null);
  const run = async (key, fn) => { setBusy(key); setErr(null); try { await fn(); return true; } catch (e) { setErr(String(e.message || e)); return false; } finally { setBusy(null); } };
  return { busy, err, run };
}
// a clock that ticks once a second while it is on screen
function useSecond(on = true) { const [, set] = useState(0); useEffect(() => { if (!on) return undefined; const t = setInterval(() => set((n) => n + 1), 1000); return () => clearInterval(t); }, [on]); }

function Ticker({ runId }) {
  const [ticks, set] = useState([]);
  useEffect(() => onPulse((p) => { if (p.run_id === runId) set((t) => [...t.slice(-47), { k: lane(p.kind), x: p.exit_code, n: (t[t.length - 1]?.n || 0) + 1 }]); }), [runId]);
  return html`<div class="ticker" aria-hidden="true">${ticks.map((t) => html`<i key=${t.n} class=${cx(`k-${t.k}`, t.x && 'is-fail')}></i>`)}</div>`;
}

// The room a subject is in right now.
const point = (onHot, id) => (onHot ? { onMouseEnter: () => onHot(id), onMouseLeave: () => onHot(null), onFocus: () => onHot(id), onBlur: () => onHot(null) } : {});
export function Occupied({ run, onHot }) {
  const room = rooms.value.find((r) => r.id === run.task), left = run.budget_s - run.agent_s, inside = !run.phase || run.phase === 'agent';
  return html`<a class=${cx('occupied', run.called && 'is-called')} href=${`#/run/${run.run_id}`} ...${point(onHot, run.task)}>
    <${Numeral} n=${room?.designation} />
    <div class="occupied-body"><div class="occupied-title" title=${run.title}>${run.title}</div>
      <div class="occupied-sub"><${Lamp} state="live" pulse /><b><${Name} text=${run.label} /></b></div>
      <div class="occupied-phase">${run.called ? (inside ? 'time called: stopping the subject' : `time called: ${run.phase === 'grade' ? 'grading it as it stands' : run.phase}`) : inside ? 'subject inside' : run.phase}</div>
      <${Vernier} value=${run.agent_s} max=${run.budget_s} ticks=${Math.round(run.budget_s / 60)} marks=${[{ at: run.budget_s * 0.8, tone: 'warn' }]} label="time used" />
      <div class="occupied-nums"><span><b>${clockStr(left)}</b> left</span><span><b>${run.commands}</b> commands</span></div>
      <${Ticker} runId=${run.run_id} /></div>
    <span class="occupied-go">Enter the room <${Icon} name="arrow" /></span></a>`;
}

const Key = ({ icon, label, hint, tone, onClick, ...rest }) => html`<button type="button" class=${cx('helm-key', tone && `helm-key--${tone}`)} onClick=${(e) => { play('latch'); onClick?.(e); }} ...${rest}><${Icon} name=${icon} size=${18} /><span class="helm-key-text"><b>${label}</b><small>${hint}</small></span></button>`;

// The strip: one mark an attempt, in the order they run. Past sixty it thins to slivers.
function Strip({ c, path, onHot }) {
  const list = rooms.value, n = path.steps.length, held = c.status === 'paused' || !!c.pausing;
  return html`<ol class=${cx('helm-strip', n > 60 && 'is-long')} aria-label=${`The path: ${n} attempts`}>${path.steps.map((s, i) => { const r = s.run, room = list.find((x) => x.id === s.task), o = r && outcome(r);
    const state = !r ? (i === path.next && held ? 'pickup' : 'ahead') : o === 'live' ? 'now' : o === 'none' ? 'fail' : o;
    const say = `Room ${room?.designation || '··'}${c.config.repeat > 1 ? `, attempt ${s.rep} of ${c.config.repeat}` : ''}: ${state === 'now' ? 'the subject is inside' : state === 'pass' ? `cleared ${score(r.score)}` : state === 'fail' ? `sealed ${score(r.score)}${r.called ? ', time called' : ''}` : state === 'pickup' ? (c.status === 'paused' ? 'picks up here' : 'pauses before this') : state === 'ahead' ? (s.cut ? 'cut off, runs again' : 'ahead') : state}`;
    return html`<li key=${i}><a class=${cx('helm-step', `is-${state}`, r?.called && 'is-called')} href=${r ? `#/run/${r.run_id}` : `#/room/${s.task}`} title=${say} aria-label=${say} ...${point(onHot, s.task)}></a></li>`; })}</ol>`;
}

function Tail({ id }) {
  const [open, setOpen] = useState(false), [text, setText] = useState(null), box = useRef();
  useEffect(() => { if (!open) return undefined; let dead = false; const read = () => api.console(id).then((c) => { if (!dead) setText(c?.text || ''); }).catch(() => {}); read(); const t = setInterval(read, 3000); return () => { dead = true; clearInterval(t); }; }, [open, id]);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [text]);
  const lines = (text || '').trimEnd().split('\n').slice(-14).join('\n');
  return html`<div class=${cx('helm-tail', open && 'is-open')}>
    <button type="button" class="helm-tail-head" aria-expanded=${String(open)} onClick=${() => setOpen(!open)}><${Icon} name="down" size=${12} /><span>Console</span><small>the campaign process's own output</small></button>
    ${open && html`<pre class="helm-tail-text" ref=${box} tabindex="0">${text == null ? 'Reading…' : lines || 'No output yet.'}</pre>`}</div>`;
}

export function CampaignHelm({ c, onHot }) {
  const det = useAsync(() => api.campaign(c.id), [c.id]);
  const sig = `${c.status}/${c.resumes || 0}/${c.run_ids?.length}/${c.progress?.done}/${(c.current || []).map((x) => x.run_id + x.phase).join()}`;
  useEffect(() => { if (det.data) det.reload(); }, [sig]);
  const [arm, setArm] = useState(null), act = useAct(), h = hold.value;
  useSecond(c.status === 'running');
  useEffect(() => { setArm(null); }, [c.status, !!c.pausing, !!c.stopping]);
  const list = rooms.value, mine = liveRuns.value.filter((r) => r.campaign === c.id), runs = det.data?.runs || [];
  const path = pathOf(c, runs, list, liveRuns.value), p = c.progress, cfg = c.config;
  const running = c.status === 'running', paused = c.status === 'paused', cutting = !!c.pausing && (c.pausing.now || !!h?.now), model = lostModel(c);
  const callable = mine.filter((r) => (!r.phase || r.phase === 'agent') && !r.called), target = callable.find((r) => `call:${r.run_id}` === arm);
  // what is left, said two honest ways: at the pace of this campaign's own graded attempts, and the most the clocks allow
  const gradedRuns = runs.filter((r) => !r.live && !r.stopped && !r.lost && ms(r.started) && ms(r.ended));
  const pace = gradedRuns.length ? gradedRuns.reduce((a, r) => a + (ms(r.ended) - ms(r.started)) / 1000, 0) / gradedRuns.length : null;
  const clockLeft = path.steps.filter((s) => !s.run).reduce((a, s) => a + (cfg.limits?.timeout_minutes || list.find((x) => x.id === s.task)?.limits?.timeout_minutes || 0) * 60, 0) + mine.reduce((a, r) => a + Math.max(0, r.budget_s - r.agent_s), 0);
  const pick = path.next >= 0 && !cutting ? path.steps[path.next] : null;
  const elapsed = c.started ? (now() - ms(c.started)) / 1000 : null;
  const word = cutting ? 'cutting off' : campWord(c);
  const stop = () => act.run('stop', () => api.stop(c.id));

  return html`<section class=${cx('plate helm', running && !c.pausing && 'is-running', c.pausing && 'is-holding', paused && 'is-paused', model && 'is-model')} aria-label=${`The campaign ${c.label}`}>
    <header class="plate-head"><h3 class="label">On the path</h3><span class="helm-state"><${Lamp} state=${running ? 'live' : 'paused'} pulse=${running} />${word}</span></header>
    <a class="helm-name" href=${`#/campaign/${c.id}`} title=${`${c.label}: open the campaign`}><${Name} text=${c.label} title=${false} /><${Icon} name="arrow" size=${14} /></a>
    <dl class="helm-figs">
      <div><dt>Graded</dt><dd>${p.done}<small>/${p.total}</small></dd></div>
      <div class="is-pass"><dt>Cleared</dt><dd>${p.passed}</dd></div>
      <div class="is-fail"><dt>Sealed</dt><dd>${p.failed}</dd></div>
      <div><dt>${paused ? 'Paused' : 'Elapsed'}</dt><dd class="helm-clock">${paused ? ago(c.paused?.at).replace(' ago', '') : elapsed == null ? '–' : elapsed < 3600 ? clockStr(elapsed) : `${Math.floor(elapsed / 3600)}:${String(Math.floor((elapsed % 3600) / 60)).padStart(2, '0')}`}${!paused && elapsed >= 3600 && html`<small> h</small>`}</dd></div>
    </dl>
    <${Strip} c=${c} path=${path} onHot=${onHot} />
    <p class="helm-left">${path.toGo ? html`<b>${plural(path.toGo, 'attempt')} to go</b>${pace ? html` · about ${rough(pace * path.toGo)} at its own pace` : ''}${clockLeft ? html` · at most ${rough(clockLeft)} on the clocks` : ''}` : 'Every attempt has its verdict.'}</p>

    ${mine.map((r) => html`<${Occupied} key=${r.run_id} run=${r} onHot=${onHot} />`)}

    ${c.stopping ? html`<p class="helm-note" role="status"><${Lamp} state="live" pulse /> Stopping: the sandbox is being torn down.</p>`
    : c.pausing ? html`<p class="helm-note" role="status">${cutting ? html`<b>Held now.</b> The attempt under way is being cut off. It is not graded and runs again from the start after release.` : html`<b>Holding.</b> The attempt under way finishes and is graded as usual; nothing starts after it${pick ? html`, so it pauses before <b>room ${des(pick.task)}</b>` : ''}.`}</p>`
    : paused ? html`<p class="helm-note" role="status">${model ? html`<b>Waiting for its model.</b> The server at <code>${bare(c.paused.model?.url)}</code> stopped answering ${ago(c.paused.at)}. ${modelLine(c.paused.model)}` : c.paused?.reason === 'interrupted' ? html`<b>Interrupted ${ago(c.paused.at)}.</b> Nobody asked for this: its process ended with attempts left.` : html`<b>Paused ${ago(c.paused?.at)}</b> when the cube was held.`} ${p.done} of ${p.total} attempts are graded and kept. ${pick ? html`It picks up at <b>room ${des(pick.task)}</b>` : 'It picks up with the attempts that have no verdict yet'}${h?.held ? ' when the cube is released.' : model ? ' by itself when the server answers.' : ' by itself.'}</p>` : ''}

    ${arm === 'stop' ? html`<div class="helm-arm is-danger" role="group" aria-label="Confirm stopping the campaign">
        <p><b>${paused ? 'Abandon this campaign?' : 'Stop this campaign?'}</b> ${paused ? `The ${plural(path.toGo, 'attempt')} still to go ${path.toGo === 1 ? 'is' : 'are'} never run, and it cannot be resumed.` : `The attempt under way is torn down and not graded; the ${plural(path.toGo, 'attempt')} still to go ${path.toGo === 1 ? 'is' : 'are'} never run.`} The ${p.done} already graded ${p.done === 1 ? 'is' : 'are'} kept.</p>
        <div class="helm-arm-acts"><${Btn} kind="danger" icon="stop" disabled=${!!act.busy} onClick=${stop}>${paused ? 'Abandon it' : 'Stop it'}<//><${Btn} onClick=${() => setArm(null)}>${paused ? 'Keep it paused' : 'Keep going'}<//></div></div>`
    : arm === 'now' ? html`<div class="helm-arm is-danger" role="group" aria-label="Confirm holding now">
        <p><b>Cut ${mine.length > 1 ? `${mine.length} attempts` : 'the attempt'} off?</b> What the subject has done ${mine.length ? html`in room ${mine.map((r) => des(r.task)).join(', ')} ` : ''}is thrown away. It is not graded and not a failure; it runs again from the start after release.</p>
        <div class="helm-arm-acts"><${Btn} kind="danger" icon="lock" disabled=${!!act.busy} onClick=${() => act.run('now', () => holdCube(true))}>Cut off and hold<//><${Btn} onClick=${() => setArm(null)}>Back<//></div></div>`
    : target ? html`<div class="helm-arm" role="group" aria-label="Confirm calling time">
        <p><b>Call time on room ${des(target.task)}?</b> The subject is stopped now, with ${clockStr(target.budget_s - target.agent_s)} still on its clock, and the attempt is graded on what is in the room. It is marked <i>time called</i> and left out of comparisons, because it ran on a shorter clock than its terms. The campaign carries on.</p>
        <div class="helm-arm-acts"><${Btn} kind="lamp" icon="skip" disabled=${!!act.busy} onClick=${async () => { if (await act.run('call', () => api.callTime(target.run_id))) setArm(null); }}>Call time<//><${Btn} onClick=${() => setArm(null)}>Let it work<//></div></div>`
    : html`<div class="helm-keys" role="group" aria-label="Campaign controls">
        ${running && !c.pausing && !c.stopping && html`
          <${Key} icon="skip" label="Call time" hint=${callable.length ? 'grade it as it stands' : mine.some((r) => r.called) ? 'time is called' : 'no subject inside yet'} disabled=${!callable.length} title="End the attempt under way now and grade what is in the room; the campaign carries on" onClick=${() => setArm(`call:${callable[0].run_id}`)} />
          <${Key} icon="pause" label="Hold after" hint="pause when this ends" disabled=${!!act.busy} title="The attempt under way finishes and is graded as usual; then the campaign pauses and it is safe to shut down" onClick=${() => act.run('after', () => holdCube(false))} />
          <${Key} icon="lock" label="Hold now" hint="cut off, runs again" title="Cut the attempt under way off and hold the cube: not graded, run again from the start after release" onClick=${() => setArm('now')} />
          <${Key} icon="stop" tone="danger" label="Stop" hint="end the campaign" title="Stop the campaign: the attempts still to go are never run" onClick=${() => setArm('stop')} />`}
        ${running && c.pausing && !c.stopping && html`
          ${!cutting && html`<${Key} icon="unlock" tone="lamp" label="Release" hint="take the hold back" disabled=${!!act.busy} title="Take the hold back: the campaign carries on as if nothing had happened" onClick=${() => act.run('release', releaseCube)} />`}
          ${!cutting && html`<${Key} icon="lock" label="Hold now" hint="cut off, runs again" onClick=${() => setArm('now')} />`}
          <${Key} icon="stop" tone="danger" label="Stop" hint="end the campaign" onClick=${() => setArm('stop')} />`}
        ${paused && html`
          ${h?.held && html`<${Key} icon="unlock" tone="lamp" label="Release" hint="it picks up where it was" disabled=${!!act.busy} title="Release the cube: the paused campaign continues from its next unfinished attempt, then the queue" onClick=${() => act.run('release', releaseCube)} />`}
          <${Key} icon="x" tone="danger" label="Abandon" hint="never run what is left" onClick=${() => setArm('stop')} />`}
      </div>`}
    ${act.err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${act.err}</p>`}
    <${Tail} id=${c.id} />
  </section>`;
}

// The queue: paused campaigns (they go first), then what waits, in the order it will start. A waiting campaign can
// be sent to the front or dropped, here.
function QueueRow({ c, held, first }) {
  const [sure, setSure] = useState(false), act = useAct(), paused = c.status === 'paused';
  return html`<div class=${cx('qrow', paused && 'is-paused', sure && 'is-armed')}>
    <span class="qrow-n" aria-hidden="true">${paused ? html`<${Lamp} state="paused" />` : c.queue ?? '·'}</span>
    <a class="qrow-main" href=${`#/campaign/${c.id}`}><span class="qrow-label"><${Name} text=${c.label} /></span>
      <span class="qrow-sub">${paused ? `${campWord(c)} · ${c.progress.done}/${c.progress.total} graded` : `${plural(c.progress.total, 'attempt')} · ${held ? 'held' : first ? 'next' : 'waiting'}`}</span></a>
    ${sure ? html`<span class="qrow-sure"><${Btn} kind="danger" disabled=${!!act.busy} onClick=${() => act.run('drop', () => api.stop(c.id))}>${paused ? 'Abandon' : 'Drop'}<//><${Btn} onClick=${() => setSure(false)}>Keep<//></span>`
    : html`<span class="qrow-acts">
        ${!paused && !first && html`<button type="button" class="iconbtn" disabled=${!!act.busy} title="Run next: move it to the front of the queue" aria-label=${`Run ${c.label} next`} onClick=${() => act.run('next', () => api.next(c.id))}><${Icon} name="up" /></button>`}
        <button type="button" class="iconbtn" title=${paused ? 'Abandon it: what is left is never run' : 'Drop it from the queue'} aria-label=${`${paused ? 'Abandon' : 'Drop'} ${c.label}`} onClick=${() => setSure(true)}><${Icon} name="x" size=${14} /></button></span>`}
    ${act.err && html`<p class="field-problem qrow-err" role="alert"><${Icon} name="warn" size=${12} /> ${act.err}</p>`}
  </div>`;
}

export function Queue({ skip = [] }) {
  const camps = campaigns.value, held = !!hold.value?.held, live = liveRuns.value;
  const parked = camps.filter((c) => c.status === 'paused' && !skip.includes(c.id)).reverse();
  const queue = camps.filter((c) => c.status === 'queued').sort((a, b) => (a.queue ?? 1e9) - (b.queue ?? 1e9) || (ms(a.created) || 0) - (ms(b.created) || 0));
  const total = parked.length + queue.length;
  return html`<${Plate} title="Queue" meta=${total ? `${parked.length ? `${parked.length} paused${queue.length ? ', ' : ''}` : ''}${queue.length ? `${queue.length} waiting` : ''}${held ? ' · held' : ''}` : held ? 'empty · held' : 'empty'} class=${cx('queue-plate', held && 'plate--held')}>
    ${parked.map((c) => html`<${QueueRow} key=${c.id} c=${c} held=${held} />`)}
    ${queue.map((c, i) => html`<${QueueRow} key=${c.id} c=${c} held=${held} first=${i === 0} />`)}
    ${!total && html`<p class="quiet">${live.length ? 'Nothing is waiting behind the current campaign.' : 'Nothing is waiting.'}</p>`}
    ${queue.length > 1 && html`<p class="queue-note">They start in this order, one at a time. The arrow sends one to the front.</p>`}
    <${Btn} href="#/launch" kind="lamp" icon="plus">New campaign<//>
  <//>`;
}

// The cube page's right rail, top: a helm for each campaign that is running (or the paused one that goes next), and
// any room occupied by a run no campaign owns.
export function Helm({ onHot }) {
  const camps = campaigns.value, live = liveRuns.value, h = hold.value, held = !!h?.held;
  const running = camps.filter((c) => c.status === 'running'), parked = camps.filter((c) => c.status === 'paused').reverse();
  const shown = running.length ? running : parked.slice(0, 1), loose = live.filter((r) => !shown.some((c) => c.id === r.campaign));
  const act = useAct(), waiting = camps.filter((c) => c.status === 'queued').length;
  return html`${shown.map((c) => html`<${CampaignHelm} key=${c.id} c=${c} onHot=${onHot} />`)}
    ${(loose.length > 0 || !shown.length) && html`<${Plate} title="Occupied now" meta=${loose.length ? `${loose.length} live` : null} class=${cx('plate--live', loose.length && 'has-live')}>
      ${loose.length ? loose.map((r) => html`<${Occupied} key=${r.run_id} run=${r} onHot=${onHot} /><${LooseCall} run=${r} />`)
      : held ? html`<${Empty} title="The cube is held">No room is occupied and none will be until the cube is released.<//>
          <div class="helm-keys"><${Key} icon="unlock" tone="lamp" label="Release" hint=${waiting ? `${plural(waiting, 'campaign')} can start` : 'let work start again'} disabled=${!!act.busy} onClick=${() => act.run('release', releaseCube)} /></div>`
      : html`<${Empty} title="Every room is empty">Nothing is running. Send a subject in from the launch bay.<//>`}
      ${act.err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${act.err}</p>`}
    <//>`}`;
}
// a run nobody's campaign owns (a bare `hypercube run`): time can still be called on it
function LooseCall({ run }) {
  const [sure, setSure] = useState(false), act = useAct(), can = (!run.phase || run.phase === 'agent') && !run.called;
  if (!can && !act.err) return null;
  return html`${sure ? html`<div class="helm-arm"><p><b>Call time on room ${des(run.task)}?</b> The subject is stopped now and the attempt is graded on what is in the room, marked <i>time called</i>.</p>
      <div class="helm-arm-acts"><${Btn} kind="lamp" icon="skip" disabled=${!!act.busy} onClick=${async () => { if (await act.run('call', () => api.callTime(run.run_id))) setSure(false); }}>Call time<//><${Btn} onClick=${() => setSure(false)}>Let it work<//></div></div>`
    : html`<div class="helm-keys"><${Key} icon="skip" label="Call time" hint="grade it as it stands" onClick=${() => setSure(true)} /></div>`}
    ${act.err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${act.err}</p>`}`;
}
