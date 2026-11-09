const { chromium, wait, open } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  const { ctx, p } = await open(b, "light", "desktop", `#/system`);
  await wait(p, 800);
  console.log(await p.evaluate(() => {
    const o = (sel) => { const e = document.querySelector(sel); return e ? e.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").replace(/\/Users\/[^/"<\s]+/g, "/Users/you").slice(0, 2500) : "(none " + sel + ")"; };
    const wk = [...document.querySelectorAll("#stsec-workers > section")][1];
    return ["## hmb", o(".hmcard .hmb"), "## wrow", o("#workers .wlist > li"), "## worker ch", wk.querySelector(".ch").outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, ""),
      "## models children", [...wk.querySelector(".models").children].map((c) => c.tagName + "." + c.className + " «" + c.textContent.trim().slice(0, 50) + "»").join("\n"),
      "## kv dts", [...wk.querySelectorAll(":scope > dl.kv > dt")].map((d) => d.textContent).join(" | "),
      "## dict perms", o("#dict-card dl.kv dd .dperm, #dict-card .perm"),
      "## top", o("header.top, .top"),
    ].join("\n");
  }));
  await ctx.close();
  const x = await open(b, "light", "desktop", `#/system?tab=text`);
  await wait(x.p, 800);
  console.log(await x.p.evaluate(() => ["## tm fbar", document.querySelector("#tmcard .fbar")?.outerHTML.slice(0, 600), "## tmnote", document.querySelector("#tmcard .tmnote")?.outerHTML.slice(0, 600), "## prompts", document.querySelector("#prompts .prompts")?.outerHTML.replace(/<textarea[\s\S]*?<\/textarea>/, "<textarea/>").slice(0, 1800)].join("\n")));
  await b.close();
})();
