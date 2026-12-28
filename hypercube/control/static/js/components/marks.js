// The marks a room or a preset has earned, drawn the same wherever its name appears: the cube's index and readout,
// the dossier, the launch bay, the Dock. Stock rooms carry no mark at all.
//   proven     a square seal in outline with a tick: its gates hold in the cube, and the seal is current
//   verified   the blue check: proven, and the Warden inspected this exact version and passed it. The only solid
//              blue thing in the interface
//   unproven / seal broken   no mark: a dashed seam and the words
// Presets: nothing until checked; an outline tick when its gates pass on paper; a filled steel tick once it has acted
// in the antechamber; the words when it changed since, or cannot be read.
import { html, cx } from '../lib/h.js';

const TICK = 'M4.3 8.4l2.5 2.5 4.9-5.4';
const ROOM = {
  proven: ['Proven', 'Proven: the idle subject fails it, its reference passes, every decoy fails, and its seal is current.'],
  verified: ['Verified by the Warden', 'Verified by the Warden: proven, and inspected and passed for this exact version of the room.'],
  draft: ['unproven', 'Unproven: it has not passed its gates in the cube. Install it on the Dock.'],
  'seal broken': ['seal broken', 'Seal broken: it was changed after it was proven. Install it again on the Dock.'],
};
const isAdded = (p) => p && p.origin === 'added';
export const roomState = (r) => (isAdded(r?.provenance) ? r.provenance.state : 'stock');
export const installed = (r) => ['proven', 'verified'].includes(roomState(r));

const Glyph = ({ kind, label }) => html`<svg class="xmark-glyph" width="14" height="14" viewBox="0 0 16 16" role=${label ? 'img' : undefined} aria-label=${label} aria-hidden=${label ? undefined : 'true'}>
  ${kind === 'solid' ? html`<rect x="1" y="1" width="14" height="14" class="xmark-fill" />` : html`<rect x="1.75" y="1.75" width="12.5" height="12.5" class="xmark-line" />`}
  <path d=${TICK} class="xmark-tick" /></svg>`;

// A room's mark. `word` sets the words beside it; without them the glyph carries the label for a screen reader.
export function RoomMark({ room, prov, word, class: c }) {
  const p = prov || room?.provenance;
  if (!isAdded(p)) return null;
  const [label, title] = ROOM[p.state] || ROOM.draft;
  if (p.state === 'proven' || p.state === 'verified') {
    return html`<span class=${cx('xmark', `xmark--${p.state}`, c)} title=${title}><${Glyph} kind=${p.state === 'verified' ? 'solid' : 'line'} label=${word ? null : label} />${word && html`<span class="xmark-word">${label}</span>`}</span>`;
  }
  return html`<span class=${cx('xmark xmark--seam', c)} title=${title}>${label}</span>`;
}

const PRESET = {
  checked: ['Checked', 'Checked: every gate on paper passes for this launch as it stands.'],
  proven: ['Proven in the antechamber', 'Proven: its gates pass on paper, and its agent acted in the antechamber, room 00.'],
  stale: ['changed since it was checked', 'Changed since it was checked: check it again.'],
  broken: ['broken', 'The file cannot be read as a preset.'],
};
// A preset's mark: nothing for one never checked (or whose last check failed: the ladder says why).
export function PresetMark({ p, word = true, class: c }) {
  const s = p?.state;
  if (!PRESET[s]) return null;
  const [label, title] = PRESET[s];
  if (s === 'checked' || s === 'proven') {
    return html`<span class=${cx('xmark', `xmark--preset-${s}`, c)} title=${title}><${Glyph} kind=${s === 'proven' ? 'solid' : 'line'} label=${word ? null : label} />${word && html`<span class="xmark-word">${label}</span>`}</span>`;
  }
  return html`<span class=${cx('xmark xmark--seam', s === 'broken' && 'xmark--broken', c)} title=${s === 'broken' && p.problem ? p.problem : title}>${label}</span>`;
}
