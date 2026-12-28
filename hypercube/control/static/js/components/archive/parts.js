// The Archive's shared parts: how a room's attempts are counted and drawn, the stamps a subject wears, and the
// two bay keys that send a series to the compare dock. Every lens draws a room the same way, from here.
import { html, cx } from '../../lib/h.js';
import { rooms } from '../../lib/store.js';

export const realSeries = (s) => s.series.filter((x) => !x.trial);
export const sidOf = (s) => s.sid || s.id;
export const iso = (ts) => (ts ? new Date(ts * 1000).toISOString() : null);
export const day = (ts) => { if (!ts) return ''; const d = new Date(ts * 1000), same = d.toDateString() === new Date().toDateString(); return `${same ? 'today' : d.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}`; };

// An attempt counts when it finished and may be compared. A live one is shown and not counted; so is one made
// with a development switch (replay, a fault, a mounted harness), which wears its own mark.
export const counted = (list) => (list || []).filter((a) => !a.live && a.comparable !== false);
export const tally = (list) => { const c = counted(list); return { n: c.length, p: c.filter((a) => a.passed).length }; };
export const stateOf = (list) => { const { n, p } = tally(list); return !n ? ((list || []).some((a) => a.live) ? 'live' : 'never') : p === n ? 'pass' : p ? 'mixed' : 'fail'; };
export const frac = (list) => { const { n, p } = tally(list); return n ? p / n : null; };
export const WORD = { pass: 'cleared', fail: 'sealed', mixed: 'cleared some attempts', never: 'never entered', live: 'inside now' };
export const sayCell = (list) => { const { n, p } = tally(list), s = stateOf(list); return n > 1 ? `cleared ${p} of ${n}` : WORD[s]; };

// One room across a pool of series: every attempt, oldest first, and the newest run to open.
export function poolCell(pool, roomId) {
  let attempts = [], run = null;
  for (const s of pool) { const c = s.rooms[roomId]; if (c) { attempts = attempts.concat(c.attempts || []); run = c.run || run; } }
  return attempts.length || run ? { attempts, run } : null;
}

// What a pool of series did, in the words the reports use: attempts cleared, rooms clean (every attempt) and
// rooms cleared at least once. A mean is weighted by attempts and is absent when nothing was scored.
export function poolStat(pool) {
  const sum = (k) => pool.reduce((a, s) => a + (s[k] || 0), 0);
  const attempts = sum('attempts'), passed = sum('passed');
  let entered = 0, clean = 0, any = 0;
  for (const r of rooms.value) { const { n, p } = tally(poolCell(pool, r.id)?.attempts); if (n) { entered++; if (p === n) clean++; if (p) any++; } }
  const scored = pool.filter((s) => s.mean_score != null && s.attempts);
  const w = scored.reduce((a, s) => a + s.attempts, 0);
  return { attempts, passed, rate: attempts ? passed / attempts : null, entered, clean, any,
    mean_score: w ? scored.reduce((a, s) => a + s.mean_score * s.attempts, 0) / w : null,
    agent_s: sum('agent_s') || null, tokens: sum('tokens') || null, cost_usd: pool.some((s) => s.cost_usd != null) ? sum('cost_usd') : null,
    repeat: Math.max(0, ...pool.map((s) => s.repeat || 0)), live: pool.some((s) => s.live) };
}

// A square per attempt: filled is cleared, hollow is sealed, the lamp is inside now. Past `max` attempts the
// squares would not fit, so they give way to one bar in the same order.
export const Pips = ({ list, max = 6 }) => {
  const shown = (list || []).filter((a) => a.live || a.passed != null || a.comparable === false);
  if (!shown.length) return null;
  if (shown.length > max) { const { n, p } = tally(shown); return html`<span class="ax-pips ax-pips--bar" aria-hidden="true"><i class="is-pass" style=${`flex:${p}`}></i><i class="is-fail" style=${`flex:${n - p}`}></i></span>`; }
  return html`<span class="ax-pips" aria-hidden="true">${shown.map((a) => html`<i class=${a.live ? 'is-live' : a.comparable === false ? 'is-out' : a.passed ? 'is-pass' : 'is-fail'}></i>`)}</span>`;
};

