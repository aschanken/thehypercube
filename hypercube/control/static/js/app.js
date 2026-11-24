// The control room shell: top bar, hash routes, and the two worlds. Dark is the mechanism between rooms
// (cube, archive, launch bay, campaign); light is the inside of a room (a run, a dossier, the report).
import { html, render, cx, useState, useEffect } from './lib/h.js';
import { FIXTURES } from './lib/api.js';
import { session, liveRuns, boot, bootError, des } from './lib/store.js';
import { soundOn, toggleSound } from './lib/sound.js';
import { Mark, Icon, Lamp, Fault, Loading } from './components/ui.js';
import { CubeView } from './views/cube.js';
import { RunView } from './views/run.js';
import { RoomView } from './views/room.js';
import { ArchiveView } from './views/archive.js';
import { LaunchView } from './views/launch.js';
import { CampaignView } from './views/campaign.js';
import { AirlockView } from './views/airlock.js';
import { ReportView } from './views/report.js';

const ROUTES = [
  [/^\/?$/, () => html`<${CubeView} />`, 'machine', 'cube'],
  [/^\/airlock$/, () => html`<${AirlockView} />`, 'machine', 'airlock'],
  [/^\/room\/([^/]+)$/, (m) => html`<${RoomView} id=${m[1]} key=${m[1]} />`, 'room', 'cube'],
  [/^\/run\/([^/]+)$/, (m, q) => html`<${RunView} id=${m[1]} query=${q} key=${m[1] + (q.replay || '')} />`, 'room', 'cube'],
  [/^\/archive$/, (m, q) => html`<${ArchiveView} query=${q} />`, 'machine', 'archive'],
  [/^\/launch$/, (m, q) => html`<${LaunchView} query=${q} />`, 'machine', 'launch'],
  [/^\/campaign\/([^/]+)$/, (m) => html`<${CampaignView} id=${m[1]} key=${m[1]} />`, 'machine', 'archive'],
  [/^\/report\/([^/]+)$/, (m, q) => html`<${ReportView} id=${m[1]} query=${q} key=${m[1]} />`, 'room', 'archive'],
];
const parse = () => { const [path, qs = ''] = (location.hash.slice(1) || '/').split('?'); return { path, query: Object.fromEntries(new URLSearchParams(qs)) }; };

function TopBar({ tab }) {
  const live = liveRuns.value, s = session.value;
  const nav = [['cube', '#/', 'Cube'], ['archive', '#/archive', 'Archive'], ['launch', '#/launch', 'Launch bay']];
  return html`<header class="topbar">
    <a class="brand" href="#/" aria-label="TheHypercube, home"><${Mark} /><span>TheHypercube</span></a>
    <nav aria-label="Main">${nav.map(([id, href, name]) => html`<a href=${href} class=${cx(tab === id && 'is-here')} aria-current=${tab === id ? 'page' : undefined}>${name}</a>`)}</nav>
    <span class="topbar-right">
      ${live.length ? html`<a class="livechip" href=${`#/run/${live[0].run_id}`}><${Lamp} state="live" pulse /><span>room ${des(live[0].task)}</span><b>${live[0].label}</b></a>` : html`<span class="livechip is-idle"><${Lamp} state="off" /><span>idle</span></span>`}
      <button type="button" class="iconbtn" aria-pressed=${String(soundOn.value)} aria-label=${soundOn.value ? 'Sound on' : 'Sound off'} title="Sound" onClick=${toggleSound}><${Icon} name=${soundOn.value ? 'sound' : 'mute'} /></button>
      ${s?.user && html`<a class="who" href="#/airlock" title=${`Signed in by ${s.method}`}>${s.user.split('@')[0]}</a>`}
    </span></header>`;
}

function App() {
  const [route, setRoute] = useState(parse());
  useEffect(() => { const on = () => { setRoute(parse()); scrollTo(0, 0); }; addEventListener('hashchange', on); return () => removeEventListener('hashchange', on); }, []);
  const s = session.value;
  let hit = null;
  for (const [re, view, world, tab] of ROUTES) { const m = re.exec(route.path); if (m) { hit = { el: () => view(m, route.query), world, tab }; break; } }
  const gate = s && !s.signed_in && route.path !== '/airlock';
  if (gate) hit = { el: () => html`<${AirlockView} />`, world: 'machine', tab: 'airlock' };
  const world = hit?.world || 'machine';
  useEffect(() => { document.documentElement.dataset.world = world; }, [world]);
  return html`<div class=${cx('app', `world-${world}`, hit?.tab === 'airlock' && 'is-airlock')}>
    <a class="skip" href="#main">Skip to content</a>
    ${hit?.tab !== 'airlock' && html`<${TopBar} tab=${hit?.tab} />`}
    ${FIXTURES && html`<div class="fixture-flag" title="This page is fed by design fixtures, not a server">fixtures</div>`}
    <main id="main" class=${`view view--${world}`} key=${route.path}>
      ${bootError.value ? html`<${Fault} error=${bootError.value} retry=${() => { bootError.value = null; boot(); }} />` : !s ? html`<${Loading} what="Waking the mechanism" />` : hit ? hit.el() : html`<${Fault} error=${`There is no room at ${route.path}`} />`}
    </main></div>`;
}

boot();
render(html`<${App} />`, document.getElementById('app'));
