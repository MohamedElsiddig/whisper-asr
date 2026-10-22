// Capture + audit the LIVE dashboard (not a mockup) and compose a 2K review sheet.
// Runs inside a Playwright container on the laptop: nothing installed on the host.
//   docker run --rm -v <repo>:/w -v asr-node:/nm -w /w/docker/whisper-asr-api/design/dashboard \
//     -e NODE_PATH=/nm/node_modules -e CHROME=/ms-playwright/chromium-1148/chrome-linux/chrome \
//     mcr.microsoft.com/playwright:v1.49.1-jammy node capture-live.js
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');

const CHROME = process.env.CHROME;
const ROOT = __dirname;
const APP = process.env.APP || 'http://192.168.1.50:9000';
const SHOTS = path.join(ROOT, 'shots-live');
const OUT = path.join(ROOT, 'review');
fs.mkdirSync(SHOTS, { recursive: true });
fs.mkdirSync(OUT, { recursive: true });

const VIEWPORTS = [[2560, 1440, 'desktop', 1], [390, 844, 'phone', 1]];

async function audit(page, client, label) {
  await client.send('DOM.enable');
  await client.send('CSS.enable');
  const res = await page.evaluate(() => {
    const vw = window.innerWidth;
    const out = {
      label, vw, docW: document.documentElement.scrollWidth, docH: document.documentElement.scrollHeight,
      overflowX: [], clipped: [], faces: 0, facesLoaded: 0, failed: [], rtlNode: null, gaps: [], docFits: true,
    };
    out.faces = document.fonts.size;
    out.facesLoaded = [...document.fonts].filter((f) => f.status === 'loaded').length;
    for (const el of document.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right > vw + 1 && r.width < vw * 1.2) {
        out.overflowX.push({ sel: (el.id || el.className || el.tagName) + '', right: Math.round(r.right), w: Math.round(r.width) });
      }
      const cs = getComputedStyle(el);
      if ((cs.overflow === 'hidden' || cs.overflowY === 'hidden') && el.scrollHeight > el.clientHeight + 2 && el.clientHeight > 0) {
        out.clipped.push({ sel: (el.id || el.className || el.tagName) + '', scrollH: el.scrollHeight, clientH: el.clientHeight });
      }
    }
    out.overflowX = out.overflowX.slice(0, 6);
    out.clipped = out.clipped.slice(0, 6);
    out.docFits = document.documentElement.scrollHeight <= window.innerHeight + 2;

    // stacked-sibling gaps in both columns
    const cols = [...document.querySelectorAll('#view-transcribe .col')];
    for (const col of cols) {
      const kids = [...col.children].map((k) => k.getBoundingClientRect());
      for (let i = 1; i < kids.length; i++) {
        out.gaps.push(Math.round(kids[i].top - kids[i - 1].bottom));
      }
    }
    const t = document.getElementById('transcript');
    if (t && !t.hidden && t.textContent.trim()) out.rtlNode = t;
    return out;
  }, label);

  res.failed = page.__failed || [];
  if (res.rtlNode) {
    const { root } = await client.send('DOM.getDocument', { depth: -1 });
    const { nodeId } = await client.send('DOM.querySelector', { nodeId: root.nodeId, selector: 'body' });
    const { nodeIds } = await client.send('DOM.querySelectorAll', { nodeId: root.nodeId, selector: '#transcript' });
    const target = nodeIds[nodeIds.length - 1];
    try {
      const fonts = await client.send('CSS.getPlatformFontsForNode', { nodeId: target });
      res.rtlFonts = (fonts.fonts || []).map((f) => `${f.familyName}:${f.glyphCount}`);
      const dir = await page.evaluate(() => {
        const t = document.getElementById('transcript');
        const cs = getComputedStyle(t);
        return { direction: cs.direction, align: cs.textAlign, chars: t.textContent.length };
      });
      res.rtlDir = dir;
    } catch (e) {
      res.rtlFonts = ['probe failed: ' + e.message];
    }
  }
  delete res.rtlNode;
  return res;
}

