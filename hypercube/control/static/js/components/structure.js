// The structure: the rooms in their lattice, drawn by lib/cubescene.js (WebGL) and moved from here.
// This component owns which room sits in which slot. It reconfigures only through legal slides (lib/lattice.js):
// when the order changes the lattice re-sorts itself, a room with a subject inside travels to a docking bay and
// rides out of the lattice on its rails, and the room that goes in next waits in the bay beside it.
// While nothing else is happening the structure shifts, as it does in the films: rows and columns of rooms slide
// along their rails into the vacancies, several at once, shift after shift; then, after a pause, every shift is
// taken back, last first, so the rooms end where the order put them. Where WebGL 2 is missing the same rooms are
// laid out as a floor plan.
import { html, cx, useRef, useEffect, useMemo, useState, reducedMotion } from '../lib/h.js';
import { lattice } from '../lib/lattice.js';
import { createScene } from '../lib/cubescene.js';
import { play } from '../lib/sound.js';
import { onPulse } from '../lib/store.js';
import { Icon } from './ui.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const SHUFFLE = 'hc.shuffle';      // the one thing the structure remembers: whether its idle shuffle was switched off
const remembered = () => { try { return localStorage.getItem(SHUFFLE) !== 'off'; } catch { return true; } };
// The annex: added rooms, bolted onto the structure's left flank after it was built, a column at a time, the lower
// front first. They keep their place: an added room never slides through the lattice.
export const annexAt = (i, L) => { const per = L.H * L.D, k = i % per; return [-1.32 - Math.floor(i / per), L.H - 1 - Math.floor(k / L.D), L.D - 1 - (k % L.D)]; };
const entranceAt = (L) => [L.W + 0.12, L.H - 1, L.D - 0.3];     // room 00: a small room at the front corner, where a subject comes in

