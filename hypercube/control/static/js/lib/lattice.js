// The structure: 18 slots (3 wide, 2 high, 3 deep) holding 14 rooms, so rooms can slide into vacancies.
// Slots are indexed x + 3*z + 9*y with y=0 the upper layer. From the default viewpoint (above, front-right)
// every slot is visible except the lower back-left block of four: that is where the vacancies rest.
export const W = 3, H = 2, D = 3, SLOTS = W * H * D;
export const xyz = (s) => [s % 3, Math.floor(s / 9), Math.floor(s / 3) % 3];
export const slot = (x, y, z) => x + 3 * z + 9 * y;
// reading order of the visible slots: upper layer back-to-front, then the lower front row, then the lower right column
export const VISIBLE = [0, 1, 2, 3, 4, 5, 6, 7, 8, slot(0, 1, 2), slot(1, 1, 2), slot(2, 1, 2), slot(2, 1, 1), slot(2, 1, 0)];
export const HIDDEN = [slot(0, 1, 0), slot(1, 1, 0), slot(0, 1, 1), slot(1, 1, 1)];
// docking bays: one pitch out of the lower front row (and one off the right side), reached from these slots
export const DOCKS = [
  { from: slot(1, 1, 2), at: [1, 1, 3] }, { from: slot(0, 1, 2), at: [0, 1, 3] },
  { from: slot(2, 1, 2), at: [2, 1, 3] }, { from: slot(2, 1, 1), at: [3, 1, 1] },
];
export const neighbours = (s) => {
  const [x, y, z] = xyz(s), n = [];
  if (x > 0) n.push(s - 1); if (x < 2) n.push(s + 1);
  if (z > 0) n.push(s - 3); if (z < 2) n.push(s + 3);
  if (y > 0) n.push(s - 9); if (y < 1) n.push(s + 9);
  return n;
};

function bfs(from, goal, blocked) {
  const prev = new Map([[from, -1]]), q = [from];
  while (q.length) {
    const c = q.shift();
    if (goal(c)) { const p = []; for (let k = c; k !== -1; k = prev.get(k)) p.unshift(k); return p; }
    for (const n of neighbours(c)) if (!prev.has(n) && !blocked(n)) { prev.set(n, c); q.push(n); }
  }
  return null;
}

// Legal slides that take `cells` (slot -> room id or null) to `target` (slot -> room id or null).
// Rooms are placed one at a time, farthest from the vacancy block first; each step moves one room into an
// adjacent vacancy. Returns [{room, from, to}] or null when it gets cornered (callers then re-seat directly).
export function solve(cells, target, pinned = new Set()) {
  cells = cells.slice();
  const moves = [], locked = new Set(pinned);
  const order = [...Array(SLOTS).keys()].filter((s) => target[s] != null && !pinned.has(s))
    .sort((a, b) => depth(b) - depth(a));
  const step = (from, to) => { moves.push({ room: cells[from], from, to }); cells[to] = cells[from]; cells[from] = null; };
  const clear = (c, keep) => {           // bring a vacancy to c without disturbing `keep` or locked slots
    if (cells[c] == null) return true;
    const p = bfs(c, (s) => cells[s] == null, (s) => locked.has(s) || s === keep);
    if (!p) return false;
    for (let i = p.length - 1; i > 0; i--) step(p[i - 1], p[i]);
    return true;
  };
  const TAIL = 5;                        // the last few rooms are placed together by exhaustive search
  for (const t of order.slice(0, Math.max(0, order.length - TAIL))) {
    let at = cells.indexOf(target[t]), guard = 0;
    while (at !== t) {
      if (++guard > 40 || moves.length > 600) return null;
      const path = bfs(at, (s) => s === t, (s) => locked.has(s));
      if (!path) return null;
      let moved = false;
      const options = [path[1], ...neighbours(at).filter((n) => n !== path[1] && !locked.has(n))];
      for (const nxt of options) {
        const save = cells.slice(), n = moves.length;
        if (clear(nxt, at)) { step(at, nxt); at = nxt; moved = true; break; }
        cells = save; moves.length = n;
      }
      if (!moved) return null;
    }
    locked.add(t);
  }
  const free = [...Array(SLOTS).keys()].filter((s) => !locked.has(s));
  const key = (c) => free.map((s) => (c[s] == null ? '.' : c[s])).join(',');
  const goal = key(target), seen = new Map([[key(cells), null]]), q = [cells];
  while (q.length) {
    const c = q.shift(), k = key(c);
    if (k === goal) {
      const tail = [];
      for (let n = seen.get(k), kk = k; n; kk = n.prev, n = seen.get(kk)) tail.unshift(n.move);
      return moves.concat(tail);
    }
    for (const s of free) if (c[s] != null) for (const n of neighbours(s)) if (c[n] == null && !locked.has(n)) {
      const d = c.slice(); d[n] = d[s]; d[s] = null;
      const dk = key(d);
      if (!seen.has(dk)) { seen.set(dk, { prev: k, move: { room: c[s], from: s, to: n } }); q.push(d); }
    }
  }
  return null;
}
const depth = (s) => Math.min(...HIDDEN.map((h) => dist(s, h)));
const dist = (a, b) => { const p = xyz(a), q = xyz(b); return Math.abs(p[0] - q[0]) + Math.abs(p[1] - q[1]) + Math.abs(p[2] - q[2]); };

// slot -> room id for an ordered list of room ids (first room in the first visible slot)
// Past fourteen rooms the rest rest in the hidden block, where a vacancy would otherwise be (reachable by the index).
export const SEATS = [...VISIBLE, ...HIDDEN];
export const arrange = (ids) => { const c = Array(SLOTS).fill(null); ids.slice(0, SLOTS - 1).forEach((id, i) => { c[SEATS[i]] = id; }); return c; };

// Legal slides that bring one room to slot t, letting every other room move out of its way.
export function bring(cells, room, t) {
  cells = cells.slice();
  const moves = [];
  const step = (from, to) => { moves.push({ room: cells[from], from, to }); cells[to] = cells[from]; cells[from] = null; };
  let at = cells.indexOf(room), guard = 0;
  while (at !== t && at !== -1) {
    if (++guard > 30) return null;
    const path = bfs(at, (s) => s === t, () => false);
    const nxt = path[1];
    if (cells[nxt] != null) {
      const p = bfs(nxt, (s) => cells[s] == null, (s) => s === at);
      if (!p) return null;
      for (let i = p.length - 1; i > 0; i--) step(p[i - 1], p[i]);
    }
    step(at, nxt); at = nxt;
  }
  return { moves, cells };
}
