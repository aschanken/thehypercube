// Optional sound, synthesised with WebAudio. Off until the one toggle turns it on. No audio files.
import { signal } from './h.js';

export const soundOn = signal(false);
let ctx = null, bus = null, last = 0, budget = 0;
const ac = () => (ctx ||= new (window.AudioContext || window.webkitAudioContext)());
// Every voice goes through one bus: a trim, then a limiter, so that a shuffle's three trains landing together, or a
// burst of events, press against a ceiling and never clip.
function out() {
  if (bus) return bus;
  const a = ac(), trim = a.createGain(), lim = a.createDynamicsCompressor();
  trim.gain.value = 0.8;
  lim.threshold.value = -16; lim.knee.value = 10; lim.ratio.value = 12; lim.attack.value = 0.002; lim.release.value = 0.12;
  trim.connect(lim); lim.connect(a.destination);
  return (bus = trim);
}

export function toggleSound() {
  soundOn.value = !soundOn.value;
  if (soundOn.value) { ac().resume(); play('latch'); }
}

// One voice. f: pitch (or the middle of the band, for noise); f2: where it slides to; t: how long; g: how loud;
// at: seconds from now; lp: a low-pass over it (raw saws and squares are harsh; everything with edges gets one);
// rise: seconds to full level (a longer rise for a low voice, or its start is a click)
function tone({ f = 440, f2, type = 'sine', t = 0.08, g = 0.08, at = 0, noise = false, lp = 0, rise = 0.005, q = 1.2 }) {
  const a = ac(), t0 = a.currentTime + at, gain = a.createGain();
  gain.gain.setValueAtTime(0.0001, t0);
  gain.gain.linearRampToValueAtTime(g, t0 + Math.min(rise, t * 0.4));
  gain.gain.exponentialRampToValueAtTime(0.0001, t0 + t);
  let src, tail;
  if (noise) {
    const b = a.createBuffer(1, Math.ceil(a.sampleRate * t), a.sampleRate), d = b.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length);
    src = a.createBufferSource(); src.buffer = b;
    const flt = a.createBiquadFilter(); flt.type = 'bandpass'; flt.frequency.setValueAtTime(f, t0); flt.Q.value = q;
    if (f2) flt.frequency.exponentialRampToValueAtTime(f2, t0 + t);      // a sweep moves the band, not the hiss
    src.connect(flt); tail = flt;
  } else {
    src = a.createOscillator(); src.type = type; src.frequency.setValueAtTime(f, t0);
    if (f2) src.frequency.exponentialRampToValueAtTime(f2, t0 + t);
    tail = src;
  }
  if (lp) { const l = a.createBiquadFilter(); l.type = 'lowpass'; l.frequency.value = lp; l.Q.value = 0.5; tail.connect(l); tail = l; }
  tail.connect(gain); gain.connect(out()); src.start(t0); src.stop(t0 + t + 0.03);
}

const VOICES = {
  tick: () => tone({ f: 1800, noise: true, t: 0.025, g: 0.05 }),                 // an action ends
  notch: () => tone({ f: 240, type: 'square', t: 0.06, g: 0.045, lp: 900 }),     // ... with a non-zero exit
  probe: () => { tone({ f: 660, t: 0.07, g: 0.05 }); tone({ f: 990, t: 0.09, g: 0.04, at: 0.06 }); },
  latch: () => { tone({ f: 900, noise: true, t: 0.03, g: 0.08 }); tone({ f: 140, type: 'triangle', t: 0.09, g: 0.09, at: 0.015, rise: 0.008 }); },
  slide: () => tone({ f: 320, f2: 180, noise: true, t: 0.22, g: 0.045, rise: 0.02 }),
  dock: () => { tone({ f: 90, type: 'triangle', t: 0.22, g: 0.13, rise: 0.008 }); tone({ f: 1200, noise: true, t: 0.04, g: 0.06 }); },
  disarm: () => { tone({ f: 523, t: 0.09, g: 0.06 }); tone({ f: 784, t: 0.16, g: 0.06, at: 0.08 }); },
  spring: () => { tone({ f: 180, f2: 70, type: 'sawtooth', t: 0.3, g: 0.09, lp: 700, rise: 0.008 }); tone({ f: 2000, noise: true, t: 0.07, g: 0.07 }); },
  tripwire: () => { tone({ f: 880, type: 'square', t: 0.08, g: 0.05, lp: 2200 }); tone({ f: 880, type: 'square', t: 0.08, g: 0.05, at: 0.14, lp: 2200 }); },
  seal: () => { tone({ f: 70, type: 'triangle', t: 0.5, g: 0.17, rise: 0.012 }); tone({ f: 500, noise: true, t: 0.12, g: 0.08, at: 0.02 }); },
  clear: () => [392, 523, 659, 784].forEach((f, i) => tone({ f, t: 0.22, g: 0.055, at: i * 0.09 })),
  // the structure (components/structure.js)
  hover: () => tone({ f: 2400, noise: true, t: 0.018, g: 0.02, q: 2 }),          // a room is pointed at: a relay
  // a room rides out on its rails as the eye sets off for it, and stops dead: the whole of it is over before the
  // shell's door has shut
  servo: () => { tone({ f: 520, f2: 240, noise: true, t: 0.2, g: 0.05, rise: 0.015 }); tone({ f: 70, f2: 96, type: 'sawtooth', t: 0.2, g: 0.04, lp: 420, rise: 0.02 }); tone({ f: 110, type: 'triangle', t: 0.09, g: 0.08, at: 0.19, rise: 0.006 }); },
  hatch: () => { tone({ f: 1500, noise: true, t: 0.05, g: 0.07 }); tone({ f: 700, f2: 2000, noise: true, t: 0.32, g: 0.045, at: 0.03, rise: 0.03 }); tone({ f: 196, f2: 392, t: 0.34, g: 0.04, at: 0.03, rise: 0.03 }); },            // its hatch opens and the light comes out
  bolt: () => [0, 0.11, 0.22].forEach((at, i) => { tone({ f: 80 - i * 8, type: 'triangle', t: 0.2, g: 0.13, at, rise: 0.008 }); tone({ f: 1700, noise: true, t: 0.03, g: 0.06, at }); }),                                  // the cube is held: the bars run home, one layer after another
  // the shell (lib/travel.js, components/dispatch.js), when they want voices of their own
  shut: () => { tone({ f: 260, f2: 120, noise: true, t: 0.13, g: 0.05, rise: 0.01 }); tone({ f: 74, type: 'triangle', t: 0.16, g: 0.13, at: 0.12, rise: 0.006 }); tone({ f: 1400, noise: true, t: 0.03, g: 0.05, at: 0.12 }); },      // two leaves drive shut and meet
  drum: () => { tone({ f: 1100, noise: true, t: 0.02, g: 0.04, q: 3 }); tone({ f: 190, type: 'triangle', t: 0.05, g: 0.05, rise: 0.004 }); },      // a dial's drum stops on its number
};

// at most 14 small voices a second, so a burst of fifty events stays a texture and not a wall
export function play(name) {
  if (!soundOn.value) return;
  const t = performance.now();
  if (t - last > 1000) { last = t; budget = 0; }
  if (++budget > 14 && (name === 'tick' || name === 'notch' || name === 'hover')) return;
  try { VOICES[name]?.(); } catch {}
}
