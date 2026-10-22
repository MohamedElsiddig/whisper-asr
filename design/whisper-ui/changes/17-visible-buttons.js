(() => {
  const s = document.createElement("style"); s.textContent = __CSS__; document.head.appendChild(s);
  // "+ Add worker" / "+ Add custom" links -> dashed add buttons
  document.querySelectorAll("a, button").forEach((e) => { if (/^\s*\+\s*Add (worker|custom)/i.test(e.textContent)) e.classList.add("addbtn-proposal"); });
  // Settings Save: primary when there is something to save, otherwise a quiet "Saved" state
  document.querySelectorAll("section.card").forEach((c) => { const h = c.querySelector("h2, h3"); if (h && /Settings/.test(h.textContent)) { const b = [...c.querySelectorAll("button")].find((x) => /^\s*Save\s*$/.test(x.textContent)); if (b && b.disabled) { b.textContent = "✓ Saved"; } else if (b) b.classList.add("primary"); } });
  return "ok";
})();
