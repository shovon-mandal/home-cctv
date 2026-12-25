// Builds the two user guides in docs/ from bn.html and en.html:   npm install && npx playwright install chromium && npm run build
// (or CHROMIUM=/path/to/chrome npm run build)
//
// Shorthand used in the .html files:
//   <page id="ID" title="…">…</page>   one A4 page (the build stops if the text does not fit)
//   <toc title="…" ids="a,b">          index lines for those pages
//   <shot img="NAME" cap="…">          picture img/<language>/NAME.jpg (made by shots.mjs)
//   {1}  red number, the same as on the picture      {p:ID}  link with the page number of that page
//   {qr} QR code of the APK link      {apk} the link itself      {date} month of this guide
import fs from 'fs';
import path from 'path';
import { createRequire } from 'module';
import { fileURLToPath, pathToFileURL } from 'url';
const require = createRequire(import.meta.url), qrcode = require('qrcode-generator'), { chromium } = require('playwright');
const DIR = path.dirname(fileURLToPath(import.meta.url));

const DATE = { bn: 'ডিসেম্বর ২০২৬', en: 'December 2026' };      // change it with every guide update
const APK = 'https://github.com/shovon-mandal/home-cctv/releases/download/app-latest/HomeCCTV.apk';
const LANGS = {       // the app opens these file names from GitHub: do not rename them
  bn: { out: 'HomeCCTV-User-Guide-Bangla.pdf', index: 'সূচিপত্র', page: n => `পৃষ্ঠা ${n}`, num: n => String(n).replace(/\d/g, d => '০১২৩৪৫৬৭৮৯'[d]) },
  en: { out: 'HomeCCTV-User-Guide-English.pdf', index: 'Index', page: n => `page ${n}`, num: String },
};
const attr = (s, k) => (s.match(new RegExp(`\\b${k}="([^"]*)"`)) || [])[1];
const qr = () => { const q = qrcode(0, 'M'); q.addData(APK); q.make(); return `<span class="qr">${q.createSvgTag({ cellSize: 4, margin: 0, scalable: true })}</span>`; };
const fontCss = ['inter', 'noto-sans-bengali'].flatMap(f => [400, 600, 700, 800].map(w => pathToFileURL(require.resolve(`@fontsource/${f}/${w}.css`)).href)).map(u => `<link rel="stylesheet" href="${u}">`).join('');

function render(lang) {
  const L = LANGS[lang], src = fs.readFileSync(path.join(DIR, lang + '.html'), 'utf8');
  const pages = [...src.matchAll(/<page ([^>]*)>([\s\S]*?)<\/page>/g)].map(m => ({ id: attr(m[1], 'id'), title: attr(m[1], 'title'), body: m[2] }));
  const at = id => { const i = pages.findIndex(p => p.id === id); if (i < 0) throw new Error(`${lang}: no page with id "${id}"`); return i; };
  const shots = [], listed = [];
  const fill = s => s
    .replace(/<shot ([^>]*)>/g, (_, a) => {
      const img = attr(a, 'img'), f = `img/${lang}/${img}.jpg`; shots.push(img);
      if (!fs.existsSync(path.join(DIR, f))) throw new Error(`no picture ${f}`);
      return `<figure><img src="${f}"><figcaption>${attr(a, 'cap') || ''}</figcaption></figure>`;
    })
    .replace(/<toc ([^>]*)>/g, (_, a) => `<div><h3>${attr(a, 'title')}</h3>${attr(a, 'ids').split(',').map(id => { listed.push(id); return `<a href="#${id}"><span>${pages[at(id)].title}</span><i></i><b>${L.num(at(id) + 1)}</b></a>`; }).join('')}</div>`)
    .replace(/\{p:([\w-]+)\}/g, (_, id) => `<a href="#${id}">${L.page(L.num(at(id) + 1))}</a>`)
    .replace(/\{(\d+)\}/g, '<span class="n">$1</span>').replace(/\{qr\}/g, qr).replace(/\{apk\}/g, APK).replace(/\{date\}/g, DATE[lang]);
  const html = pages.map((p, i) => {
    const back = p.id === 'index' ? '' : `<a class="toindex" href="#index">☰ ${L.index}</a>`;
    if (p.id === 'cover') return `<div class="page cover" id="cover"><div style="float:right">${back}</div>${fill(p.body)}</div>`;
    return `<div class="page" id="${p.id}"><div class="head"><h1>${p.title}</h1>${back}</div>${fill(p.body)}
      <div class="foot"><a href="${p.id === 'index' ? '#cover' : '#index'}">${p.id === 'index' ? '↑ Home CCTV' : '← ' + L.index}</a><span>${L.num(i + 1)}</span></div></div>`;
  }).join('\n');
  const lost = pages.map(p => p.id).filter(id => !['cover', 'index', ...listed].includes(id));
  if (lost.length) throw new Error(`${lang}: not in the index: ${lost}`);
  const marks = pages.map(p => p.id + ':' + [...new Set(p.body.match(/\{\d+\}/g) || [])].sort());
  return { ids: pages.map(p => p.id), shots, marks, html: `<!doctype html><html lang="${lang}"><head><meta charset="utf-8"><title>Home CCTV User Guide${lang === 'bn' ? ' (Bangla)' : ''}</title>${fontCss}<link rel="stylesheet" href="style.css"></head><body>${html}</body></html>` };
}

const made = Object.fromEntries(Object.keys(LANGS).map(l => [l, render(l)]));
for (const k of ['ids', 'shots', 'marks']) if (made.bn[k].join() !== made.en[k].join()) throw new Error(`bn.html and en.html do not match (${k}):\n${made.bn[k].filter((x, i) => x !== made.en[k][i])}\n${made.en[k].filter((x, i) => x !== made.bn[k][i])}`);

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
try {
  await Promise.all(Object.entries(made).map(async ([lang, m]) => {
    const tmp = path.join(DIR, `.${lang}.tmp.html`); fs.writeFileSync(tmp, m.html);
    try {
      const pg = await browser.newPage(); await pg.goto(pathToFileURL(tmp).href, { waitUntil: 'networkidle' }); await pg.evaluate(() => document.fonts.ready);
      const over = await pg.evaluate(() => [...document.querySelectorAll('.page')].map(p => {
        const f = p.querySelector('.foot'), limit = f ? f.getBoundingClientRect().top : p.getBoundingClientRect().bottom - 20;
        return [p.id, Math.round(Math.max(...[...p.children].filter(c => c !== f).map(c => c.getBoundingClientRect().bottom)) - limit)];
      }).filter(x => x[1] > 0).map(x => `${x[0]} (${x[1]}px too long)`));
      if (over.length) throw new Error(`${lang}: text does not fit on page: ${over.join(', ')}`);
      const out = path.join(DIR, '..', LANGS[lang].out);
      await pg.pdf({ path: out, preferCSSPageSize: true, printBackground: true, outline: true, tagged: true });
      console.log(LANGS[lang].out, m.ids.length, 'pages', (fs.statSync(out).size / 1e6).toFixed(1) + ' MB');
    } finally { fs.unlinkSync(tmp); }
  }));
} finally { await browser.close(); }
