// Travel: going from one page to another is moving through the structure, on one of its three axes.
//   east / west   along the corridor of the machine's sections, in the order the top bar lists them
//   down / up     deeper into a section and back out (the archive to one campaign, a dossier to one attempt)
//   open / shut   through the door: out of the machine into the light of a room, and back
//   cycle         through the airlock: the door shuts behind and parts on the control room, or the way out
// East, west, down and up are the browser's view transitions: the page that is left and the page that is entered
// slide past each other (css/shell.css says how), while the top bar and the phone's rail stay bolted down. Where
// the browser has none, the page is swapped at once.
// The door is two leaves of the control room's own (the #hatch element app.js draws): they drive shut over the
// page that is left, the page is swapped behind them, and they draw apart on what is entered; leaving a room, the
// shut door rides up and away. The leaves are driven as animations with an end, never by a timer that hopes they
// have got there: the page is swapped when the door is shut and not before. Only transforms move, so a page that
// is busy building itself cannot stall them, and the door never waits on a slow answer past its deadline.
// Nothing queues. A journey asked for while another is under way cuts it short and lands at once.
// With reduced motion nothing travels: every page is swapped at once.
import { options } from 'preact';
import { reducedMotion, signal } from './h.js';
import { play } from './sound.js';

const ORDER = ['cube', 'archive', 'launch', 'dock', 'guide', 'airlock'];
const SHUT = 130, PART = 300, RIDE = 260;   // ms: the leaves drive shut, draw apart, or ride up as one
const DEADLINE = 90;                        // ms: the longest the shut door waits for the new page's first plates
const SLIDE = 'cubic-bezier(.65, 0, .15, 1)', DRIVE = 'cubic-bezier(.5, 0, .9, .5)';

// what is stencilled across the leaves: the number of the room being entered or left, when the address says which
export const doorSays = signal('');

// a and b are places: {world, tab, depth}. Which way lies b from a?
export function course(a, b) {
  if (!a || !b) return null;
  if (a.world !== b.world) return b.world === 'room' ? 'open' : 'shut';
  if ((a.tab === 'airlock') !== (b.tab === 'airlock')) return 'cycle';
  if (a.tab !== b.tab && a.world === 'machine') return ORDER.indexOf(b.tab) > ORDER.indexOf(a.tab) ? 'east' : 'west';
  if (a.depth !== b.depth) return b.depth > a.depth ? 'down' : 'up';
  return 'east';
}

// The new page is shown as soon as it has something to show: its first plates, or the deadline, whichever is
// first. The page is watched, not polled, so the journey goes on in the same turn the plates arrive, ahead of
// whatever they build once mounted.
const settled = (within) => new Promise((done) => {
  let mo = null, timer = 0;
  const main = () => document.getElementById('main');
  const busy = () => !!main()?.querySelector(':scope > .state--loading, :scope > * > .state--loading');
  const end = () => { mo?.disconnect(); clearTimeout(timer); done(); };
  Promise.resolve().then(() => {            // after the view has been drawn
    if (!main() || !busy()) return end();
    mo = new MutationObserver(() => { if (!busy()) end(); });
    mo.observe(main(), { childList: true, subtree: true });
    timer = setTimeout(end, within);
  });
});
// While a page is swapped inside a view transition the browser may hold back animation frames, and a view's
// effects (its first request for data among them) wait for one. For that moment they are run on a timer instead.
function prompt() {
  const was = options.requestAnimationFrame;
  options.requestAnimationFrame = (fn) => setTimeout(fn, 0);
  return () => { options.requestAnimationFrame = was; };
}

// --- the door -----------------------------------------------------------------------------------------------
const doorEl = () => document.getElementById('hatch');
// For the cube page, which opens a room's own hatch on to this door: is there a door to hand over to, and where is
// its seam? `hasDoor()` is false when the page will be swapped at once (no element, or reduced motion), and then
// the caller should do its own crossing. `doorSeam()` is the line the two leaves meet on, in viewport pixels.
export const hasDoor = () => !!doorEl() && !reducedMotion();
export function doorSeam() { const r = doorEl()?.getBoundingClientRect(); return r ? { x: r.left + r.width / 2, top: r.top, bottom: r.bottom } : null; }

