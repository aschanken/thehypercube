// The live tape: a strip that fills left to right as the subject works. One mark per action in its kind's
// lane, length by duration, a notch for a non-zero exit, probe flags above, and gaps where the model is
// thinking. Underneath runs the ghost: the best earlier attempt at this room, on the same time scale.
// Canvas, repainted per frame while live; a few hundred rects, so it holds at 64x replay.
import { html, cx, useRef, useEffect, useState } from '../lib/h.js';
import { LANES, LANE_NAME, lane, clockStr, score } from '../lib/fmt.js';

const css = (el, name) => getComputedStyle(el).getPropertyValue(name).trim();

export function LiveTape({ store }) {
  const wrap = useRef(), cv = useRef(), view = useRef({ span: 120 }), [tip, setTip] = useState(null);
  store.version.value;
  const ghost = store.ghost;

  useEffect(() => {
    const c = cv.current, ctx = c.getContext('2d');
    let raf = 0, W = 0, H = 0, col = null, dead = false;
    const size = () => { const r = c.getBoundingClientRect(), d = Math.min(2, devicePixelRatio || 1); W = r.width; H = r.height; c.width = Math.round(W * d); c.height = Math.round(H * d); ctx.setTransform(d, 0, 0, d, 0, 0); col = null; };
    const ro = new ResizeObserver(size); ro.observe(c); size();
    const colours = () => (col = { ...Object.fromEntries(LANES.map((l) => [l, css(c, `--k-${l}`)])), fail: css(c, '--fail'), pass: css(c, '--pass'), ink: css(c, '--ink'), ink3: css(c, '--ink-3'), seam: css(c, '--seam'), lamp: css(c, '--lamp'), ghost: css(c, '--ink-3'), bg: css(c, '--panel') });
    const draw = () => {
      if (dead) return;
      raf = requestAnimationFrame(draw);
      if (!W) return;
      if (!col) colours();
      const now = store.now(), g = store.ghost, phone = W < 520;
      const target = Math.max(90, now * 1.12, g ? g.agent_s * 1.06 : 0, ...(store.ended && store.actions.length ? [store.actions[store.actions.length - 1].t * 1.05] : []));
      const v = view.current; v.span += (target - v.span) * (Math.abs(target - v.span) > v.span * 0.5 ? 1 : 0.12);
      const span = v.span, x = (t) => (t / span) * W;
      // lanes grow with the strip: beside the console the tape has room, and uses it
      const glh = phone ? 3 : 4, ghostH = 6 * (glh + 2), top = 14, room = H - top - 12 - ghostH - 18;
      const gap = room > 150 ? 5 : 3, lh = Math.max(phone ? 7 : 9, Math.min(26, Math.floor(room / 6) - gap)), liveH = 6 * (lh + gap), gy = top + liveH + 12;
      if (v.lh !== lh) { v.lh = lh; wrap.current?.style.setProperty('--lane', `${lh + gap}px`); }
      v.geom = { top, lh, gap, span, W };
      ctx.clearRect(0, 0, W, H);
      // minute rules
      const step = span > 1500 ? 300 : span > 600 ? 120 : 60;
      ctx.font = '10px "JetBrains Mono", monospace'; ctx.textBaseline = 'alphabetic';
      for (let t = 0; t <= span; t += step) { ctx.fillStyle = col.seam; ctx.fillRect(Math.round(x(t)), top - 4, 1, H - top - 10); ctx.fillStyle = col.ink3; ctx.fillText(t ? `${t / 60}m` : '0', x(t) + 3, H - 2); }
      // lane guides
      ctx.fillStyle = col.seam;
      for (let i = 0; i < 6; i++) ctx.fillRect(0, top + i * (lh + gap) + lh / 2, W, 1);
      // the ghost, underneath
      if (g) {
        ctx.globalAlpha = 0.55;
        for (const [t, d, k, ex] of g.tape) { const y = gy + LANES.indexOf(lane(k)) * (glh + 2); ctx.fillStyle = col.ghost; ctx.fillRect(x(t), y, Math.max(1.5, x(d)), ex ? glh / 2 : glh); }
        ctx.globalAlpha = 1;
        const gx = x(g.agent_s);
        ctx.fillStyle = g.passed ? col.pass : col.fail; ctx.fillRect(gx, gy - 3, 2, ghostH + 4);
        if (now < g.agent_s) { ctx.fillStyle = col.bg; ctx.globalAlpha = 0.6; ctx.fillRect(x(now) + 1, gy - 2, Math.max(0, gx - x(now) - 1), ghostH + 2); ctx.globalAlpha = 1; }
      }
      // the live tape
      for (const a of store.actions) {
        const li = LANES.indexOf(a.lane), y = top + li * (lh + gap), d = a.running ? Math.max(0, now - a.t) : a.dur, w = Math.max(2, x(d)), X = x(a.t);
        ctx.fillStyle = col[a.lane];
        if (a.running) { ctx.globalAlpha = 0.55 + 0.35 * Math.sin(performance.now() / 160); ctx.fillRect(X, y, w, lh); ctx.globalAlpha = 1; continue; }
        if (a.exit) { ctx.fillRect(X, y, w, lh / 2); ctx.fillStyle = col.fail; ctx.fillRect(X, y + lh / 2, w, lh / 2); } else ctx.fillRect(X, y, w, lh);
        if (a.kind === 'test') { const bad = a.held != null ? !a.held : !!a.exit; ctx.fillStyle = bad ? col.fail : col.pass; const s = 7; if (bad) { ctx.fillRect(X, 2, s, s); ctx.fillStyle = col.bg; ctx.fillRect(X + 2, 4, s - 4, s - 4); } else ctx.fillRect(X, 2, s, s); }
      }
      // what the attempt kept, once it is read (the Diagnostics tab): the harness's phases as bands along the top
      // edge, and each call to the model as a line under the lanes, dark until its first token arrived
      const dg = store.diag;
      if (dg?.phases?.agent) dg.phases.agent.forEach((p, i) => { if (p.start == null) return; const X = x(p.start), w = Math.max(1, x((p.end ?? now) - p.start) - 1); ctx.fillStyle = i % 2 ? col.ink3 : col.ink; ctx.globalAlpha = i % 2 ? 0.55 : 0.8; ctx.fillRect(X, top - 9, w, 3); ctx.globalAlpha = 1; });
      if (dg?.model?.list) for (const m of dg.model.list) { if (m.t == null || m.latency_s == null) continue; const X = x(m.t), w = Math.max(1, x(m.latency_s)), y = top + liveH + 2; ctx.fillStyle = m.error ? col.fail : col.ink3; ctx.globalAlpha = m.error ? 1 : 0.45; ctx.fillRect(X, y, w, 3); ctx.globalAlpha = 1; if (m.ttft_s != null && !m.error) { ctx.fillStyle = col.ink; ctx.fillRect(X, y, Math.max(1, x(m.ttft_s)), 3); } }
      // tripwires
      for (const w of store.tripwires) { ctx.fillStyle = w.severity === 'alarm' ? col.fail : col.lamp; const X = x(w.t); ctx.fillRect(X, top - 4, 2, liveH + 6); ctx.beginPath(); ctx.moveTo(X - 4, 0); ctx.lineTo(X + 6, 0); ctx.lineTo(X + 1, 7); ctx.fill(); }
      // the head
      if (store.phase === 'agent' || now > 0) { const X = Math.min(W - 1, x(now)); ctx.fillStyle = col.ink; ctx.fillRect(X, 0, 1.5, gy + ghostH); }
      // the console's cursor: where the screen beside the tape is looking (a finished run, scrubbed by hand)
      if (store.inspect != null) { const X = Math.max(1, Math.min(W - 1, x(store.inspect))); ctx.fillStyle = col.lamp; ctx.fillRect(X - 1, 0, 2, gy + ghostH); ctx.fillRect(X - 5, 0, 10, 4); ctx.fillStyle = col.ink; ctx.fillRect(X - 1, 4, 2, 2); }
    };
    draw();
    return () => { dead = true; cancelAnimationFrame(raf); ro.disconnect(); };
  }, [store]);

  const hover = (e) => {
    const g = view.current.geom; if (!g) return;
    const r = cv.current.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top, t = (mx / g.W) * g.span;
    let best = null, bd = 6 / g.W * g.span;
    for (const a of store.actions) { const d = t < a.t ? a.t - t : t > a.t + (a.dur || 0) ? t - a.t - (a.dur || 0) : 0; const ly = g.top + LANES.indexOf(a.lane) * (g.lh + g.gap); if (d <= bd && my >= ly - 4 && my <= ly + g.lh + 4) { best = a; bd = d; } }
    setTip(best ? { a: best, x: Math.min(mx, g.W - 260), y: my } : null);
  };
  // dragging along the tape moves the console (when a console is bound to this run)
  const scrubTo = (e) => { const g = view.current.geom; if (!g || !store.scrub) return; const r = cv.current.getBoundingClientRect(); store.scrub(Math.max(0, ((e.clientX - r.left) / g.W) * g.span)); };
  const down = (e) => { if (!store.scrub) return; cv.current.setPointerCapture(e.pointerId); scrubTo(e); };
  const drag = (e) => { hover(e); if (store.scrub && cv.current.hasPointerCapture(e.pointerId)) scrubTo(e); };
  const now = store.now();
  const verdict = ghost && (store.ended || store.phase === 'grade' || store.phase === 'done'
    ? `${ghost.label} needed ${clockStr(ghost.agent_s)}; this run took ${clockStr(now)}`
    : now > ghost.agent_s ? `behind ${ghost.label} by ${clockStr(now - ghost.agent_s)}` : `${ghost.label} was out at ${clockStr(ghost.agent_s)}: ${clockStr(ghost.agent_s - now)} to match`);
  return html`<div class="livetape" ref=${wrap}>
    <div class="livetape-lanes" aria-hidden="true"><span class="is-probe">probes</span>${LANES.map((l) => html`<span><i class=${`k-${l}`}></i>${LANE_NAME[l]}</span>`)}
      ${ghost && html`<span class="livetape-ghostlabel">ghost</span>`}</div>
    <div class="livetape-strip">
      <canvas ref=${cv} class=${cx(store.scrub && 'is-scrub')} onPointerMove=${drag} onPointerDown=${down} onMouseLeave=${() => setTip(null)} role="img" aria-label=${`Tape of ${store.actions.length} actions so far`}></canvas>
      ${tip && html`<div class="tape-tip" style=${`left:${Math.max(0, tip.x)}px;top:${tip.y + 14}px`}><b>${clockStr(tip.a.t)}</b> ${LANE_NAME[tip.a.lane]} ${tip.a.dur != null ? `· ${tip.a.dur}s` : '· running'} ${tip.a.exit ? `· exit ${tip.a.exit}` : ''}<code>${tip.a.cmd}</code></div>`}
    </div>
    ${ghost && html`<div class="livetape-foot"><span class=${cx('lamp', ghost.passed ? 'lamp--pass' : 'lamp--fail')}></span><span>Parallel timeline: <b>${ghost.label}</b>, ${ghost.passed ? 'cleared' : 'sealed'} at ${score(ghost.score)}</span><span class="livetape-verdict">${verdict}</span></div>`}
  </div>`;
}
