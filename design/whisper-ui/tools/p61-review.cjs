// #61 review captures (file:// only, no network, no app calls): CURRENT vs NEW for the text model picker in
// Settings → Clean up — Mac (built render from `--render-p58`, review-out/p58-built) and GTK (approved 58c mockup).
// run: design/whisper-ui/tools/run.sh p61-review.cjs
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const ROOT = path.resolve(__dirname, "..");
const OUT = path.join(ROOT, "review-out/p61-textmodel-picker");
const RAW = path.join(OUT, "raw");
fs.mkdirSync(RAW, { recursive: true });
const MAC = "file://" + path.join(ROOT, "mockups/p61-textmodel-picker.html");
const GTK = "file://" + path.join(ROOT, "mockups/p61-textmodel-picker-gtk.html");
const P58 = "file://" + path.join(ROOT, "mockups/p58-dictation-cleanup.html");
const BUILT = path.join(ROOT, "review-out/p58-built");
const b64 = (f) => fs.readFileSync(f).toString("base64");
const wait = (p, ms) => p.waitForTimeout(ms);
const issues = [];

async function shotScene(b, url, sel, w, h, file, extraClip) {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
  await p.goto(url);
  await p.evaluate(() => document.fonts.ready);
  await wait(p, 250);
  // an open pop-up is its own window (NSMenu / GTK combo popup): lift it out of the scroll view so it can extend
  // past the Settings window onto the desktop, exactly where it was drawn.
  const menuBox = await p.evaluate(() => {
    const m = document.querySelector(".menu, .kmenu"); if (!m) return null;
    const r = m.getBoundingClientRect();
    document.body.appendChild(m);
    Object.assign(m.style, { position: "absolute", left: r.left + "px", top: r.top + "px", right: "auto", margin: "0" });
    const dark = document.documentElement.dataset.theme === "dark";
    document.body.style.background = dark ? "linear-gradient(135deg,#1c2d4a,#3a2546 50%,#1a1f2c)" : "linear-gradient(135deg,#a8c8ea,#d9c3e3 48%,#f2d9b6)";
    return { bottom: r.bottom, right: r.right };
  });
  if (menuBox && menuBox.bottom > h) await p.setViewportSize({ width: w, height: Math.ceil(menuBox.bottom) + 16 });
  // overflow at this size: nothing may stick out of its card / the scroll column sideways
  const over = await p.evaluate((sel) => {
    const out = [];
    const col = document.querySelector(".main, .kscroll");
    if (col && col.scrollWidth > col.clientWidth + 1) out.push(`column scrollWidth ${col.scrollWidth} > ${col.clientWidth}`);
    for (const card of document.querySelectorAll(".card, .kfr, .hdr, .khead")) {
      const r = card.getBoundingClientRect();
      for (const e of card.querySelectorAll("*")) {
        if (e.closest(".menu, .kmenu")) continue;
        const q = e.getBoundingClientRect();
        if (q.width && q.right > r.right + 0.5) { out.push(`${e.className || e.tagName} right ${q.right.toFixed(1)} > card ${r.right.toFixed(1)}`); break; }
      }
    }
    for (const e of document.querySelectorAll(".lab .t, .kline .l b, .pop .m, .kcombo code, .stl .tx, .kstl .tx")) {
      if (e.scrollWidth > e.clientWidth + 1 && !e.matches(".pop .m, .kcombo code")) out.push(`clipped text: ${e.textContent.slice(0, 40)}`);
    }
    return out;
  }, sel);
  if (over.length) issues.push(`${path.basename(file)}: ${over.join("; ")}`);
  const el = await p.$(sel);
  if (menuBox) {
    const r = await el.boundingBox();
    await p.screenshot({ path: file, clip: { x: 0, y: 0, width: w, height: Math.max(r.height, Math.ceil(menuBox.bottom) + 16) } });
  } else await el.screenshot({ path: file });
  let grp = null;
  if (extraClip) {
    // the Text model card (plus an open menu) as one crop
    const box = await p.evaluate(() => {
      const g = document.getElementById("grp");
      const rs = [g, ...document.querySelectorAll(".menu, .kmenu")].map((e) => e.getBoundingClientRect());
      const x = Math.min(...rs.map((r) => r.left)) - 8, y = Math.min(...rs.map((r) => r.top)) - 8;
      const x2 = Math.max(...rs.map((r) => r.right)) + 8, y2 = Math.max(...rs.map((r) => r.bottom)) + 8;
      return { x, y, width: x2 - x, height: y2 - y };
    });
    grp = extraClip;
    await p.screenshot({ path: extraClip, clip: box });
  }
  await p.close();
  return grp;
}

