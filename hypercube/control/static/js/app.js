// The control room shell: top bar, hash routes, and the two worlds. Dark is the mechanism between rooms
// (cube, archive, launch bay, campaign); light is the inside of a room (a run, a dossier, the report).
import { html, render, cx, useState, useEffect, useLayoutEffect, useRef, useErrorBoundary } from './lib/h.js';
import { FIXTURES } from './lib/api.js';
import { session, liveRuns, hold, boot, bootError, des, roomById, link, notices, dismiss, notifyOn, notifyState, toggleNotify } from './lib/store.js';
import { soundOn, toggleSound } from './lib/sound.js';
import { Mark, Icon, Lamp, Fault, Loading, Name } from './components/ui.js';
import { HoldControl, HoldBar } from './components/hold.js';
import { Dispatch, openDispatch } from './components/dispatch.js';
import { travel, course, doorSays } from './lib/travel.js';
import { Version } from './components/changelog.js';
import { CubeView } from './views/cube.js';
import { RunView } from './views/run.js';
import { RoomView } from './views/room.js';
import { ArchiveView } from './views/archive.js';
import { LaunchView } from './views/launch.js';
import { CampaignView } from './views/campaign.js';
import { AirlockView } from './views/airlock.js';
import { ReportView } from './views/report.js';
import { GuideView } from './views/guide.js';
import { DockView } from './views/dock.js';

const ROUTES = [
  [/^\/?$/, () => html`<${CubeView} />`, 'machine', 'cube', 0],
  [/^\/airlock$/, () => html`<${AirlockView} />`, 'machine', 'airlock', 0],
  [/^\/room\/([^/]+)$/, (m) => html`<${RoomView} id=${m[1]} key=${m[1]} />`, 'room', 'cube', 1],
  [/^\/run\/([^/]+)$/, (m, q) => html`<${RunView} id=${m[1]} query=${q} key=${m[1] + (q.replay || '')} />`, 'room', 'cube', 2],
  [/^\/archive$/, (m, q) => html`<${ArchiveView} query=${q} />`, 'machine', 'archive', 0],
  [/^\/launch$/, (m, q) => html`<${LaunchView} query=${q} />`, 'machine', 'launch', 0],
  [/^\/campaign\/([^/]+)$/, (m) => html`<${CampaignView} id=${m[1]} key=${m[1]} />`, 'machine', 'archive', 1],
  [/^\/dock$/, () => html`<${DockView} />`, 'machine', 'dock', 0],
  [/^\/guide$/, () => html`<${GuideView} />`, 'machine', 'guide', 0],
  [/^\/report\/([^/]+)$/, (m, q) => html`<${ReportView} id=${m[1]} query=${q} key=${m[1]} />`, 'room', 'archive', 2],
];
// Each route says which world it is in, which tab it lights and how deep it lies: lib/travel.js reads the way from
// one place to the next off those three.
const place = (path) => { for (const [re, view, world, tab, depth] of ROUTES) { const m = re.exec(path); if (m) return { m, view, world, tab, depth }; } return null; };
// The number the hatch carries: the room a dossier's address names, or the room a live attempt is known to be in.
// Any other attempt's address does not say which room it was, so the leaves are left bare rather than guessed.
const numeral = (path) => { const m = /^\/(room|run)\/([^/]+)$/.exec(path); if (!m) return ''; const id = decodeURIComponent(m[2]); return roomById.value.get(m[1] === 'room' ? id : liveRuns.value.find((r) => r.run_id === id)?.task)?.designation || ''; };
const parse = () => { const [path, qs = ''] = (location.hash.slice(1) || '/').split('?'); return { path, query: Object.fromEntries(new URLSearchParams(qs)) }; };

const NAV = [['cube', '#/', 'Cube', 'Cube', 'rooms'], ['archive', '#/archive', 'Archive', 'Archive', 'drawers'], ['launch', '#/launch', 'Launch bay', 'Launch', 'send'], ['dock', '#/dock', 'Dock', 'Dock', 'intake'], ['guide', '#/guide', 'Guide', 'Guide', 'book']];

