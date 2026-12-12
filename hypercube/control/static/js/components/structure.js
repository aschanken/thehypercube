// The structure: the rooms in their lattice, drawn by lib/cubescene.js (WebGL) and moved from here.
// This component owns which room sits in which slot. It reconfigures only through legal slides (lib/lattice.js):
// when the order changes the lattice re-sorts itself, a room with a subject inside travels to a docking bay and
// rides out of the lattice on its rails, and the room that goes in next waits in the bay beside it.
// While nothing else is happening the structure shifts, as it does in the films: rows and columns of rooms slide
// along their rails into the vacancies, several at once, shift after shift; then, after a pause, every shift is
// taken back, last first, so the rooms end where the order put them.
// A room pointed at (on the structure, in the room list, or with the keys) is drawn out on its rails and gets a
// tag hung on it; opening one presents it: it rides right out, the eye goes to its hatch, the hatch opens and its
// light takes the page, and only then does the dossier open. Where WebGL 2 is missing the same rooms are laid out
// as a floor plan.
import { html, cx, useRef, useEffect, useMemo, useState, reducedMotion } from '../lib/h.js';
import { lattice } from '../lib/lattice.js';
import { createScene } from '../lib/cubescene.js';
import { play } from '../lib/sound.js';
import { onPulse, rooms as roomStore } from '../lib/store.js';
import { Icon, Numeral } from './ui.js';

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const LEAD = 60;                   // ms a room has been riding out when the page is changed and the shell's door starts to shut
const SHUFFLE = 'hc.shuffle';      // the one thing the structure remembers: whether its idle shuffle was switched off
const remembered = () => { try { return localStorage.getItem(SHUFFLE) !== 'off'; } catch { return true; } };
// The annex: added rooms, bolted onto the structure's left flank after it was built, a column at a time, the lower
// front first. They keep their place: an added room never slides through the lattice.
export const annexAt = (i, L) => { const per = L.H * L.D, k = i % per; return [-1.32 - Math.floor(i / per), L.H - 1 - Math.floor(k / L.D), L.D - 1 - (k % L.D)]; };
const entranceAt = (L) => [L.W + 0.12, L.H - 1, L.D - 0.3];     // room 00: a small room at the front corner, where a subject comes in

// The light of an opened hatch takes the page, where the shell has no door of its own to close over it: a sheet
// the colour of a room's inside grows from where the hatch is to the whole view, the address changes under it, and
// it thins out over the page that has arrived.
function flood(rect, go) {
  const el = document.createElement('div'), vw = innerWidth, vh = innerHeight;
  el.className = 'hatch-flood'; el.setAttribute('aria-hidden', 'true');
  document.body.appendChild(el);
  const leave = () => {
    removeEventListener('hashchange', leave); clearTimeout(timer);
    const out = el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, easing: 'linear', fill: 'forwards' }); out.finished.then(() => el.remove(), () => el.remove());
  };
  let timer = 0;
  const arrive = () => { addEventListener('hashchange', leave); timer = setTimeout(leave, 600); go(); };
  el.animate([{ clipPath: `inset(${rect.top}px ${vw - rect.left - rect.width}px ${vh - rect.top - rect.height}px ${rect.left}px)` }, { clipPath: 'inset(0px 0px 0px 0px)' }], { duration: 260, easing: 'cubic-bezier(.65, 0, .15, 1)', fill: 'forwards' }).finished.then(arrive, arrive);
}

