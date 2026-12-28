// The occupied-room plate in the top bar. It reads as one plate but is three places:
//   the lamp and "room 02"   the room's dossier
//   the name                 the campaign the subject is on (or, for a bare run, the attempt itself)
//   the latch (wide screens) drops the campaign's helm out of the plate, under the bar
// On a phone the latch is not drawn: the plate is pressed and held instead. While it is held a band burns along
// its lower edge, like an occupied room's clock, and when the band is full the helm drops; letting go sooner is
// an ordinary tap. Only while a campaign is running: a bare run has no campaign controls to drop.
import { html, cx, useState, useEffect, useRef } from '../lib/h.js';
import { liveRuns, campaigns, des } from '../lib/store.js';
import { Lamp, Icon, Name } from './ui.js';
import { CampaignHelm } from './helm.js';
import { play } from '../lib/sound.js';

export const HOLD_MS = 480;          // long enough not to fire on a tap or a scroll, short enough not to feel stuck
const SLOP = 10;                     // a finger that wanders further than this is scrolling, not pressing

export function Occupant() {
  const live = liveRuns.value, run = live[0];
  const camp = run?.campaign ? campaigns.value.find((c) => c.id === run.campaign) : null;
  const helmed = !!camp && camp.status === 'running';
  const [open, setOpen] = useState(false), [charging, setCharging] = useState(false);
  const box = useRef(), pop = useRef(), latch = useRef(), press = useRef({ t: 0, x: 0, y: 0, fired: false, touch: false });

  const drop = (on) => { setOpen(on); play(on ? 'dock' : 'latch'); };
  // the helm folds back up on Escape, on a press anywhere else, when the page changes, or when the campaign ends
  useEffect(() => {
    if (!open) return undefined;
    const out = (e) => { if (!box.current?.contains(e.target) && !pop.current?.contains(e.target)) setOpen(false); };
    const key = (e) => { if (e.key === 'Escape') { setOpen(false); latch.current?.focus(); } };
    const away = () => setOpen(false);
    addEventListener('pointerdown', out); addEventListener('keydown', key); addEventListener('hashchange', away);
    return () => { removeEventListener('pointerdown', out); removeEventListener('keydown', key); removeEventListener('hashchange', away); };
  }, [open]);
  useEffect(() => { if (!helmed) setOpen(false); }, [helmed]);
  useEffect(() => () => clearTimeout(press.current.t), []);

  if (!run) return html`<span class="livechip is-idle"><${Lamp} state="off" /><span>idle</span></span>`;

  const cancel = () => { clearTimeout(press.current.t); press.current.t = 0; setCharging(false); };
  const down = (e) => {
    if (pop.current?.contains(e.target)) return;          // a press inside the dropped helm is the helm's
    press.current.touch = e.pointerType !== 'mouse';
    if (!helmed || e.button !== 0) return;
    cancel(); press.current = { ...press.current, x: e.clientX, y: e.clientY, fired: false };
    setCharging(true);
    press.current.t = setTimeout(() => { press.current.t = 0; press.current.fired = true; setCharging(false); navigator.vibrate?.(14); drop(!open); }, HOLD_MS);
  };
  const move = (e) => { if (press.current.t && Math.hypot(e.clientX - press.current.x, e.clientY - press.current.y) > SLOP) cancel(); };
  // the press that dropped the helm must not also follow the link it started on
  const swallow = (e) => { if (press.current.fired) { press.current.fired = false; e.preventDefault(); e.stopPropagation(); } };

  const more = live.length - 1, room = `Room ${des(run.task)}`;
  const nameHref = camp ? `#/campaign/${camp.id}` : `#/run/${run.run_id}`, nameText = camp ? camp.label : run.label;
  const tip = `${room} is occupied by ${run.label}${more ? `, and ${more} more ${more > 1 ? 'rooms are' : 'room is'} occupied` : ''}`;
  const hint = helmed ? '. Press and hold for the campaign controls' : '';
  return html`<span class=${cx('livechip livechip--run occupant', helmed && 'is-helmed', open && 'is-open', charging && 'is-charging')} ref=${box} style=${`--hold:${HOLD_MS}ms`}
      onPointerDown=${down} onPointerMove=${move} onPointerUp=${cancel} onPointerCancel=${cancel} onPointerLeave=${cancel}
      onClickCapture=${swallow} onContextMenu=${(e) => { if (helmed && press.current.touch && !pop.current?.contains(e.target)) e.preventDefault(); }}>
    <a class="occupant-room" href=${`#/room/${run.task}`} title=${`${tip}. Open the room${hint}`} draggable="false"><${Lamp} state="live" pulse /><span>room ${des(run.task)}</span></a>
    <a class="occupant-name" href=${nameHref} title=${`${camp ? `${nameText}: open the campaign` : `${nameText}: watch the attempt`}${hint}`} draggable="false"><b><${Name} text=${nameText} tail=${12} title=${false} /></b>${more > 0 && html`<i class="livechip-more">+${more}</i>`}</a>
    ${helmed && html`<button type="button" class="occupant-latch" ref=${latch} aria-expanded=${String(open)} aria-haspopup="dialog" aria-label=${open ? 'Fold the campaign controls away' : `Campaign controls for ${camp.label}`} title=${open ? 'Fold the helm away' : 'The campaign controls, here'} onClick=${() => drop(!open)}><${Icon} name="down" size=${14} /></button>`}
    <i class="occupant-charge" aria-hidden="true"></i>
    ${open && camp && html`<div class="occupant-pop" ref=${pop} role="dialog" aria-label=${`Campaign controls: ${camp.label}`}>
      <${CampaignHelm} c=${camp} />
      <button type="button" class="occupant-fold" onClick=${() => drop(false)}><${Icon} name="up" size=${12} /><span>Fold away</span><kbd>Esc</kbd></button>
    </div>`}
  </span>`;
}