function TopBar({ tab }) {
  const live = liveRuns.value, s = session.value, nav = useRef();
  // The index: one lit carriage on the rail under the tabs. It is measured, not guessed, so it rides to the tab
  // that is lit whatever the words weigh in this font and at this width.
  useLayoutEffect(() => {
    const el = nav.current; if (!el) return undefined;
    const put = () => { const a = el.querySelector('.is-here'); el.classList.toggle('has-index', !!a); if (a) { el.style.setProperty('--nav-at', `${a.offsetLeft}px`); el.style.setProperty('--nav-w', `${a.offsetWidth}px`); } };
    put(); requestAnimationFrame(() => el.classList.add('is-riding'));       // placed first, then it rides
    document.fonts?.ready.then(put);                                          // the words weigh something else once the face has loaded
    const ro = new ResizeObserver(put); ro.observe(el);
    return () => ro.disconnect();
  }, [tab]);
  return html`<header class="topbar">
    <span class="brandrow"><a class="brand" href="#/" aria-label="TheHypercube, home"><${Mark} /><span>TheHypercube</span></a><${Version} /></span>
    <nav aria-label="Main" ref=${nav}>${NAV.map(([id, href, name, short]) => html`<a href=${href} class=${cx(tab === id && 'is-here')} aria-current=${tab === id ? 'page' : undefined}>${short !== name ? html`<span class="nav-long">${name}</span><span class="nav-short" aria-hidden="true">${short}</span>` : name}</a>`)}<i class="nav-index" aria-hidden="true"></i></nav>
    <span class="topbar-right">
      ${live.length ? html`<a class="livechip livechip--run" href=${`#/run/${live[0].run_id}`} title=${`Room ${des(live[0].task)} is occupied by ${live[0].label}${live.length > 1 ? `, and ${live.length - 1} more ${live.length > 2 ? 'rooms are' : 'room is'} occupied` : ''}`}><${Lamp} state="live" pulse /><span>room ${des(live[0].task)}</span><b><${Name} text=${live[0].label} tail=${12} title=${false} /></b>${live.length > 1 && html`<i class="livechip-more">+${live.length - 1}</i>`}</a>` : html`<span class="livechip is-idle"><${Lamp} state="off" /><span>idle</span></span>`}
      ${s?.signed_in && html`<${HoldControl} />`}
      ${link.value === 'lost' && html`<span class="livechip is-lost" role="status" title="The connection to the server dropped. The page keeps trying; what you see may be stale."><${Lamp} state="fail" pulse /><span class="lost-long">reconnecting</span><span class="lost-short" aria-hidden="true">offline</span></span>`}
      ${s?.signed_in && html`<button type="button" class="qd-open" title="Go to a room, a subject, a campaign or a report" aria-label="Quick dispatch" onClick=${openDispatch}><span>go to</span><kbd>/</kbd></button>`}
      ${notifyState() !== 'unsupported' && html`<button type="button" class="iconbtn" aria-pressed=${String(notifyOn.value)} disabled=${notifyState() === 'denied'} aria-label=${notifyOn.value ? 'Browser notifications on' : 'Browser notifications off'} title=${notifyState() === 'denied' ? 'Notifications are blocked for this site in the browser' : notifyOn.value ? 'Notifying when a campaign ends or a report is filed' : 'Notify me when a campaign ends or a report is filed'} onClick=${toggleNotify}><${Icon} name=${notifyOn.value ? 'bell' : 'belloff'} /></button>`}
      <button type="button" class="iconbtn" aria-pressed=${String(soundOn.value)} aria-label=${soundOn.value ? 'Sound on' : 'Sound off'} title="Sound" onClick=${toggleSound}><${Icon} name=${soundOn.value ? 'sound' : 'mute'} /></button>
      ${s?.signed_in && s.claude?.access && html`<a class="livechip is-idle livechip--claude" href="#/airlock" title=${`The Operator and the Warden reach Claude by ${s.claude.access.using === 'key' ? 'API key' : 'sign-in'}${s.claude.ready ? '' : ', which is not answering'}. Press to change it.`}><${Lamp} state=${s.claude.ready ? (s.claude.access.using === 'key' ? 'live' : 'pass') : 'fail'} /><span>Claude</span><b>${s.claude.access.using === 'key' ? 'API key' : 'sign-in'}</b></a>`}
      ${s?.signed_in && html`<a class="who" href="#/airlock" title=${`Signed in by ${s.method === 'key' ? 'access key' : s.method}`}>${s.method === 'key' ? 'signed in' : String(s.name || s.user || '').split('@')[0]}</a>`}
    </span></header>`;
}

// A phone's navigation: a rail of five keys along the bottom edge, under the thumb, and a sixth that opens the
// dial. The lit carriage rides the rail's top edge to the key that is here. The top bar keeps the readouts.
function Rail({ tab, dial }) {
  const at = NAV.findIndex(([id]) => id === tab);
  return html`<nav class=${cx('rail', at < 0 && 'is-nowhere')} aria-label="Main" style=${`--rail-at:${Math.max(0, at)}`}>
    ${NAV.map(([id, href, , short, icon]) => html`<a href=${href} class=${cx('rail-key', tab === id && 'is-here')} aria-current=${tab === id ? 'page' : undefined}><${Icon} name=${icon} size=${18} /><span>${short}</span></a>`)}
    ${dial && html`<button type="button" class="rail-key rail-key--dial" aria-label="Quick dispatch: go to a room, a subject, a campaign or a report" onClick=${openDispatch}><${Icon} name="dial" size=${18} /><span>Go to</span></button>`}
    <i class="rail-index" aria-hidden="true"></i></nav>`;
}