export function Structure({ rooms, order, docked = [], next = [], lamp, hot, onHot, href, roomOfRun, annex = [], entrance = null, held = false }) {
  const canvas = useRef(), scene = useRef(null), st = useRef({ cells: null, docks: new Map(), token: 0, L: null, moving: false });
  const [flat, setFlat] = useState(false), [parted, setParted] = useState(false), [shuffling, setShuffling] = useState(remembered), [tidy, setTidy] = useState(0);
  const L = useMemo(() => lattice(rooms.length), [rooms.length]);
  const all = useMemo(() => [...rooms, ...annex, ...(entrance ? [entrance] : [])], [rooms, annex, entrance]);
  const live = useRef({}); live.current = { onHot, href, all, roomOfRun, hot };
  // the bays hold the rooms with a subject inside and, while one is free, the room that goes in next
  const waiting = next.filter((id) => !docked.includes(id)), bays = [...docked, ...waiting];

  useEffect(() => {
    const sc = createScene(canvas.current, { still: reducedMotion(), onHot: (id) => live.current.onHot?.(id), onOpen: (id) => { const r = live.current.all.find((x) => x.id === id); if (r) location.hash = live.current.href(r); } });
    if (!sc) { setFlat(true); return undefined; }
    scene.current = sc;
    const fail = () => setFlat(true); canvas.current.addEventListener('scenefail', fail);
    return () => { sc.destroy(); scene.current = null; };
  }, []);

  const place = (id, at, ms) => scene.current?.place(id, at, ms);
  const settle = () => { const s = st.current; s.cells?.forEach((id, slot) => id != null && place(id, L.xyz(slot), 0)); s.docks.forEach((d, id) => place(id, d.at, 0)); };      // everything where the logical state says it is, at once
  const animate = async (steps, token) => {
    if (reducedMotion() || !steps.length) return settle();
    const s = st.current, ms = Math.max(60, Math.min(300, 4600 / steps.length));
    s.moving = true;
    for (const m of steps) {
      if (s.token !== token) return;
      place(m.room, m.at || L.xyz(m.to), m.dock ? 640 : ms);
      play(m.dock ? 'dock' : 'slide');
      await sleep(m.dock ? 680 : ms * 0.9);
    }
    if (s.token === token) s.moving = false;
  };

  // the rooms that exist, the frame they stand in, and the ones that never move
  const ids = rooms.map((r) => r.id).join(','), extra = annex.map((r) => r.id).join(',') + '/' + (entrance?.id || '');
  useEffect(() => {
    const sc = scene.current; if (!sc) return;
    sc.frame({ W: L.W, H: L.H, D: L.D, docks: L.DOCKS.map((d) => d.at), annexCols: Math.ceil(annex.length / (L.H * L.D)), entrance: entrance ? entranceAt(L) : null });
    sc.rooms([...rooms.map((r) => ({ id: r.id, label: r.designation, kind: 'room' })), ...annex.map((r) => ({ id: r.id, label: r.designation, kind: 'annex' })), ...(entrance ? [{ id: entrance.id, label: entrance.designation, kind: 'entrance' }] : [])]);
    annex.forEach((r, i) => sc.place(r.id, annexAt(i, L), 0));
    if (entrance) sc.place(entrance.id, entranceAt(L), 0);
  }, [L, ids, extra, flat]);

  // reconcile the lattice with the wanted order and the set of docked rooms
  useEffect(() => {
    const s = st.current, have = rooms.map((r) => r.id);
    if (!have.length || !scene.current) return;
    if (s.L !== L) { s.L = L; s.cells = null; s.docks.clear(); }       // the lattice changed size: seat everyone afresh
    const first = !s.cells;
    if (first) s.cells = L.arrange(order.filter((id) => have.includes(id)));
    else settle();                      // an interrupted animation jumps to its end state first
    const token = ++s.token, steps = [];
    s.moving = false;
    // rooms leaving their dock slide back into the slot kept free for them
    for (const [id, d] of [...s.docks]) if (!bays.includes(id)) { s.docks.delete(id); s.cells[d.from] = id; steps.push({ room: id, to: d.from, dock: true }); }
    // rooms with a subject inside travel to a free docking bay and ride out
    for (const id of bays) {
      if (s.docks.has(id) || !have.includes(id)) continue;
      const bay = L.DOCKS.find((d) => ![...s.docks.values()].includes(d));
      if (!bay) break;
      const res = L.bring(s.cells, id, bay.from);
      if (!res) continue;
      steps.push(...res.moves.map((m) => ({ room: m.room, to: m.to })));
      s.cells = res.cells; s.cells[bay.from] = null; s.docks.set(id, bay);
      steps.push({ room: id, at: bay.at, dock: true });
    }
    // then the rest take their places, vacancies resting out of sight
    const reserved = new Set([...s.docks.values()].map((d) => d.from)), want = Array(L.SLOTS).fill(null), free = L.SEATS.filter((v) => !reserved.has(v));
    order.filter((id) => have.includes(id) && !s.docks.has(id)).forEach((id, i) => { if (free[i] != null) want[free[i]] = id; });
    if (want.some((id, i) => id !== s.cells[i])) {
      const moves = L.solve(s.cells, want);
      if (moves) steps.push(...moves.map((m) => ({ room: m.room, to: m.to })));
      s.cells = want;
    }
    if (first) { settle(); const d = steps.filter((x) => x.dock); if (d.length) { s.docks.forEach((b, id) => place(id, L.xyz(b.from), 0)); setTimeout(() => animate(d, token), 700); } }
    else animate(steps, token).then(() => st.current.token === token && settle());
  }, [order.join(','), bays.join(','), ids, L, flat, tidy]);

  // what each room shows: its own light, and which one is pointed at
  useEffect(() => { const sc = scene.current; if (!sc) return; for (const r of all) sc.look(r.id, docked.includes(r.id) || (r.occupied || []).length ? 'live' : waiting.includes(r.id) && st.current.docks.has(r.id) ? 'next' : lamp(r)); });
  useEffect(() => { scene.current?.hot(hot); }, [hot]);
  useEffect(() => { scene.current?.held(held); }, [held]);
  useEffect(() => { scene.current?.part(parted); }, [parted]);

  // a flinch for every action a live run finishes: the docked room flashes, red when the command failed
  useEffect(() => onPulse((p) => scene.current?.pulse(live.current.roomOfRun?.(p.run_id) || [...st.current.docks.keys()][0], !!p.exit_code)), []);

  // The idle shuffle. An episode is a run of shifts, a pause, and the same shifts taken back, last first. Each
  // shift is applied to the logical state as it starts, so whatever interrupts an episode (a new order, a room
  // docking) finds the lattice as it really is and carries on from there with legal slides.
  useEffect(() => {
    if (reducedMotion() || held || flat || !shuffling) return undefined;
    let alive = true, timer = 0, first = true;
    const s = st.current, sc = () => scene.current;
    const perform = async (sh, token, quick) => {
      s.cells = sh.cells;
      let longest = 0;
      sh.trains.forEach((t, k) => {
        const ms = (quick ? 560 : 720) + 260 * (t.by - 1) + (t.lift ? 120 : 0), lag = k * 170;
        longest = Math.max(longest, lag + ms + 55 * (t.moves.length - 1));
        t.moves.forEach((mv, i) => setTimeout(() => { if (alive && s.token === token) place(mv.room, L.xyz(mv.to), ms); }, lag + 55 * i));      // the room nearest the vacancy leads; the rest follow, coupled
        setTimeout(() => { if (alive && s.token === token) play('slide'); }, lag);
        setTimeout(() => { if (alive && s.token === token) { sc()?.thud(Math.min(1, 0.3 + 0.22 * t.moves.length)); if (t.moves.length > 1) play('dock'); } }, lag + ms * 0.9);
      });
      await sleep(longest + 40);
    };
    const episode = async () => {
      const token = s.token, done = [], going = () => alive && s.token === token && !s.moving;
      s.show = true;
      try {
        const busy = new Set([...s.docks.values()].map((d) => d.from)), n = 5 + Math.floor(Math.random() * 4);
        for (let i = 0; i < n && going(); i++) {
          const sh = L.shift(s.cells, busy, done[done.length - 1]);
          if (!sh) break;
          done.push(sh); await perform(sh, token); await sleep(140 + Math.random() * 380);
        }
        if (going()) await sleep(1600 + Math.random() * 1400);
        while (done.length && going()) { const sh = L.undo(s.cells, done.pop()); if (!sh) break; await perform(sh, token, true); await sleep(90); }
      } finally {
        s.show = false;
        if (done.length && s.token === token) setTidy((x) => x + 1);      // cut short with shifts still out (switched off, or the cube was held): the rooms slide home
      }
    };
    const wait = () => { timer = setTimeout(async () => {
      first = false;
      if (alive && !s.moving && !s.show && s.cells && !document.hidden && live.current.hot == null) await episode();
      if (alive) wait();
    }, first ? 2600 : 6000 + Math.random() * 5000); };
    wait();
    return () => { alive = false; clearTimeout(timer); };
  }, [L, held, flat, shuffling]);
  const setShuffle = (on) => { setShuffling(on); try { localStorage.setItem(SHUFFLE, on ? 'on' : 'off'); } catch { /* private mode: it lasts the visit */ } play('latch'); };

  const cols = Math.ceil(annex.length / (L.H * L.D));
  return html`<div class=${cx('structure', cols && 'has-annex', flat && 'is-flat', held && 'is-held-cube')}>
    <canvas class="structure-canvas" ref=${canvas} tabindex="0" role="img" hidden=${flat} aria-label=${`The structure: ${rooms.length} rooms in a ${L.W} by ${L.H} by ${L.D} lattice${docked.length ? `, ${docked.length} occupied` : ''}. Drag or use the arrow keys to turn it. The room list opens any room.`}></canvas>
    ${flat ? html`<div class="plan" role="list" aria-label="The rooms, as a floor plan">${all.map((r) => { const l = docked.includes(r.id) ? 'live' : lamp(r); return html`
        <a key=${r.id} role="listitem" href=${href(r)} class=${cx('plan-room', `is-${l}`, hot === r.id && 'is-hot')} title=${r.title} onMouseEnter=${() => onHot?.(r.id)} onMouseLeave=${() => onHot?.(null)} onFocus=${() => onHot?.(r.id)} onBlur=${() => onHot?.(null)}><b>${r.designation}</b><span>${r.category}</span></a>`; })}</div>`
    : html`<div class="structure-tools" role="group" aria-label="The view">
        <button type="button" class="toolbtn" title="Turn it a quarter to the left" aria-label="Turn left" onClick=${() => scene.current?.turn(-Math.PI / 2)}><${Icon} name="turnl" /></button>
        <button type="button" class="toolbtn" title="Turn it a quarter to the right" aria-label="Turn right" onClick=${() => scene.current?.turn(Math.PI / 2)}><${Icon} name="turnr" /></button>
        <button type="button" class=${cx('toolbtn', parted && 'is-on')} aria-pressed=${String(parted)} title=${parted ? 'Close the structure up again' : 'Part the structure, to see the rooms inside it'} onClick=${() => { setParted(!parted); play('dock'); }}><${Icon} name=${parted ? 'close-up' : 'part'} /><span>${parted ? 'Close up' : 'Part'}</span></button>
${!reducedMotion() && html`<button type="button" class=${cx('toolbtn', shuffling && 'is-on')} aria-pressed=${String(shuffling)} title=${shuffling ? 'Stop the idle shuffle: the rooms stay where the order puts them' : 'Let the structure shift its rooms about while nothing else is happening'} aria-label="Idle shuffle" onClick=${() => setShuffle(!shuffling)}><${Icon} name="shuffle" /></button>`}
        <button type="button" class="toolbtn" title="Back to the view it opens with" aria-label="Reset the view" onClick=${() => scene.current?.home()}><${Icon} name="home" /></button>
      </div>`}
  </div>`;
}

