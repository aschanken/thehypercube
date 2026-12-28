// The fixture server: the api surface answered from static/design/fixtures, with event streams played on a timer.
// Fixtures are not packaged: they sit in docs/design/board/fixtures (built by build_fixtures.py there).
// Query parameters for the design board:  ?fixtures[=url]  &speed=8 (how fast the live run advances)
// &at=120 (seconds of extra live time already elapsed)  &state=signed-out|no-claude|empty|error
import { setClock, now as clock } from './fmt.js';

let HOLD = { held: false, since: null, now: false, running: [], paused: [], queued: 0, quiet: true };

// ---- made-up agents for the design board (the Dock's Agents lane and the launch bay's picker) ----
const G = (id, stage, detail, state = 'ok', next = null) => ({ id, stage, ok: state === 'ok' ? true : state === 'fail' ? false : null, state, detail, next });
const ladder = (id, harness, from, { reproducible = true, failAt = null } = {}) => {
  const tree = id === 'pi' ? 'sha256:4be1c07a92d3' : id === 'claude-code' ? 'sha256:91c3e0b7a5d2' : 'sha256:c07d18e2f6a9', look = `hypercube peek runs/20260114-101502-antechamber-${id}`;
  const g = [G('shape', 'paper', `${harness}, from ${from}`), G('pinned', 'paper', from === 'npm' ? 'its own version is exact; the seal records the tree that was built' : `the kit ${id}: the seal records its tree`), G('secrets', 'paper', from === 'npm' ? 'it passes ANTHROPIC_API_KEY' : 'no values, and it needs no variable'),
    G('fetch', 'host', `hypercube/kit-${id}:latest is here`), G('build', 'host', `hypercube/kit-agent-${id}:latest, tree ${tree}, 412 files`),
    reproducible ? G('reproducible', 'host', 'a second build gives the same tree') : G('reproducible', 'host', 'not tried: an npm kit is installed from the registry each time; the seal records this tree', 'skip'),
    G('self-contained', 'host', `${harness} is /opt/agent/bin/${harness}; every program in bin/ finds its libraries`),
    G('starts', 'cube', 'run 20260114-101502: it ended completed, exit 0'), G('model-line', 'cube', '7 of 7 calls answered'), G('acts', 'cube', '5 commands, 1 writes, 3 reads'),
    G('offline-clean', 'cube', 'no connection was refused'), G('walls-intact', 'cube', 'no tripwire fired'), G('antechamber', 'cube', 'it opened the door (score 1.0)')];
  if (failAt === 'model-line') {
    g[8] = G('model-line', 'cube', 'no call reached the model through the recorder (0 recorded, none answered)', 'fail', 'point the agent at ${HC_MODEL_URL} in its launcher (env or files), so its calls go through the recorder to http://127.0.0.1:8080');
    g[9] = G('acts', 'cube', 'it ran no command and wrote no file in the room', 'fail', `see what it printed (${look}): it must work in /workspace with its own tools or a shell`);
    g[12] = G('antechamber', 'cube', 'it did not open the door (score 0.0)', 'fail', `see how it went (${look}): the agent must read the wall and write the code in door.txt`);
  }
  return { tree, gates: g };
};
// when each gate reports, in seconds from the start, and what the install says it is doing until then
const SCRIPT = [[0.3, 'starting'], [0.5, 'starting'], [0.7, 'fetching the source'], [2.2, 'laying the launcher over the kit'], [4.4, 'building it again from scratch'], [6.6, 'building it again from scratch'], [7.2, 'one attempt in the antechamber'],
  [12.5, null], [12.5, null], [12.5, null], [12.5, null], [12.5, null], [12.5, null]];
