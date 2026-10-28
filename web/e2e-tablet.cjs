// Tablet / responsive layout check for the console (mock UI, no backend).
//
// jsdom cannot measure layout, so this runs the real Chromium in the repo's tools image against the mock
// dev server and measures, at every size below and in both themes:
//   · the document and `.main` never scroll sideways (scrollWidth === clientWidth);
//   · every System section tab shows its whole label and sits inside the strip (no truncated "ers & models");
//   · the open System panel's cards never overlap each other and never clip their own content;
//   · the System grid is one column where it must be (iPad widths) and the tab strip is inside the viewport;
//   · with a card's popover open and the page scrolled to the bottom, the sticky section tabs are still on top
//     (`elementFromPoint` inside the bar returns `.stbar`, review C1).
//
//   # 1) mock dev server on a spare port (not 5174 / 8010 / 9000)
//   docker run -d --rm --name qa-tablet-preview --network host -v "$PWD/web:/w" -w /w \
//     -e VITE_MOCK=1 node:22.23.4-slim \
//     ./node_modules/.bin/vite --port 5188 --strictPort --configLoader runner
//
//   # 2) this check (the tools image ships Playwright at /tools/node_modules)
//   docker run --rm --network host -v "$PWD/web:/w" -v /tmp/opencode:/shots -w /w \
//     -e OUT=/shots -e PLAYWRIGHT=/tools/node_modules/playwright whisper-asr-tools node e2e-tablet.cjs
//
//   # 3) docker rm -f qa-tablet-preview
//
// node e2e-tablet.cjs [baseUrl] — BASE defaults to http://127.0.0.1:5188, OUT to /tmp/opencode.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const LIVEDATA = require("./e2e-tablet-fixture.cjs");

const BASE = process.argv[2] || process.env.APP_URL || "http://127.0.0.1:5188";
const OUT = process.env.OUT || "/tmp/opencode";
const JOB = "01JMOCK00MVRN465R0009";

/** Every size the owner reads the console at, plus the two phone/desktop ends of the scale. */
const SIZES = [
  { w: 390, h: 844, name: "phone" },
  { w: 768, h: 1024, name: "ipad-portrait" },
  { w: 820, h: 1180, name: "ipad-air" },
  { w: 1024, h: 768, name: "ipad-landscape" },
  { w: 1180, h: 820, name: "ipad-pro-landscape" },
  { w: 1194, h: 834, name: "ipad-pro-11-landscape" },
  { w: 1280, h: 800, name: "small-desktop" },
  { w: 1440, h: 900, name: "desktop" },
  { w: 2560, h: 1440, name: "wide" },
];

const PAGES = [
  ["system-machine", "#/system?tab=machine"],
  ["system-workers", "#/system?tab=workers"],
  ["system-docs", "#/system?tab=docs"],
  ["system-storage", "#/system?tab=storage"],
  ["system-dictionary", "#/system?tab=dictionary"],
  ["system-text", "#/system?tab=text"],
  ["transcribe", "#/"],
  ["history", "#/history"],
  ["job", `#/job/${JOB}`],
  ["job-compare", `#/job/${JOB}?tab=compare`],
  ["job-cleanup", `#/job/${JOB}?tab=cleanup`],
];

