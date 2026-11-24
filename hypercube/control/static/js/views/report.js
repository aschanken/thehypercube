// The report, in the app: the single-file report page (report/index.html) in a frame, so what is read here
// is exactly what gets exported. Light is the room; dark is the machine's account of it.
import { html, useState } from '../lib/h.js';
import { api, FIXTURES } from '../lib/api.js';
import { Btn, Seg, Icon } from '../components/ui.js';

export function ReportView({ id, query }) {
  const [theme, setTheme] = useState(query.theme || 'light');
  const src = `${api.reportUrl(query.variant && FIXTURES ? query.variant : id)}&theme=${theme}`;
  return html`<div class="reportview">
    <header class="reportbar"><a class="run-back" href=${id.startsWith('c-') ? `#/campaign/${id}` : '#/archive'} aria-label="Back"><${Icon} name="back" /></a>
      <span class="label">Report</span><b>${id}</b>
      <span class="reportbar-right"><${Seg} small label="Theme" value=${theme} onChange=${setTheme} options=${[{ value: 'light', label: 'inside the room' }, { value: 'dark', label: 'the machine' }]} />
      ${!FIXTURES && html`<${Btn} href=${`/api/reports/${encodeURIComponent(id)}/export`} icon="open">Export one file<//>`}</span></header>
    <iframe class="reportframe" title="The report" src=${src}></iframe>
  </div>`;
}
