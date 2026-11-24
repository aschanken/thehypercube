// A campaign: the subject's path through its rooms, the room it is in now, and what has happened so far.
// Machine world.
import { html, cx, useEffect, useState } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, des, campaigns, liveRuns, reports, session } from '../lib/store.js';
import { Plate, Lamp, Numeral, Outcome, Btn, Icon, Async, useAsync, Tape, Stat } from '../components/ui.js';
import { ago, clockStr, score, usd, compact, mins, FAILURE, outcome } from '../lib/fmt.js';

export function CampaignView({ id }) {
  const st = useAsync(async () => { const c = await api.campaign(id); const [tapes, con] = await Promise.all([api.tapes(c.runs.map((r) => r.run_id)), api.console?.(id).catch(() => null)]); return { c, tapes, con }; }, [id]);
  const [confirm, setConfirm] = useState(false), [act, setAct] = useState(null);
  // follow it: when the stream says the campaign moved (a room entered or left, a status change), fetch it again
  const cur = campaigns.value.find((x) => x.id === id), sig = cur ? `${cur.status}/${cur.run_ids?.length}/${cur.progress?.done}/${(cur.current || []).map((x) => x.run_id + x.phase).join()}` : '';
  useEffect(() => { if (sig && st.data) st.reload(); }, [sig]);
  const [con2, setCon2] = useState(null);
  useEffect(() => { if (cur?.status !== 'running' || !api.console) return undefined; const t = setInterval(() => api.console(id).then(setCon2).catch(() => {}), 3000); return () => clearInterval(t); }, [cur?.status]);
  const rep = reports.value[id];
  const write = async (warden) => { setAct('writing'); try { await api.writeReport({ campaign: id, warden }); location.hash = `#/report/${id}`; } catch (e) { setAct(String(e.message || e)); } };
  const stop = async () => { setAct('stopping'); setConfirm(false); try { await api.stop(id); setAct(null); st.reload(); } catch (e) { setAct(`Could not stop it: ${e.message || e}`); } };
  return html`<div class="campaign"><${Async} state=${st} what="Tracing the path">${({ c: c0, tapes, con: con0 }) => {
    const con = con2 || con0;
    const c = { ...c0, ...(campaigns.value.find((x) => x.id === id) || {}), runs: c0.runs };
    const cfg = c.config, list = rooms.value, ids = cfg.tasks[0] === 'all' ? list.map((r) => r.id) : cfg.tasks;
    const plan = []; for (let k = 0; k < cfg.repeat; k++) ids.forEach((t) => plan.push({ task: t, rep: k + 1 }));
    const used = new Set();
    const steps = plan.map((p) => { const r = c.runs.find((x) => x.task === p.task && !used.has(x.run_id)); if (r) used.add(r.run_id); const live = r && liveRuns.value.find((x) => x.run_id === r.run_id); return { ...p, run: live ? { ...r, ...live } : r }; });
    const running = c.status === 'running', over = ['done', 'stopped', 'failed'].includes(c.status), done = c.runs.filter((r) => !r.live);
    const filed = c.report || rep?.state === 'done', judging = rep?.state === 'judging' && !filed, graded = done.filter((r) => !r.stopped && !r.lost).length;
    const cost = done.reduce((a, r) => a + (r.cost_usd || 0), 0), time = done.reduce((a, r) => a + r.agent_s, 0);
    return html`
    <header class="page-head"><div><p class="label"><a class="link" href="#/archive">archive</a> / campaign ${c.id}</p><h1 class="stencil">${c.label}</h1>
        <p class="page-sub"><${Lamp} state=${running ? 'live' : c.status === 'queued' ? 'off' : c.status === 'stopped' ? 'stopped' : c.status === 'failed' || c.progress.failed ? 'fail' : 'pass'} pulse=${running} /> ${c.stopping && running ? 'stopping' : c.status}${c.started ? ` · entered ${ago(c.started)}` : ` · created ${ago(c.created)}`}${cfg.notes ? html` · <em>${cfg.notes}</em>` : ''}</p></div>
      <div class="page-actions">
        ${filed ? html`<${Btn} href=${`#/report/${c.id}`} kind="lamp" icon="arrow">Read the report<//>`
          : judging ? html`<${Btn} href=${`#/report/${c.id}`} icon="arrow"><${Lamp} state="live" pulse /> The Warden is at work<//>`
          : over && graded ? html`<span class="quiet">No report yet.</span><${Btn} onClick=${() => write(false)} disabled=${act === 'writing'} title="Free: the harness writes the numbers, no model is asked">Write it, numbers only<//>${session.value?.claude?.ready ? html`<${Btn} onClick=${() => write(true)} disabled=${act === 'writing'} title="The Warden reads every tape and writes the story. This uses Claude and costs money.">Ask the Warden<//>` : ''}`
          : !over && cfg.warden?.enabled ? html`<span class="quiet">The Warden reports when the path ends.</span>` : over && !graded ? html`<span class="quiet">Nothing was graded, so there is nothing to report.</span>` : ''}
        ${(running || c.status === 'queued') && (c.stopping || act === 'stopping' ? html`<span class="quiet" role="status">Stopping: the sandbox is being torn down.</span>` : confirm ? html`<span class="confirm">Stop it? The current sandbox is torn down. <${Btn} kind="danger" onClick=${stop}>Stop<//> <${Btn} onClick=${() => setConfirm(false)}>Keep going<//></span>` : html`<${Btn} icon="stop" onClick=${() => setConfirm(true)}>${running ? 'Stop the campaign' : 'Drop from the queue'}<//>`)}
      </div></header>
    ${act && act !== 'writing' && act !== 'stopping' && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${act}</p>`}
    ${rep?.state === 'failed' && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> The report could not be written. ${rep.note || ''}</p>`}
    ${c.error && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${c.error}</p>`}
    <div class="statrow">
      <${Stat} label="Rooms" value=${graded} unit=${`/ ${c.progress.total}`} sub=${running ? `${(c.current || []).length || 1} occupied now` : c.status} />
      <${Stat} label="Cleared" value=${c.progress.passed} tone="pass" sub=${`${Math.max(0, graded - c.progress.passed)} sealed${done.length > graded ? ` · ${done.length - graded} not graded` : ''}`} />
      <${Stat} label="Time inside" value=${mins(time)} sub="agent time, rooms finished" />
      <${Stat} label="Cost" value=${usd(cost)} sub=${`${compact(done.reduce((a, r) => a + r.tokens, 0))} tokens`} />
    </div>
    <${Plate} title="The path" meta=${`${plan.length} room${plan.length === 1 ? '' : 's'}${cfg.repeat > 1 ? `, ${cfg.repeat} attempts each` : ''}, ${cfg.order}${cfg.parallel > 1 ? `, ${cfg.parallel} at once` : ''}`} class="path-plate">
      <ol class="path">${steps.map((s, i) => { const r = s.run, room = list.find((x) => x.id === s.task), o = r && outcome(r), state = !r ? (over ? 'never' : 'ahead') : o === 'live' ? 'now' : o === 'none' ? 'fail' : o;
        return html`<li key=${i} class=${cx('pathroom', `is-${state}`)}>
          <a class="pathroom-tile" href=${r ? `#/run/${r.run_id}` : `#/room/${s.task}`} aria-current=${state === 'now' ? 'step' : undefined}>
            <span class="pathroom-top"><${Numeral} n=${room?.designation} />${state === 'now' ? html`<${Lamp} state="live" pulse />` : state !== 'ahead' && state !== 'never' ? html`<${Lamp} state=${state} />` : html`<span class="pathroom-n">${i + 1}</span>`}</span>
            <span class="pathroom-title">${room?.title}</span>
            ${r ? html`<span class="pathroom-tape"><${Tape} tape=${tapes[r.run_id]} lanes=${2} span=${r.live ? r.budget_s * 0.5 : undefined} /></span>
              <span class="pathroom-out">${r.live ? html`<b>${r.phase === 'agent' ? 'subject inside' : r.phase}</b><span>${r.deadline ? `${clockStr(Math.max(0, r.deadline - Date.now() / 1000))} left` : clockStr(r.agent_s)} · ${r.commands} cmds</span>` : state === 'stopped' || state === 'lost' ? html`<b>${state}</b><span>${r.agent_s ? `${clockStr(r.agent_s)} · ` : ''}${r.commands != null ? `${r.commands} cmds · ` : ''}not graded</span>` : html`<b>${r.passed ? 'cleared' : 'sealed'} ${score(r.score)}</b><span>${clockStr(r.agent_s)} · ${r.commands} cmds${r.passed ? '' : ` · ${FAILURE[r.failure_class] || ''}`}</span>`}</span>`
              : html`<span class="pathroom-out"><b>${state === 'never' ? 'never entered' : 'ahead'}</b><span>${state === 'never' ? `the campaign ${c.status === 'done' ? 'ended' : c.status} first` : `${room?.limits.timeout_minutes} min on the clock`}</span></span>`}
            ${state === 'now' && html`<span class="pathroom-enter">Enter the room <${Icon} name="arrow" /></span>`}
          </a></li>`; })}</ol>
    <//>
    <div class="campaign-low">
      <${Plate} title="Terms"><dl class="terms">
        <div><dt>Adapter</dt><dd>${cfg.agent.adapter}</dd></div><div class="terms-wide"><dt>Command</dt><dd><code>${cfg.agent.command || cfg.agent.model || '–'}</code></dd></div>
        <div><dt>Clock</dt><dd>${cfg.limits.timeout_minutes ? `${cfg.limits.timeout_minutes} min` : "each room's own"}</dd></div><div><dt>Commands</dt><dd>${cfg.limits.max_commands || "each room's own"}</dd></div>
        <div><dt>Sandbox</dt><dd>${cfg.resources.cpus || cfg.resources.memory ? `${cfg.resources.cpus || '–'} cpu · ${cfg.resources.memory || '–'}` : "each room's own"}</dd></div><div><dt>Warden</dt><dd>${cfg.warden?.enabled ? 'will judge and report' : 'off'}</dd></div></dl><//>
      <${Plate} title="Console" meta="the campaign process's own output"><pre class="console">${con?.text || 'No output yet.'}</pre><//>
    </div>`; }}<//></div>`;
}
