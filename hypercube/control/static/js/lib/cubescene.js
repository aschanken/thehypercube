// The structure, drawn: a lattice of lit rooms in a dark shaft, on WebGL 2 with nothing but this file, lib/gl.js
// and the walls from lib/walltex.js.
//
// What is drawn. Every room is one box wearing a wall on each face (frame, etched panels, a hatch, its number in
// stencil). Its panels glow with the room's own light: mint where a subject got out, red where every subject was
// sealed in, dark where nobody has been, white-hot while a subject is inside, when its hatches stand open and
// throw shafts of light into the dust. A room is lit from within: the glow is hottest where the eye's line to the
// middle of the room crosses the wall, so it travels over the panels as the structure turns. Every lit room is a
// lamp to what stands near it: the floor plate, the rails and its neighbours' steel take its colour. Rails, a
// cage and the docking bays are plain steel. The floor is black plate that returns a dim reflection, and the
// whole picture gets a bloom so lit panels bleed into the dark the way they do through a camera.
//
// How it is driven. components/structure.js owns which room is in which slot and tells the scene where each room
// is going (`place`), what state it is in (`look`), when it flinches (`pulse`), how much of its clock is spent
// (`clock`) and which rooms to leave lit (`spot`). The scene owns the camera, the pointer, the easing and the
// frame loop. A room pointed at is drawn out of the lattice on its rails, towards the eye, and its neighbours
// give way; `present` draws it right out, brings the eye to its hatch and opens it. Coordinates given to the
// scene are lattice coordinates (x right, y DOWN from the top layer, z towards the viewer), the same ones
// lib/lattice.js speaks.
import { start, compiled, finish, target, msaaTarget, perspective, lookAt, mul, cubeMesh, norm } from './gl.js';
import { WALL, GLYPH, DOOR, VARIANTS, DORMANT_VARIANT, glyph, hash } from './walltex.js';

const GAP = 0.1;                       // a room rides this far above the floor, on its rails
const PITCH = 1.2, PARTED = 1.82;      // slot to slot, closed up and parted
const FOV = (24 * Math.PI) / 180;
const BG = [0.043, 0.055, 0.063];      // --bg
const STEEL = [0.42, 0.47, 0.5], CAGE = [0.24, 0.27, 0.29], AMBER = [0.55, 0.4, 0.12], BAR = [0.5, 0.35, 0.09], FAR = [0.15, 0.175, 0.19], SHAFT = [0.2, 0.225, 0.245], CARR = [0.26, 0.29, 0.31];
const LAMPS = 40;                      // how many rooms light their neighbours' steel at once: the brightest ones (the floor takes them all)
const LM = 128;                        // the floor's light map: this many texels a side
const MOTES = 180;                     // dust in the shaft
const PULL = 0.42, RECOIL = 0.05;      // how far a room pointed at is drawn out, and how far its neighbours give way
const DWELL = 90;                      // ms the pointer rests on a room before it rides out
const ZOOM = [0.5, 1.7];
const LOOKS = {                        // [the room's light, how hard it burns, how far its hatches stand open]
  pass: [[0.56, 0.98, 0.78], 0.9, 0], fail: [[1, 0.2, 0.13], 1.1, 0], off: [[0.46, 0.66, 0.86], 0.3, 0],      // nobody has been in: on standby, its panels a low cold blue
  dormant: [[0.5, 0.62, 0.74], 0.13, 0],                // a block with no room in it: steel, and a tell-tale
  live: [[1, 0.76, 0.34], 1.5, 1], lost: [[1, 0.2, 0.13], 0.5, 0],
  next: [[1, 0.74, 0.32], 0.66, 0.16],                   // waiting in a bay for its subject: a low amber, the hatches just cracked
};
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const ease = (t) => { t = clamp(t, 0, 1); return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };
// --e-slide, the curve a room travels its rail on (css/tokens.css): cubic-bezier(.65, 0, .15, 1)
const slide = (x) => { x = clamp(x, 0, 1); let t = x; for (let i = 0; i < 6; i++) { const u = 1 - t, f = 1.95 * t * u * u + 0.45 * t * t * u + t * t * t - x, d = 1.95 * u * (1 - 3 * t) + 0.45 * t * (2 - 3 * t) + 3 * t * t; if (Math.abs(d) < 1e-5) break; t = clamp(t - f / d, 0, 1); } return 3 * t * t * (1 - t) + t * t * t; };
const toward = (v, to, by) => (Math.abs(to - v) <= by ? to : v + Math.sign(to - v) * by);      // at constant purpose, and stops dead
const AXES = [[1, 0, 0], [-1, 0, 0], [0, 0, 1], [0, 0, -1], [0, 1, 0]];      // the ways a room can be drawn out: never down
// a tube striking: on, nearly out, most of the way, a dip, on
const strike = (ms) => (ms < 0 ? 0 : ms < 70 ? 1.1 : ms < 150 ? 0.12 : ms < 230 ? 0.85 : ms < 300 ? 0.3 : 1);

