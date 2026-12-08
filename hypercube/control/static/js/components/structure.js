// The structure: the rooms in their lattice, drawn by lib/cubescene.js (WebGL) and moved from here.
// This component owns which room sits in which slot. It reconfigures only through legal slides (lib/lattice.js):
// when the order changes the lattice re-sorts itself, a room with a subject inside travels to a docking bay and
// rides out of the lattice on its rails, and while nothing else is happening the mechanism stirs: one room slides
// into a vacancy and, a moment later, back. Where WebGL 2 is missing the same rooms are laid out as a floor plan.
import { html, cx, useRef, useEffect, useMemo, useState, reducedMotion } from '../lib/h.js';
import { lattice } from '../lib/lattice.js';
import { createScene } from '../lib/cubescene.js';
import { play } from '../lib/sound.js';
import { onPulse } from '../lib/store.js';
import { Icon } from './ui.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// The annex: added rooms, bolted onto the structure's left flank after it was built, a column at a time, the lower
// front first. They keep their place: an added room never slides through the lattice.
export const annexAt = (i, L) => { const per = L.H * L.D, k = i % per; return [-1.32 - Math.floor(i / per), L.H - 1 - Math.floor(k / L.D), L.D - 1 - (k % L.D)]; };
const entranceAt = (L) => [L.W + 0.12, L.H - 1, L.D - 0.3];     // room 00: a small room at the front corner, where a subject comes in

export function Structure({ rooms, order, docked = [], lamp, hot, onHot, href, roomOfRun, annex = [], entrance = null, held = false }) {
  const canvas = useRef(), scene = useRef(null), st = useRef({ cells: null, docks: new Map(), token: 0, L: null, moving: false });
  const [flat, setFlat] = useState(false), [parted, setParted] = useState(false);
  const L = useMemo(() => lattice(rooms.length), [rooms.length]);
  const all = useMemo(() => [...rooms, ...annex, ...(entrance ? [entrance] : [])], [rooms, annex, entrance]);
  const live = useRef({}); live.current = { onHot, href, all, roomOfRun };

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
    for (const [id, d] of [...s.docks]) if (!docked.includes(id)) { s.docks.delete(id); s.cells[d.from] = id; steps.push({ room: id, to: d.from, dock: true }); }
    // rooms with a subject inside travel to a free docking bay and ride out
    for (const id of docked) {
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
  }, [order.join(','), docked.join(','), ids, L, flat]);

  // what each room shows: its own light, and which one is pointed at
  useEffect(() => { const sc = scene.current; if (!sc) return; for (const r of all) sc.look(r.id, docked.includes(r.id) || (r.occupied || []).length ? 'live' : lamp(r)); });
  useEffect(() => { scene.current?.hot(hot); }, [hot]);
  useEffect(() => { scene.current?.held(held); }, [held]);
  useEffect(() => { scene.current?.part(parted); }, [parted]);

  // a flinch for every action a live run finishes: the docked room flashes, red when the command failed
  useEffect(() => onPulse((p) => scene.current?.pulse(live.current.roomOfRun?.(p.run_id) || [...st.current.docks.keys()][0], !!p.exit_code)), []);

  // the mechanism stirs: while nothing else moves, one room slides into a vacancy and back
  useEffect(() => {
    if (reducedMotion() || held || flat) return undefined;
    let back = 0;
    const t = setInterval(() => {
      const s = st.current;
      if (s.moving || s.stir || !s.cells || document.hidden) return;
      const m = L.stir(s.cells, new Set([...s.docks.values()].map((d) => d.from)));
      if (!m) return;
      const token = s.token; s.stir = true;
      place(m.room, L.xyz(m.to), 900); play('slide');
      back = setTimeout(() => { if (st.current.token === token) { place(m.room, L.xyz(m.from), 900); play('slide'); } s.stir = false; }, 3400);
    }, 9000);
    return () => { clearInterval(t); clearTimeout(back); st.current.stir = false; };
  }, [L, held, flat]);

  const cols = Math.ceil(annex.length / (L.H * L.D));
  return html`<div class=${cx('structure', cols && 'has-annex', flat && 'is-flat', held && 'is-held-cube')}>
    <canvas class="structure-canvas" ref=${canvas} tabindex="0" role="img" hidden=${flat} aria-label=${`The structure: ${rooms.length} rooms in a ${L.W} by ${L.H} by ${L.D} lattice${docked.length ? `, ${docked.length} occupied` : ''}. Drag or use the arrow keys to turn it. The room list opens any room.`}></canvas>
    ${flat ? html`<div class="plan" role="list" aria-label="The rooms, as a floor plan">${all.map((r) => { const l = docked.includes(r.id) ? 'live' : lamp(r); return html`
        <a key=${r.id} role="listitem" href=${href(r)} class=${cx('plan-room', `is-${l}`, hot === r.id && 'is-hot')} title=${r.title} onMouseEnter=${() => onHot?.(r.id)} onMouseLeave=${() => onHot?.(null)} onFocus=${() => onHot?.(r.id)} onBlur=${() => onHot?.(null)}><b>${r.designation}</b><span>${r.category}</span></a>`; })}</div>`
    : html`<div class="structure-tools" role="group" aria-label="The view">
        <button type="button" class="toolbtn" title="Turn it a quarter to the left" aria-label="Turn left" onClick=${() => scene.current?.turn(-Math.PI / 2)}><${Icon} name="turnl" /></button>
        <button type="button" class="toolbtn" title="Turn it a quarter to the right" aria-label="Turn right" onClick=${() => scene.current?.turn(Math.PI / 2)}><${Icon} name="turnr" /></button>
        <button type="button" class=${cx('toolbtn', parted && 'is-on')} aria-pressed=${String(parted)} title=${parted ? 'Close the structure up again' : 'Part the structure, to see the rooms inside it'} onClick=${() => { setParted(!parted); play('dock'); }}><${Icon} name=${parted ? 'close-up' : 'part'} /><span>${parted ? 'Close up' : 'Part'}</span></button>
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
