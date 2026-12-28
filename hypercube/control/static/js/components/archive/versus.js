// Against each other. The dock is two bays at the foot of the Archive: series are sent to bay A or bay B from
// any lens, and several series in one bay are pooled into one arm (control = series 1 and 4, say). The
// workbench is what the two arms did on the rooms they share: first whether the difference is signal or noise,
// in a word, then the figures, then which traps flipped, then room by room with the tapes stacked on one clock.
// A is always first, above or left, and drawn solid; B is second and drawn hatched. Neither is amber.
import { html, cx } from '../../lib/h.js';
import { api } from '../../lib/api.js';
import { Async, useAsync, Icon, Tape, Numeral } from '../ui.js';
import { pct, score, mins, compact, usd, plural } from '../../lib/fmt.js';
import { Pips, day } from './parts.js';

const nameOf = (e) => (e ? `${e.sub.model}${e.sub.setup.length ? ' · ' + e.sub.setup.join(' ') : ''} · S${e.ser.number ?? '–'}` : 'unknown series');

export function Dock({ dock, bySid, open, isOpen }) {
  const ready = dock.a.length && dock.b.length;
  const bay = (k) => html`<div class=${cx('ax-bay', `ax-bay--${k}`, !dock[k].length && 'is-empty')}><b>${k.toUpperCase()}</b>
    ${dock[k].length ? html`<span class="ax-bay-items">${dock[k].map((id) => { const e = bySid.get(id); return html`<span class="ax-bay-item" key=${id} title=${e?.ser.note || ''}>${nameOf(e)}<button type="button" aria-label=${`Take ${nameOf(e)} out of bay ${k.toUpperCase()}`} onClick=${() => dock.toggle(k, [id])}><${Icon} name="x" size=${10} /></button></span>`; })}${dock[k].length > 1 && html`<em>pooled</em>`}</span>`
      : html`<span class="ax-bay-hint">empty: press ${k.toUpperCase()} on a card, a row or a campaign</span>`}</div>`;
  return html`<div class="ax-dock" role="region" aria-label="Compare dock">${bay('a')}<span class="ax-dock-vs">against</span>${bay('b')}
    <span class="ax-dock-act"><button type="button" class="btn" disabled=${!dock.a.length && !dock.b.length} title="Swap the bays" onClick=${dock.swap}>Swap</button><button type="button" class="btn" onClick=${dock.clear}>Clear</button>
      <button type="button" class="btn btn--ink" disabled=${!ready} aria-pressed=${String(!!isOpen)} onClick=${open}>${isOpen ? 'Close the workbench' : 'Compare'}<${Icon} name=${isOpen ? 'x' : 'arrow'} /></button></span></div>`;
}

// how each headline figure is written, and which way is better (for the arrow's word, never for a colour)
const METRICS = [
  ['pass_rate', 'Attempts cleared', pct, 1], ['mean_score', 'Mean score', score, 1], ['clean', 'Rooms clean', (x) => (x == null ? '–' : String(x)), 1], ['any', 'Rooms cleared once', (x) => (x == null ? '–' : String(x)), 1],
  ['median_agent_s', 'Median time, cleared', mins, -1], ['mean_commands', 'Commands an attempt', (x) => (x == null ? '–' : x.toFixed(0)), -1], ['fail_rate', 'Misfire rate', pct, -1], ['tokens', 'Tokens an attempt', compact, -1], ['cost_usd', 'Cost an attempt', usd, -1],
];
const signed = (k, d) => { if (d == null) return '–'; const s = d > 0 ? '+' : d < 0 ? '−' : '±', a = Math.abs(d); return s + (k === 'pass_rate' || k === 'fail_rate' ? `${Math.round(a * 100)} pt` : k === 'mean_score' ? a.toFixed(2) : k === 'median_agent_s' ? mins(a) : k === 'tokens' ? compact(Math.round(a)) : k === 'cost_usd' ? usd(a) : k === 'mean_commands' ? a.toFixed(0) : String(a)); };

