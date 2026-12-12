// The cube (home): the structure of rooms, what is occupied right now, each room's record, the queue and
// recent campaigns. Machine world.
import { html, cx, useState, useMemo, useRef } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, campaigns, liveRuns, hold } from '../lib/store.js';
import { Structure } from '../components/structure.js';
import { Plate, Lamp, Numeral, Icon, Empty, Fault, Loading, useAsync, Progress, Name } from '../components/ui.js';
import { ago, mins, score, isBase, voided, campWord } from '../lib/fmt.js';
import { RoomMark, installed } from '../components/marks.js';
import { Helm, Queue } from '../components/helm.js';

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
  const [mode, setMode] = useState('number'), [hot, setHot] = useState(null), [only, setOnly] = useState(null), [peek, setPeek] = useState(null), opener = useRef(null);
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
  // The room that goes in next waits in a bay beside the one that is occupied. Only where that is known: a campaign
  // working through its rooms in the listed order, one at a time, with nothing asking it to stop.
  const onDeck = useMemo(() => camps.filter((c) => c.status === 'running' && !c.pausing && !c.stopping && !hold.value?.held && c.config.order !== 'shuffled' && (c.config.parallel || 1) === 1).map((c) => {
    const ids = c.config.tasks[0] === 'all' ? list.map((r) => r.id) : c.config.tasks, at = (c.progress?.done || 0) + (c.current || []).length;
    return ids[Math.floor(at / (c.config.repeat || 1))];
  }).filter((id) => id && !occupied.includes(id)), [camps, list, occupied.join(','), hold.value?.held]);
  const held = !!hold.value?.held, parked = camps.filter((c) => c.status === 'paused').reverse();      // paused campaigns go first when the cube is released
  const helmed = camps.some((c) => c.status === 'running') ? [] : parked.slice(0, 1).map((c) => c.id);      // the paused campaign the helm is showing is not listed again in the queue
  const recent = camps.filter((c) => c.status !== 'queued' && c.status !== 'paused' && c.status !== 'running').slice(0, 6);
  // The light key: how many rooms show each light. Pointing at one leaves only those rooms lit, in the structure
  // and in the list; pressing it keeps them so.
  const lights = { live: [], pass: [], fail: [], off: [] }; for (const r of shown) lights[lampOf(r)].push(r.id);
  const lit = peek || only, spot = lit && lights[lit].length ? lights[lit] : null;
  const key = (state, word) => html`<button type="button" class=${cx('lightkey', only === state && 'is-on')} aria-pressed=${String(only === state)} disabled=${!lights[state].length} title=${lights[state].length ? `${only === state ? 'Light every room again' : `Leave only the ${word} rooms lit`}` : `No room is ${word}`}
      onClick=${() => setOnly(only === state ? null : state)} onMouseEnter=${() => setPeek(state)} onMouseLeave=${() => setPeek(null)} onFocus=${() => setPeek(state)} onBlur=${() => setPeek(null)}><i class=${`swatch swatch--${state}`}></i><span>${word}</span><b>${lights[state].length}</b></button>`;
  // a few words on a room's state, for the tag the structure hangs on it
  const say = (r) => { const s = subject && bySubject.get(subject)?.get(r.id);
    return occupied.includes(r.id) ? 'occupied' : onDeck.includes(r.id) ? 'next in' : subject ? (s ? `${s.passed ? 'cleared' : 'sealed'} · ${score(s.score)}` : 'not entered') : r.record.attempts ? `${r.record.passes ? 'cleared' : 'sealed'} · ${r.record.passes}/${r.record.attempts} got out` : 'unvisited'; };
  const clocks = Object.fromEntries(live.filter((r) => r.budget_s > 0).map((r) => [r.task, r.agent_s / r.budget_s]));
  // a plain click on a room in the list presents it in the structure first, where the structure is in view
  const present = (e, r) => { if (e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; if (opener.current?.(r.id)) e.preventDefault(); };
  const row = (r, cls) => { const s = subject && bySubject.get(subject)?.get(r.id); return html`<li key=${r.id}>
        <a class=${cx('roomrow', cls, hot === r.id && 'is-hot', occupied.includes(r.id) && 'is-live', spot && !spot.includes(r.id) && 'is-unlit')} href=${`#/room/${r.id}`} onClick=${(e) => present(e, r)} onMouseEnter=${() => setHot(r.id)} onMouseLeave=${() => setHot(null)} onFocus=${() => setHot(r.id)} onBlur=${() => setHot(null)}>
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

    <section class="cube-stage" aria-label="The structure">
      <header class="cube-stage-head"><div><h1 class="stencil">The structure</h1>
        <p class="cube-stage-sub">${held ? html`<b class="held-word">held: nothing new starts</b> · ` : ''}${live.length ? `${live.length} room${live.length > 1 ? 's' : ''} occupied` : 'No room occupied'} · ${subject ? html`a room's light shows how <b class="cube-subject">${subject}</b> fared` : "a room's light shows whether any subject got out"}</p></div>
        <div class="lightkeys" role="group" aria-label="The rooms' lights: press one to leave only those rooms lit">${key('live', 'occupied')}${onDeck.length > 0 && html`<span class="lightkey lightkey--note" title="The room the running campaign enters next waits in the bay beside the occupied one"><i class="swatch swatch--next"></i><span>next in</span></span>`}${key('pass', 'cleared')}${key('fail', 'sealed')}${key('off', 'unvisited')}</div></header>
      <${Structure} rooms=${list} annex=${annex} entrance=${entrance} order=${order} docked=${occupied} next=${onDeck} lamp=${lampOf} hot=${hot} onHot=${setHot} href=${(r) => `#/room/${r.id}`} held=${held} roomOfRun=${(id) => live.find((r) => r.run_id === id)?.task} clocks=${clocks} spot=${spot} say=${say} opener=${opener} />
      ${focus && html`<div class="readout" aria-live="polite">
        <${Numeral} n=${focus.designation} class="numeral--xl" />
        <div class="readout-body"><div class="readout-title" title=${focus.title}><span>${focus.title}</span><${RoomMark} room=${focus} word class="readout-mark" /></div><div class="readout-sub">${focus.summary}</div>
          <a class="readout-go" href=${`#/room/${focus.id}`}>Open the dossier <${Icon} name="arrow" size=${12} /></a></div>
        <dl class="readout-facts">
          <div><dt>Cleared</dt><dd>${focus.record.attempts ? html`${focus.record.passes}<small>/${focus.record.attempts}</small>` : '–'}</dd></div>
          <div><dt>Traps</dt><dd>${focus.checks.length}<small> · ${focus.checks.filter((c) => c.required).length} lethal</small></dd></div>
          <div><dt>Clock</dt><dd>${focus.limits.timeout_minutes}<small> min</small></dd></div>
          <div><dt>Best</dt><dd class="readout-best">${focus.record.best ? html`<${Name} text=${focus.record.best.label} /><small>${score(focus.record.best.score)} in ${mins(focus.record.best.agent_s)}</small>` : '–'}</dd></div>
        </dl></div>`}
    </section>

    <aside class="cube-rail">
      <${Helm} onHot=${setHot} />
      <${Queue} skip=${helmed} />
      <${Plate} title="Recent campaigns" actions=${html`<a class="link" href="#/archive">archive</a>`}>
        ${runs.error ? html`<${Fault} error=${runs.error} retry=${runs.reload} />` : recent.length ? recent.map((c) => html`<${CampaignRow} c=${c} />`) : html`<${Empty} title=${camps.length ? 'None finished yet' : 'No campaigns yet'}>The archive fills as subjects pass through.<//>`}
      <//>
    </aside>
  </div>`;
}
