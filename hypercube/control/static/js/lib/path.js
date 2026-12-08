// A campaign's path: its attempts in the order the process works through them, and which run answers each.
// The campaign page draws it as tiles and the helm on the cube page as a strip, so both read it from here.
//
// The order is each room's attempts one after another (cli.cmd_run). A slot holds, in this order of preference: a
// graded attempt, the one under way, and only once the campaign is over an attempt that was cut off. While the
// campaign can still resume, a cut-off attempt is not an outcome: its slot is still to run, and carries the
// cut-off run as a note.
export function pathOf(c, runs, rooms, live = []) {
  const cfg = c.config, ids = cfg.tasks[0] === 'all' ? rooms.map((r) => r.id) : cfg.tasks;
  const ended = ['done', 'stopped', 'failed'].includes(c.status);
  const plan = []; ids.forEach((t) => { for (let k = 0; k < cfg.repeat; k++) plan.push({ task: t, rep: k + 1 }); });
  const byTask = new Map();
  runs.forEach((r) => { const l = live.find((x) => x.run_id === r.run_id), v = l ? { ...r, ...l } : r, b = byTask.get(r.task) || byTask.set(r.task, { graded: [], live: [], cut: [] }).get(r.task); (v.live ? b.live : v.stopped || v.lost ? b.cut : b.graded).push(v); });
  live.filter((l) => l.campaign === c.id && !runs.some((r) => r.run_id === l.run_id)).forEach((l) => (byTask.get(l.task) || byTask.set(l.task, { graded: [], live: [], cut: [] }).get(l.task)).live.push(l));     // entered since the campaign was last read
  const steps = plan.map((p) => { const b = byTask.get(p.task) || { graded: [], live: [], cut: [] }; const run = b.graded.shift() || b.live.shift() || (ended ? b.cut.shift() : undefined); return { ...p, run }; });
  if (!ended) byTask.forEach((b, t) => { const s = steps.find((x) => x.task === t && (!x.run || x.run.live)); if (s && b.cut.length) s.cut = b.cut; });
  const next = !ended && cfg.order !== 'shuffled' ? steps.findIndex((x) => !x.run) : -1, toGo = steps.filter((x) => !x.run || x.run.live).length;
  return { ids, steps, next, toGo, ended };
}
