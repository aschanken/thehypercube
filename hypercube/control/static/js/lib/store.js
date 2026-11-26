// App-wide state: who is signed in, the rooms, the campaigns, what is live right now, and the news.
import { signal, computed } from './h.js';
import { api } from './api.js';
import { ms } from './fmt.js';

export const session = signal(null);
export const rooms = signal([]);            // [Task], in room order; `designation` is the two-digit room number
export const campaigns = signal([]);
export const liveRuns = signal([]);         // [RunSummary] that are live
export const bootError = signal(null);
export const link = signal('opening');      // the global stream: opening | live | lost
export const reports = signal({});          // {key: {state, note}} as the Warden works, from the global stream
export const hold = signal(null);            // Hold: {held, since, now, running, paused, queued, quiet}; null until the stream says
export const notices = signal([]);          // short in-app notices: [{id, text, href, tone}]
export const roomById = computed(() => new Map(rooms.value.map((r) => [r.id, r])));
export const des = (id) => roomById.value.get(id)?.designation || '··';
const two = (n) => String(n).padStart(2, '0');

const pulseSubs = new Set();
export const onPulse = (fn) => { pulseSubs.add(fn); return () => pulseSubs.delete(fn); };

// --- notices and browser notifications -------------------------------------------------------------------
let noticeId = 0;
export function notice(text, href, tone) {
  const n = { id: ++noticeId, text, href, tone };
  notices.value = [...notices.value.slice(-3), n];
  setTimeout(() => dismiss(n.id), 15000);
}
export const dismiss = (id) => { notices.value = notices.value.filter((n) => n.id !== id); };

const canNotify = typeof Notification !== 'undefined';
const stored = () => { try { return localStorage.getItem('hc-notify') === '1'; } catch { return false; } };
export const notifyOn = signal(canNotify && Notification.permission === 'granted' && stored());
export const notifyState = () => (!canNotify ? 'unsupported' : Notification.permission === 'denied' ? 'denied' : notifyOn.value ? 'on' : 'off');
// Only ever called from a click: browsers (rightly) refuse a permission prompt that the user did not ask for.
export async function toggleNotify() {
  if (!canNotify) return;
  let on = !notifyOn.value;
  if (on && Notification.permission !== 'granted') on = (await Notification.requestPermission()) === 'granted';
  notifyOn.value = on;
  try { localStorage.setItem('hc-notify', on ? '1' : '0'); } catch { /* private window: it just will not be remembered */ }
}
function announce(text, href, tone) {
  notice(text, href, tone);
  if (!notifyOn.value || !canNotify || Notification.permission !== 'granted') return;
  try { const n = new Notification('TheHypercube', { body: text, tag: href }); n.onclick = () => { window.focus(); location.hash = href.replace(/^#/, ''); n.close(); }; } catch { /* some browsers only allow these from a service worker */ }
}

// --- boot and the global stream --------------------------------------------------------------------------
const byCreated = (a, b) => (ms(b.created) || 0) - (ms(a.created) || 0);
let tasksTimer = 0;
export async function loadRooms() {
  const t = await api.tasks();
  rooms.value = t.map((r, i) => ({ ...r, designation: r.designation || two(r.room ?? i + 1) }));
}
const refreshRooms = () => { clearTimeout(tasksTimer); tasksTimer = setTimeout(() => loadRooms().catch(() => {}), 600); };

// --- holding the cube --------------------------------------------------------------------------------------
// Held and nothing under way: the moment the owner is waiting for before shutting down, so it is announced.
function setHold(h) {
  const was = hold.value;
  hold.value = h;
  if (was && h.held && h.quiet && !(was.held && was.quiet)) announce('The cube is held and nothing is under way: safe to shut down.', '#/');
}
export const holdCube = async (now) => setHold(await api.pause(now));
export const releaseCube = async () => setHold(await api.resume());

let stream = null;
export async function boot() {
  try {
    session.value = await api.session();
    if (!session.value.signed_in) return;
    await loadRooms();
    stream?.close();
    stream = api.stream((batch) => {
      for (const { type, data } of batch) {
        if (type === 'hello') { campaigns.value = data.campaigns.slice().sort(byCreated); liveRuns.value = data.live; if (data.hold) setHold(data.hold); if (link.value === 'lost') refreshRooms(); link.value = 'live'; }
        else if (type === 'hold') setHold(data);
        else if (type === '_lost') link.value = 'lost';
        else if (type === 'campaign') {
          const was = campaigns.value.find((c) => c.id === data.id);
          campaigns.value = [data, ...campaigns.value.filter((c) => c.id !== data.id)].sort(byCreated);
          const over = (c) => c && ['done', 'stopped', 'failed'].includes(c.status);
          if (was && was.status !== 'paused' && data.status === 'paused') {
            const p = data.progress, cut = data.paused?.reason === 'interrupted', m = data.paused?.reason === 'inference' && (data.paused.model || {}), n = m ? m.cut ?? data.requeued ?? 0 : 0;
            if (m) announce(`${data.label} lost its model server: ${n ? `${n} ${n === 1 ? 'attempt was' : 'attempts were'} cut off and not scored` : 'no attempt was cut off'}, ${p.done} of ${p.total} graded and kept. It picks up by itself when the server answers.`, `#/campaign/${data.id}`, 'fail');
            else announce(`${data.label} ${cut ? 'was interrupted' : 'is paused'}: ${p.done} of ${p.total} attempts graded and kept${cut ? '. It picks up by itself.' : '.'}`, `#/campaign/${data.id}`, cut ? 'fail' : undefined);
          }
          if (was?.status === 'paused' && was.paused?.reason === 'inference' && data.status === 'running') announce(`${data.label} has its model back and carries on.`, `#/campaign/${data.id}`);
          if (was && !over(was) && over(data)) {
            const p = data.progress;
            announce(data.status === 'done' ? `${data.label} is out: ${p.passed} of ${p.total} rooms cleared.` : data.status === 'stopped' ? `${data.label} was stopped.` : `${data.label}: the campaign failed. ${data.error || ''}`, `#/campaign/${data.id}`, data.status === 'failed' ? 'fail' : undefined);
            refreshRooms();
          }
        } else if (type === 'run') {
          liveRuns.value = data.live ? [data, ...liveRuns.value.filter((r) => r.run_id !== data.run_id)] : liveRuns.value.filter((r) => r.run_id !== data.run_id);
          if (!data.live) refreshRooms();
        } else if (type === 'pulse') pulseSubs.forEach((fn) => fn(data));
        else if (type === 'report') {
          const was = reports.value[data.key];
          reports.value = { ...reports.value, [data.key]: { state: data.state, note: data.note } };
          if (data.state === 'done' && was?.state !== 'done') announce(`The report on ${campaigns.value.find((c) => c.id === data.key)?.label || data.key} is filed.`, `#/report/${data.key}`);
          if (data.state === 'failed' && was?.state !== 'failed') announce(`The report on ${data.key} could not be written. ${data.note || ''}`, `#/report/${data.key}`, 'fail');
        }
      }
    });
  } catch (e) { bootError.value = e; }
}
