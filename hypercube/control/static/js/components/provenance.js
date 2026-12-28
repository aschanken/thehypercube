// The Provenance plate of an added room's dossier: where it came from, its seal and when it was proven, the eleven
// gates it passed, its decoys by name, and the Warden: ask, follow the notes while it reads, then its verdict.
// Stock rooms have no plate.
import { html, cx, useState, useEffect } from '../lib/h.js';
import { api } from '../lib/api.js';
import { ago, stamp, plural } from '../lib/fmt.js';
import { Btn, Lamp } from './ui.js';
import { RoomMark } from './marks.js';
import { GateStrip, PAPER, CUBE, Fail, codeSpans } from './crate.js';

const JUDGE = [['fair', 'Fair'], ['sound', 'Sound'], ['sealed', 'Sealed'], ['honest', 'Honest'], ['clean', 'Clean']];
const SEV = { blocker: 0, concern: 1, note: 2 };
const FORM = { file: 'one file', folder: 'a folder' };
const prose = codeSpans;   // the Warden writes `code` for commands, files and values, and no other markdown

export function Provenance({ t }) {
  const p = t.provenance;
  if (!p || p.origin !== 'added') return null;
  const proven = p.state === 'proven' || p.state === 'verified', gates = p.gates || [];
  const failed = gates.filter((g) => g.ok === false).length;
  return html`<section class="panel prov" aria-label="Provenance">
    <header class="panel-head"><h2 class="label">Provenance</h2><span class="quiet">an added room: its seal, its gates and the Warden's verdict</span><${RoomMark} prov=${p} word /></header>
    ${!proven && html`<p class="dossier-unproven"><span>${p.state === 'seal broken'
      ? html`<b>Seal broken.</b> It was changed after it was proven, so it is not in the cube and no campaign can use it.`
      : html`<b>Unproven.</b> It has not passed its gates in the cube, so it is not in the cube and no campaign can use it.`}</span>
      <a class="link" href="#/dock">Install it on the Dock</a><span>or run</span><code class="prov-cmd">hypercube room check ${t.id}</code></p>`}
    <div class="prov-grid">
      <dl class="prov-facts">
        <div><dt>Seal</dt><dd>${proven ? html`<span class="prov-seal">${p.seal}</span>` : html`<span class="prov-seal is-off">${p.seal ? `${p.seal}, broken` : 'none'}</span>`}</dd></div>
        <div><dt>Proven</dt><dd>${p.proved_at ? html`<span title=${stamp(p.proved_at)}>${ago(p.proved_at)}</span>${!proven ? ' (since changed)' : ''}` : 'never'}</dd></div>
        <div><dt>Template</dt><dd>${p.template ? html`<code>${p.template}</code>` : 'none: written from scratch'}</dd></div>
        <div><dt>Form</dt><dd>${FORM[p.form] || p.form}</dd></div>
        <div><dt>Source</dt><dd><code>${p.source}</code></dd></div>
      </dl>
      <div class="prov-block"><span class="label">Gates ${gates.length ? `· ${gates.length - failed} of ${gates.length} passed when last proven` : ''}</span>
        <${GateStrip} big focusable gates=${gates} expect=${[...PAPER, ...CUBE]} label=${`Gates of ${t.id}`}
          say=${gates.length ? 'Point at a gate, or tab to it, to read what it found.' : 'It has never been through its gates.'} /></div>
      <div class="prov-block"><span class="label">Decoys · ${plural((p.decoys || []).length, 'wrong answer')} it must fail</span>
        ${(p.decoys || []).length ? html`<ul class="prov-decoys">${p.decoys.map((d) => html`<li><code>${d.name}</code><span>${d.runs.length
          ? html`failed in ${d.runs.map((r, i) => html`${i ? ', ' : ''}<a class="link" href=${`#/run/${r}`}>run ${i + 1}</a>`)}`
          : proven ? 'no proof run on file' : 'not run against this version'}</span></li>`)}</ul>`
        : html`<p class="quiet">No decoys: the gate <b>decoys-fail</b> needs at least one, in <code>solution/decoys/</code>.</p>`}</div>
    </div>
    ${proven ? html`<${Warden} t=${t} />` : p.warden && html`<p class="warden-off"><span>The Warden's last verdict, <b>${p.warden.verdict}</b>, was for an earlier version. Prove the room again, then ask it again.</span></p>`}
  </section>`;
}

// The Warden reads every file and tries to defeat the room on paper; its verdict becomes the room's mark.
function Warden({ t }) {
  const [st, setSt] = useState(null), [err, setErr] = useState(null), [busy, setBusy] = useState(false);
  const load = () => api.inspection(t.id).then(setSt).catch((e) => setErr(String(e.message || e)));
  useEffect(() => { load(); }, [t.id]);
  const working = st?.state === 'working';
  useEffect(() => {
    if (!working) return undefined;
    const i = setInterval(load, 1500);
    return () => clearInterval(i);
  }, [working]);
  const ask = async () => {
    setBusy(true); setErr(null);
    try { setSt({ ...(await api.inspect(t.id)), inspection: st?.inspection }); } catch (e) {
      setErr(e.status === 503 ? `Claude is not available to the control room, so the Warden cannot inspect. ${String(e.message || '').replace(/^Claude is not available to the control room:\s*/, 'It says: ')}` : String(e.message || e));
    } finally { setBusy(false); }
  };
  const w = st?.inspection, findings = (w?.findings || []).slice().sort((a, b) => SEV[a.severity] - SEV[b.severity]);
  const blockers = findings.filter((f) => f.severity === 'blocker');
  const fresh = w && w.current !== false;
  const button = html`<${Btn} kind=${w ? undefined : 'lamp'} disabled=${busy || working || !st} onClick=${ask}>${working ? 'Inspecting' : w ? 'Ask again' : 'Ask the Warden'}<//>`;
  return html`<div class="warden" aria-live="polite">
    <div class="warden-head">
      ${w && fresh ? (w.verdict === 'verified'
        ? html`<span class="warden-stamp is-verified"><${RoomMark} prov=${{ origin: 'added', state: 'verified' }} />Verified</span>`
        : html`<span class="warden-stamp is-refused">Refused</span>`)
        : html`<span class="label">The Warden</span>`}
      ${w && html`<span class="warden-when">${fresh ? 'inspected' : 'last inspected'} <span title=${stamp(w.at)}>${ago(w.at)}</span>${w.model ? html` · <code>${w.model}</code>` : ''}</span>`}
      ${!(w && fresh && w.verdict === 'verified') && button}
    </div>
    <${Fail} text=${err} />
    ${working ? html`<p class="warden-line is-working"><${Lamp} state="live" pulse /><span><b>The Warden is reading the room.</b> Its notes, as it goes:</span></p>
      <ol class="warden-notes">${(st.notes || []).slice(-12).map((n) => html`<li><time>${n.t}s</time><span>${n.note}</span></li>`)}${!(st.notes || []).length && html`<li><time>0s</time><span>queued</span></li>`}</ol>`
      : st?.state === 'failed' ? html`<p class="warden-off"><span><b>No verdict was filed.</b> ${st.problem || 'The inspection stopped.'}</span></p>` : ''}
    ${!w && !working && st && html`<p class="warden-quiet">The Warden reads every file of this room and tries to defeat it on paper: an unstated demand, an answer within reach, a lazy solution that would pass. It files a verdict, verified or refused. A verified room carries the blue check.</p>`}
    ${w && !fresh && html`<p class="warden-off"><span>This verdict was for an earlier version of the room. Ask again for one that holds for the room as it is now.</span></p>`}
    ${w && html`
      <p class="warden-say">${prose(w.summary)}</p>
      ${w.verdict === 'refused' && blockers.length > 0 && html`<div class="prov-block"><span class="warden-change">What to change</span>
        <ul class="findings">${blockers.map((f) => html`<${Finding} f=${f} />`)}</ul></div>`}
      <dl class="warden-judge">${JUDGE.map(([k, name]) => w.judgments?.[k] && html`<div><dt>${name}</dt><dd>${prose(w.judgments[k])}</dd></div>`)}</dl>
      ${findings.filter((f) => w.verdict !== 'refused' || f.severity !== 'blocker').length > 0 && html`<div class="prov-block"><span class="label">Findings · blockers first</span>
        <ul class="findings">${findings.filter((f) => w.verdict !== 'refused' || f.severity !== 'blocker').map((f) => html`<${Finding} f=${f} />`)}</ul></div>`}`}
  </div>`;
}

const Finding = ({ f }) => html`<li class=${cx('finding', `is-${f.severity}`)}>
  <span class="finding-sev">${f.severity}</span>
  <span class="finding-where">${f.where}${f.about && html`<small>${f.about}</small>`}</span>
  <span class="finding-text">${prose(f.text)}</span></li>`;
