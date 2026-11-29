// Traps: each grader check is a device mounted in the room. Armed and unreadable while the subject works
// (the graders are hidden from it), then at grading they fire one by one: disarmed, sprung, or left shrouded.
// The device says what kind of trap it is: lethal (required), scoring (weighted), penalty (scales the score).
import { html, cx, useState } from '../lib/h.js';
import { Icon, TRAP_CLASS, TYPE_NAME } from './ui.js';
import { score } from '../lib/fmt.js';

const tag = (c) => { const k = TRAP_CLASS(c); return k === 'lethal' ? 'lethal' : k === 'penalty' ? `×${1 - c.penalty}` : String(c.weight); };
const WORD = { armed: 'armed', disarmed: 'disarmed', sprung: 'sprung', shrouded: 'shrouded' };

export function TrapDevice({ c, state = c.state || 'armed', shroud, firing, stat, fresh }) {
  const k = TRAP_CLASS(c);
  return html`<li class=${cx('trap', `trap--${k}`, `is-${state}`, shroud && state === 'armed' && 'is-shrouded-title', firing && 'is-firing', fresh && 'is-fresh')} tabindex="0">
    <span class="iris" aria-hidden="true"><i></i></span>
    <span class="trap-tag" title=${k === 'lethal' ? 'required: if it springs, the room is sealed whatever the score' : k === 'penalty' ? `penalty: if it springs, the score is multiplied by ${1 - c.penalty}` : `worth ${c.weight} points of the score`}>${tag(c)}</span>
    <span class="trap-body"><span class="trap-title" title=${c.title}>${c.title}</span>
      ${state !== 'armed' && c.detail ? html`<span class="trap-detail">${c.detail}</span>` : html`<span class="trap-detail"><${Icon} name=${c.type} size=${12} /> ${TYPE_NAME[c.type] || c.type}${stat ? (stat.attempts ? ` · disarmed in ${stat.passed} of ${stat.attempts} ${stat.attempts === 1 ? 'attempt' : 'attempts'}` : ' · never fired on a subject') : ''}</span>`}</span>
    <span class="trap-state">${WORD[state]}${state !== 'armed' && state !== 'shrouded' && c.weight ? html` <b>${score(c.score)}</b>` : ''}</span>
  </li>`;
}

// The wall of traps in a live room, with the score weighing in as they fire.
export function TrapWall({ store }) {
  store.version.value;
  const [peek, setPeek] = useState(false);
  const grading = ['grade', 'shots', 'done'].includes(store.phase), fired = store.traps.filter((c) => c.state !== 'armed').length;
  const thr = store.task?.pass_threshold ?? 0.9, max = store.pointsMax || 1, got = store.points / max;
  const now = performance.now(), dead = store.voided;
  if (dead) return html`<div class="trapwall is-void">
    <div class="trapwall-head"><span class="label">Traps</span><span class="trapwall-count">${fired ? `${fired} of ${store.traps.length} fired before it ended` : 'never fired'}</span></div>
    <p class="quiet trapwall-void">${dead === 'stopped' ? (store.heldCut === 'model' ? 'This attempt lost its model server, so it was not scored; the campaign runs it again from the start.' : store.heldCut ? 'This attempt was cut off when the cube was held, so it was not graded; the campaign runs it again from the start.' : 'This attempt was stopped by hand, so it was not graded.') : 'The process died before grading.'} The devices below are what would have fired.</p>
    <ul class="traps traps--void">${store.traps.map((c) => html`<${TrapDevice} key=${c.id} c=${c} />`)}</ul></div>`;
  return html`<div class=${cx('trapwall', grading && 'is-grading')}>
    <div class="trapwall-head"><span class="label">Traps</span>
      <span class="trapwall-count">${grading ? `${fired} of ${store.traps.length} fired` : `${store.traps.length} armed · hidden from the subject`}</span>
      ${!grading && html`<button type="button" class="link" aria-pressed=${String(peek)} onClick=${() => setPeek(!peek)}>${peek ? 'shroud' : 'peek'}</button>`}</div>
    <div class="weigh" role="meter" aria-label="score so far" aria-valuenow=${got.toFixed(2)} aria-valuemin="0" aria-valuemax="1">
      <div class="weigh-bar"><i style=${`transform:scaleX(${got})`}></i><span class="weigh-thr" style=${`left:${thr * 100}%`}></span></div>
      <div class="weigh-read"><span>score <b>${grading ? score(store.result?.score ?? got) : '–.––'}</b></span><span>needs ${score(thr)}</span></div></div>
    <ul class="traps">${store.traps.map((c) => html`<${TrapDevice} key=${c.id} c=${c} shroud=${!peek} firing=${store.firing === c.id && !store.result} fresh=${c.firedAt && now - c.firedAt < 1200} />`)}</ul>
  </div>`;
}
