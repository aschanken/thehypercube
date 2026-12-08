// The control room shell: top bar, hash routes, and the two worlds. Dark is the mechanism between rooms
// (cube, archive, launch bay, campaign); light is the inside of a room (a run, a dossier, the report).
import { html, render, cx, useState, useEffect, useErrorBoundary } from './lib/h.js';
import { FIXTURES } from './lib/api.js';
import { session, liveRuns, hold, boot, bootError, des, link, notices, dismiss, notifyOn, notifyState, toggleNotify } from './lib/store.js';
import { soundOn, toggleSound } from './lib/sound.js';
import { Mark, Icon, Lamp, Fault, Loading, Name } from './components/ui.js';
import { HoldControl, HoldBar } from './components/hold.js';
import { Dispatch } from './components/dispatch.js';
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
  [/^\/?$/, () => html`<${CubeView} />`, 'machine', 'cube'],
  [/^\/airlock$/, () => html`<${AirlockView} />`, 'machine', 'airlock'],
  [/^\/room\/([^/]+)$/, (m) => html`<${RoomView} id=${m[1]} key=${m[1]} />`, 'room', 'cube'],
  [/^\/run\/([^/]+)$/, (m, q) => html`<${RunView} id=${m[1]} query=${q} key=${m[1] + (q.replay || '')} />`, 'room', 'cube'],
  [/^\/archive$/, (m, q) => html`<${ArchiveView} query=${q} />`, 'machine', 'archive'],
  [/^\/launch$/, (m, q) => html`<${LaunchView} query=${q} />`, 'machine', 'launch'],
  [/^\/campaign\/([^/]+)$/, (m) => html`<${CampaignView} id=${m[1]} key=${m[1]} />`, 'machine', 'archive'],
  [/^\/dock$/, () => html`<${DockView} />`, 'machine', 'dock'],
  [/^\/guide$/, () => html`<${GuideView} />`, 'machine', 'guide'],
  [/^\/report\/([^/]+)$/, (m, q) => html`<${ReportView} id=${m[1]} query=${q} key=${m[1]} />`, 'room', 'archive'],
];
const parse = () => { const [path, qs = ''] = (location.hash.slice(1) || '/').split('?'); return { path, query: Object.fromEntries(new URLSearchParams(qs)) }; };

function TopBar({ tab }) {
  const live = liveRuns.value, s = session.value;
  const nav = [['cube', '#/', 'Cube'], ['archive', '#/archive', 'Archive'], ['launch', '#/launch', 'Launch bay', 'Launch'], ['dock', '#/dock', 'Dock'], ['guide', '#/guide', 'Guide']];
  return html`<header class="topbar">
    <span class="brandrow"><a class="brand" href="#/" aria-label="TheHypercube, home"><${Mark} /><span>TheHypercube</span></a><${Version} /></span>
    <nav aria-label="Main">${nav.map(([id, href, name, short]) => html`<a href=${href} class=${cx(tab === id && 'is-here')} aria-current=${tab === id ? 'page' : undefined}>${short ? html`<span class="nav-long">${name}</span><span class="nav-short" aria-hidden="true">${short}</span>` : name}</a>`)}</nav>
    <span class="topbar-right">
      ${live.length ? html`<a class="livechip livechip--run" href=${`#/run/${live[0].run_id}`} title=${`Room ${des(live[0].task)} is occupied by ${live[0].label}${live.length > 1 ? `, and ${live.length - 1} more ${live.length > 2 ? 'rooms are' : 'room is'} occupied` : ''}`}><${Lamp} state="live" pulse /><span>room ${des(live[0].task)}</span><b><${Name} text=${live[0].label} tail=${12} title=${false} /></b>${live.length > 1 && html`<i class="livechip-more">+${live.length - 1}</i>`}</a>` : html`<span class="livechip is-idle"><${Lamp} state="off" /><span>idle</span></span>`}
      ${s?.signed_in && html`<${HoldControl} />`}
      ${link.value === 'lost' && html`<span class="livechip is-lost" role="status" title="The connection to the server dropped. The page keeps trying; what you see may be stale."><${Lamp} state="fail" pulse /><span class="lost-long">reconnecting</span><span class="lost-short" aria-hidden="true">offline</span></span>`}
      ${s?.signed_in && html`<button type="button" class="qd-open" title="Go to a room, a subject, a campaign or a report" aria-label="Quick dispatch" onClick=${() => dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true }))}><span>go to</span><kbd>/</kbd></button>`}
      ${notifyState() !== 'unsupported' && html`<button type="button" class="iconbtn" aria-pressed=${String(notifyOn.value)} disabled=${notifyState() === 'denied'} aria-label=${notifyOn.value ? 'Browser notifications on' : 'Browser notifications off'} title=${notifyState() === 'denied' ? 'Notifications are blocked for this site in the browser' : notifyOn.value ? 'Notifying when a campaign ends or a report is filed' : 'Notify me when a campaign ends or a report is filed'} onClick=${toggleNotify}><${Icon} name=${notifyOn.value ? 'bell' : 'belloff'} /></button>`}
      <button type="button" class="iconbtn" aria-pressed=${String(soundOn.value)} aria-label=${soundOn.value ? 'Sound on' : 'Sound off'} title="Sound" onClick=${toggleSound}><${Icon} name=${soundOn.value ? 'sound' : 'mute'} /></button>
      ${s?.signed_in && s.claude?.access && html`<a class="livechip is-idle livechip--claude" href="#/airlock" title=${`The Operator and the Warden reach Claude by ${s.claude.access.using === 'key' ? 'API key' : 'sign-in'}${s.claude.ready ? '' : ', which is not answering'}. Press to change it.`}><${Lamp} state=${s.claude.ready ? (s.claude.access.using === 'key' ? 'live' : 'pass') : 'fail'} /><span>Claude</span><b>${s.claude.access.using === 'key' ? 'API key' : 'sign-in'}</b></a>`}
      ${s?.signed_in && html`<a class="who" href="#/airlock" title=${`Signed in by ${s.method === 'key' ? 'access key' : s.method}`}>${s.method === 'key' ? 'signed in' : String(s.name || s.user || '').split('@')[0]}</a>`}
    </span></header>`;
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
  useEffect(() => { const on = () => { setRoute(parse()); scrollTo(0, 0); }; addEventListener('hashchange', on); if (parse().path !== route.path || location.hash.includes('?')) setRoute(parse()); /* the hash may have moved between first render and this listener */ return () => removeEventListener('hashchange', on); }, []);
  const s = session.value;
  let hit = null;
  for (const [re, view, world, tab] of ROUTES) { const m = re.exec(route.path); if (m) { hit = { el: () => view(m, route.query), world, tab }; break; } }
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
