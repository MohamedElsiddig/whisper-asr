// Capture Direction AC (Console + Operations merge) + audit, then compose review sheets.
// Runs inside a Playwright container: nothing installed on the host.
//   docker run --rm -v <repo>:/w -v asr-node:/nm -w /w -e NODE_PATH=/nm/node_modules \
//     -e CHROME=/ms-playwright/chromium-1148/chrome-linux/chrome <img> node capture-ac.js
const { chromium } = require('playwright-core');
const fs = require('fs');
const path = require('path');

const CHROME = process.env.CHROME;
const ROOT = __dirname;
const SHOTS = path.join(ROOT, 'shots-2k');
const OUT = path.join(ROOT, 'review');
fs.mkdirSync(SHOTS, { recursive: true });
fs.mkdirSync(OUT, { recursive: true });

const API = 'http://192.168.1.50:9000';
const MOCK = 'file://' + path.join(ROOT, 'mockups', 'dir-ac.html');

const VIEWPORTS = [
  [2560, 1440, 'desktop', 1],
  [390, 844, 'phone', 1],
];

// --- audit: overflow, clipping, real font faces, RTL glyph resolution ---
async function audit(page, client, label) {
  await client.send('DOM.enable');
  await client.send('CSS.enable');
  const res = await page.evaluate(() => {
    const vw = window.innerWidth;
    const out = { vw, docW: document.documentElement.scrollWidth, docH: document.documentElement.scrollHeight, overflowX: [], clipped: [], faces: 0, facesLoaded: 0, rtl: null };
    out.faces = document.fonts.size;
    out.facesLoaded = [...document.fonts].filter((f) => f.status === 'loaded').length;
    for (const el of document.querySelectorAll('body *')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right > vw + 1 && r.width < vw * 1.2) out.overflowX.push({ sel: String(el.className || el.tagName).slice(0, 40), right: Math.round(r.right), w: Math.round(r.width) });
      const cs = getComputedStyle(el);
      if ((cs.overflow === 'hidden' || cs.overflowY === 'hidden') && el.scrollHeight > el.clientHeight + 2 && el.clientHeight > 0) {
        out.clipped.push({ sel: String(el.className || el.tagName).slice(0, 40), scrollH: el.scrollHeight, clientH: el.clientHeight });
      }
    }
    const t = document.querySelector('.transcript');
    if (t) {
      const cs = getComputedStyle(t);
      out.rtl = { dir: cs.direction, align: cs.textAlign, family: cs.fontFamily.split(',')[0] };
    }
    out.overflowX = out.overflowX.slice(0, 6);
    out.clipped = out.clipped.slice(0, 6);
    return out;
  });
  // real font family + glyph count (document.fonts.check lies)
  if (res.rtl) {
    const root = await client.send('DOM.getDocument', { depth: -1 });
    const q = await client.send('DOM.querySelector', { nodeId: root.root.nodeId, selector: '.transcript' });
    if (q.nodeId) {
      const pf = await client.send('CSS.getPlatformFontsForNode', { nodeId: q.nodeId });
      res.rtl.platformFonts = pf.fonts.map((f) => ({ family: f.familyName, glyphs: f.glyphCount, custom: f.isCustomFont }));
    }
  }
  res.label = label;
  return res;
}

