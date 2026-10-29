const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP="http://host.docker.internal:8010";
(async()=>{
  const b=await chromium.launch(); const ctx=await b.newContext({viewport:{width:1280,height:900}}); const p=await ctx.newPage();
  await p.goto(APP+"/#/system?tab=this",{waitUntil:"networkidle"}); await p.waitForTimeout(1200);
  const card = p.locator(".dict");
  console.log("CARD:", (await card.innerText()).replace(/\n+/g," | ").slice(0,400));
  // Change the Dictate chord
  const drow = card.locator("dl > dt", { hasText: "Dictate" }).first();
  const dd = drow.locator("xpath=following-sibling::dd[1]");
  console.log("dictate row before:", (await dd.innerText()).trim());
  await dd.getByRole("button",{name:/Change/}).first().click();
  await p.waitForTimeout(300);
  const rec = dd.locator(".recbox"); await rec.waitFor();
  await p.keyboard.down("Meta"); await p.keyboard.down("Shift"); await p.keyboard.press("D"); await p.keyboard.up("Shift"); await p.keyboard.up("Meta");
  await p.waitForTimeout(400);
  console.log("draft row:", (await dd.innerText()).replace(/\n+/g," | ").slice(0,160));
  await dd.getByRole("button",{name:"Apply"}).click();
  let ok=false;
  for (let i=0;i<30;i++){ const t=await dd.innerText(); if(/Meta\+Shift\+D/.test(t) && !/refreshing/i.test(t)){ ok=true; console.log("after apply:", t.replace(/\n+/g," | ").slice(0,160)); break;} await p.waitForTimeout(500); }
  console.log("confirmed without refreshing:", ok);
  await p.reload({waitUntil:"networkidle"}); await p.waitForTimeout(1200);
  const after=(await p.locator(".dict dl").innerText()).replace(/\n+/g," | ").slice(0,200);
  console.log("after reload:", after);
  await p.screenshot({path:"/work/review-out/dictate-fix/card-after.png", fullPage:false});
  await b.close();
})().catch(e=>{console.error(e.message);process.exit(1)});
