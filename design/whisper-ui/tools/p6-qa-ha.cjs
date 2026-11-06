const { chromium } = require(process.env.PLAYWRIGHT || "playwright"); const path=require("path");
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1400,height:1000}});
await p.goto("http://host.docker.internal:9100/#/system?tab=connections");await p.waitForTimeout(2500);
const btns=await p.getByRole("button").allInnerTexts();console.log("buttons",JSON.stringify(btns.filter(t=>/add|listener|new|speak|assist/i.test(t))));
for (const re of [/Add (a )?(listener|assistant)/i,/Add/i]) { const l=p.getByRole("button",{name:re}); if(await l.count()){await l.first().click().catch(()=>{});await p.waitForTimeout(800);break;} }
const sels=await p.evaluate(()=>[...document.querySelectorAll("select")].map(s=>[...s.options].map(o=>o.textContent.trim())));console.log("selects",JSON.stringify(sels));
await p.screenshot({path:path.resolve(__dirname,"../review-out/p6-qa/desktop-07-ha-picker.png")});await b.close();})();