// One view failing to draw must not take the control room with it: without this, an error thrown while a view
// renders leaves the page half-drawn and deaf to every link until it is reloaded. The guard is keyed by the
// address, so going anywhere else starts clean.
function Guard({ children }) {
  const [error, reset] = useErrorBoundary((e) => console.error(e));
  if (!error) return children;
  return html`<div class="chamber"><${Fault} error=${`This page could not be drawn: ${error?.message || error}`} retry=${reset} />
    <p class="quiet" style="padding: 0 var(--s-4)">The rest of the control room still works. <a class="link" href="#/">Back to the structure</a></p></div>`;
}

function App() {
  const [route, setRoute] = useState(parse());
  // Going somewhere: the way there is read off the two places (lib/travel.js), and the page is swapped inside
  // the journey. A change of the query alone (a lens, a tab) is the same place, so nothing travels.
  useEffect(() => {
    let here = route;
    const on = () => {
      const next = parse(), was = here, a = place(here.path), b = place(next.path), kind = next.path !== here.path ? course(a, b) : null;
      here = next;
      travel(kind, () => { if (b && session.value?.signed_in !== false) document.documentElement.dataset.world = b.world; setRoute(next); scrollTo(0, 0); }, numeral(kind === 'open' ? next.path : kind === 'shut' ? was.path : ''));
    };
    addEventListener('hashchange', on);
    if (parse().path !== route.path || location.hash.includes('?')) { here = parse(); setRoute(here); } /* the hash may have moved between first render and this listener */
    return () => removeEventListener('hashchange', on);
  }, []);
  const s = session.value;
  let hit = null;
  const p = place(route.path);
  if (p) hit = { el: () => p.view(p.m, route.query), world: p.world, tab: p.tab };
  const gate = s && !s.signed_in && route.path !== '/airlock';
  if (gate) hit = { el: () => html`<${AirlockView} />`, world: 'machine', tab: 'airlock' };
  const world = hit?.world || 'machine';
  useEffect(() => { document.documentElement.dataset.world = world; }, [world]);
  return html`<div class=${cx('app', `world-${world}`, hit?.tab === 'airlock' && 'is-airlock', hold.value?.held && 'is-cube-held')}>
    <a class="skip" href="#main">Skip to content</a>
    ${hit?.tab !== 'airlock' && html`<${TopBar} tab=${hit?.tab} />`}
    ${hit?.tab !== 'airlock' && s?.signed_in && html`<${HoldBar} />`}
    ${FIXTURES && html`<div class="fixture-flag" title="This page is fed by design fixtures, not a server">fixtures</div>`}
    <main id="main" class=${`view view--${world}`} key=${route.path}>
      ${bootError.value ? html`<${Fault} error=${bootError.value} retry=${() => { bootError.value = null; boot(); }} />` : !s ? html`<${Loading} what="Waking the mechanism" />` : hit ? html`<${Guard} key=${route.path}>${hit.el()}<//>` : html`<${Fault} error=${`There is no room at ${route.path}`} />`}
    </main>
    <div id="hatch" class="pagedoor" data-state="idle" aria-hidden="true"><div class="pagedoor-leaf pagedoor-leaf--l"><b>${doorSays.value.slice(0, Math.ceil(doorSays.value.length / 2))}</b></div><div class="pagedoor-leaf pagedoor-leaf--r"><b>${doorSays.value.slice(Math.ceil(doorSays.value.length / 2))}</b></div></div>
    ${hit?.tab !== 'airlock' && html`<${Rail} tab=${hit?.tab} dial=${!!s?.signed_in} />`}
    ${s?.signed_in && hit?.tab !== 'airlock' && html`<${Dispatch} />`}
    <div class="notices" role="status" aria-live="polite">${notices.value.map((n) => html`<div key=${n.id} class=${cx('notice', n.tone && `notice--${n.tone}`)}><a href=${n.href} onClick=${() => dismiss(n.id)}>${n.text}</a><button type="button" class="iconbtn" aria-label="Dismiss" onClick=${() => dismiss(n.id)}><${Icon} name="x" size=${12} /></button></div>`)}</div></div>`;
}

boot();
render(html`<${App} />`, document.getElementById('app'));

// The inspection light: on a machine page, the plate under the pointer is lit from where the pointer is. One
// listener, one write a frame; a finger has no pointer to follow, so touch gets none.
if (matchMedia('(hover: hover) and (pointer: fine)').matches) {
  let lit = null, at = null, raf = 0;
  const paint = () => {
    raf = 0;
    const el = at.target instanceof Element ? at.target.closest('.view--machine .plate, .view--machine .panel') : null;
    if (lit && lit !== el) lit.classList.remove('is-lit');
    lit = el;
    if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty('--mx', `${Math.round(at.clientX - r.left)}px`); el.style.setProperty('--my', `${Math.round(at.clientY - r.top)}px`);
    el.classList.add('is-lit');
  };
  addEventListener('pointermove', (e) => { at = e; raf ||= requestAnimationFrame(paint); }, { passive: true });
}
