// The walls of a room, drawn once on a 2D canvas and handed to the structure's renderer (lib/cubescene.js).
//
// A wall is what a subject would see from inside the mechanism's shaft: a steel frame, a three-by-three field of
// backlit panels etched with the room's own pattern, and a square hatch in the middle. It is drawn as data, not
// as a picture: red is how much light the bare steel returns, green is where the wall glows with the room's own
// light, blue is the trim that outlines a room in the dark. The renderer colours it.
const S = 512, F = 34, M = 8, C = (S - 2 * F - 2 * M) / 3;      // edge, frame, mullion, one panel
const ch = (steel, glow = 0, trim = 0) => `rgb(${Math.round(steel)},${Math.round(glow)},${Math.round(trim)})`;
const rng = (seed) => () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
export const hash = (s) => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };

const HI = ch(24, 232), MID = ch(20, 176), LO = ch(11, 62);

// One etched panel, drawn in a box of side s whose origin is its own centre, so it can be mirrored and turned.
const PANELS = {
  nest(c, s) {
    for (let k = 0; k < 3; k++) { const a = s * (0.11 + k * 0.125); c.strokeStyle = LO; c.lineWidth = 7; c.strokeRect(-s / 2 + a, -s / 2 + a, s - 2 * a, s - 2 * a); c.strokeStyle = HI; c.lineWidth = 3; c.strokeRect(-s / 2 + a + 5, -s / 2 + a + 5, s - 2 * a - 10, s - 2 * a - 10); }
    c.fillStyle = HI; c.fillRect(-s * 0.07, -s * 0.07, s * 0.14, s * 0.14);
  },
  grid(c, s, r) {
    const n = 4, pad = s * 0.1, gap = s * 0.035, w = (s - 2 * pad - (n - 1) * gap) / n;
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) { const v = r(); c.fillStyle = v < 0.2 ? LO : v < 0.55 ? MID : HI; c.fillRect(-s / 2 + pad + i * (w + gap), -s / 2 + pad + j * (w + gap), w, w); }
  },
  slots(c, s, r) {
    const n = 7, pad = s * 0.11, h = (s - 2 * pad) / (n * 2 - 1);
    for (let i = 0; i < n; i++) { const len = (s - 2 * pad) * (0.45 + 0.55 * r()); c.fillStyle = i % 3 === 1 ? MID : HI; c.fillRect(-s / 2 + pad, -s / 2 + pad + i * 2 * h, len, h); c.fillStyle = LO; c.fillRect(-s / 2 + pad + len + 4, -s / 2 + pad + i * 2 * h, Math.max(0, s - 2 * pad - len - 4), h); }
  },
  circuit(c, s, r) {
    const n = 6, pad = s * 0.12, u = (s - 2 * pad) / (n - 1), at = (i) => -s / 2 + pad + i * u;
    c.lineCap = 'square'; c.lineJoin = 'miter';
    for (let k = 0; k < 6; k++) {
      let x = Math.floor(r() * n), y = Math.floor(r() * n);
      c.beginPath(); c.moveTo(at(x), at(y));
      for (let j = 0; j < 3; j++) { if (j % 2) x = Math.floor(r() * n); else y = Math.floor(r() * n); c.lineTo(at(x), at(y)); }
      c.strokeStyle = LO; c.lineWidth = 9; c.stroke(); c.strokeStyle = k % 2 ? HI : MID; c.lineWidth = 3; c.stroke();
      c.fillStyle = HI; c.fillRect(at(x) - 5, at(y) - 5, 10, 10);
    }
  },
  ring(c, s) {
    c.strokeStyle = LO; c.lineWidth = 12; c.beginPath(); c.arc(0, 0, s * 0.3, 0, 7); c.stroke();
    c.strokeStyle = HI; c.lineWidth = 4; c.beginPath(); c.arc(0, 0, s * 0.3, 0, 7); c.stroke();
    c.beginPath(); c.arc(0, 0, s * 0.15, 0, 7); c.stroke();
    c.fillStyle = HI; for (let k = 0; k < 4; k++) { c.rotate(Math.PI / 2); c.fillRect(s * 0.35, -2, s * 0.08, 4); }
    c.fillRect(-4, -4, 8, 8);
  },
  quarter(c, s) {
    c.fillStyle = LO; c.fillRect(-4, -s / 2 + 8, 8, s - 16); c.fillRect(-s / 2 + 8, -4, s - 16, 8);
    for (const [i, j] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) { c.strokeStyle = HI; c.lineWidth = 3; c.strokeRect(i * s * 0.25 - s * 0.13, j * s * 0.25 - s * 0.13, s * 0.26, s * 0.26); c.fillStyle = MID; c.fillRect(i * s * 0.25 - s * 0.05, j * s * 0.25 - s * 0.05, s * 0.1, s * 0.1); }
  },
  // a dormant block: machinery with nobody's room in it. Bare plate under a row of rivets, a bank of louvres with
  // the faintest light behind them, and one tell-tale
  plate(c, s, r) {
    c.fillStyle = ch(96); c.fillRect(-s / 2, -s / 2, s, s);
    c.fillStyle = ch(150); for (let i = 0; i < 5; i++) { c.beginPath(); c.arc(-s * 0.36 + i * s * 0.18, -s * 0.38, 3.5, 0, 7); c.fill(); }
    const n = 6, top = -s * 0.24, h = (s * 0.6) / (n * 2 - 1);
    for (let i = 0; i < n; i++) { const y = top + i * 2 * h; c.fillStyle = ch(20, 46); c.fillRect(-s * 0.36, y, s * 0.5, h); c.fillStyle = ch(160); c.fillRect(-s * 0.36, y - 2, s * 0.5, 2); }
    c.fillStyle = ch(52); c.fillRect(s * 0.2, top, s * 0.16, s * 0.6); c.strokeStyle = ch(150); c.lineWidth = 2; c.strokeRect(s * 0.2, top, s * 0.16, s * 0.6);
    c.fillStyle = ch(14, 230); c.fillRect(s * 0.25, top + s * 0.06 + Math.floor(r() * 4) * s * 0.12, s * 0.06, s * 0.05);
  },
  // conduit: pipes run across the plate between two junction boxes, clamped at each end
  conduit(c, s, r) {
    c.fillStyle = ch(88); c.fillRect(-s / 2, -s / 2, s, s);
    for (let i = 0; i < 4; i++) { const y = -s * 0.3 + i * s * 0.2 + (r() - 0.5) * s * 0.04, w = 7 + Math.floor(r() * 3) * 3;
      c.fillStyle = ch(30); c.fillRect(-s / 2, y - w / 2 - 2, s, w + 4); c.fillStyle = ch(150); c.fillRect(-s / 2, y - w / 2, s, w); c.fillStyle = ch(200); c.fillRect(-s / 2, y - w / 2, s, 2);
      for (const x of [-s * 0.3, s * 0.3]) { c.fillStyle = ch(112); c.fillRect(x - 5, y - w / 2 - 4, 10, w + 8); } }
    c.fillStyle = ch(14, 150); c.fillRect(-s * 0.05, -s * 0.44, s * 0.1, s * 0.035);
  },
};
// Which pattern a wall's four corner panels and four edge panels wear, per variant.
// The first VARIANTS are the walls a room can wear (a room's id picks one, so a room added from the Dock is etched
// like any other); the last is the dormant block that fills a seat no room has taken yet.
const WEAR = [['nest', 'circuit'], ['grid', 'slots'], ['circuit', 'ring'], ['quarter', 'grid'], ['ring', 'slots'], ['slots', 'nest'], ['grid', 'quarter'], ['quarter', 'circuit'], ['plate', 'conduit']];
export const VARIANTS = WEAR.length - 1, DORMANT_VARIANT = VARIANTS;

