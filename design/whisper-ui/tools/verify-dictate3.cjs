const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const API="http://host.docker.internal:8010";
(async()=>{
  await fetch(API+"/api/dictate/actions",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({action:"set_shortcuts",mode:"hold"})});
  await new Promise(r=>setTimeout(r,9000));
  const d0=await (await fetch(API+"/api/dictate")).json();
  console.log("mode:",d0.shortcut_mode,"chords:",JSON.stringify(d0.shortcuts),"listener:",d0.listener.state);
  const b=await chromium.launch(); const p=await (await b.newContext({viewport:{width:1280,height:900}})).newPage();
  await p.goto(API.replace("http://host.docker.internal","http://host.docker.internal")+"/#/system?tab=this",{waitUntil:"networkidle"});
  await p.waitForTimeout(1200);
  const card=await p.locator(".dict").innerText();
  console.log("card shows chords:", /Meta\+Shift\+E/.test(card), /Not set/i.test(card)?"NOT SET PRESENT":"no Not set", "mode row:", /Hold|Press/.test(card));
  const dd = p.locator(".dict dl").first().locator("dd").first();
  await dd.getByRole("button",{name:/Change/}).click(); await p.waitForTimeout(300);
  await p.locator(".recbox").waitFor();
  await p.keyboard.down("Meta"); await p.keyboard.down("Shift"); await p.keyboard.press("R"); await p.keyboard.up("Shift"); await p.keyboard.up("Meta");
  await p.waitForTimeout(300); await dd.getByRole("button",{name:"Apply"}).click();
  let saved=false;
  for (let i=0;i<12;i++){ await p.waitForTimeout(1000); const t=(await dd.innerText()).replace(/\n+/g," | "); if(/Meta\+Shift\+R/.test(t) && !/Apply/.test(t)){ saved=true; console.log("saved in hold after",i+1,"s:",t); break; } }
  console.log("confirmed in hold:", saved);
  const d1=await (await fetch(API+"/api/dictate")).json();
  console.log("api after:",JSON.stringify(d1.shortcuts),d1.shortcut_mode);
  await p.reload({waitUntil:"networkidle"}); await p.waitForTimeout(1200);
  const after=await p.locator(".dict dl").first().innerText();
  console.log("reload shows:", after.replace(/\n+/g," | ").slice(0,80));
  await b.close();
})().catch(e=>{console.error(e.message);process.exit(1)});