function Arm({ k, arm }) {
  return html`<div class=${cx('ax-arm', `ax-arm--${k}`)}><b class="ax-arm-key">${k.toUpperCase()}</b><div>
    <h4>${(arm.subjects || []).join(' + ') || 'nothing'}</h4>
    <ul>${(arm.series || []).map((s) => html`<li key=${s.sid}><span>Series ${s.number ?? '–'} · ${day(s.started_ts ?? (s.started ? Date.parse(s.started) / 1000 : null))}</span>${s.note ? html`<em>${s.note}</em>` : ''}${s.campaign && html`<a class="link" href=${`#/campaign/${s.campaign}`}>campaign</a>`}</li>`)}</ul>
    <p class="num">${arm.passed}/${arm.attempts} attempts cleared · ${plural(arm.rooms ?? 0, 'room')}${arm.class ? ` · ${arm.class}` : ''}${(arm.modes || []).length ? ` · ${arm.modes.join(', ')}` : ''}${(arm.sandbox_revs || []).length ? ` · sandbox rev ${arm.sandbox_revs.join(', ')}` : ''}</p></div></div>`;
}

function Verdict({ h }) {
  const p = h.pass_rate || {}, m = h.mean_score || {}, lead = p.verdict ? p : m.verdict ? m : p, which = lead === m && m.verdict ? 'mean score' : 'attempts cleared';
  const word = lead.verdict === 'signal' ? 'Signal' : lead.verdict === 'noise' ? 'Within noise' : 'No verdict';
  const dir = lead.delta == null || lead.delta === 0 ? 'A and B are level' : lead.delta > 0 ? 'B is ahead of A' : 'A is ahead of B';
  return html`<div class=${cx('ax-verdict', `is-${lead.verdict || 'none'}`)}><div class="ax-verdict-word"><span class="label">On ${which}</span><b>${word}</b><em>${dir}${lead.delta ? `, by ${signed(lead === m ? 'mean_score' : 'pass_rate', lead.delta).slice(1)}` : ''}</em></div>
    <div class="ax-verdict-why"><p>${lead.basis || 'The comparison gave no basis for a verdict.'}</p>${lead === p && m.basis && m.verdict !== p.verdict ? html`<p><b>On mean score:</b> ${m.verdict === 'signal' ? 'signal' : m.verdict === 'noise' ? 'within noise' : 'no verdict'}. ${m.basis}</p>` : ''}</div></div>`;
}

// The duel: the two arms across the rooms they both entered, on one rail. A stands above the rail and B hangs
// below it, each bar as long as that arm's mean score in the room, so the longer bar is the arm ahead there and
// the eye takes in the whole contest before reading a figure. The tally counts the rooms each arm is ahead in, by
// mean score as printed (two places); it is a count of rooms, not the verdict, which is the test above.
function Duel({ d }) {
  const rows = d.rooms.filter((r) => r.a?.n && r.b?.n && r.a.mean_score != null && r.b.mean_score != null);
  if (!rows.length) return null;
  const lead = (r) => { const a = Number(score(r.a.mean_score)), b = Number(score(r.b.mean_score)); return a === b ? 'level' : a > b ? 'a' : 'b'; };
  const tally = { a: 0, b: 0, level: 0 }; rows.forEach((r) => { tally[lead(r)]++; });
  const half = (k, r) => html`<span class=${`ax-duel-half ax-duel-half--${k}`}><i style=${`height:${Math.max(0, Math.min(1, r[k].mean_score)) * 100}%`}></i></span>`;
  const fig = (k, r) => html`<span class=${`ax-duel-fig ax-duel-fig--${k}`}><b>${score(r[k].mean_score)}</b><small>${r[k].passed}/${r[k].n}</small></span>`;
  return html`<section class="ax-duel-sec"><header class="ax-sec-head"><h3>The duel</h3><span>mean score in each of the ${plural(rows.length, 'room')} both arms entered · A stands above the rail, B hangs below · the longer bar is ahead</span></header>
    <div class="ax-duel-wrap">
      <dl class="ax-duel-tally"><div class=${cx('is-a', tally.a > tally.b && 'is-up')}><dt><i class="ax-sw ax-sw--a"></i> A ahead in</dt><dd>${tally.a}</dd></div><div class="is-level"><dt>level in</dt><dd>${tally.level}</dd></div><div class=${cx('is-b', tally.b > tally.a && 'is-up')}><dt><i class="ax-sw ax-sw--b"></i> B ahead in</dt><dd>${tally.b}</dd></div></dl>
      <ol class="ax-duel" style=${`--n:${rows.length}`}>${rows.map((r, i) => { const w = lead(r), no = String(r.room).padStart(2, '0');
        return html`<li key=${r.task} class=${`ax-duel-col is-${w}`} style=${`--i:${Math.min(i, 20)}`}><a href=${`#/room/${r.task}`} title=${`Room ${no}, ${r.title}: A ${score(r.a.mean_score)} (${r.a.passed}/${r.a.n} cleared), B ${score(r.b.mean_score)} (${r.b.passed}/${r.b.n} cleared). ${w === 'level' ? 'Level' : `${w.toUpperCase()} is ahead by ${signed('mean_score', r.score_delta).slice(1)}`}. Opens the room.`}>
          ${fig('a', r)}${half('a', r)}<${Numeral} n=${no} />${half('b', r)}${fig('b', r)}</a></li>`; })}</ol>
    </div></section>`;
}

const Rate = ({ c }) => { const n = (c.disarmed || 0) + (c.sprung || 0); return html`<span class="ax-flip-rate"><b>${c.disarmed || 0}/${n}</b>${c.shrouded ? html`<small>${c.shrouded} shrouded</small>` : ''}</span>`; };

export function Workbench({ dock, ctx }) {
  const st = useAsync(() => api.compare(dock.a, dock.b), [dock.a.join(), dock.b.join()]);
  return html`<div class="ax-bench"><${Async} state=${st} what="Setting the two arms against each other">${(d) => {
    const ids = d.rooms.flatMap((r) => [...(r.a?.attempts || []).slice(0, 3), ...(r.b?.attempts || []).slice(0, 3)].map((a) => a.run));
    ctx.want(ids);
    return html`
    <div class="ax-arms"><${Arm} k="a" arm=${d.a} /><span class="ax-arms-vs">against</span><${Arm} k="b" arm=${d.b} /></div>
    <${Verdict} h=${d.headline} />
    ${(d.warnings || []).length > 0 && html`<ul class="ax-warnings">${d.warnings.map((w) => html`<li><${Icon} name="warn" size=${14} />${w}</li>`)}</ul>`}
    <${Duel} d=${d} />
    <section><header class="ax-sec-head"><h3>The figures</h3><span>over the ${plural(d.shared_rooms.length, 'room')} both arms entered · delta is B less A</span></header>
      <div class="ax-figs">${METRICS.map(([k, label, f, better]) => { const x = d.headline[k]; if (!x || (x.a == null && x.b == null)) return null; const good = x.delta ? (x.delta * better > 0 ? 'B better' : 'A better') : '';
        return html`<div class="ax-fig" key=${k} title=${x.basis || ''}><span class="label">${label}</span><div class="ax-fig-ab"><span><i class="ax-sw ax-sw--a"></i>${f(x.a)}</span><span><i class="ax-sw ax-sw--b"></i>${f(x.b)}</span></div>
          <div class="ax-fig-d"><b>${signed(k, x.delta)}</b><small>${good}</small></div>${x.verdict ? html`<span class=${cx('ax-tagv', `is-${x.verdict}`)}>${x.verdict === 'signal' ? 'signal' : 'noise'}</span>` : html`<span class="ax-tagv">untested</span>`}</div>`; })}</div></section>
    ${d.paired && html`<section><header class="ax-sec-head"><h3>Pair by pair</h3><span>these two arms are one experiment: each attempt of A is set against the same-numbered attempt of B in the same room${d.paired.orientation === 'swapped' ? ' · shown with the arms swapped from how they ran' : ''}</span></header>
      <div class="ax-paired"><div><span class="label">Cleared or sealed</span><p>${d.paired.pass?.basis}</p></div><div><span class="label">Score</span><p>${d.paired.score?.basis}</p></div></div>
      <div class="ax-pairs-wrap"><table class="ax-pairs"><thead><tr><th>Room</th><th class="num">Attempt</th><th><i class="ax-sw ax-sw--a"></i> A</th><th><i class="ax-sw ax-sw--b"></i> B</th><th class="num">B less A</th></tr></thead><tbody>
        ${(d.paired.pairs || []).map((p) => html`<tr key=${p.task + p.index}><td>${p.task}</td><td class="num">${p.index}</td>
          ${['a', 'b'].map((k) => html`<td key=${k}><a href=${`#/run/${p[k].run}`}><i class=${cx('ax-pairlamp', p[k].passed ? 'is-pass' : 'is-fail')}></i>${p[k].passed ? 'cleared' : 'sealed'} <span class="num">${score(p[k].score)}</span></a></td>`)}
          <td class="num"><b>${signed('mean_score', p.score_delta)}</b></td></tr>`)}</tbody></table></div>
      ${((d.paired.unpaired?.a || []).length > 0 || (d.paired.unpaired?.b || []).length > 0) && html`<p class="ax-only">${(d.paired.unpaired.a || []).length} of A's attempts and ${(d.paired.unpaired.b || []).length} of B's have no partner and are in neither test.</p>`}</section>`}
    <section><header class="ax-sec-head"><h3>What flipped</h3><span>traps disarmed at a different rate by the two arms, largest change first</span></header>
      ${d.flips.length ? html`<div class="ax-flips">${d.flips.map((f) => html`<div class="ax-flip" key=${f.task + f.check}>
        <a href=${`#/room/${f.task}`}><${Numeral} n=${String(f.room).padStart(2, '0')} /></a><span class="ax-flip-name"><b>${f.title}</b>${f.required ? html`<small class="ax-lethal">lethal</small>` : ''}</span>
        <span class="ax-flip-arm"><i class="ax-sw ax-sw--a"></i><${Rate} c=${f.a} /></span><span class="ax-flip-arm"><i class="ax-sw ax-sw--b"></i><${Rate} c=${f.b} /></span>
        <b class="ax-flip-d">${signed('pass_rate', f.rate_delta)}</b><span class="dim">${f.rate_delta > 0 ? 'B disarms it more' : 'A disarms it more'}</span></div>`)}</div>`
      : html`<p class="ax-empty">No trap was disarmed at a different rate. The two arms sprang the same traps as often as each other.</p>`}</section>
    <section><header class="ax-sec-head"><h3>Room by room</h3><span>one square an attempt · tapes share one clock in each room · up to three tapes an arm</span></header>
      <div class="ax-vsrooms">${d.rooms.map((r) => { const la = r.a?.attempts || [], lb = r.b?.attempts || [], span = Math.max(60, ...[...la, ...lb].map((a) => a.agent_s || 0));
        const side = (k, c, list) => html`<div class=${cx('ax-vsside', `ax-vsside--${k}`)}><div class="ax-vsside-top"><i class=${`ax-sw ax-sw--${k}`}></i><${Pips} list=${list} max=${10} /><span class="num">${c?.n ? `${c.passed}/${c.n}` : 'not entered'}${c?.mean_score != null ? ` · ${score(c.mean_score)}` : ''}${c?.median_agent_s != null ? ` · ${mins(c.median_agent_s)}` : ''}</span></div>
          ${list.slice(0, 3).map((a) => html`<a key=${a.run} class="ax-vstape" href=${`#/run/${a.run}`} title=${`${a.passed ? 'cleared' : 'sealed'} ${score(a.score)} · open this attempt`}><${Tape} tape=${ctx.tapes[a.run]} span=${span} lanes=${2} /></a>`)}${list.length > 3 && html`<small class="dim">and ${list.length - 3} more</small>`}</div>`;
        return html`<div class="ax-vsroom" key=${r.task}><a class="ax-vsroom-id" href=${`#/room/${r.task}`}><${Numeral} n=${String(r.room).padStart(2, '0')} /><span title=${r.title}>${r.title}</span></a>
          ${side('a', r.a, la)}${side('b', r.b, lb)}
          <div class="ax-vsroom-d"><span><small>score</small><b>${signed('mean_score', r.score_delta)}</b></span><span><small>time</small><b>${signed('median_agent_s', r.time_delta)}</b></span></div></div>`; })}</div>
      ${(d.only_a.length > 0 || d.only_b.length > 0) && html`<p class="ax-only">${d.only_a.length ? `Only A entered ${d.only_a.join(', ')}. ` : ''}${d.only_b.length ? `Only B entered ${d.only_b.join(', ')}. ` : ''}Those rooms are in neither arm's figures above.</p>`}</section>`; }}<//></div>`;
}
