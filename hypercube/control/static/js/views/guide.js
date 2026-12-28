// The guide: how to run a series as a campaign so that series can be compared. The text is guide.md, the same
// file a terminal or another Claude session can read, with this control room's own address filled in.
import { html } from '../lib/h.js';
import { md } from '../lib/md.js';
import { Async, useAsync, Btn } from '../components/ui.js';

export function GuideView() {
  const st = useAsync(async () => { const r = await fetch('guide.md'); if (!r.ok) throw new Error(`the guide could not be read (${r.status})`); return r.text(); }, []);
  const base = location.origin + location.pathname.replace(/\/(index\.html)?$/, '');
  return html`<div class="guide"><${Async} state=${st} what="Opening the guide">${(text) => html`
    <header class="page-head"><div><h1 class="stencil">The guide</h1><p class="page-sub">How to run a series so it can be compared with another</p></div>
      <div class="guide-actions"><${Btn} href="#/launch" kind="lamp" icon="arrow">Launch bay<//><a class="link" href="guide.md" target="_blank" rel="noopener">Plain text, for a terminal or another session</a></div></header>
    <article class="plate guide-body"><div class="md" dangerouslySetInnerHTML=${{ __html: md(text.replaceAll('{BASE}', base)) }}></div></article>`}<//></div>`;
}
