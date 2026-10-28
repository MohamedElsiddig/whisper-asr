// B2 end-to-end: add one small real GGUF through the dialog, prove the row, run a clean-up
// on it, then remove it. Uses only the app's own API for the state checks.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const API = "http://host.docker.internal:8010";
const FILE = "qwen2.5-0.5b-instruct-q4_k_m.gguf";
const sleep = (ms)=>new Promise(r=>setTimeout(r,ms));
async function j(url, opts) { const r = await fetch(API+url, opts); const t = await r.text(); let b; try{b=JSON.parse(t)}catch(e){b=t} return {s:r.status, b}; }
(async () => {
  const b = await chromium.launch(); const ctx = await b.newContext({ viewport:{width:1280,height:720}, deviceScaleFactor:1 });
  const p = await ctx.newPage();
  await p.goto(APP+"/#/system?tab=text",{waitUntil:"networkidle"}); await p.waitForSelector("#tmcard"); await p.waitForTimeout(700);
  await p.locator(".cm-add").first().click(); await p.waitForSelector(".cm-dlg");
  await p.getByRole("button",{name:"Continue"}).click(); await p.waitForTimeout(200);
  await p.locator(".cm-dlg input").first().fill("Qwen/Qwen2.5-0.5B-Instruct-GGUF");
  await p.getByRole("button",{name:"Continue"}).click();
  await p.waitForFunction(()=>!!document.querySelector(".cm-files"),null,{timeout:60000}); await p.waitForTimeout(400);
  await p.locator(".cm-file", { hasText: "q4_k_m" }).first().click(); await p.waitForTimeout(200); await p.waitForTimeout(200);
  await p.getByRole("button",{name:"Continue"}).click(); await p.waitForTimeout(400);
  const tick = p.getByRole("checkbox", { name: /I.ll use this model/ });
  await tick.click(); await p.waitForTimeout(300);
  console.log("tick checked:", await tick.isChecked());
  console.log("add button enabled:", await p.getByRole("button",{name:"Add model", exact:true}).isEnabled());
  await p.getByRole("button",{name:"Add model", exact:true}).click();
  let key=null;
  for (let i=0;i<120;i++) {
    const st = await j("/api/textmodel"); const c = st.b.builtin.custom;
    const row = st.b.builtin.models.find(m=>m.custom && m.key.includes("q4_k_m"));
    if (row) { key = row.key; if (row.installed) { console.log("installed after", i*2, "s", JSON.stringify({key, label:row.label, disk:row.disk_mb, arch:row.arch, installed:row.installed})); break; }
      if (i%5===0) console.log("download:", row.download && row.download.status, row.download && row.download.bytes, "/", row.download && row.download.total); }
    await sleep(2000);
  }
  const addedVisible = await p.locator("text=/Added —/").count();
  console.log("Added line:", addedVisible>0);
  await p.locator("#tmcard").screenshot({ path: "/work/review-out/b2/e2e-row-light.png" });
  const st = await j("/api/textmodel");
  console.log("saved model unchanged:", st.b.builtin_model ?? st.b.builtin.model, "custom models:", st.b.builtin.custom.models, "used_mb:", st.b.builtin.custom.used_mb);
  await b.close();
  require("fs").writeFileSync("/tmp/b2key", key||"");
})().catch(e=>{console.error(e);process.exit(1)});
