// Holding the cube: the control in the top bar and the lock bar every page wears while it is held.
// Held, the mechanism starts nothing new; the bar says whether work is still finishing or it is safe to shut down.
// See docs/control-room.md, "Pausing".
import { html, cx, useState, useEffect, useRef } from '../lib/h.js';
import { hold, campaigns, liveRuns, des, holdCube, releaseCube } from '../lib/store.js';
import { Btn, Icon, Lamp } from './ui.js';
import { ago, ms, plural, lostModel } from '../lib/fmt.js';

export const STOP_SERVICE = 'systemctl --user stop hypercube-control';
const hhmm = (t) => (ms(t) ? new Date(ms(t)).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }) : '');
const byId = (id) => campaigns.value.find((c) => c.id === id);
// the attempts under way, as "room 05 (label)" links
const under = () => liveRuns.value.map((r, i) => html`${i ? ', ' : ''}<a class="link" href=${`#/run/${r.run_id}`}>room ${des(r.task)}</a> <span class="hold-who">(${r.label})</span>`);
const left = (c) => Math.max(0, c.progress.total - c.progress.done);

function useAct() {
  const [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  const run = async (fn) => { setBusy(true); setErr(null); try { await fn(); return true; } catch (e) { setErr(String(e.message || e)); return false; } finally { setBusy(false); } };
  return { busy, err, run };
}

// The top bar's control. Not held: a button that opens the two ways to hold. Held: a chip, because the lock
// bar below carries the state and the release.
export function HoldControl() {
  const h = hold.value, [open, setOpen] = useState(false), [sure, setSure] = useState(false), act = useAct(), box = useRef();
  useEffect(() => {
    if (!open) return undefined;
    const out = (e) => { if (!box.current?.contains(e.target)) setOpen(false); }, key = (e) => { if (e.key === 'Escape') setOpen(false); };
    addEventListener('pointerdown', out); addEventListener('keydown', key);
    return () => { removeEventListener('pointerdown', out); removeEventListener('keydown', key); };
  }, [open]);
  useEffect(() => { if (!open) setSure(false); }, [open]);
  if (!h) return null;
  if (h.held) return html`<a class=${cx('livechip is-held', !h.quiet && 'is-busy')} href="#holdbar" onClick=${(e) => { e.preventDefault(); scrollTo({ top: 0, behavior: 'smooth' }); }} title=${h.quiet ? 'The cube is held and nothing is under way' : 'The cube is held; work under way is still finishing'}><${Icon} name="lock" size=${14} /><span>${h.quiet ? 'held' : 'holding'}</span></a>`;
  const live = liveRuns.value, busy = h.running.length > 0, queued = h.queued;
  const go = async (now) => { if (await act.run(() => holdCube(now))) setOpen(false); };
  return html`<span class="holdctl" ref=${box}>
    <button type="button" class=${cx('holdbtn', open && 'is-open')} aria-expanded=${String(open)} aria-haspopup="dialog" title="Hold the cube: stop starting work, so the control room or the machine can be shut down and picked up later" onClick=${() => setOpen(!open)}><${Icon} name="pause" size=${14} /><span>Hold</span></button>
    ${open && html`<div class="holdpop" role="dialog" aria-label="Hold the cube">
      <p class="holdpop-title">Hold the cube</p>
      <p class="holdpop-lead">Nothing new starts until you release it. The hold is kept on disk, so it outlives a restart of the control room and of the machine.</p>
      ${!busy ? html`
        <p class="holdpop-note">Nothing is under way${queued ? html`; ${plural(queued, 'queued campaign')} will wait` : ''}. It is safe to shut down as soon as it is held.</p>
        <div class="holdpop-acts"><${Btn} kind="lamp" icon="lock" disabled=${act.busy} onClick=${() => go(false)}>Hold the cube<//></div>`
      : sure ? html`
        <p class="holdpop-note is-danger"><b>Cut ${live.length > 1 ? `${live.length} attempts` : 'the attempt'} off?</b> ${live.length ? html`What the subject has done in ${under()} is thrown away. ` : ''}It is not graded and does not count as a failure; it runs again from the start after release. Attempts already graded are kept.</p>
        <div class="holdpop-acts"><${Btn} kind="danger" disabled=${act.busy} onClick=${() => go(true)}>Cut off and hold<//><${Btn} onClick=${() => setSure(false)}>Back<//></div>`
      : html`
        <div class="holdpop-opt">
          <${Btn} kind="lamp" icon="lock" disabled=${act.busy} onClick=${() => go(false)}>Hold after this attempt<//>
          <p>${live.length ? html`${under()} finishes and is graded as usual. ` : 'The attempt under way finishes and is graded as usual. '}Then the campaign pauses and it is safe to shut down.</p></div>
        <div class="holdpop-opt">
          <${Btn} icon="stop" disabled=${act.busy} onClick=${() => setSure(true)}>Hold now<//>
          <p>Cuts the attempt under way off. It is not graded and runs again from the start after release.</p></div>`}
      ${act.err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> The cube could not be held: ${act.err}</p>`}
    </div>`}</span>`;
}

// The lock bar: under the top bar on every page while the cube is held.
export function HoldBar() {
  const h = hold.value, [sure, setSure] = useState(false), act = useAct();
  useEffect(() => { if (!h?.held || h.quiet) setSure(false); }, [h?.held, h?.quiet]);
  if (!h?.held) return null;
  const live = liveRuns.value, cutting = !h.quiet && h.now;
  const paused = h.paused.map(byId).filter(Boolean), q = h.queued;
  const queuedLine = q ? `${plural(q, 'queued campaign')} ${q === 1 ? 'waits' : 'wait'}${paused.length ? ' behind it' : ''}.` : '';
  return html`<section id="holdbar" class=${cx('holdbar', h.quiet ? 'is-quiet' : 'is-busy')} role="status" aria-label="The cube is held">
    <div class="holdbar-plate">
      <span class="holdbar-bolt" aria-hidden="true"><${Icon} name="lock" size=${20} /></span>
      <div class="holdbar-word"><b>${h.quiet ? 'Cube held' : cutting ? 'Cutting off' : 'Holding'}</b><span title=${h.since ? new Date(ms(h.since)).toString() : ''}>since ${hhmm(h.since)} · ${ago(h.since)}</span></div>
      <div class="holdbar-text">
        ${h.quiet ? html`
          <p class="holdbar-lead"><${Lamp} state="paused" /> Nothing is under way. It is safe to shut down.</p>
          <p>Stop the control room with <code>${STOP_SERVICE}</code>, or shut the machine down. The hold is kept on disk: when it is back up nothing starts until you release it here or with <code>hypercube resume</code>.</p>
          ${paused.map((c) => html`<p key=${c.id}>On release <a class="link" href=${`#/campaign/${c.id}`}>${c.label}</a> picks up where it left off: ${c.progress.done} of ${c.progress.total} attempts graded and kept, ${left(c)} to go${c.requeued ? ` (${plural(c.requeued, 'cut-off attempt')} ${c.requeued === 1 ? 'runs' : 'run'} again)` : ''}.${lostModel(c) ? ` It lost its model server, so it also waits until that answers${c.paused.model?.answers ? ', which it now does' : ''}.` : ''}</p>`)}
          ${(queuedLine || !paused.length) && html`<p>${!paused.length ? 'No campaign was running. ' : ''}${queuedLine}</p>`}`
        : cutting ? html`
          <p class="holdbar-lead"><${Lamp} state="live" pulse /> Cutting the attempt under way off. Do not shut down yet.</p>
          <p>${live.length ? html`The sandbox of ${under()} is being torn down. ` : 'The sandbox is being torn down. '}The attempt is not graded and runs again from the start after release. ${queuedLine}</p>`
        : html`
          <p class="holdbar-lead"><${Lamp} state="live" pulse /> Finishing the attempt under way. Do not shut down yet.</p>
          <p>${live.length ? html`${under()} is graded as usual when it ends. ` : 'It is graded as usual when it ends. '}Nothing new starts after it. ${queuedLine}</p>`}
        ${act.err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${act.err}</p>`}
      </div>
      <div class="holdbar-acts">
        ${sure ? html`<span class="confirm">Cut it off? It is not graded and runs again from the start. <${Btn} kind="danger" disabled=${act.busy} onClick=${async () => { await act.run(() => holdCube(true)); setSure(false); }}>Cut off<//> <${Btn} onClick=${() => setSure(false)}>Let it finish<//></span>`
          : html`${!h.quiet && !cutting && html`<${Btn} icon="stop" onClick=${() => setSure(true)}>Cut it off now<//>`}
            <${Btn} kind=${h.quiet ? 'lamp' : 'plain'} icon="unlock" disabled=${act.busy} onClick=${() => act.run(releaseCube)} title=${h.quiet ? 'The paused campaign continues from its next unfinished attempt, then the queue' : cutting ? 'Take the hold back: the cut-off attempt runs again straight away' : 'Take the hold back: the campaign carries on as if nothing had happened'}>${h.quiet ? 'Release the cube' : 'Release'}<//>`}
      </div>
    </div></section>`;
}
