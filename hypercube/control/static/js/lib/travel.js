// Travel: going from one page to another is moving through the structure, on one of its three axes.
//   east / west   along the corridor of the machine's sections, in the order the top bar lists them
//   down / up     deeper into a section and back out (the archive to one campaign, a dossier to one attempt)
//   open / shut   through the hatch: out of the machine into the light of a room, and back
// East, west, down and up are the browser's view transitions: the page that is left and the page that is entered
// slide past each other (css/shell.css says how), while the top bar and the phone's rail stay bolted down. Where
// the browser has none, the page is swapped at once and the plain entrances in base.css play instead.
// The hatch is two leaves of the control room's own (the #hatch element app.js draws): they drive shut over the
// page that is left, the page is swapped behind them, and they draw apart on the room, or, leaving a room, the
// shut door rides up and away. Only transforms move, so a page that is busy building itself cannot stall them.
// With reduced motion nothing travels: every page is swapped at once.
import { options } from 'preact';
import { reducedMotion, signal } from './h.js';
import { play } from './sound.js';

const ORDER = ['cube', 'archive', 'launch', 'dock', 'guide', 'airlock'];
const SHUT = 150, OPEN = 340, LEAVE = 300;      // ms; css/shell.css runs the leaves on the same figures

// what is stencilled across the leaves: the number of the room being entered or left, when the address says which
export const doorSays = signal('');

// a and b are places: {world, tab, depth}. Which way lies b from a?
export function course(a, b) {
  if (!a || !b) return null;
  if (a.world !== b.world) return b.world === 'room' ? 'open' : 'shut';
  if (a.tab !== b.tab && a.world === 'machine') return ORDER.indexOf(b.tab) > ORDER.indexOf(a.tab) ? 'east' : 'west';
  if (a.depth !== b.depth) return b.depth > a.depth ? 'down' : 'up';
  return 'east';
}

// The new page is shown as soon as it has something to show: its first plates, or 120 ms, whichever is first.
// Waiting longer than that for a slow answer would be the mechanism standing in the way. The page is watched, not
// polled, so the journey goes on in the same turn the plates arrive, ahead of whatever they build once mounted.
const settled = () => new Promise((done) => {
  let mo = null, timer = 0;
  const main = () => document.getElementById('main');
  const busy = () => !!main()?.querySelector(':scope > .state--loading, :scope > * > .state--loading');
  const end = () => { mo?.disconnect(); clearTimeout(timer); done(); };
  Promise.resolve().then(() => {            // after the view has been drawn
    if (!main() || !busy()) return end();
    mo = new MutationObserver(() => { if (!busy()) end(); });
    mo.observe(main(), { childList: true, subtree: true });
    timer = setTimeout(end, 120);
  });
});
// While a page is swapped inside a journey the browser may hold back animation frames, and a view's effects (its
// first request for data among them) wait for one. For that moment they are run on a timer instead.
function prompt() {
  const was = options.requestAnimationFrame;
  options.requestAnimationFrame = (fn) => setTimeout(fn, 0);
  return () => { options.requestAnimationFrame = was; };
}

// --- the hatch ----------------------------------------------------------------------------------------------
let door = null;
function hatch(kind, swap, says) {
  const el = document.getElementById('hatch');
  if (!el) return false;
  // a journey asked for while the door is moving: the page behind the door is the last one asked for
  if (door) { if (door.swapped) swap(); else door.swap = swap; return true; }
  const d = door = { swap, swapped: false };
  doorSays.value = says || '';
  el.dataset.state = 'shutting';
  play('dock');                                                    // heard only when sound is switched on
  setTimeout(async () => {
    d.swapped = true; d.swap();
    await settled();                    // the leaves start to move in this same turn: what the page builds next cannot hold them
    play(kind === 'open' ? 'hatch' : 'slide');
    el.dataset.state = kind === 'open' ? 'opening' : 'leaving';
    setTimeout(() => { el.dataset.state = 'idle'; door = null; }, (kind === 'open' ? OPEN : LEAVE) + 30);
  }, SHUT);
  return true;
}

let trip = 0;
export function travel(kind, swap, says) {
  const root = document.documentElement;
  root.dataset.step = root.dataset.step === '1' ? '0' : '1';      // the mark's lit room shifts one slot a journey
  if (!kind || reducedMotion() || document.visibilityState !== 'visible') { delete root.dataset.by; swap(); return; }
  if ((door || kind === 'open' || kind === 'shut') && hatch(kind, swap, says)) { root.dataset.by = 'travel'; return; }
  if (!document.startViewTransition) { delete root.dataset.by; swap(); return; }
  const n = ++trip;
  play('slide');
  root.dataset.travel = kind; root.dataset.by = 'travel';          // base.css's plain entrances stand down for a page that travelled in
  root.style.setProperty('--rail-dir', kind === 'east' ? '1' : '-1');   // which side this page's plates run in from
  let vt;
  try { vt = document.startViewTransition(() => { const calm = prompt(); swap(); return settled().then(calm, calm); }); } catch { swap(); delete root.dataset.travel; return; }
  const over = () => { if (n === trip) delete root.dataset.travel; };
  vt.finished.then(over, over);
  vt.ready.catch(() => {});      // a journey cut short by the next one is not an error
}
