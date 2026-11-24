// App-wide state: who is signed in, the rooms, the campaigns, what is live right now.
import { signal, computed } from './h.js';
import { api } from './api.js';

export const session = signal(null);
export const rooms = signal([]);            // [Task], in designation order
export const campaigns = signal([]);
export const liveRuns = signal([]);         // [RunSummary] that are live
export const bootError = signal(null);
export const roomById = computed(() => new Map(rooms.value.map((r) => [r.id, r])));
export const des = (id) => roomById.value.get(id)?.designation || String((rooms.value.findIndex((r) => r.id === id) + 1) || 0).padStart(2, '0');

const pulseSubs = new Set();
export const onPulse = (fn) => { pulseSubs.add(fn); return () => pulseSubs.delete(fn); };

let stream = null;
export async function boot() {
  try {
    session.value = await api.session();
    if (!session.value.signed_in) return;
    const t = await api.tasks();
    rooms.value = t.map((r, i) => ({ ...r, designation: r.designation || String(i + 1).padStart(2, '0') }));
    stream?.close();
    stream = api.stream((batch) => {
      for (const { type, data } of batch) {
        if (type === 'hello') { campaigns.value = data.campaigns; liveRuns.value = data.live; }
        else if (type === 'campaign') campaigns.value = [data, ...campaigns.value.filter((c) => c.id !== data.id)].sort((a, b) => b.created.localeCompare(a.created));
        else if (type === 'run') liveRuns.value = data.live ? [data, ...liveRuns.value.filter((r) => r.run_id !== data.run_id)] : liveRuns.value.filter((r) => r.run_id !== data.run_id);
        else if (type === 'pulse') pulseSubs.forEach((fn) => fn(data));
      }
    });
  } catch (e) { bootError.value = e; }
}
