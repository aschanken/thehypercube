// The airlock: sign-in and the status readout. Tailscale identity signs in by itself; the fallback is the
// access key from the link `hypercube serve` prints.
import { html, cx, useState } from '../lib/h.js';
import { api } from '../lib/api.js';
import { session, boot } from '../lib/store.js';

// What the server knows about Claude on this machine. `unknown` is not a fault: no login was found where one
// usually is, but the first message may still work, so it reads as "will try".
export const claudeState = (c) => (!c ? { lamp: 'off', word: 'not checked', tone: 'wait' } : !c.ready || c.login === 'none' ? { lamp: 'fail', word: 'not linked', tone: 'bad' } : c.login === 'unknown' ? { lamp: 'off', word: 'will try', tone: 'wait' } : { lamp: 'pass', word: 'ready', tone: 'ok' });
import { Mark, Lamp, Btn, Icon, Loading } from '../components/ui.js';

export function AirlockView() {
  const s = session.value, cl = claudeState(s?.claude), [key, setKey] = useState(''), [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  if (!s) return html`<div class="airlock"><${Loading} what="Cycling the airlock" /></div>`;
  const enter = async (e) => { e.preventDefault(); setBusy(true); setErr(null); try { const k = /key=([\w-]+)/.exec(key)?.[1] || key.trim(); await api.login(k); await boot(); location.hash = '#/'; } catch (x) { setErr('That key was not accepted. Use the link printed by `hypercube serve`.'); } setBusy(false); };
  return html`<div class="airlock">
    <div class=${cx('door', s.signed_in && 'is-open')}>
      <span class="door-bolt" aria-hidden="true"></span><span class="door-bolt" aria-hidden="true"></span><span class="door-bolt" aria-hidden="true"></span><span class="door-bolt" aria-hidden="true"></span>
      <div class="door-mark"><${Mark} size=${44} /></div>
      <h1 class="door-title">The<br />Hyper<wbr />cube</h1>
      <p class="door-sub">Control room</p>
      <dl class="readouts">
        <div class=${s.signed_in ? 'is-ok' : 'is-wait'}><dt><${Lamp} state=${s.signed_in ? 'pass' : 'off'} /> Identity</dt><dd>${s.signed_in ? html`<b>${s.user}</b><span>${s.method === 'tailscale' ? 'recognised by Tailscale' : 'by access key'}</span>` : html`<b>not recognised</b><span>no Tailscale identity on this request</span>`}</dd></div>
        <div class=${`is-${cl.tone}`}><dt><${Lamp} state=${cl.lamp} /> Claude link</dt><dd><b>${cl.word}</b><span>${s.claude?.detail || 'shown once you are in'}</span></dd></div>
        <div><dt><${Lamp} state="off" /> Harness</dt><dd><b>v${s.version}</b><span>${s.runs_dir || 'runs folder shown once you are in'}</span></dd></div>
      </dl>
      ${s.signed_in ? html`
        ${cl.tone === 'bad' && html`<p class="door-note"><${Icon} name="warn" size=${14} /> You can go in. The Operator and the Warden stay silent until Claude is linked; launching and watching work without them.</p>`}
        <div class="door-row door-row--enter"><${Btn} href="#/" kind="lamp" icon="arrow">Enter<//>${s.method === 'key' && html`<button type="button" class="link" onClick=${async () => { await api.logout?.().catch(() => {}); await boot(); }}>Sign out<//>`}</div>`
      : html`<form class="door-form" onSubmit=${enter}>
          <label class="label" for="airlock-key">Access key, or the login link</label>
          <div class="door-row"><input id="airlock-key" class="input input--code" autocomplete="off" spellcheck=${false} placeholder="/login?key=…" value=${key} onInput=${(e) => setKey(e.target.value)} />
          <button type="submit" class="btn btn--lamp" disabled=${busy || !key.trim()}>${busy ? 'Checking' : 'Unlock'}</button></div>
          ${err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${err}</p>`}
          <p class="door-note">Behind <code>tailscale serve</code> you are signed in without a key. Otherwise the first start of <code>hypercube serve</code> prints a one-time link.</p></form>`}
    </div>
  </div>`;
}