// A room square. One attempt: the square is the verdict. Several: the square is neutral unless they agree, and
// the squares along its foot are the attempts, so one of five never looks like four of five.
export const RoomCell = ({ room, cell, old, ch, hot, small, onOpen, onHot, tip }) => {
  const list = cell?.attempts || [], s = stateOf(list), n = tally(list).n, many = n > 1 || (n === 1 && list.length > 1);
  const cls = cx('ax-cell', `is-${s}`, many && 'has-pips', old && 'is-old', ch && `is-${ch}`, hot && 'is-hot', small && 'ax-cell--small');
  const title = tip || `Room ${room.designation} ${room.title}: ${sayCell(list)}${old ? ', from an earlier series' : ''}`;
  const inner = html`<b>${room.designation}</b>${many && html`<${Pips} list=${list} max=${5} />`}`;
  const on = { onMouseEnter: onHot && (() => onHot(room.id)), onFocus: onHot && (() => onHot(room.id)) };
  if (!cell?.run) return html`<span class=${cls} title=${title} ...${on}>${inner}</span>`;
  if (many && onOpen) return html`<button type="button" class=${cls} title=${`${title}. Press to see each attempt.`} aria-haspopup="dialog" onClick=${(e) => onOpen(room.id, e)} ...${on}>${inner}</button>`;
  return html`<a class=${cls} href=${`#/run/${cell.run}`} title=${title} ...${on}>${inner}</a>`;
};

export const Stamps = ({ sub }) => html`${sub.class && html`<span class=${cx('ax-stamp', `ax-stamp--${sub.class}`)} title=${sub.class === 'local' ? 'runs on this machine' : 'reached over a commercial API'}>${sub.class}</span>`}${(sub.modes || []).map((m) => html`<span class="ax-stamp ax-stamp--mode" title=${m === 'in-room' ? 'the harness runs inside the room' : 'the harness runs outside and reaches in through the hatch'}>${m}</span>`)}`;

// The two bay keys. A lit key means every one of these series is already in that bay; pressing takes them out.
export const BayKeys = ({ sids, dock, what }) => {
  if (!sids.length) return null;
  return html`<span class="ax-keys" role="group" aria-label=${`Send ${what} to a compare bay`}>${['a', 'b'].map((bay) => { const on = sids.every((id) => dock[bay].includes(id));
    return html`<button type="button" class=${cx('ax-key', `ax-key--${bay}`, on && 'is-on')} aria-pressed=${String(on)} title=${on ? `Take ${what} out of bay ${bay.toUpperCase()}` : `Put ${what} in bay ${bay.toUpperCase()} to compare`} onClick=${(e) => { e.preventDefault(); e.stopPropagation(); dock.toggle(bay, sids); }}>${bay.toUpperCase()}</button>`; })}</span>`;
};

export const SortTh = ({ k, sort, setSort, children, num, title, first = -1 }) => html`<th class=${cx(num && 'num', sort.k === k && 'is-sorted')} aria-sort=${sort.k === k ? (sort.d < 0 ? 'descending' : 'ascending') : undefined}>
  <button type="button" class="ax-sort" title=${title} onClick=${() => setSort(sort.k === k ? { k, d: -sort.d } : { k, d: first })}>${children}<i aria-hidden="true">${sort.k === k ? (sort.d < 0 ? '▼' : '▲') : ''}</i></button></th>`;
export const bySort = (rows, get, d) => rows.slice().sort((x, y) => { const a = get(x), b = get(y); if (a == null && b == null) return 0; if (a == null) return 1; if (b == null) return -1; return (typeof a === 'string' ? a.localeCompare(b) : a - b) * d; });