const LIGHTS = `uniform highp int uLn; uniform vec3 uLp[${LAMPS}]; uniform vec3 uLc[${LAMPS}];`;
// How finely it is drawn. The scene watches how long its frames really take and steps down this ladder until it is
// smooth, then tries its way back up (the governor, below). px: the picture's resolution against the canvas's;
// msaa: samples an edge; march: steps through a shaft of light; bloom: levels of bleed; mirror: the floor's
// reflection; far: the machine beyond the lattice.
const TIERS = [
  { px: 1, msaa: 4, march: 10, bloom: 3, mirror: true, far: true },
  { px: 0.84, msaa: 4, march: 8, bloom: 3, mirror: true, far: true },
  { px: 0.7, msaa: 4, march: 6, bloom: 2, mirror: true, far: true },
  { px: 0.58, msaa: 2, march: 5, bloom: 2, mirror: true, far: true },
  { px: 0.5, msaa: 2, march: 4, bloom: 1, mirror: false, far: false },
];
const MAX_PX = 2.6e6;                  // the canvas never holds more pixels than this, whatever the screen's density
// What the governor settled on is remembered (hc.gl), so the next visit starts where this one ended. hc.quality
// pins it: "full" never steps down (for a picture of it), "low" stays at the bottom.
const GL_KEY = 'hc.gl', PIN_KEY = 'hc.quality';
const stored = (k) => { try { return localStorage.getItem(k); } catch { return null; } };
let settled = null;
const pause = () => new Promise((r) => setTimeout(r, 0));
const VS = `#version 300 es
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aN; layout(location=2) in vec2 aUV;
layout(location=3) in vec3 iPos; layout(location=4) in vec3 iScale; layout(location=5) in vec3 iColor; layout(location=6) in vec4 iP; layout(location=7) in vec4 iQ;
uniform mat4 uVP; uniform float uMirror; uniform vec3 uEye; ${LIGHTS}
out vec3 vN; out vec3 vW; out vec3 vColor; out vec2 vUV; out vec4 vP; out vec4 vQ; out vec3 vL; out vec3 vSpill; flat out vec3 vE;
void main() {
  vec3 w = iPos + aPos * iScale; vec3 n = aN; vec3 s = vec3(0.);
  // what the lit rooms near a room throw onto its steel (its own lamp is behind its own walls and adds nothing)
  if (iQ.y < 1.5) for (int i = 0; i < uLn; i++) { vec3 d = uLp[i] - w; float r2 = dot(d, d); s += uLc[i] * max(dot(n, d), 0.) * inversesqrt(r2) / (1. + r2 * 1.5); }
  vec3 eye = uEye;
  if (uMirror > .5) { w.y = -w.y; n.y = -n.y; eye.y = -eye.y; }
  vSpill = s; vL = aPos; vE = (eye - iPos) / iScale;
  vN = n; vW = w; vColor = iColor; vUV = aUV; vP = iP; vQ = iQ;
  gl_Position = uVP * vec4(w, 1.);
}`;
// iP = (light, hot, open, wall variant)   iQ = (number layer, kind, flash, moving)
// kind 0 a room, 1 steel, 2 a vacant bay's outline, 3 a docking bay (with iP.y set: the clock band round it, iP.x of it spent), 4 the entrance pad, 5 the shell
const FS = `#version 300 es
precision highp float; precision highp sampler2DArray;
in vec3 vN; in vec3 vW; in vec3 vColor; in vec2 vUV; in vec4 vP; in vec4 vQ; in vec3 vL; in vec3 vSpill; flat in vec3 vE;
uniform sampler2DArray uWall; uniform sampler2DArray uGlyph; uniform sampler2D uLm; uniform vec4 uLmAt;
uniform vec3 uEye; uniform vec3 uBg; uniform vec2 uFog; uniform float uMirror; uniform float uPower; uniform float uDoor; uniform float uTime; uniform float uGhost; uniform float uTop;
out vec4 o;
void main() {
  float kind = vQ.y;
  vec3 N = normalize(vN);
  float key = max(dot(N, normalize(vec3(.42, .8, .5))), 0.), fill = max(dot(N, normalize(vec3(-.7, .15, .45))), 0.);
  float lit = .13 + .6 * key + .2 * fill;
  vec3 col; float glow = 0., alpha = 1.;
  if (kind < .5) {
    vec2 uv = vec2(vUV.x, 1. - vUV.y);
    vec4 t = texture(uWall, vec3(uv, vP.w));
    float steel = t.r, panel = t.g, trim = t.b;
    vec2 g = (uv - vec2(.075, .06)) / vec2(.68, .34);
    float paint = texture(uGlyph, vec3(clamp(g, 0., 1.), vQ.x)).r * step(0., g.x) * step(g.x, 1.) * step(0., g.y) * step(g.y, 1.);
    if (uGhost > .5) {          // a room pointed at from behind other rooms: its outline and its number, through them
      vec2 q = abs(vUV - .5); float edge = smoothstep(.455, .475, max(q.x, q.y));
      o = vec4(vec3(1., .7, .26) * (edge * .5 + trim * .28 + paint * .34), 0.); return;
    }
    float power = vP.x * uPower, hot = vP.y;
    // the lamp inside: brightest where the line from the eye to the middle of the room crosses this wall
    vec3 Nl = N; if (uMirror > .5) Nl.y = -Nl.y;
    vec3 off = vL - vE * (.5 / max(dot(Nl, vE), .52)); off -= Nl * dot(off, Nl);
    float lamp = .8 + .6 * exp(-dot(off, off) * 2.6);
    vec3 base = vec3(.56, .62, .66) * steel * lit + vColor * steel * min(power, 1.2) * .07 + vSpill * steel * .62;      // steel, the room's own light on it, and its neighbours'
    base = mix(base, mix(vec3(.78, .8, .76) * (lit + .15), vec3(.012, .016, .018), clamp(power * 1.6, 0., 1.)), paint * .96);   // the stencilled number: pale on a dark wall, black against a lit one
    vec2 d = abs(uv - .5) / uDoor;
    float leaf = step(max(d.x, d.y), 1.) * step(d.x, vP.z * 1.02);                              // the hatch's leaves part from the middle
    vec3 em = vColor * panel * power * lamp * (1. - paint * .95);
    em += mix(vColor * (.16 + .5 * min(power, 1.)), vec3(1.), hot) * trim * (.55 + 1.5 * hot + vQ.w);
    em = mix(em, vec3(1., .96, .86) * 2.2, leaf);
    float fl = vQ.z;
    em += (fl > 0. ? vec3(1., .82, .5) : vec3(1., .16, .08)) * abs(fl) * (panel * 1.1 + trim + leaf);
    col = base * (1. - leaf) + em;
    glow = dot(em, vec3(.3, .5, .2));
  } else if (kind < 1.5) {
    // steel takes the light of the rooms near it: what falls on the floor under it (the light map), thinner the
    // higher it stands, and what its own corners catch
    float y = uMirror > .5 ? -vW.y : vW.y;
    vec3 pool = texture(uLm, (vW.xz - uLmAt.xy) * uLmAt.z + .5).rgb * uLmAt.w * exp(-max(y, 0.) * .7);
    col = vColor * lit + vColor * vP.x * 2.2 + (vColor + .12) * (pool * (.55 + .6 * max(N.y, 0.)) + vSpill * .9);
    glow = vP.x * .8;
    float rise = clamp((y - uTop) / 11., 0., 1.); col = mix(col, uBg, rise * .92);      // what runs up the shaft is lost in the dark above
  } else if (kind > 4.5) {
    // the shell: the inside of the vast plated box the structure hangs in, almost lost in the dark
    vec3 an = abs(N); vec2 q = (an.x > .5 ? vW.zy : vW.xy) / 2.6, gq = abs(fract(q) - .5), fw = fwidth(q);
    float line = 1. - smoothstep(0., 1.5, min((.5 - gq.x) / fw.x, (.5 - gq.y) / fw.y));
    float h = fract(sin(dot(floor(q), vec2(127.1, 311.7))) * 43758.5453);
    float inset = smoothstep(.5, .4, max(gq.x, gq.y)) * (1. - smoothstep(.36, .3, max(gq.x, gq.y)));
    col = uBg * (.9 + 1.5 * h * h) + vec3(.16, .2, .23) * (line + inset * .35 * h);
    col *= .3 + .7 * exp(-max(vW.y, 0.) * .09);
  } else {
    if (N.y < .5) discard;
    vec2 q = abs(vUV - .5) * 2.;
    float e = max(q.x, q.y), w = fwidth(e) * 1.5;
    float line = smoothstep(.93 - w, .93, e) * (1. - smoothstep(.985, .985 + w, e));
    if (kind < 2.5) { float dash = step(.5, fract((vUV.x + vUV.y) * 7. + .25)); col = vec3(.3, .36, .4); alpha = line * dash * .8; }
    else if (kind < 3.5 && vP.y > .5) {      // the clock of an occupied room: a band round its bay that burns away as the time is spent
      vec2 c = vUV - .5; float spent = step(fract(atan(c.x, c.y) / 6.2832 + .5), vP.x), band = smoothstep(.82 - w, .82, e) * (1. - smoothstep(.95, .95 + w, e));
      float notch = step(.12, fract(atan(c.x, c.y) / 6.2832 * 48.));
      col = mix(vec3(.72, .5, .12), vec3(1., .84, .46), spent); alpha = band * mix(.5 * notch, 1., spent); }
    else { float hatch = smoothstep(.42, .5, abs(fract((vUV.x - vUV.y) * 6. - (kind < 3.5 ? uTime * .15 : 0.)) - .5)) * step(e, .9);
      col = kind < 3.5 ? vec3(1., .7, .14) : vec3(.5, .56, .6); alpha = line * .9 + hatch * (kind < 3.5 ? .2 : .14); glow = kind < 3.5 ? .25 : 0.; }
    alpha *= 1. - uMirror;
  }
  float dist = length(uEye - vW), fog = clamp((dist - uFog.x) / (uFog.y - uFog.x), 0., 1.);
  col = mix(col, uBg, fog * (kind > 4.5 ? .25 : .7)); glow *= 1. - fog * .5;
  if (uMirror > .5) { float f = .6 * exp(-max(0., -vW.y) * .8); col *= f; glow *= f * .6; }
  o = kind < 1.5 || kind > 4.5 ? vec4(col, clamp(glow, 0., 1.)) : vec4(col, alpha);
}`;
// the floor: black plate, the grid of its seams, the pools of light under the lit rooms, and a square ripple for
// every action a subject finishes (uRip: x, z, seconds since, +1 or -1 when the command failed)
const FLOOR_VS = `#version 300 es
layout(location=0) in vec2 aPos; uniform mat4 uVP; out vec2 vXZ;
void main() { vXZ = aPos * 40.; gl_Position = uVP * vec4(vXZ.x, 0., vXZ.y, 1.); }`;
const FLOOR_FS = `#version 300 es
precision highp float; in vec2 vXZ; uniform vec3 uBg; uniform float uPitch; uniform vec2 uHalf; uniform vec4 uRip[4]; uniform sampler2D uLm; uniform vec4 uLmAt; out vec4 o;
void main() {
  vec2 p = vXZ / uPitch + uHalf + .5, g = abs(fract(p) - .5), w = fwidth(p);
  float line = 1. - smoothstep(0., 1.4, min(g.x / w.x, g.y / w.y));
  float r = length(vXZ), near = 1. - smoothstep(2.5, 11., r);
  vec3 s = texture(uLm, (vXZ - uLmAt.xy) * uLmAt.z + .5).rgb * uLmAt.w;
  vec3 col = uBg * .82 + vec3(.2, .25, .28) * line * near * .55 + s * (.3 + .5 * line);
  for (int i = 0; i < 4; i++) { float age = uRip[i].z; if (age < 0. || age > 1.5) continue;
    vec2 d = abs(vXZ - uRip[i].xy); float ring = 1. - smoothstep(0., .07, abs(max(d.x, d.y) - .55 - age * 3.6)), fade = 1. - age / 1.5;
    col += (uRip[i].w > 0. ? vec3(1., .72, .3) : vec3(1., .2, .12)) * ring * fade * fade * .55; }
  o = vec4(col, mix(1., .52, near) + line * near * .25);
}`;
// The floor's light map: every lit room is a lamp over the plate, drawn once into a small picture of the floor seen
// from above. The floor and the steel read their light from it, so a frame costs the same with five lit rooms or
// with sixty. uLmAt = (the middle of what it covers in x and z, one over its width, how its numbers are scaled)
const LM_VS = `#version 300 es
layout(location=0) in vec2 aPos; layout(location=1) in vec3 iPos; layout(location=2) in vec3 iColor; uniform vec4 uLmAt; out vec3 vD; out vec3 vC; out vec2 vQ;
void main() { vec2 xz = iPos.xz + aPos * 7.; vD = vec3(-aPos.x * 7., iPos.y, -aPos.y * 7.); vC = iColor; vQ = aPos; gl_Position = vec4((xz - uLmAt.xy) * uLmAt.z * 2., 0., 1.); }`;
const LM_FS = `#version 300 es
precision highp float; in vec3 vD; in vec3 vC; in vec2 vQ; uniform vec4 uLmAt; out vec4 o;
void main() { float r2 = dot(vD, vD), edge = 1. - smoothstep(.7, 1., max(abs(vQ.x), abs(vQ.y))); o = vec4(vC * vD.y * inversesqrt(r2) / (1. + r2 * 1.5) * edge / uLmAt.w, 1.); }`;
// A shaft of light out of an open hatch: a box of lit dust, marched through. iP = (axis, which way, strength, 0),
// iQ = (how wide and how high it starts, against its far end, in the order of the two axes across it)
const BEAM_VS = `#version 300 es
layout(location=0) in vec3 aPos; layout(location=3) in vec3 iPos; layout(location=4) in vec3 iScale; layout(location=5) in vec3 iColor; layout(location=6) in vec4 iP; layout(location=7) in vec4 iQ;
uniform mat4 uVP; out vec3 vW; flat out vec3 vC; flat out vec3 vS; flat out vec3 vColor; flat out vec4 vP; flat out vec4 vQ;
void main() { vec3 w = iPos + aPos * iScale; vW = w; vC = iPos; vS = iScale; vColor = iColor; vP = iP; vQ = iQ; gl_Position = uVP * vec4(w, 1.); }`;
const BEAM_FS = `#version 300 es
precision highp float; in vec3 vW; flat in vec3 vC; flat in vec3 vS; flat in vec3 vColor; flat in vec4 vP; flat in vec4 vQ;
uniform vec3 uEye; uniform float uTime; uniform int uSteps; out vec4 o;
void main() {
  vec3 rd = normalize(vW - uEye), inv = 1. / rd, a = (vC - .5 * vS - uEye) * inv, b = (vC + .5 * vS - uEye) * inv, lo = min(a, b), hi = max(a, b);
  float tn = max(max(max(lo.x, lo.y), lo.z), 0.), tf = min(min(hi.x, hi.y), hi.z);
  if (tf <= tn) discard;
  float dt = (tf - tn) / float(uSteps), acc = 0., jit = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233)) + uTime) * 43758.5453);
  for (int i = 0; i < uSteps; i++) {
    vec3 l = (uEye + rd * (tn + (float(i) + jit) * dt) - vC) / vS;
    float t = (vP.x < .5 ? l.x : vP.x < 1.5 ? l.y : l.z) * vP.y + .5;
    vec2 cr = vP.x < .5 ? l.yz : vP.x < 1.5 ? l.xz : l.xy, hw = mix(vQ.xy, vec2(1.), t) * .5;
    float m = max(abs(cr.x) / hw.x, abs(cr.y) / hw.y), u = 1. - clamp(t, 0., 1.);
    acc += smoothstep(1., .55, m) * u * sqrt(u) * pow(vQ.x * vQ.y / (4. * hw.x * hw.y), .55) * dt;
  }
  vec3 c = vColor * vP.z * acc * 1.8;
  o = vec4(c, dot(c, vec3(.33)) * .4);
}`;
// dust: points adrift in the shaft, seen only where a room's light falls on them
const MOTE_VS = `#version 300 es
layout(location=0) in vec4 aSeed; uniform mat4 uVP; uniform float uTime; uniform vec3 uBox; uniform vec3 uAt; uniform float uPx; ${LIGHTS} out vec3 vC;
void main() {
  float ph = aSeed.w * 6.2832;
  vec3 w = vec3((aSeed.x - .5) * uBox.x, fract(aSeed.y + uTime * .0035 * (.4 + aSeed.w)) * uBox.y, (aSeed.z - .5) * uBox.z) + vec3(uAt.x, 0., uAt.z);
  w.xz += .3 * vec2(sin(uTime * .11 + ph), cos(uTime * .09 + ph * 1.7));
  vec3 s = vec3(0.); for (int i = 0; i < uLn; i++) { vec3 d = uLp[i] - w; s += uLc[i] / (1. + dot(d, d) * 1.1); }
  vC = s * .34;
  gl_Position = uVP * vec4(w, 1.); gl_PointSize = clamp(uPx * (.5 + aSeed.w) / gl_Position.w, 1., 6.);
}`;
const MOTE_FS = `#version 300 es
precision mediump float; in vec3 vC; out vec4 o;
void main() { float a = smoothstep(.5, .12, length(gl_PointCoord - .5)); o = vec4(vC * a, dot(vC, vec3(.33)) * a * .5); }`;
const QUAD_VS = `#version 300 es
layout(location=0) in vec2 aPos; out vec2 vUV; void main() { vUV = aPos * .5 + .5; gl_Position = vec4(aPos, 0., 1.); }`;
const BRIGHT_FS = `#version 300 es
precision mediump float; in vec2 vUV; uniform sampler2D uTex; out vec4 o;
void main() { vec4 c = texture(uTex, vUV); o = vec4(c.rgb * min(c.a, 1.), 1.); }`;
const BLUR_FS = `#version 300 es
precision mediump float; in vec2 vUV; uniform sampler2D uTex; uniform vec2 uStep; out vec4 o;
void main() { vec3 c = texture(uTex, vUV).rgb * .227;
  c += (texture(uTex, vUV + uStep * 1.385).rgb + texture(uTex, vUV - uStep * 1.385).rgb) * .316;
  c += (texture(uTex, vUV + uStep * 3.231).rgb + texture(uTex, vUV - uStep * 3.231).rgb) * .0703; o = vec4(c, 1.); }`;
