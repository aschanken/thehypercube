// The tape as a fingerprint: one mark per action. Lane and colour by kind, length by duration, a notch
// (the lower half in the fail colour) for a non-zero exit, and a probe flag above the lanes for every test
// run. Returns an SVG string; colours come from CSS (.k-explore ... .tp-notch). Dependency-free: the app
// imports it and report/build.py inlines it into the self-contained report page.
//   tape: [[t, dur, kind, exit, held?], ...]   held is 1 or 0 on test runs: what the runner's own summary said
export const TAPE_LANES = ['explore', 'edit', 'run', 'test', 'build', 'other'];
export const laneOf = (k) => (k === 'install' ? 'build' : TAPE_LANES.includes(k) ? k : 'other');
export function tapeSVG(tape, { span, laneH = 3, probes = true, minW = 3.2 } = {}) {
  const end = tape.length ? Math.max(...tape.map((m) => m[0] + m[1])) : 0;
  span = span || end * 1.02 || 1;
  const gap = 1, top = probes ? laneH + 2 : 0, H = top + 6 * (laneH + gap) - gap;
  const r = (cls, x, y, w, h) => `<rect class="${cls}" x="${x.toFixed(1)}" y="${y}" width="${w.toFixed(1)}" height="${h}"/>`;
  let s = '';
  for (let i = 0; i < 6; i++) s += r('tp-lane', 0, top + i * (laneH + gap) + laneH / 2 - 0.25, 1000, 0.5);
  for (const [t, d, k, x, held] of tape) {
    const ln = laneOf(k), y = top + TAPE_LANES.indexOf(ln) * (laneH + gap), X = (t / span) * 1000, w = Math.max(minW, (d / span) * 1000);
    if (x) s += r(`tp-m k-${ln}`, X, y, w, laneH / 2) + r('tp-notch', X, y + laneH / 2, w, laneH / 2);
    else s += r(`tp-m k-${ln}`, X, y, w, laneH);
    if (probes && k === 'test') s += r(`tp-probe ${(held != null ? !held : !!x) ? 'is-fail' : 'is-pass'}`, X, 0, Math.max(w, minW * 1.6), laneH);
  }
  return `<svg class="tp" viewBox="0 0 1000 ${H}" preserveAspectRatio="none" height="${H}" width="100%" shape-rendering="crispEdges" aria-hidden="true">${s}</svg>`;
}