// clocks: {room id: how much of its clock an occupied room has spent, 0 to 1}.  spot: the room ids to leave lit, or
// null.  say(room): a few words on the room's state, for the tag.  opener: a ref this component fills with
// (id) => true when it has taken the opening of that room on itself (the room list uses it).
export function Structure({ rooms, order, docked = [], next = [], lamp, hot, onHot, href, roomOfRun, annex = [], entrance = null, held = false, clocks = null, spot = null, say = null, opener = null }) {
  const canvas = useRef(), tag = useRef(), scene = useRef(null), st = useRef({ cells: null, docks: new Map(), token: 0, L: null, moving: false, opening: null, alive: true, held: null });
  const [flat, setFlat] = useState(false), [parted, setParted] = useState(false), [shuffling, setShuffling] = useState(remembered), [tidy, setTidy] = useState(0), [touch, setTouch] = useState(false);
  const L = useMemo(() => lattice(rooms.length), [rooms.length]);
  // The structure never stands half empty: every seat in view that no room has taken holds a dormant block, which
  // slides with the rooms and gives its seat up as rooms are added. The vacancies stay out of sight.
  const blanks = useMemo(() => Array.from({ length: Math.max(0, L.VISIBLE.length - rooms.length) }, (_, i) => `~dormant-${i}`), [L, rooms.length]);
  const seated = useMemo(() => [...order, ...blanks], [order, blanks]);
  const all = useMemo(() => [...rooms, ...annex, ...(entrance ? [entrance] : [])], [rooms, annex, entrance]);
  const live = useRef({}); live.current = { onHot, href, all, roomOfRun, hot, order, annex, entrance };
  // the bays hold the rooms with a subject inside and, while one is free, the room that goes in next
  const waiting = next.filter((id) => !docked.includes(id)), bays = [...docked, ...waiting];

  // Opening a room. With the structure in view and motion allowed, it is presented first; a modified click opens
  // it in a new tab, as a link would.
  const open = (id, face, e) => {
    const r = live.current.all.find((x) => x.id === id), s = st.current, sc = scene.current;
    if (!r) return false;
    const to = live.current.href(r);
    if (e && (e.metaKey || e.ctrlKey || e.shiftKey)) { window.open(to, '_blank', 'noopener'); return true; }
    if (s.opening) { s.opening.go(); return true; }      // pressed again while it plays: straight in
    if (!sc || reducedMotion() || !sc.seen) { location.hash = to; return true; }
    // The shell has a hatch of its own for going into a room (lib/travel.js, the #hatch element): two leaves with
    // the room's number across them, which drive shut over the page and open on the room. Nothing queues in
    // front of that door: the room rides out and the eye sets off for its hatch, and the page is changed while
    // it is still on its way, so the leaves shut over the move. Without that door the room's own hatch opens and
    // its light takes the page. Any key or a second press while this plays goes straight in.
    const door = !!document.getElementById('hatch');
    const rect = sc.present(id, face, { centre: door ? document.documentElement.clientWidth / 2 : null, light: !door });
    if (!rect) { location.hash = to; return true; }
    let went = false, timer = 0;
    const skip = (ev) => { if (ev.type !== 'keydown' || !(ev.metaKey || ev.ctrlKey || ev.altKey || ['Shift', 'Tab'].includes(ev.key))) go(); };
    const done = () => { clearTimeout(timer); removeEventListener('keydown', skip, true); removeEventListener('pointerdown', skip, true); };
    const go = () => { if (went) return; went = true; done(); location.hash = to; };
    s.opening = { id, go, done };
    play('servo');
    timer = setTimeout(() => { if (!s.alive) return; if (door) go(); else { play('hatch'); flood(rect, go); } }, door ? LEAD : 170);
    setTimeout(() => { if (s.alive && s.opening?.go === go) { addEventListener('keydown', skip, true); addEventListener('pointerdown', skip, true); } }, 0);      // not the press that started it
    setTimeout(() => { if (s.alive && s.opening?.go === go) { done(); s.opening = null; scene.current?.release(); } }, 1500);      // still here: it was not a way out after all
    return true;
  };
  if (opener) opener.current = (id) => (flat || reducedMotion() || !scene.current?.seen ? false : open(id));

  useEffect(() => {
    const s = st.current; s.alive = true;
    // the tag rides on the room that is pointed at: the scene says where that is on the page, every frame it moves
    const track = (at) => {
      const el = tag.current, cv = canvas.current; if (!el || !cv) return;
      if (!at) { el.classList.remove('is-on'); return; }
      const x = at[0] + cv.offsetLeft, y = at[1] + cv.offsetTop, w = el.offsetWidth, room = el.parentElement.clientWidth, left = Math.max(0, Math.min(room - w, x - w / 2));
      el.style.transform = `translate(${Math.round(left)}px, ${Math.round(Math.max(-28, y - el.offsetHeight))}px)`;
      el.style.setProperty('--tag-stem', `${Math.round(Math.max(8, Math.min(w - 8, x - left)))}px`);
      el.classList.add('is-on');
    };
    const sc = createScene(canvas.current, { still: reducedMotion(), onTrack: track,
      onHot: (id, how) => { if (how) setTouch(how === 'touch'); if (id != null) play('hover'); live.current.onHot?.(id); },
      onOpen: (id, face, e) => open(id, face, e) });
    if (!sc) { setFlat(true); return undefined; }
    scene.current = sc;
    const fail = () => setFlat(true); canvas.current.addEventListener('scenefail', fail);
    return () => { s.alive = false; s.opening?.done(); s.opening = null; sc.destroy(); scene.current = null; };
  }, []);

  const place = (id, at, ms) => scene.current?.place(id, at, ms);
  const settle = () => { const s = st.current; s.cells?.forEach((id, slot) => id != null && place(id, L.xyz(slot), 0)); s.docks.forEach((d, id) => place(id, d.at, 0)); };      // everything where the logical state says it is, at once
  const animate = async (steps, token) => {
    if (reducedMotion() || !steps.length) return settle();
    const s = st.current, ms = Math.max(60, Math.min(300, 4600 / steps.length));
    s.moving = true;
    for (const m of steps) {
      if (s.token !== token) return;
      place(m.room, m.at || L.xyz(m.to), m.dock ? 640 : ms);
      play(m.dock ? 'dock' : 'slide');
      await sleep(m.dock ? 680 : ms * 0.9);
    }
    if (s.token === token) s.moving = false;
  };

  // the rooms that exist, the frame they stand in, and the ones that never move
  const ids = rooms.map((r) => r.id).join(','), extra = annex.map((r) => r.id).join(',') + '/' + (entrance?.id || '');
  useEffect(() => {
    const sc = scene.current; if (!sc) return;
    sc.frame({ W: L.W, H: L.H, D: L.D, docks: L.DOCKS.map((d) => d.at), annexCols: Math.ceil(annex.length / (L.H * L.D)), entrance: entrance ? entranceAt(L) : null });
    sc.rooms([...rooms.map((r) => ({ id: r.id, label: r.designation, kind: 'room' })), ...blanks.map((id) => ({ id, label: '', kind: 'dormant' })), ...annex.map((r) => ({ id: r.id, label: r.designation, kind: 'annex' })), ...(entrance ? [{ id: entrance.id, label: entrance.designation, kind: 'entrance' }] : [])]);
    annex.forEach((r, i) => sc.place(r.id, annexAt(i, L), 0));
    if (entrance) sc.place(entrance.id, entranceAt(L), 0);
  }, [L, ids, extra, flat, blanks.length]);

  // reconcile the lattice with the wanted order and the set of docked rooms
  useEffect(() => {
    const s = st.current, have = [...rooms.map((r) => r.id), ...blanks];
    if (!have.length || !scene.current) return;
    if (s.L !== L) { s.L = L; s.cells = null; s.docks.clear(); }       // the lattice changed size: seat everyone afresh
    const first = !s.cells;
    if (first) s.cells = L.arrange(seated.filter((id) => have.includes(id)));
    else settle();                      // an interrupted animation jumps to its end state first
    const token = ++s.token, steps = [];
    s.moving = false;
    // rooms leaving their dock slide back into the slot kept free for them
    for (const [id, d] of [...s.docks]) if (!bays.includes(id)) { s.docks.delete(id); s.cells[d.from] = id; steps.push({ room: id, to: d.from, dock: true }); }
    // rooms with a subject inside travel to a free docking bay and ride out
    for (const id of bays) {
      if (s.docks.has(id) || !have.includes(id)) continue;
      const bay = L.DOCKS.find((d) => ![...s.docks.values()].includes(d));
      if (!bay) break;
      const res = L.bring(s.cells, id, bay.from);
      if (!res) continue;
      steps.push(...res.moves.map((m) => ({ room: m.room, to: m.to })));
      s.cells = res.cells; s.cells[bay.from] = null; s.docks.set(id, bay);
      steps.push({ room: id, at: bay.at, dock: true });
    }
    // then the rest take their places, vacancies resting out of sight
    const reserved = new Set([...s.docks.values()].map((d) => d.from)), want = Array(L.SLOTS).fill(null), free = L.SEATS.filter((v) => !reserved.has(v));
    seated.filter((id) => have.includes(id) && !s.docks.has(id)).forEach((id, i) => { if (free[i] != null) want[free[i]] = id; });
    if (want.some((id, i) => id !== s.cells[i])) {
      const moves = L.solve(s.cells, want);
      if (moves) steps.push(...moves.map((m) => ({ room: m.room, to: m.to })));
      s.cells = want;
    }
    if (first) { settle(); const d = steps.filter((x) => x.dock); if (d.length) { s.docks.forEach((b, id) => place(id, L.xyz(b.from), 0)); setTimeout(() => animate(d, token), 700); } }
    else animate(steps, token).then(() => st.current.token === token && settle());
  }, [order.join(','), bays.join(','), ids, L, flat, tidy, blanks.length]);

  // what each room shows: its own light, and which one is pointed at
  useEffect(() => { const sc = scene.current; if (!sc) return; for (const r of all) sc.look(r.id, docked.includes(r.id) || (r.occupied || []).length ? 'live' : waiting.includes(r.id) && st.current.docks.has(r.id) ? 'next' : lamp(r)); });
  useEffect(() => { scene.current?.hot(hot); }, [hot]);
  useEffect(() => { const s = st.current; scene.current?.held(held); if (s.held != null && s.held !== held) play(held ? 'bolt' : 'dock'); s.held = held; }, [held]);
  // an occupied room's bay is its clock; a light key that is pressed leaves only its rooms lit
  const spent = docked.map((id) => `${id}:${clocks?.[id] ?? ''}`).join(',');
  useEffect(() => { const sc = scene.current; if (!sc) return; for (const r of all) sc.clock(r.id, docked.includes(r.id) && clocks?.[r.id] != null ? clocks[r.id] : null); }, [spent, flat]);
  useEffect(() => { scene.current?.spot(spot); }, [spot ? spot.join(',') : null, flat]);
  useEffect(() => { scene.current?.part(parted); }, [parted]);

  // a flinch for every action a live run finishes: the docked room flashes, red when the command failed
  useEffect(() => onPulse((p) => scene.current?.pulse(live.current.roomOfRun?.(p.run_id) || [...st.current.docks.keys()][0], !!p.exit_code)), []);

  // The idle shuffle. An episode is a run of shifts, a pause, and the same shifts taken back, last first. Each
  // shift is applied to the logical state as it starts, so whatever interrupts an episode (a new order, a room
  // docking) finds the lattice as it really is and carries on from there with legal slides.
  useEffect(() => {
    if (reducedMotion() || held || flat || !shuffling) return undefined;
    let alive = true, timer = 0, first = true;
    const s = st.current, sc = () => scene.current;
    const perform = async (sh, token, quick) => {
      s.cells = sh.cells;
      let longest = 0;
      sh.trains.forEach((t, k) => {
        const ms = (quick ? 560 : 720) + 260 * (t.by - 1) + (t.lift ? 120 : 0), lag = k * 170;
        longest = Math.max(longest, lag + ms + 55 * (t.moves.length - 1));
        t.moves.forEach((mv, i) => setTimeout(() => { if (alive && s.token === token) place(mv.room, L.xyz(mv.to), ms); }, lag + 55 * i));      // the room nearest the vacancy leads; the rest follow, coupled
        setTimeout(() => { if (alive && s.token === token) play('slide'); }, lag);
        setTimeout(() => { if (alive && s.token === token) { sc()?.thud(Math.min(1, 0.3 + 0.22 * t.moves.length)); if (t.moves.length > 1) play('dock'); } }, lag + ms * 0.9);
      });
      await sleep(longest + 40);
    };
    const episode = async () => {
      const token = s.token, done = [], going = () => alive && s.token === token && !s.moving && !s.opening;
      s.show = true;
      try {
        const busy = new Set([...s.docks.values()].map((d) => d.from)), n = 5 + Math.floor(Math.random() * 4);
        for (let i = 0; i < n && going(); i++) {
          const sh = L.shift(s.cells, busy, done[done.length - 1]);
          if (!sh) break;
          done.push(sh); await perform(sh, token); await sleep(140 + Math.random() * 380);
        }
        if (going()) await sleep(1600 + Math.random() * 1400);
        while (done.length && going()) { const sh = L.undo(s.cells, done.pop()); if (!sh) break; await perform(sh, token, true); await sleep(90); }
      } finally {
        s.show = false;
        if (done.length && s.token === token) setTidy((x) => x + 1);      // cut short with shifts still out (switched off, or the cube was held): the rooms slide home
      }
    };
    const wait = () => { timer = setTimeout(async () => {
      first = false;
      if (alive && !s.moving && !s.show && !s.opening && s.cells && !document.hidden && live.current.hot == null) await episode();
      if (alive) wait();
    }, first ? 2600 : 6000 + Math.random() * 5000); };
    wait();
    return () => { alive = false; clearTimeout(timer); };
  }, [L, held, flat, shuffling]);
  const setShuffle = (on) => { setShuffling(on); try { localStorage.setItem(SHUFFLE, on ? 'on' : 'off'); } catch { /* private mode: it lasts the visit */ } play('latch'); };

  // The keys, with the structure in focus: [ and ] (or , and .) point at the rooms one after another in the order
  // the list shows them, Enter opens the one pointed at, Escape points at none. The scene itself takes the arrows
  // (turn), + and - (distance) and Home.
  const onKey = (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const c = live.current, seq = [...(c.entrance ? [c.entrance.id] : []), ...c.order, ...c.annex.map((r) => r.id)], at = seq.indexOf(c.hot);
    const by = e.key === ']' || e.key === '.' ? 1 : e.key === '[' || e.key === ',' ? -1 : 0;
    if (by && seq.length) { const id = seq[at < 0 ? (by > 0 ? 0 : seq.length - 1) : (at + by + seq.length) % seq.length]; scene.current?.hot(id); c.onHot?.(id); play('hover'); }
    else if ((e.key === 'Enter' || e.key === ' ') && c.hot != null) open(c.hot);
    else if (e.key === 'Escape' && c.hot != null) { scene.current?.hot(null); c.onHot?.(null); }
    else return;
    e.preventDefault();
  };
  const cols = Math.ceil(annex.length / (L.H * L.D)), pointed = hot != null ? all.find((r) => r.id === hot) : null;
  return html`<div class=${cx('structure', cols && 'has-annex', flat && 'is-flat', held && 'is-held-cube')}>
    <canvas class="structure-canvas" ref=${canvas} tabindex="0" role="img" hidden=${flat} onKeyDown=${onKey} aria-label=${`The structure: ${rooms.length} rooms in a ${L.W} by ${L.H} by ${L.D} lattice${docked.length ? `, ${docked.length} occupied` : ''}${held ? ', held' : ''}. Drag or use the arrow keys to turn it, plus and minus to come closer or stand back. The bracket keys point at one room after another and Enter opens the one pointed at. The room list opens any room too.`}></canvas>
    ${!flat && html`<a class=${cx('structure-tag', touch && 'is-touch')} ref=${tag} href=${pointed ? href(pointed) : undefined} tabindex="-1" aria-hidden="true" onClick=${(e) => { if (pointed && open(pointed.id, null, e)) e.preventDefault(); }}>
      ${pointed && html`<span class="structure-tag-plate"><${Numeral} n=${pointed.designation} /><span class="structure-tag-text"><b>${pointed.title}</b>${say && html`<small>${say(pointed)}</small>`}</span>${touch && html`<span class="structure-tag-go">Open <${Icon} name="arrow" size=${12} /></span>`}</span>`}<i class="structure-tag-stem"></i></a>`}
    ${flat ? html`<div class="plan" role="list" aria-label="The rooms, as a floor plan">${all.map((r) => { const l = docked.includes(r.id) ? 'live' : lamp(r); return html`
        <a key=${r.id} role="listitem" href=${href(r)} class=${cx('plan-room', `is-${l}`, hot === r.id && 'is-hot', spot && !spot.includes(r.id) && 'is-unlit')} title=${r.title} onMouseEnter=${() => onHot?.(r.id)} onMouseLeave=${() => onHot?.(null)} onFocus=${() => onHot?.(r.id)} onBlur=${() => onHot?.(null)}><b>${r.designation}</b><span>${r.category}</span></a>`; })}</div>`
    : html`<div class="structure-tools" role="group" aria-label="The view">
        <button type="button" class="toolbtn" title="Turn it a quarter to the left" aria-label="Turn left" onClick=${() => scene.current?.turn(-Math.PI / 2)}><${Icon} name="turnl" /></button>
        <button type="button" class="toolbtn" title="Turn it a quarter to the right" aria-label="Turn right" onClick=${() => scene.current?.turn(Math.PI / 2)}><${Icon} name="turnr" /></button>
        <button type="button" class="toolbtn" title="Stand back" aria-label="Stand back" onClick=${() => scene.current?.zoom(1.22)}><svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="square" aria-hidden="true"><path d="M3 8h10" /></svg></button>
        <button type="button" class="toolbtn" title="Come closer" aria-label="Come closer" onClick=${() => scene.current?.zoom(1 / 1.22)}><${Icon} name="plus" /></button>
        <button type="button" class=${cx('toolbtn', parted && 'is-on')} aria-pressed=${String(parted)} title=${parted ? 'Close the structure up again' : 'Part the structure, to see the rooms inside it'} onClick=${() => { setParted(!parted); play('dock'); }}><${Icon} name=${parted ? 'close-up' : 'part'} /><span>${parted ? 'Close up' : 'Part'}</span></button>
${!reducedMotion() && html`<button type="button" class=${cx('toolbtn', shuffling && 'is-on')} aria-pressed=${String(shuffling)} title=${shuffling ? 'Stop the idle shuffle: the rooms stay where the order puts them' : 'Let the structure shift its rooms about while nothing else is happening'} aria-label="Idle shuffle" onClick=${() => setShuffle(!shuffling)}><${Icon} name="shuffle" /></button>`}
        <button type="button" class="toolbtn" title="Back to the view it opens with" aria-label="Reset the view" onClick=${() => scene.current?.home()}><${Icon} name="home" /></button>
      </div>`}
  </div>`;
}

