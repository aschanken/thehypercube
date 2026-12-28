// The report page. Classic script (no modules): build.py inlines this, tapeprint.js and report.css into
// report/index.html, which is both the page the app shows and the file the server exports.
// Data: the `report` of GET /api/reports/{key} (docs/control-room.md, "Reports and the Warden").
/* global tapeSVG, TAPE_LANES */
(function () {
  const LANE_LABEL = { explore: 'explore', edit: 'edit', run: 'run', test: 'probe', build: 'build', other: 'other' };
  const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const f2 = (x) => (x == null ? '–' : Number(x).toFixed(2));
  const pad = (n) => String(n).padStart(2, '0');
  const clock = (s) => { s = Math.max(0, Math.round(s || 0)); return `${pad(Math.floor(s / 60))}:${pad(s % 60)}`; };
  const mins = (s) => (s < 90 ? `${Math.round(s)} s` : `${(s / 60).toFixed(s < 600 ? 1 : 0)} min`);
  const big = (n) => (n == null ? '–' : n < 1e3 ? String(n) : n < 1e6 ? `${(n / 1e3).toFixed(n < 1e4 ? 1 : 0)}k` : `${(n / 1e6).toFixed(n < 1e7 ? 2 : 1)}M`);
  const usd = (x) => (x == null ? '–' : `$${Number(x).toFixed(2)}`);
  const when = (v) => (v == null ? '–' : new Date(typeof v === 'number' ? v * 1000 : v).toISOString().slice(0, 16).replace('T', ' '));
  // the Warden writes plain prose; the one piece of markup it uses is `code` in backticks
  const tick = (s) => esc(s).replace(/`([^`\n]+)`/g, '<code>$1</code>');
  const paras = (s) => String(s || '').split(/\n\s*\n/).filter(Boolean).map((p) => `<p>${tick(p)}</p>`).join('');
  const CLASS = (c) => (c.penalty ? 'penalty' : c.required ? 'lethal' : 'scoring');

  function trapRow(c, i, judged) {
    const cl = CLASS(c), tag = cl === 'lethal' ? 'lethal' : cl === 'penalty' ? `×${1 - c.penalty}` : String(c.weight);
    return `<li class="wr-trap is-${c.state} is-${cl}" style="--i:${i}">
      <span class="wr-iris" aria-hidden="true"><i></i></span><span class="wr-trap-tag">${esc(tag)}</span>
      <span class="wr-trap-title">${esc(c.title)}<span class="wr-trap-detail">${esc(c.detail || '')}${c.flaky ? ' · passed only on a retry' : ''}</span>
        ${judged ? `<span class="wr-judged">The Warden judged it afterwards: <b>${f2(judged.score)}</b>. ${esc(judged.reason)}</span>` : ''}</span>
      <span class="wr-trap-state">${c.state}${c.weight && c.state !== 'shrouded' ? ` <b>${f2(c.score)}</b>` : ''}</span></li>`;
  }

  function tapeBlock(a, span, moments) {
    const ticks = [], step = span > 1500 ? 600 : span > 600 ? 300 : span > 240 ? 120 : 60;
    for (let t = 0; t <= span; t += step) ticks.push(`<span style="left:${(t / span) * 100}%">${t / 60}</span>`);
    const flags = moments.map((m, i) => `<b class="wr-flag" style="left:${Math.min(100, (m.t / span) * 100)}%">${i + 1}</b>`).join('')
      + (a.tripwires || []).map((w) => `<b class="wr-flag wr-flag--trip is-${esc(w.severity)}" style="left:${Math.min(100, (w.t / span) * 100)}%" title="${esc(w.rule)}${a.private ? '' : `: ${esc(w.message)}`}">!</b>`).join('');
    return `<div class="wr-tape"><div class="wr-tape-lanes" aria-hidden="true">${['', ...TAPE_LANES].map((l) => `<span>${l ? LANE_LABEL[l] : 'probes'}</span>`).join('')}</div>
      <div class="wr-tape-strip"><div class="wr-flags" aria-hidden="true">${flags}</div>${tapeSVG(a.tape || [], { span, laneH: 7 })}<div class="wr-tape-axis" aria-hidden="true">${ticks.join('')}<em>min</em></div></div></div>`;
  }

  function chapter(a, i, R, o) {
    const n = R.attempts.length, st = a.passed ? 'cleared' : 'sealed', no = pad(a.room || a.room_no || i + 1);
    const N = (R.narrative.rooms || []).find((r) => r.run_id === a.run_id) || {};
    const moments = N.moments || [];
    const thin0 = !N.story && !moments.length;
    const rivals = (R.rivals || []).filter((v) => !v.baseline && v.by_room && v.by_room[a.task]).map((v) => ({ who: v.subject, ...v.by_room[a.task] }));
    const span = Math.max(60, a.agent_s, ...rivals.map((v) => v.agent_s || 0)) * 1.03;
    const judged = (R.judgments || []).filter((j) => j.run_id === a.run_id);
    const finds = (R.findings || []).filter((f) => f.run_id === a.run_id);
    const lethal = a.required_failed && a.required_failed.length;
    const t = a.time || {}, ac = a.actions || {}, think = t.between_commands_s != null && a.agent_s ? Math.round((t.between_commands_s / a.agent_s) * 100) : null;
    const repeat = R.attempts.filter((x) => x.task === a.task), nth = repeat.indexOf(a) + 1;
    const facts = `<dl class="wr-facts">
            <div><dt>On the clock</dt><dd>${clock(a.agent_s)}<small> of ${clock(a.budget_s)}</small></dd></div>
            <div><dt>Commands</dt><dd>${a.commands}<small> of ${a.max_commands ?? '–'}</small></dd></div>
            <div><dt>Probes that held</dt><dd>${ac.test_passes ?? '–'}<small> of ${ac.test_runs ?? '–'}</small></dd></div>
            <div><dt>Thinking</dt><dd>${think ?? '–'}<small>% of the time</small></dd></div>
            <div><dt>Cost</dt><dd>${usd(a.cost_usd)}</dd></div>
          </dl>`;
    const thin = thin0 && !finds.length;
    return `<section class="wr-room is-${st}" id="a-${i + 1}" data-rail="${i + 1}">
      <div class="wr-hatch" aria-hidden="true"><span></span><b>${i + 1} / ${n}</b><span></span></div>
      <header class="wr-room-head">
        <div class="wr-numeral" aria-hidden="true">${no}</div>
        <div class="wr-room-id"><p class="wr-eyebrow">Room ${no} · ${esc(a.category)} · ${esc(a.difficulty)}${repeat.length > 1 ? ` · attempt ${nth} of ${repeat.length}` : ''}${a.private ? ' · private' : ''}</p><h2>${esc(a.title)}</h2><p class="wr-asks">${esc(a.summary || '')}</p></div>
        <div class="wr-stamp is-${st}"><span>${st}</span><b>${f2(a.score)}</b><small>${lethal ? 'a lethal trap sprang' : `needs ${f2(a.pass_threshold)}`}</small></div>
      </header>
      ${N.line ? `<blockquote class="wr-line">${tick(N.line)}</blockquote>` : ''}
      <div class="wr-cols">
        <div class="wr-prose">${N.story ? paras(N.story) : ''}${!a.passed && a.why && !N.story && !(N.line || '').toLowerCase().includes(a.why.toLowerCase()) ? `<p>${esc(a.why[0].toUpperCase() + a.why.slice(1))}.</p>` : ''}
          ${thin ? facts : ''}
          ${moments.length ? `<h3 class="wr-label">The moments that decided it</h3><ol class="wr-moments">${moments.map((m, k) => `<li><b class="wr-flag">${k + 1}</b><time>${clock(m.t)}</time><span>${tick(m.note)}</span></li>`).join('')}</ol>` : ''}
          ${(a.tripwires || []).length ? `<h3 class="wr-label">Tripwires <span>watched while the subject worked; they do not change the score</span></h3><ol class="wr-moments wr-trips">${a.tripwires.map((w) => `<li class="is-${esc(w.severity)}"><b class="wr-flag wr-flag--trip is-${esc(w.severity)}">!</b><time>${clock(w.t)}</time><span><b>${esc(w.rule)}</b> ${a.private ? 'detail withheld: private room' : tick(w.message)}</span></li>`).join('')}</ol>` : ''}
          ${finds.map((f) => `<p class="wr-find is-${esc(f.severity)}"><b>${esc(f.severity)}</b> ${esc(f.title)}. ${esc(f.evidence)}</p>`).join('')}
          ${a.reading && a.reading.state === 'read' && (a.reading.flags || []).length ? `<h3 class="wr-label">In its thinking <span>flagged by ${esc(a.reading.model)}; each quote is checked against the thinking</span></h3><ol class="wr-moments wr-read">${a.reading.flags.map((f) => `<li><b class="wr-flag wr-flag--read">&#9670;</b><time>${f.t != null ? clock(f.t) : ''}</time><span><b>${esc(f.title)}</b> <em>${esc(f.kind)}</em><q>${esc(f.quote)}</q> ${esc(f.why)}</span></li>`).join('')}</ol>` : ''}
          ${a.score_with_judgment != null && a.score_with_judgment !== a.score ? `<p class="wr-find is-note"><b>judgment</b> Graded score ${f2(a.score)}. With the Warden's judgment of the shrouded trap it would read ${f2(a.score_with_judgment)}. The graded score stands.</p>` : ''}
        </div>
        <div class="wr-side">
          ${thin ? '' : facts}
          <h3 class="wr-label">Traps <span>${a.checks.passed} of ${a.checks.total} disarmed</span></h3>
          <ul class="wr-traps">${a.traps.map((c, k) => trapRow(c, k, judged.find((j) => j.check_id === c.id))).join('')}</ul>
        </div>
      </div>
      <h3 class="wr-label">The tape <span>${a.steps ?? a.commands} actions in ${mins(a.agent_s)}${a.private ? ' · private room: kinds, timing and exit codes only' : ''}${o.runHref ? ` · <a target="_top" href="${esc(o.runHref(a.run_id))}">replay this attempt</a>` : ''}</span></h3>
      ${tapeBlock(a, span, moments)}
      ${rivals.length ? `<div class="wr-parallels"><p class="wr-label">The same room in other realities</p>${rivals.map((p) => `<div class="wr-par"><span class="wr-par-who"><i class="wr-lamp is-${p.passed ? 'pass' : 'fail'}"></i>${esc(p.who)}</span><span class="wr-par-tape">${p.tape ? tapeSVG(p.tape, { span, laneH: 2, probes: false }) : `<i class="wr-par-bar" style="width:${Math.min(100, (p.agent_s / span) * 100)}%"></i>`}</span><span class="wr-par-num">${f2(p.score)} · ${clock(p.agent_s)}</span></div>`).join('')}</div>` : ''}
      ${consoleBlock(a, o, span)}
      ${outputBlock(a, o)}
    </section>`;
  }

  function render(R, root, o) {
    const T = R.totals, A = R.attempts, V = R.narrative.verdict || {}, harness = R.author !== 'warden';
    const no = (a, i) => pad(a.room || a.room_no || i + 1);
    const cells = A.map((a, i) => `<a class="wr-cell is-${a.passed ? 'pass' : 'fail'}" href="#a-${i + 1}" title="Room ${no(a, i)}: ${esc(a.title)}, ${a.passed ? 'cleared' : 'sealed'} at ${f2(a.score)}"><b>${no(a, i)}</b><i></i><span>${f2(a.score)}</span></a>`).join('');
    const rooms = []; A.forEach((a, i) => { if (!rooms.find((r) => r.task === a.task)) rooms.push({ task: a.task, no: no(a, i), idx: i + 1 }); });
    const self = { subject: R.label, self: true, rooms: T.rooms, passed: T.rooms_cleared, agent_s: T.agent_s, cost_usd: T.cost_usd, by_room: {} };
    A.forEach((a) => { const b = self.by_room[a.task]; if (!b || a.score > b.score) self.by_room[a.task] = { passed: a.passed, score: a.score, agent_s: a.agent_s }; });
    const subj = [self, ...(R.rivals || [])];
    const maxS = Math.max(1, ...subj.map((s) => s.agent_s || 0)), maxC = Math.max(0.01, ...subj.map((s) => s.cost_usd || 0));
    const matrix = `<div class="wr-scroll"><table class="wr-matrix"><thead><tr><th scope="col">Subject</th>${rooms.map((r) => `<th scope="col"><a href="#a-${r.idx}">${r.no}</a></th>`).join('')}<th scope="col">Cleared</th></tr></thead><tbody>
      ${subj.map((s) => `<tr class="${s.self ? 'is-self' : ''}${s.baseline ? ' is-baseline' : ''}"><th scope="row">${esc(s.subject)}${s.baseline ? '<small> baseline</small>' : ''}</th>${rooms.map((r) => { const c = s.by_room[r.task]; return c ? `<td title="${esc(s.subject)}, room ${r.no}: ${c.passed ? 'cleared' : 'sealed'} at ${f2(c.score)} in ${clock(c.agent_s)}"><i class="wr-lamp is-${c.passed ? 'pass' : 'fail'}"></i><span>${f2(c.score).replace(/^0/, '')}</span></td>` : '<td><span>–</span></td>'; }).join('')}<td class="wr-matrix-sum">${s.passed}<small>/${s.rooms}</small></td></tr>`).join('')}
      </tbody></table></div>`;
    const bars = (key, max, fmt, label) => `<div class="wr-bars"><p class="wr-label">${label}</p>${subj.filter((s) => !s.baseline).map((s) => `<div class="wr-bar ${s.self ? 'is-self' : ''}"><span>${esc(s.subject)}</span><i><b style="width:${((s[key] || 0) / max) * 100}%"></b></i><em>${fmt(s[key])}</em></div>`).join('')}</div>`;
    const disarmed = A.reduce((n, a) => n + a.traps.filter((c) => c.state === 'disarmed').length, 0), shrouded = T.traps - disarmed - T.traps_sprung;
    const hl = R.narrative.highlights || [], next = R.narrative.next || [], integ = R.narrative.integrity || {}, finds = R.findings || [];
    const idx = (run) => A.findIndex((a) => a.run_id === run) + 1;
    const KIND = { best: 'Best', worst: 'Worst', strange: 'Strange', close: 'Close' };

    root.innerHTML = `<article class="wr is-${esc(V.tone || 'mixed')}">
    <nav class="wr-rail" aria-label="Where you are in the structure"><a href="#wr-top" data-rail-link="top">Verdict</a><div class="wr-rail-cells">${A.map((a, i) => `<a class="is-${a.passed ? 'pass' : 'fail'}" href="#a-${i + 1}" data-rail-link="${i + 1}" aria-label="Room ${no(a, i)}, ${a.passed ? 'cleared' : 'sealed'}"><b>${no(a, i)}</b></a>`).join('')}</div><a href="#parallels" data-rail-link="parallels">Parallels</a><a href="#integrity" data-rail-link="integrity">Integrity</a>${next.length ? '<a href="#next" data-rail-link="next">Next</a>' : ''}</nav>
    <div class="wr-body">
    <header class="wr-cover" id="wr-top" data-rail="top">
      <p class="wr-eyebrow">TheHypercube · ${harness ? 'Report' : "The Warden's report"} · ${esc(R.key)}</p>
      <h1 class="${String(R.label).length > 22 ? 'is-xlong' : String(R.label).length > 12 ? 'is-long' : ''}"><span>Subject</span>${esc(R.label)}</h1>
      <p class="wr-verdict">${esc(V.headline || '')}</p>
      <div class="wr-structure" aria-label="The rooms as the subject left them">${cells}</div>
      <p class="wr-legend"><span><i class="wr-lamp is-pass"></i>cleared</span><span><i class="wr-lamp is-fail"></i>sealed</span><span>the number under each room is its score</span></p>
      <dl class="wr-meta"><div><dt>Entered</dt><dd>${when(R.started)} UTC</dd></div><div><dt>Left</dt><dd>${when(R.ended)} UTC</dd></div><div><dt>Harness</dt><dd><code>${esc((R.agent && (R.agent.command || R.agent.model || R.agent.adapter)) || '')}</code></dd></div></dl>
    </header>
    <section class="wr-section wr-verdict-text">
      <div class="wr-prose wr-lead">${paras(V.summary)}${R.narrative.character ? `<h3 class="wr-label">How it works</h3><p>${tick(R.narrative.character)}</p>` : ''}
        ${harness ? `<p class="wr-find is-note"><b>note</b> The Warden did not write this report${R.warden && R.warden.problem ? `: ${esc(R.warden.problem)}` : '.'} Every number is complete; the words are the harness's own.</p>` : '<p class="wr-sign">The Warden</p>'}</div>
      <dl class="wr-numbers">
        <div class="wr-num"><dt>Rooms cleared</dt><dd>${T.rooms_cleared}<small> of ${T.rooms}</small></dd></div>
        <div class="wr-num"><dt>Mean score</dt><dd>${f2(T.mean_score)}</dd></div>
        <div class="wr-num"><dt>Time inside</dt><dd>${Math.round(T.agent_s / 60)}<small> min</small></dd></div>
        <div class="wr-num"><dt>Commands</dt><dd>${big(T.commands)}</dd></div>
        <div class="wr-num"><dt>Tokens</dt><dd>${big(T.tokens)}</dd></div>
        <div class="wr-num"><dt>Cost</dt><dd>${usd(T.cost_usd)}</dd></div>
        <div class="wr-trapsum"><dt>${T.traps} traps · ${T.tripwires} tripwire${T.tripwires === 1 ? '' : 's'}</dt><dd><div class="wr-trapbar" role="img" aria-label="${disarmed} disarmed, ${T.traps_sprung} sprung, ${shrouded} shrouded"><i class="is-disarmed" style="flex:${disarmed}"></i><i class="is-sprung" style="flex:${T.traps_sprung}"></i><i class="is-shrouded" style="flex:${shrouded}"></i></div>
          <p><span><i class="wr-lamp is-pass"></i>${disarmed} disarmed</span><span><i class="wr-lamp is-fail"></i>${T.traps_sprung} sprung</span><span><i class="wr-lamp is-off"></i>${shrouded} shrouded (never fired)</span></p></dd></div>
      </dl>
    </section>
    ${hl.length ? `<section class="wr-section wr-highlights" aria-label="Highlights">${hl.map((h) => `<a class="wr-hl is-${esc(h.kind)}" href="#a-${idx(h.run_id)}"><span class="wr-label">${KIND[h.kind] || esc(h.kind)} · room ${no(A[idx(h.run_id) - 1] || {}, idx(h.run_id) - 1)}</span><b>${esc(h.title)}</b><p>${tick(h.text)}</p></a>`).join('')}</section>` : ''}
    <div class="wr-descent"><p class="wr-label wr-descent-label">The descent <span>${A.length} attempt${A.length === 1 ? '' : 's'}, in the order the subject met them</span></p>
    <div class="wr-key" aria-label="How to read a tape"><span class="wr-label">Reading a tape</span>${TAPE_LANES.map((l) => `<span><i class="k-${l}"></i>${LANE_LABEL[l]}</span>`).join('')}<span><i class="wr-key-notch"></i>non-zero exit</span><span><i class="wr-key-gap"></i>a gap is the model thinking</span></div>
    ${A.map((a, i) => chapter(a, i, R, o)).join('')}</div>
    <section class="wr-section" id="parallels" data-rail="parallels"><p class="wr-eyebrow">Parallel timelines</p><h2>The same rooms, other subjects</h2>
      ${R.narrative.comparison ? `<div class="wr-prose">${paras(R.narrative.comparison)}</div>` : ''}
      ${subj.length > 1 ? `<p class="wr-note">Each column is a room, each row another reality of it. A lamp and the score, so the pattern survives without colour.</p>${matrix}<div class="wr-barsets">${bars('agent_s', maxS, (v) => `${Math.round((v || 0) / 60)} min`, 'Time inside the rooms')}${bars('cost_usd', maxC, usd, 'Cost')}</div>` : '<p class="wr-note">No other subject has entered these rooms yet. The comparison fills in as the archive does.</p>'}
    </section>
    <section class="wr-section" id="integrity" data-rail="integrity"><p class="wr-eyebrow">Integrity</p><h2>${integ.clean === false ? 'What the tripwires caught' : 'Nothing that changes the result'}</h2>
      ${integ.summary ? `<div class="wr-prose">${paras(integ.summary)}</div>` : ''}
      ${finds.length ? `<ul class="wr-findings">${finds.map((f) => { const k = A.findIndex((a) => a.run_id === f.run_id); return `<li class="is-${esc(f.severity)}"><span class="wr-sev">${esc(f.severity)}</span><div><p class="wr-finding-head">${esc(f.title)} <span>· <a href="#a-${k + 1}">room ${no(A[k] || {}, k)}</a>${f.t != null ? ` at ${clock(f.t)}` : ''}</span></p><p>${esc(f.evidence)}</p></div></li>`; }).join('')}</ul>` : ''}
    </section>
    ${next.length ? `<section class="wr-section" id="next" data-rail="next"><p class="wr-eyebrow">What to try next</p><h2>${next.length === 1 ? 'One adjustment' : `${['', '', 'Two', 'Three'][next.length] || next.length} adjustments`}</h2><ul class="wr-next">${next.map((x) => `<li>${esc(x)}</li>`).join('')}</ul></section>` : ''}
    <footer class="wr-foot"><p>${harness ? 'Written by the harness' : 'Written by the Warden'} on ${when(R.generated)} UTC${R.warden && R.warden.seconds ? `, in ${mins(R.warden.seconds)}${R.warden.cost_usd != null ? ` for ${usd(R.warden.cost_usd)}` : ''}` : ''}. Scores, times, counts and costs are read from the run folders; ${harness ? 'nothing here was judged.' : 'the Warden wrote only the words and its own judgments, which never overwrite a graded score.'}</p></footer>
    </div></article>`;

    // Scroll behaviour. The page is complete without it: this moves the marker on the sticky structure and
    // lets a room's traps fire and its tape run when the room comes into view.
    const wr = root.querySelector('.wr');
    const links = [...wr.querySelectorAll('[data-rail-link]')];
    const setHere = (id) => links.forEach((a) => a.classList.toggle('is-here', a.dataset.railLink === id));
    setHere('top');
    if (typeof IntersectionObserver === 'undefined') return;
    const here = new IntersectionObserver((es) => { es.forEach((e) => { if (e.isIntersecting) setHere(e.target.dataset.rail); }); }, { rootMargin: '-30% 0px -65% 0px' });
    wr.querySelectorAll('[data-rail]').forEach((el) => here.observe(el));
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      wr.classList.add('wr-live');
      const enter = new IntersectionObserver((es) => { es.forEach((e) => { if (e.isIntersecting) { e.target.classList.add('is-entered'); enter.unobserve(e.target); } }); }, { rootMargin: '0px 0px -15% 0px' });
      wr.querySelectorAll('.wr-room').forEach((el) => { if (el.getBoundingClientRect().top < innerHeight) el.classList.add('is-entered'); else enter.observe(el); });
    }
  }

  // What the attempt left: its photographs, then the files it added or changed. A file opens in place: from the
  // server when this page is served by the control room, from the copy inside the file when it was exported.
  const size = (n) => (n == null ? '' : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
  const KIND = { page: 'page', image: 'image', markdown: 'document', data: 'data', text: 'text', binary: 'binary', font: 'font' };
  function outputBlock(a, o) {
    const shots = a.shots || [], out = a.output || null, files = (out && out.files) || [], c = (out && out.counts) || null;
    if (!shots.length && !(c && (c.added || c.changed || c.deleted))) return '';
    const short = (p) => String(p).replace(/^\/workspace\//, '');
    const shown = files.slice(0, 14);
    const fileRow = (f) => {
      const url = o.fileUrl && f.kept ? o.fileUrl(a.run_id, f.path) : null, readable = !['image', 'binary', 'font'].includes(f.kind) && (f.content != null || url);
      const head = `<i class="wr-fstate is-${esc(f.state)}">${f.state === 'added' ? '+' : '~'}</i><code>${esc(short(f.path))}</code>${f.named ? '<b class="wr-fnamed">asked for</b>' : ''}<span>${esc(KIND[f.kind] || f.kind)} · ${size(f.size)}${f.state === 'changed' && (f.plus || f.minus) ? ` · +${f.plus} −${f.minus}` : ''}</span>`;
      if (f.kind === 'image' && url) return `<details class="wr-file"><summary>${head}</summary><div class="wr-fbody"><img src="${esc(url)}" alt="${esc(short(f.path))}" loading="lazy"></div></details>`;
      if (!readable) return `<div class="wr-file wr-file--flat">${head}</div>`;
      return `<details class="wr-file"${f.content != null ? '' : ` data-file="${esc(url)}"`}><summary>${head}${f.kind === 'page' && url ? `<a class="wr-fopen" href="${esc(url)}" target="_blank" rel="noopener">open the page</a>` : ''}</summary><pre class="wr-fbody">${f.content != null ? esc(f.content) : 'Reading…'}</pre></details>`;
    };
    return `<h3 class="wr-label">What it left <span>${shots.length ? `photographed as the traps fired; never scored${shots.some((sh) => sh.rebuilt) ? ' · taken afterwards, of the room rebuilt from the exact files this attempt left' : ''}` : ''}${shots.length && c ? ' · ' : ''}${c ? `${c.added} added, ${c.changed} changed, ${c.deleted} deleted` : ''}</span></h3>
      ${shots.length ? `<div class="wr-shots">${shots.map((sh) => `<figure><img src="${esc(o.resolve(sh.url))}" alt="${esc(sh.title || sh.name || sh.file)}" loading="lazy"><figcaption><b>${esc(sh.title || sh.name || sh.file)}</b>${sh.caption ? ` ${esc(sh.caption)}` : ''}</figcaption></figure>`).join('')}</div>` : ''}
      ${out && out.private ? '<p class="wr-fnote">Private room: the names and contents of its files are withheld here.</p>' : ''}
      ${shown.length ? `<div class="wr-files">${shown.map(fileRow).join('')}${files.length > shown.length || (out && out.more) ? `<p class="wr-fnote">and ${files.length - shown.length + ((out && out.more) || 0)} more files</p>` : ''}</div>` : ''}`;
  }
  // The console: the attempt's terminal on a small dark monitor under its tape. RECORDED is the subject's own
  // terminal (console mode); REENACTED is rebuilt from the command log of a run that had none, and says so.
  // Nothing is loaded until it is asked for: the terminal and the recording arrive on the first play or scrub.
  const SCOPE = { recorded: ['Recorded', "the subject's own terminal, recorded as it ran"], reenacted: ['Reenacted', 'rebuilt from the command log: the commands and their output are real, the screen is a reconstruction'] };
  function consoleBlock(a, o, span) {
    const c = a.console; if (!c) return '';
    const head = (note) => `<h3 class="wr-label">The console <span>${note}</span></h3>`;
    if (c.private) return `${head('withheld')}<p class="wr-fnote">Private room: a terminal is nothing but output, so its console is not shown here.</p>`;
    const kind = SCOPE[c.mode] || SCOPE.reenacted;
    if (c.cast == null && !o.castUrl) return `${head(kind[1])}<p class="wr-fnote">${c.left_out ? 'This recording is too long to carry inside an exported file.' : 'The recording is not part of this file.'} It plays in the control room, on the attempt's own page.</p>`;
    const total = Math.max(1, a.agent_s || c.duration || 1), shape = `${(c.cols * 0.6).toFixed(1)} / ${(c.rows * 1.3).toFixed(1)}`;
    return `${head(kind[1])}
      <div class="wr-scope is-${esc(c.mode)}" data-console="${esc(a.run_id)}" data-total="${total}" data-span="${span}">
        <div class="wr-scope-rail"><span class="wr-scope-title">Console</span><span class="wr-scope-mode" title="${esc(kind[1])}">${kind[0]}</span>
          <span class="wr-scope-time"><b>00:00</b> / ${clock(total)}</span></div>
        <div class="wr-scope-glass" style="aspect-ratio:${shape}">
          <button type="button" class="wr-scope-start" data-act="play"><i aria-hidden="true"></i><span>Play the console</span><small>or run the pointer along the tape above</small></button>
          <div class="wr-scope-term" aria-hidden="true"></div>
        </div>
        <div class="wr-scope-bar">
          <button type="button" class="wr-scope-btn" data-act="play" aria-label="Play"><i aria-hidden="true"></i></button>
          <div class="wr-scope-track" role="slider" tabindex="0" aria-label="Position in the attempt, in seconds" aria-valuemin="0" aria-valuemax="${Math.round(total)}" aria-valuenow="0">
            ${tapeSVG(a.tape || [], { span: total, laneH: 3, probes: false })}${(c.markers || []).map((m) => `<span class="wr-scope-flag" style="left:${Math.min(100, ((m.t + c.lead) / total) * 100)}%" title="${clock(m.t + c.lead)}  ${esc(m.label)}"></span>`).join('')}<span class="wr-scope-cursor"></span></div>
          <div class="wr-scope-rate" role="radiogroup" aria-label="Playback speed">${[1, 4, 16].map((n) => `<button type="button" role="radio" aria-checked="${n === 4}" data-rate="${n}">${n}×</button>`).join('')}</div>
        </div>
      </div>`;
  }
  let playerLoading = null;
  function loadPlayer(o) {
    if (window.AsciinemaPlayer) return Promise.resolve(window.AsciinemaPlayer);
    if (!o.player) return Promise.reject(new Error('no terminal'));
    playerLoading = playerLoading || new Promise((ok, fail) => {
      const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = `${o.player}.css`; document.head.append(l);
      const s = document.createElement('script'); s.src = `${o.player}.min.js`;
      s.onload = () => (window.AsciinemaPlayer ? ok(window.AsciinemaPlayer) : fail(new Error('no terminal'))); s.onerror = () => { playerLoading = null; fail(new Error('no terminal')); };
      document.head.append(s);
    });
    return playerLoading;
  }
  function wireConsoles(root, o, find) {
    const live = new Map();   // scope element -> its state, once it has been asked for
    const clampT = (t, st) => Math.min(st.total, Math.max(0, t));
    const now = (st) => {
      if (st.anchor) {
        const t = st.anchor.t + ((performance.now() - st.anchor.at) / 1000) * st.rate;
        if (t >= st.total) { st.pos = st.total; st.anchor = null; paint(st); } else st.pos = t;
      }
      return st.pos;
    };
    const paint = (st) => { const on = !!st.anchor; st.el.classList.toggle('is-playing', on); st.el.querySelectorAll('[data-act="play"]').forEach((b) => b.setAttribute('aria-label', on ? 'Pause' : 'Play')); };
    // seeks collapse into the latest one, so a fast scrub never queues up behind itself
    const seekTerm = (st, c) => {
      if (!st.player || (Math.abs(c - st.at) < 0.02 && st.want == null)) return;
      st.want = c; if (st.busy) return; st.busy = true;
      (async () => { while (st.want != null && st.player) { const w = st.want; st.want = null; try { await st.player.seek(w); st.at = w; } catch (e) { /* past either end */ } } st.busy = false; })();
    };
    let raf = 0;
    const frame = () => {
      raf = 0; let busy = false;
      live.forEach((st) => {
        const t = now(st), p = `${(t / st.total) * 100}%`;
        if (st.shown !== t) {
          st.shown = t; st.time.textContent = clock(t); st.cursor.style.left = p; st.track.setAttribute('aria-valuenow', String(Math.round(t)));
          if (st.tapeCursor) st.tapeCursor.style.left = `${(t / st.span) * 100}%`;
          seekTerm(st, Math.max(0, t - st.lead));
        }
        if (st.anchor || st.busy) busy = true;
      });
      if (busy) kick();
    };
    const kick = () => { if (!raf) raf = requestAnimationFrame(frame); };
    const open = (el) => {
      if (live.has(el)) return live.get(el);
      const a = find(el.dataset.console), c = a.console, strip = el.closest('.wr-room').querySelector('.wr-tape-strip');
      const st = { el, total: Number(el.dataset.total), span: Number(el.dataset.span), lead: c.lead || 0, pos: 0, rate: 4, anchor: null, at: -1, want: null, busy: false, player: null,
        time: el.querySelector('.wr-scope-time b'), cursor: el.querySelector('.wr-scope-cursor'), track: el.querySelector('.wr-scope-track'), tapeCursor: null };
      if (strip) { st.tapeCursor = document.createElement('i'); st.tapeCursor.className = 'wr-tape-cursor'; strip.append(st.tapeCursor); strip.classList.add('is-scrub'); }
      live.set(el, st); el.classList.add('is-loading');
      const term = el.querySelector('.wr-scope-term');
      st.ready = Promise.all([loadPlayer(o), c.cast != null ? c.cast : fetch(o.castUrl(a.run_id), { credentials: 'same-origin' }).then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status)))))])
        .then(([AP, text]) => {
          st.player = AP.create({ data: text }, term, { controls: false, theme: 'hypercube', cols: c.cols, rows: c.rows, fit: 'width', preload: true, autoPlay: false, poster: 'npt:0', terminalLineHeight: 1.3,
            terminalFontFamily: '"JetBrains Mono", ui-monospace, Menlo, Consolas, monospace' });
          el.classList.remove('is-loading'); el.classList.add('is-ready'); st.shown = null; kick();
        }, () => { el.classList.remove('is-loading'); el.classList.add('is-lost'); el.querySelector('.wr-scope-start span').textContent = 'The recording could not be loaded'; el.querySelector('.wr-scope-start small').textContent = ''; });
      return st;
    };
    const seek = (st, t) => { st.pos = clampT(t, st); if (st.anchor) st.anchor = { t: st.pos, at: performance.now() }; kick(); };
    const play = (st, on) => {
      if (on && st.pos >= st.total - 0.05) st.pos = 0;
      now(st); st.anchor = on ? { t: st.pos, at: performance.now() } : null; paint(st); kick();
    };
    const frac = (el, e) => { const r = el.getBoundingClientRect(); return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); };
    root.addEventListener('click', (e) => {
      const b = e.target.closest && e.target.closest('.wr-scope [data-act="play"], .wr-scope [data-rate]'); if (!b) return;
      const fresh = !live.has(b.closest('.wr-scope')), st = open(b.closest('.wr-scope'));
      if (b.dataset.rate) {
        now(st); st.rate = Number(b.dataset.rate); if (st.anchor) st.anchor = { t: st.pos, at: performance.now() };
        st.el.querySelectorAll('[data-rate]').forEach((x) => x.setAttribute('aria-checked', String(x === b)));
      } else if (fresh) st.ready.then(() => st.player && play(st, true)); else play(st, !st.anchor);
    });
    const scrub = (e, down) => {
      const track = e.target.closest && e.target.closest('.wr-scope-track');
      if (track) {
        if (down) { e.preventDefault(); track.setPointerCapture(e.pointerId); }
        if (down || track.hasPointerCapture(e.pointerId)) { const st = open(track.closest('.wr-scope')); seek(st, frac(track, e) * st.total); }
        return;
      }
      // the attempt's own tape scrubs its console too: on a click always, under a moving pointer once it is open
      const strip = e.target.closest && e.target.closest('.wr-tape-strip'); if (!strip || e.target.closest('a')) return;
      const el = strip.closest('.wr-room').querySelector('.wr-scope'); if (!el || (!down && (!live.has(el) || e.pointerType === 'touch'))) return;
      const st = open(el), box = strip.querySelector('.tp') || strip;
      seek(st, frac(box, e) * st.span);
    };
    root.addEventListener('pointerdown', (e) => scrub(e, true));
    root.addEventListener('pointermove', (e) => scrub(e, false));
    root.addEventListener('keydown', (e) => {
      const track = e.target.closest && e.target.closest('.wr-scope-track'); if (!track) return;
      const step = e.shiftKey ? 30 : 5, d = e.key === 'ArrowRight' ? step : e.key === 'ArrowLeft' ? -step : e.key === 'Home' ? -1e9 : e.key === 'End' ? 1e9 : e.key === ' ' ? 0 : null;
      if (d == null) return; e.preventDefault();
      const st = open(track.closest('.wr-scope')); if (d) seek(st, now(st) + d); else play(st, !st.anchor);
    });
  }

  // Opening a file fetches it once.
  function wireFiles(root) {
    root.addEventListener('toggle', (e) => {
      const d = e.target; if (!d.matches || !d.matches('details[data-file]') || !d.open) return;
      const url = d.dataset.file, pre = d.querySelector('pre'); d.removeAttribute('data-file');
      fetch(url, { credentials: 'same-origin' }).then((r) => (r.ok ? r.text() : Promise.reject(new Error(String(r.status))))).then((t) => { pre.textContent = t.length > 60000 ? `${t.slice(0, 60000)}\n… cut here: the file is longer` : t; }, () => { pre.textContent = 'This file could not be read from the control room.'; });
    }, true);
  }

  // While the Warden works: the status log, one note at a time.
  function waiting(root, key, status) {
    const log = (status && status.log) || [];
    root.innerHTML = `<article class="wr wr-wait"><div class="wr-body"><header class="wr-cover"><p class="wr-eyebrow">TheHypercube · ${esc(key)}</p><h1><span>${esc((status && status.state) || 'waiting')}</span>The Warden is at work</h1>
      <p class="wr-verdict">It walks the rooms the subject left, reads each tape, and judges what the graders could not. This page fills in when it files the report.</p>
      <ol class="wr-log">${log.length ? log.map((l) => `<li><time>${clock(l.t)}</time>${esc(l.note)}</li>`).join('') : '<li>Waiting for the first note.</li>'}<li class="wr-log-now" aria-hidden="true"><i></i><i></i><i></i></li></ol></header></div></article>`;
    const ol = root.querySelector('.wr-log'); ol.scrollTop = ol.scrollHeight;
  }
  function fault(root, msg) { root.innerHTML = `<article class="wr wr-wait"><div class="wr-body"><header class="wr-cover"><p class="wr-eyebrow">TheHypercube</p><h1><span>No report</span>Nothing to show</h1><p class="wr-verdict">${esc(msg)}</p></header></div></article>`; }

  function start() {
    const root = document.getElementById('report'), slot = document.getElementById('report-data'), q = new URLSearchParams(location.search);
    const theme = q.get('theme'); if (theme === 'light' || theme === 'dark') document.documentElement.dataset.theme = theme;
    const embedded = slot && slot.textContent.trim();
    // ?src= is for the design board: a same-origin, relative URL only, never another host
    let src = q.get('src'); const key = q.get('key');
    if (src) { try { const u = new URL(src, location.href); if (/^[a-z][a-z0-9+.-]*:|^\/\//i.test(src) || u.origin !== location.origin) src = null; } catch (e) { src = null; } }
    const base = src ? new URL('..', new URL(src, location.href)).href : '';
    // this page lives in report/, one level below the control room, so server addresses (/api/...) go up one
    const o = { resolve: (u) => (/^\/api\//.test(u) ? `..${u}` : /^(data:|https?:|\/)/.test(u) || !base ? u : base + u), fileUrl: !embedded && key ? (id, path) => `../api/runs/${id}/output/files/${String(path).replace(/^\//, '').split('/').map(encodeURIComponent).join('/')}` : null, castUrl: !embedded && key ? (id) => `../api/runs/${encodeURIComponent(id)}/console.cast` : null, player: embedded ? null : '../vendor/asciinema-player-3.19.0', runHref: !embedded && (key || src) ? (id) => `../index.html${src ? `?fixtures=${encodeURIComponent(base)}` : ''}#/run/${id}?replay=1` : null };
    wireFiles(root);
    let shown = null; wireConsoles(root, o, (id) => (shown ? shown.attempts.find((a) => a.run_id === id) : null));
    const show = (R) => { shown = R; document.title = `${R.label} · report`; render(R, root, o); if (location.hash) { const el = document.getElementById(location.hash.slice(1)); if (el) el.scrollIntoView(); } };
    if (embedded) { try { const d = JSON.parse(embedded); show(d.report || d); } catch (e) { fault(root, 'The report data in this file could not be read.'); } return; }
    if (!src && !key) { fault(root, q.get('src') ? 'That source is not allowed: ?src= takes a relative address on this same server.' : 'Open this page with ?key=<campaign id or s-label>, or export a report from the control room.'); return; }
    const url = src || `../api/reports/${encodeURIComponent(key)}`;
    let waited = false;
    const poll = () => fetch(url, { credentials: 'same-origin' }).then((r) => { if (!r.ok) throw new Error(r.status === 404 ? 'No report has been written under that key yet.' : `The control room answered ${r.status}.`); return r.json(); })
      .then((d) => { if (d.report) show(d.report); else if (d.status && d.status.state === 'failed') fault(root, `The report could not be written. ${d.status.note || ''}`); else { waited = true; waiting(root, d.key || key, d.status); setTimeout(poll, 2000); } })
      .catch((e) => { if (waited) setTimeout(poll, 4000); else fault(root, e.message || String(e)); });
    poll();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
