// The structure's lattice: W wide, H high, D deep slots holding the rooms, with vacancies so rooms can slide.
// Slots are indexed x + W*z + W*D*y with y=0 the top layer, z=D-1 the front and x=W-1 the right. From the default
// viewpoint (above, front-right) the top layer, the front face and the right face show; the block behind them is
// hidden, and that is where the vacancies rest.
//
// The lattice grows with the number of rooms: 14 fit a 3 x 2 x 3 block, 18 make a true 3 x 3 x 3 cube, and past
// that it widens. Every size keeps at least as many seats in view as there are rooms.
const SIZES = [[3, 2], [3, 3], [4, 3], [4, 4], [5, 4], [5, 5], [6, 5], [6, 6], [7, 6], [7, 7]];     // [width and depth, height]
const inView = (w, h) => w * w + (h - 1) * (2 * w - 1);
export const sizeFor = (n) => SIZES.find(([w, h]) => inView(w, h) >= n) || SIZES[SIZES.length - 1];

const cache = new Map();
export function lattice(n) {
  const [W, H] = sizeFor(n), D = W, key = `${W}x${H}`;
  if (cache.has(key)) return cache.get(key);
  const SLOTS = W * H * D;
  const xyz = (s) => [s % W, Math.floor(s / (W * D)), Math.floor(s / W) % D];
  const slot = (x, y, z) => x + W * z + W * D * y;
  const all = [...Array(SLOTS).keys()];
  // reading order of the seats in view: the top layer back to front, then each lower layer's front row and right column
  const VISIBLE = [];
  for (let z = 0; z < D; z++) for (let x = 0; x < W; x++) VISIBLE.push(slot(x, 0, z));
  for (let y = 1; y < H; y++) { for (let x = 0; x < W; x++) VISIBLE.push(slot(x, y, D - 1)); for (let z = D - 2; z >= 0; z--) VISIBLE.push(slot(W - 1, y, z)); }
  const seen = new Set(VISIBLE), HIDDEN = all.filter((s) => !seen.has(s));
  const SEATS = [...VISIBLE, ...HIDDEN];
  // docking bays: one pitch out of the bottom front row, the middle first, and one off the right side
  const xs = [...Array(W).keys()].sort((a, b) => Math.abs(a - (W - 1) / 2) - Math.abs(b - (W - 1) / 2) || b - a);
  const DOCKS = [...xs.slice(0, 3).map((x) => ({ from: slot(x, H - 1, D - 1), at: [x, H - 1, D] })), { from: slot(W - 1, H - 1, D - 2), at: [W, H - 1, D - 2] }];
  const neighbours = (s) => {
    const [x, y, z] = xyz(s), out = [];
    if (x > 0) out.push(s - 1); if (x < W - 1) out.push(s + 1);
    if (z > 0) out.push(s - W); if (z < D - 1) out.push(s + W);
    if (y > 0) out.push(s - W * D); if (y < H - 1) out.push(s + W * D);
    return out;
  };
  const dist = (a, b) => { const p = xyz(a), q = xyz(b); return Math.abs(p[0] - q[0]) + Math.abs(p[1] - q[1]) + Math.abs(p[2] - q[2]); };
  const depth = (s) => Math.min(...HIDDEN.map((h) => dist(s, h)));

  function bfs(from, goal, blocked) {
    const prev = new Map([[from, -1]]), q = [from];
    while (q.length) {
      const c = q.shift();
      if (goal(c)) { const p = []; for (let k = c; k !== -1; k = prev.get(k)) p.unshift(k); return p; }
      for (const nb of neighbours(c)) if (!prev.has(nb) && !blocked(nb)) { prev.set(nb, c); q.push(nb); }
    }
    return null;
  }

  // Legal slides that take `cells` (slot -> room id or null) to `target` (slot -> room id or null).
  // Rooms are placed one at a time, farthest from the hidden block first; each step moves one room into an
  // adjacent vacancy. Returns [{room, from, to}] or null when it gets cornered (callers then re-seat directly).
  function solve(cells, target, pinned = new Set()) {
    cells = cells.slice();
    const moves = [], locked = new Set(pinned);
    const order = all.filter((s) => target[s] != null && !pinned.has(s)).sort((a, b) => depth(b) - depth(a));
    const step = (from, to) => { moves.push({ room: cells[from], from, to }); cells[to] = cells[from]; cells[from] = null; };
    const clear = (c, keep, hold = -1) => {           // bring a vacancy to c without disturbing `keep`, `hold` or locked slots
      if (cells[c] == null) return true;
      const p = bfs(c, (s) => cells[s] == null, (s) => locked.has(s) || s === keep || s === hold);
      if (!p) return false;
      for (let i = p.length - 1; i > 0; i--) step(p[i - 1], p[i]);
      return true;
    };
    // the last few rooms are placed together by exhaustive search; how many depends on how much room is left to
    // search in, so that the search stays a few thousand states whatever the lattice's size
    let TAIL = Math.min(5, order.length);
    const states = (t) => { const free = SLOTS - pinned.size - (order.length - t); let p = 1; for (let i = 0; i < t; i++) p *= free - i; return p; };
    while (TAIL > 0 && states(TAIL) > 40000) TAIL--;
    for (const t of order.slice(0, Math.max(0, order.length - TAIL))) {
      if (cells.indexOf(target[t]) === -1) return null;
      // whoever sits in the seat leaves it first, and nothing is pushed back into it: otherwise the two can meet
      // head-on in a corridor one slot wide and shuffle for ever
      if (cells[t] != null && cells[t] !== target[t] && !clear(t, -1)) return null;
      let at = cells.indexOf(target[t]), guard = 0;
      while (at !== t) {
        if (++guard > 60 || moves.length > 900) return null;
        const path = bfs(at, (s) => s === t, (s) => locked.has(s));
        if (!path) return null;
        let moved = false;
        const options = [path[1], ...neighbours(at).filter((nb) => nb !== path[1] && !locked.has(nb))];
        for (const nxt of options) {
          const save = cells.slice(), had = moves.length;
          if (clear(nxt, at, nxt === t ? -1 : t)) { step(at, nxt); at = nxt; moved = true; break; }
          cells = save; moves.length = had;
        }
        if (!moved) return null;
      }
      locked.add(t);
    }
    const free = all.filter((s) => !locked.has(s));
    const keyOf = (c) => free.map((s) => (c[s] == null ? '.' : c[s])).join(',');
    const goal = keyOf(target), seenStates = new Map([[keyOf(cells), null]]), q = [cells];
    while (q.length) {
      const c = q.shift(), k = keyOf(c);
      if (k === goal) {
        const tail = [];
        for (let node = seenStates.get(k), kk = k; node; kk = node.prev, node = seenStates.get(kk)) tail.unshift(node.move);
        return moves.concat(tail);
      }
      if (seenStates.size > 60000) return null;
      for (const s of free) if (c[s] != null) for (const nb of neighbours(s)) if (c[nb] == null && !locked.has(nb)) {
        const d = c.slice(); d[nb] = d[s]; d[s] = null;
        const dk = keyOf(d);
        if (!seenStates.has(dk)) { seenStates.set(dk, { prev: k, move: { room: c[s], from: s, to: nb } }); q.push(d); }
      }
    }
    return null;
  }

  // slot -> room id for an ordered list of room ids (the first room in the first seat in view). One slot always
  // stays vacant, or nothing could move.
  const arrange = (ids) => { const c = Array(SLOTS).fill(null); ids.slice(0, SLOTS - 1).forEach((id, i) => { c[SEATS[i]] = id; }); return c; };

  // Legal slides that bring one room to slot t, letting every other room move out of its way.
  function bring(cells, room, t) {
    cells = cells.slice();
    const moves = [];
    const step = (from, to) => { moves.push({ room: cells[from], from, to }); cells[to] = cells[from]; cells[from] = null; };
    let at = cells.indexOf(room), guard = 0;
    if (at === -1) return null;
    while (at !== t) {
      if (++guard > 4 * (W + H + D)) return null;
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

  // ---- the idle shuffle: the structure shifting as it does in the films ----
  // A train is a line of rooms that slides together along its rails, one or two slots, into the vacancy ahead of it.
  // A shift is up to three trains at once that share no slot. Every shift can be taken back.
  const DIRS = [[1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1], [0, 1, 0], [0, -1, 0]];
  function trains(cells, busy = new Set()) {
    const can = [], inside = (a, b, c) => a >= 0 && a < W && b >= 0 && b < H && c >= 0 && c < D;
    for (const v of all) {
      if (cells[v] != null || busy.has(v)) continue;
      const [x, y, z] = xyz(v);
      for (const [dx, dy, dz] of DIRS) {            // the rooms come from behind v and travel along (dx, dy, dz)
        const line = [], gap = [v];
        for (let k = 1; inside(x - dx * k, y - dy * k, z - dz * k); k++) { const sl = slot(x - dx * k, y - dy * k, z - dz * k); if (cells[sl] == null) break; line.push(sl); }
        if (!line.length) continue;
        for (let k = 1; k < 2 && inside(x + dx * k, y + dy * k, z + dz * k); k++) { const sl = slot(x + dx * k, y + dy * k, z + dz * k); if (cells[sl] != null || busy.has(sl)) break; gap.push(sl); }
        const one = dx + W * dz + W * D * dy;
        for (let n = 1; n <= line.length; n++) for (let by = 1; by <= gap.length; by++) {
          const moves = line.slice(0, n).map((from) => ({ room: cells[from], from, to: from + one * by }));
          can.push({ moves, by, lift: dy !== 0, slots: new Set([...line.slice(0, n), ...gap.slice(0, by)]), w: n * n * (by > 1 ? 1.4 : 1) * (dy ? 1.5 : 1) });      // long rows, long runs and lifts are the better show
        }
      }
    }
    return can;
  }
  function shift(cells, busy = new Set(), last = null, rnd = Math.random) {
    const was = new Map(); if (last) for (const t of last.trains) for (const m of t.moves) was.set(m.room, m.from);
    let can = trains(cells, busy).filter((c) => !c.moves.every((m) => was.get(m.room) === m.to));      // never just the last shift taken back
    const picked = [], want = rnd() < 0.5 ? 1 : rnd() < 0.7 ? 2 : 3;
    while (can.length && picked.length < want) {
      let at = rnd() * can.reduce((a, c) => a + c.w, 0), got = can[can.length - 1];
      for (const c of can) { at -= c.w; if (at <= 0) { got = c; break; } }
      picked.push(got);
      can = can.filter((c) => { for (const sl of c.slots) if (got.slots.has(sl)) return false; return true; });
    }
    if (!picked.length) return null;
    const next = cells.slice();
    for (const t of picked) for (const m of t.moves) next[m.from] = null;
    for (const t of picked) for (const m of t.moves) next[m.to] = m.room;
    return { trains: picked.map(({ moves, by, lift }) => ({ moves, by, lift })), cells: next };
  }
  function undo(cells, sh) {
    const next = cells.slice(), back = [];
    for (const t of sh.trains) { for (const m of t.moves) if (next[m.to] !== m.room) return null; }
    for (const t of sh.trains) for (const m of t.moves) next[m.to] = null;
    for (const t of sh.trains) { for (const m of t.moves) { if (next[m.from] != null) return null; next[m.from] = m.room; } back.push({ moves: t.moves.slice().reverse().map((m) => ({ room: m.room, from: m.to, to: m.from })), by: t.by, lift: t.lift }); }
    return { trains: back, cells: next };
  }

  const L = { W, H, D, SLOTS, xyz, slot, VISIBLE, HIDDEN, SEATS, DOCKS, neighbours, solve, arrange, bring, shift, undo };
  cache.set(key, L);
  return L;
}