// One room out of the structure, turning on its rails: how a dossier shows the room from outside. Its light
// says the same thing as on the cube page. Without WebGL 2 there is nothing to show, and nothing is shown.
const SPECIMEN = { live: 'amber: a subject is inside', pass: 'lit: a subject got out', fail: 'red: nobody has got out', off: 'dark: nobody has been in' };
export function Specimen({ id, label, state = 'off' }) {
  const canvas = useRef(), scene = useRef(null), [flat, setFlat] = useState(false);
  useEffect(() => {
    const sc = createScene(canvas.current, { still: reducedMotion(), spin: reducedMotion() ? 0 : 0.00017 });
    if (!sc) { setFlat(true); return undefined; }
    const fail = () => setFlat(true); canvas.current.addEventListener('scenefail', fail);
    sc.frame({ W: 1, H: 1, D: 1, docks: [] }); sc.rooms([{ id, label, kind: 'room' }]); sc.place(id, [0, 0, 0]); sc.look(id, state);
    scene.current = sc;
    return () => { scene.current = null; sc.destroy(); };
  }, [id, label]);
  useEffect(() => { scene.current?.look(id, state); }, [state]);
  return html`<figure class=${cx('specimen', flat && 'is-flat')} aria-hidden=${flat ? 'true' : undefined}>
    <canvas ref=${canvas} tabindex="0" role="img" aria-label=${`Room ${label} seen from outside, ${SPECIMEN[state] || SPECIMEN.off}. Drag or use the arrow keys to turn it.`}></canvas>
    <figcaption><i class=${`swatch swatch--${state}`}></i><span>${SPECIMEN[state] || SPECIMEN.off}</span></figcaption></figure>`;
}
