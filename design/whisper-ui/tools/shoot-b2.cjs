// B2 dialog capture — inspect only (never presses "Add model"), no settings are written.
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs = require("fs"); const path = require("path");
const OUT = path.join(__dirname, "..", "review-out", "b2");
const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const REPO = "Qwen/Qwen2.5-0.5B-Instruct-GGUF";
(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const b = await chromium.launch();
  for (const theme of ["light","dark"]) for (const [name,w,h] of [["2560",1280,720],["390",390,844]]) {
    const ctx = await b.newContext({ viewport:{width:w,height:h}, deviceScaleFactor:2 });
    await ctx.addInitScript((t)=>{try{localStorage.setItem("theme",t)}catch(e){}}, theme);
    const p = await ctx.newPage();
    await p.goto(APP+"/#/system?tab=text",{waitUntil:"networkidle"});
    await p.waitForSelector("#tmcard"); await p.waitForTimeout(700);
    await p.getByRole("button",{name:/Add model/}).first().click();
    await p.waitForSelector(".cm-dlg"); await p.waitForTimeout(400);
    const shot = async (what) => { await p.locator(".cm-dlg").screenshot({path:path.join(OUT,`dialog-${what}-${name}-${theme}.png`)}); };
    await shot("step1");
    await p.getByRole("button",{name:"Continue"}).click();   // step 1 -> 2
    await p.waitForTimeout(300);
    const fld = p.locator(".cm-dlg input").first();
    await fld.fill(REPO);
    await p.getByRole("button",{name:"Continue"}).click();
    await p.waitForFunction(() => !!document.querySelector(".cm-files") || !!document.querySelector(".li-err"), null, {timeout:60000});
    await p.waitForTimeout(600); await shot("step2");
    if (await p.locator(".cm-files").count()) {
      await shot("step3");
      await p.getByRole("button",{name:"Continue"}).click();
      await p.waitForTimeout(500); await shot("step4");
      const m = await p.evaluate(() => {
        const dlg = document.querySelector(".cm-dlg"), lb = dlg.querySelector(".lb"), lf = dlg.querySelector(".lf");
        const de = document.documentElement;
        const lfr = lf.getBoundingClientRect(), dr = dlg.getBoundingClientRect();
        return { scrollW: de.scrollWidth, clientW: de.clientWidth, pageOverflow: de.scrollWidth>de.clientWidth,
                 bodyScrolls: lb.scrollHeight > lb.clientHeight + 1,
                 footerVisible: lfr.bottom <= dr.bottom + 1 && lfr.top >= dr.top - 1,
                 dlgW: Math.round(dr.width), dlgH: Math.round(dr.height),
                 fileRows: [...dlg.querySelectorAll(".cm-file")].slice(0,3).map(e=>Math.round(e.getBoundingClientRect().height)) };
      });
      console.log(theme,name,JSON.stringify(m));
    }
    await p.keyboard.press("Escape"); await p.waitForTimeout(200);
    await ctx.close();
  }
  await b.close(); console.log("done");
})().catch(e=>{console.error(e);process.exit(1)});
