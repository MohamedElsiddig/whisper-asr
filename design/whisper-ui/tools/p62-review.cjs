/**
 * #62 Linux GTK dictation parity — review captures. Design only: no app is launched, no network.
 *   tools/run.sh p62-review.cjs
 * CURRENT = the built dictate/linux/whisper-dictate (L1 rounded Settings 692×768, tray _build_tray, pill_model)
 * redrawn in mockups/p62-gtk-parity.html (no laptop screenshot exists on the Mac); NEW = the same sheet.
 * Every scene is captured on its own at 2×, light + dark (Breeze / Breeze Dark), and checked for overflow.
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p62-gtk-parity");
const RAW = path.join(OUT, "raw");
fs.mkdirSync(RAW, { recursive: true });
const SHEET = "file://" + path.join(ROOT, "mockups/p62-gtk-parity.html");
const B = (f) => fs.readFileSync(f).toString("base64");
const problems = [];
const groups = {};

async function shootAll(b, theme) {
  const ctx = await b.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2, colorScheme: theme });
  const p = await ctx.newPage();
  await p.route(/^https?:/, (r) => r.abort());
  await p.goto(`${SHEET}?theme=${theme}`, { waitUntil: "load" });
  await p.evaluate(() => document.fonts.ready);
  await p.waitForTimeout(300);
  const ids = await p.evaluate(() => [...document.querySelectorAll(".sc")].map((e) => e.id));
  const out = {};
  for (const id of ids) {
    const bad = await p.evaluate((id) => {
      const sc = document.getElementById(id);
      const box = sc.getBoundingClientRect();
      const res = [];
      for (const el of sc.querySelectorAll("*")) {
        if (el.closest("svg")) continue;
        const r = el.getBoundingClientRect();
        if (!r.width) continue;
        if (r.right > box.right + 0.5 || r.left < box.left - 0.5) res.push(`${el.className || el.tagName} x ${r.left.toFixed(0)}–${r.right.toFixed(0)}`);
        const cs = getComputedStyle(el);
        if (cs.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth + 1 && !el.closest(".pop")) res.push(`ellipsised: "${el.textContent.trim().slice(0, 50)}"`);
      }
      const main = sc.querySelector(".kpage");
      if (main) {
        const last = [...main.children].filter((c) => !c.classList.contains("ksb")).pop();
        if (last && last.getBoundingClientRect().bottom > main.getBoundingClientRect().bottom + 0.5) res.push("page content taller than the 768 window (scrolls)");
      }
      return res;
    }, id);
    if (bad.length) problems.push(`${id}-${theme}: ${bad.join("; ")}`);
    const g = await p.evaluate((id) => {
      const e = document.querySelector(`#${id} #grp`);
      if (!e) return null;
      const sc = document.getElementById(id).getBoundingClientRect();
      const r = e.getBoundingClientRect();
      const pop = document.querySelector(`#${id} .pop`);
      const notes = [...document.querySelectorAll(`#${id} .note, #${id} #grp2`)];
      let bottom = r.bottom;
      for (const n of notes) bottom = Math.max(bottom, n.getBoundingClientRect().bottom);
      if (pop) bottom = Math.max(bottom, pop.getBoundingClientRect().bottom);
      return { x: r.x - sc.x - 8, y: r.y - sc.y - 30, w: r.width + 16, h: bottom - r.y + 40 };
    }, id);
    groups[id] = g;
    const f = path.join(RAW, `${id}-${theme}.png`);
    await p.locator(`#${id}`).screenshot({ path: f });
    out[id] = f;
  }
  await ctx.close();
  return out;
}

const pane = (label, inner, color) => `<div><div style="margin-bottom:10px;${color ? `color:${color}` : ""}">${label}</div>${inner}</div>`;
const img = (f, w) => `<img style="width:${w}px;display:block;border-radius:8px" src="data:image/png;base64,${B(f)}">`;
const zoom = (f, box, w0 = 692, k = 1.2) => `<div style="width:${box.w * k}px;height:${box.h * k}px;overflow:hidden;border-radius:8px;box-shadow:0 0 0 1px #334155;position:relative;background:#fff">
  <img style="position:absolute;width:${w0 * k}px;left:${-box.x * k}px;top:${-box.y * k}px" src="data:image/png;base64,${B(f)}"></div>`;

async function compose(b, out, title, note, panes, zooms, theme) {
  const p = await b.newPage({ viewport: { width: 1200, height: 700 }, deviceScaleFactor: 2 });
  const bg = theme === "dark" ? "#05080d" : "#0f172a";
  await p.setContent(`<body style="margin:0;background:${bg};font:600 19px system-ui,sans-serif;color:#fff;padding:24px;display:inline-block">
    <div style="font-size:24px;margin-bottom:6px">${title}</div>
    <div style="font:400 14px system-ui,sans-serif;color:#cbd5e1;margin-bottom:18px;max-width:${Math.max(1400, panes.length * 740)}px">${note}</div>
    <div style="display:flex;gap:32px;align-items:flex-start">${panes.join("")}</div>
    ${zooms ? `<div style="font:600 15px system-ui;color:#cbd5e1;margin:22px 0 10px">Zoom · the changed card</div><div style="display:flex;gap:32px;align-items:flex-start">${zooms.join("")}</div>` : ""}</body>`);
  await p.waitForTimeout(250);
  await (await p.$("body")).screenshot({ path: path.join(OUT, out) });
  await p.close();
  console.log("wrote", out);
}

(async () => {
  const b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const N = "#62 · [sample] data · CURRENT = built whisper-dictate redrawn from code (no laptop capture on the Mac) · NEW = mockup · GTK 3 under Breeze · window 692×768 (default) · Inter stands in for Noto Sans · 2×.";
  const C = "CURRENT · built", NW = "#93c5fd";
  for (const t of ["light", "dark"]) {
    const s = await shootAll(b, t);
    const z = (id) => (groups[id] ? zoom(s[id], groups[id]) : "");
    const W = 692, D = 400, PW = 700;
    await compose(b, `62a-tray-${t}.png`, `62a · Tray menu parity — idle, failed, listening · ${t}`,
      `${N} Plain AppIndicator (dbusmenu) items only: insensitive header/quote, Gtk.MenuItem, RadioMenuItem submenu, separators. Blue tick = new item. Key column = dbusmenu "shortcut" property (fallback in 62a-states).`,
      [pane(C + " · idle", img(s["a-cur-idle"], D)), pane(C + " · listening", img(s["a-cur-listen"], D)), pane("NEW · idle", img(s["a-idle"], D), NW), pane("NEW · failed take kept", img(s["a-failed"], D), NW), pane("NEW · listening", img(s["a-listen"], D), NW)], null, t);
    await compose(b, `62a-states-${t}.png`, `62a · Tray menu — cleaning up, offline, Shortcut Mode, no-key-column fallback · ${t}`,
      `${N} Cleaning up adds Paste as Spoken (58d). Offline replaces the header with Can't reach the app + Try Again (background probe). Shortcut Mode radio items write shortcuts.json like Settings. Last pane: if Plasma doesn't render the key column, Cancel reads "Cancel (Esc)" and chords are dropped.`,
      [pane(C + " · listening", img(s["a-cur-listen"], D)), pane("NEW · cleaning up", img(s["a-clean"], D), NW), pane("NEW · can't reach the app", img(s["a-offline"], D), NW), pane("NEW · Shortcut Mode ▸", img(s["a-mode"], 620), NW), pane("NEW · fallback", img(s["a-nocol"], D), NW)], null, t);
    await compose(b, `62b-pill-${t}.png`, `62b · Pill — B2 "Settings changed" offer + hover × cancel · ${t}`,
      `${N} 300×56 pill (APP_CSS .pill). B2: after Apply changes App URL or Password while a failed take with kept audio exists → Retry (current URL/password, the take's language/mode/target) or ×. Hover during a take swaps the level bars for a × (tooltip Cancel · Esc).`,
      [pane(C, img(s["b-cur"], PW)), pane("NEW", img(s["b-new"], PW), NW), pane("NEW · zoom", img(s["b-zoom"], 360), NW)], null, t);
    await compose(b, `62c-single-key-${t}.png`, `62c · Shortcuts — a single key (Right Ctrl / Right Alt / Right Super; Fn only if the kernel sees it) · ${t}`,
      `${N} ▾ next to the chord opens Change Key Combination… (KDE editor, as today's Change…) · Single key · Use Default. Fn appears only when the L12 probe saw KEY_FN (purple note = conditional).`,
      [pane(C, img(s["c-cur"], W)), pane("NEW · menu open", img(s["c-menu"], W), NW), pane("NEW · Right Ctrl · Hold to talk", img(s["c-hold"], W), NW)],
      [z("c-cur"), z("c-menu"), z("c-hold")], t);
    await compose(b, `62c-access-${t}.png`, `62c · Single key needs keyboard access (input group) · ${t}`,
      `${N} A lone modifier can't be a KDE command shortcut, so the evdev listener reads it in both modes. Without the input group: amber row + Grant Keyboard Access… (the installer's existing permission step), chip warns, sidebar Access shows "!", Meta+Alt+D keeps working until sign-out.`,
      [pane(C, img(s["c-cur"], W)), pane("NEW · no keyboard access", img(s["c-noaccess"], W), NW), pane("NEW · Right Ctrl · Press mode", img(s["c-press"], W), NW)],
      [z("c-cur"), z("c-noaccess"), z("c-press")], t);
    await compose(b, `62c-caveats-${t}.png`, `62c · Right Super caveat, Fn conditional, Translate greys the Dictate key · ${t}`,
      `${N} Plasma's launcher listens to Super taps; the listener can't swallow keys, so the tap also opens it (to verify in L12). Fn row only when the keyboard reports KEY_FN.`,
      [pane("NEW · Right Super", img(s["c-super"], W), NW), pane("NEW · menu with Fn", img(s["c-menu-fn"], W), NW), pane("NEW · Translate menu", img(s["c-translate"], W), NW)],
      [z("c-super"), z("c-menu-fn"), z("c-translate")], t);
    await compose(b, `62c-refusals-${t}.png`, `62c · Refused chords — the Mac's rule set and wording (owner, 30 Oct) · ${t}`,
      `${N} KDE still owns the toggle chord, so a risky one set in KDE's editor is read back, refused and rolled back to the previous chord, with the reason under the row (red + text, never colour alone).`,
      [pane(C, img(s["c-cur"], W)), pane("NEW · refused", img(s["c-refuse"], W), NW)], [z("c-cur"), z("c-refuse")], t);
    await compose(b, `62d-microphone-${t}.png`, `62d · Recording → Microphone (PipeWire source) · ${t}`,
      `${N} Same MenuButton + Popover picker as Model. System default (named) first, then real sources (monitors hidden). Saved mic unplugged → the label says so, takes use the default and the pill shows "Using …" for the first 4 s (62b sheet).`,
      [pane(C, img(s["d-cur"], W)), pane("NEW", img(s["d-new"], W), NW), pane("NEW · picker open", img(s["d-menu"], W), NW), pane("NEW · not connected", img(s["d-missing"], W), NW)],
      [z("d-cur"), z("d-new"), z("d-menu"), z("d-missing")], t);
    await compose(b, `62e-launch-${t}.png`, `62e · Connection → Startup · Launch at login · ${t}`,
      `${N} Gtk.Switch, applied on Apply through the installer's set_autostart (~/.config/autostart/whisper-dictate.desktop). Greyed when the app wasn't installed from the console.`,
      [pane(C, img(s["e-cur"], W)), pane("NEW", img(s["e-new"], W), NW), pane("NEW · not installed", img(s["e-noinst"], W), NW)],
      [z("e-cur"), z("e-new"), z("e-noinst")], t);
    await compose(b, `62f-clipboard-${t}.png`, `62f · Paste → Restore clipboard (owner, 30 Oct) · ${t}`,
      `${N} The Mac's row and words. On by default; puts the old clipboard back only if nothing else changed it meanwhile.`,
      [pane(C, img(s["f-cur"], W)), pane("NEW", img(s["f-new"], W), NW)], [z("f-cur"), z("f-new")], t);
  }
  fs.writeFileSync(path.join(OUT, "overflow-check.txt"), problems.length ? problems.join("\n") + "\n" : "clean\n");
  console.log(problems.length ? problems.join("\n") : "overflow check: clean");
  await b.close();
})();
