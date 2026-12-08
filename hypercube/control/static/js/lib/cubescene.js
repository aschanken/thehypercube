// The structure, drawn: a lattice of lit rooms in a dark shaft, on WebGL 2 with nothing but this file, lib/gl.js
// and the walls from lib/walltex.js.
//
// What is drawn. Every room is one box wearing a wall on each face (frame, etched panels, a hatch, its number in
// stencil). Its panels glow with the room's own light: mint where a subject got out, red where every subject was
// sealed in, dark where nobody has been, white-hot while a subject is inside, when its hatches stand open. Rails,
// a cage and the docking bays are plain steel. The floor is black plate that returns a dim reflection, and the
// whole picture gets a bloom so lit panels bleed into the dark the way they do through a camera.
//
// How it is driven. components/structure.js owns which room is in which slot and tells the scene where each room
// is going (`place`), what state it is in (`look`) and when it flinches (`pulse`). The scene owns the camera, the
// pointer, the easing and the frame loop. Coordinates given to it are lattice coordinates (x right, y DOWN from
// the top layer, z towards the viewer), the same ones lib/lattice.js speaks.
import { program, target, msaaTarget, perspective, lookAt, mul, cubeMesh, norm } from './gl.js';
import { WALL, GLYPH, DOOR, VARIANTS, ANNEX_VARIANT, glyph, hash } from './walltex.js';

const GAP = 0.1;                       // a room rides this far above the floor, on its rails
const PITCH = 1.2, PARTED = 1.82;      // slot to slot, closed up and parted
const FOV = (24 * Math.PI) / 180;
const BG = [0.043, 0.055, 0.063];      // --bg
const STEEL = [0.42, 0.47, 0.5], CAGE = [0.24, 0.27, 0.29];
const LOOKS = {                        // [the room's light, how hard it burns, how far its hatches stand open]
  pass: [[0.56, 0.98, 0.78], 0.9, 0], fail: [[1, 0.2, 0.13], 1.1, 0], off: [[0.5, 0.66, 0.82], 0.075, 0],
  live: [[1, 0.76, 0.34], 1.5, 1], lost: [[1, 0.2, 0.13], 0.5, 0],
  next: [[1, 0.74, 0.32], 0.66, 0.16],                   // waiting in a bay for its subject: a low amber, the hatches just cracked
};
const ease = (t) => { t = Math.min(1, Math.max(0, t)); return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };

const VS = `#version 300 es
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aN; layout(location=2) in vec2 aUV;
layout(location=3) in vec3 iPos; layout(location=4) in vec3 iScale; layout(location=5) in vec3 iColor; layout(location=6) in vec4 iP; layout(location=7) in vec4 iQ;
uniform mat4 uVP; uniform float uMirror;
out vec3 vN; out vec3 vW; out vec3 vColor; out vec2 vUV; out vec4 vP; out vec4 vQ;
void main() {
  vec3 w = iPos + aPos * iScale; vec3 n = aN;
  if (uMirror > .5) { w.y = -w.y; n.y = -n.y; }
  vN = n; vW = w; vColor = iColor; vUV = aUV; vP = iP; vQ = iQ;
  gl_Position = uVP * vec4(w, 1.);
}`;
// iP = (light, hot, open, wall variant)   iQ = (number layer, kind, flash, moving)
// kind 0 a room, 1 steel, 2 a vacant bay's outline, 3 a docking bay, 4 the entrance pad
const FS = `#version 300 es
precision highp float; precision highp sampler2DArray;
in vec3 vN; in vec3 vW; in vec3 vColor; in vec2 vUV; in vec4 vP; in vec4 vQ;
uniform sampler2DArray uWall; uniform sampler2DArray uGlyph;
uniform vec3 uEye; uniform vec3 uBg; uniform vec2 uFog; uniform float uMirror; uniform float uPower; uniform float uDoor; uniform float uTime;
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
    float power = vP.x * uPower, hot = vP.y;
    vec3 base = vec3(.56, .62, .66) * steel * lit + vColor * steel * min(power, 1.2) * .07;      // steel, and the room's own light on it
    base = mix(base, mix(vec3(.78, .8, .76) * (lit + .15), vec3(.012, .016, .018), clamp(power * 1.6, 0., 1.)), paint * .96);   // the stencilled number: pale on a dark wall, black against a lit one
    vec2 d = abs(uv - .5) / uDoor;
    float leaf = step(max(d.x, d.y), 1.) * step(d.x, vP.z * 1.02);                              // the hatch's leaves part from the middle
    vec3 em = vColor * panel * power * (1. - paint * .95);
    em += mix(vColor * (.16 + .5 * min(power, 1.)), vec3(1.), hot) * trim * (.55 + 1.5 * hot + vQ.w);
    em = mix(em, vec3(1., .96, .86) * 2.2, leaf);
    float fl = vQ.z;
    em += (fl > 0. ? vec3(1., .82, .5) : vec3(1., .16, .08)) * abs(fl) * (panel * 1.1 + trim + leaf);
    col = base * (1. - leaf) + em;
    glow = dot(em, vec3(.3, .5, .2));
  } else if (kind < 1.5) {
    col = vColor * lit + vColor * vP.x * 2.2;
    glow = vP.x * .8;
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
    else { float hatch = smoothstep(.42, .5, abs(fract((vUV.x - vUV.y) * 6. - (kind < 3.5 ? uTime * .15 : 0.)) - .5)) * step(e, .9);
      col = kind < 3.5 ? vec3(1., .7, .14) : vec3(.5, .56, .6); alpha = line * .9 + hatch * (kind < 3.5 ? .2 : .14); glow = kind < 3.5 ? .25 : 0.; }
    alpha *= 1. - uMirror;
  }
  float dist = length(uEye - vW), fog = clamp((dist - uFog.x) / (uFog.y - uFog.x), 0., 1.);
  col = mix(col, uBg, fog * (kind > 4.5 ? .25 : .7)); glow *= 1. - fog * .5;
  if (uMirror > .5) { float f = .6 * exp(-max(0., -vW.y) * .8); col *= f; glow *= f * .6; }
  o = kind < 1.5 || kind > 4.5 ? vec4(col, clamp(glow, 0., 1.)) : vec4(col, alpha);
}`;
const FLOOR_VS = `#version 300 es
layout(location=0) in vec2 aPos; uniform mat4 uVP; out vec2 vXZ;
void main() { vXZ = aPos * 40.; gl_Position = uVP * vec4(vXZ.x, 0., vXZ.y, 1.); }`;
const FLOOR_FS = `#version 300 es
precision highp float; in vec2 vXZ; uniform vec3 uBg; uniform float uPitch; uniform vec2 uHalf; out vec4 o;
void main() {
  vec2 p = vXZ / uPitch + uHalf + .5, g = abs(fract(p) - .5), w = fwidth(p);
  float line = 1. - smoothstep(0., 1.4, min(g.x / w.x, g.y / w.y));
  float r = length(vXZ), near = 1. - smoothstep(2.5, 11., r);
  vec3 col = uBg * .82 + vec3(.2, .25, .28) * line * near * .55;
  o = vec4(col, mix(1., .52, near) + line * near * .25);
}`;
const QUAD_VS = `#version 300 es
layout(location=0) in vec2 aPos; out vec2 vUV; void main() { vUV = aPos * .5 + .5; gl_Position = vec4(aPos, 0., 1.); }`;
const BRIGHT_FS = `#version 300 es
precision mediump float; in vec2 vUV; uniform sampler2D uTex; out vec4 o;
void main() { vec4 c = texture(uTex, vUV); o = vec4(c.rgb * c.a, 1.); }`;
const BLUR_FS = `#version 300 es
precision mediump float; in vec2 vUV; uniform sampler2D uTex; uniform vec2 uStep; out vec4 o;
void main() { vec3 c = texture(uTex, vUV).rgb * .227;
  c += (texture(uTex, vUV + uStep * 1.385).rgb + texture(uTex, vUV - uStep * 1.385).rgb) * .316;
  c += (texture(uTex, vUV + uStep * 3.231).rgb + texture(uTex, vUV - uStep * 3.231).rgb) * .0703; o = vec4(c, 1.); }`;
const FINAL_FS = `#version 300 es
precision highp float; in vec2 vUV; uniform sampler2D uScene; uniform sampler2D uB1; uniform sampler2D uB2; uniform sampler2D uB3; uniform float uTime; uniform vec3 uBg; out vec4 o;
void main() {
  vec3 c = texture(uScene, vUV).rgb + texture(uB1, vUV).rgb * .5 + texture(uB2, vUV).rgb * .62 + texture(uB3, vUV).rgb * .75;
  c = 1. - exp(-c * 1.18);
  vec2 q = vUV - .5; c = mix(c, uBg, smoothstep(.25, .95, dot(q, q) * 2.2) * .55);
  c += (fract(sin(dot(gl_FragCoord.xy + uTime * 60., vec2(12.9898, 78.233))) * 43758.5453) - .5) * .022;
  float a = smoothstep(0., .1, min(vUV.x, 1. - vUV.x)) * smoothstep(0., .1, min(vUV.y, 1. - vUV.y));      // the picture has no edge: it melts into the page
  o = vec4(c * a, a);
}`;

