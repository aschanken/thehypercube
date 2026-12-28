// Rebuilds the pictures in docs/img/: the drawings (graphics.html, beside this file) and the captures of the
// control room. The captures are the real interface fed by the design board's fixtures (docs/design/board), so
// they need no server, no Docker and no runs. Needs Node with Playwright and its Chromium.
//
//   node docs/img/src/render.js              everything
//   node docs/img/src/render.js hero cube    only the pictures named
const { chromium } = require('playwright');
const http = require('http');
const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..', '..', '..');
const OUT = path.resolve(__dirname, '..');
const APP = '/hypercube/control/static/index.html?fixtures';
const REPORT = '/hypercube/control/static/report/index.html?src=/docs/design/board/fixtures/reports/';
const LIVE = 'ci-pipeline-fix-pi-haiku-3-20261124-220933-c700', DONE = 'c-20261123-pi-sonnet';   // as on the design board
const SCREENS = {           // name: [address, milliseconds to let the page settle]
  cube: [`${APP}#/`, 4000],
  'live-run': [`${APP}&at=300&speed=4#/run/${LIVE}`, 5000],
  'launch-bay': [`${APP}#/launch?demo=operator`, 6000],
  campaign: [`${APP}#/campaign/${DONE}`, 2500],
  archive: [`${APP}#/archive`, 2500],
  dock: [`${APP}#/dock`, 2500],
  'room-dossier': [`${APP}#/room/calc-web`, 2500],
  report: [`${REPORT}${DONE}.json&theme=dark`, 2500],
};
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2', '.png': 'image/png', '.webp': 'image/webp', '.md': 'text/markdown', '.jsonl': 'text/plain' };

function serve() {
  const srv = http.createServer((req, res) => {
    const file = path.join(ROOT, decodeURIComponent(new URL(req.url, 'http://x').pathname));
    if (!file.startsWith(ROOT) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': TYPES[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise((ok) => srv.listen(0, '127.0.0.1', () => ok(srv)));
}

// A PNG to WebP at a given width, encoded by the browser itself so nothing else has to be installed.
async function webp(page, png, width, file) {
  const data = await page.evaluate(async ([src, w]) => {
    const img = new Image(); img.src = src; await img.decode();
    const c = document.createElement('canvas'); c.width = w; c.height = Math.round(img.height * w / img.width);
    const g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(img, 0, 0, c.width, c.height);
    return c.toDataURL('image/webp', 0.84);
  }, [`data:image/png;base64,${png.toString('base64')}`, width]);
  fs.writeFileSync(file, Buffer.from(data.split(',')[1], 'base64'));
  console.log(path.relative(ROOT, file), `${Math.round(fs.statSync(file).size / 1024)} KB`);
}

(async () => {
  const only = process.argv.slice(2), want = (n) => !only.length || only.includes(n);
  const srv = await serve(), base = `http://127.0.0.1:${srv.address().port}`;
  const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] });
  const bench = await browser.newPage();   // a blank page that does the encoding
  await bench.goto(`${base}/docs/img/src/graphics.html`);

  const draw = await browser.newPage({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2 });
  await draw.goto(`${base}/docs/img/src/graphics.html`);
  await draw.evaluate(() => document.fonts.ready);
  await draw.waitForTimeout(500);
  for (const s of await draw.$$('section[data-shot]')) {
    const name = await s.getAttribute('data-shot');
    if (want(name)) await webp(bench, await s.screenshot(), 2560, path.join(OUT, `${name}.webp`));
  }
  await draw.close();

  for (const [name, [address, settle]] of Object.entries(SCREENS)) {
    if (!want(name)) continue;
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
    await page.goto(base + address);
    await page.waitForTimeout(settle);
    await page.evaluate(() => { window.scrollTo(0, 0); document.querySelectorAll('*').forEach((e) => { if (e.scrollTop) e.scrollTop = 0; }); });
    await page.waitForTimeout(300);
    await webp(bench, await page.screenshot(), 2160, path.join(OUT, `${name}.webp`));
    await page.close();
  }
  await browser.close();
  srv.close();
})();
