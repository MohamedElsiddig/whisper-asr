/**
 * #79 Notes — Mac (Whisper Dictate) touchpoints 79-13..79-15. CURRENT = the installed app's own renders (--render-p75:
 * 75b menu, 75b pill 10 "I can't do that"), copied to review-out/p79/src/, or (for the full menu, which macOS draws as a
 * real NSMenu and cannot be captured offscreen) a facsimile of StatusMenu.swift's items next to that render.
 * NEW = the same menu / answer card with only the named part drawn (Inter stands in for SF Pro; colours from the renders).
 *   APP_URL=http://<p79-mockvite IP>:5174 tools/run.sh p79-mac.cjs     ONLY=13 · THEME=dark
 */
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs");
const path = require("path");
const { loadFonts } = require("./p75-maclib.cjs");
const APP = process.env.APP_URL || "http://host.docker.internal:5179";
const OUT = path.resolve(__dirname, "../review-out/p79");
const SRC = path.join(OUT, "src");
const THEMES = process.env.THEME ? [process.env.THEME] : ["light", "dark"];
const ONLY = (process.env.ONLY || "").split(",").filter(Boolean);
const b64f = (f) => fs.readFileSync(path.join(SRC, f)).toString("base64");
const CAP = "[sample]: dictation texts, note text, names (Omar) and times are invented for the review.";