// CURRENT (Mac): the built 840×860 render, shown as an 840×H window scrolled to the end of the page.
// Sidebar: top of the full render + its bottom strip (version label); main column: the last H px of content.
async function currentMac(b, theme, h, file) {
  const p = await b.newPage({ viewport: { width: 840, height: h }, deviceScaleFactor: 1 });
  const full = "data:image/png;base64," + b64(path.join(BUILT, `58a-full-cleanup-${theme}.png`));
  await p.setContent(`<canvas id="c" width="1680" height="${h * 2}"></canvas><img id="f" src="${full}">`);
  const res = await p.evaluate(async (h) => {
    const f = document.getElementById("f"); await f.decode();
    const t = document.createElement("canvas"); t.width = f.naturalWidth; t.height = f.naturalHeight;
    const tx = t.getContext("2d"); tx.drawImage(f, 0, 0);
    const d = tx.getImageData(0, 0, t.width, t.height).data, W = t.width;
    const px = (x, y) => { const i = (y * W + x) * 4; return [d[i], d[i + 1], d[i + 2]]; };
    const bg = px(1600, t.height - 4);
    let last = 0;
    for (let y = t.height - 1; y > 0 && !last; y--) for (let x = 420; x < W - 10; x += 2) {
      const c = px(x, y); if (Math.abs(c[0] - bg[0]) + Math.abs(c[1] - bg[1]) + Math.abs(c[2] - bg[2]) > 24) { last = y; break; }
    }
    const end = Math.min(t.height, last + 48);         // 24 pt bottom padding, 2×
    const H = h * 2, top = Math.max(0, end - H);
    const c = document.getElementById("c").getContext("2d");
    c.drawImage(t, 402, top, W - 402, H, 402, 0, W - 402, H);          // main column, scrolled to the end
    c.drawImage(t, 0, 0, 402, H - 80, 0, 0, 402, H - 80);               // sidebar items
    c.drawImage(t, 0, t.height - 80, 402, 80, 0, H - 80, 402, 80);      // sidebar version label
    return { last, end, top };
  }, h);
  const data = await p.evaluate(() => document.getElementById("c").toDataURL("image/png"));
  fs.writeFileSync(file, Buffer.from(data.split(",")[1], "base64"));
  await p.close();
  return res;
}

// CURRENT (Mac) Text model card: a fixed crop of the built full render (the card + its heading).
async function currentMacCard(b, theme, file) {
  const p = await b.newPage({ viewport: { width: 800, height: 400 }, deviceScaleFactor: 1 });
  const full = "data:image/png;base64," + b64(path.join(BUILT, `58a-full-cleanup-${theme}.png`));
  await p.setContent(`<img id="f" src="${full}">`);
  const data = await p.evaluate(async () => {
    const f = document.getElementById("f"); await f.decode();
    const c = document.createElement("canvas"); c.width = 1236; c.height = 360;
    c.getContext("2d").drawImage(f, 430, 930, 1236, 360, 0, 0, 1236, 360);
    return c.toDataURL("image/png");
  });
  fs.writeFileSync(file, Buffer.from(data.split(",")[1], "base64"));
  await p.close();
}

async function compose(b, out, title, left, right, ll, rl, note) {
  const p = await b.newPage({ viewport: { width: 1200, height: 600 }, deviceScaleFactor: 1 });
  const img = (f) => `<img src="data:image/png;base64,${b64(f)}" style="display:block;border-radius:10px;box-shadow:0 0 0 1px rgba(255,255,255,.12)">`;
  await p.setContent(`<body style="margin:0;background:#0f172a;color:#fff;font:600 30px system-ui;padding:36px;display:inline-block">
   <div style="font-size:34px;margin-bottom:6px">${title}</div><div style="font:400 22px system-ui;color:#94a3b8;margin-bottom:24px;max-width:3300px">${note}</div>
   <div style="display:flex;gap:56px;align-items:flex-start">
    <div><div style="margin-bottom:14px">CURRENT · ${ll}</div>${img(left)}</div>
    <div><div style="margin-bottom:14px;color:#93c5fd">NEW · ${rl}</div>${img(right)}</div></div></body>`);
  await wait(p, 200);
  await p.screenshot({ path: out, fullPage: true });
  await p.close();
  console.log(out);
}