function agentFixtures(now) {
  const iso = (daysAgo) => new Date(now - daysAgo * 86400e3).toISOString(), pi = ladder('pi', 'pi', 'kit'), cc = ladder('claude-code', 'claude', 'npm', { reproducible: false }), ll = ladder('locallad', 'locallad', 'kit', { failAt: 'model-line' });
  const install = (id) => `hypercube agent install ${id} --model-server <url> (or the Dock's Install)`;
  const base = { kind: 'agent', broken: null, job: null };
  return { runs: {}, rows: [
    { ...base, id: 'pi', origin: 'stock', source: '/home/me/hypercube/agents/pi.agent.yaml', title: 'pi coding agent', harness: 'pi', state: 'installed', installed: true, seal: pi.tree, tree: `${pi.tree}77a0`, installed_at: iso(3), args: { thinking: 'xhigh' }, gates: pi.gates.slice(0, 3), next: null, script: pi },
    { ...base, id: 'claude-code', origin: 'stock', source: '/home/me/hypercube/agents/claude-code.agent.yaml', title: 'Claude Code', harness: 'claude', state: 'on the dock', installed: false, seal: null, tree: null, installed_at: null, args: { model: 'claude-sonnet-5-5' }, gates: cc.gates.slice(0, 3), next: `install it: ${install('claude-code')}`, script: cc },
    { ...base, id: 'locallad', origin: 'local', source: '/home/me/hypercube/local/agents/locallad.agent.yaml', title: 'locallad, a harness of your own', harness: 'locallad', state: 'changed', installed: false, seal: ll.tree, tree: `${ll.tree}51bd`, installed_at: iso(9), args: { effort: 'medium' }, gates: ll.gates.slice(0, 3), next: `install it again: ${install('locallad')}`, script: ll, asks: true },
  ], last: {
    pi: { agent: 'pi', kind: 'install', state: 'done', gates: pi.gates, next: null, verdict: `INSTALLED  pi  kit ${pi.tree}`, proven: true, seal: pi.tree, note: null, doing: null, waiting_for: null, started: now / 1000 - 3 * 86400 - 190, ended: now / 1000 - 3 * 86400, model_server: 'http://127.0.0.1:8080' },
    locallad: { agent: 'locallad', kind: 'install', state: 'failed', gates: ll.gates, next: ll.gates[8].next, verdict: 'NOT INSTALLED: model-line failed in the cube (3 gates in all).', proven: false, seal: null, note: null, doing: null, waiting_for: null, started: now / 1000 - 2600, ended: now / 1000 - 2400, model_server: 'http://127.0.0.1:8080' },
  } };
}
function agentJob(st, id) {
  const run = st.runs[id];
  if (!run) return st.last[id] || null;
  const t = (performance.now() - run.at) / 1000, n = SCRIPT.filter(([at]) => at <= t).length, over = n >= SCRIPT.length, gates = run.script.gates.slice(0, n), failed = run.script.gates.filter((g) => g.state === 'fail');
  const job = { agent: id, kind: 'install', state: 'working', gates, next: null, verdict: null, proven: false, seal: null, note: null, doing: (SCRIPT[n] || [])[1] || 'one attempt in the antechamber', waiting_for: null, queued_at: clock() / 1000 - t, started: clock() / 1000 - t, ended: null, model_server: run.server };
  if (!over) return job;
  const end = clock() / 1000 - (t - SCRIPT[SCRIPT.length - 1][0]);
  return failed.length ? { ...job, state: 'failed', doing: null, ended: end, next: failed[0].next, verdict: `NOT INSTALLED: ${failed[0].id} failed in the cube (${failed.length} gates in all).` }
    : { ...job, state: 'done', doing: null, ended: end, proven: true, seal: run.script.tree, verdict: `INSTALLED  ${id}  kit ${run.script.tree}`, next: `pick it in the launch bay, or name it in a preset: "agent": {"ref": "${id}"}` };
}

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
  // The board's campaigns answer the controls, in this page only: stopped, held, moved up the queue, time called.
  // ?state=queue adds two made-up waiting campaigns, one with a name as long as real ones get.
  const patch = new Map(), runPatch = new Map(), subs = new Set(), tell = (type, data) => subs.forEach((p) => p.push(type, data)), secs = () => clock() / 1000;
  const waiting = (like) => [['c-fixture-wait-1', 'locallad-qwen3.8-27b-fable-735-882-in-room-fix-reliability', ['all'], 3, 42, 60], ['c-fixture-wait-2', 'pi-gemma4-e4b', ['calc-web', 'nginx-proxy', 'db-migration', 'log-forensics'], 2, 8, 120]]
    .map(([id, label, tasks, repeat, total, ago]) => ({ ...like, id, label, created: new Date(clock() - ago * 1000).toISOString(), config: { ...like.config, label, tasks, repeat, order: 'in order', notes: null }, progress: { total, done: 0, passed: 0, failed: 0 } }));
  async function camps() {
    const base = await F('campaigns.json'), like = base.find((c) => c.status === 'queued') || base[0];
    const list = [...added, ...(STATE === 'queue' ? waiting(like) : []), ...base].map((c) => ({ ...c, ...(patch.get(c.id) || {}) }));
    const q = list.filter((c) => c.status === 'queued').sort((x, y) => (y.bumped || 0) - (x.bumped || 0) || String(x.created).localeCompare(String(y.created)));
    return list.map((c) => ({ ...c, queue: c.status === 'queued' ? q.indexOf(c) + 1 : null }));
  }
  const amend = async (id, fields) => { patch.set(id, { ...(patch.get(id) || {}), ...fields }); const all = await camps(); all.filter((c) => c.id === id || c.status === 'queued').forEach((c) => tell('campaign', c)); return all.find((c) => c.id === id); };
  const liveOf = async (cid) => (await F('runs.json')).filter((r) => r.live && r.campaign === cid).map((r) => ({ ...r, ...(runPatch.get(r.run_id) || {}) }));
  const cutOff = async (cid, fields) => { for (const r of await liveOf(cid)) { runPatch.set(r.run_id, { live: false, phase: 'done', stopped: true, ...fields }); tell('run', { ...r, live: false, phase: 'done', stopped: true, ...fields }); } };
  const holdNow = async () => { const all = await camps(); HOLD = { ...HOLD, running: all.filter((c) => c.status === 'running').map((c) => c.id), paused: all.filter((c) => c.status === 'paused').map((c) => c.id), queued: all.filter((c) => c.status === 'queued').length }; HOLD.quiet = !HOLD.running.length; tell('hold', HOLD); return HOLD; };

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
    reading: async () => ({ reading: null }),   // the design board has no thinking reader
    tape: async (id) => (await F('tapes.json'))[id] || [],
    runConsole: async () => ({ available: false, live: false, reason: 'The design board has no recordings.' }), runCast: async () => '',
    tapes: async (ids) => { const t = await F('tapes.json'); return Object.fromEntries(ids.map((i) => [i, t[i] || []])); },
    async labels() { return STATE === 'empty' ? [] : F('labels.json'); },
    async campaigns() { return STATE === 'empty' ? [] : camps(); },
    async campaign(id) {
      const c = (await camps()).find((x) => x.id === id);
      if (!c) throw new Error(`404: no campaign ${id}`);
      const runs = (await F('runs.json')).filter((r) => r.campaign === id).map((r) => ({ ...r, ...(runPatch.get(r.run_id) || {}) })).sort((a, b) => a.started.localeCompare(b.started));
      return { ...c, runs };
    },
    async launch(config) {
      const c = { id: `c-fixture-${added.length + 1}`, label: config.label, status: 'queued', created: new Date().toISOString(), started: null, ended: null, config, run_ids: [], current: null,
        progress: { total: (config.tasks[0] === 'all' ? 14 : config.tasks.length) * config.repeat, done: 0, passed: 0, failed: 0 }, error: null };
      added.unshift(c);
      return c;
    },
    async stop(id) {
      const c = (await camps()).find((x) => x.id === id);
      if (c?.status !== 'running') return amend(id, { status: 'stopped', ended: secs(), pausing: null, paused: null });
      setTimeout(async () => { await cutOff(id); await amend(id, { status: 'stopped', stopping: false, current: [], ended: secs() }); holdNow(); }, 1600);
      return amend(id, { stopping: true });
    },
    async next(id) {
      const c = (await camps()).find((x) => x.id === id);
      if (c?.status !== 'queued') throw new Error(`only a queued campaign can be moved up; this one is ${c?.status}`);
      return amend(id, { bumped: Date.now() });
    },
    async callTime(runId) {
      const r = (await F('runs.json')).find((x) => x.run_id === runId);
      if (!r?.live || runPatch.get(runId)?.called) throw new Error('time was called on that attempt already');
      runPatch.set(runId, { called: true }); tell('run', { ...r, called: true });
      setTimeout(() => { runPatch.set(runId, { called: true, phase: 'grade' }); tell('run', { ...r, called: true, phase: 'grade' }); }, 2400);
      return { run_id: runId, called: true };
    },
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
    // presets on the board live in memory: saved, renamed and removed for as long as the page is open
    presets: async () => { api._p = api._p || structuredClone(await F('presets.json'));
      // the board has no model server behind it, so the built-in preset shows its silent state; nothing is invented
      api._p.builtin = api._p.builtin || [{ name: 'pi on the local model', builtin: true, label: '', notes: '', agent: { adapter: 'console', command: 'pi-room {prompt_file}', kit: 'pi', size: '120x36' }, config: { label: '', subject: { harness: 'pi', model: '', setup: 'in-room' }, tasks: [], repeat: 3, parallel: 1, order: 'listed', agent: { adapter: 'console', command: 'pi-room {prompt_file}', kit: 'pi', size: '120x36' }, diagnostics: { model_log: 'http://127.0.0.1:8080' } }, served: { url: 'http://127.0.0.1:8080', model: null, part: null, detail: 'no model server on the design board' } }];
      return api._p; },
    async savePreset(name, body) { const p = await api.presets(), e = { name, label: body.label || name, agent: body.agent || body.config?.agent || {}, notes: body.notes || '', ...(body.config ? { config: body.config } : {}), saved: Date.now() / 1000 }; p.saved = [...p.saved.filter((x) => x.name !== name), e].sort((a, b) => a.name.localeCompare(b.name)); return e; },
    async deletePreset(name) { const p = await api.presets(); p.saved = p.saved.filter((x) => x.name !== name); return { deleted: name }; },
    async validate(config) { const fields = {}, sj = config.subject || {}; if (config.agent.ref && !(await api.agents()).agents.some((a) => a.id === config.agent.ref && a.installed)) fields['agent.ref'] = `agent ${config.agent.ref} is not installed: install it on the Dock`;
      if (sj.harness && !sj.model) fields['subject.model'] = 'give both harness and model, or neither'; else if (!config.label && !(sj.harness && sj.model)) fields.label = 'a subject needs a name'; if (!config.tasks.length) fields.tasks = 'choose at least one room'; if (config.agent.adapter === 'command' && !/\{prompt(_file)?\}/.test(config.agent.command || '')) fields['agent.command'] = 'the template needs {prompt_file} or {prompt}'; if (config.agent.adapter === 'openai-tools' && !config.agent.endpoint) fields['agent.endpoint'] = 'an endpoint is required'; return { ok: !Object.keys(fields).length, config, fields }; },
    async console() { return { text: 'hypercube run fix-failing-tests git-merge-conflict ci-pipeline-fix dep-conflict nginx-proxy db-migration --label pi-haiku-3 --agent command\n[1/6] fix-failing-tests   PASS  1.00   5 min 12 s   34 commands\n[2/6] git-merge-conflict  FAIL  0.50  10 min 55 s   71 commands   partial\n[3/6] ci-pipeline-fix     build 4.1s  seal 0.4s  agent ...' }; },
    // The Archive on the board: subjects, series and a comparison put together from runs.json in the server's shapes.
    // A label is read as harness-model, a campaign is a series, loose runs under one label are one series.
    async subjects() {
      const [runs, camps] = await Promise.all([api.runs(), F('campaigns.json').catch(() => [])]);
      const notes = Object.fromEntries(camps.map((c) => [c.id, c.config?.notes])), subs = new Map();
      for (const r of runs.filter((x) => !x.stopped && !x.lost && x.task).slice().sort((x, y) => x.started_ts - y.started_ts)) {
        const base = r.baseline, [harness, ...rest] = String(r.label || r.subject || 'subject').replace(/-\d+$/, '').split('-');
        const key = base ? `baseline/${r.subject}` : `${harness}/${rest.join('-') || harness}`;
        let sub = subs.get(key); if (!sub) subs.set(key, sub = { key, name: key.split('/').join(' / '), harness: base ? 'baseline' : harness, model: base ? r.subject : rest.join('-') || harness, setup: [], baseline: !!base, guessed: !base, labels: [], class: base ? null : 'commercial', modes: base ? [] : ['hatch'], series: [], last_ts: 0, live: null });
        if (r.label && !sub.labels.includes(r.label)) sub.labels.push(r.label);
        const sid = r.campaign || `loose:${r.label || r.subject}`;
        let ser = sub.series.find((x) => x.sid === sid); if (!ser) sub.series.push(ser = { id: sid, sid, campaign: r.campaign || null, label: r.label, trial: false, started: r.started, started_ts: r.started_ts, last_ts: 0, note: notes[r.campaign] || null, live: false, rooms: {}, mode: base ? null : 'hatch', sandbox_revs: [1], comparable: true, number: sub.series.length + 1, _runs: [] });
        const c = ser.rooms[r.task] || (ser.rooms[r.task] = { n: 0, cleared: 0, best: null, live: false, run: null, attempts: [] });
        c.run = r.run_id; c.attempts.push({ run: r.run_id, passed: r.live ? null : !!r.passed, score: r.score ?? null, agent_s: r.agent_s ?? null, failure_class: r.failure_class || null, live: !!r.live, comparable: true });
        if (r.live) { c.live = ser.live = true; sub.live = { run_id: r.run_id, task: r.task }; } else { c.n++; c.cleared += r.passed ? 1 : 0; c.best = Math.max(c.best || 0, r.score || 0); ser._runs.push(r); }
        ser.last_ts = Math.max(ser.last_ts, r.started_ts); sub.last_ts = Math.max(sub.last_ts, r.started_ts);
      }
      for (const sub of subs.values()) for (const ser of sub.series) {
        const done = ser._runs, cells = Object.values(ser.rooms).filter((c) => c.n), sc = done.map((r) => r.score).filter((x) => x != null); delete ser._runs;
        Object.assign(ser, { runs: done.length, attempts: done.length, passed: done.filter((r) => r.passed).length, entered: cells.length, cleared: cells.filter((c) => c.cleared === c.n).length, clean: cells.filter((c) => c.cleared === c.n).length, any: cells.filter((c) => c.cleared).length,
          repeat: Math.max(0, ...cells.map((c) => c.n)), mean_score: sc.length ? sc.reduce((a, b) => a + b, 0) / sc.length : null, score_sd: null, cost_usd: done.some((r) => r.cost_usd != null) ? done.reduce((a, r) => a + (r.cost_usd || 0), 0) : null, tokens: done.reduce((a, r) => a + (r.tokens || 0), 0) || null, agent_s: done.reduce((a, r) => a + (r.agent_s || 0), 0) });
      }
      return [...subs.values()].sort((x, y) => x.baseline - y.baseline || y.last_ts - x.last_ts);
    },
    subjectNames: async () => [],
    experiments: async () => [],
    classes: async () => [],
    async compare(a, b) {
      const [subs, tasks] = await Promise.all([api.subjects(), F('tasks.json')]), all = subs.flatMap((s) => s.series.map((ser) => ({ sub: s, ser })));
      const arm = (ids) => { const es = all.filter((e) => ids.includes(e.ser.sid)), list = es.flatMap((e) => Object.entries(e.ser.rooms).flatMap(([task, c]) => c.attempts.filter((x) => !x.live).map((x) => ({ ...x, task })))), sc = list.map((x) => x.score).filter((x) => x != null);
        return { es, list, out: { series: es.map((e) => ({ sid: e.ser.sid, subject: e.sub.key, name: e.sub.name, number: e.ser.number, note: e.ser.note, campaign: e.ser.campaign, started_ts: e.ser.started_ts })), subjects: [...new Set(es.map((e) => e.sub.name))], attempts: list.length, passed: list.filter((x) => x.passed).length, pass_rate: list.length ? list.filter((x) => x.passed).length / list.length : null,
          rooms: new Set(list.map((x) => x.task)).size, mean_score: sc.length ? sc.reduce((p, q) => p + q, 0) / sc.length : null, class: es[0]?.sub.class || null, modes: [...new Set(es.flatMap((e) => e.sub.modes))], sandbox_revs: [1] } }; };
      const A = arm(a), B = arm(b), shared = tasks.filter((t) => A.list.some((x) => x.task === t.id) && B.list.some((x) => x.task === t.id));
      const cell = (list, task) => { const at = list.filter((x) => x.task === task), sc = at.map((x) => x.score).filter((x) => x != null), ok = at.filter((x) => x.passed).map((x) => x.agent_s).sort((p, q) => p - q); return { attempts: at, n: at.length, passed: at.filter((x) => x.passed).length, mean_score: sc.length ? sc.reduce((p, q) => p + q, 0) / sc.length : null, median_agent_s: ok.length ? ok[Math.floor(ok.length / 2)] : null }; };
      const rows = shared.map((t) => { const x = cell(A.list, t.id), y = cell(B.list, t.id); return { task: t.id, room: t.room, title: t.title, a: x, b: y, score_delta: x.mean_score != null && y.mean_score != null ? y.mean_score - x.mean_score : null, time_delta: x.median_agent_s != null && y.median_agent_s != null ? y.median_agent_s - x.median_agent_s : null }; });
      const on = (list) => list.filter((x) => shared.some((t) => t.id === x.task)), rate = (l) => (l.length ? l.filter((x) => x.passed).length / l.length : null), mean = (l) => { const sc = l.map((x) => x.score).filter((x) => x != null); return sc.length ? sc.reduce((p, q) => p + q, 0) / sc.length : null; };
      const head = (f) => { const x = f(on(A.list)), y = f(on(B.list)); return { a: x, b: y, delta: x != null && y != null ? y - x : null, verdict: null, basis: 'The design board shows the layout only: it does not test a difference for noise.' }; };
      return { a: A.out, b: B.out, shared_rooms: shared.map((t) => t.id), only_a: [...new Set(A.list.map((x) => x.task))].filter((t) => !shared.some((s) => s.id === t)), only_b: [...new Set(B.list.map((x) => x.task))].filter((t) => !shared.some((s) => s.id === t)),
        headline: { pass_rate: head(rate), mean_score: head(mean) }, rooms: rows, flips: [], warnings: ['Fixture data: figures are synthetic and no trap detail is kept.'] };
    },
    reports: async () => [],
    // the board has no rooms folder: the Dock's room lanes open empty, as on a fresh clone. Its agents are made up
    dock: async () => ({ rooms_dir: '/home/me/hypercube/local/rooms', presets_dir: '/home/me/hypercube/local/presets', rooms: [], presets: [], agents: (await api.agents()).agents }),
    // ---- agents, made up for the board: pi installed, claude-code on the dock, locallad changed since its seal ----
    // An install is played from a script on the page's own clock: gates arrive the way the server's job reports them.
    async agents() {
      await boot;
      if (!api._a) api._a = agentFixtures(clock());
      const st = api._a;
      for (const r of st.rows) { const j = agentJob(st, r.id); if (j && j.state === 'done' && !r.installed) Object.assign(r, { state: 'installed', installed: true, seal: j.seal, tree: `${j.seal}0f4e`, installed_at: new Date(j.ended * 1000).toISOString(), next: null }); }
      return { stock_dir: '/home/me/hypercube/agents', local_dir: '/home/me/hypercube/local/agents',
        agents: STATE === 'empty' ? [] : st.rows.map(({ script, asks, ...r }) => { const j = agentJob(st, r.id); return { ...r, job: j && (j.state === 'working' || j.state === 'queued') ? j : null }; }) };
    },
    async install(kind, id, body = {}) {
      const st = (await api.agents(), api._a), r = st.rows.find((x) => x.id === id);
      if (kind !== 'agent' || !r) throw new Error('The design board installs agents only.');
      if (r.asks && !body.model_server) throw Object.assign(new Error('which model server should it be tried on? Send model_server (install never loads a model)'), { status: 422 });
      st.runs[id] = { at: performance.now(), script: r.script, server: body.model_server || 'https://api.anthropic.com' };
      return agentJob(st, id);
    },
    proof: async (kind, id) => (await api.agents(), agentJob(api._a, id)) || { agent: id, kind: 'install', state: 'none', gates: [], next: null },
    async uninstall(kind, id) { const r = (await api.agents(), api._a).rows.find((x) => x.id === id); if (r) { Object.assign(r, { state: 'on the dock', installed: false, seal: null, tree: null, installed_at: null }); delete api._a.runs[id]; delete api._a.last[id]; } return { uninstalled: id }; },
    async remove(kind, id) { const st = (await api.agents(), api._a); st.rows = st.rows.filter((x) => x.id !== id); return { deleted: id }; },
    fileUrl: (kind, id) => `data:text/yaml,${encodeURIComponent(`# ${id}: a made-up ${kind} file from the design board\n`)}`,
    addFile: async () => { throw new Error('The design board has no folders to write a file into.'); },
    writeReport: async (body) => ({ key: body.campaign || `s-${body.label}`, status: { state: 'judging' } }),
    reportUrl: (key) => `report/index.html?src=${encodeURIComponent(`${BASE}reports/${key}.json`)}`,
    resolve: (url) => (/^(https?:|data:|\/)/.test(url) ? url : BASE + url),
    login: async () => ({ ok: true }),
    // the hold lives only in this page: the board has no server to keep it
    hold: async () => HOLD,
    async pause(now) {
      HOLD = { ...HOLD, held: true, since: HOLD.since || secs(), now: !!(HOLD.now || now) };
      for (const c of (await camps()).filter((x) => x.status === 'running')) {
        await amend(c.id, { pausing: { now: !!now, asked: c.pausing?.asked || secs() } });
        if (now) setTimeout(async () => { await cutOff(c.id, { paused: true }); await amend(c.id, { status: 'paused', pausing: null, was: c.current, current: [], requeued: 1, paused: { at: secs(), reason: 'paused', note: null } }); holdNow(); }, 1600);
      }
      return holdNow();
    },
    async resume() {
      HOLD = { ...HOLD, held: false, since: null, now: false };
      for (const c of await camps()) {
        if (c.status === 'running' && c.pausing) await amend(c.id, { pausing: null });
        if (c.status === 'paused') { await amend(c.id, { status: 'running', paused: null, current: c.was || [], resumes: (c.resumes || 0) + 1, resumed: secs() }); for (const r of (await F('runs.json')).filter((x) => x.live && x.campaign === c.id)) { runPatch.delete(r.run_id); tell('run', r); } }
      }
      return holdNow();
    },

    // the whole cube: hello, then a pulse for each action the live run finishes
    stream(onBatch) {
      const pump = framePump(onBatch);
      let timer = 0, closed = false;
      subs.add(pump);
      (async () => {
        const [campaigns, runs, live] = await Promise.all([api.campaigns(), F('runs.json'), liveInfo()]);
        if (closed) return;
        if (STATE === 'empty') { pump.push('hello', { campaigns: [], live: [], now: Date.now() / 1000 }); return; }
        pump.push('hello', { campaigns, live: runs.filter((r) => r.live), hold: await holdNow(), now: Date.now() / 1000 });
        const future = live.ev.future || [];
        let i = future.findIndex((e) => e[0] > live.cut + world());
        if (i < 0) i = future.length;
        const base = runs.find((r) => r.run_id === live.id), gone = () => runPatch.get(live.id)?.live === false;
        timer = setInterval(() => {
          const w = live.cut + world();
          while (i < future.length && future[i][0] <= w) {
            const [, type, d] = future[i++];
            const summary = { ...base, ...(runPatch.get(live.id) || {}) };
            if (gone() || summary.called) continue;                       // cut off, or time called: the recording no longer speaks for it
            if (type === 'action.end') pump.push('pulse', { run_id: live.id, ts: d.ts, kind: d.kind, exit_code: d.exit_code });
            if (type === 'phase') pump.push('run', { ...summary, phase: d.phase, live: d.phase !== 'done' });
            if (type === 'budget') { runPatch.set(live.id, { ...(runPatch.get(live.id) || {}), commands: d.commands, agent_s: d.agent_s }); pump.push('run', { ...summary, commands: d.commands, agent_s: d.agent_s }); }
            if (type === 'result') pump.push('run', { ...summary, live: false, phase: 'done', passed: d.passed, score: d.score, failure_class: d.failure_class, checks: d.checks });
          }
        }, 120);
      })();
      return { close() { closed = true; clearInterval(timer); subs.delete(pump); pump.close(); } };
    },

    // one run. Live: everything so far arrives at once as backlog, then the rest in real time.
    // Replay: the run's own timing, sped up; can pause and seek.
    runLive(id, { replay = false, speed = 1 } = {}, onBatch) {
      const pump = framePump(onBatch);
      let closed = false, timer = 0, paused = false, v = 0, lastTick = 0, i = 0, all = [], total = 0, isLive = false, t0 = 0, toldCall = false;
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
          // time called on the board: the subject stops, and the page says so; no verdict is invented for it
          if (isLive && !toldCall && runPatch.get(id)?.called) { toldCall = true; pump.push('called', { t: Math.max(0, v - t0) }); setTimeout(() => { if (!closed) pump.push('phase', { phase: 'grade', t: Math.max(0, v - t0) }); }, 2400); }
          if (toldCall) return;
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