(async () => {
  const F = await loadFonts(APP);
  const b = await chromium.launch({ args: ["--disable-dev-shm-usage"] });
  for (const theme of THEMES) {
    const dark = theme === "dark";
    const T = dark ? "rgba(255,255,255,.86)" : "rgba(0,0,0,.85)", T2 = dark ? "rgba(235,235,245,.6)" : "rgba(60,60,67,.62)", T3 = dark ? "rgba(235,235,245,.3)" : "rgba(60,60,67,.32)";
    const MBG = dark ? "#2a2a2c" : "#f6f6f6", CARD = dark ? "#2c2c2e" : "#f4f4f4", rim = dark ? "rgba(255,255,255,.14)" : "rgba(0,0,0,.1)", sep = dark ? "rgba(255,255,255,.12)" : "rgba(0,0,0,.1)";
    const ACC = dark ? "#0A84FF" : "#0A6CE0", ASK = dark ? "#40D2C2" : "#0E7C74", HL = dark ? "#0A64D8" : "#2f7cf6", RED = dark ? "#ff6961" : "#d70015";
    const BTN = dark ? "rgba(255,255,255,.1)" : "#fff";
    const page = dark ? "#05080d" : "#0f172a";
    const CSS = `@font-face{font-family:I;src:url(${F[400]})}@font-face{font-family:I;font-weight:500;src:url(${F[500]})}@font-face{font-family:I;font-weight:600;src:url(${F[600]})}
      *{box-sizing:border-box} body{margin:0;background:${page};font:600 22px system-ui;color:#fff;padding:24px;width:max-content}
      h1{font-size:34px;margin:0 0 6px} .note{font:400 18px system-ui;color:#cbd5e1;margin-bottom:18px;max-width:2300px}
      .row{display:flex;gap:40px;align-items:flex-start} .col>.lab{margin-bottom:10px;font-size:22px;max-width:620px} .col.new>.lab{color:#93c5fd}
      .stage{background:${dark ? "#1e1f24" : "#dfe3ea"};border-radius:12px;padding:26px;display:flex;gap:18px;align-items:flex-start}
      .menu{width:300px;border-radius:10px;background:${MBG};box-shadow:0 0 0 1px ${rim},0 10px 30px rgba(0,0,0,${dark ? ".5" : ".18"});padding:5px 0;font-family:I,system-ui;font-size:13px;color:${T};font-weight:400;flex:none}
      .mh{padding:3px 14px 3px;color:${T2}} .mi{display:flex;align-items:center;height:22px;padding:0 14px 0 22px;margin:0 5px;border-radius:5px;white-space:nowrap}
      .mi .k{margin-left:auto;color:${T2};padding-left:16px} .mi.sub::after{content:"›";margin-left:auto;color:${T2}} .mi.dis{color:${T3}} .mi.dis .k{color:${T3}}
      .mi.hl{background:${HL};color:#fff} .mi.hl .k{color:rgba(255,255,255,.8)} .mi.new{box-shadow:inset 0 0 0 2px #f59e0b}
      .mi .tm{color:${T2};width:44px;flex:none;font-variant-numeric:tabular-nums} .mi.hl .tm{color:rgba(255,255,255,.8)} .mi .ap{margin-left:auto;color:${T2};padding-left:12px} .mi.hl .ap{color:rgba(255,255,255,.8)}
      .ms{height:1px;background:${sep};margin:5px 12px} .hint{padding:2px 22px 4px;color:${T2};font-size:11.5px}
      .card{width:360px;border-radius:18px;background:${CARD};box-shadow:0 0 0 1px ${rim},0 14px 34px rgba(0,0,0,${dark ? ".55" : ".16"});padding:16px 16px 14px;font-family:I,system-ui;color:${T};font-weight:400;flex:none;position:relative}
      .card .hd{display:flex;gap:12px;align-items:flex-start} .card .gl{width:24px;height:24px;flex:none;color:${ASK};margin-top:1px}
      .card .tt{font-size:15px;font-weight:600;line-height:1.3} .card .st{font-size:12px;color:${T2};margin-top:3px} .card .x{margin-left:auto;color:${T2};font-size:16px}
      .card .bd{font-size:14px;line-height:1.45;margin:12px 0 0} .card .q{border-left:3px solid ${ASK};padding:2px 0 2px 10px;margin-top:10px;font-size:14px;line-height:1.45}
      .card .q[dir=rtl]{border-left:0;border-right:3px solid ${ASK};padding:2px 10px 2px 0;font-family:"Noto Sans Arabic","Geeza Pro",I,system-ui}
      .card .src{font-size:12.5px;color:${T2};margin-top:10px} .card .src a{color:${ACC};font-weight:500}
      .card .bt{display:flex;gap:8px;justify-content:flex-end;margin-top:14px} .card .b{height:30px;padding:0 13px;border-radius:15px;font-size:13px;font-weight:500;display:inline-flex;align-items:center;gap:5px;background:${BTN};box-shadow:0 0 0 1px ${rim};color:${T}}
      .card .b.p{background:${ACC};color:#fff;box-shadow:none} .card .b small{opacity:.65;font-size:11px}
      .card .drain{position:absolute;left:20px;bottom:5px;width:200px;height:2px;border-radius:1px;background:${T3}}
      .pill{width:300px;height:56px;border-radius:28px;background:${CARD};box-shadow:0 0 0 1px ${rim},0 10px 26px rgba(0,0,0,.25);display:flex;align-items:center;gap:12px;padding:0 14px 0 18px;font-family:I,system-ui;color:${T};flex:none}
      .pill b{font-size:14px;font-weight:600;display:block} .pill small{font-size:11.5px;color:${T2}} .pill .b{margin-left:auto;height:28px;padding:0 12px;border-radius:14px;background:${BTN};box-shadow:0 0 0 1px ${rim};font-size:13px;font-weight:500;display:flex;align-items:center}
      .slab{font:600 15px system-ui;color:#cbd5e1;margin:0 0 8px} img.r{display:block;border-radius:10px}`;
    const glyphAsk = `<svg class="gl" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4.5h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-6.5L8 21v-3.5H5a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2Z"/><path d="M8.5 11l2.4 2.4L15.5 8.8"/></svg>`;
    const glyphQ = `<svg class="gl" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 4.5h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-6.5L8 21v-3.5H5a2 2 0 0 1-2-2v-9a2 2 0 0 1 2-2Z"/><path d="M9.8 9.3a2.2 2.2 0 1 1 3.1 2c-.6.3-.9.7-.9 1.4"/></svg>`;
    const glyphBad = glyphQ.replace('class="gl"', `class="gl" style="color:${RED}"`);
    const keys = `<div class="mi">Start Dictation<span class="k">⌃⌥D</span></div><div class="mi">Translate into English<span class="k">⌃⌥T</span></div><div class="mi">Edit Selection by Voice<span class="k">⌃⌥E</span></div><div class="mi">Ask Assistant<span class="k">⌃⌥A</span></div>`;
    const menu = ({ addLast = false, openNotes = false, recentHl = false, hl = "" } = {}) => `<div class="menu"><div class="mh">Whisper Dictate · Idle</div><div class="ms"></div>${keys}<div class="ms"></div>
      <div class="mi">Copy Last Transcript</div>${addLast ? `<div class="mi new${hl === "add" ? " hl" : ""}">Add Last Dictation to Notes</div>` : ""}<div class="mi sub${recentHl ? " hl" : ""}">Recent Dictations</div><div class="ms"></div>
      <div class="mi sub">Shortcut Mode</div><div class="ms"></div><div class="mi">Open Whisper ASR</div>${openNotes ? `<div class="mi new${hl === "notes" ? " hl" : ""}">Open Notes</div>` : ""}<div class="mi">Settings…<span class="k">⌘,</span></div><div class="ms"></div><div class="mi">Quit Whisper Dictate<span class="k">⌘Q</span></div></div>`;
    const ROWS = [["13:21", "Thanks, I'll send the deck tonight", "Mail"], ["13:02", "Ask Omar about the venue deposit", "Notes"], ["12:40", "Can we move standup to 10?", "Slack"], ["11:58", "git commit -m \"fix retention test\"", "Terminal"], ["11:30", "Remind me to call the bank", "Messages"]];
    const recent = ({ alt = false, hint = false } = {}) => `<div class="menu" style="width:${alt ? 430 : 380}px;margin-top:118px">${ROWS.map(([a, x, c], i) => `<div class="mi${i === 1 ? " hl" : ""}${alt ? " new" : ""}"><span class="tm">${a}</span>${alt ? "Add to Notes: " : ""}${x.length > (alt ? 22 : 30) ? x.slice(0, alt ? 22 : 30) + "…" : x}<span class="ap">${c}</span></div>`).join("")}<div class="ms"></div><div class="mi">Open Dictation History…</div>${hint ? `<div class="hint" style="${alt ? "" : ""}">Hold ⌥ to add a row to Notes</div>` : ""}</div>`;
    const addedPill = `<div class="pill"><div><b>Added to Notes</b><small>Inbox · Personal · 13:02</small></div><span class="b">Open</span></div>`;
    const shot = async (file, title, note, html) => {
      const p = await b.newPage({ viewport: { width: 1400, height: 800 }, deviceScaleFactor: 2 });
      await p.setContent(`<style>${CSS}</style><h1>${title}</h1><div class="note">${theme} · 2× · ${note}</div>${html}`);
      await p.evaluate(() => document.fonts.ready);
      const sw = await p.evaluate(() => document.body.scrollWidth);
      await p.setViewportSize({ width: sw, height: 800 });
      await p.waitForTimeout(200);
      await p.screenshot({ path: path.join(OUT, file), fullPage: true });
      await p.close();
      console.log("wrote", file);
    };
    const realMenu = `<img class="r" style="width:1362px" src="data:image/png;base64,${b64f(`75b-menu-${theme}.png`)}">`;

    if (!ONLY.length || ONLY.includes("13")) {
      await shot(`p79-13-mac-add-to-notes-${theme}.png`, "#79 · 79-13 — Mac menu: send a dictation to Notes (pick one)",
        `CURRENT = the installed app's menu (--render-p75 75b, top) and a facsimile of StatusMenu.swift's idle items (macOS draws the real NSMenu; it can't be captured offscreen). NEW = the same items; only the amber-outlined rows are new. Text goes to the one <b>Inbox</b> note in Personal, appended with the time (owner answer 11). ${CAP}`,
        `<div class="slab">The installed app's render today (75b)</div>${realMenu}<div style="height:22px"></div>
        <div class="row"><div class="col"><div class="lab">CURRENT · Recent Dictations › click copies (#72-4); nothing goes to Notes</div><div class="stage">${menu({ recentHl: true })}${recent()}</div></div>
        <div class="col new"><div class="lab">A (recommended) · “Add Last Dictation to Notes” after Copy Last Transcript → pill “Added to Notes · Open”</div><div class="stage">${menu({ addLast: true, hl: "add" })}<div style="margin-top:140px">${addedPill}</div></div></div>
        <div class="col new"><div class="lab">B · hold ⌥ in Recent Dictations: every row becomes “Add to Notes: …” (click still copies without ⌥)</div><div class="stage">${menu({ recentHl: true })}${recent({ alt: true, hint: true })}</div></div></div>`);
    }
    if (!ONLY.length || ONLY.includes("14")) {
      await shot(`p79-14-mac-open-notes-${theme}.png`, "#79 · 79-14 — Mac menu: Open Notes",
        `Opens <span style="font-family:monospace">&lt;app URL&gt;/#/notes</span> in the browser, like Open Whisper ASR opens the console. CURRENT = facsimile of the built idle menu (StatusMenu.swift). ${CAP}`,
        `<div class="row"><div class="col"><div class="lab">CURRENT · Open Whisper ASR only</div><div class="stage">${menu()}</div></div>
        <div class="col new"><div class="lab">NEW · Open Notes right under Open Whisper ASR</div><div class="stage">${menu({ openNotes: true, hl: "notes" })}</div></div></div>`);
    }
    if (!ONLY.length || ONLY.includes("15")) {
      const card = (g, tt, st, inner, bt) => `<div class="card"><div class="hd">${g}<div><div class="tt">${tt}</div><div class="st">${st}</div></div><span class="x">✕</span></div>${inner}<div class="bt">${bt}</div><div class="drain"></div></div>`;
      const added = card(glyphAsk, "Added to your Inbox note", "“add to my notes …” · 13:02", `<div class="q">Ask Omar about the venue deposit before Friday.</div><div class="src">Inbox · Personal · 7 entries · <a>Open in Notes ↗</a></div>`, `<span class="b">Undo</span><span class="b">Open Note</span><span class="b p">Done ↩</span>`);
      const confirm = card(glyphQ, "Add this to your notes?", "the model picked “add to notes” · expires in 2:00", `<div class="q">The venue deposit is due Friday — ask Omar.</div><div class="src">Goes to Inbox · Personal</div>`, `<span class="b">Cancel <small>esc</small></span><span class="b p">Add ⌘↩</span>`);
      const arabic = card(glyphAsk, "Added to your Inbox note", "<bdi>“أضف إلى ملاحظاتي …”</bdi> · 13:05", `<div class="q" dir="rtl" lang="ar">اتصل بالبنك يوم الأحد بخصوص البطاقة.</div><div class="src">Inbox · Personal · 8 entries · <a>Open in Notes ↗</a></div>`, `<span class="b">Undo</span><span class="b">Open Note</span><span class="b p">Done ↩</span>`);
      const failed = card(glyphBad, "Couldn't add to notes", "gpu-laptop.local has no Notes yet (older Whisper ASR)", `<div class="q">Ask Omar about the venue deposit before Friday.</div><div class="src">Your words are kept — copy them or try again after the update.</div>`, `<span class="b">Try Again</span><span class="b p">Copy ↩</span>`);
      await shot(`p79-15-mac-assistant-add-to-notes-${theme}.png`, "#79 · 79-15 — Assistant key: “add to my notes …” / “note that …” / “أضف إلى ملاحظاتي …”",
        `CURRENT = the installed app's render (--render-p75 pill 10): today there is no notes intent, so the assistant refuses. NEW = #75's answer card (approved 75-4 A) with a new teal check glyph; a pattern match adds at once (Undo for 8 s), a model-picked intent asks first (existing confirm tokens). The text is cleaned up first, then appended to the Inbox note with the time. ${CAP}`,
        `<div class="row"><div class="col"><div class="lab">CURRENT · “add to my notes: ask Omar…” → refused</div><div class="stage"><img class="r" style="width:328px" src="data:image/png;base64,${b64f(`75b-pill-10-refused-${theme}.png`)}"></div></div>
        <div class="col new"><div class="lab">NEW · added (pattern match)</div><div class="stage">${added}</div></div>
        <div class="col new"><div class="lab">NEW · the model picked it → asks first</div><div class="stage">${confirm}</div></div></div>
        <div style="height:26px"></div><div class="row"><div class="col new"><div class="lab">NEW · Arabic</div><div class="stage">${arabic}</div></div>
        <div class="col new"><div class="lab">NEW · the server has no Notes (older version)</div><div class="stage">${failed}</div></div>
        <div class="col new"><div class="lab">NEW · the menu pill after Add Last Dictation (79-13 A)</div><div class="stage">${addedPill}</div></div></div>`);
    }
  }
  await b.close();
})();