async function grid(b, out, title, note, cur, curLabel, items, cols) {
  const p = await b.newPage({ viewport: { width: 1200, height: 600 }, deviceScaleFactor: 1 });
  const img = (f) => `<img src="data:image/png;base64,${b64(f)}" style="display:block;border-radius:8px">`;
  await p.setContent(`<body style="margin:0;background:#0f172a;color:#fff;font:600 24px system-ui;padding:36px;display:inline-block">
   <div style="font-size:34px;margin-bottom:6px">${title}</div><div style="font:400 22px system-ui;color:#94a3b8;margin-bottom:24px;max-width:3000px">${note}</div>
   <div style="margin-bottom:12px">CURRENT · ${curLabel}</div>${img(cur)}
   <div style="margin:30px 0 12px;color:#93c5fd">NEW · the states of the Text model row</div>
   <div style="display:grid;grid-template-columns:repeat(${cols},auto);gap:28px 32px;align-items:start">
   ${items.map(([lab, f]) => `<div><div style="font:600 21px system-ui;color:#cbd5e1;margin-bottom:8px;max-width:1300px">${lab}</div>${img(f)}</div>`).join("")}</div></body>`);
  await wait(p, 200);
  await p.screenshot({ path: out, fullPage: true });
  await p.close();
  console.log(out);
}