function wall(variant) {
  const cv = document.createElement('canvas'); cv.width = cv.height = S;
  const c = cv.getContext('2d', { willReadFrequently: true });
  const bare = variant === DORMANT_VARIANT;
  c.fillStyle = ch(78); c.fillRect(0, 0, S, S);
  // the frame: a lit outer edge, a groove where the panel field begins, and the trim that outlines the room
  c.strokeStyle = ch(118); c.lineWidth = 3; c.strokeRect(1.5, 1.5, S - 3, S - 3);
  c.strokeStyle = ch(24); c.lineWidth = 4; c.strokeRect(F - 4, F - 4, S - 2 * F + 8, S - 2 * F + 8);
  c.strokeStyle = ch(30, 0, 255); c.lineWidth = 4; c.strokeRect(13, 13, S - 26, S - 26);
  for (const [x, y] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {      // corner gussets, each with its bolt
    const gx = x * (S - F - 6), gy = y * (S - F - 6);
    c.fillStyle = ch(86); c.fillRect(gx + 3, gy + 3, F, F); c.strokeStyle = ch(30); c.lineWidth = 2; c.strokeRect(gx + 3, gy + 3, F, F);
    c.fillStyle = ch(28); c.beginPath(); c.arc(gx + 3 + F / 2, gy + 3 + F / 2, 7, 0, 7); c.fill(); c.fillStyle = ch(128); c.beginPath(); c.arc(gx + 2 + F / 2, gy + 2 + F / 2, 3.5, 0, 7); c.fill();
  }
  // the panel field
  const [cornerWear, edgeWear] = WEAR[variant];      // the same seed for all four of a kind: one pattern, mirrored and turned
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
    if (i === 1 && j === 1) continue;
    const x = F + i * (C + M), y = F + j * (C + M), isCorner = i !== 1 && j !== 1;
    c.fillStyle = bare ? ch(96) : ch(18, 128); c.fillRect(x, y, C, C);
    c.save(); c.beginPath(); c.rect(x, y, C, C); c.clip(); c.translate(x + C / 2, y + C / 2);
    if (isCorner) c.scale(i === 2 ? -1 : 1, j === 2 ? -1 : 1); else c.rotate(j === 0 ? 0 : i === 2 ? Math.PI / 2 : j === 2 ? Math.PI : -Math.PI / 2);
    PANELS[isCorner ? cornerWear : edgeWear](c, C, rng(isCorner ? 31 + variant : 77 + variant));
    c.restore();
    c.strokeStyle = ch(10, 18); c.lineWidth = 3; c.strokeRect(x + 1.5, y + 1.5, C - 3, C - 3);       // the gasket each panel sits in
  }
  // mullions: a groove down the middle and rivets along it
  for (let k = 1; k < 3; k++) { const p = F + k * (C + M) - M / 2;
    c.fillStyle = ch(26); c.fillRect(p - 1, F, 2, S - 2 * F); c.fillRect(F, p - 1, S - 2 * F, 2);
    c.fillStyle = ch(104); for (let q = F + 16; q < S - F; q += 28) { c.fillRect(p - 2, q, 4, 4); c.fillRect(q, p - 2, 4, 4); } }
  // the hatch: a collar, a ring of trim, and two leaves that part down the middle (the renderer opens them)
  const hx = F + C + M, hs = C;
  c.fillStyle = ch(92); c.fillRect(hx, hx, hs, hs); c.strokeStyle = ch(130); c.lineWidth = 2; c.strokeRect(hx + 1, hx + 1, hs - 2, hs - 2);
  c.strokeStyle = ch(34, 0, 255); c.lineWidth = 4; c.strokeRect(hx + 10, hx + 10, hs - 20, hs - 20);
  const dx = hx + 17, ds = hs - 34;
  c.fillStyle = ch(14, bare ? 0 : 210); c.fillRect(dx - 3, dx - 3, ds + 6, ds + 6);                  // the room's light leaks round the door
  c.fillStyle = ch(44); c.fillRect(dx, dx, ds, ds); c.strokeStyle = ch(18); c.lineWidth = 2; c.strokeRect(dx + 4, dx + 4, ds - 8, ds - 8);
  c.fillStyle = ch(10); c.fillRect(S / 2 - 1.5, dx, 3, ds);                               // the seam between the leaves
  c.strokeStyle = ch(18); c.lineWidth = 9; c.beginPath(); c.arc(S / 2, S / 2, ds * 0.27, 0, 7); c.stroke();       // the wheel that undogs it
  c.strokeStyle = ch(150); c.lineWidth = 5; c.beginPath(); c.arc(S / 2, S / 2, ds * 0.27, 0, 7); c.stroke();
  c.lineWidth = 4; for (let k = 0; k < 3; k++) { const a = (k * Math.PI) / 3 + 0.26; c.beginPath(); c.moveTo(S / 2 - Math.cos(a) * ds * 0.27, S / 2 - Math.sin(a) * ds * 0.27); c.lineTo(S / 2 + Math.cos(a) * ds * 0.27, S / 2 + Math.sin(a) * ds * 0.27); c.stroke(); }
  c.fillStyle = ch(170); c.beginPath(); c.arc(S / 2, S / 2, 6, 0, 7); c.fill();
  for (const [x, y] of [[0, 0], [1, 0], [0, 1], [1, 1]]) { c.fillStyle = ch(136); c.fillRect(hx + 3 + x * (hs - 11), hx + 3 + y * (hs - 11), 5, 5); }
  // brushed steel: a little grain on the red channel only, so the light and the trim stay clean
  const img = c.getImageData(0, 0, S, S), d = img.data, r = rng(9 + variant);
  for (let y = 0; y < S; y++) { const row = (r() - 0.5) * 9; for (let x = 0; x < S; x++) { const o = (y * S + x) * 4; if (d[o + 1] < 40) d[o] = Math.max(0, Math.min(255, d[o] + row + (r() - 0.5) * 10)); d[o + 3] = 255; } }
  return d;
}
// drawn once a visit to the control room, however many times a scene is built (the cube page, every dossier)
const WALLS = new Map();
export const WALL = { size: S, layers: VARIANTS + 1, draw: (v) => { if (!WALLS.has(v)) WALLS.set(v, new Uint8Array(wall(v).buffer)); return WALLS.get(v); } };
// the hatch's leaves in wall coordinates (0..1): where the renderer lets the room's light out
export const DOOR = { half: (C - 34) / 2 / S };