(async () => {
  const launchOpts = { args: ['--force-color-profile=srgb', '--font-render-hinting=none'] };
  if (CHROME) launchOpts.executablePath = CHROME;
  const browser = await chromium.launch(launchOpts);
  const audits = [];

  // 1) TODAY — the only interface that exists: FastAPI /docs on the real service
  const cur = await browser.newContext({ viewport: { width: 2560, height: 1440 }, deviceScaleFactor: 1 });
  const cp = await cur.newPage();
  await cp.goto(API + '/docs', { waitUntil: 'load', timeout: 30000 });
  await cp.waitForTimeout(2500);
  await cp.screenshot({ path: path.join(SHOTS, 'today-docs.png') });
  await cur.close();

  // 2) NEW — combined direction
  for (const [w, h, tag, dpr] of VIEWPORTS) {
    for (const theme of ['light', 'dark']) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: dpr });
      const page = await ctx.newPage();
      const failed = [];
      page.on('requestfailed', (r) => failed.push(r.url().split('/').pop()));
      const client = await ctx.newCDPSession(page);
      await page.goto(MOCK + (theme === 'dark' ? '?theme=dark' : ''), { waitUntil: 'load' });
      await page.waitForTimeout(1200);
      const a = await audit(page, client, `dir-ac ${tag} ${theme}`);
      a.failedRequests = failed;
      audits.push(a);
      const file = path.join(SHOTS, `dac-${tag}-${theme}.png`);
      await page.screenshot({ path: file, fullPage: tag === 'phone' });
      if (tag === 'phone') {
        const px = fs.readFileSync(file);
        // PNG IHDR width, bytes 16-19
        const pngW = px.readUInt32BE(16);
        a.phoneImageWidth = pngW;
        a.phoneWiderThanViewport = pngW > w + 1;
      }
      await ctx.close();
    }
  }
  await browser.close();

  console.log('AUDIT');
  for (const a of audits) console.log(JSON.stringify(a));

  // 3) compose review sheet
  const b64 = (p) => fs.readFileSync(path.join(SHOTS, p)).toString('base64');
  const panel = (label, data, width, color = '#8b949e') => `
    <div>
      <div style="font-size:11.5px;letter-spacing:.6px;text-transform:uppercase;font-weight:650;color:${color};margin-bottom:8px">${label}</div>
      <img style="width:${width}px;max-width:100%;display:block;border-radius:10px;border:1px solid #232a38" src="data:image/png;base64,${data}">
    </div>`;

  const sheet = `
  <body style="margin:0;background:#0d1117;color:#e6edf3;font:400 15px/1.45 Inter,system-ui,sans-serif;padding:26px 26px 34px">
    <div style="display:flex;align-items:baseline;gap:12px;margin-bottom:4px">
      <div style="font-size:23px;font-weight:650;letter-spacing:-.3px">Direction AC — Console + Operations</div>
      <div style="font-size:13px;color:#8b949e">whisper-asr · gpu-laptop · 2560×1440 (2K) desktop, 390×844 phone</div>
    </div>
    <div style="font-size:13px;color:#8b949e;margin-bottom:18px">
      A's shell and upload-first flow, with C's KPI strip, speed chart and request log folded in — not two pages stacked.
      Left panel is TODAY, captured live from ${API}/docs — the only interface that exists right now.
      Real values: model large-v3-turbo, cuda/float16, 2.2/8.0 GB VRAM, 37 °C, and the two genuine runs clip20.ogg and conversation.m4a.
      Rows tagged <span style="border:1px dashed #3b4658;border-radius:4px;padding:0 4px;font-size:10px">SAMPLE</span> and the speed chart are invented filler.
    </div>
    <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;align-items:start">
      ${panel('TODAY — real /docs (no dashboard)', b64('today-docs.png'), 795)}
      ${panel('NEW — desktop · light', b64('dac-desktop-light.png'), 1105, '#7aa7ff')}
      ${panel('NEW — desktop · dark', b64('dac-desktop-dark.png'), 1105, '#7aa7ff')}
    </div>
    <div style="display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin-top:18px;align-items:start">
      ${panel('phone · light · 390 px', b64('dac-phone-light.png'), 560, '#7aa7ff')}
      ${panel('phone · dark · 390 px', b64('dac-phone-dark.png'), 560, '#7aa7ff')}
      <div style="grid-column:span 2;background:#12161f;border:1px solid #232a38;border-radius:12px;padding:16px 18px;font-size:13.5px;color:#c3ccd9">
        <div style="font-size:11px;letter-spacing:.6px;text-transform:uppercase;color:#6f7d92;font-weight:600;margin-bottom:8px">What changed from A and from C</div>
        <p style="margin:0 0 8px"><b style="color:#e6edf3">Kept from A:</b> left rail, upload card on top, transcript and stats under it, done/copy/.txt/.srt/.vtt actions, endpoint box.</p>
        <p style="margin:0 0 8px"><b style="color:#e6edf3">Brought in from C:</b> the four KPI tiles become a strip above the work area, the speed chart and the request log replace A's single "System" card and 5-row Recent table.</p>
        <p style="margin:0 0 8px"><b style="color:#e6edf3">Dropped:</b> C's separate Runtime card — its container/device/queue/uptime values now sit in one thin runtime line so nothing scrolls at 2560×1440.</p>
        <p style="margin:0;color:#8b949e">Cost: the chart needs a metrics history the API does not record yet — one new endpoint returning recent jobs and a speed series.</p>
      </div>
    </div>
  </body>`;

  const b2 = await chromium.launch(CHROME ? { executablePath: CHROME } : {});
  const ctx = await b2.newContext({ viewport: { width: 2560, height: 1200 }, deviceScaleFactor: 1 });
  const p = await ctx.newPage();
  await p.setContent(sheet, { waitUntil: 'load' });
  await p.waitForTimeout(700);
  const png = path.join(OUT, 'direction-ac-2k.png');
  const jpg = path.join(OUT, 'web', 'direction-ac-2k-sm.jpg');
  fs.mkdirSync(path.dirname(jpg), { recursive: true });
  await p.screenshot({ path: png, fullPage: true });
  const dims = await p.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
  await ctx.close();

  // second pass at reduced width for a light jpeg the chat/Nextcloud can carry
  const ctx2 = await b2.newContext({ viewport: { width: 1500, height: 900 }, deviceScaleFactor: 1 });
  const p2 = await ctx2.newPage();
  await p2.setContent(sheet, { waitUntil: 'load' });
  await p2.evaluate(() => { document.body.style.zoom = (1500 / 2560).toFixed(4); });
  await p2.waitForTimeout(500);
  await p2.screenshot({ path: jpg, type: 'jpeg', quality: 84, fullPage: true });
  await ctx2.close();
  await b2.close();

  console.log(`SHEET ${png} ${dims.join('x')} ${(fs.statSync(png).size / 1024 / 1024).toFixed(2)} MB`);
  console.log(`SHEET ${jpg} ${(fs.statSync(jpg).size / 1024).toFixed(0)} KB`);

  const bad = audits.filter((a) => a.overflowX.length || a.clipped.length || a.phoneWiderThanViewport);
  console.log(bad.length ? 'AUDIT-FAIL ' + JSON.stringify(bad) : 'AUDIT-CLEAN');
})();