(async () => {
  const b = await chromium.launch();
  const MAC_STATES = [["R", "Ready"], ["M", "Menu open · A grouped (recommended)"], ["MB", "Menu open · B current source only"],
    ["ML", "Loading the list"], ["NR", "LM Studio not running"], ["NRM", "LM Studio not running · menu"], ["SV", "Saving"],
    ["OK", "Saved"], ["NL", "Saved model not loaded yet"], ["LD", "Model being loaded"], ["PW", "Refused · wrong password"],
    ["ER", "Refused · app didn't answer"], ["BZ", "Refused · worker busy (409)"], ["CL", "Wording on Cloud (D3)"],
    ["CLM", "Cloud · menu"], ["NM", "No model yet"], ["OF", "App offline"], ["LONG", "Long model name"], ["BIS", "Built-in chosen"], ["OL", "Menu · Ollama running too"]];
  const GTK_STATES = [["R", "Ready"], ["M", "Popup open (grouped)"], ["NR", "LM Studio not running"], ["NRM", "Not running · popup"],
    ["PEND", "Picked · not applied yet"], ["SV", "Apply → Saving"], ["OK", "Saved"], ["LD", "Model being loaded"],
    ["PW", "Refused · wrong password"], ["ER", "Refused · app didn't answer"], ["CL", "Wording on Cloud (D3)"], ["NM", "No model yet"], ["OF", "App offline"]];
  for (const t of ["light", "dark"]) {
    // ---- Mac
    for (const h of [620, 480]) {
      const cur = path.join(RAW, `mac-cur-${h}-${t}.png`);
      const r = await currentMac(b, t, h, cur);
      console.log("current", h, t, JSON.stringify(r));
      for (const k of ["R", "M"]) {
        const nw = path.join(RAW, `mac-new-${k}-${h}-${t}.png`);
        await shotScene(b, `${MAC}?theme=${t}&scene=${k}&h=${h}&scroll=end`, ".win", 840, h, nw);
        await compose(b, path.join(OUT, `61a-mac-${h}-${k === "R" ? "ready" : "menu"}-${t}.png`),
          `#61a · Mac Settings → Clean up · window 840 × ${h} (${h === 480 ? "minimum" : "default"}) · scrolled to the end · ${t}`,
          cur, nw, "built render (--render-p58, 58a-full-cleanup)", k === "R" ? "text model pop-up + status line" : "the pop-up menu open (variant A)",
          "CURRENT = the real built app render (840 × 860, shown as this window scrolled to the end; sidebar re-joined). NEW = mockup on the same metrics. Model names, sizes and timings are [sample].");
      }
    }
    // overflow sweep at the minimum for every state
    for (const [k] of MAC_STATES) {
      await shotScene(b, `${MAC}?theme=${t}&scene=${k}&h=480&scroll=end`, ".win", 840, 480, path.join(RAW, `mac-min-${k}-${t}.png`),
        path.join(RAW, `mac-card-${k}-${t}.png`));
    }
    const curCard = path.join(RAW, `mac-cur-card-${t}.png`);
    await currentMacCard(b, t, curCard);
    const pick = (ks) => MAC_STATES.filter(([k]) => ks.includes(k)).map(([k, l]) => [`${k} · ${l}`, path.join(RAW, `mac-card-${k}-${t}.png`)]);
    await grid(b, path.join(OUT, `61a-mac-states-1-${t}.png`), `#61a · Mac Text model row — choose and save (${t}, 2×)`,
      "Zoomed to the Text model card. Saves at once through PUT /api/textmodel (no Save button, like the console card). [sample] data.",
      curCard, "built render: read-only name + Open Wording ↗", pick(["R", "M", "MB", "ML", "OL", "SV", "OK", "NL", "LD", "BIS"]), 2);
    await grid(b, path.join(OUT, `61a-mac-states-2-${t}.png`), `#61a · Mac Text model row — problems and edge cases (${t}, 2×)`,
      "Zoomed to the Text model card. A refusal puts the pop-up back on the model that is really saved. [sample] data.",
      curCard, "built render: read-only name + Open Wording ↗", pick(["NR", "NRM", "PW", "ER", "BZ", "CL", "CLM", "NM", "OF", "LONG"]), 2);

    // ---- GTK: CURRENT = the approved 58c mockup (the GTK page is built by the laptop session; not built yet)
    {
      const p = await b.newPage({ viewport: { width: 1900, height: 1200 }, deviceScaleFactor: 2 });
      await p.goto(`${P58}?theme=${t}`); await p.evaluate(() => document.fonts.ready); await wait(p, 300);
      await (await p.$("#c-new .kwin")).screenshot({ path: path.join(RAW, `gtk-cur-${t}.png`) });
      const box = await p.evaluate(() => {
        const ks = [...document.querySelectorAll("#c-new .kh")].find((e) => e.textContent === "Text model");
        const fr = ks.nextElementSibling; const a = ks.getBoundingClientRect(), z = fr.getBoundingClientRect();
        return { x: z.left - 8, y: a.top - 8, width: z.width + 16, height: z.bottom - a.top + 16 };
      });
      await p.screenshot({ path: path.join(RAW, `gtk-cur-card-${t}.png`), clip: box });
      await p.close();
    }
    for (const h of [620, 480]) {
      for (const k of ["R", "M"]) {
        const nw = path.join(RAW, `gtk-new-${k}-${h}-${t}.png`);
        await shotScene(b, `${GTK}?theme=${t}&scene=${k}&h=${h}&scroll=end`, ".kwin", 800, h, nw);
        await compose(b, path.join(OUT, `61b-gtk-${h}-${k === "R" ? "ready" : "menu"}-${t}.png`),
          `#61b · Linux GTK Settings → Clean up (L1 rounded, Breeze) · NEW window 800 × ${h}, scrolled to the end · ${t}`,
          path.join(RAW, `gtk-cur-${t}.png`), nw, "approved 58c mockup (not built yet — laptop)", k === "R" ? "combo + status line" : "the combo popup open",
          "CURRENT = the approved #58c GTK page (the Linux Clean up page is not built yet, so there is no real render). NEW = the same page with the #61 combo. [sample] data.");
      }
    }
    for (const [k] of GTK_STATES) {
      await shotScene(b, `${GTK}?theme=${t}&scene=${k}&h=480&scroll=end`, ".kwin", 800, 480, path.join(RAW, `gtk-min-${k}-${t}.png`),
        path.join(RAW, `gtk-card-${k}-${t}.png`));
    }
    await grid(b, path.join(OUT, `61b-gtk-states-${t}.png`), `#61b · GTK Text model row — every state (${t}, 2×)`,
      "Zoomed to the Text model card. GTK applies on Apply like the rest of its page (open question 3); the Mac saves at once. [sample] data.",
      path.join(RAW, `gtk-cur-card-${t}.png`), "approved 58c: read-only name + Open Wording",
      GTK_STATES.map(([k, l]) => [`${k} · ${l}`, path.join(RAW, `gtk-card-${k}-${t}.png`)]), 2);
  }
  await b.close();
  console.log(issues.length ? "OVERFLOW:\n" + issues.join("\n") : "overflow: none (every state, 840×480 Mac / 800×480 GTK, light + dark)");
})();
