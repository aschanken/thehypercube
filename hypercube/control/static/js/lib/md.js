// A small markdown renderer for room briefs (headings, lists, tables, code, emphasis). Returns an HTML string.
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const TICK = String.fromCharCode(96);
const CODE = new RegExp(TICK + '([^' + TICK + ']+)' + TICK, 'g');
const FENCE = new RegExp('^' + TICK + TICK + TICK);
const inline = (s) => esc(s).replace(CODE, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>').replace(/\[([^\]]+)\]\((#\/[^)\s]*|https?:\/\/[^)\s]+)\)/g, '<a class="link" href="$2">$1</a>');
export function md(src) {
  const lines = src.replace(/\r/g, '').split('\n'), out = [];
  let i = 0, list = null;
  const close = () => { if (list) { out.push('</' + list + '>'); list = null; } };
  const isItem = (l) => /^\s*([-*]|\d+\.)\s/.test(l || '');
  while (i < lines.length) {
    const l = lines[i];
    if (FENCE.test(l)) { close(); const b = []; i++; while (i < lines.length && !FENCE.test(lines[i])) b.push(lines[i++]); i++; out.push('<pre><code>' + esc(b.join('\n')) + '</code></pre>'); continue; }
    if (/^\|/.test(l) && /^\|[\s:|-]+\|?$/.test(lines[i + 1] || '')) {
      close();
      const row = (r) => r.replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map((c) => inline(c.trim().replace(/\\\|/g, '|')));
      const head = row(l); i += 2; const rows = [];
      while (i < lines.length && /^\|/.test(lines[i])) rows.push(row(lines[i++]));
      out.push('<div class="md-table"><table><thead><tr>' + head.map((c) => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>' + rows.map((r) => '<tr>' + r.map((c) => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</tbody></table></div>');
      continue;
    }
    const h = /^(#{1,4})\s+(.*)/.exec(l);
    if (h) { close(); const n = h[1].length + 1; out.push('<h' + n + '>' + inline(h[2]) + '</h' + n + '>'); i++; continue; }
    const li = /^\s*([-*]|\d+\.)\s+(.*)/.exec(l);
    if (li) {
      const t = /\d/.test(li[1]) ? 'ol' : 'ul';
      if (list !== t) { close(); out.push('<' + t + '>'); list = t; }
      let text = li[2];
      while (/^\s{2,}\S/.test(lines[i + 1] || '') && !isItem(lines[i + 1])) text += ' ' + lines[++i].trim();
      out.push('<li>' + inline(text) + '</li>'); i++; continue;
    }
    if (!l.trim()) { close(); i++; continue; }
    close();
    let p = l;
    while (lines[i + 1] && lines[i + 1].trim() && !/^(#|\|)/.test(lines[i + 1]) && !FENCE.test(lines[i + 1]) && !isItem(lines[i + 1])) p += ' ' + lines[++i];
    out.push('<p>' + inline(p) + '</p>'); i++;
  }
  close();
  return out.join('\n');
}