function measure() {
  const de = document.documentElement;
  const main = document.querySelector(".main");
  const out = {
    doc: { sw: de.scrollWidth, cw: de.clientWidth },
    main: main ? { sw: main.scrollWidth, cw: main.clientWidth, sl: Math.round(main.scrollLeft) } : null,
    tabs: null,
    panels: null,
    sideways: [],
  };

  // A structural box whose content no longer fits: cards, card headers and the row layouts inside them.
  // Leaf text with `text-overflow: ellipsis` is deliberate truncation (a file name, a KPI caption), not a
  // layout break, so only these containers are measured.
  for (const el of document.querySelectorAll(".card, .ch, .prow, .pcustom, .pedit, .kv, .stpanel")) {
    if (el.scrollWidth <= el.clientWidth + 2 || el.clientWidth <= 0) continue;
    const cls = typeof el.className === "string" ? el.className : "";
    out.sideways.push({ tag: el.tagName.toLowerCase(), cls: cls.slice(0, 44), sw: el.scrollWidth, cw: el.clientWidth });
  }

  const strip = document.querySelector(".sttabs");
  if (strip) {
    const box = strip.getBoundingClientRect();
    out.tabs = {
      // The transcript hub's strip is a horizontal scroller by design (change 52c) and scrolls the open tab
      // into view itself; the System strip must fit instead. Only the latter is asserted.
      scroller: !!strip.closest(".jtabs"),
      sw: strip.scrollWidth,
      cw: strip.clientWidth,
      rows: new Set([...strip.querySelectorAll('[role="tab"]')].map((t) => Math.round(t.getBoundingClientRect().top))).size,
      items: [...strip.querySelectorAll('[role="tab"]')].map((t) => {
        const r = t.getBoundingClientRect();
        return {
          text: t.textContent.trim(),
          w: Math.round(r.width),
          truncated: t.scrollWidth > t.clientWidth + 1,
          outside: r.left < box.left - 1 || r.right > box.right + 1,
          right: Math.round(r.right),
        };
      }),
    };
  }

  const panel = document.querySelector(".stpanel:not([hidden])");
  if (panel) {
    const cards = [...panel.children].filter((c) => c.getBoundingClientRect().height > 0);
    out.panels = {
      cols: getComputedStyle(panel).gridTemplateColumns.split(" ").length,
      cards: cards.map((c) => {
        const r = c.getBoundingClientRect();
        return {
          cls: (typeof c.className === "string" ? c.className : "").slice(0, 30),
          sw: c.scrollWidth,
          cw: c.clientWidth,
          right: Math.round(r.right),
          viewRight: window.innerWidth,
        };
      }),
      overlaps: [],
    };
    for (let i = 0; i < cards.length; i++) {
      for (let j = i + 1; j < cards.length; j++) {
        const a = cards[i].getBoundingClientRect();
        const b = cards[j].getBoundingClientRect();
        const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (ox > 1 && oy > 1) out.panels.overlaps.push({ a: cards[i].className, b: cards[j].className, ox: Math.round(ox), oy: Math.round(oy) });
      }
    }
  }
  return out;
}

/**
 * Review C1: a card that holds an open popover is raised above its siblings (z-index 2) and must stay **below**
 * the sticky tab bar (z-index 3). Opens the Prompts card's `Versions` menu, scrolls the page to the bottom and
 * asks what is painted at a point inside the bar. Phones are skipped: there the bar is static, not sticky.
 */
async function raisedCardUnderBar(page, w) {
  // Only the tablet band: above 1180 the page box is viewport-sized and the bar scrolls away with it, so a card
  // can never be painted over it; on a phone the bar is static. Returns null where the check does not apply.
  if (w <= 700 || w > 1180) return null;
  await page.goto(`${BASE}/#/system?tab=docs`, { waitUntil: "networkidle" });
  await page.waitForTimeout(450);
  /*
   * Review C1: a card raised for an open popover (`:has(.menu)` → z-index 2) has to stay **under** the sticky
   * tab bar (z-index 3). The mock has no /api/vocabulary, so the Dictionary card's real Export menu never
   * enables; this probe marks the providers card — the card that genuinely scrolls under the bar — with the
   * same `.menu` class the CSS keys on. What is measured is the paint order of a raised card against the bar,
   * not the menu's own logic (the Prompts card's real `Versions` menu is opened first to prove the rule keys on
   * a real menu too).
   */
  await page.getByRole("button", { name: /^Versions/ }).first().click();
  await page.waitForTimeout(200);
  const realMenu = await page.evaluate(() => !!document.querySelector('[role="menu"][aria-label="Saved versions"]'));
  await page.keyboard.press("Escape");
  const probe = await page.evaluate(() => {
    const card = document.querySelector(".stpanel:not([hidden]) > section");
    if (!card) return { error: "no System card" };
    const m = document.createElement("div");
    m.className = "menu";
    m.setAttribute("role", "menu");
    m.setAttribute("aria-label", "paint probe");
    card.appendChild(m);
    const main = document.querySelector(".main");
    main.scrollTop = 400;
    return { raised: getComputedStyle(card).zIndex, scrolled: main.scrollTop };
  });
  await page.waitForTimeout(250);
  const hit = await page.evaluate(() => {
    const bar = document.querySelector(".stbar");
    if (!bar) return { error: "no .stbar" };
    const r = bar.getBoundingClientRect();
    const el = document.elementFromPoint(Math.round(r.left + 40), Math.round(r.top + r.height / 2));
    const card = document.querySelector(".stpanel:not([hidden]) > section");
    const cardTop = card ? Math.round(card.getBoundingClientRect().top) : null;
    document.querySelector('[aria-label="paint probe"]')?.remove();
    return {
      stuck: Math.round(r.top) === 0,
      inBar: !!el && !!el.closest(".stbar"),
      hitClass: el ? (typeof el.className === "string" ? el.className : el.tagName) : null,
      cardUnderBar: cardTop != null && cardTop < 0,
    };
  });
  const bad = [];
  if (!realMenu) bad.push("the Prompts Versions menu did not open");
  if (probe.raised !== "2") bad.push(`a raised card is z-index ${probe.raised}, expected 2 (below the bar's 3)`);
  if (hit.cardUnderBar !== true) bad.push("the card is not under the bar (check scrolled wrong)");
  if (!hit.stuck) bad.push("the tab strip is not stuck to the top after scrolling");
  if (!hit.inBar) bad.push(`a card is painted over the tab strip (hit: ${hit.hitClass})`);
  return bad;
}

