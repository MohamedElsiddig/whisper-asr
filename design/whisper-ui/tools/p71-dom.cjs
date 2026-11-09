/** #71 — dump the System DOM outline (read-only). */
const { chromium, wait, open } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  for (const t of (process.argv[2] || "machine,storage,text,connections").split(",")) {
    const { ctx, p } = await open(b, "light", "desktop", `#/system?tab=${t}`);
    await wait(p, 800);
    console.log("=====", t);
    console.log(await p.evaluate(() => {
      const panel = [...document.querySelectorAll(".stpanel")].find((x) => !x.hidden);
      const out = [];
      const walk = (e, d) => {
        if (d > Number(4)) return;
        const id = e.id ? "#" + e.id : "";
        const cls = typeof e.className === "string" && e.className ? "." + e.className.trim().split(/\s+/).join(".") : "";
        const txt = e.children.length === 0 ? (e.textContent || "").trim().slice(0, 40) : (e.querySelector(":scope > h2,:scope > h3")?.textContent || "");
        out.push("  ".repeat(d) + e.tagName.toLowerCase() + id + cls + (txt ? "  «" + txt + "»" : ""));
        for (const c of e.children) walk(c, d + 1);
      };
      walk(panel, 0);
      return out.filter((l) => !/^\s{8,}/.test(l) || /card|ch\b|kv|models|wrow|access|hist|ak-/.test(l)).slice(0, 160).join("\n");
    }));
    await ctx.close();
  }
  console.log("crumb:", "see Shell");
  await b.close();
})();
