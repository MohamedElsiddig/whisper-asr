(() => { const s = document.createElement("style"); s.textContent = `
  :root { --btn-border: #838b9b !important; }
  @media (prefers-color-scheme: dark) { :root:not([data-theme=light]) { --btn-border: #646e83 !important; } }
  :root[data-theme=dark] { --btn-border: #646e83 !important; }
  .btn.danger, .btn.ghost.danger { border-color: color-mix(in srgb, var(--red) 70%, var(--btn-border)) !important; }
  .mp-field, .picker, [role=combobox] { border-color: var(--btn-border) !important; }`;
  document.head.appendChild(s); return "ok"; })();
