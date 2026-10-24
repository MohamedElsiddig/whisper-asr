// Responsive layout check: System → Workers & models → Worker → Models rows (mock UI, no backend).
//
// jsdom cannot measure layout, so this runs the real Chromium in the repo's tools image against the
// mock dev server. It asserts, at every CSS width, that nothing in a `.mrow` is clipped or pushes the
// page sideways: the `installed` pill, the `Live` / `Final` tags, the action buttons and the VRAM note
// must all stay inside the model card's content box. It also asserts the status each row must render
// (see STATES below), so a fixture that stops drawing the pill/tags/actions fails instead of passing
// every layout check on an empty `.mst`.
//
// Run everything in Docker (never host Node):
//
//   # 1) mock dev server on a spare port (not 5174 / 8010 / 9000). --user keeps vite from writing
//   #    root-owned files into the repo; --configLoader runner skips the node_modules/.vite-temp
//   #    write, which EACCESes when node_modules came from an earlier root docker run.
//   docker run -d --rm --name qa-models-preview --network host --user "$(id -u):$(id -g)" \
//     -v "$PWD/web:/w" -w /w -e VITE_MOCK=1 node:22.23.4-slim \
//     ./node_modules/.bin/vite --port 5188 --strictPort --configLoader runner
//
//   # 2) this check. The tools image already ships Playwright at /tools/node_modules (see
//   #    design/whisper-ui/tools/Dockerfile) — do not mount a host node_modules over it: an empty
//   #    host dir shadows the image's own and `require("playwright")` fails.
//   docker run --rm --network host \
//     -v "$PWD/web:/w" -v /tmp/opencode:/shots -w /w -e OUT=/shots \
//     -e PLAYWRIGHT=/tools/node_modules/playwright whisper-asr-tools node e2e-models.cjs
//
//   # 3) docker rm -f qa-models-preview
//
// node e2e-models.cjs [baseUrl]   — BASE defaults to http://127.0.0.1:5188, OUT to /tmp/opencode.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const path = require("path");
const BASE = process.argv[2] || "http://127.0.0.1:5188";
const OUT = process.env.OUT || "/tmp/opencode";
const WIDTHS = [2560, 1920, 1901, 1706, 1440, 1280, 960, 853, 701];
const HEIGHT = 1200;

// Both rows installed → the `installed` pill plus the Live / Final tags (the reported clipping).
// Large-v3 missing → the Download action button sits in the same status column.
// `status` is what each row's `.mst` must render: a string matches a child's exact text, `{ cls }`
// matches a class-name substring. Turbo is both the final and the live model in the mock, so its row
// always carries the pill and both tags; Large-v3 changes with the state. If the fixture stops
// rendering these, the layout assertions below would pass on empty `.mst` children — these fail loud.
const TURBO_STATUS = ["installed", "Final transcripts", "Live"];
const STATES = [
  { name: "", reset: "scenario=done&loaded=0&lv3=installed", status: [TURBO_STATUS, ["installed"]] },
  { name: "-action", reset: "scenario=done&loaded=0", status: [TURBO_STATUS, ["Download"]] },
  { name: "-download", reset: "scenario=done&loaded=0&dl=running&freeze=1", status: [TURBO_STATUS, [{ cls: "mdt" }, { cls: "pbar" }, "Cancel"]] },
];

function measure() {
  const models = document.querySelector(".models");
  const card = models && models.closest(".card");
  if (!models || !card) return { error: "models card not found" };
  const cardRect = card.getBoundingClientRect();
  const cs = getComputedStyle(card);
  const contentLeft = cardRect.left + parseFloat(cs.borderLeftWidth) + parseFloat(cs.paddingLeft);
  const contentRight = cardRect.right - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingRight);
  const mcs = getComputedStyle(models);
  const boxLeft = models.getBoundingClientRect().left + parseFloat(mcs.paddingLeft);
  const boxRight = models.getBoundingClientRect().right - parseFloat(mcs.paddingRight);
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return { left: Math.round(r.left * 10) / 10, right: Math.round(r.right * 10) / 10 };
  };
  const rows = [...document.querySelectorAll(".mrow")].map((row, i) => {
    const r = row.getBoundingClientRect();
    const mst = row.querySelector(".mst");
    const own = (el) => ({
      label: (el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 28) || el.tagName.toLowerCase(),
      cls: el.className,
      ...box(el),
    });
    const kids = (mst ? [...mst.children] : []).map(own);
    // Every descendant of the status cell, nested ones included (the downloading row wraps its
    // percentage, bar and Cancel in one `.mdl`). Used to prove the fixture, not for layout.
    const status = mst ? [...mst.querySelectorAll("*")].map(own) : [];
    const all = [...row.children].map((el) => ({
      label: el.className || el.tagName.toLowerCase(),
      ...box(el),
    }));
    return {
      index: i,
      ...box(row),
      rowOverflow: row.scrollWidth - row.clientWidth,
      mstOverflow: mst ? mst.scrollWidth - mst.clientWidth : 0,
      kids,
      status,
      all,
    };
  });
  return {
    viewport: innerWidth,
    docScrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
    card: { ...box(card), contentLeft, contentRight },
    models: { ...box(models), scrollOver: models.scrollWidth - models.clientWidth, boxLeft, boxRight },
    list: (() => { const l = document.querySelector(".mlist"); return l ? { scrollOver: l.scrollWidth - l.clientWidth } : null; })(),
    rows,
  };
}

