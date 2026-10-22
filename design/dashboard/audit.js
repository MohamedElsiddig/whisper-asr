const { chromium } = require('playwright-core');
const path = require('path');
const CHROME = '/usr/bin/chromium';
const ROOT = __dirname;

const audit = async (page, label) => page.evaluate((label) => {
  const vw = window.innerWidth;
  const out = { label, vw, docW: document.documentElement.scrollWidth, docH: document.documentElement.scrollHeight, overflowX: [], clipped: [], fonts: {} };
  out.fonts.arabic = document.fonts.check("16px 'Noto Sans Arabic'");
  out.fonts.inter = document.fonts.check("16px 'Inter'");
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    if (r.right > vw + 1 && r.width < vw * 1.2) {
      out.overflowX.push({ sel: el.className || el.tagName, right: Math.round(r.right), w: Math.round(r.width) });
    }
    const cs = getComputedStyle(el);
    if ((cs.overflow === 'hidden' || cs.overflowY === 'hidden') && el.scrollHeight > el.clientHeight + 2 && el.clientHeight > 0) {
      out.clipped.push({ sel: el.className || el.tagName, scrollH: el.scrollHeight, clientH: el.clientHeight });
    }
  }
  out.overflowX = out.overflowX.slice(0, 6);
  out.clipped = out.clipped.slice(0, 6);
  return out;
}, label);

(async () => {
  const b = await chromium.launch({ executablePath: CHROME });
  for (const f of ['dir-a.html', 'dir-b.html', 'dir-c.html']) {
    for (const [w, h, tag] of [[1440, 900, 'desktop'], [390, 844, 'phone']]) {
      const ctx = await b.newContext({ viewport: { width: w, height: h } });
      const p = await ctx.newPage();
      await p.goto('file://' + path.join(ROOT, 'mockups', f) + '?theme=dark', { waitUntil: 'load' });
      await p.waitForTimeout(900);
      const res = await audit(p, `${f} ${tag}`);
      console.log(JSON.stringify(res));
      await ctx.close();
    }
  }
  await b.close();
})();
