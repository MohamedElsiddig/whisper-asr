// Crop two sections of the #60 sheet for a visual check (raw/, not a deliverable).
const { chromium, path, ROOT, wait } = require("./p52-lib.cjs");
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 2560, height: 1440 } });
  await p.goto("file://" + path.join(ROOT, "mockups/p60-tts.html") + "?theme=dark"); await wait(p, 600);
  for (const id of ["s60b", "s60d"]) await p.locator("#" + id).screenshot({ path: path.join(ROOT, `review-out/p60-tts/raw/sheet-${id}-dark.png`) });
  await b.close();
})();
