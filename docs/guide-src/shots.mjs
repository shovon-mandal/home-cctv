// Takes every picture of the guide from the real dashboard, on made-up data:   npm run shots [-- name name …]
// Needs python3, ffmpeg and Chromium. Writes img/en/*.jpg and img/bn/*.jpg. A shot fails when a numbered element is gone:
// that is the sign that the guide needs an update.
import fs from 'fs';
import os from 'os';
import path from 'path';
import { spawn, execFileSync } from 'child_process';
import { createRequire } from 'module';
import { fileURLToPath } from 'url';
const { chromium } = createRequire(import.meta.url)('playwright');
const DIR = path.dirname(fileURLToPath(import.meta.url)), PORT = 8097, URL_ = `http://localhost:${PORT}/`;
const only = process.argv.slice(2), KINDS = { cam1: 'gate', cam2: 'garage', cam3: 'garden', cam4: 'roof' };
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'cctv-guide-'));
// the pictures show half past seven in the evening, whatever the time is now
let off = 19 - new Date().getUTCHours(); if (off > 12) off -= 24; if (off < -11) off += 24;
const TZ = off ? `Etc/GMT${off > 0 ? '-' : '+'}${Math.abs(off)}` : 'Etc/GMT';

/* name: [open(page), [numbered elements], what to cut out (element, or [from element, to element]), options] */
const tab = n => async p => { await p.evaluate(n => showTab(n), n); await p.waitForTimeout(1500); };
const focusCam = id => async p => { await p.evaluate(id => setFocus(id), id); await p.waitForTimeout(900); };
const click = s => async p => { await p.locator(s).first().click(); await p.waitForTimeout(700); };
const then = (...f) => async p => { for (const x of f) await x(p); };
const settings = tab('users');
const T = '#live .tile.big';
const SHOTS = {
  address: [async p => { await p.setContent(addressPage(await p.evaluate(() => LANG))); }, ['#lang', '#home', '#net', '#save'], '#all'],
  login: [async p => { await p.context().clearCookies(); await p.reload(); await p.waitForTimeout(800); }, ['#lu', '#lp', '#loginBtn', '#langBtn2'], '#login', { h: 640 }],
  live: [async () => {}, ['#tabLive', '#tabEvents', '#tabRecs', '#tabUsers', '#meBtn', '#chips', '#stStorage'], null],
  'live-bar': [async () => {}, ['#bellBtn', '#actBtn', '#laySeg', '#tourBtn', '#wallBtn'], '.livebar'],
  one: [focusCam('cam1'), ['.snd', '.pz', '.sens', '.pic', '.hist', '.snap', '.q', '.rotb', '.fs'].map(s => `${T} .tools ${s}`), '#live', { h: 620 }],
  ptz: [then(focusCam('cam1'), click(`${T} .pz`)), [`${T} .ptz`], '#live', { h: 620 }],
  pc: [async () => {}, ['.tabs', '.statusbar', '#chips', '#activity', '.ltools', '.tile .tools'], null, { w: 1280, h: 760 }],
  events: [tab('events'), ['#evCams', '#evDate', '#evChart', '#evHours', '#bmBox', '#evList .evcard'], null],
  play: [then(tab('recs'), playing), ['#recCam', '.dnav', '#pvFs', '#pvPrev', '#pvNext', '#recSrc'], ['#recs .row', '.pbar'], { h: 1400 }],
  timeline: [then(tab('recs'), playing), ['#pvRate', '#pvLite', '#mPrev', '#zIn', '#jumpT', '#day', '#hourpick', '#strip'], ['.tlctl', '#strip'], { h: 1500 }],
  'rec-tools': [then(tab('recs'), playing), ['#pvSnap', '#pvStar', '#pvDl', '#pvDel'], '.pbar', { h: 1400 }],
  range: [then(tab('recs'), playing, click('#xBox summary')), ['#xFrom', '#xTo', '#xQ', '#xGo'], '#xBox', { h: 1500 }],
  star: [then(tab('recs'), playing, click('#pvStar'), async p => { await p.fill('#bmNote', 'Parcel delivered'); }), ['#bmNote', '#bmForm .btn'], '#bmForm', { h: 1000 }],
  alerts: [async p => { await p.evaluate(() => openPhoneAlerts()); await p.waitForTimeout(500); }, ['#alMain .urow', '#alCams', '#alGap', '#alWhen', '#alOpts .checks:last-child', '#alTest'], '#alDlg .card', { h: 1000 }],
  menu: [click('#meBtn'), ['#mGuide', '#mApp', '#mUpd', '#mTheme', '#mAlert', '#mPass', '#mLogout'], '#menu'],
  guide: [then(settings, async p => { await p.evaluate(() => { $('#guideDlg').show(); $('#gTitle').textContent = GUIDES[LANG][0]; $('#gPages').innerHTML = `<div class="gload"><b>64%</b><div class="bar"><i style="width:64%"></i></div>${t('guideLoad')}</div>`; }); }),
    ['#gToc', '#gOut', '#gIn', '#gDl', '#gX'], '#guideDlg', { h: 420 }],
  'guide-open': [settings, ['#guidePanel [data-guide=bn]', '#guidePanel [data-guide=en]'], '#guidePanel', { h: 7000 }],
  find: [then(settings, async p => { await p.fill('#findQ', 'update'); }), ['#findQ', '#findRes button', '#findX'], '#findPanel'],
  'cam-list': [settings, ['#clist .urow button'], '#clist', { h: 7000 }],
  'cam-form': [then(settings, async p => {
    await p.selectOption('#cType', 'hikvision'); await p.fill('#cName', 'Front gate'); await p.fill('#cHost', '192.168.0.21'); await p.fill('#cPass', 'sample');
    await p.click('#cTest'); await p.waitForTimeout(900); }), ['#cName', '#cScan', '#cType', '#cHost', '#cPass', '#cOnvif', '#cMode', '#cForm .grid2 .checks', '#cTest', '#cForm [type=submit]'], '#cForm', { h: 7000 }],
  sound: [settings, ['#sndPanel > .urow', '#sndList .urow input'], '#sndPanel', { h: 7000 }],
  sens: [async p => { await p.evaluate(() => openSens(CAMS[0])); await p.waitForTimeout(500); }, ['#sensLvl', '#sensForm .btn'], '#sensForm'],
  picture: [async p => { await p.evaluate(() => openPicture(CAMS[0])); await p.waitForTimeout(900); }, ['#picWdr', '#picBr', '#picSat', '#picRes', '#picBit', '#picSave'], '#picForm', { h: 1000 }],
  storage: [click('#stStorage'), ['#ejBtn'], '#stDlg .card'],
  drive: [click('#stDrive'), [], '#drvDlg .card'],
  'drive-set': [then(settings, async p => { await p.evaluate(() => { $('#drvSteps').style.display = 'block'; $('#drvState').textContent = t('drvNot'); $('#drvStart').textContent = t('drvConnect'); $('#drvCheck').style.display = $('#drvOff').style.display = 'none'; }); }),
    ['#drvStart', '#drvGo', '#drvUrl', '#drvFinish'], '.panel:has(#drvState)', { h: 7000 }],
  'drive-key': [then(settings, async p => { await p.evaluate(() => { $('#drvKey').open = true; $('#drvState').textContent = t('drvNot'); $('#drvStart').textContent = t('drvConnect'); $('#drvCheck').style.display = $('#drvOff').style.display = 'none'; }); await p.fill('#drvCid', '1234567890-sample.apps.googleusercontent.com'); await p.fill('#drvSec', 'sample-secret'); }),
    ['#drvKey summary', '#drvCid', '#drvSec', '#drvStart'], '.panel:has(#drvState)', { h: 7000 }],
  limits: [settings, ['#limSdR', '#limSsd', '#limDrive', '#limDays', '#limForm .btn'], '.panel:has(#limForm)', { h: 7000 }],
  health: [settings, [], '#hlPanel', { h: 7000 }],
  system: [settings, ['#siteName', '#sysUpd', '#autoUpdRow', '#sysPub'], '.panel:has(#sysVer)', { h: 7000 }],
  'user-list': [settings, ['#ulist .urow button', '#ulist .urow .danger'], '#ulist', { h: 7000 }],
  'user-form': [then(settings, async p => { await p.fill('#uName', 'karim'); await p.fill('#uPass', 'sample-password'); }), ['#uName', '#uPass', '#uRole', '#uCams', 'label:has(#uRecs)', '#uViewerOpts .checks:last-child', '#uForm [type=submit]'], '#uForm', { h: 7000 }],
  share: [then(settings, async p => { await p.selectOption('#shareUser', 'rahim'); }), ['#shareUser', '#shareCopy'], '.panel:has(#shareCard)', { h: 7000 }],
};
async function playing(p) {
  await p.waitForFunction(() => pv.readyState >= 2, null, { timeout: 15000 });
  await p.evaluate(() => { pv.pause(); pv.currentTime = 21; }); await p.waitForTimeout(900);
}
/* The app's own first screen is Android, not a web page: redrawn here from SettingsActivity.java (same words, Bn.java) */
function addressPage(lang) {
  const src = f => fs.readFileSync(path.join(DIR, '../../android/app/src/main/java/io/github/shovonmandal/homecctv', f), 'utf8');
  const bn = Object.fromEntries([...src('Bn.java').matchAll(/T\.put\("([^"]*)",\s*"([^"]*)"\)/g)].map(m => [m[1], m[2]]));
  const all = [...src('SettingsActivity.java').matchAll(/tx\("([^"]*)"\)/g)].map(m => m[1]);
  const x = s => { const en = all.find(a => a.startsWith(s)); if (!en) throw new Error(`SettingsActivity.java has no text "${s}…"`); return lang === 'bn' ? bn[en] || en : en; };
  const inp = (id, v) => `<div id="${id}" style="background:#161b22;border:1px solid #2a313c;border-radius:10px;padding:12px;font-size:16px">${v}</div>`;
  const lab = s => `<p style="color:#8b949e;font-size:13px;margin:18px 0 6px">${s}</p>`;
  return `<meta name="viewport" content="width=device-width"><body style="margin:0;background:#0d1117;color:#e6edf3;font:14px/1.45 Roboto,'Noto Sans Bengali',sans-serif"><div id="all" style="padding:26px 22px">
    <div style="display:flex;align-items:center"><b style="font-size:24px;flex:1">📹 Home CCTV</b><span id="lang" style="border:1px solid #2a313c;background:#161b22;border-radius:10px;padding:9px 18px">${lang === 'bn' ? 'EN' : 'বাং'}</span></div>
    <p style="color:#8b949e">${x('Enter the CCTV server')}</p>${lab(x('🏠'))}${inp('home', '192.168.0.10')}${lab(x('🌍'))}${inp('net', 'https://cctv.example.ts.net:8443')}
    <p style="color:#8b949e;font-size:13px">${x('At home the app')}</p><div id="save" style="background:#3fb950;color:#04140a;border-radius:10px;text-align:center;padding:14px;font-size:16px;margin-top:20px">Save</div></div></body>`;
}

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
let demo;
try {
  // sample camera pictures and one minute of sample video
  const pics = path.join(tmp, 'pictures'), fr = path.join(tmp, 'frames'); fs.mkdirSync(pics); fs.mkdirSync(fr);
  const art = await browser.newPage(); await art.addScriptTag({ path: path.join(DIR, 'scene.js') });
  const still = async (file, k, t, night, w) => fs.writeFileSync(file, Buffer.from((await art.evaluate(([k, t, n, w]) => {
    const c = document.createElement('canvas'); c.width = w; c.height = w * 9 / 16; drawScene(c, k, t, n); return c.toDataURL('image/jpeg', .8); }, [k, t, night, w])).split(',')[1], 'base64'));
  for (const k of Object.values(KINDS)) for (const n of ['day', 'night']) await still(path.join(pics, `${k}-${n}.jpg`), k, 3, n === 'night', 480);
  for (let i = 0; i < 60; i++) await still(path.join(fr, String(i).padStart(3, '0') + '.jpg'), 'gate', i, true, 960);
  execFileSync('ffmpeg', ['-loglevel', 'error', '-framerate', '1', '-i', path.join(fr, '%03d.jpg'), '-r', '5', '-c:v', 'libvpx', '-b:v', '400k', '-deadline', 'realtime', '-cpu-used', '8', path.join(pics, 'clip.webm')]);
  await art.close();
  demo = spawn('python3', [path.join(DIR, 'demo.py'), tmp, String(PORT)], { env: { ...process.env, TZ }, stdio: 'ignore' });
  for (let i = 0; ; i++) { try { await fetch(URL_); break; } catch (e) { if (i > 80 || demo.exitCode !== null) throw new Error('the demo dashboard did not start'); await new Promise(r => setTimeout(r, 500)); } }

  const token = (await (await fetch(URL_ + 'api/login', { method: 'POST', headers: { 'X-Requested-With': 'cctv' }, body: JSON.stringify({ user: 'admin', pass: 'sample-password' }) })).headers.get('set-cookie')).match(/cctv_session=([^;]+)/)[1];
  const jobs = ['en', 'bn'].flatMap(lang => Object.entries(SHOTS).filter(([n]) => !only.length || only.includes(n)).map(([name, shot]) => [lang, name, shot]));
  for (const lang of ['en', 'bn']) fs.mkdirSync(path.join(DIR, 'img', lang), { recursive: true });
  const worker = async () => {
    for (let job; (job = jobs.shift());) {
      const [lang, name, [open, marks, cut, o = {}]] = job;
      const wide = o.w > 700, ctx = await browser.newContext({ viewport: { width: o.w || 390, height: o.h || 844 }, deviceScaleFactor: wide ? 1.5 : 2, hasTouch: !wide, isMobile: !wide, timezoneId: TZ, colorScheme: 'dark' });
      await ctx.addCookies([{ name: 'cctv_session', value: token, url: URL_ }]);
      await ctx.addInitScript(([lang, wide]) => {
        try { localStorage.setItem('cctv.lang', JSON.stringify(lang)); } catch {}
        // what the Android app offers the page (see MainActivity.Bridge)
        if (!wide) window.CCTVApp = { openSettings() {}, alertsInfo: () => JSON.stringify({ on: true, state: 'ok', allowed: true, battery: true, user: 'admin', opts: { off: ['cam4'], gap: 5, from: 0, to: 0, vibrate: true, sound: true } }), alertsOn() {}, alertsOff() {} };
      }, [lang, wide]);
      const p = await ctx.newPage(); p.on('pageerror', e => { throw new Error(`${name}: ${e.message}`); });
      await p.goto(URL_); await p.addScriptTag({ path: path.join(DIR, 'scene.js') });
      await p.waitForFunction(() => typeof ME !== 'undefined' && ME && CAMS.length);
      await p.evaluate(K => {                        // drawn pictures in place of the camera streams
        LivePlayer.prototype.connect = function () {
          const c = document.createElement('canvas'); c.width = 1280; c.height = 720; const k = K[this.src.slice(0, 4)];
          drawScene(c, k, 3, true); this.video.srcObject = c.captureStream(5); this.video.play().catch(() => {});
          this.tick = setInterval(() => { if (this.stopped) return clearInterval(this.tick); drawScene(c, k, 3, true); }, 200); this.onState('ok', '');
        };
        for (const T of tiles.values()) if (!T.player.stopped) T.start();
      }, KINDS);
      await p.waitForTimeout(1300);
      await open(p); await p.waitForTimeout(300);
      const clip = await p.evaluate(([marks, cut]) => {
        const box = s => { const e = document.querySelector(s), r = e && e.getBoundingClientRect(); if (!r || !r.width) throw new Error('not on the page: ' + s); return r; };
        const host = [...document.querySelectorAll('dialog[open]')].pop() || document.body;
        const base = host === document.body ? { left: 0, top: 0 } : host.getBoundingClientRect();
        marks.map(box).forEach((r, i) => {
          const m = document.createElement('div'), n = document.createElement('b'), pad = 2;
          m.style.cssText = `position:fixed;z-index:99999;pointer-events:none;border:2px solid #e11d48;border-radius:8px;left:${r.left - pad}px;top:${r.top - pad}px;width:${r.width + pad * 2}px;height:${r.height + pad * 2}px;box-sizing:border-box`;
          n.textContent = i + 1; n.style.cssText = 'position:absolute;left:-9px;top:-9px;min-width:19px;height:19px;border-radius:99px;background:#e11d48;color:#fff;font:700 12px/19px Inter,Arial,sans-serif;text-align:center';
          m.appendChild(n); host.appendChild(m);
          const q = m.getBoundingClientRect(); if (Math.abs(q.left - r.left + pad) > 1) { m.style.left = r.left - pad - base.left + 'px'; m.style.top = r.top - pad - base.top + 'px'; }
          const f = n.getBoundingClientRect(); if (f.left < 1) n.style.left = '0px'; if (f.top < 1) n.style.top = '0px';
        });
        if (!cut) return null;
        const a = box(Array.isArray(cut) ? cut[0] : cut), z = box(Array.isArray(cut) ? cut[1] : cut), g = 12;
        const x = Math.max(0, Math.min(a.left, z.left) - g), y = Math.max(0, a.top - g);
        return { x, y, width: Math.min(innerWidth, Math.max(a.right, z.right) + g) - x, height: Math.min(innerHeight, z.bottom + g) - y };
      }, [marks, cut]).catch(e => { throw new Error(`${lang}/${name}: ${e.message}`); });
      await p.screenshot({ path: path.join(DIR, 'img', lang, name + '.jpg'), type: 'jpeg', quality: 82, ...(clip ? { clip } : {}) });
      await ctx.close();
      process.stdout.write(`${lang}/${name} `);
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  console.log();
} finally { await browser.close(); if (demo) demo.kill(); fs.rmSync(tmp, { recursive: true, force: true }); }
