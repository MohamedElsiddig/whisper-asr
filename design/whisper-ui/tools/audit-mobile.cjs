const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP = process.env.APP_URL || "http://host.docker.internal:8010";
const JOB = process.env.JOB;
const routes = [["transcribe","/#/"],["history","/#/history"],["system","/#/system?tab=this"],["wording","/#/system?tab=text"],["job","/#/job/"+JOB]];
const sizes = [["390",390,844],["ipad",820,1180],["ipad-pro",1024,1366]];
(async () => {
  const b = await chromium.launch();
  for (const [name,w,h] of sizes) {
    for (const [rn,path] of routes) {
      const ctx = await b.newContext({ viewport:{width:w,height:h} });
      const p = await ctx.newPage();
      await p.goto(APP+path,{waitUntil:"networkidle"});
      await p.waitForTimeout(600);
      const m = await p.evaluate(() => {
        const de = document.documentElement;
        const small = [...document.querySelectorAll("button, a, [role=tab], input[type=checkbox]")]
          .filter((e) => { const r = e.getBoundingClientRect(); return r.width>0 && r.height>0 && (r.height<40 || r.width<40); })
          .slice(0,6).map((e) => (e.textContent||e.getAttribute("aria-label")||e.tagName).trim().slice(0,24)+":"+Math.round(e.getBoundingClientRect().width)+"x"+Math.round(e.getBoundingClientRect().height));
        return { scrollW: de.scrollWidth, clientW: de.clientWidth, small, dvh: CSS.supports("height","100dvh") };
      });
      console.log(name, rn, JSON.stringify(m));
      await ctx.close();
    }
  }
  await b.close();
})();
