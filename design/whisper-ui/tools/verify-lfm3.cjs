const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const APP="http://host.docker.internal:8010";
(async()=>{
  const b=await chromium.launch();
  for (const [n,w,h] of [["2560",1280,900],["390",390,844]]) {
    const ctx=await b.newContext({viewport:{width:w,height:h},deviceScaleFactor:2}); const p=await ctx.newPage();
    await p.goto(APP+"/#/system?tab=text",{waitUntil:"networkidle"}); await p.waitForSelector("#tmcard"); await p.waitForTimeout(700);
    await p.locator(".cm-add").first().click(); await p.waitForSelector(".cm-dlg");
    await p.getByRole("button",{name:"Continue"}).click(); await p.waitForTimeout(200);
    await p.locator(".cm-dlg input").first().fill("LiquidAI/LFM3-1.7B-GGUF");
    await p.getByRole("button",{name:"Continue"}).click();
    await p.waitForFunction(()=>!!document.querySelector(".cm-files"),null,{timeout:60000}); await p.waitForTimeout(600);
    const note = await p.locator(".cm-note").first().innerText().catch(()=>"NO NOTE");
    const rows = await p.locator(".cm-file").count();
    const disabled = await p.locator(".cm-file input:disabled").count();
    const cont = await p.getByRole("button",{name:"Continue"}).isEnabled().catch(()=>"n/a");
    console.log(n,w,{rows,disabled,continueEnabled:cont,note:note.replace(/\n+/g," | ").slice(0,220)});
    await p.locator(".cm-dlg").screenshot({path:`/work/review-out/dictate-fix/lfm3-${n}.png`});
    if (n==="390") {
      await p.getByRole("button",{name:/Try Qwen2.5 0.5B/}).click(); await p.waitForTimeout(500);
      const val = await p.locator(".cm-dlg input").first().inputValue();
      console.log("try-example field:", val, "h4:", await p.locator(".cm-dlg h4").first().innerText());
    }
    await ctx.close();
  }
  await b.close();
})().catch(e=>{console.error(e.message);process.exit(1)});