/** One line per failure; an empty array means the size/theme/page passed. */
function verdict(m, pageName, w) {
  const bad = [];
  if (m.doc.sw !== m.doc.cw) bad.push(`page scrolls sideways: ${m.doc.sw} > ${m.doc.cw}`);
  if (m.main && m.main.sw > m.main.cw + 2) bad.push(`.main scrolls sideways: ${m.main.sw} > ${m.main.cw}`);
  if (m.main && m.main.sl > 0) bad.push(`.main is scrolled horizontally (${m.main.sl}px)`);
  if (m.tabs) {
    if (!m.tabs.scroller && m.tabs.sw > m.tabs.cw + 2) bad.push(`tab strip scrolls sideways: ${m.tabs.sw} > ${m.tabs.cw}`);
    for (const t of m.tabs.items) {
      if (t.truncated) bad.push(`tab "${t.text}" is truncated`);
      if (!m.tabs.scroller && t.outside) bad.push(`tab "${t.text}" is outside the strip (right ${t.right})`);
      if (w > 700 && w <= 1180 && t.w < 60) bad.push(`tab "${t.text}" collapsed to ${t.w}px`);
    }
  }
  for (const o of m.panels?.overlaps ?? []) bad.push(`cards overlap: ${o.a} / ${o.b} (${o.ox}×${o.oy})`);
  for (const c of m.panels?.cards ?? []) {
    if (c.sw > c.cw + 2) bad.push(`card ${c.cls} clips its content: ${c.sw} > ${c.cw}`);
    if (c.right > c.viewRight + 1) bad.push(`card ${c.cls} runs past the viewport (${c.right} > ${c.viewRight})`);
  }
  // The System grid is one column on every tablet size; the two-column pairing is a wide-desktop layout.
  if (pageName.startsWith("system-") && w <= 1280 && m.panels && m.panels.cols !== 1) {
    bad.push(`System grid has ${m.panels.cols} columns at ${w}px`);
  }
  for (const s of m.sideways) bad.push(`${s.tag}.${s.cls} clips ${s.sw} > ${s.cw}`);
  return bad;
}

(async () => {
  const browser = await chromium.launch();
  const failures = [];
  let checks = 0;
  for (const theme of ["light", "dark"]) {
    for (const { w, h, name } of SIZES) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
      const page = await ctx.newPage();
      await page.addInitScript((t) => localStorage.setItem("theme", t), theme);
      // The Built-in block as the live worker publishes it: the model is NOT on the card (the owner's iPad case).
      await page.route("**/api/textmodel", (r) => r.fulfill({ json: LIVEDATA }));
      for (const [pageName, hash] of PAGES) {
        await page.goto(`${BASE}/${hash}`, { waitUntil: "networkidle" });
        await page.waitForTimeout(pageName === "history" || pageName.startsWith("job") ? 700 : 450);
        const m = await page.evaluate(measure);
        const bad = verdict(m, pageName, w);
        checks++;
        if (bad.length) failures.push({ theme, size: `${w}x${h} ${name}`, page: pageName, bad });
        const file = `${OUT}/tablet/${theme}/${w}-${pageName}.png`;
        await page.screenshot({ path: file });
        console.log(`${bad.length ? "FAIL" : "ok  "} ${theme} ${w}x${h} ${pageName}${bad.length ? " — " + bad.join("; ") : ""}`);
      }
      const pop = await raisedCardUnderBar(page, w);
      if (pop) {
        checks++;
        if (pop.length) failures.push({ theme, size: `${w}x${h} ${name}`, page: "raised-card-under-bar", bad: pop });
        await page.screenshot({ path: `${OUT}/tablet/${theme}/${w}-popover.png` });
        console.log(`${pop.length ? "FAIL" : "ok  "} ${theme} ${w}x${h} raised-card-under-bar${pop.length ? " — " + pop.join("; ") : ""}`);
      }
      await ctx.close();
    }
  }
  await browser.close();
  console.log(`\n${checks} checks, ${failures.length} failed`);
  if (failures.length) {
    console.log(JSON.stringify(failures, null, 1));
    process.exitCode = 1;
  }
})();
