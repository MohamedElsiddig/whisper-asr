(() => { const bs = [...document.querySelectorAll("button")];
  bs.find((b) => /Mic \+ call audio/.test(b.textContent))?.click();
  const sw = document.querySelector('[role=switch]'); if (sw && sw.getAttribute("aria-checked") !== "true") sw.click();
  return "pre ok"; })();