let door = null, turn = 0;
const leavesOf = (el) => [el.querySelector('.pagedoor-leaf--l'), el.querySelector('.pagedoor-leaf--r')];
const at = (leaf) => { const t = getComputedStyle(leaf).transform; return t && t !== 'none' ? t : 'none'; };
// drive both leaves to a transform and say when they are there; an animation cut short settles nothing
const drive = (el, to, ms, easing) => Promise.all(leavesOf(el).map((leaf, i) => {
  const from = at(leaf); leaf.getAnimations().forEach((a) => a.cancel());
  return leaf.animate([{ transform: from }, { transform: to(i) }], { duration: ms, easing, fill: 'forwards' }).finished;
})).then(() => true, () => false);
const OUT = (i) => `translateX(${i ? 101 : -101}%)`, HOME = () => 'translateX(0)', UP = () => 'translateY(-101%)';

async function hatch(kind, swap, says) {
  const el = doorEl();
  if (!el) return false;
  // a journey asked for while the door is at work: before the swap the door simply shuts on the last place asked
  // for; after it, the page changes under the leaves as they open, unless it changes world again
  if (door && !door.swapped) { door.swap = swap; door.kind = kind; doorSays.value = says || ''; return true; }
  if (door && door.swapped && (kind !== 'open' && kind !== 'shut' && kind !== 'cycle')) { swap(); return true; }
  const n = ++turn, d = door = { swap, kind, swapped: false };
  doorSays.value = says || '';
  el.dataset.kind = kind; el.dataset.state = 'shut';
  play('dock');                                                    // heard only when sound is switched on
  const shut = await drive(el, HOME, SHUT, DRIVE);
  if (n !== turn) return true;
  d.swapped = true;
  const busy = d.swap();                // a swap that has to ask first (signing in) is waited for, but not for ever
  if (busy?.then) await Promise.race([busy.catch(() => {}), new Promise((r) => setTimeout(r, 1200))]);
  if (shut) await settled(DEADLINE);    // the leaves start to move in this same turn: what the page builds next cannot hold them
  if (n !== turn) return true;
  el.dataset.kind = d.kind; el.dataset.state = 'opening';
  play(d.kind === 'shut' ? 'slide' : 'hatch');
  const gone = await (d.kind === 'shut' ? drive(el, UP, RIDE, SLIDE) : drive(el, OUT, PART, SLIDE));
  if (n !== turn || !gone) return true;
  leavesOf(el).forEach((l) => l.getAnimations().forEach((a) => a.cancel()));      // back to where the style sheet parks them
  el.dataset.state = 'idle'; door = null;
  return true;
}

let vt = null;
export function travel(kind, swap, says) {
  const root = document.documentElement;
  root.dataset.step = root.dataset.step === '1' ? '0' : '1';      // the mark's lit room shifts one slot a journey
  const plain = () => { delete root.dataset.by; delete root.dataset.travel; swap(); };
  const cut = () => { if (vt) { try { vt.skipTransition(); } catch { /* already over */ } vt = null; } };
  if (!kind || reducedMotion() || document.visibilityState !== 'visible') { cut(); return plain(); }
  const through = kind === 'open' || kind === 'shut' || kind === 'cycle';
  if ((door || through) && doorEl()) { cut(); root.dataset.by = 'travel'; delete root.dataset.travel; hatch(kind, swap, says); return; }
  // a slide asked for while one is still running: cut that one short and land at once; nothing waits its turn
  if (vt) { cut(); root.dataset.by = 'travel'; delete root.dataset.travel; swap(); return; }
  if (!document.startViewTransition) return plain();
  play('slide');
  root.dataset.travel = kind; root.dataset.by = 'travel';          // base.css's plain entrances stand down for a page that travelled in
  let mine;
  try { mine = vt = document.startViewTransition(() => { const calm = prompt(); swap(); return settled(DEADLINE).then(calm, calm); }); } catch { return plain(); }
  const over = () => { if (vt === mine) { vt = null; delete root.dataset.travel; } };
  mine.finished.then(over, over);
  mine.ready.catch(() => {});      // a journey cut short by the next one is not an error
}
