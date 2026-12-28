// A campaign that lost its model: the note its page wears while it waits for the model server, and the readout
// of what the control room sees there. Losing the model is nobody's verdict: the attempts it cut off are not
// scored, and the campaign starts again by itself once the server answers. See docs/control-room.md, "Losing
// the model".
import { html, cx, useState, useEffect } from '../lib/h.js';
import { Lamp } from './ui.js';
import { campaigns } from '../lib/store.js';
import { ago, hms, ms, now, plural } from '../lib/fmt.js';

const LOADING = /loading/i;
const secs = (t) => { const s = Math.max(0, Math.round((now() - ms(t)) / 1000)); return s < 90 ? `${s} s ago` : ago(t); };
export const bare = (url) => String(url || '').replace(/^https?:\/\//, '').replace(/\/$/, '');
const nth = (n) => (n === 1 ? 'once' : n === 2 ? 'twice' : `${n} times`);

// What is being done about it, as one word the rest is worded from:
//   back        the server answers again: the campaign starts as soon as it may
//   restarting  the restart command is running
//   loading     the server is up and loading its model
//   retry       the restart command has run and the server is still silent; a try is left
//   armed       a restart command is set and has not run yet
//   you         nothing more is tried: it waits for a person to bring the server back
export function modelState(m) {
  const r = m?.restart;
  if (!m) return 'you';
  if (m.answers) return 'back';
  if (r && r.used && r.code == null) return 'restarting';
  if (LOADING.test(m.seen || '')) return 'loading';
  if (r && r.used >= r.max) return 'you';
  return r ? (r.used ? 'retry' : 'armed') : 'you';
}

// one line for places with no room for the readout (the queue, the lock bar, a notice)
export function modelLine(m) {
  const s = modelState(m), r = m?.restart;
  return s === 'back' ? 'Its model server answers again.'
    : s === 'restarting' ? `The restart command is running (try ${r.used} of ${r.max}).`
    : s === 'loading' ? 'The server is up and loading its model.'
    : s === 'retry' ? `The restart command ran ${nth(r.used)} and the server is still silent.`
    : s === 'armed' ? 'The restart command runs if the server stays silent.'
    : r ? `The restart command ran ${nth(r.used)} without effect. It waits for you.` : 'It waits for you to bring the server back.';
}

function useTick(every = 1000) { const [, set] = useState(0); useEffect(() => { const t = setInterval(() => set((n) => n + 1), every); return () => clearInterval(t); }, [every]); }

// The readout: the address, when it was lost, what the last probe saw, and the restart command's tries.
// `idle` says why the control room is not asking right now ('held' or 'busy'): it only asks, and only restarts,
// when the campaign could start.
export function ModelWatch({ m, id, idle }) {
  useTick();
  const r = m.restart, s = modelState(m), up = m.answers === true, loading = s === 'loading';
  return html`<dl class="modelwatch" aria-label="The model server">
    <div><dt>Model server</dt><dd><code>${bare(m.url) || 'unknown'}</code></dd><dd class="modelwatch-sub">${idle === 'held' ? 'not asked while the cube is held' : idle === 'busy' ? 'not asked while another campaign runs' : 'asked every few seconds while it is silent'}</dd></div>
    <div><dt>Stopped answering</dt><dd><b>${hms(m.lost_at)}</b> <span class="dim">${ago(m.lost_at)}</span></dd><dd class="modelwatch-sub">${m.detail ? html`<code>${m.detail}</code>` : 'no answer'}</dd></div>
    <div class=${cx(up && 'is-up')}><dt>Last probe</dt>
      <dd class="modelwatch-probe"><${Lamp} state=${up || loading ? 'live' : 'off'} pulse=${loading} /><b>${m.checked == null ? 'not asked yet' : up ? 'answers' : loading ? 'loading its model' : 'no answer'}</b>${m.checked != null && html` <span class="dim">${hms(m.checked)} · ${secs(m.checked)}</span>`}</dd>
      <dd class="modelwatch-sub">${m.seen ? html`<code>${m.seen}</code>` : 'The control room has not asked since the campaign paused.'}</dd></div>
    <div><dt>Restart command</dt>
      ${r ? html`<dd class="modelwatch-probe"><span class="tries" role="img" aria-label=${`${r.used} of ${r.max} tries used`}>${Array.from({ length: r.max }, (_, i) => html`<i class=${cx(i < r.used && 'is-used', i === r.used - 1 && r.code == null && 'is-running')}></i>`)}</span><b>${r.used ? `${r.used} of ${r.max} tries used` : 'not run yet'}</b>${r.used ? html` <span class="dim">${r.code == null ? 'running now' : `${hms(r.last)} · exit ${r.code}`}</span>` : ''}</dd>
        <dd class="modelwatch-sub"><code>${r.command}</code></dd>
        ${r.used > 0 && id && html`<dd class="modelwatch-sub">Its output is in <code>runs/_campaigns/${id}/model-restart.log</code></dd>`}`
      : html`<dd><b>none set</b></dd><dd class="modelwatch-sub">Nothing is restarted for you. A campaign started with <code>--model-restart</code> has its server restarted, twice at most.</dd>`}</div>
  </dl>`;
}

// The note on the campaign page: what is being done, where it picks up, what was cut off, then the readout.
export function ModelNote({ c, graded, toGo, cutOff, pick, repeat, held }) {
  const m = c.paused.model || {}, s = modelState(m), r = m.restart, cut = m.cut ?? c.requeued ?? cutOff ?? 0;
  const lead = s === 'back' ? 'The model server answers again.'
    : s === 'restarting' ? `Restarting the model server: try ${r.used} of ${r.max}.`
    : s === 'loading' ? 'The model server is up and loading its model.'
    : s === 'retry' ? `Waiting for the model server. The restart command ran and it is still silent${r.code ? ` (exit ${r.code})` : ''}.`
    : s === 'armed' ? 'Waiting for the model server.'
    : 'Waiting for you: the model server is down.';
  const what = s === 'back' ? null
    : s === 'restarting' ? 'The control room is running the restart command now.'
    : s === 'loading' ? 'Nothing needs doing.'
    : s === 'retry' ? 'It is run once more if the server stays silent.'
    : s === 'armed' ? 'The restart command runs if the server stays silent.'
    : r ? `The restart command ran ${nth(r.used)} and the server still does not answer. Nothing more is tried: bring it back by hand.`
    : 'No restart command is set, so nothing is tried: bring it back by hand.';
  const busy = s === 'restarting' || s === 'loading';
  const idle = held ? 'held' : campaigns.value.some((x) => x.status === 'running') ? 'busy' : null;
  const parked = idle === 'held' ? 'Nothing is asked or restarted while the cube is held.' : 'Nothing is asked or restarted while another campaign runs.';
  return html`<section class=${cx('holdnote is-model', `is-${s}`)} role="status">
    <span class="holdnote-word"><${Lamp} state="paused" size="lg" /> Model lost</span>
    <div class="holdnote-text">
      <p class="holdnote-lead"><${Lamp} state=${s === 'back' || busy ? 'live' : s === 'you' ? 'fail' : 'off'} pulse=${busy} /> ${lead}</p>
      <p>${idle && s !== 'back' && s !== 'restarting' ? `${parked} ` : what ? `${what} ` : ''}${pick ? html`The campaign picks up at <b>room ${pick.room?.designation}, attempt ${pick.rep} of ${repeat}</b>` : 'The campaign picks up with the attempts that have no verdict yet'}${held ? (s === 'back' ? ' when the cube is released.' : ' once the server answers and the cube is released.') : s === 'back' ? ' as soon as nothing else is running.' : idle ? ' once the server answers and that campaign is through.' : ' by itself as soon as the server answers.'}</p>
      <p>${cut === 0 && m.cut === 0 ? 'It went away between attempts, so none was cut off. ' : ''}${cut ? html`<b>${plural(cut, 'attempt')} lost ${cut === 1 ? 'its' : 'their'} model</b> and ${cut === 1 ? 'was' : 'were'} cut off: not scored, not a failure, run again from the start. ` : ''}<b>${graded} of ${c.progress.total}</b> attempts are graded and kept. <b>${toGo}</b> to go.</p>
    </div>
    <${ModelWatch} m=${m} id=${c.id} idle=${idle} />
  </section>`;
}