// A room's number, stencilled across the top of each wall: one grey channel, 256 x 128.
export const GLYPH = { w: 256, h: 128 };
const GLYPHS = new Map();
export function glyph(label, face = '') {      // `face`: anything that changes when the stencil face has loaded, so that numbers drawn before it are drawn again
  const key = `${face}|${label}`; if (GLYPHS.has(key)) return GLYPHS.get(key);
  const cv = document.createElement('canvas'); cv.width = GLYPH.w; cv.height = GLYPH.h;
  const c = cv.getContext('2d', { willReadFrequently: true });
  c.fillStyle = '#000'; c.fillRect(0, 0, GLYPH.w, GLYPH.h);
  c.fillStyle = '#fff'; c.textBaseline = 'alphabetic';
  let px = 158; c.font = `900 ${px}px "Big Shoulders Display", "Arial Narrow", Impact, sans-serif`;
  const w = c.measureText(label).width; if (w > GLYPH.w - 12) { px *= (GLYPH.w - 12) / w; c.font = `900 ${px}px "Big Shoulders Display", "Arial Narrow", Impact, sans-serif`; }
  c.fillText(label, 4, GLYPH.h - 9 - (158 - px) * 0.35);
  const d = c.getImageData(0, 0, GLYPH.w, GLYPH.h).data, out = new Uint8Array(GLYPH.w * GLYPH.h);
  for (let i = 0; i < out.length; i++) out[i] = d[i * 4];
  if (GLYPHS.size > 400) GLYPHS.clear();
  GLYPHS.set(key, out);
  return out;
}