// One room out of the structure, turning on its rails: how a dossier shows the room from outside. Its light
// says the same thing as on the cube page; an occupied room stands with its hatches open. Round it is a ring of
// studs, one for each of its traps, the lethal ones larger and red. Pointing at a trap in the dossier's list
// (anything with the class `trap`, in the order the room lists its traps) makes its stud burn; pressing the room
// holds its hatches open; it leans to the pointer. Without WebGL 2 there is nothing to show, and nothing is shown.
const SPECIMEN = { live: 'amber: a subject is inside', pass: 'lit: a subject got out', fail: 'red: nobody has got out', off: 'on standby: nobody has been in' };
export function Specimen({ id, label, state = 'off' }) {
  const canvas = useRef(), scene = useRef(null), [flat, setFlat] = useState(false);
  const checks = roomStore.value.find((r) => r.id === id)?.checks || [], lethal = checks.filter((c) => c.required).length, shape = checks.map((c) => (c.required ? 'L' : '.')).join('');
  useEffect(() => {
    const cv = canvas.current, sc = createScene(cv, { still: reducedMotion(), spin: reducedMotion() ? 0 : 0.00017, solo: true });
    if (!sc) { setFlat(true); return undefined; }
    const fail = () => setFlat(true); cv.addEventListener('scenefail', fail);
    sc.frame({ W: 1, H: 1, D: 1, docks: [] }); sc.rooms([{ id, label, kind: 'room' }]); sc.place(id, [0, 0, 0]); sc.look(id, state);
    scene.current = sc;
    // pressed, its hatches stand open; let go, they shut
    const down = () => sc.press(true), up = () => sc.press(false);
    // which trap is pointed at, by its place among the traps listed on the page
    const at = (e) => { const li = e.target?.closest?.('.trap'); sc.flare(li ? [...li.parentElement.querySelectorAll(':scope > .trap')].indexOf(li) : -1); };
    const away = (e) => { if (!e.relatedTarget?.closest?.('.trap')) sc.flare(-1); };
    const wires = [[cv, 'pointerdown', down], [window, 'pointerup', up], [window, 'pointercancel', up], [document, 'pointerover', at], [document, 'focusin', at], [document, 'pointerout', away], [document, 'focusout', away]];
    wires.forEach(([on, type, fn]) => on.addEventListener(type, fn));
    return () => { scene.current = null; wires.forEach(([on, type, fn]) => on.removeEventListener(type, fn)); sc.destroy(); };
  }, [id, label]);
  useEffect(() => { scene.current?.look(id, state); }, [state]);
  useEffect(() => { scene.current?.studs(checks.map((c) => ({ lethal: !!c.required }))); }, [id, label, shape]);
  return html`<figure class=${cx('specimen', flat && 'is-flat')} aria-hidden=${flat ? 'true' : undefined}>
    <canvas ref=${canvas} tabindex="0" role="img" aria-label=${`Room ${label} seen from outside, ${SPECIMEN[state] || SPECIMEN.off}${checks.length ? `, ringed by its ${checks.length} traps` : ''}. Drag or use the arrow keys to turn it; press it to open its hatches.`}></canvas>
    ${checks.length > 0 && html`<span class="specimen-traps">${checks.length} trap${checks.length > 1 ? 's' : ''}${lethal ? html` · <b>${lethal} lethal</b>` : ''}</span>`}
    <figcaption><i class=${`swatch swatch--${state}`}></i><span>${SPECIMEN[state] || SPECIMEN.off}</span></figcaption></figure>`;
}
