// The airlock: sign-in and the status readout. Tailscale identity signs in by itself; the fallback is the
// access key from the link `hypercube serve` prints. Going in, by Enter or by a key that is accepted, cycles the
// airlock: the door shuts over the whole window, the control room is made ready behind it, and it opens
// (lib/travel.js, `cycle`).
import { html, cx, useState } from '../lib/h.js';
import { api } from '../lib/api.js';
import { session, boot } from '../lib/store.js';
import { travel } from '../lib/travel.js';

// What the server knows about Claude on this machine. `unknown` is not a fault: no login was found where one
// usually is, but the first message may still work, so it reads as "will try".
export const claudeState = (c) => (!c ? { lamp: 'off', word: 'not checked', tone: 'wait' } : !c.ready || c.login === 'none' ? { lamp: 'fail', word: 'not linked', tone: 'bad' } : c.login === 'unknown' ? { lamp: 'off', word: 'will try', tone: 'wait' } : { lamp: 'pass', word: 'ready', tone: 'ok' });
import { Mark, Lamp, Btn, Icon, Loading, Seg } from '../components/ui.js';

// How the Operator and the Warden reach Claude: this machine's Claude sign-in, an Anthropic API key, or the
// sign-in with the key as the reserve. The key is write-only: the server never sends it back.
const ACCESS = { login: ['Claude sign-in', 'Uses the Claude Code sign-in on this machine, and so your plan\'s allowance.'], key: ['API key', 'Uses the Anthropic API key below. Billed to that key\'s account, per token.'], auto: ['Sign-in, then key', 'Uses the sign-in. When it runs out of allowance or is signed out, switches to the key for an hour, then tries the sign-in again.'] };
export function ClaudeAccess() {
  const acc = session.value?.claude?.access, [key, setKey] = useState(''), [busy, setBusy] = useState(false), [err, setErr] = useState(null), [said, setSaid] = useState(null);
  if (!acc) return null;
  const put = async (body, done) => { setBusy(true); setErr(null); setSaid(null); try { await api.setClaude(body); await boot(); setSaid(done); setKey(''); } catch (x) { setErr(String(x.message || x)); } setBusy(false); };
  return html`<section class="access" aria-label="Claude access">
    <header><h2 class="label">Claude access</h2><span class="access-now"><${Lamp} state=${acc.using === 'key' ? 'live' : 'pass'} /> now using ${acc.using === 'key' ? html`the <b>API key</b>` : html`the <b>Claude sign-in</b>`}${acc.fallback ? html` · ${acc.fallback.why}` : ''}</span></header>
    <${Seg} label="How the Operator and the Warden reach Claude" value=${acc.mode} onChange=${(mode) => put({ mode }, `Now set to: ${ACCESS[mode][0]}.`)} options=${Object.entries(ACCESS).map(([value, [label]]) => ({ value, label, disabled: busy || (value !== 'login' && !acc.has_key) }))} />
    <p class="access-what">${ACCESS[acc.mode][1]}${!acc.has_key ? ' Add a key below to unlock the other two.' : ''}</p>
    <form class="access-key" onSubmit=${(e) => { e.preventDefault(); if (key.trim()) put({ api_key: key }, 'Key saved. It is kept on this machine, readable only by you, and never shown again.'); }}>
      <label class="label" for="access-key">Anthropic API key ${acc.has_key ? html`<span class="access-hint">on file, ending <code>${acc.hint}</code></span>` : html`<span class="access-hint">none on file</span>`}</label>
      <div class="door-row"><input id="access-key" class="input input--code" type="password" autocomplete="off" spellcheck=${false} placeholder=${acc.has_key ? 'paste a new key to replace it' : 'sk-ant-…'} value=${key} onInput=${(e) => setKey(e.target.value)} />
        <button type="submit" class="btn" disabled=${busy || !key.trim()}>Save</button>
        ${acc.has_key && html`<button type="button" class="link" disabled=${busy} onClick=${() => put({ forget_key: true, mode: 'login' }, 'Key forgotten. Back on the Claude sign-in.')}>Forget it</button>`}</div>
    </form>
    ${err && html`<p class="field-problem" role="alert"><${Icon} name="warn" size=${12} /> ${err}</p>`}
    ${said && html`<p class="access-said" role="status">${said}</p>`}
  </section>`;
}

export function AirlockView() {
  const s = session.value, cl = claudeState(s?.claude), [key, setKey] = useState(''), [busy, setBusy] = useState(false), [err, setErr] = useState(null);
  if (!s) return html`<div class="airlock"><${Loading} what="Cycling the airlock" /></div>`;
  const enter = async (e) => { e.preventDefault(); setBusy(true); setErr(null); try { const k = /key=([\w-]+)/.exec(key)?.[1] || key.trim(); await api.login(k); travel('cycle', async () => { await boot(); location.hash = '#/'; scrollTo(0, 0); }); } catch (x) { setErr('That key was not accepted. Use the link printed by `hypercube serve`.'); } setBusy(false); };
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
        <${ClaudeAccess} />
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