async function composeSheet(shots) {
  const b = await chromium.launch({
    ...(CHROME ? { executablePath: CHROME } : {}),
    args: ['--force-color-profile=srgb', '--font-render-hinting=none'],
  });
  const p = await b.newPage({ viewport: { width: 2560, height: 1600 } });
  const b64 = (f) => 'data:image/png;base64,' + fs.readFileSync(f).toString('base64');
  const cell = (label, file, note, maxW = 1246) => `
    <figure>
      <figcaption><b>${label}</b>${note ? ` <span>${note}</span>` : ''}</figcaption>
      <img src="${b64(file)}" style="width:${maxW}px">
    </figure>`;
  await p.setContent(`<html><body style="margin:0;background:#0b0e14;color:#e8edf6;
      font:500 20px/1.4 Inter,system-ui,sans-serif;padding:26px">
    <div style="display:flex;align-items:baseline;gap:16px;margin-bottom:20px">
      <div style="font-size:34px;font-weight:700;letter-spacing:-.6px">whisper-asr dashboard — built, running on gpu-laptop</div>
      <div style="color:#94a2b8;font-size:20px">live captures at 2560×1440 (dsf 1) · 390×844 phone · real jobs, real GPU</div>
    </div>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:22px">
      ${cell('TODAY', shots.today, 'FastAPI /docs — the only interface before this build')}
      ${cell('NEW · Transcribe (dark)', shots.dark, 'D4 Console + Operations · real Arabic job 12.3×')}
      ${cell('NEW · Transcribe (light)', shots.light, 'theme toggle, persisted')}
      ${cell('NEW · History', shots.history, 'persisted in jobs.jsonl volume')}
      ${cell('NEW · System', shots.system, 'live nvidia-smi: VRAM, util, °C')}
      ${cell('NEW · Phone 390px', shots.phone, 'stacked, rail hidden, RTL transcript')}
    </div>
  </body></html>`);
  await p.waitForTimeout(600);
  const out = path.join(OUT, 'dashboard-built-2k.png');
  await p.screenshot({ path: out, fullPage: true });
  await b.close();
  return out;
}

(async () => {
  const b = await chromium.launch({
    ...(CHROME ? { executablePath: CHROME } : {}),
    args: ['--force-color-profile=srgb', '--font-render-hinting=none', '--hide-scrollbars'],
  });
  const audits = [];
  const shots = {};

  const openJob = async (p) => {
    const row = await p.$('#log-body tr.row');
    if (row) {
      await row.click();
      await p.waitForTimeout(1400);
      await p.waitForFunction(() => {
        const t = document.getElementById('transcript');
        return t && !t.hidden && t.textContent.trim().length > 20;
      }, { timeout: 15000 }).catch(() => {});
      await p.waitForTimeout(500);
    }
  };

  // ---------- desktop ----------
  const ctx = await b.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 1 });
  const p = await ctx.newPage();
  p.__failed = [];
  p.on('requestfailed', (r) => p.__failed.push(r.url()));
  const client = await ctx.newCDPSession(p);

  await p.goto(APP + '/docs', { waitUntil: 'load' });
  await p.waitForTimeout(2000);
  shots.today = path.join(SHOTS, 'today-docs.png');
  await p.screenshot({ path: shots.today });

  await p.goto(APP + '/', { waitUntil: 'load' });
  await p.evaluate(() => localStorage.setItem('asr-theme', 'dark'));
  await p.reload({ waitUntil: 'load' });
  await p.waitForTimeout(1600);
  await openJob(p);
  shots.dark = path.join(SHOTS, 'live-dark.png');
  await p.screenshot({ path: shots.dark });
  audits.push(await audit(p, client, 'transcribe/dark/2560'));

  await p.evaluate(() => localStorage.setItem('asr-theme', 'light'));
  await p.reload({ waitUntil: 'load' });
  await p.waitForTimeout(1500);
  await openJob(p);
  shots.light = path.join(SHOTS, 'live-light.png');
  await p.screenshot({ path: shots.light });
  audits.push(await audit(p, client, 'transcribe/light/2560'));

  await p.evaluate(() => localStorage.setItem('asr-theme', 'dark'));
  await p.goto(APP + '/#/history', { waitUntil: 'load' });
  await p.waitForTimeout(1400);
  shots.history = path.join(SHOTS, 'live-history.png');
  await p.screenshot({ path: shots.history });
  audits.push(await audit(p, client, 'history/dark/2560'));

  await p.goto(APP + '/#/system', { waitUntil: 'load' });
  await p.waitForTimeout(1400);
  shots.system = path.join(SHOTS, 'live-system.png');
  await p.screenshot({ path: shots.system });
  audits.push(await audit(p, client, 'system/dark/2560'));

  // ---------- phone ----------
  const ctx2 = await b.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 1 });
  const p2 = await ctx2.newPage();
  p2.__failed = [];
  p2.on('requestfailed', (r) => p2.__failed.push(r.url()));
  const client2 = await ctx2.newCDPSession(p2);
  await p2.goto(APP + '/', { waitUntil: 'load' });
  await p2.evaluate(() => localStorage.setItem('asr-theme', 'dark'));
  await p2.reload({ waitUntil: 'load' });
  await p2.waitForTimeout(1500);
  await openJob(p2);
  shots.phone = path.join(SHOTS, 'live-phone.png');
  await p2.screenshot({ path: shots.phone });
  audits.push(await audit(p2, client2, 'transcribe/dark/390'));

  const sheet = await composeSheet(shots);
  await b.close();

  const summary = audits.map((a) => ({
    label: a.label,
    vw: a.vw,
    docW: a.docW,
    docH: a.docH,
    docFits: a.docFits,
    overflowX: a.overflowX,
    clipped: a.clipped,
    faces: a.faces,
    facesLoaded: a.facesLoaded,
    failed: a.failed,
    gaps: a.gaps,
    rtlFonts: a.rtlFonts,
    rtlDir: a.rtlDir,
  }));
  console.log(JSON.stringify({ sheet, shots, audits: summary }, null, 2));
})();