const FINAL_FS = `#version 300 es
precision highp float; in vec2 vUV; uniform sampler2D uScene; uniform sampler2D uB1; uniform sampler2D uB2; uniform sampler2D uB3; uniform float uTime; uniform vec3 uBg; uniform float uFlood; uniform vec3 uBloom; out vec4 o;
void main() {
  vec3 c = texture(uScene, vUV).rgb + texture(uB1, vUV).rgb * uBloom.x + texture(uB2, vUV).rgb * uBloom.y + texture(uB3, vUV).rgb * uBloom.z;
  c = 1. - exp(-c * (1.18 + uFlood * 2.6));
  vec2 q = vUV - .5; c = mix(c, uBg, smoothstep(.25, .95, dot(q, q) * 2.2) * .55 * (1. - uFlood));
  c += (fract(sin(dot(gl_FragCoord.xy + uTime * 60., vec2(12.9898, 78.233))) * 43758.5453) - .5) * .022;
  float a = smoothstep(0., .1, min(vUV.x, 1. - vUV.x)) * smoothstep(0., .1, min(vUV.y, 1. - vUV.y));      // the picture has no edge: it melts into the page
  o = vec4(c * a, a);
}`;

// still: nothing moves by itself (reduced motion).  spin: radians a millisecond, for a room shown on its own.
// solo: one room on show (a dossier's specimen): it is not drawn out when pointed at.
export function createScene(canvas, { onHot, onOpen, onTrack, still = false, spin = 0, solo = false } = {}) {
  const gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'high-performance' });
  if (!gl) return null;
  let main, floor, beam, mote, lmap, bright, blur, fin, cubeVAO, plateVAO, shellVAO, ghostVAO, beamVAO, moteVAO, quadVAO, lampVAO, instBuf, plateBuf, shellBuf, ghostBuf, beamBuf, lampBuf, wallTex, glyphTex, T = null, LMT = null;
  const S = {       // everything that is not a GL object survives a lost context
    frame: null, rooms: new Map(), glyphs: new Map(), glyphDirty: true,
    yaw: 0.66, pitch: 0.47, vyaw: 0, vpitch: 0, home: [0.66, 0.47], zoom: 1, drag: null, pinch: null, hot: null, to: null, show: null, spot: null, clocks: new Map(), rips: [],
    part: 0, partTo: 0, power: 1, powerTo: 1, bars: 0, barsTo: 0, flood: 0, close: 0, lean: [0, 0], leanTo: [0, 0], kick: 0, kickAt: 0, dist: 12, at: [0, 1, 0], w: 0, h: 0, dpr: 1,
    seen: true, dead: false, last: 0, t0: performance.now(), busyUntil: 0, raf: 0, skip: false, woke: false, track: null,
    ready: false, gen: 0, wakeAt: 0, rw: 0, rh: 0, partE: 0, drew: false, face: '',
  };
  // ---- the governor: how finely to draw, from how long the frames really take ----
  const pin = stored(PIN_KEY), G = { q: 0, t: 0, n: 0, sum: 0, worst: 0, calm: 0, need: 6, rose: 0, fixed: pin === 'full' || pin === 'low' };
  if (pin === 'low') G.q = TIERS.length - 1;
  else if (pin !== 'full' && !solo) { if (settled == null) settled = clamp(parseInt(stored(GL_KEY) || '0', 10) || 0, 0, TIERS.length - 1); G.q = settled; }
  const tier = () => TIERS[G.q];
  const scale = (q) => Math.min(1, Math.max(q.px, 0.75 / S.dpr));      // never coarser than three quarters of a CSS pixel: past that the numbers stop being numbers
  const setTier = (q) => { q = clamp(q, 0, TIERS.length - 1); if (q === G.q) return; G.q = q; if (!solo) { settled = q; try { localStorage.setItem(GL_KEY, String(q)); } catch { /* it lasts the visit */ } } };
  // called with the time between two frames that were both drawn
  function govern(dt) {
    if (G.fixed || dt > 250) return;
    G.n++; G.sum += dt; G.worst = Math.max(G.worst, dt); G.t += dt;
    if (G.n < 12 || G.t < 520) return;
    const mean = (G.sum - G.worst) / (G.n - 1);      // one hitch is somebody else's
    G.n = G.sum = G.worst = G.t = 0;
    if (mean > 22) {               // under about 45 frames a second: step down, two steps when it is far under
      if (G.rose > 0) G.need = Math.min(G.need * 2, 96);      // the step up that was just tried did not hold: wait longer before the next
      setTier(G.q + (mean > 44 ? 2 : 1)); G.calm = 0; G.rose = 0;
    } else if (mean < 18.6) {      // smooth: after enough of that, try one step up
      if (G.rose > 0) G.rose--;
      if (++G.calm >= G.need && G.q > 0) { setTier(G.q - 1); G.calm = 0; G.rose = 3; }
    } else G.calm = 0;
  }
  const busy = (ms = 500) => { S.busyUntil = Math.max(S.busyUntil, performance.now() + ms); };

  // ---- GL objects (made again if the context is lost and comes back) ----
  async function build() {
    const gen = ++S.gen, live = () => gen === S.gen && !S.dead && !gl.isContextLost();
    S.ready = false;
    await pause();                      // the page that asked for the scene is drawn first
    if (!live()) return;
    // every program is handed to the driver at once; it compiles them on its own time while the walls are drawn
    const P = { main: start(gl, VS, FS), floor: start(gl, FLOOR_VS, FLOOR_FS), beam: start(gl, BEAM_VS, BEAM_FS), mote: start(gl, MOTE_VS, MOTE_FS), lmap: start(gl, LM_VS, LM_FS), bright: start(gl, QUAD_VS, BRIGHT_FS), blur: start(gl, QUAD_VS, BLUR_FS), fin: start(gl, QUAD_VS, FINAL_FS) };
    const mesh = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, mesh); gl.bufferData(gl.ARRAY_BUFFER, cubeMesh(), gl.STATIC_DRAW);
    const vao = (buf) => { const v = gl.createVertexArray(); gl.bindVertexArray(v);
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 32, 0); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 32, 12); gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 32, 24);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      [[3, 3, 0], [4, 3, 12], [5, 3, 24], [6, 4, 36], [7, 4, 52]].forEach(([loc, n, off]) => { gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, n, gl.FLOAT, false, 68, off); gl.vertexAttribDivisor(loc, 1); });
      return v; };
    instBuf = gl.createBuffer(); plateBuf = gl.createBuffer(); shellBuf = gl.createBuffer(); ghostBuf = gl.createBuffer(); beamBuf = gl.createBuffer(); lampBuf = gl.createBuffer();
    cubeVAO = vao(instBuf); plateVAO = vao(plateBuf); shellVAO = vao(shellBuf); ghostVAO = vao(ghostBuf); beamVAO = vao(beamBuf);
    quadVAO = gl.createVertexArray(); gl.bindVertexArray(quadVAO);
    const q = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, q); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    // the lamps, for the floor's light map: the same square once a lamp
    lampVAO = gl.createVertexArray(); gl.bindVertexArray(lampVAO);
    gl.bindBuffer(gl.ARRAY_BUFFER, q); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, lampBuf);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 0); gl.vertexAttribDivisor(1, 1); gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 3, gl.FLOAT, false, 24, 12); gl.vertexAttribDivisor(2, 1);
    // the dust: where each mote starts and how it differs from the rest, the same every visit
    moteVAO = gl.createVertexArray(); gl.bindVertexArray(moteVAO);
    const seeds = new Float32Array(MOTES * 4); let sd = 20260;
    for (let i = 0; i < seeds.length; i++) { sd = (Math.imul(sd, 1103515245) + 12345) & 0x7fffffff; seeds[i] = sd / 0x7fffffff; }
    const m = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, m); gl.bufferData(gl.ARRAY_BUFFER, seeds, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    const aniso = gl.getExtension('EXT_texture_filter_anisotropic');
    const arrayTex = () => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (aniso) gl.texParameterf(gl.TEXTURE_2D_ARRAY, aniso.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(4, gl.getParameter(aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
      return t; };
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    wallTex = arrayTex(); gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 10, gl.RGBA8, WALL.size, WALL.size, WALL.layers);
    for (let v = 0; v < WALL.layers; v++) {      // a wall a turn (they are drawn once a visit and kept)
      const px = WALL.draw(v); gl.bindTexture(gl.TEXTURE_2D_ARRAY, wallTex);
      gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, v, WALL.size, WALL.size, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
      await pause(); if (!live()) return;
    }
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, wallTex); gl.generateMipmap(gl.TEXTURE_2D_ARRAY);
    glyphTex = arrayTex(); S.glyphDirty = true; S.glyphCap = 0;
    // the light map holds more than a byte a channel where the browser can draw into such a thing
    const float = !!(gl.getExtension('EXT_color_buffer_half_float') || gl.getExtension('EXT_color_buffer_float'));
    LMT = target(gl, LM, LM, float); LMT.k = float ? 1 : 4;
    T = null;
    for (let i = 0; i < 400 && !Object.values(P).every((x) => compiled(gl, x)); i++) { await new Promise((r) => setTimeout(r, 12)); if (!live()) return; }
    const made = {};
    for (const k of Object.keys(P)) { made[k] = finish(gl, P[k]); await pause(); if (!live()) return; }
    ({ main, floor, beam, mote, lmap, bright, blur, fin } = made);
    S.ready = true; S.wakeAt = 0; busy(); run();
  }
  const failed = (e) => { if (e) console.error(e); S.dead = true; canvas.dispatchEvent(new CustomEvent('scenefail')); };
  // the numbers: one layer a room, drawn in the interface's own stencil face once that has loaded
  function numbers() {
    S.glyphDirty = false;
    const labels = [...new Set([...S.rooms.values()].map((r) => r.label))];
    if (labels.length > S.glyphCap) { gl.deleteTexture(glyphTex); glyphTex = null; S.glyphCap = Math.max(32, labels.length + 8);
      glyphTex = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D_ARRAY, glyphTex);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 8, gl.R8, GLYPH.w, GLYPH.h, S.glyphCap); }
    gl.bindTexture(gl.TEXTURE_2D_ARRAY, glyphTex);
    S.glyphs.clear();
    labels.forEach((label, i) => { S.glyphs.set(label, i); gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, i, GLYPH.w, GLYPH.h, 1, gl.RED, gl.UNSIGNED_BYTE, glyph(label, S.face)); });
    gl.generateMipmap(gl.TEXTURE_2D_ARRAY);
  }
  function targets() {
    if (T) Object.values(T).forEach((x) => x.free?.());
    const q = tier(), w = S.rw = Math.max(2, Math.round(S.w * scale(q))), h = S.rh = Math.max(2, Math.round(S.h * scale(q))), half = (k) => [Math.max(2, w >> k), Math.max(2, h >> k)];
    T = { key: `${w}x${h}/${q.msaa}`, scene: msaaTarget(gl, w, h, q.msaa), flat: target(gl, w, h), a1: target(gl, ...half(1)), b1: target(gl, ...half(1)), a2: target(gl, ...half(2)), b2: target(gl, ...half(2)), a3: target(gl, ...half(3)), b3: target(gl, ...half(3)) };
  }

  // ---- where things are ----
  const P = () => PITCH + (PARTED - PITCH) * S.partE;
  const world = (c, s = 1) => { const f = S.frame, p = P(); return [(c[0] - (f.W - 1) / 2) * p, GAP + s / 2 + (f.H - 1 - c[1]) * p, (c[2] - (f.D - 1) / 2) * p]; };
  const eyeAt = (yaw, pitch, d, at = S.at) => [at[0] + d * Math.sin(yaw) * Math.cos(pitch), at[1] + d * Math.sin(pitch), at[2] + d * Math.cos(yaw) * Math.cos(pitch)];
  const proj = () => perspective(FOV, S.w / S.h, 0.4, 140);
  function fit() {         // stand back just far enough that everything stays in the picture at any turn
    const f = S.frame; if (!f || !S.w) return;
    const p = PITCH, hx = (f.W - 1) / 2, hz = (f.D - 1) / 2;
    const pts = [[-0.5, -0.5], [f.W - 0.5, -0.5], [-0.5, f.D - 0.5], [f.W - 0.5, f.D - 0.5], ...f.docks.map((d) => [d[0] + (d[0] >= f.W ? 0.5 : 0), d[2] + (d[2] >= f.D ? 0.5 : 0)]), ...(f.entrance ? [[f.entrance[0] + 0.3, f.entrance[2] + 0.3]] : []), ...(f.annexCols ? [[-1.82 - (f.annexCols - 1), -0.5], [-1.82 - (f.annexCols - 1), f.D - 0.5]] : [])];
    let x0 = 1e9, x1 = -1e9, z0 = 1e9, z1 = -1e9;
    for (const [x, z] of pts) { x0 = Math.min(x0, (x - hx) * p); x1 = Math.max(x1, (x - hx) * p); z0 = Math.min(z0, (z - hz) * p); z1 = Math.max(z1, (z - hz) * p); }
    const top = GAP + 1 + (f.H - 1) * p + 0.14, pm = proj();
    S.at = [(x0 + x1) / 2, top * 0.46, (z0 + z1) / 2]; S.box = [x1 - x0, top, z1 - z0];
    const corners = []; for (const x of [x0, x1]) for (const y of [0, top]) for (const z of [z0, z1]) corners.push([x, y, z]);
    const fits = (d) => { for (let k = 0; k < 12; k++) { const vp = mul(pm, lookAt(eyeAt(S.home[0] + (k * Math.PI) / 6, S.home[1], d), S.at).m);
      for (const c of corners) { const w = vp[3] * c[0] + vp[7] * c[1] + vp[11] * c[2] + vp[15]; if (w <= 0 || Math.abs((vp[0] * c[0] + vp[4] * c[1] + vp[8] * c[2] + vp[12]) / w) > 0.95 || Math.abs((vp[1] * c[0] + vp[5] * c[1] + vp[9] * c[2] + vp[13]) / w) > 0.93) return false; } } return true; };
    let lo = 2, hi = 90; for (let i = 0; i < 16; i++) { const mid = (lo + hi) / 2; if (fits(mid)) hi = mid; else lo = mid; }
    S.fitDist = hi;
    if (!S.distSet) { S.dist = S.fitDist * S.zoom * (still || solo || S.came ? 1 : 1.16); S.distSet = S.came = true; }      // it opens a little way off and comes in
  }
  // where the eye is: its own turn and distance, or, while a room is presented, the way to that room's hatch
  function view(t) {
    const sh = S.show;
    if (sh && !sh.plain) { const u = clamp((t - sh.t0) / sh.a, 0, 1), k = u * (0.55 + 0.45 * u), A = sh.from, B = sh.end, mix = (a, b) => a + (b - a) * k;      // it sets off at once and is still gathering speed when the door shuts on it
      return { yaw: mix(A.yaw, B.yaw), pitch: mix(A.pitch, B.pitch), dist: mix(A.dist, B.dist), at: [0, 1, 2].map((i) => mix(A.at[i], B.at[i])) }; }
    const sway = still ? 0 : 0.06 * Math.sin((t - S.t0) / 1000 * 0.21);
    return { yaw: S.yaw + sway - S.lean[0] * 0.05, pitch: clamp(S.pitch + S.lean[1] * 0.022, 0.08, 1.14), dist: S.dist * (1 + 0.42 * S.partE), at: S.at };      // and it leans a little towards the pointer
  }
  function camera(t, c = view(t)) {
    const eye = eyeAt(c.yaw, c.pitch, c.dist, c.at), jolt = still ? 0 : -0.014 * S.kick * S.dist / 9;      // a row of rooms locking home is felt: one drop, and it is over
    eye[1] += jolt;
    const v = lookAt(eye, [c.at[0], c.at[1] + jolt, c.at[2]]);
    return { eye, v, vp: mul(proj(), v.m) };
  }
  const onScreen = (vp, p) => { const w = vp[3] * p[0] + vp[7] * p[1] + vp[11] * p[2] + vp[15]; return [((vp[0] * p[0] + vp[4] * p[1] + vp[8] * p[2] + vp[12]) / w * 0.5 + 0.5) * S.w / S.dpr, (0.5 - (vp[1] * p[0] + vp[5] * p[1] + vp[9] * p[2] + vp[13]) / w * 0.5) * S.h / S.dpr, w]; };      // in CSS pixels from the canvas's corner

  // ---- a room drawn out of the lattice ----
  // how far a room can travel along an axis before it meets another room
  function clear(r, dir) {
    const c = world(r.at, r.scale), ax = dir[0] ? 0 : dir[1] ? 1 : 2, sg = dir[ax]; let free = 9;
    for (const o of S.rooms.values()) {
      if (o === r) continue;
      const q = world(o.at, o.scale), reach = (r.scale + o.scale) / 2; let across = true;
      for (let i = 0; i < 3; i++) if (i !== ax && Math.abs(q[i] + o.off[i] - c[i]) >= reach + 0.03) across = false;
      const ahead = (q[ax] - c[ax]) * sg;
      if (across && ahead > 0) free = Math.min(free, ahead - reach);
    }
    return free;
  }
  // which way a room comes out: the clear side that faces the eye most (the one it has, while that still does)
  function wayOut(r, eye, need, prefer) {
    const c = world(r.at, r.scale), to = norm([eye[0] - c[0], eye[1] - c[1], eye[2] - c[2]]), facing = (d) => d[0] * to[0] + d[1] * to[1] + d[2] * to[2];
    if (prefer && facing(prefer) > 0.12 && clear(r, prefer) >= need) return prefer;
    let best = null, score = 0.2;
    for (const d of AXES) { const f = facing(d) * (d[1] ? 0.8 : 1); if (f > score && clear(r, d) >= need) { best = d; score = f; } }
    return best;
  }
  function aim(t) {
    for (const r of S.rooms.values()) { r.offTo[0] = r.offTo[1] = r.offTo[2] = 0; }
    const sh = S.show, id = sh ? sh.id : S.hot, r = id != null ? S.rooms.get(id) : null;
    if (!r || solo) return;
    if (sh) { for (let i = 0; i < 3; i++) r.offTo[i] = sh.dir[i] * sh.out; }
    else if (!r.tw && S.cam && (S.hotHow !== 'mouse' || t - S.hotAt >= DWELL)) {      // a pointer passing over it only lights its trim: it rides out for one that stops
      r.way = wayOut(r, S.cam.eye, PULL * r.scale + 0.12, r.way);
      if (r.way) for (let i = 0; i < 3; i++) r.offTo[i] = r.way[i] * PULL * r.scale;
      else if (clear(r, AXES[4]) > 0.12) r.offTo[1] = 0.07;      // boxed in on every side it shows: it lifts off its seat instead
    }
    if (r.tw || (!sh && !r.offTo[0] && !r.offTo[1] && !r.offTo[2])) return;
    const c = world(r.at, r.scale), near = P() * 1.05;      // its neighbours give way
    for (const o of S.rooms.values()) {
      if (o === r || o.tw) continue;
      const q = world(o.at, o.scale), d = [q[0] - c[0], q[1] - c[1], q[2] - c[2]], len = Math.hypot(d[0], d[1], d[2]);
      if (len < near && len > 0.1 && (d[1] >= 0 || q[1] - o.scale / 2 > GAP + 0.06)) for (let i = 0; i < 3; i++) o.offTo[i] = (d[i] / len) * RECOIL;
    }
  }

  // ---- the frame's steel: rails under the bottom layer, a cage round the lattice, the bays ----
  function steelwork(push, plate, time, far) {
    const f = S.frame, p = P(), hx = ((f.W - 1) / 2) * p, hz = ((f.D - 1) / 2) * p, out = 0.5 + 0.11, top = GAP + 1 + (f.H - 1) * p + 0.1;
    const beamTo = (x0, y0, z0, x1, y1, z1, th, glow = 0, col = STEEL) => push([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2], [Math.abs(x1 - x0) + th, Math.abs(y1 - y0) + th, Math.abs(z1 - z0) + th], col, [glow, 0, 0, 0], [0, 1, 0, 0]);
    for (let z = 0; z < f.D; z++) for (const o of [-0.3, 0.3]) beamTo(-hx - 0.72, GAP / 2, (z - (f.D - 1) / 2) * p + o, hx + 0.72, GAP / 2, (z - (f.D - 1) / 2) * p + o, 0.045);
    for (let x = 0; x < f.W; x++) for (const o of [-0.3, 0.3]) beamTo((x - (f.W - 1) / 2) * p + o, GAP / 2 - 0.02, -hz - 0.72, (x - (f.W - 1) / 2) * p + o, GAP / 2 - 0.02, hz + 0.72, 0.045);
    // the rails do not end at the lattice: they run off into the dark, to wherever rooms come from
    const run = far ? 30 : 9;
    if (!solo) for (const s of [-1, 1]) {
      for (let z = 0; z < f.D; z++) for (const o of [-0.3, 0.3]) beamTo(s * (hx + 0.72), GAP / 2 - 0.01, (z - (f.D - 1) / 2) * p + o, s * (hx + run), GAP / 2 - 0.01, (z - (f.D - 1) / 2) * p + o, 0.03, 0, FAR);
      for (let x = 0; x < f.W; x++) for (const o of [-0.3, 0.3]) beamTo((x - (f.W - 1) / 2) * p + o, GAP / 2 - 0.03, s * (hz + 0.72), (x - (f.W - 1) / 2) * p + o, GAP / 2 - 0.03, s * (hz + run), 0.03, 0, FAR);
    }
    // The machine beyond. The lattice is one cell of something that goes on: its posts run up out of the picture
    // as a shaft, tied at every storey; pylons of the same shaft stand off in the dark along the rails; and empty
    // carriages (a room's frame and nothing in it: no number, no light of its own but a marker) travel the long
    // rails behind the structure, at one speed, and stop dead. None of it says anything: it is where the rooms
    // come from.
    if (!solo && far) {
      const up = top + 17, storey = Math.max(2.4, top);
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) beamTo(sx * (hx + out), top, sz * (hz + out), sx * (hx + out), up, sz * (hz + out), 0.045, 0, SHAFT);
      for (let y = top + storey; y < up; y += storey) for (const s of [-1, 1]) { beamTo(-hx - out, y, s * (hz + out), hx + out, y, s * (hz + out), 0.035, 0, SHAFT); beamTo(s * (hx + out), y, -hz - out, s * (hx + out), y, hz + out, 0.035, 0, SHAFT); }
      for (const d of [7, 15, 24]) for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
        const x = sx * (hx + d), z = sz * (hz + d * 0.8 + 1);
        beamTo(x, 0, z, x, up, z, 0.07, 0, FAR);
        for (let y = storey; y < up; y += storey * 2) { beamTo(x - 0.5, y, z, x + 0.5, y, z, 0.05, 0, FAR); beamTo(x, y, z - 0.5, x, y, z + 0.5, 0.05, 0, FAR); }
      }
      const lanes = f.W + f.D;
      for (let k = 0; k < 4; k++) {
        const lane = (k * 5 + 1) % lanes, alongX = lane < f.D, across = ((alongX ? lane - (f.D - 1) / 2 : lane - f.D - (f.W - 1) / 2)) * p, edge = alongX ? hx : hz;
        // out in the dark, in to a halt short of the cage, a wait, and back: the same every time
        const near = edge + 2.6 + (k % 2) * 1.3, away = edge + 27, trip = (away - near) / 0.62, cycle = 2 * trip + 23, u = (time + k * 17.3) % cycle;
        const d = u < trip ? away - (away - near) * (u / trip) : u < trip + 9 ? near : u < 2 * trip + 9 ? near + (away - near) * ((u - trip - 9) / trip) : away;
        const cx = alongX ? -d : across, cz = alongX ? across : -d, y0 = GAP, y1 = GAP + 0.9, h = 0.45;
        for (const a of [-1, 1]) for (const b of [-1, 1]) { beamTo(cx + a * h, y0, cz + b * h, cx + a * h, y1, cz + b * h, 0.05, 0, CARR); beamTo(cx - h, a > 0 ? y1 : y0, cz + b * h, cx + h, a > 0 ? y1 : y0, cz + b * h, 0.05, 0, CARR); beamTo(cx + b * h, a > 0 ? y1 : y0, cz - h, cx + b * h, a > 0 ? y1 : y0, cz + h, 0.05, 0, CARR); }
        push([cx, y1 + 0.05, cz], [0.07, 0.07, 0.07], [1, 0.62, 0.1], [u < trip || (u > trip + 9 && u < 2 * trip + 9) ? 0.7 : 0.25, 0, 0, 0], [0, 1, 0, 0]);      // its marker: bright while it travels
      }
    }
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) beamTo(sx * (hx + out), 0, sz * (hz + out), sx * (hx + out), top, sz * (hz + out), 0.045, 0, CAGE);
    for (const s of [-1, 1]) { beamTo(-hx - out, top, s * (hz + out), hx + out, top, s * (hz + out), 0.045, 0, CAGE); beamTo(s * (hx + out), top, -hz - out, s * (hx + out), top, hz + out, 0.045, 0, CAGE); }
    // held: bars run in from the cage's posts across every layer, and a lamp shows at each corner
    if (S.bars > 0.001) {
      const lit = still || Math.floor(time / 0.8) % 2 === 0 ? 1 : 0.18;
      for (let k = 0; k < f.H; k++) { const y = GAP + 0.5 + k * p;
        for (const s of [-1, 1]) for (const e of [-1, 1]) {
          beamTo(e * (hx + out), y, s * (hz + out), e * (hx + out) * (1 - S.bars), y, s * (hz + out), 0.05, 0.16, BAR);
          beamTo(s * (hx + out), y, e * (hz + out), s * (hx + out), y, e * (hz + out) * (1 - S.bars), 0.05, 0.16, BAR); } }
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) push([sx * (hx + out), top + 0.07, sz * (hz + out)], [0.1, 0.1, 0.1], [1, 0.62, 0.1], [0.9 * lit * S.bars, 0, 0, 0], [0, 1, 0, 0]);
    }
    f.docks.forEach((d) => {
      const w = world(d);
      if (d[2] >= f.D) for (const o of [-0.3, 0.3]) beamTo(w[0] + o, GAP / 2, hz + 0.7, w[0] + o, GAP / 2, w[2] + 0.62, 0.05, 0.1, AMBER);
      else for (const o of [-0.3, 0.3]) beamTo(hx + 0.7, GAP / 2, w[2] + o, w[0] + 0.62, GAP / 2, w[2] + o, 0.05, 0.1, AMBER);
      let spent = -1;      // the clock of the room that stands in this bay
      for (const [id, c] of S.clocks) { const r = S.rooms.get(id); if (r && !r.tw && Math.abs(r.at[0] - d[0]) + Math.abs(r.at[1] - d[1]) + Math.abs(r.at[2] - d[2]) < 0.01) spent = c.now; }
      plate([w[0], 0.012, w[2]], [1.12, 0.012, 1.12], 3);
      if (spent >= 0) plate([w[0], 0.014, w[2]], [1.6, 0.012, 1.6], 3, spent, 1);
    });
    for (let x = 0; x < f.W; x++) for (let z = 0; z < f.D; z++) plate([(x - (f.W - 1) / 2) * p, 0.01, (z - (f.D - 1) / 2) * p], [1.08, 0.01, 1.08], 2);
    if (f.entrance) { const w = world(f.entrance, 0.6); plate([w[0], 0.012, w[2]], [0.86, 0.012, 0.86], 4); beamTo(hx + 0.62, GAP / 2, w[2], w[0] - 0.4, GAP / 2, w[2], 0.06); }
    for (let c = 0; c < (f.annexCols || 0); c++) {      // the annex stands on its own deck, held to the structure by two girders
      const x = (-1.32 - c - (f.W - 1) / 2) * p;
      beamTo(x, 0.02, -hz - 0.62, x, 0.02, hz + 0.62, 0.02, 0, [0.2, 0.23, 0.25]); push([x, 0.02, 0], [1.2, 0.03, 2 * hz + 1.24], [0.13, 0.15, 0.17], [0, 0, 0, 0], [0, 1, 0, 0]);
      for (const s of [-1, 1]) beamTo(x, GAP + 0.5, s * hz, -hx - 0.5, GAP + 0.5, s * hz, 0.09);
    }
    // a room on show alone stands in a ring of studs, one for each of its traps (the lethal ones larger and red);
    // the one that is pointed at in the list beside it burns
    if (solo && S.studs) { const n = S.studs.length, side = 0.84;
      for (let i = 0; i < n; i++) { const u = ((i + 0.5) / n) * 4, e = Math.floor(u), v = (u - e) * 2 - 1, x = e === 0 ? v : e === 1 ? 1 : e === 2 ? -v : -1, z = e === 0 ? 1 : e === 1 ? -v : e === 2 ? -1 : v;
        const lethal = S.studs[i].lethal, on = S.flare === i, sz = (lethal ? 0.11 : 0.075) * (on ? 1.5 : 1);
        v3[0] = sz; v3[1] = 0.05; v3[2] = sz; p4[0] = on ? 2.4 : lethal ? 0.5 : 0.22; p4[1] = p4[2] = p4[3] = 0; q4[0] = 0; q4[1] = 1; q4[2] = q4[3] = 0;
        w3[0] = x * side; w3[1] = 0.03; w3[2] = z * side; push(w3, v3, lethal ? RED : on ? WHITE : PALE, p4, q4); } }
    // a room drawn out rides the rails it came out on
    for (const r of S.rooms.values()) {
      const ax = Math.abs(r.off[0]) > 0.1 ? 0 : Math.abs(r.off[1]) > 0.1 ? 1 : Math.abs(r.off[2]) > 0.1 ? 2 : -1;
      if (ax < 0 || !r.w) continue;
      const h = r.scale / 2, a = r.w.slice(), b = r.w.slice(); b[ax] -= r.off[ax]; a[ax] -= Math.sign(r.off[ax]) * h;
      const rails = ax === 1 ? [[0.3, 0, h + 0.05], [-0.3, 0, h + 0.05], [0.3, 0, -h - 0.05], [-0.3, 0, -h - 0.05]] : ax === 0 ? [[0, -h - 0.05, 0.3], [0, -h - 0.05, -0.3]] : [[0.3, -h - 0.05, 0], [-0.3, -h - 0.05, 0]];
      for (const o of rails) beamTo(a[0] + o[0] * r.scale, a[1] + o[1], a[2] + o[2] * (ax === 1 ? 1 : r.scale), b[0] + o[0] * r.scale, b[1] + o[1], b[2] + o[2] * (ax === 1 ? 1 : r.scale), 0.04, 0.05);
    }
  }
  // the shafts of light out of a room's open hatches
  function shafts(r, w, strength, push) {
    const s = r.scale, half = DOOR.half * s, len = 2.1 * s * Math.min(1, r.open * 1.4), wide = 1.7;
    for (const d of AXES) {
      const ax = d[0] ? 0 : d[1] ? 1 : 2, u = ax === 0 ? 2 : 0, v = ax === 1 ? 2 : 1;      // the leaves part along u
      const pos = w.slice(), size = [0, 0, 0]; pos[ax] += d[ax] * (s / 2 + len / 2);
      const a0 = half * r.open, b0 = half, a1 = a0 + half * wide * 0.55, b1 = b0 * wide * 0.8;
      size[ax] = len; size[u] = 2 * a1; size[v] = 2 * b1;
      // across the beam the shader reads the two other axes in the order they come: say which of them is u
      const first = ax === 0 ? 1 : 0, ra = a0 / a1, rb = b0 / b1;
      push(pos, size, [1, 0.88, 0.66], [ax, d[ax], strength, 0], first === u ? [ra, rb, 0, 0] : [rb, ra, 0, 0]);
    }
  }

  // ---- one frame ----
  const batch = (n) => ({ data: new Float32Array(17 * n), n: 0 });
  const inst = batch(256), plates = batch(96), beams = batch(16), near = batch(8), ghost = new Float32Array(17), lit = [], v3 = [0, 0, 0], w3 = [0, 0, 0], RED = [1, 0.22, 0.14], WHITE = [1, 0.95, 0.85], PALE = [0.55, 0.7, 0.76], p4 = [0, 0, 0, 0], q4 = [0, 0, 0, 0], NONE3 = [0, 0, 0];
  const BLOOM = [null, [1.15, 0, 0], [0.62, 0.95, 0], [0.5, 0.62, 0.75]];
  const put = (b) => (pos, scale, color, p, q) => { if ((b.n + 1) * 17 > b.data.length) { const d = new Float32Array(b.data.length * 2); d.set(b.data); b.data = d; }
    const d = b.data, o = b.n++ * 17;
    d[o] = pos[0]; d[o + 1] = pos[1]; d[o + 2] = pos[2]; d[o + 3] = scale[0]; d[o + 4] = scale[1]; d[o + 5] = scale[2]; d[o + 6] = color[0]; d[o + 7] = color[1]; d[o + 8] = color[2];
    d[o + 9] = p[0]; d[o + 10] = p[1]; d[o + 11] = p[2]; d[o + 12] = p[3]; d[o + 13] = q[0]; d[o + 14] = q[1]; d[o + 15] = q[2]; d[o + 16] = q[3]; };
  const pushInst = put(inst), pushPlate = put(plates), pushBeam = put(beams), pushNear = put(near);
  const pushFloor = (pos, scale, kind, spent = 0, band = 0) => { p4[0] = spent; p4[1] = band; p4[2] = p4[3] = 0; q4[0] = 0; q4[1] = kind; q4[2] = q4[3] = 0; pushPlate(pos, scale, NONE3, p4, q4); };
  const lamps = { pos: new Float32Array(LAMPS * 3), col: new Float32Array(LAMPS * 3), n: 0, all: new Float32Array(6 * 64), m: 0 }, rips = new Float32Array(16), shellRow = new Float32Array(17), lmAt = new Float32Array(4);
  function step(t, dt) {
    const k = 1 - Math.exp(-dt / 140);
    S.part = toward(S.part, S.partTo, still ? 1 : dt / 620); S.partE = slide(S.part);      // parted and closed up at constant purpose, to a dead stop
    S.power += (S.powerTo - S.power) * (1 - Math.exp(-dt / 400)); S.kick *= Math.exp(-dt / 150);
    S.bars = toward(S.bars, S.barsTo, dt / 460);
    if (!S.drag && !S.pinch && !S.show) {
      S.yaw += (S.vyaw + (S.to ? 0 : spin)) * dt; S.pitch = clamp(S.pitch + S.vpitch * dt, 0.1, 1.12);
      const drag = Math.exp(-dt / 380); S.vyaw *= drag; S.vpitch *= drag;
      if (Math.abs(S.vyaw) < 1e-6) S.vyaw = 0; if (Math.abs(S.vpitch) < 1e-6) S.vpitch = 0;
    }
    if (S.to && !S.drag) { const e = 1 - Math.exp(-dt / 170); S.yaw += (S.to[0] - S.yaw) * e; S.pitch += (S.to[1] - S.pitch) * e; if (Math.abs(S.to[0] - S.yaw) + Math.abs(S.to[1] - S.pitch) < 0.002) { S.yaw = S.to[0]; S.pitch = S.to[1]; S.to = null; } }
    if (S.fitDist) { const want = S.fitDist * S.zoom; S.dist += (want - S.dist) * (1 - Math.exp(-dt / 200)); if (Math.abs(want - S.dist) < 0.002) S.dist = want; }
    for (let i = 0; i < 2; i++) { S.lean[i] += (S.leanTo[i] - S.lean[i]) * (1 - Math.exp(-dt / 180)); if (Math.abs(S.leanTo[i] - S.lean[i]) < 0.002) S.lean[i] = S.leanTo[i]; }
    const sh = S.show;
    S.flood = sh && !sh.plain && sh.light ? Math.pow(clamp((t - sh.t0 - sh.a * 0.45) / (sh.a * 0.55), 0, 1), 2) : 0;
    S.close = toward(S.close, sh && !sh.plain ? 1 : 0, dt / 400);
    aim(t);
    for (const [, c] of S.clocks) c.now += (c.to - c.now) * (1 - Math.exp(-dt / 500));
    const lit = sh ? sh.id : S.hot;
    for (const r of S.rooms.values()) {
      if (r.tw) { const u = (t - r.tw.t0) / r.tw.ms; if (u >= 1) { r.at = r.tw.to; r.tw = null; } else { const e = slide(u); r.at = [0, 1, 2].map((i) => r.tw.from[i] + (r.tw.to[i] - r.tw.from[i]) * e); } }
      const L = LOOKS[r.state] || LOOKS.off, mine = lit === r.id;
      for (let i = 0; i < 3; i++) { r.color[i] += (L[0][i] - r.color[i]) * k; r.off[i] = toward(r.off[i], r.offTo[i], still ? 9 : dt * (sh ? 0.0075 : 0.0034)); }      // with motion reduced it is simply there
      r.light += (L[1] - r.light) * k;
      const open = sh && mine ? (sh.light && t - sh.t0 > sh.a * 0.3 ? 1 : 0.3) : Math.max(L[2], mine && !solo ? 0.2 : 0, solo && S.pressed ? 1 : 0);      // pointed at, its hatches crack; presented, they open
      r.open = toward(r.open, open, still ? 1 : dt / (sh && mine ? 200 : open > r.open ? 300 : 520));      // leaves are driven, not sprung: one speed, and they stop
      r.hotTo = mine ? 1 : 0; r.dimTo = !S.spot || S.spot.has(r.id) || mine ? 1 : 0.1;
      r.hot = toward(r.hot, r.hotTo, still ? 1 : dt / 110); r.dim = toward(r.dim, r.dimTo, still ? 1 : dt / 220);
      r.flash *= Math.exp(-dt / 260); r.moving += ((r.tw ? 1 : 0) - r.moving) * k;
    }
  }
  function draw(t) {
    if (S.glyphDirty) numbers();
    const Q = tier();
    if (!T || T.key !== `${Math.max(2, Math.round(S.w * scale(Q)))}x${Math.max(2, Math.round(S.h * scale(Q)))}/${Q.msaa}`) targets();
    if (!S.wakeAt) S.wakeAt = t;
    const cam = camera(t), time = (t - S.t0) / 1000, RW = S.rw, RH = S.rh;
    inst.n = plates.n = beams.n = near.n = 0;
    const shown = S.show ? S.show.id : S.hot; let ghosted = false; lit.length = 0; lamps.m = 0;
    for (const r of S.rooms.values()) {
      const w = world(r.at, r.scale), flick = r.state === 'live' ? 1 + 0.05 * Math.sin(time * 9.1 + r.seed) + 0.04 * Math.sin(time * 23.7) : r.state === 'fail' ? 0.94 + 0.06 * Math.sin(time * 1.7 + r.seed) : r.state === 'next' ? 0.8 + 0.2 * Math.sin(time * 2.1) : 1;
      for (let i = 0; i < 3; i++) w[i] += r.off[i];
      r.w = w;
      const struck = r.wake >= 0 ? strike(t - S.wakeAt - r.wake) : 1, light = r.light * (still ? 1 : flick) * r.dim * struck;
      v3[0] = v3[1] = v3[2] = r.scale; p4[0] = light; p4[1] = r.hot; p4[2] = r.open; p4[3] = r.variant; q4[0] = S.glyphs.get(r.label) ?? 0; q4[1] = 0; q4[2] = r.flash; q4[3] = r.moving * 0.6;
      pushInst(w, v3, r.color, p4, q4);
      if (r.id === shown && !solo && !S.show && !r.way) { ghost.set(inst.data.subarray((inst.n - 1) * 17, inst.n * 17)); ghosted = true; }      // boxed in: it shows through whatever hides it
      const burn = light * S.power;
      if (burn > 0.14) {
        r.rank = Math.round(r.light * r.dim * 4) + (r.open > 0.3 ? 9 : 0); r.burn = burn; lit.push(r);      // ranked by its steady light, so a flicker never changes which rooms light the steel
        if ((lamps.m + 1) * 6 > lamps.all.length) { const d = new Float32Array(lamps.all.length * 2); d.set(lamps.all); lamps.all = d; }
        const o = lamps.m++ * 6, a = lamps.all; a[o] = w[0]; a[o + 1] = w[1]; a[o + 2] = w[2]; a[o + 3] = r.color[0] * burn; a[o + 4] = r.color[1] * burn; a[o + 5] = r.color[2] * burn;      // every lit room lights the floor
      }
      if (r.open > 0.3 && burn > 0.2) {      // shafts of light out of its open hatches (the ones the eye stands in are drawn last, from inside)
        const before = beams.n; shafts(r, w, Math.min(1.6, burn) * r.open, pushBeam);
        for (let i = beams.n - 1; i >= before; i--) { const o = i * 17, d = beams.data; let inside = true; for (let a = 0; a < 3; a++) if (Math.abs(cam.eye[a] - d[o + a]) > d[o + 3 + a] / 2 + 0.45) inside = false;
          if (inside) { pushNear(d.subarray(o, o + 3), d.subarray(o + 3, o + 6), d.subarray(o + 6, o + 9), d.subarray(o + 9, o + 13), d.subarray(o + 13, o + 17)); d.copyWithin(o, (beams.n - 1) * 17, beams.n * 17); beams.n--; } }
      }
    }
    if (lit.length > LAMPS) lit.sort((a, b) => b.rank - a.rank);
    lamps.n = Math.min(LAMPS, lit.length);
    for (let i = 0; i < lamps.n; i++) { const r = lit[i]; lamps.pos.set(r.w, i * 3); for (let j = 0; j < 3; j++) lamps.col[i * 3 + j] = r.color[j] * r.burn; }
    const light = (prog) => { gl.uniform1i(prog.u.uLn, lamps.n); gl.uniform3fv(prog.u.uLp, lamps.pos); gl.uniform3fv(prog.u.uLc, lamps.col); };
    steelwork(pushInst, pushFloor, time, Q.far);
    // the floor's light map: every lamp once, added up, in a picture of the floor from above
    const reach = (S.box ? Math.max(S.box[0], S.box[2]) / 2 : 2) * (P() / PITCH) + 5.5;
    lmAt[0] = S.at[0]; lmAt[1] = S.at[2]; lmAt[2] = 1 / (2 * reach); lmAt[3] = LMT.k;
    gl.bindFramebuffer(gl.FRAMEBUFFER, LMT.fbo); gl.viewport(0, 0, LM, LM); gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    if (lamps.m) { gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); gl.useProgram(lmap.p); gl.uniform4fv(lmap.u.uLmAt, lmAt);
      gl.bindBuffer(gl.ARRAY_BUFFER, lampBuf); gl.bufferData(gl.ARRAY_BUFFER, lamps.all.subarray(0, lamps.m * 6), gl.DYNAMIC_DRAW); gl.bindVertexArray(lampVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 6, lamps.m); gl.disable(gl.BLEND); }
    const lightmap = (prog) => { gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, LMT.tex); gl.uniform1i(prog.u.uLm, 2); gl.uniform4fv(prog.u.uLmAt, lmAt); };
    gl.bindBuffer(gl.ARRAY_BUFFER, instBuf); gl.bufferData(gl.ARRAY_BUFFER, inst.data.subarray(0, inst.n * 17), gl.DYNAMIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, plateBuf); gl.bufferData(gl.ARRAY_BUFFER, plates.data.subarray(0, plates.n * 17), gl.DYNAMIC_DRAW);

    gl.bindFramebuffer(gl.FRAMEBUFFER, T.scene.fbo); gl.viewport(0, 0, RW, RH);
    gl.clearColor(BG[0], BG[1], BG[2], 0); gl.clearDepth(1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LESS); gl.depthMask(true); gl.enable(gl.CULL_FACE); gl.disable(gl.BLEND);
    gl.useProgram(main.p); light(main); lightmap(main);
    gl.uniformMatrix4fv(main.u.uVP, false, cam.vp); gl.uniform3fv(main.u.uEye, cam.eye); gl.uniform3fv(main.u.uBg, BG); gl.uniform1f(main.u.uGhost, 0);
    gl.uniform2f(main.u.uFog, S.dist * 0.72, S.dist * 1.9); gl.uniform1f(main.u.uPower, S.power); gl.uniform1f(main.u.uDoor, DOOR.half); gl.uniform1f(main.u.uTop, GAP + 1.6 + (S.frame.H - 1) * P()); gl.uniform1f(main.u.uTime, still ? 0 : time);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D_ARRAY, wallTex); gl.uniform1i(main.u.uWall, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D_ARRAY, glyphTex); gl.uniform1i(main.u.uGlyph, 1);
    // the reflection: the same rooms, upside down under the floor
    if (Q.mirror) { gl.uniform1f(main.u.uMirror, 1); gl.cullFace(gl.FRONT); gl.bindVertexArray(cubeVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, inst.n); }
    // the floor over it: black plate that lets a little of the reflection through near the structure
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(floor.p); lightmap(floor); gl.uniformMatrix4fv(floor.u.uVP, false, cam.vp); gl.uniform3fv(floor.u.uBg, BG); gl.uniform1f(floor.u.uPitch, P()); gl.uniform2f(floor.u.uHalf, (S.frame.W - 1) / 2, (S.frame.D - 1) / 2);
    S.rips = S.rips.filter((r) => t - r.t < 1500);
    for (let i = 0; i < 4; i++) { const r = S.rips[i], o = i * 4; rips[o] = r ? r.x : 0; rips[o + 1] = r ? r.z : 0; rips[o + 2] = r ? (t - r.t) / 1000 : -1; rips[o + 3] = r ? (r.fail ? -1 : 1) : 0; }
    gl.uniform4fv(floor.u.uRip, rips);
    gl.bindVertexArray(quadVAO); gl.drawArrays(gl.TRIANGLES, 0, 6);
    // the bays painted on the floor, then the structure
    gl.clear(gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK);
    gl.useProgram(main.p); gl.uniform1f(main.u.uMirror, 0);
    const shell = Math.max(16, S.dist * (1 + 0.42 * S.partE) * 1.25);
    shellRow[0] = S.at[0]; shellRow[1] = shell / 2 - 0.1; shellRow[2] = S.at[2]; shellRow[3] = shell * 2; shellRow[4] = shell; shellRow[5] = shell * 2; shellRow[14] = 5;
    gl.cullFace(gl.FRONT); gl.bindBuffer(gl.ARRAY_BUFFER, shellBuf); gl.bufferData(gl.ARRAY_BUFFER, shellRow, gl.DYNAMIC_DRAW);
    gl.bindVertexArray(shellVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, 1); gl.cullFace(gl.BACK);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE); gl.depthMask(false);
    gl.bindVertexArray(plateVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, plates.n);
    gl.depthMask(true); gl.disable(gl.BLEND);
    gl.bindVertexArray(cubeVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, inst.n);
    // what light does in the dark, added on top: the outline of a room pointed at where other rooms hide it, the
    // shafts out of open hatches, the dust
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); gl.depthMask(false);
    if (ghosted) { gl.depthFunc(gl.GREATER); gl.uniform1f(main.u.uGhost, 1); gl.bindBuffer(gl.ARRAY_BUFFER, ghostBuf); gl.bufferData(gl.ARRAY_BUFFER, ghost, gl.DYNAMIC_DRAW); gl.bindVertexArray(ghostVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, 1); gl.depthFunc(gl.LESS); }
    if (beams.n || near.n) {
      gl.useProgram(beam.p); gl.uniformMatrix4fv(beam.u.uVP, false, cam.vp); gl.uniform3fv(beam.u.uEye, cam.eye); gl.uniform1f(beam.u.uTime, still ? 0 : time % 7); gl.uniform1i(beam.u.uSteps, Q.march);
      gl.bindVertexArray(beamVAO); gl.bindBuffer(gl.ARRAY_BUFFER, beamBuf);
      if (beams.n) { gl.bufferData(gl.ARRAY_BUFFER, beams.data.subarray(0, beams.n * 17), gl.DYNAMIC_DRAW); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, beams.n); }
      if (near.n) { gl.disable(gl.DEPTH_TEST); gl.cullFace(gl.FRONT); gl.bufferData(gl.ARRAY_BUFFER, near.data.subarray(0, near.n * 17), gl.DYNAMIC_DRAW); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, near.n); gl.cullFace(gl.BACK); gl.enable(gl.DEPTH_TEST); }
    }
    if (!solo && S.box) {
      gl.useProgram(mote.p); light(mote); gl.uniformMatrix4fv(mote.u.uVP, false, cam.vp); gl.uniform1f(mote.u.uTime, still ? 0 : time);
      gl.uniform3f(mote.u.uBox, S.box[0] + 5, S.box[1] + 2.2, S.box[2] + 5); gl.uniform3fv(mote.u.uAt, S.at); gl.uniform1f(mote.u.uPx, RH * 0.03);
      gl.bindVertexArray(moteVAO); gl.drawArrays(gl.POINTS, 0, MOTES);
    }
    gl.depthMask(true); gl.disable(gl.BLEND);
    // resolve, bloom, and out
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, T.scene.fbo); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, T.flat.fbo);
    gl.blitFramebuffer(0, 0, RW, RH, 0, 0, RW, RH, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quadVAO); gl.activeTexture(gl.TEXTURE0);
    const pass = (prog, src, dst, set) => { gl.bindFramebuffer(gl.FRAMEBUFFER, dst ? dst.fbo : null); gl.viewport(0, 0, dst ? dst.w : S.w, dst ? dst.h : S.h); gl.useProgram(prog.p); gl.bindTexture(gl.TEXTURE_2D, src.tex); gl.uniform1i(prog.u.uTex, 0); set?.(); gl.drawArrays(gl.TRIANGLES, 0, 6); };
    pass(bright, T.flat, T.a1);
    const soften = (a, b, from) => { pass(blur, from, b, () => gl.uniform2f(blur.u.uStep, 1 / from.w, 0)); pass(blur, b, a, () => gl.uniform2f(blur.u.uStep, 0, 1 / b.h)); };
    soften(T.a1, T.b1, T.a1); if (Q.bloom > 1) soften(T.a2, T.b2, T.a1); if (Q.bloom > 2) soften(T.a3, T.b3, T.a2);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, S.w, S.h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(fin.p);
    [T.flat, T.a1, T.a2, T.a3].forEach((x, i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, x.tex); gl.uniform1i(fin.u[['uScene', 'uB1', 'uB2', 'uB3'][i]], i); });
    gl.uniform1f(fin.u.uTime, still ? 0 : time); gl.uniform3fv(fin.u.uBg, BG); gl.uniform1f(fin.u.uFlood, S.flood);
    const bw = BLOOM[Q.bloom], bk = 1 - 0.6 * S.close; gl.uniform3f(fin.u.uBloom, bw[0] * bk, bw[1] * bk, bw[2] * bk);      // close to, a lit wall fills the lens: less bleed
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    S.cam = cam;
    // where the room pointed at stands on the page, for whoever hangs a tag on it
    if (onTrack) {
      const r = !S.show && S.hot != null ? S.rooms.get(S.hot) : null; let at = null;
      if (r) { const p = onScreen(cam.vp, [r.w[0], r.w[1] + r.scale * 0.5, r.w[2]]); if (p[2] > 0) at = [Math.round(p[0] * 2) / 2, Math.round(p[1] * 2) / 2]; }
      if ((at && !S.track) || (!at && S.track) || (at && (at[0] !== S.track[0] || at[1] !== S.track[1]))) { S.track = at; onTrack(at); }
    }
  }
  function moving(t) {
    if (S.wakeFor && t - S.wakeAt < S.wakeFor) return true;
    if (t < S.busyUntil || S.drag || S.pinch || S.to || S.show || S.vyaw || S.vpitch || S.part !== S.partTo || S.bars !== S.barsTo || S.kick > 0.02 || S.rips.length) return true;
    if ((S.fitDist && Math.abs(S.fitDist * S.zoom - S.dist) > 0.002) || S.lean[0] !== S.leanTo[0] || S.lean[1] !== S.leanTo[1]) return true;
    for (const r of S.rooms.values()) if (r.tw || r.flash > 0.02 || r.hot !== r.hotTo || r.dim !== r.dimTo || r.off[0] !== r.offTo[0] || r.off[1] !== r.offTo[1] || r.off[2] !== r.offTo[2]) return true;
    return false;
  }
  function loop(t) {
    S.raf = 0;
    if (!S.seen || document.hidden) { S.last = 0; return; }      // out of sight, nothing runs: it starts again when it is looked at
    S.raf = requestAnimationFrame(loop);
    const dt = Math.min(64, t - (S.last || t)); S.last = t;
    if (S.dead || !S.ready || !S.frame || !S.w || gl.isContextLost()) { S.drew = false; return; }
    step(t, dt);
    // at rest it draws every other frame: the sway is slow, and a phone's battery is not. With motion reduced,
    // at rest it does not draw at all.
    const active = moving(t);
    if (!active && still && S.cam && !spin) { S.drew = false; return; }
    S.skip = !active && !S.skip; if (S.skip) { S.drew = false; return; }
    if (S.drew && t - S.wakeAt > 600) govern(t - S.drawnAt);      // two frames running: the time between them is what this one cost
    S.drew = true; S.drawnAt = t;
    try { draw(t); } catch (e) { failed(e); }
  }
  const run = () => { if (!S.raf && !S.dead) S.raf = requestAnimationFrame(loop); };

  // ---- the pointer: turn it, point at a room, open one ----
  function pick(x, y) {
    const cam = S.cam; if (!cam) return null;
    const r = canvas.getBoundingClientRect(), nx = ((x - r.left) / r.width) * 2 - 1, ny = 1 - ((y - r.top) / r.height) * 2, th = Math.tan(FOV / 2);
    const dir = norm([0, 1, 2].map((i) => cam.v.f[i] + cam.v.r[i] * nx * th * (S.w / S.h) + cam.v.u[i] * ny * th));
    const strike = (room, c) => {      // where the ray enters a room standing at c, and by which wall
      let t0 = 0, t1 = 1e9, ax = -1; const h = room.scale / 2;
      for (let i = 0; i < 3; i++) { const inv = 1 / (dir[i] || 1e-9); let a = (c[i] - h - cam.eye[i]) * inv, b = (c[i] + h - cam.eye[i]) * inv; if (a > b) [a, b] = [b, a]; if (a > t0) { t0 = a; ax = i; } t1 = Math.min(t1, b); }
      if (t0 > t1) return null;
      const face = [0, 0, 0]; if (ax >= 0) face[ax] = dir[ax] > 0 ? -1 : 1;
      return { id: room.id, t: t0, face: ax >= 0 ? face : null };
    };
    // The room pointed at has been drawn out from under the pointer. It stays the one pointed at while the pointer
    // is on it where it stands now or on the seat it left: otherwise it and the room behind it would trade places
    // for ever.
    const held = S.hot != null ? S.rooms.get(S.hot) : null;
    if (held?.w) { const hit = strike(held, held.w) || strike(held, held.w.map((v, i) => v - held.off[i])); if (hit) return hit; }
    let best = null;
    for (const room of S.rooms.values()) { if (!room.w || room.inert) continue; const hit = strike(room, room.w); if (hit && (!best || hit.t < best.t)) best = hit; }
    return best;
  }
  const setHot = (id, how) => { if (id !== S.hot) { S.hot = id; S.hotAt = performance.now(); S.hotHow = how; canvas.style.cursor = id ? 'pointer' : ''; busy(); onHot?.(id, how); } };
  const zoomTo = (z) => { S.zoom = clamp(z, ZOOM[0], ZOOM[1]); busy(); };
  const on = (type, fn, opts) => { canvas.addEventListener(type, fn, opts); return () => canvas.removeEventListener(type, fn, opts); };
  const pts = new Map(), span = () => { const [a, b] = [...pts.values()]; return { d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, x: (a[0] + b[0]) / 2 }; };
  const letGo = (e) => { pts.delete(e.pointerId); if (S.pinch) { if (pts.size < 2) { S.pinch = null; S.drag = null; } return true; } return false; };
  const offs = [
    on('pointerdown', (e) => {
      if (e.button || S.show) return;
      pts.set(e.pointerId, [e.clientX, e.clientY]); S.vyaw = S.vpitch = 0; S.to = null; run();
      if (pts.size === 2) { const s = span(); S.pinch = { d: s.d, x: s.x, zoom: S.zoom, yaw: S.yaw }; S.drag = null; canvas.classList.remove('is-held'); for (const id of pts.keys()) canvas.setPointerCapture?.(id); }      // two fingers: pinch for distance, and carry it round
      else if (pts.size === 1) S.drag = { x: e.clientX, y: e.clientY, yaw: S.yaw, pitch: S.pitch, moved: false, t: performance.now(), lx: e.clientX, ly: e.clientY, vx: 0, vy: 0 };
    }),
    on('pointermove', (e) => {
      if (pts.has(e.pointerId)) pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (S.pinch) { if (pts.size > 1) { const s = span(); zoomTo(S.pinch.zoom * S.pinch.d / s.d); S.yaw = S.pinch.yaw - (s.x - S.pinch.x) * 0.0052; } return; }
      const d = S.drag;
      if (!d) { if (e.pointerType === 'mouse' && !S.show) { setHot(pick(e.clientX, e.clientY)?.id ?? null, 'mouse');
        if (!still) { const r = canvas.getBoundingClientRect(); S.leanTo = [clamp(((e.clientX - r.left) / r.width) * 2 - 1, -1, 1), clamp(((e.clientY - r.top) / r.height) * 2 - 1, -1, 1)]; run(); } } return; }
      const dx = e.clientX - d.x, dy = e.clientY - d.y;
      if (!d.moved && Math.hypot(dx, dy) < 6) return;
      if (!d.moved) { d.moved = true; canvas.setPointerCapture?.(e.pointerId); canvas.classList.add('is-held'); }
      // it has weight: the speed it is thrown at is the speed of the hand over its last few moves
      const now = performance.now(), el = Math.max(8, now - d.t); d.vx = d.vx * 0.5 + ((e.clientX - d.lx) / el) * 0.5; d.vy = d.vy * 0.5 + ((e.clientY - d.ly) / el) * 0.5; d.lx = e.clientX; d.ly = e.clientY; d.t = now;
      S.yaw = d.yaw - dx * 0.0052; S.pitch = clamp(d.pitch + dy * 0.004, 0.1, 1.12);
    }),
    on('pointerup', (e) => {
      if (letGo(e)) return;
      const d = S.drag; S.drag = null; canvas.classList.remove('is-held');
      if (!d) return;
      if (d.moved) { if (performance.now() - d.t < 90) { S.vyaw = clamp(-d.vx * 0.0052, -0.012, 0.012); S.vpitch = clamp(d.vy * 0.004, -0.006, 0.006); } return; }
      const hit = pick(e.clientX, e.clientY);
      if (e.pointerType === 'mouse') { if (hit) onOpen?.(hit.id, hit.face, e); }
      else if (hit && S.hot === hit.id) onOpen?.(hit.id, hit.face, e); else setHot(hit?.id ?? null, 'touch');            // a finger points first, and opens on the second touch
    }),
    on('pointercancel', (e) => { letGo(e); S.drag = null; canvas.classList.remove('is-held'); }),
    on('pointerleave', (e) => { if (e.pointerType === 'mouse' && !S.drag) setHot(null, 'mouse'); S.leanTo = [0, 0]; }),
    on('dblclick', (e) => { if (!S.show && !pick(e.clientX, e.clientY)) api.home(); }),      // twice on the dark: back to the view it opens with
    on('wheel', (e) => { if (!e.ctrlKey && !e.metaKey) return; e.preventDefault(); zoomTo(S.zoom * Math.exp(e.deltaY * 0.0022)); }, { passive: false }),      // a pinch on a trackpad; a plain wheel still scrolls the page
    on('keydown', (e) => {
      if (S.show || e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === 'ArrowLeft') S.vyaw = 0.0016; else if (e.key === 'ArrowRight') S.vyaw = -0.0016; else if (e.key === 'ArrowUp') S.vpitch = 0.0009; else if (e.key === 'ArrowDown') S.vpitch = -0.0009;
      else if (e.key === '+' || e.key === '=') zoomTo(S.zoom / 1.18); else if (e.key === '-' || e.key === '_') zoomTo(S.zoom * 1.18); else if (e.key === 'Home') api.home(); else return;
      e.preventDefault(); S.to = e.key === 'Home' ? S.to : null; run();
    }),
    on('webglcontextlost', (e) => { e.preventDefault(); }),
    on('webglcontextrestored', () => { build().catch(failed); }),
  ];
  const size = () => { const r = canvas.getBoundingClientRect(); S.dpr = Math.min(2, devicePixelRatio || 1, Math.sqrt(MAX_PX / Math.max(1, r.width * r.height))); const w = Math.max(2, Math.round(r.width * S.dpr)), h = Math.max(2, Math.round(r.height * S.dpr)); if (w !== S.w || h !== S.h) { S.w = canvas.width = w; S.h = canvas.height = h; const first = !S.fitDist; fit(); if (!first) S.dist = S.fitDist * S.zoom; busy();
    if (S.cam && S.ready && S.frame && !S.dead && !gl.isContextLost()) try { draw(performance.now()); } catch { /* the loop will say so */ } } };      // a canvas that changes size is wiped: it is drawn again before anyone sees that
  const ro = new ResizeObserver(size); ro.observe(canvas);
  const io = new IntersectionObserver((es) => { S.seen = es[0].isIntersecting; if (S.seen) run(); }); io.observe(canvas);
  const shown = () => { if (!document.hidden) run(); }; document.addEventListener('visibilitychange', shown);
  document.fonts?.load?.('900 100px "Big Shoulders Display"').then(() => { S.face = 'stencil'; S.glyphDirty = true; busy(); }).catch(() => {});

  build().catch(failed);
  size();

  const api = {
    frame(f) { S.frame = f; S.distSet = false; fit(); busy(); },
    // the rooms that exist: [{id, label, kind}] with kind 'room', 'annex', 'entrance' or 'dormant' (a block that fills
    // a seat no room has taken: it slides with the rest, carries no number and cannot be pointed at)
    rooms(list) {
      const keep = new Set(list.map((r) => r.id)), first = !S.woke && list.length > 0 && !still && !solo, gap = Math.min(55, 1300 / Math.max(1, list.length));
      for (const id of [...S.rooms.keys()]) if (!keep.has(id)) S.rooms.delete(id);
      list.forEach((r, i) => {
        const was = S.rooms.get(r.id);
        if (was) { if (was.label !== r.label) { was.label = r.label; S.glyphDirty = true; } return; }
        S.rooms.set(r.id, { id: r.id, label: r.label, at: [0, 0, 0], tw: null, state: r.kind === 'dormant' ? 'dormant' : 'off', inert: r.kind === 'dormant', color: [...LOOKS.off[0]], light: 0, open: 0, hot: 0, hotTo: 0, flash: 0, moving: 0, dim: 1, dimTo: 1, w: null, way: null, off: [0, 0, 0], offTo: [0, 0, 0],
          wake: first ? 200 + i * gap : -1,      // the first time, the rooms' lights strike one after another, in their order (milliseconds after the first frame)
          scale: r.kind === 'entrance' ? 0.6 : 1, variant: r.kind === 'dormant' || r.kind === 'annex' ? DORMANT_VARIANT : hash(r.id) % VARIANTS, seed: (hash(r.id) % 628) / 100 });
        S.glyphDirty = true;
      });
      if (first) { S.woke = true; S.wakeFor = 700 + list.length * gap; } busy();
    },
    place(id, at, ms = 0) { const r = S.rooms.get(id); if (!r) return; if (ms <= 0) { r.at = at.slice(); r.tw = null; } else r.tw = { from: r.at.slice(), to: at.slice(), t0: performance.now(), ms }; busy(); },
    thud(by = 1) { S.kick = Math.max(S.kick, by); S.kickAt = performance.now(); },
    look(id, state) { const r = S.rooms.get(id); if (r && r.state !== state) { r.state = state; busy(900); } },
    hot(id) { if (S.hot !== id) { S.hot = id; S.hotAt = performance.now(); S.hotHow = 'said'; busy(); } },
    // an action a subject finished: its room flinches and the floor carries it outward
    pulse(id, fail) { const r = S.rooms.get(id); if (!r) return; r.flash = fail ? -1 : 1; if (r.w && !still) { S.rips.push({ x: r.w[0], z: r.w[2], t: performance.now(), fail: !!fail }); if (S.rips.length > 4) S.rips.shift(); } busy(); },
    // how much of its clock an occupied room has spent, 0 to 1: its bay shows it
    clock(id, spent) { if (spent == null) S.clocks.delete(id); else { const c = S.clocks.get(id); if (c) c.to = clamp(spent, 0, 1); else S.clocks.set(id, { now: clamp(spent, 0, 1), to: clamp(spent, 0, 1) }); } busy(1200); },
    // leave only these rooms lit (null: all of them)
    spot(ids) { S.spot = ids ? new Set(ids) : null; busy(); },
    part(on) { S.partTo = on ? 1 : 0; busy(); },
    // a room on show alone: its traps ([{lethal}]) as studs round it, which of them burns (-1: none), and whether
    // its hatches are held open
    studs(list) { S.studs = list && list.length ? list : null; busy(); },
    flare(i) { if (S.flare !== i) { S.flare = i; const r = [...S.rooms.values()][0]; if (r && i >= 0) r.flash = S.studs?.[i]?.lethal ? -0.35 : 0.35; busy(700); } },
    press(on) { S.pressed = !!on; busy(900); },
    held(on) { S.powerTo = on ? 0.42 : 1; S.barsTo = on ? 1 : 0; if (still) S.bars = S.barsTo; busy(1500); },
    home() { S.vyaw = S.vpitch = 0; S.zoom = 1; const turns = Math.round((S.yaw - S.home[0]) / (2 * Math.PI)); S.to = [S.home[0] + turns * 2 * Math.PI, S.home[1]]; busy(); },
    turn(by) { S.vyaw = 0; S.to = [(S.to ? S.to[0] : S.yaw) + by, S.pitch]; busy(); },
    zoom(by) { zoomTo(S.zoom * by); },
    // Go into a room. It rides out of the lattice on its rails, by the wall that was touched if nothing stands
    // before it, else by its clearest side, and the eye sets off for that wall's hatch. Nothing waits for this:
    // it returns at once, and whoever asked changes the page while the eye is still on its way (the shell's door
    // shuts over the move; see components/structure.js). With `light` the hatch opens as the eye closes on it
    // and its light takes the picture; without, it stays cracked. Returns where the hatch will stand on the
    // page when the eye arrives ({left, top, width, height} in client pixels), or null where the scene cannot
    // do it. `centre`: a client x the hatch should come to stand on, if the canvas reaches it.
    present(id, face, { centre = null, light = true } = {}) {
      const r = S.rooms.get(id), now = performance.now();
      if (!r || !S.cam || !S.ready || S.show || !r.w || S.dead) return null;
      const from = view(now), c0 = world(r.at, r.scale);
      let dir = face && face[1] >= 0 && clear(r, face) > 0.3 ? face : wayOut(r, S.cam.eye, 0.3, r.way);
      const boxed = !dir; if (boxed) dir = [0, 1, 0];
      const out = boxed ? Math.max(0, Math.min(0.07, clear(r, dir) - 0.1)) : Math.max(0, Math.min(1.15 * r.scale, clear(r, dir) - 0.14));
      const c = c0.map((v, i) => v + dir[i] * out), hatch = c.map((v, i) => v + dir[i] * r.scale * 0.5);
      // the eye ends up nearly square to that wall, keeping a little of the angle it came from
      const e = S.cam.eye, back = norm([e[0] - c[0], e[1] - c[1], e[2] - c[2]]), v = norm([dir[0] * 0.8 + back[0] * 0.3, dir[1] * 0.8 + back[1] * 0.3, dir[2] * 0.8 + back[2] * 0.3]);
      const pitch = clamp(Math.asin(v[1]), 0.06, 1.25), ya = Math.atan2(v[0], v[2]), yaw = from.yaw + Math.atan2(Math.sin(ya - from.yaw), Math.cos(ya - from.yaw));
      const box = canvas.getBoundingClientRect(), nx = centre == null ? 0 : ((centre - box.left) / box.width) * 2 - 1, pan = Math.abs(nx) < 0.7 ? nx * Math.tan(FOV / 2) * (S.w / S.h) : 0;
      const far = 2.5 * r.scale, end = { yaw, pitch, dist: far, at: [hatch[0] - Math.cos(yaw) * pan * far, hatch[1], hatch[2] + Math.sin(yaw) * pan * far] };
      S.vyaw = S.vpitch = 0; S.to = null; S.drag = null; S.pinch = null; pts.clear(); canvas.classList.remove('is-held');
      S.show = { id, dir, out, t0: now, a: light ? 360 : 260, from, end, plain: boxed, light };
      S.hot = id; run();
      const cam = boxed ? S.cam : camera(now, end), u = dir[0] ? 2 : 0, w = dir[1] ? 2 : 1, half = DOOR.half * r.scale * (boxed ? 0.4 : 1), at = boxed ? c : hatch;
      let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
      for (const a of [-1, 1]) for (const b of [-1, 1]) { const p = at.slice(); p[u] += a * half; p[w] += b * half; const q = onScreen(cam.vp, p); x0 = Math.min(x0, q[0]); x1 = Math.max(x1, q[0]); y0 = Math.min(y0, q[1]); y1 = Math.max(y1, q[1]); }
      return { left: box.left + x0, top: box.top + y0, width: Math.max(2, x1 - x0), height: Math.max(2, y1 - y0) };
    },
    // the presentation is over and the page is still here: the room rides home
    release() { S.show = null; busy(900); },
    get seen() { return S.seen && !document.hidden && !S.dead; },
    get ok() { return !S.dead; },
    destroy() { cancelAnimationFrame(S.raf); S.dead = true; offs.forEach((f) => f()); ro.disconnect(); io.disconnect(); document.removeEventListener('visibilitychange', shown); gl.getExtension('WEBGL_lose_context')?.loseContext(); },
  };
  return api;
}
