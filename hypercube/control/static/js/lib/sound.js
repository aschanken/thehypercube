// Optional sound, synthesised with WebAudio. Off until the one toggle turns it on. No audio files.
import { signal } from './h.js';

export const soundOn = signal(false);
let ctx = null, last = 0, budget = 0;
const ac = () => (ctx ||= new (window.AudioContext || window.webkitAudioContext)());

export function toggleSound() {
  soundOn.value = !soundOn.value;
  if (soundOn.value) { ac().resume(); play('latch'); }
}

function tone({ f = 440, f2, type = 'sine', t = 0.08, g = 0.08, at = 0, noise = false }) {
  const a = ac(), t0 = a.currentTime + at, gain = a.createGain();
  gain.gain.setValueAtTime(0, t0);
  gain.gain.linearRampToValueAtTime(g, t0 + 0.004);
  gain.gain.exponentialRampToValueAtTime(0.0001, t0 + t);
  let src;
  if (noise) {
    const b = a.createBuffer(1, Math.ceil(a.sampleRate * t), a.sampleRate), d = b.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length);
    src = a.createBufferSource(); src.buffer = b;
    const flt = a.createBiquadFilter(); flt.type = 'bandpass'; flt.frequency.value = f; flt.Q.value = 1.2;
    src.connect(flt); flt.connect(gain);
  } else {
    src = a.createOscillator(); src.type = type; src.frequency.setValueAtTime(f, t0);
    if (f2) src.frequency.exponentialRampToValueAtTime(f2, t0 + t);
    src.connect(gain);
  }
  gain.connect(a.destination); src.start(t0); src.stop(t0 + t + 0.02);
}

const VOICES = {
  tick: () => tone({ f: 1800, noise: true, t: 0.025, g: 0.05 }),                 // an action ends
  notch: () => tone({ f: 240, type: 'square', t: 0.06, g: 0.04 }),               // ... with a non-zero exit
  probe: () => { tone({ f: 660, t: 0.07, g: 0.05 }); tone({ f: 990, t: 0.09, g: 0.04, at: 0.06 }); },
  latch: () => { tone({ f: 900, noise: true, t: 0.03, g: 0.09 }); tone({ f: 140, type: 'triangle', t: 0.09, g: 0.1, at: 0.015 }); },
  slide: () => tone({ f: 320, f2: 180, noise: true, t: 0.22, g: 0.05 }),
  dock: () => { tone({ f: 90, type: 'triangle', t: 0.25, g: 0.16 }); tone({ f: 1200, noise: true, t: 0.04, g: 0.08 }); },
  disarm: () => { tone({ f: 523, t: 0.09, g: 0.06 }); tone({ f: 784, t: 0.16, g: 0.06, at: 0.08 }); },
  spring: () => { tone({ f: 180, f2: 70, type: 'sawtooth', t: 0.3, g: 0.09 }); tone({ f: 2400, noise: true, t: 0.08, g: 0.1 }); },
  tripwire: () => { tone({ f: 880, type: 'square', t: 0.08, g: 0.05 }); tone({ f: 880, type: 'square', t: 0.08, g: 0.05, at: 0.14 }); },
  seal: () => { tone({ f: 70, type: 'triangle', t: 0.5, g: 0.2 }); tone({ f: 500, noise: true, t: 0.12, g: 0.1, at: 0.02 }); },
  clear: () => [392, 523, 659, 784].forEach((f, i) => tone({ f, t: 0.22, g: 0.06, at: i * 0.09 })),
  // the structure (components/structure.js)
  hover: () => tone({ f: 2600, noise: true, t: 0.018, g: 0.022 }),                // a room is pointed at: a relay
  servo: () => { tone({ f: 420, f2: 150, noise: true, t: 0.5, g: 0.06 }); tone({ f: 62, f2: 88, type: 'sawtooth', t: 0.5, g: 0.035 }); tone({ f: 110, type: 'triangle', t: 0.12, g: 0.1, at: 0.48 }); },      // a room rides out on its rails and stops dead
  hatch: () => { tone({ f: 1500, noise: true, t: 0.05, g: 0.08 }); tone({ f: 700, f2: 2400, noise: true, t: 0.38, g: 0.05, at: 0.03 }); tone({ f: 196, f2: 392, t: 0.4, g: 0.045, at: 0.03 }); },            // its hatch opens and the light comes out
  bolt: () => [0, 0.11, 0.22].forEach((at, i) => { tone({ f: 80 - i * 8, type: 'triangle', t: 0.2, g: 0.16, at }); tone({ f: 1700, noise: true, t: 0.03, g: 0.07, at }); }),                                  // the cube is held: the bars run home, one layer after another
};

// at most 14 small voices a second, so a burst of fifty events stays a texture and not a wall
export function play(name) {
  if (!soundOn.value) return;
  const t = performance.now();
  if (t - last > 1000) { last = t; budget = 0; }
  if (++budget > 14 && (name === 'tick' || name === 'notch' || name === 'hover')) return;
  try { VOICES[name]?.(); } catch {}
}
