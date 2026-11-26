// The fixture server: the api surface answered from static/design/fixtures, with event streams played on a timer.
// Fixtures are not packaged: they sit in docs/design/board/fixtures (built by build_fixtures.py there).
// Query parameters for the design board:  ?fixtures[=url]  &speed=8 (how fast the live run advances)
// &at=120 (seconds of extra live time already elapsed)  &state=signed-out|no-claude|empty|error
import { setClock } from './fmt.js';

let HOLD = { held: false, since: null, now: false, running: [], paused: [], queued: 0, quiet: true };

export function fixtureApi(framePump, params) {
  // where the fixtures live: ?fixtures=<url>, or docs/design/board/fixtures when served from the repo root
  const BASE = new URL(params.get('fixtures') || '../../../docs/design/board/fixtures/', new URL('.', location.href)).href.replace(/\/?$/, '/');
  const cache = new Map();
  const F = (name) => { if (!cache.has(name)) cache.set(name, fetch(BASE + name).then((r) => { if (!r.ok) throw new Error(`fixture missing: ${name}`); return r.json(); })); return cache.get(name); };
  const SPEED = Number(params.get('speed') || 1), AT = Number(params.get('at') || 0), STATE = params.get('state') || '';
  const born = performance.now();
  const world = () => AT + ((performance.now() - born) / 1000) * SPEED;   // seconds of live time since "now"
  let session = null;
  const boot = F('session.json').then((s) => {
    session = s;
    const base = new Date(s.now).getTime();
    setClock(() => base + world() * 1000);
    return s;
  });
  const fail = () => { throw new Error('502 Bad Gateway: the control room cannot reach the harness'); };
  const liveInfo = async () => {
    const s = await boot, ev = await F(`events/${s.live_run}.json`);
    const cut = ev.events.length ? ev.events[ev.events.length - 1][0] : 0;
    return { id: s.live_run, ev, cut };
  };
  const added = [];

  const api = {
    async session() {
      const s = { ...(await boot) };
      if (STATE === 'signed-out') return { ...s, signed_in: false, user: null, method: null };
      if (STATE === 'no-claude') return { ...s, claude: { ready: false, detail: 'No Claude Code login on this machine. Run `claude` once, or set ANTHROPIC_API_KEY.' } };
      return s;
    },
    // an empty install has rooms but no history: nobody has been in, so no records, no bests, nothing occupied
    async tasks() {
      if (STATE === 'error') fail();
      const t = await F('tasks.json');
      return STATE !== 'empty' ? t : t.map((r) => ({ ...r, occupied: [], record: { attempts: 0, passes: 0, subjects: 0, best: null, last: null, by_subject: [], check_stats: Object.fromEntries(r.checks.map((c) => [c.id, { attempts: 0, passed: 0 }])) } }));
    },
    async task(id) {
      const [tasks, runs] = await Promise.all([F('tasks.json'), F('runs.json')]);
      const t = tasks.find((x) => x.id === id);
      if (!t) throw new Error(`404: no room called ${id}`);
      if (STATE === 'empty') return { ...(await api.tasks()).find((x) => x.id === id), prompt: t.prompt, runs: [] };
      return { ...t, runs: runs.filter((r) => r.task === id) };
    },
    async runs(q = {}) {
      if (STATE === 'error') fail();
      if (STATE === 'empty') return [];
      let r = await F('runs.json');
      if (q.label) r = r.filter((x) => x.label === q.label);
      if (q.task) r = r.filter((x) => x.task === q.task);
      if (q.campaign) r = r.filter((x) => x.campaign === q.campaign);
      if (q.live) r = r.filter((x) => x.live);
      return q.limit ? r.slice(0, q.limit) : r;
    },
    run: (id) => F(`run/${id}.json`),
    field: async () => ({ graded: false }),   // the design board has no field: the panel stays away
    steps: async (id) => (await F(`run/${id}.json`)).steps,
    tape: async (id) => (await F('tapes.json'))[id] || [],
    runConsole: async () => ({ available: false, live: false, reason: 'The design board has no recordings.' }), runCast: async () => '',
    tapes: async (ids) => { const t = await F('tapes.json'); return Object.fromEntries(ids.map((i) => [i, t[i] || []])); },
    async labels() { return STATE === 'empty' ? [] : F('labels.json'); },
    async campaigns() { return STATE === 'empty' ? [] : [...added, ...(await F('campaigns.json'))]; },
    async campaign(id) {
      const c = [...added, ...(await F('campaigns.json'))].find((x) => x.id === id);
      if (!c) throw new Error(`404: no campaign ${id}`);
      const runs = (await F('runs.json')).filter((r) => r.campaign === id).sort((a, b) => a.started.localeCompare(b.started));
      return { ...c, runs };
    },
    async launch(config) {
      const c = { id: `c-fixture-${added.length + 1}`, label: config.label, status: 'queued', created: new Date().toISOString(), started: null, ended: null, config, run_ids: [], current: null,
        progress: { total: (config.tasks[0] === 'all' ? 14 : config.tasks.length) * config.repeat, done: 0, passed: 0, failed: 0 }, error: null };
      added.unshift(c);
      return c;
    },
    async stop(id) { return { id, status: 'stopped' }; },
    async forecast({ tasks = [], label = '', repeat = 1 }) {
      const [runs, rooms] = await Promise.all([F('runs.json'), F('tasks.json')]);
      const base = label.replace(/-\d+$|-low.*$|-r$/, '');
      const ids = tasks[0] === 'all' ? rooms.map((r) => r.id) : tasks;
      let basis = 'label', minutes = 0, cost = 0, tokens = 0;
      const per = {};
      for (const id of ids) {
        let rs = runs.filter((r) => r.task === id && r.label === base && !r.live);
        if (!rs.length) { rs = runs.filter((r) => r.task === id && r.agent.adapter === 'command' && !r.live); if (basis === 'label') basis = 'all'; }
        const room = rooms.find((r) => r.id === id);
        const m = rs.length ? rs.reduce((a, r) => a + r.agent_s, 0) / rs.length / 60 : room.limits.timeout_minutes;
        const c = rs.length ? rs.reduce((a, r) => a + (r.cost_usd || 0), 0) / rs.length : 0;
        const tk = rs.length ? rs.reduce((a, r) => a + r.tokens, 0) / rs.length : 0;
        if (!rs.length) basis = 'limits';
        per[id] = { minutes: +(m + 0.5).toFixed(1), cost_usd: +c.toFixed(2), limit_minutes: room.limits.timeout_minutes };
        minutes += (m + 0.5) * repeat; cost += c * repeat; tokens += tk * repeat;
      }
      return { minutes: Math.round(minutes), cost_usd: +cost.toFixed(2), tokens: Math.round(tokens), basis: ids.length ? basis : 'limits', per_task: per };
    },
    presets: () => F('presets.json'),
    async validate(config) { const fields = {}; if (!config.label) fields.label = 'a subject needs a name'; if (!config.tasks.length) fields.tasks = 'choose at least one room'; if (config.agent.adapter === 'command' && !/\{prompt(_file)?\}/.test(config.agent.command || '')) fields['agent.command'] = 'the template needs {prompt_file} or {prompt}'; if (config.agent.adapter === 'openai-tools' && !config.agent.endpoint) fields['agent.endpoint'] = 'an endpoint is required'; return { ok: !Object.keys(fields).length, config, fields }; },
    async console() { return { text: 'hypercube run fix-failing-tests git-merge-conflict ci-pipeline-fix dep-conflict nginx-proxy db-migration --label pi-haiku-3 --agent command\n[1/6] fix-failing-tests   PASS  1.00   5 min 12 s   34 commands\n[2/6] git-merge-conflict  FAIL  0.50  10 min 55 s   71 commands   partial\n[3/6] ci-pipeline-fix     build 4.1s  seal 0.4s  agent ...' }; },
    reports: async () => [],
    writeReport: async (body) => ({ key: body.campaign || `s-${body.label}`, status: { state: 'judging' } }),
    reportUrl: (key) => `report/index.html?src=${encodeURIComponent(`${BASE}reports/${key}.json`)}`,
    resolve: (url) => (/^(https?:|data:|\/)/.test(url) ? url : BASE + url),
    login: async () => ({ ok: true }),
    // the hold lives only in this page: the board has no server to keep it
    hold: async () => HOLD,
    pause: async (now) => (HOLD = { ...HOLD, held: true, since: HOLD.since || Date.now() / 1000, now: !!now }),
    resume: async () => (HOLD = { ...HOLD, held: false, since: null, now: false }),

    // the whole cube: hello, then a pulse for each action the live run finishes
    stream(onBatch) {
      const pump = framePump(onBatch);
      let timer = 0, closed = false;
      (async () => {
        const [campaigns, runs, live] = await Promise.all([api.campaigns(), F('runs.json'), liveInfo()]);
        if (closed) return;
        if (STATE === 'empty') { pump.push('hello', { campaigns: [], live: [], now: Date.now() / 1000 }); return; }
        pump.push('hello', { campaigns, live: runs.filter((r) => r.live), now: Date.now() / 1000 });
        const future = live.ev.future || [];
        let i = future.findIndex((e) => e[0] > live.cut + world());
        if (i < 0) i = future.length;
        const summary = runs.find((r) => r.run_id === live.id);
        timer = setInterval(() => {
          const w = live.cut + world();
          while (i < future.length && future[i][0] <= w) {
            const [, type, d] = future[i++];
            if (type === 'action.end') pump.push('pulse', { run_id: live.id, ts: d.ts, kind: d.kind, exit_code: d.exit_code });
            if (type === 'phase') pump.push('run', { ...summary, phase: d.phase, live: d.phase !== 'done' });
            if (type === 'budget') pump.push('run', { ...summary, commands: d.commands, agent_s: d.agent_s });
            if (type === 'result') pump.push('run', { ...summary, live: false, phase: 'done', passed: d.passed, score: d.score, failure_class: d.failure_class, checks: d.checks });
          }
        }, 120);
      })();
      return { close() { closed = true; clearInterval(timer); pump.close(); } };
    },

    // one run. Live: everything so far arrives at once as backlog, then the rest in real time.
    // Replay: the run's own timing, sped up; can pause and seek.
    runLive(id, { replay = false, speed = 1 } = {}, onBatch) {
      const pump = framePump(onBatch);
      let closed = false, timer = 0, paused = false, v = 0, lastTick = 0, i = 0, all = [], total = 0, isLive = false, t0 = 0;
      const ctl = {
        canSeek: true, duration: 0,
        close() { closed = true; clearInterval(timer); pump.close(); },
        setSpeed(n) { speed = n; },
        pause(p) { paused = p; lastTick = performance.now(); },
        position: () => v,
        seek(sec) { if (!replay) return; v = Math.max(0, Math.min(total, sec)); restart(); },
      };
      let helloData = null;
      const restart = () => {
        i = 0;
        const batch = [{ type: 'hello', data: { ...helloData, replay, speed: isLive ? SPEED : speed }, backlog: true }];
        while (i < all.length && all[i][0] <= v) { batch.push({ type: all[i][1], data: all[i][2], backlog: true }); i++; }
        batch.push({ type: '_sync', data: { at: v, t0 }, backlog: true });
        pump.pushNow(batch);
      };
      (async () => {
        const [detail, ev, tasks, live] = await Promise.all([F(`run/${id}.json`), F(`events/${id}.json`), F('tasks.json'), liveInfo()]);
        if (closed) return;
        const run = detail.summary, task = tasks.find((t) => t.id === run.task);
        isLive = run.live && !replay;
        t0 = ev.t0 ?? (ev.events.find((e) => e[1] === 'phase' && e[2].phase === 'agent')?.[0] || 0);
        all = run.live ? ev.events.concat(ev.future || []) : ev.events;
        total = ctl.duration = all.length ? all[all.length - 1][0] : 0;
        const started = new Date(run.started).getTime() / 1000;
        helloData = { run, task, limits: task.limits, started, deadline: started + t0 + run.budget_s, now: started, ghost: detail.ghost };   // ghost: {run_id, label, score, passed, agent_s, marks}
        if (isLive) v = live.cut + world();
        else if (!replay) v = total;
        else v = Number(params.get('from') || 0);
        restart();
        lastTick = performance.now();
        if (i >= all.length) return;
        timer = setInterval(() => {
          const n = performance.now();
          if (isLive) v = live.cut + world();
          else if (!paused) v += ((n - lastTick) / 1000) * speed;
          lastTick = n;
          while (i < all.length && all[i][0] <= v) { pump.push(all[i][1], all[i][2]); i++; }
          if (i >= all.length) clearInterval(timer);
        }, 16);
      })();
      return ctl;
    },

    // the Operator, scripted, in the real event shapes: text deltas, a tool call, then one patch
    operator(sid, text, form, onEvent) {
      let closed = false;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      (async () => {
        const { turns } = await F('operator.json');
        const n = (api._turn = (api._turn || 0) + 1), turn = turns[n - 1] || { events: [{ type: 'text', delta: 'Noted. Nothing in the form needs to change for that.' }, { type: 'text_end' }] };
        await wait(450);
        for (const e of turn.events) {
          if (closed) return;
          if (e.type === 'text') { for (const w of e.delta.split(/(?<= )/)) { if (closed) return; onEvent({ type: 'text', delta: w }); await wait(20); } }
          else { await wait(e.type === 'patch' ? 500 : 260); onEvent(e.type === 'patch' ? { ...e, forecast: await api.forecast({ tasks: e.fields.tasks || form.tasks, label: e.fields.label || form.label, repeat: e.fields.repeat || form.repeat }) } : e); }
        }
        onEvent({ type: 'done', is_error: false, cost_usd: 0.004, duration_ms: 3100, turns: 3, message: '' });
      })();
      return { close() { closed = true; } };
    },
    operatorScript: () => F('operator.json'),
  };
  return api;
}
