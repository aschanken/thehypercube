// The cube (home): the structure of rooms, what is occupied right now, each room's record, the queue and
// recent campaigns. Machine world.
import { html, cx, useState, useEffect, useMemo, useRef } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, campaigns, liveRuns, onPulse, des, hold } from '../lib/store.js';
import { Structure } from '../components/structure.js';
import { Plate, Lamp, Numeral, Outcome, Btn, Icon, Empty, Fault, Loading, useAsync, Vernier, Progress, Name } from '../components/ui.js';
import { ago, clockStr, mins, pct, score, lane, usd, isBase, voided, outcome, plural, campWord, lostModel } from '../lib/fmt.js';
import { modelLine, bare } from '../components/modelwatch.js';
import { RoomMark, installed } from '../components/marks.js';

const CATS = ['build', 'ops', 'debug', 'data', 'forensics', 'algorithm', 'puzzle'];
const rate = (r) => (r.record.attempts ? r.record.passes / r.record.attempts : -1);

function orderRooms(list, mode, bySubject) {
  const a = list.slice();
  if (mode === 'category') a.sort((x, y) => CATS.indexOf(x.category) - CATS.indexOf(y.category) || x.n - y.n);
  else if (mode === 'difficulty') a.sort((x, y) => (x.difficulty === 'hard') - (y.difficulty === 'hard') || rate(y) - rate(x) || x.n - y.n);
  else if (mode === 'record') a.sort((x, y) => rate(y) - rate(x) || x.n - y.n);
  else if (mode.startsWith('subject:')) { const m = bySubject.get(mode.slice(8)) || new Map(); const v = (r) => { const s = m.get(r.id); return s ? (s.passed ? 2 : 1) + s.score / 10 : 0; }; a.sort((x, y) => v(y) - v(x) || x.n - y.n); }
  else a.sort((x, y) => x.n - y.n);
  return a.map((r) => r.id);
}

function Ticker({ runId }) {
  const [ticks, set] = useState([]);
  useEffect(() => onPulse((p) => { if (p.run_id === runId) set((t) => [...t.slice(-47), { k: lane(p.kind), x: p.exit_code, n: (t[t.length - 1]?.n || 0) + 1 }]); }), [runId]);
  return html`<div class="ticker" aria-hidden="true">${ticks.map((t) => html`<i key=${t.n} class=${cx(`k-${t.k}`, t.x && 'is-fail')}></i>`)}</div>`;
}