export function createScene(canvas, { onHot, onOpen, still = false, spin = 0 } = {}) {      // spin: radians a millisecond, for a room shown on its own
  const gl = canvas.getContext('webgl2', { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: 'high-performance' });
  if (!gl) return null;
  let main, floor, bright, blur, fin, cubeVAO, plateVAO, shellVAO, quadVAO, instBuf, plateBuf, shellBuf, wallTex, glyphTex, T = null;
  const S = {       // everything that is not a GL object survives a lost context
    frame: null, rooms: new Map(), order: [], glyphs: new Map(), glyphDirty: true,
    yaw: 0.66, pitch: 0.47, vyaw: 0, home: [0.66, 0.47], drag: null, hot: null, pointer: null, touchHot: null,
    part: 0, partTo: 0, power: 1, powerTo: 1, kick: 0, kickAt: 0, dist: 12, at: [0, 1, 0], w: 0, h: 0, dpr: 1, seen: true, dead: false, last: 0, t0: performance.now(), busyUntil: 0, raf: 0, skip: false,
  };

  // ---- GL objects (made again if the context is lost and comes back) ----
  function build() {
    main = program(gl, VS, FS); floor = program(gl, FLOOR_VS, FLOOR_FS); bright = program(gl, QUAD_VS, BRIGHT_FS); blur = program(gl, QUAD_VS, BLUR_FS); fin = program(gl, QUAD_VS, FINAL_FS);
    const mesh = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, mesh); gl.bufferData(gl.ARRAY_BUFFER, cubeMesh(), gl.STATIC_DRAW);
    const vao = (buf) => { const v = gl.createVertexArray(); gl.bindVertexArray(v);
      gl.bindBuffer(gl.ARRAY_BUFFER, mesh);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 32, 0); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 32, 12); gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 32, 24);
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      [[3, 3, 0], [4, 3, 12], [5, 3, 24], [6, 4, 36], [7, 4, 52]].forEach(([loc, n, off]) => { gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, n, gl.FLOAT, false, 68, off); gl.vertexAttribDivisor(loc, 1); });
      return v; };
    instBuf = gl.createBuffer(); plateBuf = gl.createBuffer(); shellBuf = gl.createBuffer(); cubeVAO = vao(instBuf); plateVAO = vao(plateBuf); shellVAO = vao(shellBuf);
    quadVAO = gl.createVertexArray(); gl.bindVertexArray(quadVAO);
    const q = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, q); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, 1, 1, -1, -1, 1, 1, -1, 1]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.bindVertexArray(null);
    const aniso = gl.getExtension('EXT_texture_filter_anisotropic');
    const arrayTex = () => { const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      if (aniso) gl.texParameterf(gl.TEXTURE_2D_ARRAY, aniso.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, gl.getParameter(aniso.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
      return t; };
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    wallTex = arrayTex(); gl.texStorage3D(gl.TEXTURE_2D_ARRAY, 10, gl.RGBA8, WALL.size, WALL.size, WALL.layers);
    for (let v = 0; v < WALL.layers; v++) gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, v, WALL.size, WALL.size, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(WALL.draw(v).buffer));
    gl.generateMipmap(gl.TEXTURE_2D_ARRAY);
    glyphTex = arrayTex(); S.glyphDirty = true; S.glyphCap = 0;
    T = null;
  }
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
    labels.forEach((label, i) => { S.glyphs.set(label, i); gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, i, GLYPH.w, GLYPH.h, 1, gl.RED, gl.UNSIGNED_BYTE, glyph(label)); });
    gl.generateMipmap(gl.TEXTURE_2D_ARRAY);
  }
  function targets() {
    if (T) Object.values(T).forEach((x) => x.free());
    const { w, h } = S, half = (k) => [Math.max(2, w >> k), Math.max(2, h >> k)];
    T = { scene: msaaTarget(gl, w, h), flat: target(gl, w, h), a1: target(gl, ...half(1)), b1: target(gl, ...half(1)), a2: target(gl, ...half(2)), b2: target(gl, ...half(2)), a3: target(gl, ...half(3)), b3: target(gl, ...half(3)) };
  }

  // ---- where things are ----
  const P = () => PITCH + (PARTED - PITCH) * ease(S.part);
  const world = (c, s = 1) => { const f = S.frame, p = P(); return [(c[0] - (f.W - 1) / 2) * p, GAP + s / 2 + (f.H - 1 - c[1]) * p, (c[2] - (f.D - 1) / 2) * p]; };
  const eyeAt = (yaw, pitch, d) => [S.at[0] + d * Math.sin(yaw) * Math.cos(pitch), S.at[1] + d * Math.sin(pitch), S.at[2] + d * Math.cos(yaw) * Math.cos(pitch)];
  function fit() {         // stand back just far enough that everything stays in the picture at any turn
    const f = S.frame; if (!f || !S.w) return;
    const p = PITCH, hx = (f.W - 1) / 2, hz = (f.D - 1) / 2;
    const pts = [[-0.5, -0.5], [f.W - 0.5, -0.5], [-0.5, f.D - 0.5], [f.W - 0.5, f.D - 0.5], ...f.docks.map((d) => [d[0] + (d[0] >= f.W ? 0.5 : 0), d[2] + (d[2] >= f.D ? 0.5 : 0)]), ...(f.entrance ? [[f.entrance[0] + 0.3, f.entrance[2] + 0.3]] : []), ...(f.annexCols ? [[-1.82 - (f.annexCols - 1), -0.5], [-1.82 - (f.annexCols - 1), f.D - 0.5]] : [])];
    let x0 = 1e9, x1 = -1e9, z0 = 1e9, z1 = -1e9;
    for (const [x, z] of pts) { x0 = Math.min(x0, (x - hx) * p); x1 = Math.max(x1, (x - hx) * p); z0 = Math.min(z0, (z - hz) * p); z1 = Math.max(z1, (z - hz) * p); }
    const top = GAP + 1 + (f.H - 1) * p + 0.14, proj = perspective(FOV, S.w / S.h, 0.5, 120);
    S.at = [(x0 + x1) / 2, top * 0.46, (z0 + z1) / 2];
    const corners = []; for (const x of [x0, x1]) for (const y of [0, top]) for (const z of [z0, z1]) corners.push([x, y, z]);
    const fits = (d) => { for (let k = 0; k < 12; k++) { const vp = mul(proj, lookAt(eyeAt(S.home[0] + (k * Math.PI) / 6, S.home[1], d), S.at).m);
      for (const c of corners) { const w = vp[3] * c[0] + vp[7] * c[1] + vp[11] * c[2] + vp[15]; if (w <= 0 || Math.abs((vp[0] * c[0] + vp[4] * c[1] + vp[8] * c[2] + vp[12]) / w) > 0.95 || Math.abs((vp[1] * c[0] + vp[5] * c[1] + vp[9] * c[2] + vp[13]) / w) > 0.93) return false; } } return true; };
    let lo = 2, hi = 90; for (let i = 0; i < 16; i++) { const mid = (lo + hi) / 2; if (fits(mid)) hi = mid; else lo = mid; }
    S.fitDist = hi;
    if (!S.distSet) { S.dist = S.fitDist; S.distSet = true; }
  }
  function camera(t) {
    const sway = still ? 0 : 0.06 * Math.sin((t - S.t0) / 1000 * 0.21);
    const yaw = S.yaw + sway, d = S.dist * (1 + 0.42 * ease(S.part));
    const eye = eyeAt(yaw, S.pitch, d), jolt = still ? 0 : 0.022 * S.kick * Math.sin((t - S.kickAt) * 0.06) * S.dist / 9;      // a row of rooms locking home is felt
    eye[1] += jolt;
    const v = lookAt(eye, [S.at[0], S.at[1] + jolt, S.at[2]]);
    return { eye, v, vp: mul(perspective(FOV, S.w / S.h, 0.5, 120), v.m) };
  }

  // ---- the frame's steel: rails under the bottom layer, a cage round the lattice, the bays ----
  function steelwork(push, plate) {
    const f = S.frame, p = P(), hx = ((f.W - 1) / 2) * p, hz = ((f.D - 1) / 2) * p, out = 0.5 + 0.11, top = GAP + 1 + (f.H - 1) * p + 0.1;
    const beam = (x0, y0, z0, x1, y1, z1, th, glow = 0, col = STEEL) => push([(x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2], [Math.abs(x1 - x0) + th, Math.abs(y1 - y0) + th, Math.abs(z1 - z0) + th], col, [glow, 0, 0, 0], [0, 1, 0, 0]);
    for (let z = 0; z < f.D; z++) for (const o of [-0.3, 0.3]) beam(-hx - 0.72, GAP / 2, (z - (f.D - 1) / 2) * p + o, hx + 0.72, GAP / 2, (z - (f.D - 1) / 2) * p + o, 0.045);
    for (let x = 0; x < f.W; x++) for (const o of [-0.3, 0.3]) beam((x - (f.W - 1) / 2) * p + o, GAP / 2 - 0.02, -hz - 0.72, (x - (f.W - 1) / 2) * p + o, GAP / 2 - 0.02, hz + 0.72, 0.045);
    for (const sx of [-1, 1]) for (const sz of [-1, 1]) beam(sx * (hx + out), 0, sz * (hz + out), sx * (hx + out), top, sz * (hz + out), 0.045, 0, CAGE);
    for (const s of [-1, 1]) { beam(-hx - out, top, s * (hz + out), hx + out, top, s * (hz + out), 0.045, 0, CAGE); beam(s * (hx + out), top, -hz - out, s * (hx + out), top, hz + out, 0.045, 0, CAGE); }
    const amber = [0.55, 0.4, 0.12];
    f.docks.forEach((d) => {
      const w = world(d);
      if (d[2] >= f.D) for (const o of [-0.3, 0.3]) beam(w[0] + o, GAP / 2, hz + 0.7, w[0] + o, GAP / 2, w[2] + 0.62, 0.05, 0.1, amber);
      else for (const o of [-0.3, 0.3]) beam(hx + 0.7, GAP / 2, w[2] + o, w[0] + 0.62, GAP / 2, w[2] + o, 0.05, 0.1, amber);
      plate([w[0], 0.012, w[2]], [1.12, 0.012, 1.12], 3);
    });
    for (let x = 0; x < f.W; x++) for (let z = 0; z < f.D; z++) plate([(x - (f.W - 1) / 2) * p, 0.01, (z - (f.D - 1) / 2) * p], [1.08, 0.01, 1.08], 2);
    if (f.entrance) { const w = world(f.entrance, 0.6); plate([w[0], 0.012, w[2]], [0.86, 0.012, 0.86], 4); beam(hx + 0.62, GAP / 2, w[2], w[0] - 0.4, GAP / 2, w[2], 0.06); }
    for (let c = 0; c < (f.annexCols || 0); c++) {      // the annex stands on its own deck, held to the structure by two girders
      const x = (-1.32 - c - (f.W - 1) / 2) * p;
      beam(x, 0.02, -hz - 0.62, x, 0.02, hz + 0.62, 0.02, 0, [0.2, 0.23, 0.25]); push([x, 0.02, 0], [1.2, 0.03, 2 * hz + 1.24], [0.13, 0.15, 0.17], [0, 0, 0, 0], [0, 1, 0, 0]);
      for (const s of [-1, 1]) beam(x, GAP + 0.5, s * hz, -hx - 0.5, GAP + 0.5, s * hz, 0.09);
    }
  }

  // ---- one frame ----
  const inst = { data: new Float32Array(17 * 256), n: 0 }, plates = { data: new Float32Array(17 * 96), n: 0 };
  const put = (b) => (pos, scale, color, p, q) => { if ((b.n + 1) * 17 > b.data.length) { const d = new Float32Array(b.data.length * 2); d.set(b.data); b.data = d; } b.data.set([...pos, ...scale, ...color, ...p, ...q], b.n++ * 17); };
  const pushInst = put(inst), pushPlate = put(plates);
  function step(t, dt) {
    const k = 1 - Math.exp(-dt / 140);
    S.part += (S.partTo - S.part) * (1 - Math.exp(-dt / 260)); if (Math.abs(S.partTo - S.part) < 0.001) S.part = S.partTo;
    S.power += (S.powerTo - S.power) * (1 - Math.exp(-dt / 400)); S.kick *= Math.exp(-dt / 150);
    if (!S.drag) { S.yaw += (S.vyaw + (S.to ? 0 : spin)) * dt; S.vyaw *= Math.exp(-dt / 320); }
    if (S.to && !S.drag) { const e = 1 - Math.exp(-dt / 170); S.yaw += (S.to[0] - S.yaw) * e; S.pitch += (S.to[1] - S.pitch) * e; if (Math.abs(S.to[0] - S.yaw) + Math.abs(S.to[1] - S.pitch) < 0.002) { S.yaw = S.to[0]; S.pitch = S.to[1]; S.to = null; } }
    if (S.fitDist) S.dist += (S.fitDist - S.dist) * (1 - Math.exp(-dt / 220));
    for (const r of S.rooms.values()) {
      if (r.tw) { const u = (t - r.tw.t0) / r.tw.ms; if (u >= 1) { r.at = r.tw.to; r.tw = null; } else { const e = ease(u); r.at = [0, 1, 2].map((i) => r.tw.from[i] + (r.tw.to[i] - r.tw.from[i]) * e); } }
      const L = LOOKS[r.state] || LOOKS.off;
      for (let i = 0; i < 3; i++) r.color[i] += (L[0][i] - r.color[i]) * k;
      r.light += (L[1] - r.light) * k; r.open += (L[2] - r.open) * (1 - Math.exp(-dt / 420));
      r.hot += ((S.hot === r.id ? 1 : 0) - r.hot) * (1 - Math.exp(-dt / 90));
      r.flash *= Math.exp(-dt / 260); r.moving += ((r.tw ? 1 : 0) - r.moving) * k;
    }
  }
  function draw(t) {
    if (S.glyphDirty) numbers();
    if (!T || T.flat.w !== S.w || T.flat.h !== S.h) targets();
    const cam = camera(t), time = (t - S.t0) / 1000;
    inst.n = plates.n = 0;
    for (const r of S.rooms.values()) {
      const w = world(r.at, r.scale), flick = r.state === 'live' ? 1 + 0.05 * Math.sin(time * 9.1 + r.seed) + 0.04 * Math.sin(time * 23.7) : r.state === 'fail' ? 0.94 + 0.06 * Math.sin(time * 1.7 + r.seed) : r.state === 'next' ? 0.8 + 0.2 * Math.sin(time * 2.1) : 1;
      w[1] += r.hot * 0.1 * r.scale; r.w = w;
      pushInst(w, [r.scale, r.scale, r.scale], r.color, [r.light * flick, r.hot, r.open, r.variant], [S.glyphs.get(r.label) ?? 0, 0, r.flash, r.moving * 0.6]);
    }
    steelwork(pushInst, (pos, scale, kind) => pushPlate(pos, scale, [0, 0, 0], [0, 0, 0, 0], [0, kind, 0, 0]));
    gl.bindBuffer(gl.ARRAY_BUFFER, instBuf); gl.bufferData(gl.ARRAY_BUFFER, inst.data.subarray(0, inst.n * 17), gl.DYNAMIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, plateBuf); gl.bufferData(gl.ARRAY_BUFFER, plates.data.subarray(0, plates.n * 17), gl.DYNAMIC_DRAW);

    gl.bindFramebuffer(gl.FRAMEBUFFER, T.scene.fbo); gl.viewport(0, 0, S.w, S.h);
    gl.clearColor(BG[0], BG[1], BG[2], 0); gl.clearDepth(1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.disable(gl.BLEND);
    gl.useProgram(main.p);
    gl.uniformMatrix4fv(main.u.uVP, false, cam.vp); gl.uniform3fv(main.u.uEye, cam.eye); gl.uniform3fv(main.u.uBg, BG);
    gl.uniform2f(main.u.uFog, S.dist * 0.72, S.dist * 1.9); gl.uniform1f(main.u.uPower, S.power); gl.uniform1f(main.u.uDoor, DOOR.half); gl.uniform1f(main.u.uTime, time);
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D_ARRAY, wallTex); gl.uniform1i(main.u.uWall, 0);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D_ARRAY, glyphTex); gl.uniform1i(main.u.uGlyph, 1);
    // the reflection: the same rooms, upside down under the floor
    gl.uniform1f(main.u.uMirror, 1); gl.cullFace(gl.FRONT); gl.bindVertexArray(cubeVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, inst.n);
    // the floor over it: black plate that lets a little of the reflection through near the structure
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(floor.p); gl.uniformMatrix4fv(floor.u.uVP, false, cam.vp); gl.uniform3fv(floor.u.uBg, BG); gl.uniform1f(floor.u.uPitch, P()); gl.uniform2f(floor.u.uHalf, (S.frame.W - 1) / 2, (S.frame.D - 1) / 2);
    gl.bindVertexArray(quadVAO); gl.drawArrays(gl.TRIANGLES, 0, 6);
    // the bays painted on the floor, then the structure
    gl.clear(gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.enable(gl.CULL_FACE); gl.cullFace(gl.BACK);
    gl.useProgram(main.p); gl.uniform1f(main.u.uMirror, 0);
    const shell = Math.max(16, S.dist * (1 + 0.42 * ease(S.part)) * 1.25);
    gl.cullFace(gl.FRONT); gl.bindBuffer(gl.ARRAY_BUFFER, shellBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([S.at[0], shell / 2 - 0.1, S.at[2], shell * 2, shell, shell * 2, 0, 0, 0, 0, 0, 0, 0, 0, 5, 0, 0]), gl.DYNAMIC_DRAW);
    gl.bindVertexArray(shellVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, 1); gl.cullFace(gl.BACK);
    gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ZERO, gl.ONE); gl.depthMask(false);
    gl.bindVertexArray(plateVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, plates.n);
    gl.depthMask(true); gl.disable(gl.BLEND);
    gl.bindVertexArray(cubeVAO); gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, inst.n);
    // resolve, bloom, and out
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, T.scene.fbo); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, T.flat.fbo);
    gl.blitFramebuffer(0, 0, S.w, S.h, 0, 0, S.w, S.h, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.bindVertexArray(quadVAO); gl.activeTexture(gl.TEXTURE0);
    const pass = (prog, src, dst, set) => { gl.bindFramebuffer(gl.FRAMEBUFFER, dst ? dst.fbo : null); gl.viewport(0, 0, dst ? dst.w : S.w, dst ? dst.h : S.h); gl.useProgram(prog.p); gl.bindTexture(gl.TEXTURE_2D, src.tex); gl.uniform1i(prog.u.uTex, 0); set?.(); gl.drawArrays(gl.TRIANGLES, 0, 6); };
    pass(bright, T.flat, T.a1);
    const soften = (a, b, from) => { pass(blur, from, b, () => gl.uniform2f(blur.u.uStep, 1 / from.w, 0)); pass(blur, b, a, () => gl.uniform2f(blur.u.uStep, 0, 1 / b.h)); };
    soften(T.a1, T.b1, T.a1); soften(T.a2, T.b2, T.a1); soften(T.a3, T.b3, T.a2);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, S.w, S.h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.useProgram(fin.p);
    [T.flat, T.a1, T.a2, T.a3].forEach((x, i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, x.tex); gl.uniform1i(fin.u[['uScene', 'uB1', 'uB2', 'uB3'][i]], i); });
    gl.uniform1f(fin.u.uTime, still ? 0 : time); gl.uniform3fv(fin.u.uBg, BG);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    S.cam = cam;
  }
  function loop(t) {
    S.raf = requestAnimationFrame(loop);
    const dt = Math.min(64, t - (S.last || t)); S.last = t;
    if (!S.seen || S.dead || !S.frame || !S.w || gl.isContextLost()) return;
    step(t, dt);
    // at rest it draws every other frame: the sway is slow, and a phone's battery is not
    const busy = t < S.busyUntil || S.drag || S.to || Math.abs(S.vyaw) > 1e-5 || S.part !== S.partTo || S.kick > 0.02 || [...S.rooms.values()].some((r) => r.tw || r.flash > 0.02);
    S.skip = !busy && !S.skip; if (S.skip) return;
    try { draw(t); } catch (e) { S.dead = true; console.error(e); canvas.dispatchEvent(new CustomEvent('scenefail')); }
  }

  // ---- the pointer: turn it, point at a room, open one ----
  function pick(x, y) {
    const cam = S.cam; if (!cam) return null;
    const r = canvas.getBoundingClientRect(), nx = ((x - r.left) / r.width) * 2 - 1, ny = 1 - ((y - r.top) / r.height) * 2, th = Math.tan(FOV / 2);
    const dir = norm([0, 1, 2].map((i) => cam.v.f[i] + cam.v.r[i] * nx * th * (S.w / S.h) + cam.v.u[i] * ny * th));
    let best = null, bt = 1e9;
    for (const room of S.rooms.values()) {
      if (!room.w) continue;
      let t0 = 0, t1 = 1e9; const h = room.scale / 2;
      for (let i = 0; i < 3; i++) { const inv = 1 / (dir[i] || 1e-9); let a = (room.w[i] - h - cam.eye[i]) * inv, b = (room.w[i] + h - cam.eye[i]) * inv; if (a > b) [a, b] = [b, a]; t0 = Math.max(t0, a); t1 = Math.min(t1, b); }
      if (t0 <= t1 && t0 < bt) { bt = t0; best = room.id; }
    }
    return best;
  }
  const setHot = (id) => { if (id !== S.hot) { S.hot = id; canvas.style.cursor = id ? 'pointer' : ''; onHot?.(id); } };
  const on = (type, fn, opts) => { canvas.addEventListener(type, fn, opts); return () => canvas.removeEventListener(type, fn, opts); };
  const offs = [
    on('pointerdown', (e) => { if (e.button) return; S.drag = { x: e.clientX, y: e.clientY, yaw: S.yaw, pitch: S.pitch, moved: false, t: performance.now(), lx: e.clientX }; S.vyaw = 0; S.to = null; }),
    on('pointermove', (e) => {
      const d = S.drag;
      if (!d) { if (e.pointerType === 'mouse') setHot(pick(e.clientX, e.clientY)); return; }
      const dx = e.clientX - d.x, dy = e.clientY - d.y;
      if (!d.moved && Math.hypot(dx, dy) < 6) return;
      if (!d.moved) { d.moved = true; canvas.setPointerCapture?.(e.pointerId); canvas.classList.add('is-held'); }
      const now = performance.now(); S.vyaw = (-(e.clientX - d.lx) * 0.0052) / Math.max(8, now - d.t); d.lx = e.clientX; d.t = now;
      S.yaw = d.yaw - dx * 0.0052; S.pitch = Math.max(0.1, Math.min(1.12, d.pitch + dy * 0.004));
    }),
    on('pointerup', (e) => {
      const d = S.drag; S.drag = null; canvas.classList.remove('is-held');
      if (!d || d.moved) return;
      const id = pick(e.clientX, e.clientY);
      if (e.pointerType === 'mouse') { if (id) onOpen?.(id); }
      else if (id && S.hot === id) onOpen?.(id); else setHot(id);            // a finger points first, and opens on the second touch
    }),
    on('pointercancel', () => { S.drag = null; canvas.classList.remove('is-held'); }),
    on('pointerleave', (e) => { if (e.pointerType === 'mouse' && !S.drag) setHot(null); }),
    on('keydown', (e) => { if (e.key === 'ArrowLeft') S.vyaw = 0.0016; else if (e.key === 'ArrowRight') S.vyaw = -0.0016; else if (e.key === 'ArrowUp') S.pitch = Math.min(1.12, S.pitch + 0.08); else if (e.key === 'ArrowDown') S.pitch = Math.max(0.1, S.pitch - 0.08); else return; e.preventDefault(); }),
    on('webglcontextlost', (e) => { e.preventDefault(); }),
    on('webglcontextrestored', () => { try { build(); } catch { S.dead = true; canvas.dispatchEvent(new CustomEvent('scenefail')); } }),
  ];
  const size = () => { const r = canvas.getBoundingClientRect(); S.dpr = Math.min(2, devicePixelRatio || 1); const w = Math.max(2, Math.round(r.width * S.dpr)), h = Math.max(2, Math.round(r.height * S.dpr)); if (w !== S.w || h !== S.h) { S.w = canvas.width = w; S.h = canvas.height = h; fit(); S.dist = S.fitDist || S.dist; } };
  const ro = new ResizeObserver(size); ro.observe(canvas);
  const io = new IntersectionObserver((es) => { S.seen = es[0].isIntersecting; }); io.observe(canvas);
  document.fonts?.load?.('900 100px "Big Shoulders Display"').then(() => { S.glyphDirty = true; }).catch(() => {});

  try { build(); } catch (e) { console.error(e); return null; }
  size(); S.raf = requestAnimationFrame(loop);

  return {
    frame(f) { S.frame = f; S.distSet = false; fit(); },
    // the rooms that exist: [{id, label, kind}] with kind 'room', 'annex' or 'entrance'
    rooms(list) {
      const keep = new Set(list.map((r) => r.id));
      for (const id of [...S.rooms.keys()]) if (!keep.has(id)) S.rooms.delete(id);
      for (const r of list) {
        const was = S.rooms.get(r.id);
        if (was) { if (was.label !== r.label) { was.label = r.label; S.glyphDirty = true; } continue; }
        S.rooms.set(r.id, { id: r.id, label: r.label, at: [0, 0, 0], tw: null, state: 'off', color: [...LOOKS.off[0]], light: 0, open: 0, hot: 0, flash: 0, moving: 0, w: null,
          scale: r.kind === 'entrance' ? 0.6 : 1, variant: r.kind === 'room' ? hash(r.id) % VARIANTS : ANNEX_VARIANT, seed: (hash(r.id) % 628) / 100 });
        S.glyphDirty = true;
      }
    },
    place(id, at, ms = 0) { const r = S.rooms.get(id); if (!r) return; if (ms <= 0) { r.at = at.slice(); r.tw = null; } else r.tw = { from: r.at.slice(), to: at.slice(), t0: performance.now(), ms }; },
    thud(by = 1) { S.kick = Math.max(S.kick, by); S.kickAt = performance.now(); },
    look(id, state) { const r = S.rooms.get(id); if (r) r.state = state; },
    hot(id) { S.hot = id; },
    pulse(id, fail) { const r = S.rooms.get(id); if (r) r.flash = fail ? -1 : 1; },
    part(on) { S.partTo = on ? 1 : 0; },
    held(on) { S.powerTo = on ? 0.42 : 1; },
    home() { S.vyaw = 0; const turns = Math.round((S.yaw - S.home[0]) / (2 * Math.PI)); S.to = [S.home[0] + turns * 2 * Math.PI, S.home[1]]; },
    turn(by) { S.vyaw = 0; S.to = [(S.to ? S.to[0] : S.yaw) + by, S.pitch]; },
    get ok() { return !S.dead; },
    destroy() { cancelAnimationFrame(S.raf); offs.forEach((f) => f()); ro.disconnect(); io.disconnect(); gl.getExtension('WEBGL_lose_context')?.loseContext(); },
  };
}
