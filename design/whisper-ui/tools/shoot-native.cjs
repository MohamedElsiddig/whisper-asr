const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const fs=require("fs"),path=require("path");
const OUT=path.join(__dirname,"..","review-out","native"); const APP="http://host.docker.internal:8010";
(async()=>{fs.mkdirSync(OUT,{recursive:true}); const b=await chromium.launch();
for (const [n,w,h] of [["390",390,844],["820",820,1180]]) for (const [rn,p] of [["history","/#/history"],["system","/#/system?tab=this"],["wording","/#/system?tab=text"]]) {
  const ctx=await b.newContext({viewport:{width:w,height:h},deviceScaleFactor:2,hasTouch:true});
  const pg=await ctx.newPage(); await pg.goto(APP+p,{waitUntil:"networkidle"}); await pg.waitForTimeout(700);
  await pg.screenshot({path:path.join(OUT,`${rn}-${n}.png`)}); await ctx.close();
}
await b.close(); console.log("done");})();
