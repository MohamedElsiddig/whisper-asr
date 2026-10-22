// Change 13: Documents panel. One card per document (Open + PDF), real document title, short "Saved to" path, Regenerate.
(() => {
  const panel = document.querySelector(".docs"); if (!panel) return "no panel";
  const links = [...panel.querySelectorAll(".files a")];
  const via = (panel.querySelector(".dh span")?.textContent || "").replace(/^·\s*/, "");
  const path = panel.querySelector(".path")?.textContent || "";
  const short = path.replace(/^\/Users\/[^/]+/, "~");
  const docs = {};
  for (const a of links) {
    const label = a.querySelector("span").textContent, fmt = a.querySelector("em").textContent.toLowerCase();
    const file = a.getAttribute("title") || "";
    (docs[label] ||= { label, file }); docs[label][fmt] = a.getAttribute("href");
  }
  const nice = (f) => f.replace(/\.(html|pdf)$/i, "").replace(/-System-Requirements$/, "").replace(/^Conversation-(\d{4})-(\d{2})-(\d{2})-EN$/, (_, y, m, d) => "Conversation · " + new Date(+y, +m - 1, +d).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })).replace(/^Meeting-Notes-\d{4}-\d{2}-\d{2}-/, "").replace(/-/g, " ");
  const icon = (d) => `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${d}"/></svg>`;
  const DOC = "M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8zM14 3v5h5M9 13h6M9 17h6";
  const TR = "M4 5h8M8 3v2m2.5 0C9.6 9 7.6 11.6 5 13m2-4c1 1.8 2.6 3.2 4.5 4M13 21l4-10 4 10m-6.8-3.5h5.6";
  const DL = "M12 4v11m-4-4 4 4 4-4M5 20h14";
  const OPEN = "M14 4h6v6m0-6-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5";
  const cards = Object.values(docs).map((d) => {
    const tr = /translation/i.test(d.label);
    return `<div class="dcard ${tr ? "tr" : "rq"}">
      <div class="dico">${icon(tr ? TR : DOC)}</div>
      <div class="dtxt"><div class="dlab">${d.label}</div><div class="dtit" title="${d.file}">${nice(d.file)}</div></div>
      <div class="dact">
        <a class="btn sm primary-soft" href="${d.html}" target="_blank" rel="noopener">${icon(OPEN)}Open</a>
        <a class="btn sm" href="${d.pdf}" download>${icon(DL)}PDF</a>
      </div></div>`;
  }).join("");
  panel.className = "docs v2";
  panel.innerHTML = `
    <div class="dhead">
      <div class="dstat"><span class="okdot"></span><b>Documents ready</b><span class="muted">· 2 min ago · ${via}</span></div>
      <button class="btn sm ghost" type="button">↻ Regenerate</button>
    </div>
    <div class="dgrid">${cards}</div>
    <div class="dsaved"><span class="muted">Saved to</span> <code title="${path}">${short}</code>
      <button class="btn sm ghost" type="button">Copy path</button></div>`;
  const css = document.createElement("style");
  css.textContent = `
  .docs.v2{padding:14px 16px;border:1px solid var(--border);border-radius:12px;background:var(--surface)}
  .docs.v2 .dhead{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:12px}
  .docs.v2 .dstat{display:block;font-size:14px;line-height:1.5;min-width:0}.docs.v2 .dstat .okdot{display:inline-block;margin-right:8px;vertical-align:1px}
  .docs.v2 .okdot{width:8px;height:8px;border-radius:50%;background:var(--green)}
  .docs.v2 .muted{color:var(--muted);font-weight:400}
  .docs.v2 .dgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:12px}
  .docs.v2 .dcard{display:flex;align-items:center;gap:14px;padding:14px 16px;border:1px solid var(--border);border-radius:10px;background:var(--inset)}
  .docs.v2,.docs.v2 .dgrid,.docs.v2 .dcard{min-width:0;max-width:100%;box-sizing:border-box}
  .docs.v2 .dico{flex:none;width:40px;height:40px;border-radius:10px;display:grid;place-items:center;background:var(--primary-soft);color:var(--primary)}
  .docs.v2 .dcard.tr .dico{background:color-mix(in srgb,#7c3aed 14%,transparent);color:#7c3aed}
  .docs.v2 .dtxt{flex:1;min-width:0}
  .docs.v2 .dlab{font-size:14px;font-weight:600;color:var(--text)}
  .docs.v2 .dtit{font-size:12.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:2px}
  .docs.v2 .dact{display:flex;gap:8px;flex:none}
  .docs.v2 .dact .btn svg{width:14px;height:14px;margin-right:6px;vertical-align:-2px}
  .docs.v2 .primary-soft{background:var(--primary);color:var(--on-primary);border-color:var(--primary)}
  .docs.v2 .dsaved{display:flex;align-items:center;gap:8px;margin-top:12px;font-size:12.5px;min-width:0}
  .docs.v2 .dsaved code{font-family:var(--mono, ui-monospace);font-size:12px;color:var(--text-2);background:var(--inset);padding:3px 8px;border-radius:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
  @media (max-width:640px){.docs.v2{padding:12px}.docs.v2 .dhead{flex-direction:column;align-items:flex-start;gap:8px}.docs.v2 .dsaved{flex-wrap:wrap}.docs.v2 .dcard{flex-wrap:wrap}.docs.v2 .dact{width:100%}.docs.v2 .dact .btn{flex:1;justify-content:center;height:40px}.docs.v2 .dgrid{grid-template-columns:1fr}}`;
  document.head.appendChild(css);
  return "ok";
})();
