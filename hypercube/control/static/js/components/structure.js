// The structure: a 3 x 2 x 3 lattice of slots holding the rooms on rails, drawn with CSS 3D transforms
// (three faces per room, all compositor-driven, so it stays smooth on an integrated GPU or a phone).
// It reconfigures only through legal slides (lib/lattice.js): when the order changes it re-sorts itself,
// and a room with a subject inside travels to a docking bay and extends out of the lattice.
import { html, cx, useRef, useEffect, reducedMotion } from '../lib/h.js';
import { SLOTS, SEATS, DOCKS, xyz, solve, bring, arrange } from '../lib/lattice.js';
import { play } from '../lib/sound.js';
import { onPulse } from '../lib/store.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// The annex: added rooms, bolted onto the structure's left flank after it was built. Six to a column, the lower front
// first, each further column one pitch out. They keep their place: an added room never slides through the lattice.
const ANNEX = [[1, 2], [1, 1], [1, 0], [0, 2], [0, 1], [0, 0]];
export const annexAt = (i) => { const [y, z] = ANNEX[i % 6]; return [-1.32 - Math.floor(i / 6), y, z]; };
const ENTRANCE = [3.1, 1, 2.7];     // room 00: a small room at the front corner, where a subject comes in

export function Structure({ rooms, order, docked = [], lamp, hot, onHot, href, pips, roomOfRun, annex = [], entrance = null }) {
  const scene = useRef(), els = useRef(new Map()), st = useRef({ cells: null, docks: new Map(), token: 0, drag: null, rx: -27, ry: -38 });
  const dockSlots = () => new Set([...st.current.docks.values()].map((d) => d.from));

  const place = (id, p, ms) => {
    const el = els.current.get(id); if (!el) return;
    el.style.setProperty('--ms', `${ms}ms`); el.style.setProperty('--x', p[0]); el.style.setProperty('--y', p[1]); el.style.setProperty('--z', p[2]);
  };
  const settle = () => {      // everything where the logical state says it is, at once
    const s = st.current;
    s.cells.forEach((id, slot) => id != null && place(id, xyz(slot), 0));
    s.docks.forEach((d, id) => place(id, d.at, 0));
  };
  const animate = async (steps, token) => {
    if (reducedMotion() || !steps.length) return settle();
    const ms = Math.max(45, Math.min(260, 4200 / steps.length));
    for (const m of steps) {
      if (st.current.token !== token) return;
      const el = els.current.get(m.room);
      el?.classList.add('is-moving');
      place(m.room, m.at || xyz(m.to), m.dock ? 520 : ms);
      play(m.dock ? 'dock' : 'slide');
      await sleep(m.dock ? 560 : ms * 0.92);
      el?.classList.remove('is-moving');
    }
  };

  // reconcile the lattice with the wanted order and the set of docked rooms
  useEffect(() => {
    const s = st.current, ids = rooms.map((r) => r.id);
    if (!ids.length) return;
    const first = !s.cells;
    if (first) s.cells = arrange(order.filter((id) => ids.includes(id)));
    else settle();                      // an interrupted animation jumps to its end state first
    const token = ++s.token, steps = [];
    // rooms leaving their dock slide back into the slot kept free for them
    for (const [id, d] of [...s.docks]) if (!docked.includes(id)) { s.docks.delete(id); s.cells[d.from] = id; steps.push({ room: id, to: d.from, dock: true }); }
    // rooms with a subject inside travel to a free docking bay and extend out
    for (const id of docked) {
      if (s.docks.has(id) || !ids.includes(id)) continue;
      const bay = DOCKS.find((d) => ![...s.docks.values()].includes(d));
      if (!bay) break;
      const res = bring(s.cells, id, bay.from);
      if (!res) continue;
      steps.push(...res.moves.map((m) => ({ room: m.room, to: m.to })));
      s.cells = res.cells; s.cells[bay.from] = null; s.docks.set(id, bay);
      steps.push({ room: id, at: bay.at, dock: true });
    }
    // then the rest take their places, vacancies resting out of sight
    const reserved = dockSlots(), want = Array(SLOTS).fill(null), free = SEATS.filter((v) => !reserved.has(v));
    order.filter((id) => ids.includes(id) && !s.docks.has(id)).forEach((id, i) => { if (free[i] != null) want[free[i]] = id; });
    if (want.some((id, i) => id !== s.cells[i])) {
      const moves = solve(s.cells, want);
      if (moves) steps.push(...moves.map((m) => ({ room: m.room, to: m.to })));
      s.cells = want;
    }
    if (first) { settle(); const d = steps.filter((x) => x.dock); if (d.length) { s.docks.forEach((b, id) => place(id, xyz(b.from), 0)); setTimeout(() => animate(d, token), 500); } }
    else animate(steps, token).then(() => st.current.token === token && settle());
  }, [order.join(','), docked.join(','), rooms.length]);

  // a pulse for every action a live run finishes: the docked room flashes
  useEffect(() => onPulse((p) => {
    const el = els.current.get(roomOfRun?.(p.run_id) || [...st.current.docks.keys()][0]);
    if (!el) return;
    el.classList.remove('is-pulse', 'is-pulse-fail'); void el.offsetWidth; el.classList.add(p.exit_code ? 'is-pulse-fail' : 'is-pulse');
  }), []);

  // drag to turn it; it is held within the range where the same three faces show
  const down = (e) => { if (e.button) return; st.current.drag = { x: e.clientX, y: e.clientY, rx: st.current.rx, ry: st.current.ry, moved: false }; };
  const move = (e) => {
    const d = st.current.drag; if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < 6) return;
    if (!d.moved) { d.moved = true; scene.current.setPointerCapture?.(e.pointerId); scene.current.classList.add('is-held'); }
    st.current.ry = Math.max(-66, Math.min(-12, d.ry + dx * 0.25)); st.current.rx = Math.max(-52, Math.min(-10, d.rx - dy * 0.2));
    scene.current.style.setProperty('--rx', `${st.current.rx}deg`); scene.current.style.setProperty('--ry', `${st.current.ry}deg`);
  };
  const up = (e) => { const d = st.current.drag; st.current.drag = null; scene.current.classList.remove('is-held'); if (d?.moved) { e.preventDefault(); scene.current.dataset.dragged = '1'; setTimeout(() => { if (scene.current) scene.current.dataset.dragged = ''; }, 50); } };

  const cols = Math.ceil(annex.length / 6);
  const Room = (r, cls, at) => { const l = lamp(r), occ = docked.includes(r.id) || (r.occupied || []).length > 0; return html`
        <a key=${r.id} href=${href(r)} draggable=${false} ref=${(el) => (el ? els.current.set(r.id, el) : els.current.delete(r.id))} style=${at && `--x:${at[0]};--y:${at[1]};--z:${at[2]}`}
           class=${cx('room3d', cls, `is-${occ && cls ? 'live' : l}`, hot === r.id && 'is-hot', docked.includes(r.id) && !cls && 'is-docked')} aria-label=${`Room ${r.designation}: ${r.title}${cls === 'room3d--annex' ? ', in the annex' : cls ? ', the entrance' : ''}`}
           onMouseEnter=${() => onHot?.(r.id)} onMouseLeave=${() => onHot?.(null)} onFocus=${() => onHot?.(r.id)} onBlur=${() => onHot?.(null)}>
          <span class="face face--top"><b>${r.designation}</b><i class="face-lamp"></i></span>
          <span class="face face--front"><b>${r.designation}</b><span class="face-cat">${cls === 'room3d--entrance' ? 'entrance' : r.category}</span><span class="face-pips">${(pips?.(r) || []).map((p) => html`<i class=${`is-${p}`}></i>`)}</span></span>
          <span class="face face--right"><span class="face-hatch"><i></i></span></span>
        </a>`; };
  return html`<div class=${cx('structure', cols && 'has-annex')} style=${cols ? `--annex:${cols}` : undefined} ref=${scene} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up} onClickCapture=${(e) => { if (scene.current.dataset.dragged) { e.preventDefault(); e.stopPropagation(); } }}>
    <div class="structure-stage"><div class="structure-spin">
      ${[...Array(SLOTS).keys()].map((s) => { const [x, y, z] = xyz(s); return html`<i class="bay" style=${`--x:${x};--y:${y};--z:${z}`}></i>`; })}
      ${DOCKS.map((d) => html`<i class="bay bay--dock" style=${`--x:${d.at[0]};--y:${d.at[1]};--z:${d.at[2]}`}></i>`)}
      ${[0, 1].flatMap((y) => [0, 1, 2].map((z) => html`<i class="rail rail--x" style=${`--y:${y};--z:${z}`}></i>`))}
      ${[0, 1, 2].map((x) => html`<i class="rail rail--z" style=${`--x:${x}`}></i>`)}
      ${rooms.map((r) => Room(r))}
      ${cols > 0 && html`${[...Array(cols).keys()].map((c) => html`<i class="annex-deck" style=${`--x:${-1.32 - c}`}></i>`)}
        ${[0, 2].map((z) => html`<i class="annex-beam" style=${`--z:${z};--x:${-1.32 - (cols - 1)}`}></i>`)}
        ${annex.map((r, i) => Room(r, 'room3d--annex', annexAt(i)))}`}
      ${entrance && html`<i class="bay bay--entrance" style=${`--x:${ENTRANCE[0]};--y:${ENTRANCE[1]};--z:${ENTRANCE[2]}`}></i>${Room(entrance, 'room3d--entrance', ENTRANCE)}`}
    </div></div>
  </div>`;
}