(async () => {
  const browser = await chromium.launch();
  const failures = [];
  const lines = [];
  const fail = (msg) => failures.push(msg);

  for (const st of STATES) {
    for (const width of WIDTHS) {
      const ctx = await browser.newContext({ viewport: { width, height: HEIGHT }, deviceScaleFactor: 1 });
      const page = await ctx.newPage();
      page.setDefaultTimeout(10000);
      const errs = [];
      page.on("pageerror", (e) => errs.push(String(e)));
      await page.request.get(`${BASE}/__mock/reset?${st.reset}`);
      await page.goto(`${BASE}/#/system?tab=workers`, { waitUntil: "load" });
      await page.waitForSelector(".mrow .mst", { timeout: 10000 });
      await page.waitForTimeout(700);
      const m = await page.evaluate(measure);
      const tag = `${width}${st.name}`;
      if (m.error) { fail(`${tag}: ${m.error}`); await ctx.close(); continue; }

      const tol = 1;
      if (m.docScrollWidth > m.viewport + tol) fail(`${tag}: page scrollWidth ${m.docScrollWidth} > viewport ${m.viewport}`);
      if (m.models.scrollOver > 0) fail(`${tag}: .models scrolls ${m.models.scrollOver}px`);
      if (m.list && m.list.scrollOver > 0) fail(`${tag}: .mlist scrolls ${m.list.scrollOver}px`);

      // Fixture guard: prove the rows really rendered the status the layout checks measure.
      if (m.rows.length !== st.status.length) fail(`${tag}: expected ${st.status.length} model rows, got ${m.rows.length}`);
      st.status.forEach((want, i) => {
        const row = m.rows[i];
        if (!row) return;
        const got = row.status.map((k) => `${k.label}[${k.cls}]`);
        for (const token of want) {
          const ok = typeof token === "string"
            ? row.status.some((k) => k.label === token)
            : row.status.some((k) => String(k.cls).includes(token.cls));
          if (!ok) fail(`${tag}: row ${i} status missing ${typeof token === "string" ? JSON.stringify(token) : `.${token.cls}`} — got ${got.join(", ") || "nothing"}`);
        }
      });

      for (const row of m.rows) {
        if (row.rowOverflow > 0) fail(`${tag}: row ${row.index} overflows ${row.rowOverflow}px`);
        if (row.right > m.models.boxRight + tol) fail(`${tag}: row ${row.index} right ${row.right} > card content right ${m.models.boxRight.toFixed(1)}`);
        if (row.left < m.models.boxLeft - tol) fail(`${tag}: row ${row.index} left ${row.left} < card content left ${m.models.boxLeft.toFixed(1)}`);
        for (const el of row.all) {
          if (el.right > m.models.boxRight + tol) fail(`${tag}: row ${row.index} "${el.label}" right ${el.right} > card content right ${m.models.boxRight.toFixed(1)}`);
        }
        for (const el of row.kids) {
          if (el.right > m.models.boxRight + tol) fail(`${tag}: row ${row.index} status "${el.label}" right ${el.right} > card content right ${m.models.boxRight.toFixed(1)}`);
          if (el.right > m.viewport + tol) fail(`${tag}: row ${row.index} status "${el.label}" right ${el.right} > viewport ${m.viewport}`);
          if (el.left < m.models.boxLeft - tol) fail(`${tag}: row ${row.index} status "${el.label}" left ${el.left} < card content left ${m.models.boxLeft.toFixed(1)}`);
          // A clipped flex child can still report a right edge inside the card; its own text must not scroll.
        }
        if (row.mstOverflow > 0) fail(`${tag}: row ${row.index} .mst scrolls ${row.mstOverflow}px`);
      }

      const worst = m.rows.reduce((a, r) => (r.right > a.right ? r : a), m.rows[0]);
      const worstKid = Math.max(...m.rows.flatMap((r) => r.kids.map((k) => k.right)), 0);
      lines.push(
        `${tag.padEnd(12)} card=${Math.round(m.card.right - m.card.left)}px content→${m.models.boxRight.toFixed(1)}` +
        ` widestRow.right=${worst.right.toFixed(1)} (+${(worst.right - m.models.boxRight).toFixed(1)})` +
        ` widestStatus.right=${worstKid.toFixed(1)} (+${(worstKid - m.models.boxRight).toFixed(1)})` +
        ` modelsScroll=${m.models.scrollOver} rowScroll=${Math.max(0, ...m.rows.map((r) => r.rowOverflow))}` +
        ` doc=${m.docScrollWidth}/${m.viewport}` +
        (errs.length ? ` ERR ${errs.join(";")}` : ""),
      );

      await page.screenshot({ path: path.join(OUT, `models-${width}${st.name}.png`), fullPage: true });
      await page.locator(".card", { has: page.locator(".models") }).screenshot({ path: path.join(OUT, `models-${width}${st.name}-card.png`) });
    }
  }

  await browser.close();
  process.stdout.write(lines.join("\n") + "\n\n");
  if (failures.length) {
    process.stdout.write(`FAIL (${failures.length})\n` + failures.map((f) => "  - " + f).join("\n") + "\n");
    process.exitCode = 1;
  } else {
    process.stdout.write(`PASS: no clipping or horizontal overflow at ${WIDTHS.join(", ")} px (${STATES.length} row states, status fixtures verified)\n`);
  }
})();
