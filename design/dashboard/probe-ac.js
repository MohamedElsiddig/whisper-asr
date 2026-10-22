// Geometry probe: rects, sibling overlap, log row visibility, vertical fit.
const { chromium } = require('playwright-core');
const path = require('path');
const CHROME = process.env.CHROME;
const MOCK = 'file://' + path.join(__dirname, 'mockups', 'dir-ac.html');

const probe = async (page) => page.evaluate(() => {
  const r = (sel) => { const e = document.querySelector(sel); if (!e) return null; const b = e.getBoundingClientRect(); return { x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.width), h: Math.round(b.height), bottom: Math.round(b.bottom), right: Math.round(b.right) }; };
  const out = {
    vh: window.innerHeight,
    topbar: r('.topbar'), tiles: r('.tiles'), runtimebar: r('.runtimebar'),
    uploadCard: r('.col > .card'), resultCard: r('.result'),
    chartCard: r('.col:last-child > .card'), logCard: r('.log'),
    logWrap: r('.log .wrap'), tbox: r('.tbox'), footer: r('.result-ft'),
    tilesCount: document.querySelectorAll('.tile').length,
  };
  // sibling overlap inside .col:nth-child(2) cards
  const cards = [...document.querySelectorAll('.col:last-child > .card')].map((e) => e.getBoundingClientRect());
  out.rightColOverlap = cards.length === 2 ? Math.round(cards[0].bottom - cards[1].top) : null;
  const left = [...document.querySelectorAll('.col:first-child > *')].map((e) => e.getBoundingClientRect());
  out.leftColOverlap = left.length === 2 ? Math.round(left[0].bottom - left[1].top) : null;
  // how many log rows are fully inside the visible wrap
  const wrap = document.querySelector('.log .wrap').getBoundingClientRect();
  out.logRows = [...document.querySelectorAll('.log tbody tr')].filter((tr) => {
    const b = tr.getBoundingClientRect();
    return b.top >= wrap.top - 1 && b.bottom <= wrap.bottom + 1;
  }).length;
  out.logRowsTotal = document.querySelectorAll('.log tbody tr').length;
  // content sanity: KPI + transcript text present
  out.tiles = [...document.querySelectorAll('.tile .big')].map((e) => e.textContent.trim());
  out.transcriptChars = document.querySelector('.transcript').textContent.trim().length;
  out.docBottomFitsViewport = document.documentElement.scrollHeight <= window.innerHeight + 1;
  return out;
});

(async () => {
  const opts = { args: ['--force-color-profile=srgb'] };
  if (CHROME) opts.executablePath = CHROME;
  const b = await chromium.launch(opts);
  for (const [w, h, tag] of [[1440, 900, 'desktop'], [390, 844, 'phone']]) {
    for (const theme of ['light', 'dark']) {
      const ctx = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
      const p = await ctx.newPage();
      await p.goto(MOCK + (theme === 'dark' ? '?theme=dark' : ''), { waitUntil: 'load' });
      await p.waitForTimeout(900);
      console.log(tag + ' ' + theme + ' ' + JSON.stringify(await probe(p)));
      await ctx.close();
    }
  }
  await b.close();
})();
