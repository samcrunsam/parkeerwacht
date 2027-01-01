// Opent de app in een echte browser met docs/data.json en docs/straten.json, zonder internet en zonder geheimen.
// Zet proefplekken op willekeurige straten en bewaart wat de app ervan maakt in tests/plekken.json.
import fs from 'fs';
import http from 'http';
import { chromium } from 'playwright-core';

const root = new URL('../docs', import.meta.url).pathname;
const leaflet = new URL('../node_modules/leaflet/dist/', import.meta.url).pathname;
const types = { html: 'text/html', js: 'text/javascript', json: 'application/json' };
const srv = http.createServer((q, r) => {
  const p = q.url.split('?')[0], f = root + (p === '/' ? '/index.html' : p);
  if (!fs.existsSync(f)) { r.statusCode = 404; return r.end(); }
  r.setHeader('content-type', types[f.split('.').pop()] || 'text/plain'); r.end(fs.readFileSync(f));
}).listen(0);
await new Promise((ok) => srv.on('listening', ok));
const url = `http://localhost:${srv.address().port}/`;

const streets = JSON.parse(fs.readFileSync(root + '/straten.json'));
const data = JSON.parse(fs.readFileSync(root + '/data.json'));
// proefplekken: naast een straat met hinder in de buurt (vaste volgorde, dus elke keer hetzelfde)
const spots = [];
const now = new Date();
for (const f of data.features.filter((x) => ['parkeerverbod', 'afgesloten'].includes(x.properties.cat) && new Date(x.properties.einde) > now)) {
  const [x, y] = f.geometry.coordinates.flat(9).slice(0, 2);
  const near = streets.filter(([, , pts]) => pts.some(([a, b]) => Math.hypot((a - x) * 69800, (b - y) * 110540) < 60));
  if (near.length) { const [, , pts] = near[(spots.length * 7) % near.length]; const [a, b] = pts, t = 0.4; spots.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]); }
}
const pickd = spots.filter((_, i) => i % Math.ceil(spots.length / 80) === 0);
const locs = pickd.map(([lon, lat], i) => ({ name: 'P' + i, lat: +lat.toFixed(6), lon: +lon.toFixed(6), radius: 50 }));

const browser = await chromium.launch({ channel: 'chrome', args: ['--no-sandbox'] });
const page = await (await browser.newContext({ viewport: { width: 393, height: 727 } })).newPage();
const errors = []; page.on('pageerror', (e) => errors.push(e.message));
await page.route((u) => !u.href.startsWith(url), (rt) => {
  const u = rt.request().url();
  for (const n of ['leaflet.js', 'leaflet.css']) if (u.endsWith('/' + n)) return rt.fulfill({ contentType: n.endsWith('js') ? 'text/javascript' : 'text/css', body: fs.readFileSync(leaflet + n) });
  return rt.abort();
});
await page.addInitScript((l) => { if (!localStorage.getItem('pw.locs')) localStorage.setItem('pw.locs', l); }, JSON.stringify(locs));
const t0 = Date.now();
await page.goto(url);
await page.waitForFunction(() => JSON.parse(localStorage.getItem('pw.locs')).some((l) => l.pad), null, { timeout: 60000 });
await page.waitForTimeout(1500);
const ms = Date.now() - t0;
const out = await page.evaluate(() => JSON.parse(localStorage.getItem('pw.locs')));
const counts = await page.$$eval('.loc .status', (e) => e.map((x) => +(x.textContent.match(/⚠ (\d+)/) || [0, 0])[1]));
out.forEach((l, i) => { l.app = counts[i]; });
fs.writeFileSync(new URL('plekken.json', import.meta.url), JSON.stringify(out));
// aanduiden via de kaart toont de straatnaam
await page.click('#btnPick'); await page.click('#map', { position: { x: 150, y: 100 } }); await page.waitForTimeout(300);
console.log('keuzelijst straat:', await page.$$eval('#pickStreet option', (o) => o.map((x) => x.textContent)));
await page.click('#pickCancel');
await browser.close(); srv.close();
console.log(`${out.length} proefplekken, ${out.filter((l) => l.pad).length} met straat, geladen in ${ms} ms`);
if (errors.length || !out.some((l) => l.pad)) { console.log('FOUT', errors); process.exit(1); }
