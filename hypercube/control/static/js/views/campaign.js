// A campaign: the subject's path through its rooms, the room it is in now, and what has happened so far.
// Machine world.
import { html, cx, useEffect, useLayoutEffect, useRef, useState } from '../lib/h.js';
import { api } from '../lib/api.js';
import { rooms, des, campaigns, liveRuns, reports, session, hold } from '../lib/store.js';
import { Plate, Lamp, Numeral, Outcome, Btn, Icon, Async, useAsync, Tape, Stat } from '../components/ui.js';
import { ago, clockStr, score, usd, compact, mins, FAILURE, outcome, campWord, plural, ms, lostModel } from '../lib/fmt.js';
import { ModelNote, bare } from '../components/modelwatch.js';
import { pathOf } from '../lib/path.js';

// The trace: the path to scale. One segment a room that was entered, as wide as the time the subject spent inside,
// in the order it went: where the campaign's hours went, at a glance. A segment and its tile light each other.
function Trace({ steps, list, hot, setHot }) {
  const went = steps.map((s, i) => ({ s, i, r: s.run, t: s.run ? Math.max(0, s.run.agent_s || 0) : 0 })).filter((x) => x.r && (x.t > 0 || x.r.live));
  const total = went.reduce((a, x) => a + x.t, 0);
  if (went.length < 2 || !total) return null;
  // a scale under the bar: a tick every so many minutes of the subject's own time, so a width can be read as a time
  const every = total <= 20 * 60 ? 5 : total <= 90 * 60 ? 10 : total <= 240 * 60 ? 30 : 60;
  return html`<div class="trace">
    <div class="trace-bar" role="group" aria-label="Time inside each room, to scale, in the order the subject went">${went.map(({ s, i, r, t }) => { const o = outcome(r), room = list.find((x) => x.id === s.task);
      return html`<a key=${i} class=${cx('trace-seg', `is-${o === 'none' ? 'fail' : o}`, hot === i && 'is-hot')} style=${`flex:${Math.max(t, total / 400)} 1 0`} href=${`#/run/${r.run_id}`} onMouseEnter=${() => setHot(i)} onMouseLeave=${() => setHot(null)} onFocus=${() => setHot(i)} onBlur=${() => setHot(null)}
        title=${`Step ${i + 1}, room ${room?.designation}: ${r.live ? 'the subject is inside' : o === 'pass' ? `cleared ${score(r.score)}` : o === 'fail' || o === 'none' ? `sealed ${score(r.score)}` : `${o}, not graded`} · ${clockStr(t)} inside`} aria-label=${`Step ${i + 1}, room ${room?.designation}, ${clockStr(t)} inside`}><b>${room?.designation}</b></a>`; })}</div>
    <div class="trace-scale" aria-hidden="true" style=${`--tick:${((every * 60) / total) * 100}%`}></div>
    <div class="trace-foot"><span class="trace-say">time inside each room, to scale, in the order entered · a tick every ${every} min</span><span>${mins(total)}</span></div></div>`;
}

