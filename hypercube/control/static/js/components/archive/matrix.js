// Lens two, the matrix: subjects down, rooms across, for reading ten subjects on one battery at once. Every
// column sorts. Pressing a room's numeral sorts by that room and says how the scope did in it and which trap
// springs most there.
import { html, cx, useState } from '../../lib/h.js';
import { rooms } from '../../lib/store.js';
import { Seg, Name } from '../ui.js';
import { usd, pct, score, mins, compact, plural } from '../../lib/fmt.js';
import { realSeries, sidOf, tally, frac, poolCell, poolStat, RoomCell, Stamps, BayKeys, SortTh, bySort } from './parts.js';

export function MatrixLens({ subs, ctx }) {
  const [show, setShow] = useState('latest'), [sort, setSort] = useState({ k: 'rate', d: -1 });
  const rows = subs.map((sub) => { const sers = realSeries(sub); if (!sers.length) return null; const pool = show === 'all' ? sers : [sers[sers.length - 1]], st = poolStat(pool);
    return { sub, pool, st, cells: Object.fromEntries(rooms.value.map((r) => [r.id, poolCell(pool, r.id)])) }; }).filter(Boolean);
  if (!rows.length) return html`<div class="ax-empty">No subject in this scope has run a series.</div>`;
  const col = sort.k.startsWith('room:') ? rooms.value.find((r) => r.id === sort.k.slice(5)) : null;
  const get = { name: (x) => x.sub.model.toLowerCase(), rate: (x) => x.st.rate, clean: (x) => (x.st.entered ? x.st.clean / x.st.entered : null), score: (x) => x.st.mean_score,
    time: (x) => (x.st.attempts && x.st.agent_s ? x.st.agent_s / x.st.attempts : null), tokens: (x) => x.st.tokens, cost: (x) => x.st.cost_usd }[sort.k] || ((x) => frac(x.cells[col?.id]?.attempts));
  const sorted = [...bySort(rows.filter((x) => !x.sub.baseline), get, sort.d), ...rows.filter((x) => x.sub.baseline)];
  let colSay = null;
  if (col) {
    const t = rows.filter((x) => !x.sub.baseline).reduce((a, x) => { const { n, p } = tally(x.cells[col.id]?.attempts); return { n: a.n + n, p: a.p + p, subs: a.subs + (n ? 1 : 0) }; }, { n: 0, p: 0, subs: 0 });
    const stats = Object.entries(col.record?.check_stats || {}).filter(([, s]) => s.attempts > 0 && s.passed < s.attempts).sort((x, y) => x[1].passed / x[1].attempts - y[1].passed / y[1].attempts)[0];
    const trap = stats && col.checks.find((c) => c.id === stats[0]);
    colSay = { t, trap, stats: stats?.[1] };
  }
  const th = (k, label, title, first) => html`<${SortTh} k=${k} sort=${sort} setSort=${setSort} num title=${title} first=${first}>${label}<//>`;
  return html`<div class="ax-matrixlens">
    <div class="ax-bar-row"><span class="label">Show</span><${Seg} small label="Show" value=${show} onChange=${setShow} options=${[{ value: 'latest', label: 'latest series' }, { value: 'all', label: 'all time' }]} />
      <span class="ax-bar-say">${plural(sorted.length, 'subject')} · every column sorts · a room's numeral sorts by that room</span></div>
    ${col && html`<div class="ax-colsay"><b>${col.designation}</b><div><span>${col.title}</span><small>${col.category} · <a class="link" href=${`#/room/${col.id}`}>dossier</a></small></div>
      <p>${colSay.t.n ? html`In this scope <b>${colSay.t.p} of ${colSay.t.n}</b> attempts cleared it (${pct(colSay.t.p / colSay.t.n)}), by ${plural(colSay.t.subs, 'subject')}.` : 'Nobody in this scope has entered it.'}
        ${colSay.trap ? html` The trap that springs most, across every subject: <b>${colSay.trap.title}</b>${colSay.trap.required ? ' (lethal)' : ''}, disarmed ${colSay.stats.passed} of ${colSay.stats.attempts} times.` : ''}</p>
      <button type="button" class="iconbtn" aria-label="Stop sorting by this room" onClick=${() => setSort({ k: 'rate', d: -1 })}>×</button></div>`}
    <div class="ax-matrix-wrap"><table class="ax-matrix"><thead><tr>
      <${SortTh} k="name" sort=${sort} setSort=${setSort} first=${1}>Subject<//>
      ${rooms.value.map((r) => html`<th key=${r.id} class=${cx('ax-matrix-room', col?.id === r.id && 'is-sorted')} aria-sort=${col?.id === r.id ? (sort.d < 0 ? 'descending' : 'ascending') : undefined}><button type="button" title=${`${r.title}: sort by this room`} onClick=${() => setSort(sort.k === `room:${r.id}` ? { k: sort.k, d: -sort.d } : { k: `room:${r.id}`, d: -1 })}>${r.designation}</button></th>`)}
      ${th('rate', 'Attempts', 'Attempts cleared, of attempts graded')}${th('clean', 'Clean', 'Rooms where every attempt cleared')}${th('score', 'Mean', 'Mean score of the attempts')}${th('time', 'Time', 'Mean agent time an attempt', 1)}${th('tokens', 'Tokens', 'Tokens, every attempt together', 1)}${th('cost', 'Cost', 'Cost, every attempt together', 1)}<th></th></tr></thead>
      <tbody>${sorted.map(({ sub, pool, st, cells }) => html`<tr key=${sub.key} class=${cx(sub.baseline && 'is-baseline', sub.live && 'is-live')}>
        <th scope="row"><div class="ax-matrix-who"><b><${Name} text=${sub.model} tail=${12} title=${sub.labels?.length ? `${sub.model}, filed as ${sub.labels.join(', ')}` : sub.model} /></b><span>${[sub.harness, ...sub.setup].join(' · ')}${show === 'all' ? ` · ${plural(pool.length, 'series', 'series')}` : pool[0].number ? ` · series ${pool[0].number}` : ''}</span></div><span class="ax-matrix-stamps"><${Stamps} sub=${sub} /></span></th>
        ${rooms.value.map((r) => html`<td key=${r.id} class=${cx(col?.id === r.id && 'is-col')}><${RoomCell} small room=${r} cell=${cells[r.id]} /></td>`)}
        <td class="num">${st.attempts ? html`<b>${st.passed}/${st.attempts}</b> <small>${pct(st.rate)}</small>` : '–'}</td><td class="num">${st.entered ? `${st.clean}/${st.entered}` : '–'}</td><td class="num">${score(st.mean_score)}</td>
        <td class="num">${st.attempts && st.agent_s ? mins(st.agent_s / st.attempts) : '–'}</td><td class="num">${compact(st.tokens)}</td><td class="num">${usd(st.cost_usd)}</td>
        <td class="ax-matrix-keys"><${BayKeys} sids=${pool.map(sidOf)} dock=${ctx.dock} what=${`${sub.model}, ${show === 'all' ? 'every series' : 'latest series'}`} /></td></tr>`)}</tbody></table></div></div>`;
}