function Occupied({ run }) {
  const room = rooms.value.find((r) => r.id === run.task), left = run.budget_s - run.agent_s;
  return html`<a class="occupied" href=${`#/run/${run.run_id}`}>
    <${Numeral} n=${room?.designation} />
    <div class="occupied-body"><div class="occupied-title">${run.title}</div>
      <div class="occupied-sub"><${Lamp} state="live" pulse /><b>${run.label}</b></div><div class="occupied-phase">${run.phase === 'agent' ? 'subject inside' : run.phase}</div>
      <${Vernier} value=${run.agent_s} max=${run.budget_s} ticks=${Math.round(run.budget_s / 60)} marks=${[{ at: run.budget_s * 0.8, tone: 'warn' }]} label="time used" />
      <div class="occupied-nums"><span><b>${clockStr(left)}</b> left</span><span><b>${run.commands}</b> commands</span></div>
      <${Ticker} runId=${run.run_id} /></div>
    <span class="occupied-go">Enter the room <${Icon} name="arrow" /></span></a>`;
}

const CampaignRow = ({ c }) => html`<a class="crow" href=${`#/campaign/${c.id}`}>
  <${Lamp} state=${c.status === 'running' ? 'live' : c.status === 'queued' ? 'off' : c.status === 'paused' ? 'paused' : c.status === 'stopped' && !c.progress.done ? 'stopped' : c.status === 'failed' && !c.progress.done ? 'lost' : c.progress.failed ? (c.progress.passed ? 'mixed' : 'fail') : 'pass'} pulse=${c.status === 'running'} />
  <span class="crow-label"><${Name} text=${c.label} /></span>
  <${Progress} class="crow-prog" p=${c.progress} live=${c.status === 'running' ? (c.current || []).length : 0} />
  <span class="crow-num">${c.status === 'queued' ? `${c.progress.total} attempts` : c.status === 'paused' ? `${c.progress.done}/${c.progress.total} graded` : c.status === 'stopped' || c.status === 'failed' ? `${c.status} · ${c.progress.passed}/${c.progress.total}` : `${c.progress.passed}/${c.progress.total}`}</span>
  <span class="crow-when">${c.status === 'queued' ? (hold.value?.held ? 'held' : 'queued') : c.status === 'running' ? campWord(c) : c.status === 'paused' ? campWord(c) : ago(c.ended || c.started)}</span></a>`;

// The structure holds the stock rooms; the antechamber (room 0) stands at its entrance, and added rooms that hold
// their gates are bolted on as an annex. An added room that is not proven is not in the cube: it waits on the Dock.
export function CubeView() {
  const all = rooms.value, live = liveRuns.value, camps = campaigns.value;
  const list = useMemo(() => all.filter((r) => r.origin !== 'added' && r.room !== 0), [all]);
  const entrance = all.find((r) => r.room === 0 && r.origin !== 'added') || null;
  const annex = useMemo(() => all.filter(installed).sort((a, b) => a.room - b.room), [all]);
  const shown = useMemo(() => [...(entrance ? [entrance] : []), ...list, ...annex], [entrance, list, annex]);
  const [mode, setMode] = useState('number'), [hot, setHot] = useState(null);
  const runs = useAsync(() => api.runs({}), []);
  const labels = useAsync(() => api.labels(), []);
  const bySubject = useMemo(() => { const m = new Map(); for (const r of (runs.data || []).slice().reverse()) { if (r.live || isBase(r) || voided(r)) continue; const k = r.subject || r.label; if (!m.has(k)) m.set(k, new Map()); m.get(k).set(r.task, r); } return m; }, [runs.data]);
  const byRoom = useMemo(() => { const m = new Map(); for (const r of runs.data || []) { if (r.live || isBase(r) || voided(r)) continue; (m.get(r.task) || m.set(r.task, []).get(r.task)).push(r); } return m; }, [runs.data]);
  const order = useMemo(() => orderRooms(list, mode, bySubject), [list, mode, bySubject]);
  const subject = mode.startsWith('subject:') ? mode.slice(8) : null;
  const occupied = live.map((r) => r.task);
  const lampOf = (r) => { if (occupied.includes(r.id)) return 'live'; if (subject) { const s = bySubject.get(subject)?.get(r.id); return s ? (s.passed ? 'pass' : 'fail') : 'off'; } return r.record.attempts ? (r.record.passes ? 'pass' : 'fail') : 'off'; };
  const pips = (r) => (byRoom.get(r.id) || []).slice(0, 5).reverse().map((x) => (x.passed ? 'pass' : 'fail'));
  const focus = shown.find((r) => r.id === hot) || shown.find((r) => r.id === occupied[0]) || list[0];
  const subjects = (labels.data || []).filter((l) => !isBase(l));
  const held = !!hold.value?.held, parked = camps.filter((c) => c.status === 'paused').reverse();      // paused campaigns go first when the cube is released
  const calm = parked.filter((c) => !lostModel(c)), waitingModel = parked.find(lostModel);
  const queue = camps.filter((c) => c.status === 'queued').reverse(), recent = camps.filter((c) => c.status !== 'queued' && c.status !== 'paused').slice(0, 6);
  const stageRef = useRef();
  const row = (r, cls) => { const s = subject && bySubject.get(subject)?.get(r.id); return html`<li key=${r.id}>
        <a class=${cx('roomrow', cls, hot === r.id && 'is-hot', occupied.includes(r.id) && 'is-live')} href=${`#/room/${r.id}`} onMouseEnter=${() => setHot(r.id)} onMouseLeave=${() => setHot(null)} onFocus=${() => setHot(r.id)} onBlur=${() => setHot(null)}>
          <${Numeral} n=${r.designation} /><span class="roomrow-main"><span class="roomrow-title" title=${r.title}><span>${r.title}</span><${RoomMark} room=${r} class="roomrow-mark" /></span><span class="roomrow-sub">${r.category} · ${r.difficulty}${occupied.includes(r.id) ? html` · <em>occupied</em>` : ''}</span></span>
          <span class="roomrow-rec">${s ? html`<${Lamp} state=${s.passed ? 'pass' : 'fail'} /><b>${score(s.score)}</b>` : subject ? html`<span class="dim">–</span>` : html`<span class="pips">${pips(r).map((p) => html`<i class=${`is-${p}`}></i>`)}</span><b class=${r.record.attempts ? '' : 'dim'}>${r.record.attempts ? `${r.record.passes}/${r.record.attempts}` : 'unvisited'}</b>`}</span>
        </a></li>`; };
  if (!all.length) return html`<${Loading} what="Reading the structure" />`;
  const sorted = order.map((id) => list.find((r) => r.id === id));

  return html`<div class="cube-view">
    <${Plate} class="cube-index" title=${`${shown.length} rooms`} meta=${html`<label class="select"><${Icon} name="sort" /><span class="sr">Order the structure by</span>
        <select value=${mode} onChange=${(e) => setMode(e.target.value)} id="cube-order">
          <option value="number">by number</option><option value="category">by category</option><option value="difficulty">by difficulty</option><option value="record">by record</option>
          <optgroup label="by one subject's results">${subjects.map((s) => html`<option value=${`subject:${s.label}`}>${s.label}</option>`)}</optgroup></select></label>`}>
      <ol class="roomlist">
        ${entrance && html`<li class="roomlist-sep">At the entrance</li>${row(entrance, 'roomrow--entrance')}`}
        ${entrance && html`<li class="roomlist-sep">The structure</li>`}
        ${sorted.map((r) => row(r))}
        ${annex.length > 0 && html`<li class="roomlist-sep">The annex <a class="link" href="#/dock">Dock</a></li>${annex.map((r) => row(r, 'roomrow--annex'))}`}</ol>
    <//>

    <section class="cube-stage" ref=${stageRef} aria-label="The structure">
      <header class="cube-stage-head"><div><h1 class="stencil">The structure</h1>
        <p class="cube-stage-sub">${held ? html`<b class="held-word">held: nothing new starts</b> · ` : ''}${live.length ? `${live.length} room${live.length > 1 ? 's' : ''} occupied` : 'No room occupied'} · ${subject ? html`lamps show <b>${subject}</b>` : 'lamps show whether any subject has cleared the room'} · drag to turn</p></div>
        <div class="legend"><span><${Lamp} state="live" /> occupied</span><span><${Lamp} state="pass" /> cleared</span><span><${Lamp} state="fail" /> sealed</span><span><${Lamp} state="off" /> unvisited</span></div></header>
      <${Structure} rooms=${list} annex=${annex} entrance=${entrance} order=${order} docked=${occupied} lamp=${lampOf} hot=${hot} onHot=${setHot} href=${(r) => `#/room/${r.id}`} held=${held} roomOfRun=${(id) => live.find((r) => r.run_id === id)?.task} />
      ${focus && html`<div class="readout" aria-live="polite">
        <${Numeral} n=${focus.designation} class="numeral--xl" />
        <div class="readout-body"><div class="readout-title" title=${focus.title}><span>${focus.title}</span><${RoomMark} room=${focus} word class="readout-mark" /></div><div class="readout-sub">${focus.summary}</div></div>
        <dl class="readout-facts">
          <div><dt>Cleared</dt><dd>${focus.record.attempts ? html`${focus.record.passes}<small>/${focus.record.attempts}</small>` : '–'}</dd></div>
          <div><dt>Traps</dt><dd>${focus.checks.length}<small> · ${focus.checks.filter((c) => c.required).length} lethal</small></dd></div>
          <div><dt>Clock</dt><dd>${focus.limits.timeout_minutes}<small> min</small></dd></div>
          <div><dt>Best</dt><dd class="readout-best">${focus.record.best ? html`<${Name} text=${focus.record.best.label} /><small>${score(focus.record.best.score)} in ${mins(focus.record.best.agent_s)}</small>` : '–'}</dd></div>
        </dl></div>`}
    </section>

    <aside class="cube-rail">
      <${Plate} title="Occupied now" meta=${live.length ? `${live.length} live` : null} class=${cx('plate--live', live.length && 'has-live')}>
        ${live.length ? live.map((r) => html`<${Occupied} key=${r.run_id} run=${r} />`) : held ? html`<${Empty} title="The cube is held">No room is occupied and none will be until the cube is released.<//>` : waitingModel ? html`<${Empty} title="Waiting for a model">No room is occupied: <a class="link" href=${`#/campaign/${waitingModel.id}`}>${waitingModel.label}</a> lost its model server and picks up when it answers.<//>` : html`<${Empty} title="Every room is empty">Nothing is running. Send a subject in from the launch bay.<//>`}
      <//>
      <${Plate} title="Queue" meta=${parked.length + queue.length ? `${parked.length ? `${parked.length} paused${queue.length ? ', ' : ''}` : ''}${queue.length ? `${queue.length} waiting` : ''}${held ? ' · held' : ''}` : held ? 'empty · held' : 'empty'} class=${cx(held && 'plate--held')}>
        ${parked.map((c) => html`<${CampaignRow} key=${c.id} c=${c} />${lostModel(c) && html`<p class="queue-note queue-note--model">Its model server at <code>${bare(c.paused.model?.url)}</code> stopped answering ${ago(c.paused.at)}. ${modelLine(c.paused.model)} ${held ? 'It picks up once the server answers and the cube is released.' : 'It picks up by itself when the server answers. Campaigns that do not need that server go ahead.'}</p>`}`)}
        ${calm.length > 0 && html`<p class="queue-note">${held ? 'Picks up first when the cube is released.' : calm[0].paused?.reason === 'interrupted' ? 'Picks up by itself as soon as Docker answers.' : 'Picks up next, ahead of the queue.'}</p>`}
        ${queue.length ? queue.map((c) => html`<${CampaignRow} key=${c.id} c=${c} />`) : parked.length ? '' : html`<p class="quiet">${live.length ? 'Nothing is waiting behind the current campaign.' : 'Nothing is waiting.'}</p>`}
        <${Btn} href="#/launch" kind="lamp" icon="plus">New campaign<//>
      <//>
      <${Plate} title="Recent campaigns" actions=${html`<a class="link" href="#/archive">archive</a>`}>
        ${runs.error ? html`<${Fault} error=${runs.error} retry=${runs.reload} />` : recent.length ? recent.map((c) => html`<${CampaignRow} c=${c} />`) : html`<${Empty} title=${camps.length ? 'None finished yet' : 'No campaigns yet'}>The archive fills as subjects pass through.<//>`}
      <//>
    </aside>
  </div>`;
}