// The path itself: the rooms in the order the subject takes them, read like a page: left to right, and at the end
// of a row the rail drops, runs back under the row and comes down on the first room of the next. The rail the
// subject has been along is drawn bright; the rail ahead is dim. Every room says which step it is, because its big
// number is the room's own and a path need not take the rooms in their order. On a phone the path is one file
// down the page.
function PathLine({ c, steps, next, over, paused, cutting, tapes, list }) {
  const cfg = c.config, el = useRef(), [cols, setCols] = useState(0), [hot, setHot] = useState(null);
  useLayoutEffect(() => {
    const ol = el.current; if (!ol) return undefined;
    const put = () => setCols(innerWidth <= 720 ? 1 : Math.max(1, Math.floor((ol.clientWidth + 22) / 198)));
    put(); const ro = new ResizeObserver(put); ro.observe(ol);
    return () => ro.disconnect();
  }, []);
  const n = cols || 1, file = n === 1, rows = Math.ceil(steps.length / n);
  return html`<${Trace} steps=${steps} list=${list} hot=${hot} setHot=${setHot} />
      <ol class=${cx('path', file && 'path--file')} ref=${el} style=${`--cols:${n}`}>${steps.map((s, i) => { const r = s.run, room = list.find((x) => x.id === s.task), o = r && outcome(r), held = !r && !over && (paused || c.pausing), at = i === next && held && !cutting, state = !r ? (over ? 'never' : at ? 'pickup' : held ? 'held' : 'ahead') : o === 'live' ? 'now' : o === 'none' ? 'fail' : o;
        const row = Math.floor(i / n), k = i % n, go = i === steps.length - 1 ? null : file ? 'south' : k === n - 1 ? null : 'east', went = !!steps[i + 1]?.run;
        return html`<li key=${i} class=${cx('pathroom', `is-${state}`, go && `go-${go}`, went && 'went', hot === i && 'is-hot')} style=${file ? undefined : `grid-row:${2 * row + 1};grid-column:${k + 1}`} onMouseEnter=${() => r && setHot(i)} onMouseLeave=${() => setHot(null)}>
          <a class="pathroom-tile" href=${r ? `#/run/${r.run_id}` : s.cut ? `#/run/${s.cut[s.cut.length - 1].run_id}` : `#/room/${s.task}`} aria-current=${state === 'now' ? 'step' : undefined}>
            <span class="pathroom-top"><${Numeral} n=${room?.designation} /><span class="pathroom-at"><span class="pathroom-n" title=${`Step ${i + 1} of ${steps.length}`}><span class="sr">step </span>${i + 1}</span>${state === 'now' ? html`<${Lamp} state="live" pulse />` : state === 'pickup' ? html`<${Icon} name="lock" size=${14} />` : state !== 'ahead' && state !== 'never' && state !== 'held' ? html`<${Lamp} state=${state} />` : ''}</span></span>
            <span class="pathroom-title" title=${room?.title}>${cfg.repeat > 1 ? html`<i class="pathroom-rep">${s.rep}/${cfg.repeat}</i> ` : ''}${room?.title}</span>
            ${r ? html`<span class="pathroom-tape"><${Tape} tape=${tapes[r.run_id]} lanes=${2} span=${r.live ? r.budget_s * 0.5 : undefined} /></span>
              <span class="pathroom-out">${r.live ? html`<b>${r.called ? 'time called' : r.phase === 'agent' ? 'subject inside' : r.phase}</b><span>${r.deadline ? `${clockStr(Math.max(0, r.deadline - Date.now() / 1000))} left` : clockStr(r.agent_s)} · ${r.commands} cmds</span>` : state === 'stopped' || state === 'lost' ? html`<b>${state}</b><span>${r.agent_s ? `${clockStr(r.agent_s)} · ` : ''}${r.commands != null ? `${r.commands} cmds · ` : ''}not graded</span>` : html`<b>${r.passed ? 'cleared' : 'sealed'} ${score(r.score)}</b><span>${clockStr(r.agent_s)} · ${r.commands} cmds${r.passed ? (r.called ? ' · time was called' : '') : ` · ${FAILURE[r.failure_class] || ''}`}</span>`}</span>`
              : html`<span class="pathroom-out"><b>${state === 'never' ? 'never entered' : state === 'pickup' ? (paused ? 'picks up here' : 'pauses here') : state === 'held' ? 'waiting' : 'ahead'}</b><span>${state === 'never' ? `the campaign ${c.status === 'done' ? 'ended' : c.status} first` : s.cut ? `${s.cut.some((x) => x.inference_lost) ? 'lost its model' : 'cut off'}${s.cut.length > 1 ? ` ${s.cut.length} times` : s.cut[0].agent_s ? ` at ${clockStr(s.cut[0].agent_s)}` : ''} · runs again from the start` : `${room?.limits.timeout_minutes} min on the clock`}</span></span>`}
            ${r?.live && c.pausing && html`<span class="pathroom-last">${cutting ? 'being cut off: runs again' : 'last attempt before the hold'}</span>`}
            ${state === 'now' && html`<span class="pathroom-enter">Enter the room <${Icon} name="arrow" /></span>`}
          </a></li>`; })}
        ${!file && Array.from({ length: Math.max(0, rows - 1) }, (_, row) => html`<li key=${`turn${row}`} class=${cx('path-turn', steps[(row + 1) * n]?.run && 'went')} role="presentation" aria-hidden="true" style=${`grid-row:${2 * row + 2}`}></li>`)}</ol>`;
}

