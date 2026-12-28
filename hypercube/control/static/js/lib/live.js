// The state of one run, built from its event stream. Plain mutable fields for speed; one signal (`version`)
// bumped once per frame tells components to repaint. Nothing here touches the DOM.
import { signal } from './h.js';
import { lane } from './fmt.js';
import { play } from './sound.js';

const FEED_CAP = 400, SERIES_CAP = 240;

export function createRunStore() {
  const s = {
    version: signal(0),
    ready: false, error: null, link: 'opening',      // link: opening | live | lost
    helloAt: 0, serverNow: 0, agentTs: null,
    run: null, task: null, ghost: null, replay: false, rate: 1, paused: false,
    phase: null, phases: [], ended: false, result: null,
    budget: { commands: 0, max_commands: 0, agent_s: 0, budget_s: 0 },
    anchor: { t: 0, at: 0 },
    actions: [], byId: new Map(), running: null, tape: [],
    feed: [], seq: 0,
    usage: { input: 0, output: 0, cache_read: 0, cache_write: 0, requests: 0, cost_usd: null },
    cpu: [], mem: [], resource: null, host: null,
    files: new Map(),
    traps: [], trapById: new Map(), firing: null, points: 0, pointsMax: 0,
    tripwires: [], shots: [],
    counts: { failed: 0, probes: 0, probesPassed: 0, streak: 0 },
    fresh: new Set(),          // feed ids added in the last live batch: these are the rows that animate in
    now() {
      if (s.phase !== 'agent' || s.ended || s.paused || s.held) return s.anchor.t;
      const t = s.anchor.t + ((performance.now() - s.anchor.at) / 1000) * s.rate;
      return s.budget.budget_s ? Math.min(t, s.budget.budget_s) : t;
    },
    // an ending that is not a verdict: stopped by hand, or the process died. In a replay, only once it gets there.
    get voided() {
      if (!s.run) return null;
      const stopped = s.result?.failure_class === 'stopped' || s.stoppedAt != null || (s.run.stopped && (s.ended || !s.replay && !s.run.live));
      return stopped ? 'stopped' : !s.result && (s.died || (s.run.lost && (s.ended || !s.replay))) ? 'lost' : null;
    },
    setRate(n) { s.anchor = { t: s.now(), at: performance.now() }; s.rate = n; },
    setPaused(p) { s.anchor = { t: s.now(), at: performance.now() }; s.paused = p; },
    apply,
  };

  const mark = (t) => { if (typeof t === 'number' && t >= s.anchor.t) s.anchor = { t, at: performance.now() }; };
  const push = (item, backlog) => {
    item.key = ++s.seq;
    s.feed.push(item);
    if (s.feed.length > FEED_CAP) s.feed.splice(0, s.feed.length - FEED_CAP);
    if (!backlog) s.fresh.add(item.key);
    return item;
  };

  function reset(d) {
    Object.assign(s, {
      ready: true, error: null, link: 'live', died: false, stoppedAt: null, helloAt: performance.now(), serverNow: d.now || 0, agentTs: null, run: d.run, task: d.task, ghost: d.ghost ? { ...d.ghost, tape: d.ghost.marks || d.ghost.tape || [] } : null, replay: !!d.replay, rate: d.speed || 1,
      phase: null, phases: [], ended: false, result: null, anchor: { t: 0, at: performance.now() },
      called: d.run.called ? { t: typeof d.run.called === 'object' ? d.run.called.agent_s : null } : null,   // time called by the operator
      budget: { commands: 0, max_commands: d.limits?.max_commands || d.task.limits.max_commands, agent_s: 0, budget_s: d.run.budget_s || d.task.limits.timeout_minutes * 60 },
      actions: [], byId: new Map(), running: null, tape: [], feed: [], cpu: [], mem: [], resource: null, files: new Map(),
      usage: { input: 0, output: 0, cache_read: 0, cache_write: 0, requests: 0, cost_usd: null },
      tripwires: [], shots: [], firing: null, points: 0, counts: { failed: 0, probes: 0, probesPassed: 0, streak: 0 },
    });
    s.traps = d.task.checks.map((c) => ({ ...c, state: 'armed', score: null, detail: '' }));
    s.trapById = new Map(s.traps.map((c) => [c.id, c]));
    s.pointsMax = s.traps.reduce((a, c) => a + (c.weight || 0), 0);
  }

  function apply(batch) {
    s.fresh = new Set();
    for (const { type, data: d, backlog } of batch) {
      switch (type) {
        case 'hello': reset(d); break;
        case '_sync': if (s.phase === 'agent') s.anchor = { t: Math.max(0, d.at - d.t0), at: performance.now() }; break;
        case '_missing': s.link = 'missing'; break;
        case '_lost': if (s.link === 'missing') break; s.link = 'lost'; s.lostTries = d.tries || 1; s.anchor = { t: s.now(), at: performance.now() }; s.held = true; break;
        case '_caught':
          // history is in; from here events are news. Put the clock where the server says it is.
          s.held = false;
          if (s.phase === 'agent') {
            const t = s.replay ? d.t : s.agentTs && s.serverNow ? s.serverNow + (performance.now() - s.helloAt) / 1000 - s.agentTs : null;
            if (typeof t === 'number' && t >= 0) s.anchor = { t: Math.max(t, s.anchor.t), at: performance.now() };
          }
          break;
        case 'phase':
          s.phase = d.phase; s.phases.push({ phase: d.phase, ts: d.ts });
          if (d.phase === 'lost') { s.died = true; s.running = null; s.anchor = { t: s.now(), at: performance.now() }; s.held = true; }
          if (d.phase === 'agent') { s.anchor = { t: 0, at: performance.now() }; s.agentTs = d.ts; }
          if (d.phase === 'grade') { mark(d.t); s.running = null; }
          push({ type: 'phase', phase: d.phase, t: d.t }, backlog);
          if (!backlog) play(d.phase === 'seal' || d.phase === 'grade' ? 'seal' : 'latch');
          break;
        case 'action.start': {
          mark(d.t);
          const a = { id: d.id, t: d.t, kind: d.kind, lane: lane(d.kind), cmd: d.cmd, cwd: d.cwd, dur: null, exit: null, out: '', running: true };
          s.actions.push(a); s.byId.set(d.id, a); s.running = a;
          a.row = push({ type: 'action', a, t: d.t }, backlog);
          break;
        }
        case 'action.end': {
          mark(d.t);
          let a = s.byId.get(d.id);
          if (!a) { a = { id: d.id, t: d.t - (d.duration || 0), kind: d.kind, lane: lane(d.kind), cmd: d.cmd }; s.actions.push(a); s.byId.set(d.id, a); a.row = push({ type: 'action', a, t: a.t }, backlog); }
          a.dur = d.duration; a.exit = d.exit_code; a.out = d.out || ''; a.running = false;
          if (s.running === a) s.running = null;
          s.tape.push([a.t, a.dur, a.kind, a.exit]);
          if (a.exit) { s.counts.failed++; s.counts.streak++; } else s.counts.streak = 0;
          if (a.kind === 'test') { a.held = d.test_passed != null ? !!d.test_passed : !a.exit; s.counts.probes++; if (a.held) s.counts.probesPassed++; }
          if (!backlog) { s.fresh.add(a.row.key); play(a.kind === 'test' ? 'probe' : a.exit ? 'notch' : 'tick'); }
          break;
        }
        case 'file': {
          const f = s.files.get(d.path) || { path: d.path, reads: 0, writes: 0, last: 0, bytes: 0 };
          f[d.op === 'write' ? 'writes' : 'reads']++; f.last = d.t; f.lastOp = d.op; f.bytes = d.bytes;
          s.files.set(d.path, f);
          break;
        }
        case 'say': mark(d.t); push({ type: 'say', text: d.text, raw: !!d.raw, t: d.t }, backlog); break;
        case 'tool': push({ type: 'tool', name: d.name, summary: d.summary, t: d.t }, backlog); break;
        case 'usage': s.usage = d; break;
        case 'resource':
          s.resource = d; s.cpu.push([d.t, d.cpu_pct]); s.mem.push([d.t, d.mem_mb]);
          if (s.cpu.length > SERIES_CAP) { s.cpu.shift(); s.mem.shift(); }
          break;
        case 'host': s.host = d; break;
        case 'budget': mark(d.agent_s); s.budget = { ...s.budget, ...d }; break;
        case 'called': s.called = { t: d.t }; push({ type: 'phase', phase: 'called', t: d.t }, backlog); if (!backlog) play('seal'); break;
        case 'tripwire':
          // "stopped" arrives as a tripwire, but it is the owner's hand, not the subject's doing: a plain line
          if (d.rule === 'stopped') { s.stoppedAt = d.t; push({ type: 'phase', phase: 'stopped', dead: true, t: d.t }, backlog); break; }
          s.tripwires.push(d); push({ type: 'tripwire', w: d, t: d.t }, backlog);
          if (!backlog) play('tripwire');
          break;
        case 'trap': {
          const c = s.trapById.get(d.id) || (s.traps.push({ ...d, type: d.check_type || d.type }), s.trapById.set(d.id, s.traps[s.traps.length - 1]), s.traps[s.traps.length - 1]);
          Object.assign(c, { type: d.check_type || d.type || c.type, score: d.score, passed: d.passed, skipped: d.skipped, detail: d.detail, state: d.skipped ? 'shrouded' : d.passed ? 'disarmed' : 'sprung', firedAt: backlog ? 0 : performance.now() });
          s.firing = c.id;
          if (c.weight && !d.skipped) s.points += c.weight * d.score;
          push({ type: 'trap', c, t: null }, backlog);
          if (!backlog) play(d.skipped ? 'latch' : d.passed ? 'disarm' : 'spring');
          break;
        }
        case 'shot': s.shots.push(d); break;
        case 'result':
          // a result with no verdict in it is a run whose process died (or was stopped): not a grade
          if (d.passed == null) { s.died = true; s.firing = null; push({ type: 'result', r: d }, backlog); break; }
          s.result = d; s.firing = null;
          push({ type: 'result', r: d }, backlog);
          if (!backlog) play(d.passed ? 'clear' : 'seal');
          break;
        case 'end': s.ended = true; s.running = null; break;
        default: break;
      }
    }
    s.version.value++;
  }
  return s;
}
