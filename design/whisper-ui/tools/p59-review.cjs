/**
 * #59 Single-key dictation shortcut (Mac Whisper Dictate) — review captures. Design only: no app is launched.
 *   tools/run.sh p59-review.cjs
 * CURRENT = the real built Settings render (review-out/p58-built, `--render-p58`, 840 pt wide, 2×):
 *   default 840×620 is the 840×720 render with the empty rows 580–680 pt removed (the page is top-aligned and the
 *   sidebar's version label is pinned to the bottom, so this equals a 620 pt window); minimum 840×480 is the min render.
 * NEW = mockups/p59-single-key.html (?scene=…&theme=…&h=…). Every scene is checked for horizontal overflow.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p59-single-key");
const RAW = path.join(OUT, "raw");
fs.mkdirSync(RAW, { recursive: true });
const SHEET = "file://" + path.join(ROOT, "mockups/p59-single-key.html");
const B = (f) => fs.readFileSync(f).toString("base64");
const BUILT = (n, t) => path.join(ROOT, "review-out/p58-built", `${n}-${t}.png`);
const MENU55 = (t) => path.join(ROOT, "review-out/p55-built", `55a-menu-${t}.png`);
const problems = [];
const boxes = {};

async function shoot(b, theme, scene, h, scroll) {
  const ctx = await b.newContext({ viewport: { width: scene === "menus" ? 1100 : 840, height: scene === "menus" ? 900 : h }, deviceScaleFactor: 2, colorScheme: theme });
  const p = await ctx.newPage();
  await p.goto(`${SHEET}?scene=${scene}&theme=${theme}&h=${h}${scroll ? "&scroll=grp" : ""}`, { waitUntil: "load" });
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(250);
  const name = `${scene}-${h}${scroll ? "s" : ""}-${theme}.png`;
  if (scene === "menus") {
    await p.locator("#menus").screenshot({ path: path.join(RAW, name) });
  } else {
    // Overflow check: nothing may stick out of the window's right edge or be cut inside its box.
    const bad = await p.evaluate(() => {
      const win = document.querySelector(".win").getBoundingClientRect();
      const out = [];
      for (const el of document.querySelectorAll(".win *")) {
        if (el.closest("svg") || el.closest(".menu")) continue;
        const r = el.getBoundingClientRect();
        if (r.width === 0) continue;
        if (r.right > win.right + 0.5) out.push(`${el.className || el.tagName} right=${r.right.toFixed(1)}`);
        if (!el.classList.contains("main") && el.scrollWidth > el.clientWidth + 1 && getComputedStyle(el).overflowX !== "visible")
          out.push(`${el.className} scrollWidth ${el.scrollWidth} > ${el.clientWidth}`);
      }
      const m = document.querySelector(".main");
      if (m.scrollWidth > m.clientWidth + 1) out.push(`.main scrollWidth ${m.scrollWidth} > ${m.clientWidth}`);
      return out;
    });
    if (bad.length) problems.push(`${name}: ${bad.join("; ")}`);
    const g = await p.evaluate(() => { const e = document.getElementById("grp") || document.querySelector(".main .card"); const r = e.getBoundingClientRect(); const f = document.querySelector(".foot") || e; const rf = f.getBoundingClientRect(); const mn = document.querySelector(".menu"); const mb = mn ? mn.getBoundingClientRect().bottom : 0; return { x: r.x, y: r.y - 4, w: r.width, h: Math.max(r.bottom, rf.bottom, mb) - r.y + 10 }; });
    boxes[name] = g;
    await p.screenshot({ path: path.join(RAW, name) });
  }
  await ctx.close();
  return path.join(RAW, name);
}

const pane = (label, inner, color) => `<div><div style="margin-bottom:10px;${color ? `color:${color}` : ""}">${label}</div>${inner}</div>`;
const img = (f, w = 840) => `<img style="width:${w}px;display:block;border-radius:10px;box-shadow:0 0 0 1px #334155" src="data:image/png;base64,${B(f)}">`;
// The built 840×720 render shown as a 620 pt window: rows 0–580 + the bottom 40 pt (sidebar version label).
const stitched = (f) => `<div style="width:840px;height:620px;border-radius:10px;overflow:hidden;box-shadow:0 0 0 1px #334155">
  <div style="height:580px;overflow:hidden"><img style="width:840px;display:block" src="data:image/png;base64,${B(f)}"></div>
  <div style="height:40px;overflow:hidden;position:relative"><img style="width:840px;display:block;position:absolute;top:-680px" src="data:image/png;base64,${B(f)}"></div></div>`;
const zoom = (f, box, k = 1.35) => `<div style="width:${box.w * k}px;height:${box.h * k}px;overflow:hidden;border-radius:8px;box-shadow:0 0 0 1px #334155;position:relative">
  <img style="position:absolute;width:${840 * k}px;left:${-box.x * k}px;top:${-box.y * k}px" src="data:image/png;base64,${B(f)}"></div>`;
const CUR_BOX = { x: 222, y: 236, w: 596, h: 228 };      // Shortcuts group + hint + Restore Defaults in the built render

async function compose(b, out, title, note, panes, zooms, theme) {
  const p = await b.newPage({ viewport: { width: 1000, height: 600 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 20px system-ui,sans-serif;color:#fff;padding:24px;display:inline-block">
    <div style="font-size:26px;margin-bottom:6px">${title}</div>
    <div style="font:400 15px system-ui,sans-serif;color:#cbd5e1;margin-bottom:18px;max-width:${Math.max(1700, panes.length * 880)}px">${note}</div>
    <div style="display:flex;gap:36px;align-items:flex-start">${panes.join("")}</div>
    ${zooms ? `<div style="font:600 16px system-ui;color:#cbd5e1;margin:22px 0 10px">Zoom · the Shortcuts card</div><div style="display:flex;gap:36px;align-items:flex-start">${zooms.join("")}</div>` : ""}</body>`);
  await p.waitForTimeout(300);
  const el = await p.$("body");
  await el.screenshot({ path: path.join(OUT, out) });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const N = "#59 · [sample] data · CURRENT = real built render (review-out/p58-built, --render-p58) · NEW = mockup (Inter stands in for SF Pro; spacing from Settings.swift/Components.swift) · 2×.";
  for (const t of ["light", "dark"]) {
    const s = {};
    for (const sc of ["A0", "A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "D3", "E1", "E2"]) s[sc] = await shoot(b, t, sc, 620);
    for (const sc of ["A0", "A2", "C1", "D1", "E2"]) { s[sc + "m"] = await shoot(b, t, sc, 480); s[sc + "ms"] = await shoot(b, t, sc, 480, true); }
    s.menus = await shoot(b, t, "menus", 900);
    const cur = BUILT("58a-full-shortcuts", t), curMin = BUILT("58a-min-shortcuts", t), curHold = BUILT("58-shortcuts-hold", t);
    const bx = (f) => boxes[path.basename(f)];
    const C = "CURRENT · built", NW = "#93c5fd";

    await compose(b, `59a-default-${t}.png`, `59a · Single key in the Dictate row — Variant A (recommended) · default 840×620 · ${t}`,
      `${N} NEW: a ▾ button next to the field opens Record a Shortcut… / Single key (Right Command ⌘ · Fn / Globe · Right Option ⌥) / Use Default. Right ⌘ chosen; header chip shows it.`,
      [pane(C + " · ⌃⌥D", stitched(cur)), pane("NEW · menu open", img(s.A1), NW), pane("NEW · Right ⌘ saved", img(s.A0), NW)],
      [zoom(cur, CUR_BOX), zoom(s.A1, bx(s.A1)), zoom(s.A0, bx(s.A0))], t);
    await compose(b, `59a-min-${t}.png`, `59a · minimum size 840×480 · ${t}`,
      `${N} The window's minimum is 840×480 (width can't shrink), so the check is vertical scroll + nothing cut horizontally. Third pane = scrolled to the Shortcuts card.`,
      [pane(C + " · 840×480", img(curMin)), pane("NEW · 840×480 top", img(s.A0m), NW), pane("NEW · scrolled to Shortcuts", img(s.A0ms), NW)], null, t);
    await compose(b, `59a-variants-${t}.png`, `59a · two ways to pick the key · ${t}`,
      `${N} A (recommended): ▾ menu, the key is chosen by name. B: the recorder also accepts a lone tap of Right ⌘ / Fn / Right ⌥ (no new button) — left ⌘ alone refused.`,
      [pane(C, stitched(cur)), pane("NEW · A · ▾ menu", img(s.A1), NW), pane("NEW · B · listening", img(s.B1), NW), pane("NEW · B · left ⌘ refused", img(s.B2), NW)],
      [zoom(cur, CUR_BOX), zoom(s.A1, bx(s.A1)), zoom(s.B1, bx(s.B1)), zoom(s.B2, bx(s.B2))], t);
    await compose(b, `59b-hold-${t}.png`, `59b · Hold to talk on Right ⌘ — hints · 840×480 · ${t}`,
      `${N} Dictate hint "Counts only on its own — Right ⌘ + C still copies." Mode hint "Hold Right ⌘ and speak — let go to stop." Press mode reads "Tap Right ⌘ to start, tap again to stop." (59a panes).`,
      [pane(C + " · Hold to talk", img(curHold)), pane("NEW · 840×480 top", img(s.A2m), NW), pane("NEW · scrolled to Shortcuts", img(s.A2ms), NW)], null, t);
    await compose(b, `59c-fn-${t}.png`, `59c · Fn 🌐 and macOS's "Press 🌐 key to" setting · ${t}`,
      `${N} Left NEW: setting is "Show Emoji & Symbols" → amber row + Open Keyboard Settings, header chip warns. Right NEW: setting is "Do Nothing" → one green line.`,
      [pane(C, stitched(cur)), pane("NEW · setting ≠ Do Nothing", img(s.C1), NW), pane("NEW · Do Nothing", img(s.C2), NW)],
      [zoom(cur, CUR_BOX), zoom(s.C1, bx(s.C1)), zoom(s.C2, bx(s.C2))], t);
    await compose(b, `59c-fn-min-${t}.png`, `59c · Fn warning at minimum size 840×480 · ${t}`, `${N} Scrolled to the Shortcuts card; the warning wraps, the button keeps one line.`,
      [pane(C + " · 840×480", img(curMin)), pane("NEW · scrolled to Shortcuts", img(s.C1ms), NW)], null, t);
    await compose(b, `59d-input-monitoring-${t}.png`, `59d · a single key needs Input Monitoring · ${t}`,
      `${N} Carbon hot keys (today) need no permission; a lone modifier can only be heard with a listen-only event tap, which macOS gates behind Input Monitoring.`,
      [pane(C, stitched(cur)), pane("NEW · Shortcuts, not allowed", img(s.D1), NW), pane("NEW · 840×480 scrolled", img(s.D1ms), NW)],
      [zoom(cur, CUR_BOX), zoom(s.D1, bx(s.D1))], t);
    await compose(b, `59d-permissions-${t}.png`, `59d · Permissions page · ${t}`,
      `${N} Input Monitoring changes from "— Not needed" to Not allowed + Allow Input Monitoring… while a single key is set; Allowed once granted.`,
      [pane(C, stitched(BUILT("58a-full-permissions", t))), pane("NEW · not allowed", img(s.D2), NW), pane("NEW · allowed", img(s.D3), NW)], null, t);
    await compose(b, `59e-translate-${t}.png`, `59e · Translate keeps ⌃⌥T or takes a different single key · ${t}`,
      `${N} Translate's ▾ menu greys out the Dictate key ("Dictate · ⌘"). If the same key arrives anyway (variant B tap, or a hand-edited shortcuts.json) the row refuses it and keeps ⌃⌥T.`,
      [pane(C, stitched(cur)), pane("NEW · Translate = Right ⌥", img(s.E1), NW), pane("NEW · same key refused", img(s.E2), NW)],
      [zoom(cur, CUR_BOX), zoom(s.E1, bx(s.E1)), zoom(s.E2, bx(s.E2))], t);
    await compose(b, `59e-translate-min-${t}.png`, `59e · refusal at minimum size 840×480 · ${t}`, `${N} Scrolled to the Shortcuts card.`,
      [pane(C + " · 840×480", img(curMin)), pane("NEW · scrolled to Shortcuts", img(s.E2ms), NW)], null, t);
    await compose(b, `59f-menu-${t}.png`, `59f · menu-bar menu · ${t}`,
      `${N} CURRENT = the built menu facsimile (p55-built 55a-menu, all six states; Idle is top-left). NEW: the key-equivalent column shows "Right ⌘" as text; the Shortcut Mode row shows the mode, its submenu names the key.`,
      [pane(C + " · 55a-menu facsimile", `<img style="width:1060px;display:block;border-radius:10px" src="data:image/png;base64,${B(MENU55(t))}">`), pane("NEW", `<img style="width:1100px;display:block;border-radius:10px" src="data:image/png;base64,${B(s.menus)}">`, NW)], null, t);
  }
  await b.close();
  fs.writeFileSync(path.join(OUT, "overflow-check.txt"), problems.length ? problems.join("\n") + "\n" : "No horizontal overflow in any scene (840×620 and 840×480, light and dark).\n");
  console.log(problems.length ? "OVERFLOW:\n" + problems.join("\n") : "overflow check: clean");
})();
