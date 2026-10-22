// Capture mockups + the real running service, then compose review sheets.
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');

const CHROME = '/usr/bin/chromium';
const ROOT = __dirname;
const SHOTS = path.join(ROOT, 'shots');
const OUT = path.join(ROOT, 'review');
fs.mkdirSync(SHOTS, { recursive: true });
fs.mkdirSync(OUT, { recursive: true });

const dirs = [
  ['A', 'dir-a.html', 'Direction A — Console'],
  ['B', 'dir-b.html', 'Direction B — Drop-first'],
  ['C', 'dir-c.html', 'Direction C — Operations board'],
];

const fileUrl = (f, theme) => 'file://' + path.join(ROOT, 'mockups', f) + (theme === 'dark' ? '?theme=dark' : '');

(async () => {
  const browser = await chromium.launch({ executablePath: CHROME, args: ['--font-render-hinting=none', '--force-color-profile=srgb'] });

  // 1. TODAY: the real service, only UI that exists = FastAPI /docs
  const cur = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  const cp = await cur.newPage();
  await cp.goto('http://192.168.1.50:9000/docs', { waitUntil: 'load', timeout: 30000 });
  await cp.waitForTimeout(3000);
  await cp.screenshot({ path: path.join(SHOTS, 'today-docs.png') });
  await cur.close();

  // 2. directions
  for (const [k, f] of dirs) {
    for (const theme of ['light', 'dark']) {
      const dc = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
      const dp = await dc.newPage();
      await dp.goto(fileUrl(f, theme), { waitUntil: 'load' });
      await dp.waitForTimeout(1200);
      await dp.screenshot({ path: path.join(SHOTS, `d${k}-desktop-${theme}.png`) });
      await dc.close();

      const mc = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
      const mp = await mc.newPage();
      await mp.goto(fileUrl(f, theme), { waitUntil: 'load' });
      await mp.waitForTimeout(1000);
      await mp.screenshot({ path: path.join(SHOTS, `d${k}-phone-${theme}.png`), fullPage: true });
      await mc.close();
    }
  }
  await browser.close();

  // 3. compose review sheet per direction
  const b64 = (p) => fs.readFileSync(path.join(SHOTS, p)).toString('base64');

  const sheet = (title, key) => `
  <body style="margin:0;background:#0d1117;color:#e6edf3;font:400 15px/1.45 Inter,system-ui,sans-serif;padding:26px 26px 34px">
    <div style="display:flex;align-items:baseline;gap:12px;margin-bottom:4px">
      <div style="font-size:23px;font-weight:650;letter-spacing:-.3px">${title}</div>
      <div style="font-size:13px;color:#8b949e">whisper-asr · gpu-laptop · 1440×900 desktop, 390×844 phone</div>
    </div>
    <div style="font-size:13px;color:#8b949e;margin-bottom:18px">
      Left panel is TODAY, captured live from 192.168.1.50:9000 — the only interface that exists right now.
      Mockups use real model, GPU and transcription values; rows tagged <span style="border:1px dashed #3b4658;border-radius:4px;padding:0 4px;font-size:10px">SAMPLE</span> are invented filler.
    </div>
    <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;align-items:start">
      ${panel('TODAY — real /docs (no dashboard)', b64('today-docs.png'), 900)}
      ${panel('NEW — desktop · light', b64(`d${key}-desktop-light.png`), 1250, '#7aa7ff')}
      ${panel('NEW — desktop · dark', b64(`d${key}-desktop-dark.png`), 1250, '#7aa7ff')}
    </div>
    <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin-top:18px;align-items:start">
      ${panel('phone · light · 390 px', b64(`d${key}-phone-light.png`), 560, '#7aa7ff')}
      ${panel('phone · dark · 390 px', b64(`d${key}-phone-dark.png`), 560, '#7aa7ff')}
      <div style="grid-column:span 2;background:#12161f;border:1px solid #232a38;border-radius:12px;padding:16px 18px;font-size:13.5px;color:#c3ccd9">
        <div style="font-size:11px;letter-spacing:.6px;text-transform:uppercase;color:#6f7d92;font-weight:600;margin-bottom:8px">What this direction is</div>
        ${DESC[key]}
      </div>
    </div>
  </body>`;

  const panel = (label, data, w, color = '#8b949e') => `
    <div>
      <div style="font-size:11.5px;letter-spacing:.6px;text-transform:uppercase;font-weight:650;color:${color};margin-bottom:8px">${label}</div>
      <img style="width:${w}px;max-width:100%;display:block;border-radius:10px;border:1px solid #232a38" src="data:image/png;base64,${data}">
    </div>`;

  const DESC = {
    A: `<p style="margin:0 0 8px">App shell with a left rail (Transcribe / History / System / API). Upload card on top, transcript and stats below it, system + recent jobs in a right column.</p>
        <p style="margin:0 0 8px;color:#8b949e">Best for daily use: everything visible at once on a 1440 screen with no scrolling, and it matches the homelab look (Arcane, dashy).</p>
        <p style="margin:0;color:#8b949e">Weak spot: the rail is dead weight on phone, so the phone view drops it and stacks.</p>`,
    B: `<p style="margin:0 0 8px">No chrome. One large drop target as the whole point of the page, transcript directly under it, history as a compact list beside it.</p>
        <p style="margin:0 0 8px;color:#8b949e">Fastest path for "I just want to transcribe this file": one big target, one result.</p>
        <p style="margin:0;color:#8b949e">Weak spot: monitoring is reduced to a health dot, so it answers "is it up" but not "why is it slow".</p>`,
    C: `<p style="margin:0 0 8px">Monitoring first: four KPI tiles (status, VRAM, throughput, audio processed), a speed chart and a request log. Upload is a compact side panel plus a header button.</p>
        <p style="margin:0 0 8px;color:#8b949e">This is the direction if the dashboard is mainly "is the box healthy and how fast is it" — it replaces the cron watchdog with something you can glance at.</p>
        <p style="margin:0;color:#8b949e">Weak spot: transcription is a secondary action, and the chart needs a metrics history the API does not record yet.</p>`,
  };

  const browser2 = await chromium.launch({ executablePath: CHROME, args: ['--force-color-profile=srgb'] });
  for (const [k, , title] of dirs) {
    const ctx = await browser2.newContext({ viewport: { width: 2900, height: 1200 }, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    await p.setContent(sheet(title, k), { waitUntil: 'load' });
    await p.waitForTimeout(600);
    const out = path.join(OUT, `direction-${k.toLowerCase()}.png`);
    await p.screenshot({ path: out, fullPage: true });
    console.log(out, (fs.statSync(out).size / 1024 / 1024).toFixed(2) + ' MB');
    await ctx.close();
  }
  await browser2.close();
})();
