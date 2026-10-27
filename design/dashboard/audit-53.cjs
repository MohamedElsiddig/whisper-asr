// WCAG AA audit of the #53 mockup: every visible text element, its effective background, and the ratio.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const URL = "file:///work/mockups/53-stats-only.html";

const auditFn = () => {
  const lin = (c) => {
    c /= 255;
    return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const parse = (s) => {
    const m = s.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(",").map((x) => parseFloat(x));
    return { rgb: p.slice(0, 3), a: p.length > 3 ? p[3] : 1 };
  };
  const bgOf = (el) => {
    let e = el;
    while (e) {
      const c = parse(getComputedStyle(e).backgroundColor);
      if (c && c.a > 0.9) return c.rgb;
      e = e.parentElement;
    }
    return [255, 255, 255];
  };
  const ratio = (a, b) => {
    const [la, lb] = [lum(a), lum(b)].sort((x, y) => y - x);
    return (la + 0.05) / (lb + 0.05);
  };
  const out = [];
  for (const el of document.querySelectorAll("body *")) {
    const hasText = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    if (!hasText) continue;
    const cs = getComputedStyle(el);
    if (el.offsetParent === null && cs.position !== "fixed") continue;   // not rendered (display:none ancestor)
    const fg = parse(cs.color).rgb;
    const bg = bgOf(el);
    const size = parseFloat(cs.fontSize);
    const weight = parseInt(cs.fontWeight, 10) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    const need = large ? 3 : 4.5;
    const r = ratio(fg, bg);
    if (r < need) out.push({ text: el.textContent.trim().slice(0, 40), cls: (el.className || el.tagName).toString().slice(0, 28), size, weight, r: +r.toFixed(2), need });
  }
  return out;
};

(async () => {
  const b = await chromium.launch();
  let bad = 0;
  for (const theme of ["light", "dark"]) {
    for (const state of ["idle", "gate", "rejected", "unreachable", "empty", "live", "paused"]) {
      const p = await b.newPage({ viewport: { width: 1280, height: 800 } });
      await p.goto(`${URL}?theme=${theme}&state=${state}`, { waitUntil: "load" });
      await p.waitForTimeout(200);
      const fails = await p.evaluate(auditFn);
      if (fails.length) {
        bad += fails.length;
        console.log(theme, state, JSON.stringify(fails));
      }
      await p.close();
    }
  }
  console.log(bad === 0 ? "AA: no text under its threshold in any state, light or dark" : `AA: ${bad} findings`);
  await b.close();
})();