export function CampaignView({ id }) {
  const st = useAsync(async () => { const c = await api.campaign(id); const [tapes, con] = await Promise.all([api.tapes(c.runs.map((r) => r.run_id)), api.console?.(id).catch(() => null)]); return { c, tapes, con }; }, [id]);
  const [confirm, setConfirm] = useState(false), [act, setAct] = useState(null);
  // follow it: when the stream says the campaign moved (a room entered or left, a status change), fetch it again
  const cur = campaigns.value.find((x) => x.id === id), sig = cur ? `${cur.status}/${cur.resumes || 0}/${cur.pausing ? 1 : 0}/${cur.run_ids?.length}/${cur.progress?.done}/${(cur.current || []).map((x) => x.run_id + x.phase).join()}` : '';
  useEffect(() => { if (sig && st.data) st.reload(); }, [sig]);
  const [con2, setCon2] = useState(null);
  useEffect(() => { if (cur?.status !== 'running' || !api.console) return undefined; const t = setInterval(() => api.console(id).then(setCon2).catch(() => {}), 3000); return () => clearInterval(t); }, [cur?.status]);
  const rep = reports.value[id];
  const write = async (warden) => { setAct('writing'); try { await api.writeReport({ campaign: id, warden }); location.hash = `#/report/${id}`; } catch (e) { setAct(String(e.message || e)); } };
  const stop = async () => { setAct('stopping'); setConfirm(false); try { await api.stop(id); setAct(null); st.reload(); } catch (e) { setAct(`Could not stop it: ${e.message || e}`); } };
  return html`<div class="campaign"><${Async} state=${st} what="Tracing the path">${({ c: c0, tapes, con: con0 }) => {
    const con = con2 || con0;
    const c = { ...c0, ...(campaigns.value.find((x) => x.id === id) || {}), runs: c0.runs };
    const cfg = c.config, list = rooms.value, h0 = hold.value, paused = c.status === 'paused';
    const { ids, steps, next, toGo, ended } = pathOf(c, c.runs, list, liveRuns.value);      // the attempts in order, and the run that answers each (lib/path.js)
    const cutting = !!c.pausing && (c.pausing.now || !!h0?.now);
    const pick = next >= 0 && !cutting ? { ...steps[next], room: list.find((x) => x.id === steps[next].task) } : null, h = h0;
    const running = c.status === 'running', over = ended, done = c.runs.filter((r) => !r.live);
    const filed = c.report || rep?.state === 'done', judging = rep?.state === 'judging' && !filed, graded = done.filter((r) => !r.stopped && !r.lost).length, cutOff = done.length - graded;
    const cost = done.reduce((a, r) => a + (r.cost_usd || 0), 0), time = done.reduce((a, r) => a + r.agent_s, 0);
    return html`
    <header class="page-head"><div><p class="label"><a class="link" href="#/archive">archive</a> / campaign ${c.id}</p><h1 class="stencil wraps">${c.label}</h1>
        <p class="page-sub"><${Lamp} state=${running ? 'live' : c.status === 'queued' ? 'off' : paused ? 'paused' : c.status === 'stopped' ? 'stopped' : c.status === 'failed' || c.progress.failed ? 'fail' : 'pass'} pulse=${running} /> ${cutting ? 'cutting off' : campWord(c)}${c.status === 'queued' && h?.held ? ' · waiting for the cube to be released' : ''}${c.started ? ` · entered ${ago(c.started)}` : ` · created ${ago(c.created)}`}${c.resumes ? ` · resumed ${c.resumes === 1 ? 'once' : `${c.resumes} times`}${c.resumed ? `, last ${ago(c.resumed)}` : ''}` : ''}${cfg.notes ? html` · <em>${cfg.notes}</em>` : ''}</p></div>
      <div class="page-actions">
        <${Btn} href=${`#/launch?clone=${c.id}`} icon="replay" title="Open the launch bay with these terms, to run them again with one thing changed">Run it again<//>
        ${filed ? html`<${Btn} href=${`#/report/${c.id}`} kind="lamp" icon="arrow">Read the report<//>`
          : judging ? html`<${Btn} href=${`#/report/${c.id}`} icon="arrow"><${Lamp} state="live" pulse /> The Warden is at work<//>`
          : over && graded ? html`<span class="quiet">No report yet.</span><${Btn} onClick=${() => write(false)} disabled=${act === 'writing'} title="Free: the harness writes the numbers, no model is asked">Write it, numbers only<//>${session.value?.claude?.ready ? html`<${Btn} onClick=${() => write(true)} disabled=${act === 'writing'} title="The Warden reads every tape and writes the story. This uses Claude and costs money.">Ask the Warden<//>` : ''}`
          : !over && cfg.warden?.enabled ? html`<span class="quiet">The Warden reports when the path ends.</span>` : over && !graded ? html`<span class="quiet">Nothing was graded, so there is nothing to report.</span>` : ''}
        ${(running || c.status === 'queued' || paused) && (c.stopping || act === 'stopping' ? html`<span class="quiet" role="status">Stopping: the sandbox is being torn down.</span>` : confirm ? html`<span class="confirm">${paused ? `Abandon it? The ${plural(toGo, 'attempt')} still to go ${toGo === 1 ? 'is' : 'are'} never run; it cannot be resumed after this.` : 'Stop it? The current sandbox is torn down.'} <${Btn} kind="danger" onClick=${stop}>${paused ? 'Abandon' : 'Stop'}<//> <${Btn} onClick=${() => setConfirm(false)}>${paused ? 'Keep it paused' : 'Keep going'}<//></span>` : html`<${Btn} icon="stop" onClick=${() => setConfirm(true)}>${running ? 'Stop the campaign' : paused ? 'Abandon the campaign' : 'Drop from the queue'}<//>`)}
      </div></header>
    ${act && act !== 'writing' && act !== 'stopping' && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${act}</p>`}
    ${rep?.state === 'failed' && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> The report could not be written. ${rep.note || ''}</p>`}
    ${c.error && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${c.error}</p>`}
    ${lostModel(c) ? html`<${ModelNote} c=${c} graded=${graded} toGo=${toGo} cutOff=${cutOff} pick=${pick} repeat=${cfg.repeat} held=${!!h?.held} />`
    : (paused || c.pausing) && html`<section class=${cx('holdnote', paused ? (c.paused.reason === 'interrupted' ? 'is-cut' : 'is-paused') : 'is-holding')} role="status">
      <span class="holdnote-word">${paused ? html`<${Lamp} state="paused" size="lg" /> ${c.paused.reason === 'interrupted' ? 'Interrupted' : 'Paused'}` : html`<${Lamp} state="live" pulse size="lg" /> ${cutting ? 'Cutting off' : 'Holding'}`}</span>
      <div class="holdnote-text">
        ${paused ? html`
          <p>${c.paused.reason === 'interrupted' ? html`<b>Nobody asked for this:</b> ${c.paused.note || 'its process ended with attempts left'}, ${ago(c.paused.at)}. The machine went down or the process was killed.` : html`<b>Paused ${ago(c.paused.at)}</b> when the cube was held.`} The campaign is not over.</p>
          <p><b>${graded} of ${c.progress.total}</b> attempts are graded and kept; they are not run again. <b>${toGo}</b> to go.${cutOff ? ` ${cutOff === 1 ? 'One try was' : `${cutOff} tries were`} cut off part-way: not graded, not a failure. ${cutOff === 1 ? 'That attempt runs' : 'Those attempts run'} again from the start.` : ''}</p>
          <p>${pick ? html`It picks up at <b>room ${pick.room?.designation}, attempt ${pick.rep} of ${cfg.repeat}</b>` : 'It picks up with the attempts that have no verdict yet'}${h?.held ? ' when the cube is released, ahead of anything queued.' : c.paused.reason === 'interrupted' ? ' by itself, as soon as Docker answers.' : ' as soon as nothing else is running, ahead of anything queued.'}</p>`
        : cutting ? html`<p>The cube was held <b>now</b>: the attempt under way is being cut off. It is not graded and runs again from the start after release. Attempts already graded are kept.</p>`
        : html`<p>The cube was held ${ago(c.pausing.asked)}. The attempt under way <b>finishes and is graded as usual</b>; no new one starts after it${pick ? html`, so the campaign will pause before <b>room ${pick.room?.designation}, attempt ${pick.rep} of ${cfg.repeat}</b>` : ''}.</p>`}
      </div>
    </section>`}
    <div class="statrow">
      <${Stat} roll label="Rooms" value=${graded} unit=${`/ ${c.progress.total}`} sub=${c.pausing ? (cutting ? 'cutting off' : 'finishing, then pauses') : running ? `${(c.current || []).length || 1} occupied now` : paused ? `paused · ${toGo} to go` : c.status} />
      <${Stat} roll label="Cleared" value=${c.progress.passed} tone="pass" sub=${`${Math.max(0, graded - c.progress.passed)} sealed${cutOff ? (c.status === 'done' ? ` · ${cutOff} cut off and run again` : ended ? ` · ${cutOff} not graded` : ` · ${cutOff} cut off, ${cutOff === 1 ? 'runs' : 'run'} again`) : ''}`} />
      <${Stat} label="Time inside" value=${mins(time)} sub="agent time, rooms finished" />
      <${Stat} label="Cost" value=${usd(cost)} sub=${`${compact(done.reduce((a, r) => a + r.tokens, 0))} tokens`} />
    </div>
    <${Plate} title="The path" meta=${`${ids.length} room${ids.length === 1 ? '' : 's'}${cfg.repeat > 1 ? `, ${cfg.repeat} attempts each, a room at a time` : ''}, ${cfg.order}${cfg.parallel > 1 ? `, ${cfg.parallel} at once` : ''}`} class="path-plate">
      <${PathLine} c=${c} steps=${steps} next=${next} over=${over} paused=${paused} cutting=${cutting} tapes=${tapes} list=${list} />
    <//>
    <div class="campaign-low">
      <${Plate} title="Terms"><dl class="terms">
        <div><dt>Adapter</dt><dd>${cfg.agent.adapter}</dd></div><div class="terms-wide"><dt>Command</dt><dd><code>${cfg.agent.command || cfg.agent.model || '–'}</code></dd></div>
        <div><dt>Clock</dt><dd>${cfg.limits.timeout_minutes ? `${cfg.limits.timeout_minutes} min` : "each room's own"}</dd></div><div><dt>Commands</dt><dd>${cfg.limits.max_commands || "each room's own"}</dd></div>
        <div><dt>Sandbox</dt><dd>${cfg.resources.cpus || cfg.resources.memory ? `${cfg.resources.cpus || '–'} cpu · ${cfg.resources.memory || '–'}` : "each room's own"}</dd></div><div><dt>Warden</dt><dd>${cfg.warden?.enabled ? 'will judge and report' : 'off'}</dd></div><div><dt>Thinking reader</dt><dd>${cfg.reader?.enabled ? 'flags the interesting thinking' : 'off'}</dd></div>
        ${c.model_server && html`<div class="terms-wide"><dt>Model server</dt><dd><code>${bare(c.model_server)}</code> <span class="terms-note">${over ? 'was watched while a subject worked' : 'watched while a subject works: an attempt that loses it is not scored and runs again'}</span></dd></div>`}
        ${cfg.model_restart && html`<div class="terms-wide"><dt>Restart command</dt><dd><code>${cfg.model_restart}</code> <span class="terms-note">run twice at most if the server stays silent</span></dd></div>`}</dl><//>
      <${Plate} title="Console" meta="the campaign process's own output"><pre class="console">${con?.text || 'No output yet.'}</pre><//>
    </div>`; }}<//></div>`;
}
