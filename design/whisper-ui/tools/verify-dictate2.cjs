const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
(async()=>{
  const b=await chromium.launch(); const p=await (await b.newContext({viewport:{width:1280,height:900}})).newPage();
  await p.goto("http://host.docker.internal:8010/#/system?tab=this",{waitUntil:"networkidle"}); await p.waitForTimeout(1000);
  const dd = p.locator(".dict dl").first().locator("dd").first();
  console.log("start:", (await dd.innerText()).replace(/\n+/g," | "));
  await dd.getByRole("button",{name:/Change/}).click(); await p.waitForTimeout(300);
  await p.locator(".recbox").waitFor();
  await p.keyboard.down("Meta"); await p.keyboard.down("Shift"); await p.keyboard.press("E"); await p.keyboard.up("Shift"); await p.keyboard.up("Meta");
  await p.waitForTimeout(300);
  await dd.getByRole("button",{name:"Apply"}).click();
  for (let i=0;i<14;i++){ await p.waitForTimeout(1000); const t=(await dd.innerText()).replace(/\n+/g," | "); console.log(i+1+"s", t.slice(0,120)); if(!/Apply/.test(t)) break; }
  await b.close();
})().catch(e=>{console.error(e.message)});
