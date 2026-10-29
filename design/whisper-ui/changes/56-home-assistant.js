/**
 * #56 Home Assistant (Wyoming) — PROPOSED, review only. Not imported by the app.
 * One renderer for every state, used two ways:
 *   1. injected on the real System page by tools/p56-review.cjs (window.__S52 = { state, mac })
 *   2. inlined into mockups/p56-home-assistant.html (window.__P56_SHEET = true; call P56.card(state, opts))
 *
 * Reuses shipped classes: .card .ch .end .note .pill(.ok/.warn/.bad/.neutral) .dot .btn(.sm/.primary/.ghost/.danger/.addbtn)
 * .tw table.dt .kv .tmnote .sempty .hint.top .subh .chip .fl .field .sel .seg .sw2 .chk .radio .wtest .tres .link .tag .ktag
 * New CSS is scoped to .ha (prefix p56-) and reflows on the card's own width (@container syscard), like every System card.
 *
 * All data is [sample]: HA Pi 192.168.1.60, laptop 192.168.1.50 / gpu-laptop, migration range 10310–10319.
 *
 * States: tab · empty · list · form · form-errors · engine-ar · security · test · howto · requests · errors · mac
 *         proxy · proxy-errors · proxy-off (56n, approved) · proxy3 · proxy3-err (56n3, proposed)
 */
(function () {
  const P = (window.P56 = window.P56 || {});

  P.css = `
.ha .p56-x{margin:12px 13px 0}
.ha .tmnote.p56-amber{background:var(--amber-soft);border-color:color-mix(in srgb,var(--amber) 35%,var(--border))}
.ha .tmnote.p56-amber>svg{color:var(--amber)}
.ha .tmnote.p56-red{background:var(--red-soft);border-color:color-mix(in srgb,var(--red) 40%,var(--border))}
.ha .tmnote.p56-red>svg{color:var(--red)}
.ha .tmnote .p56-tx{flex:1;min-width:0}
.ha .tmnote .p56-tx>span{display:block;color:var(--text-2)}
.ha .p56-code{margin:8px 0 0;display:flex;align-items:flex-start;gap:8px;flex-wrap:wrap}
.ha .p56-code pre{flex:1 1 320px;min-width:0;margin:0;padding:8px 10px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--surface);font:12px/1.6 var(--mono);color:var(--text-2);white-space:pre-wrap;overflow-wrap:anywhere;font-feature-settings:normal}
.ha .sempty .p56-pre{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:16px}
.ha .sempty .p56-pre .btn{height:36px}
.ha .sempty .p56-pre .btn small{font:500 11.5px var(--mono);color:var(--muted);font-feature-settings:normal}
.ha table.p56-lt{min-width:1320px}
.ha table.dt td{height:52px}
.ha table.dt td.p56-nm b{font-size:13px;font-weight:600}
.ha table.dt td small,.ha .p56-sm{display:block;font:11px var(--mono);color:var(--faint);margin-top:2px;font-feature-settings:normal;white-space:nowrap}
.ha .p56-port{font:600 12.5px var(--mono);color:var(--text);font-feature-settings:normal}
.ha .p56-acts{display:flex;gap:6px;justify-content:flex-end;align-items:center}
.ha .p56-acts .btn[aria-expanded=true] svg{transform:rotate(180deg)}
.ha .p56-acts .btn svg{width:12px;height:12px}
.ha .chip.p56-any{background:var(--red-soft);border-color:color-mix(in srgb,var(--red) 45%,var(--border));color:var(--red);font-weight:600}
.ha .chip.p56-unk{background:var(--amber-soft);border-color:color-mix(in srgb,var(--amber) 40%,var(--border));color:var(--amber)}
.ha .pill svg{width:11px;height:11px;flex:none}
.ha tr.p56-sub>td{height:auto;padding:0 13px 12px;white-space:normal;border-bottom:1px solid var(--row)}
.ha tr.p56-main.p56-hasSub>td{border-bottom:0}
.ha .p56-why{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:9px 12px;border-radius:var(--r-ctl);font-size:12.5px;color:var(--text-2)}
.ha .p56-why.red{background:var(--red-soft)} .ha .p56-why.amber{background:var(--amber-soft)}
.ha .p56-why b{color:var(--text)} .ha .p56-why .sp{flex:1}
.ha .p56-why svg{width:14px;height:14px;flex:none}
.ha .p56-why.red>svg{color:var(--red)} .ha .p56-why.amber>svg{color:var(--amber)}
.ha .wtest.p56-t{margin:0;display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-weight:500;color:var(--text-2)}
.ha .wtest.p56-t .tres{display:inline-flex;align-items:center;gap:5px}
.ha .wtest.p56-t .tres svg{width:13px;height:13px}
.ha .wtest.p56-t q{color:var(--text)}
.ha .p56-det{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr);gap:14px;padding:12px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--inset)}
.ha .p56-det .subh{margin:0 0 8px}
.ha .p56-steps{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:9px;counter-reset:s}
.ha .p56-steps li{display:flex;gap:9px;align-items:flex-start;font-size:12.5px;color:var(--text-2);counter-increment:s}
.ha .p56-steps li:before{content:counter(s);flex:none;width:20px;height:20px;border-radius:50%;background:var(--surface);border:1px solid var(--border-strong);display:grid;place-items:center;font:600 11px var(--sans);color:var(--text)}
.ha .p56-steps b{color:var(--text);font-weight:600}
.ha .p56-cp{display:inline-flex;align-items:center;gap:6px;margin:4px 10px 0 0}
.ha .p56-cp code{display:inline-flex;align-items:center;height:28px;padding:0 9px;border:1px solid var(--border);border-radius:var(--r-chip);background:var(--surface);font:600 12.5px var(--mono);color:var(--text);font-feature-settings:normal}
.ha .p56-cp .lab{font-size:11.5px;color:var(--muted);font-weight:600}
.ha .p56-det .hint{padding:8px 0 0}
.ha .p56-det td.p56-gpu{font-size:12px;color:var(--text-2)}
.ha .p56-det table.dt{min-width:760px;background:var(--surface);border:1px solid var(--border);border-radius:var(--r-ctl)}
.ha .p56-det table.dt td{height:34px}
.ha .p56-det .tw{border-radius:var(--r-ctl)}
.ha .p56-det td.p56-txt{white-space:normal;color:var(--text);max-width:320px}
.ha .p56-det .p56-none{padding:18px 12px;border:1px dashed var(--border-strong);border-radius:var(--r-ctl);font-size:12.5px;color:var(--muted);text-align:center;background:var(--surface)}
.ha .p56-fb{display:inline-flex;height:17px;align-items:center;padding:0 6px;margin-left:6px;border-radius:var(--r-pill);background:var(--amber-soft);color:var(--amber);font-size:10px;font-weight:600}
/* form = the shipped .wform box */
.ha .wform.p56-form{margin:12px 13px 13px;grid-template-columns:repeat(3,minmax(0,1fr))}
.ha .p56-form .p56-h{grid-column:1/-1;display:flex;align-items:center;gap:10px;margin:-2px 0 2px}
.ha .p56-form .p56-h h3{margin:0;font-size:13px;font-weight:600}
.ha .p56-form .p56-wide{grid-column:1/-1}
.ha .p56-form .fl .ferr{font-size:12px;color:var(--red);font-weight:500;display:flex;gap:5px;align-items:flex-start}
.ha .p56-form .fl .ferr svg{width:13px;height:13px;flex:none;margin-top:2px}
.ha .p56-form .fl .fh{font-size:11.5px;color:var(--muted)}
.ha .p56-form .field.bad{border-color:var(--red);box-shadow:0 0 0 3px var(--red-soft)}
.ha .p56-eng{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.ha .p56-eng label{position:relative;display:flex;flex-direction:column;gap:3px;padding:10px 12px 10px 34px;min-height:58px;border:1px solid var(--btn-border);border-radius:var(--r-ctl);background:var(--surface);cursor:pointer}
.ha .p56-eng input{position:absolute;left:12px;top:12px;width:15px;height:15px;margin:0;accent-color:var(--primary)}
.ha .p56-eng label.on{border-color:var(--primary);box-shadow:0 0 0 1px var(--primary) inset;background:var(--primary-soft)}
.ha .p56-eng label.off{background:var(--inset);border-color:var(--border);border-style:dashed;cursor:not-allowed}
.ha .p56-eng label.off b,.ha .p56-eng label.off .p56-d{color:var(--faint)}
.ha .p56-eng b{font-size:13px;font-weight:600;display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.ha .p56-eng .p56-d{font-size:11.5px;color:var(--muted)}
.ha .p56-eng .p56-d.bad{color:var(--red);font-weight:500}
.ha .tag.p56-en{background:var(--inset);border:1px solid var(--border-strong);color:var(--text-2);margin-left:0}
.ha .tag.p56-opt{background:transparent;border:1px solid var(--border);color:var(--muted);margin-left:0}
.ha .p56-allow{display:flex;align-items:center;gap:6px;flex-wrap:wrap;min-height:32px}
.ha .p56-allow .chip{height:26px;font-size:12px;padding:0 4px 0 8px;gap:4px}
.ha .p56-allow .chip button{width:20px;height:20px;border:0;background:none;color:var(--muted);cursor:pointer;border-radius:4px;display:grid;place-items:center;padding:0}
.ha .p56-allow .chip button svg{width:11px;height:11px}
.ha .p56-allow .field{flex:1 1 220px;max-width:300px}
.ha .p56-gh{margin:2px 0 0;padding:0;list-style:none;display:flex;flex-direction:column;gap:2px;font-size:11.5px;color:var(--muted)}
.ha .p56-gh b{color:var(--text-2);font-weight:600;margin-right:4px}
.ha .p56-gnone{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:8px 10px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--surface);font-size:12.5px;color:var(--text-2)}
.ha .p56-gnone>svg{color:var(--muted)}
.ha .p56-gnone .seg{margin-left:auto}
.ha .p56-allow .lab small{font-size:11px}
.ha .p56-checks{display:flex;flex-direction:column;gap:8px}
.ha .p56-checks .chk{margin-left:0;align-items:flex-start}
.ha .p56-checks .chk input{margin-top:1px}
.ha .p56-checks .chk small{display:block;color:var(--muted);font-size:11.5px}
.ha .p56-checks .chk.any span b{color:var(--red)}
.ha .p56-fbar{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;align-items:center;padding-top:4px;border-top:1px solid var(--border);margin-top:2px;padding-top:12px}
.ha .p56-fbar .sp{flex:1;font-size:12px;color:var(--muted)}

.ha .p56-errs{display:flex;flex-direction:column;gap:8px;margin:12px 13px 2px}
.ha .p56-pkv dd .sub{color:var(--muted)}
.ha .p56-key{display:inline-flex;align-items:center;height:28px;padding:0 9px;border:1px solid var(--border);border-radius:var(--r-chip);background:var(--inset);font:600 12.5px var(--mono);color:var(--text-2);font-feature-settings:normal}
.ha .p56-key.full{background:var(--surface);border-color:var(--primary-soft-border);color:var(--text)}
.ha .p56-once{display:inline-flex;align-items:center;gap:5px;font-size:12px;color:var(--amber);font-weight:600}
.ha .p56-once svg{width:13px;height:13px}
.ha .p56-pkv dd.block code{font:11.5px var(--mono);color:var(--text-2);font-feature-settings:normal}
.ha .p56-ro{font:12px var(--mono);color:var(--muted);font-feature-settings:normal}
.ha .p56-model{gap:8px 16px}
.ha .p56-model .sel{min-width:240px}
.ha .p56-pkv .fl .ferr{font-size:12px;color:var(--red);font-weight:500;display:flex;gap:5px}
.ha .p56-pkv .fl .ferr svg{width:13px;height:13px;flex:none;margin-top:2px}
.ha .p56-pkv .field.bad{border-color:var(--red);box-shadow:0 0 0 3px var(--red-soft)}
.ha .p56-pkv .field{height:30px}
.ha .p56-pfoot{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.4fr);gap:14px;margin:0 13px 13px;padding:12px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--inset)}
.ha .p56-pfoot .subh{margin:0 0 8px}
.ha .p56-pfoot table.dt{min-width:560px;background:var(--surface);border:1px solid var(--border);border-radius:var(--r-ctl)}
.ha .p56-pfoot table.dt td{height:34px}
.ha .p56-pfoot td.p56-txt{white-space:normal;color:var(--text)}
.ha .p56-pkv dd.p56-sw>.sub{flex-basis:100%;margin-left:42px;margin-top:-4px}
.ha .p56-pkv dd.p56-sw>.sub.p56-inl{flex-basis:auto;margin:0}
.ha .p56-pkv dd.block .p56-also{display:block;margin-top:3px;color:var(--text-2)}
.ha .p56-tokl{flex-basis:100%;display:flex;gap:8px;flex-wrap:wrap;color:var(--text-2)}
.ha .p56-tokl b{font-weight:600;color:var(--text)}
.ha .tag.p56-mcp{background:var(--inset);border:1px solid var(--border-strong);color:var(--text-2);margin-left:6px;white-space:nowrap}
.ha .p56-be{display:block;margin:2px 0 8px;font-size:12.5px;color:var(--text-2)}
.ha .p56-be b{color:var(--text);font-weight:600}

.ha .p56-net{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 12px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--inset);font-size:12.5px;color:var(--text-2)}
.ha .p56-net>svg{flex:none;color:var(--muted)}
.ha .p56-net .p56-tx b{display:block;color:var(--text);font-weight:600}
.ha .p56-net.lan{background:var(--amber-soft);border-color:color-mix(in srgb,var(--amber) 35%,var(--border))}
.ha .p56-net.lan>svg{color:var(--amber)}
.ha .p56-nb{display:flex;gap:6px;flex-wrap:wrap;margin-left:auto}
.ha .p56-np{margin-top:8px;padding:14px;border:1px solid var(--border);border-radius:var(--r-ctl);background:var(--surface)}
.ha .p56-np h3{margin:0 0 10px;font-size:13px;font-weight:600}
.ha .p56-addr{display:flex;flex-direction:column;gap:2px;margin-bottom:12px}
.ha .p56-addr .radio{align-items:flex-start;min-height:36px;padding:6px 8px;border-radius:var(--r-ctl);white-space:normal;color:var(--text-2)}
.ha .p56-addr .radio input{margin-top:2px}
.ha .p56-addr .radio b{color:var(--text);font-size:12.5px}
.ha .p56-addr .radio small{display:block;font-size:11.5px;color:var(--muted);font-weight:400}
.ha .p56-addr .radio.dis{cursor:not-allowed} .ha .p56-addr .radio.dis b,.ha .p56-addr .radio.dis span{color:var(--faint)}
.ha .p56-ports{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;font-size:12.5px}
.ha .p56-ports .lab{font-size:11.5px;font-weight:600;color:var(--muted);min-width:44px}
.ha .p56-ports .field{width:92px;height:32px}
.ha .p56-ports .fh{font-size:11.5px;color:var(--muted)}
.ha .p56-np .w50-note{display:flex;gap:8px;align-items:flex-start;font-size:12px}
.ha .p56-np .w50-note svg{width:14px;height:14px;flex:none;color:var(--amber);margin-top:1px}
.ha .p56-np .w50-steps{margin:10px 0 0}
.ha .p56-np .w50-steps li{font-size:12.5px;min-height:26px}
.ha .p56-np .w50-g svg{width:9px;height:9px}
.ha .p56-np .p56-v{margin-left:auto;font-size:11.5px;color:var(--faint);font-weight:400}
.ha .p56-np .w50-name{display:flex;align-items:center;gap:8px}
.ha .p56-np .w50-name .sp{flex:1}
.ha .p56-np .spin{width:12px;height:12px;border-radius:50%;border:2px solid var(--border);border-top-color:var(--primary);flex:none;margin:0 1px}
.ha .p56-done{display:flex;gap:8px;align-items:center;margin-top:8px;font-size:12.5px}
.ha .p56-done svg{width:14px;height:14px;flex:none}

.ha .p56-msel{min-width:260px;height:30px}
.ha .p56-loaded{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:6px;font-size:12.5px;color:var(--text-2)}
.ha .p56-loaded .lab{font-size:11.5px;font-weight:600;color:var(--muted)}
.ha .p56-loaded b{font-size:12.5px;color:var(--text)}
.ha .p56-ans{color:var(--amber);font-weight:600}
.ha .confirm.p56-conf{margin:8px 0 0;max-width:620px}
/* phone & narrow card: rows become blocks (no sideways scroll); the detail stacks */
@container syscard (max-width: 760px){
  .ha table.p56-lt{min-width:0}
  .ha table.p56-lt>thead{display:none}
  .ha table.p56-lt,.ha table.p56-lt>tbody{display:block}
  .ha tr.p56-main{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 10px;padding:12px 14px;border-bottom:1px solid var(--row)}
  .ha tr.p56-main.p56-hasSub{border-bottom:0;padding-bottom:6px}
  .ha tr.p56-main td{display:block;height:auto;padding:0;border:0;white-space:normal}
  .ha tr.p56-main td.p56-nm{grid-column:1;grid-row:1}
  .ha tr.p56-main td.p56-on{grid-column:2;grid-row:1;justify-self:end}
  .ha tr.p56-main td.p56-st{grid-column:1/-1;grid-row:2}
  .ha tr.p56-main td.p56-meta{grid-column:1/-1;font-size:12.5px;color:var(--text-2)}
  .ha tr.p56-main td.p56-meta:before{content:attr(data-l) " ";color:var(--muted);display:inline-block;min-width:78px}
  .ha tr.p56-main td.p56-meta small{display:inline;margin-left:6px}
  .ha tr.p56-main td.p56-a{grid-column:1/-1;padding-top:6px}
  .ha .p56-acts{justify-content:flex-start}
  .ha .p56-acts .btn{height:40px;flex:1}
  .ha tr.p56-sub{display:block} .ha tr.p56-sub>td{display:block;padding:0 14px 12px}
  .ha .p56-det table.dt.p56-rq{min-width:0;display:block} .ha .p56-det table.dt.p56-rq>thead{display:none} .ha .p56-det table.dt.p56-rq>tbody{display:block}
  .ha .p56-det table.dt.p56-rq tr{display:flex;flex-wrap:wrap;gap:2px 10px;padding:9px 11px;border-bottom:1px solid var(--row)}
  .ha .p56-det table.dt.p56-rq tr:last-child{border-bottom:0}
  .ha .p56-det table.dt.p56-rq td{display:inline;height:auto;padding:0;border:0;white-space:nowrap}
  .ha .p56-det table.dt.p56-rq td.p56-txt{flex-basis:100%;white-space:normal;max-width:none}
  .ha .p56-det table.dt.p56-rq td.p56-gpu{flex-basis:100%;white-space:normal}
  .ha .p56-det{grid-template-columns:minmax(0,1fr)}
  .ha .p56-det .tw{overflow-x:auto}
  .ha .wform.p56-form{grid-template-columns:minmax(0,1fr);margin:12px}
  .ha .p56-eng{grid-template-columns:minmax(0,1fr)}
  .ha .p56-eng label{min-height:48px}
  .ha .p56-form .field,.ha .p56-form .sel{height:40px}
  .ha .p56-form .fl .field input{font-size:16px}
  .ha .p56-allow .field{max-width:none}
  .ha .p56-fbar .btn{height:40px;flex:1} .ha .p56-fbar .sp{flex-basis:100%}
  .ha .sempty .p56-pre .btn{width:100%;height:44px}
  .ha .ch{flex-wrap:wrap;padding:8px 13px}
  .ha .ch .note{display:none}
  .ha .ch .end .btn{height:40px}
  .ha .p56-why .btn{height:40px;flex:1 1 100%}
  .ha .p56-cp code{height:36px}
  .ha .p56-cp .btn{height:36px}
  .ha .p56-msel{min-width:0;width:100%;height:40px}
  .ha .p56-loaded .btn{height:40px;flex:1}
  .ha .p56-nb{margin-left:0;width:100%} .ha .p56-nb .btn{flex:1;height:40px}
  .ha .p56-addr .radio{min-height:44px}
  .ha .p56-ports .field{height:40px}
  .ha .p56-np .p56-v{flex-basis:100%;margin-left:23px}
  .ha .p56-pfoot{grid-template-columns:minmax(0,1fr);margin:0 12px 12px}
  .ha .p56-pkv{grid-template-columns:minmax(0,1fr)}
  .ha .p56-pkv dt{border-bottom:0;padding-bottom:0}
  .ha .p56-model .sel{min-width:0;width:100%;height:40px}
  .ha .p56-pfoot table.dt.p56-turns{min-width:0;display:block} .ha .p56-pfoot table.dt.p56-turns>thead{display:none} .ha .p56-pfoot table.dt.p56-turns>tbody{display:block}
  .ha .p56-pfoot table.dt.p56-turns tr{display:flex;flex-wrap:wrap;gap:2px 10px;padding:9px 11px;border-bottom:1px solid var(--row)}
  .ha .p56-pfoot table.dt.p56-turns td{display:inline;height:auto;padding:0;border:0}
  .ha .p56-pfoot table.dt.p56-turns td.p56-txt{flex-basis:100%}
  .ha .p56-pkv dd.p56-sw>.sub{margin-left:0;margin-top:0}
        }
`;

  const I = {
    info: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
    warn: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z"/><path d="M12 10v4M12 17h.01"/></svg>',
    stop: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/></svg>',
    tick: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>',
    x: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg>',
    chev: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>',
    home: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 11 12 4l8 7"/><path d="M6 10v9h12v-9"/><path d="M10 19v-5h4v5"/></svg>',
    lock: '<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/></svg>',
  };
  const S = "[sample]";
  const HOST = "192.168.1.50", HA = "192.168.1.60", R0 = 10310, R1 = 10319;
  const btn = (t, cls = "", extra = "") => `<button type="button" class="btn sm ${cls}" ${extra}>${t}</button>`;
  const copyBtn = (what) => btn("Copy", "", `aria-label="Copy ${what}"`);
  const pill = (tone, icon, t) => `<span class="pill ${tone}">${icon ? I[icon] : '<span class="dot" aria-hidden="true"></span>'}${t}</span>`;
  const sw = (on, name) => `<span class="sw2"><input type="checkbox" ${on ? "checked" : ""} aria-label="${name} on"><i></i></span>`;
  const chip = (ip, cls = "") => `<span class="chip ${cls}">${ip}</span>`;

  // ---------- exposure notes (card level) ----------
  // legacy: 56b as first proposed (kept only as the BEFORE side of the 56b capture; owner: no .env in the UI)
  const noteLoopEnv = () => `
    <div class="tmnote p56-x">${I.lock}<div class="p56-tx"><b>Only this machine can reach these ports</b>
      <span>Home Assistant on another device can't connect yet. To open ports ${R0}–${R1} to your network, add to <code>.env</code> and restart the app:</span>
      <div class="p56-code"><pre>COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml
WYOMING_BIND=${HOST}
WYOMING_PORTS=${R0}-${R1}
docker compose up -d app</pre>${copyBtn("the .env lines and command")}</div></div></div>`;
  // ---------- 56b · Network access (owner, 29 Oct: "all settings from the UI") ----------
  const ADDR = [
    ["192.168.1.50", "Wi-Fi · wlan0", "your home network", false, true],
    ["192.168.1.51", "Ethernet · enp3s0", "cable, same network", false, false],
    ["172.17.0.1", "Docker", "Docker's internal network: Home Assistant can't reach it", true, false],
    ["10.8.0.2", "VPN · tun0", "VPN address, not your home network", true, false],
  ];
  const netRow = (lan, extra = "") => lan
    ? `<div class="p56-net lan p56-x">${I.warn}<div class="p56-tx"><b>Network access · Your network · ${HOST}</b>
        <span>Ports ${R0}–${R1}. Devices on your network can connect to these ports. Each listener still only accepts the addresses you allow.</span></div>
        <span class="p56-nb">${btn("Change…")}${btn("Turn off", "ghost")}</span></div>${extra}`
    : `<div class="p56-net p56-x">${I.lock}<div class="p56-tx"><b>Network access · Only this machine</b>
        <span>Home Assistant on another device can't connect yet.</span></div>
        <span class="p56-nb">${btn("Let Home Assistant reach this machine…", "", 'aria-expanded="' + (extra ? "true" : "false") + '"')}</span></div>${extra}`;
  function netPanel(mode) {
    if (mode === "progress") return `<div class="p56-np p56-x" role="region" aria-label="Opening ports">
        <div class="w50-name"><b>Opening ports to your network</b><span class="w50-live wait"><span class="dot" aria-hidden="true"></span>Reconnecting…</span><span class="sp"></span><span class="w50-exp">0:06</span></div>
        <ol class="w50-steps" aria-live="polite">
          <li class="done"><span class="w50-g">${I.tick}</span>Saving settings<span class="p56-v">${HOST} · ${R0}–${R1}</span></li>
          <li class="now"><span class="spin" aria-hidden="true"></span>Restarting the app<span class="p56-v">this page reconnects by itself (about 10 s)</span></li>
          <li><span class="w50-g"></span>Checking the ports</li>
        </ol></div>`;
    if (mode === "done") return `<div class="w50-ok p56-x p56-done" role="status">${I.tick}<span><b>Home Assistant can reach ${HOST}:${R0}–${R1}</b> · ports checked 13:42</span></div>`;
    const busy = mode === "busy";
    return `<div class="p56-np p56-x" role="region" aria-labelledby="p56-nq">
      <h3 id="p56-nq">Which address should Home Assistant use?</h3>
      <div class="p56-addr" role="radiogroup" aria-labelledby="p56-nq">
        ${ADDR.map((a) => `<label class="radio ${a[3] ? "dis" : ""}"><input type="radio" name="p56addr" ${a[4] ? "checked" : ""} ${a[3] ? "disabled" : ""}>
          <span><b class="mono">${a[0]}</b> · ${a[1]}${a[4] ? ' <span class="tag">recommended</span>' : ""}<small>${a[2]}</small></span></label>`).join("")}
      </div>
      <div class="p56-ports"><span class="lab">Ports</span>
        <span class="field"><input class="mono" value="${R0}" aria-label="First port"></span><span>–</span><span class="field"><input class="mono" value="${R1}" aria-label="Last port"></span>
        <span class="fh">one per listener</span><span class="chip">Proxy 10320</span><span class="fh">added while the conversation proxy is on</span></div>
      <div class="w50-note amber">${I.warn} Devices on your network can connect to these ports. Each listener still only accepts the addresses you allow.</div>
      ${busy ? `<div class="p56-why amber" role="alert" style="margin-top:10px">${I.warn}<span><b>A transcription is running — try again when it finishes.</b> Restarting now would stop it.</span><span class="sp"></span>${btn("Wait and apply automatically")}</div>` : ""}
      <div class="p56-fbar"><span class="sp">${busy ? "" : "Detected by the host helper. Nothing changes until you apply."}</span>${btn("Cancel", "ghost")}${btn("Apply — restarts the app (about 10 s)", "primary", busy ? "disabled aria-disabled=true" : "")}</div>
    </div>`;
  }
  const noteLan = () => netRow(true);
  const noteLanOld = () => `
    <div class="tmnote p56-x p56-amber">${I.warn}<div class="p56-tx"><b>Open to your network on ${HOST} · ports ${R0}–${R1}</b>
      <span>Wyoming has no password. Each listener answers only the addresses in its allowlist.</span></div></div>`;
  const noteMac = () => `
    <div class="tmnote p56-x p56-amber">${I.warn}<div class="p56-tx"><b>This Mac can't see who is connecting</b>
      <span>Docker Desktop hides the caller's address, so allowlists can't protect these ports. Serve Home Assistant from the laptop (gpu-laptop) instead: its allowlist works and its GPU is faster.</span>
      <div class="tmlinks"><button type="button" class="link">Why this happens</button></div></div></div>`;

  // ---------- listener rows ----------
  const EN = { id: "en", name: "Assist EN", port: R0, lang: "English", code: "en", eng: "Parakeet v2", sub: "CPU · → Turbo if it fails", where: "laptop CPU", allow: [HA], st: "listen", last: "2 min ago", lat: "380 ms", on: true, gpu: "No GPU needed", gsub: "fallback: Smart" };
  const AR = { id: "ar", name: "Assist AR", port: R0 + 2, lang: "Arabic", code: "ar", eng: "Whisper Large-v3", sub: "gpu-laptop", allow: [HA], st: "listen", last: "14 min ago", lat: "640 ms", on: true, gpu: "Smart", gsub: "may unload qwen3.8-4b" };

  const status = (r) => ({
    listen: pill("ok", null, "Listening"),
    off: '<span class="pill idle"><span class="dot" aria-hidden="true"></span>Off</span>',
    refused: pill("bad", "stop", "Not listening"),
    portbusy: pill("bad", "stop", "Port in use"),
    missing: pill("bad", "stop", "Engine missing"),
    busy: pill("warn", "warn", "Listening · worker busy"),
    lmoff: pill("warn", "warn", "Listening · on fallback"),
  })[r.st];

  const allowCell = (r, mac) => {
    if (r.any) return chip("Any address", "p56-any") + (mac ? "" : "");
    if (!r.allow.length) return '<span class="sub" style="color:var(--muted)">none</span>';
    return r.allow.map((a) => chip(a, mac ? "p56-unk" : "")).join("") + (mac ? '<small>not checked on a Mac</small>' : "");
  };

  function row(r, o = {}) {
    const sub = o.sub || "";
    return `<tr class="p56-main ${sub ? "p56-hasSub" : ""}">
      <td class="p56-nm"><b>${r.name}</b><small>Home Assistant shows “${r.name}”</small></td>
      <td class="p56-meta" data-l="Port"><span class="p56-port">${r.port}</span></td>
      <td class="p56-meta" data-l="Language">${r.lang} <span class="ktag" style="margin-left:4px">${r.code}</span></td>
      <td class="p56-meta" data-l="Engine">${r.eng}<small>${r.sub}</small></td>
      <td class="p56-meta" data-l="Allowed">${allowCell(r, o.mac)}</td>
      <td class="p56-meta" data-l="GPU sharing">${r.gpu || "Smart"}<small>${r.gsub || "any LM Studio model"}</small></td>
      <td class="p56-st">${status(r)}</td>
      <td class="p56-meta" data-l="Last request">${r.last ? `${r.last}<small>${r.lat}</small>` : '<span style="color:var(--muted)">none yet</span>'}</td>
      <td class="p56-on">${sw(r.on, r.name)}</td>
      <td class="p56-a"><div class="p56-acts">${btn("Test")}${btn("Edit", "ghost")}${btn(`Details${I.chev}`, "ghost", `aria-expanded="${o.open ? "true" : "false"}"`)}</div></td>
    </tr>${sub ? `<tr class="p56-sub"><td colspan="10">${sub}</td></tr>` : ""}`;
  }

  const table = (rows) => `<div class="tw"><table class="dt p56-lt"><thead><tr>
      <th>Listener</th><th>Port</th><th>Language</th><th>Engine</th><th>Allowed</th><th>GPU sharing</th><th>Status</th><th>Last request</th><th><span class="sr">On</span></th><th><span class="sr">Actions</span></th>
    </tr></thead><tbody>${rows}</tbody></table></div>`;

  // ---------- per-row extras ----------
  const testOk = `<p class="wtest p56-t" role="status"><span class="tres ok">${I.tick}Test passed</span>
    · answered as <b>English</b> · heard <q>turn on the kitchen light</q> · <b>412 ms</b></p>`;
  const testBad = `<p class="wtest p56-t" role="status"><span class="tres bad">${I.x}Test failed</span>
    · Parakeet v2 isn't installed on gpu-laptop, and the Turbo fallback is off.</p>`;

  const howto = (r) => `<div>
      <div class="subh">Add it in Home Assistant</div>
      <ol class="p56-steps">
        <li><span>Settings → <b>Devices &amp; services</b> → <b>Add integration</b> → <b>Wyoming Protocol</b></span></li>
        <li><span>Enter these, then <b>Submit</b>:<br>
          <span class="p56-cp"><span class="lab">Host</span><code>${HOST}</code>${copyBtn("host")}</span>
          <span class="p56-cp"><span class="lab">Port</span><code>${r.port}</code>${copyBtn("port")}</span></span></li>
        <li><span>Settings → <b>Voice assistants</b> → <b>${r.lang}</b> → Speech-to-text: <b>${r.name}</b></span></li>
      </ol>
      <div class="hint">The host is the address you chose in Network access. Home Assistant doesn't find it by itself: add it by host and port.</div>
    </div>`;

  const REQ = [
    ["14:02:11", HA, "2.1 s", "Parakeet v2", "380 ms", "ok", "turn on the kitchen light", "no GPU needed"],
    ["14:01:40", HA, "3.4 s", "Turbo", "1.5 s", "fb", "set a timer for ten minutes", "freed qwen3.8-4b · 3.4 GB · 0.6 s"],
    ["14:00:05", HA, "2.8 s", "Turbo", "–", "novram", "", "kept: LM Studio was answering"],
    ["13:58:02", "192.168.1.77", "–", "–", "–", "deny", "", ""],
    ["13:51:19", HA, "1.6 s", "Parakeet v2", "–", "busy", "", ""],
  ];
  const outcome = { ok: '<span class="tres ok">Answered</span>', fb: '<span class="tres ok">Answered</span><span class="p56-fb">fallback</span>', deny: '<span class="tres bad">Blocked · not in allowlist</span>', busy: '<span class="tres bad">Busy · Home Assistant got an error</span>', novram: '<span class="tres bad">No room on the GPU · error</span>' };
  const requests = (empty) => `<div>
      <div class="subh">Last requests</div>
      ${empty ? '<div class="p56-none">No requests yet. Ask your voice assistant something, or press Test.</div>' : `<div class="tw"><table class="dt p56-rq"><thead><tr><th>Time</th><th>From</th><th class="num">Length</th><th>Engine</th><th class="num">Latency</th><th>Result</th><th>GPU</th><th>Heard ${S}</th></tr></thead><tbody>
        ${REQ.map((q) => `<tr><td class="mono">${q[0]}</td><td class="mono">${q[1]}</td><td class="num mono">${q[2]}</td><td>${q[3]}</td><td class="num mono">${q[4]}</td><td>${outcome[q[5]]}</td><td class="p56-gpu">${q[7] || '<span style="color:var(--faint)">–</span>'}</td><td class="p56-txt">${q[6] ? "“" + q[6] + "”" : '<span style="color:var(--faint)">–</span>'}</td></tr>`).join("")}
      </tbody></table></div>`}
      <div class="hint">Last 20, kept in memory only and cleared when the app restarts. Not saved to History.</div>
    </div>`;
  const details = (r, empty) => `<div class="p56-det">${howto(r)}${requests(empty)}</div>`;

  // ---------- GPU sharing (owner, 29 Oct: per listener, default Smart) ----------
  const GH = {
    off: "Never touches models.",
    smart: "Frees LM Studio's model only when the speech model doesn't fit, and gives the room back after.",
    always: "Unloads LM Studio's model before every transcript — slower.",
  };
  function gpuBlock(ar, o = {}) {
    const seg = `<div class="seg" role="group" aria-label="Share the GPU with LM Studio"><button type="button" aria-pressed="false">Off</button><button type="button" aria-pressed="true">Smart</button><button type="button" aria-pressed="false">Always swap</button></div>`;
    const hints = `<ul class="p56-gh"><li><b>Smart</b> ${GH.smart}</li><li><b>Always swap</b> ${GH.always}</li><li><b>Off</b> ${GH.off}</li></ul>`;
    const confirm = o.force ? `<div class="confirm p56-conf" role="alertdialog" aria-labelledby="p56-cf"><p id="p56-cf"><b>LM Studio is answering with qwen3.8-4b — force unload?</b> The reply in progress will stop.</p>
        <div class="cbtns">${btn("Cancel", "", "autofocus")}<button type="button" class="btn sm dangerfill">Force unload</button></div></div>` : "";
    const allow = `<div class="p56-allow"><span class="lab" style="font-size:11.5px;font-weight:600;color:var(--muted)">Models we may unload <small style="font-weight:400;color:var(--faint)">· optional, empty = any</small></span>
        <span class="chip">qwen3.8-4b ${S}<button type="button" aria-label="Remove qwen3.8-4b">${I.x}</button></span>
        <select class="sel p56-msel" aria-label="Add an LM Studio model"><option>Add a model from LM Studio…</option><option>qwen3.8-4b</option><option>nvidia-nemotron-3.5-bolt-e4b</option></select></div>
      <div class="p56-loaded"><span class="lab">Loaded in LM Studio now ${S}</span>
        <span class="p56-lm"><b class="mono">qwen3.8-4b</b> · 3.4 GB${o.force ? ' · <span class="p56-ans">answering</span>' : ""}</span>${btn("Unload", "")}${btn("Force unload", "ghost danger", o.force ? 'aria-expanded="true"' : "")}</div>
      ${confirm}
      <span class="fh">Smart never unloads a model LM Studio is answering with (Hermes and others share it). Force unload is the manual override.</span>`;
    if (!ar && !o.gpu) return `<div class="fl p56-wide"><span>Share the GPU with LM Studio</span>
        <div class="p56-gnone">${I.info}<span><b>No GPU needed — nothing to share.</b> Parakeet v2 runs on the CPU. The Turbo fallback uses:</span>${seg}</div>
        <span class="fh">${GH.smart}</span>${allow}</div>`;
    return `<div class="fl p56-wide"><span>Share the GPU with LM Studio</span>${seg}${hints}${allow}</div>`;
  }

  // ---------- add / edit form ----------
  function form(o = {}) {
    const ar = o.lang === "ar";
    const errs = !!o.errors;
    const eng = ar ? "large" : "parakeet";
    const E = (id, name, d, tags, dis) => {
      const on = id === eng;
      return `<label class="${on ? "on" : ""} ${dis ? "off" : ""}"><input type="radio" name="p56eng" ${on ? "checked" : ""} ${dis ? "disabled" : ""}>
        <b>${name}${tags}</b><span class="p56-d ${dis ? "" : ""}">${dis ? "English only: pick Whisper for Arabic" : d}</span></label>`;
    };
    const en1 = '<span class="tag p56-en">English only</span>';
    const fe = (t) => `<span class="ferr" role="alert">${I.warn}${t}</span>`;
    return `<form class="wform p56-form" aria-labelledby="p56-fh" novalidate>
      <div class="p56-h"><h3 id="p56-fh">${o.edit ? "Edit listener" : "New listener"}</h3><span class="note left" style="font-size:12px;color:var(--muted)">one listener per Assist pipeline</span></div>
      <label class="fl"><span>Name <small>· Home Assistant shows this</small></span>
        <span class="field ${errs ? "bad" : ""}"><input value="${ar ? "Assist AR" : "Assist EN"}" aria-invalid="${errs}"></span>
        ${errs ? fe("“Assist EN” is already used. Pick another name.") : ""}</label>
      <label class="fl"><span>Port <small>· ${R0}–${R1}</small></span>
        <span class="field ${errs ? "bad" : ""}"><input class="mono" inputmode="numeric" value="${errs ? "10300" : ar ? R0 + 2 : R0}" aria-invalid="${errs}"></span>
        ${errs ? fe(`Use a port from ${R0}–${R1}: only these are published.`) : `<span class="fh">Free. Not 9000, 9001, 10200 or 10201.</span>`}</label>
      <div class="fl"><span id="p56-lang">Language</span>
        <div class="seg" role="group" aria-labelledby="p56-lang"><button type="button" aria-pressed="${!ar}">English</button><button type="button" aria-pressed="${ar}">Arabic</button></div>
        <span class="fh">Home Assistant lists this listener only for ${ar ? "Arabic" : "English"} pipelines.</span></div>
      <div class="fl p56-wide"><span>Engine</span>
        <div class="p56-eng" role="radiogroup" aria-label="Engine">
          ${E("parakeet", "Parakeet v2", "fastest for English · " + (o.gpu ? "laptop GPU" : "laptop CPU"), en1, ar)}
          ${E("turbo", "Whisper Turbo", "fast · GPU · any language", "", false)}
          ${E("large", "Whisper Large-v3", "most accurate · best for Arabic · GPU", "", false)}
          ${E("lfm3", "LFM3-Audio", "LM Studio · optional", en1 + '<span class="tag p56-opt">optional</span>', ar)}
        </div></div>
      ${ar ? `<label class="fl"><span>Runs on</span><select class="sel"><option>Default worker · gpu-laptop</option></select></label>
        <div class="fl"><span>&nbsp;</span><span class="fh" style="padding-top:8px">Large-v3 swaps in on the worker's GPU the first time (a few seconds).</span></div><div></div>`
      : `<label class="fl"><span>If Parakeet v2 can't answer</span><select class="sel"><option>Use Whisper Turbo (recommended)</option><option>Use Whisper Large-v3</option><option>No fallback: Home Assistant gets an error</option></select>
          <span class="fh">Used when it is missing, busy or fails.</span></label>
        <label class="fl"><span>Fallback runs on</span><select class="sel"><option>Default worker · gpu-laptop</option></select></label>
        <div class="fl"><span id="p56-dev">Parakeet v2 runs on</span>
          <div class="seg" role="group" aria-labelledby="p56-dev"><button type="button" aria-pressed="${!o.gpu}">CPU</button><button type="button" aria-pressed="${!!o.gpu}">GPU</button></div>
          <span class="fh">${o.gpu ? "Faster on long audio, uses about 3 GB of GPU memory — GPU sharing applies." : "No GPU memory, never competes with LM Studio."} Default from the laptop test.</span></div>`}
      ${gpuBlock(ar, o)}
      <div class="fl p56-wide"><span>Allowed addresses <small>· the devices that may connect (Home Assistant's address)</small></span>
        <div class="p56-allow">
          <span class="chip">${HA}<button type="button" aria-label="Remove ${HA}">${I.x}</button></span>
          ${errs ? `<span class="chip">192.168.1.0/24<button type="button" aria-label="Remove 192.168.1.0/24">${I.x}</button></span>` : ""}
          <span class="field ${errs ? "bad" : ""}"><input class="mono" placeholder="IP or range, e.g. 192.168.1.0/24" value="${errs ? "192.168.1.300" : ""}" aria-label="Add an address"></span>${btn("Add")}
        </div>
        ${errs ? fe("“192.168.1.300” is not an IP address or range.") : '<span class="fh">This machine is always allowed, so Test works.</span>'}</div>
      <div class="fl p56-wide"><div class="p56-checks">
        <label class="chk any"><input type="checkbox"><span>Allow any address on my network<small>Only on a network you trust. Needed only if Home Assistant's address changes.</small></span></label>
        <label class="chk"><input type="checkbox" ${ar ? "checked" : "checked"}><span>Use Dictionary terms<small>${ar ? "Your names and words are sent as hints to Whisper." : "Parakeet doesn't use them; the Turbo fallback does."}</small></span></label>
        <label class="chk"><input type="checkbox"><span>Keep in History<small>Off: commands are not saved. On: each one appears in History with Source “Home Assistant”.</small></span></label>
      </div></div>
      <div class="p56-fbar"><span class="sp">${errs ? "Fix the 3 fields marked in red." : "Starts listening as soon as you save."}</span>${btn("Cancel", "ghost")}${btn(o.edit ? "Save" : "Add listener", "primary")}</div>
    </form>`;
  }

  P._empty = () => `<div class="sempty"><div class="ic">${I.home}</div><h3>No listeners yet</h3>
          <p>A listener is a port Home Assistant sends voice commands to. Add one per Assist pipeline.</p>
          <div class="p56-pre">
            <button type="button" class="btn">English · Parakeet v2 <small>:${R0}</small></button>
            <button type="button" class="btn">Arabic · Whisper Large-v3 <small>:${R0 + 2}</small></button>
          </div>
          <p class="hint2" style="margin-top:10px">Presets use your two pipelines. English falls back to Whisper Turbo.</p></div>`;

  // ---------- the card ----------
  P.card = function (state, opts = {}) {
    const mac = !!opts.mac || state === "mac";
    let note = noteLan(), body = "", count = pill("ok", null, "2 listening"), add = btn("Add listener", "primary");
    const two = (eo = {}, ao = {}) => table(row(EN, { ...eo, mac }) + row(AR, { ...ao, mac }));
    switch (state) {
      case "empty":
        note = netRow(false);
        count = '<span class="pill neutral">Off</span>';
        body = P._empty();
        break;
      case "__unused":
        body = `<div class="sempty"><div class="ic">${I.home}</div><h3>No listeners yet</h3>
          <p>A listener is a port Home Assistant sends voice commands to. Add one per Assist pipeline.</p>
          <div class="p56-pre">
            <button type="button" class="btn">English · Parakeet v2 <small>:${R0}</small></button>
            <button type="button" class="btn">Arabic · Whisper Large-v3 <small>:${R0 + 2}</small></button>
          </div>
          <p class="hint2" style="margin-top:10px">Presets use your two pipelines. English falls back to Whisper Turbo.</p></div>`;
        break;
      case "empty-env": note = noteLoopEnv(); count = '<span class="pill neutral">Off</span>'; body = P._empty(); break;
      case "net-panel": case "net-busy":
        note = netRow(false, netPanel(state === "net-busy" ? "busy" : "panel")); count = '<span class="pill neutral">Off</span>';
        add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = P._empty(); break;
      case "net-progress": note = netRow(false, netPanel("progress")).replace('aria-expanded="true"', 'aria-expanded="true" disabled aria-disabled="true"'); count = '<span class="pill neutral">Off</span>'; add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = P._empty(); break;
      case "net-done": note = netRow(true, netPanel("done")); count = '<span class="pill neutral">Off</span>'; body = P._empty(); break;
      case "list": body = two(); break;
      case "form": add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = two() + form(); break;
      case "form-errors": add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = two() + form({ errors: true }); break;
      case "form-gpu": add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = two() + form({ gpu: true }); break;
      case "form-force": add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = two() + form({ gpu: true, force: true }); break;
      case "list-gpu": body = table(row({ ...EN, sub: "GPU · → Turbo if it fails", gpu: "Smart", gsub: "may unload qwen3.8-4b" }, { mac }) + row(AR, { mac })); break;
      case "engine-ar": add = btn("Add listener", "primary", "disabled aria-disabled=true"); body = two() + form({ lang: "ar" }); break;
      case "security": {
        count = pill("bad", "stop", "1 not listening");
        const ar = { ...AR, allow: [], any: true };
        const ki = { id: "k", name: "Kitchen test", port: R0 + 4, lang: "English", code: "en", eng: "Whisper Turbo", sub: "gpu-laptop", allow: [], st: "refused", last: "", on: true };
        const anyWhy = `<div class="p56-why red">${I.warn}<span><b>Any device on your network can use this listener</b> and get back what it heard.</span><span class="sp"></span>${btn("Limit to Home Assistant", "")}</div>`;
        const refWhy = `<div class="p56-why red">${I.stop}<span><b>Not listening:</b> this port is open to your network and has no allowlist.</span><span class="sp"></span>${btn(`Add ${HA}`, "")}${btn("Allow any address…", "ghost danger")}</div>`;
        body = table(row(EN) + row(ar, { sub: anyWhy }) + row(ki, { sub: refWhy }));
        break;
      }
      case "test": body = table(row(EN, { sub: testOk }) + row(AR)); break;
      case "howto": body = table(row({ ...EN, last: "", lat: "" }, { open: true, sub: details(EN, true) }) + row(AR)); break;
      case "requests": body = table(row(EN, { open: true, sub: details(EN, false) }) + row(AR)); break;
      case "errors": {
        count = pill("bad", "stop", "2 not listening");
        const en = { ...EN, st: "missing", sub: "no fallback", last: "1 h ago", lat: "390 ms" };
        const ar = { ...AR, st: "portbusy", last: "", on: true };
        const lf = { id: "l", name: "Assist EN fast", port: R0 + 4, lang: "English", code: "en", eng: "LFM3-Audio", sub: "→ Turbo if it fails", allow: [HA], st: "lmoff", last: "5 min ago", lat: "1.4 s", on: true };
        const tb = { id: "t", name: "Office", port: R0 + 6, lang: "English", code: "en", eng: "Whisper Turbo", sub: "gpu-laptop", allow: [HA], st: "busy", last: "just now", lat: "2.8 s", on: true };
        const w = (tone, ic, t, b) => `<div class="p56-why ${tone}">${I[ic]}<span>${t}</span><span class="sp"></span>${b || ""}</div>`;
        body = table(
          row(en, { sub: w("red", "stop", "<b>Parakeet v2 isn't installed on gpu-laptop.</b> Home Assistant gets an error until you install it or turn on the Turbo fallback.", btn("Open Workers &amp; models")) }) +
          row(ar, { sub: w("red", "stop", `<b>Port ${R0 + 2} is in use by another program on this machine.</b> Stop it, or pick another port.`, btn("Edit port")) }) +
          row(lf, { sub: w("amber", "warn", "<b>LM Studio isn't running</b> at host.docker.internal:1234, so Whisper Turbo answers. Start LM Studio to use LFM3-Audio again (it loads on the first request, about 5 s).") }) +
          row(tb, { sub: w("amber", "warn", "<b>The worker is busy with a transcription.</b> Commands go to the next ready worker, else Home Assistant gets “busy” at once.") })
        );
        break;
      }
      case "mac": note = netRow(true) + noteMac(); body = two(); break;
      default: body = two();
    }
    const px = String(state).startsWith("proxy") ? P.proxy(state) : "";
    return `<section class="card ha" id="p56-card" aria-labelledby="h-ha" style="grid-column:1/-1">
      <div class="ch"><h2 id="h-ha">Home Assistant (Wyoming)</h2><span class="note left">speech-to-text for Assist</span>
        <span class="end">${count}${add}</span></div>
      ${note}
      <div style="margin-top:12px">${body}</div>
      <div class="hint top">Each listener is one Wyoming service. Text is never written to the logs.</div>
    </section>${px}`;
  };


  // ---------- 56n · Conversation proxy (LM Studio) — owner, 29 Oct ----------
  const PX = 10320;
  P.proxy = function (state) {
    const err = state === "proxy-errors";
    const off = state === "proxy-off";
    const v3 = String(state).startsWith("proxy3"), tokErr = state === "proxy3-err"; // 56n3 · owner, 29 Oct (LM Studio API review)
    const head = `<div class="ch"><h2 id="h-px">Conversation proxy (LM Studio)</h2><span class="note left">for Home Assistant's Local LLMs</span>
      <span class="end">${off ? '<span class="pill neutral">Off</span>' : err ? pill("bad", "stop", "Not listening") : pill("ok", null, "Listening · :" + PX)}${sw(!off, "Conversation proxy")}</span></div>`;
    if (off) return `<section class="card ha" id="p56-proxy" aria-labelledby="h-px" style="grid-column:1/-1">${head}
      <div class="hint">Home Assistant talks to LM Studio through this app, so speech and chat take turns on the GPU. Off: Home Assistant calls LM Studio directly.</div></section>`;
    const fe = (t) => `<span class="ferr" role="alert">${I.warn}${t}</span>`;
    const port = err
      ? `<span class="fl" style="flex:1"><span class="field bad" style="max-width:160px"><input class="mono" value="1234" aria-invalid="true" aria-label="Proxy port"></span>${fe("That's LM Studio's own port — pick another one (e.g. 10320).")}</span>${btn("Save", "")}${btn("Cancel", "ghost")}`
      : `<span class="p56-port">${PX}</span>${btn("Edit", "ghost")}<span class="sub">same published range and allowlist rules as the listeners</span>`;
    const key = err
      ? `<code class="p56-key">wsk_••••••••••••3f9a</code>${btn("Rotate key", "ghost")}<span class="sub">created 29 Oct</span>`
      : `<code class="p56-key full">wsk_7Hq2xV9pLm4Rt8Nc3f9a</code>${copyBtn("API key")}${btn("Rotate key", "ghost")}<span class="p56-once">${I.info}Shown once — copy it now. After this it is masked.</span>`;
    const why = (tone, ic, t, b) => `<div class="p56-why ${tone}">${I[ic]}<span>${t}</span><span class="sp"></span>${b || ""}</div>`;
    const errs = tokErr ? `<div class="p56-errs">
        ${why("red", "stop", "<b>LM Studio refused the token</b> — check it in LM Studio → Developer → Server Settings. Home Assistant gets an error for every turn.", btn("Open Wording"))}
      </div>` : err ? `<div class="p56-errs">
        ${why("red", "stop", "<b>LM Studio isn't running</b> at host.docker.internal:1234. Home Assistant gets an error for every turn.", btn("Open Wording"))}
        ${why("red", "stop", "<b>Model not found:</b> qwen3.8-4b isn't in LM Studio any more.", btn("Pick a model"))}
        ${why("amber", "warn", "<b>3 requests refused</b> · missing or wrong API key (401) · last from 192.168.1.77, 13:58.", "")}
      </div>` : "";
    const turns = [
      ["14:02:12", "turn on the kitchen light", "qwen3.8-4b", "1.1 s", "kept loaded"],
      ["14:01:42", "set a timer for ten minutes", "qwen3.8-4b", "1.9 s", "freed Turbo · 2.2 GB"],
      ["13:40:07", "what's the weather tomorrow", "nvidia-nemotron-3.5-bolt-e4b", "2.6 s", "kept loaded", v3],
    ];
    const mcpTag = `<span class="tag p56-mcp" title="An MCP tool pointing at an outside server was removed from this request">MCP tool removed</span>`;
    return `<section class="card ha" id="p56-proxy" aria-labelledby="h-px" style="grid-column:1/-1">${head}
      ${errs}
      <dl class="kv p56-pkv">
        <dt>Port</dt><dd>${port}</dd>
        <dt>Allowed</dt><dd><span class="chip">${HA}</span><span class="sub">Home Assistant only</span></dd>
        <dt>API key</dt><dd>${key}</dd>
        <dt>LM Studio</dt><dd><span>Uses your LM Studio settings from System → Wording</span><code class="p56-ro">http://host.docker.internal:1234</code><button type="button" class="link">Open Wording</button>${v3 ? `
          <span class="p56-tokl"><span>Token: from System → Wording <b>${tokErr ? "(set · refused)" : "(set)"}</b></span><span class="sub">Home Assistant's key is never sent to LM Studio.</span></span>` : ""}</dd>
        <dt>Model</dt><dd class="p56-model">
          <label class="radio"><input type="radio" name="p56pm" checked><span>Use the model Home Assistant asks for</span></label>
          <label class="radio"><input type="radio" name="p56pm"><span>Always use:</span></label>
          <select class="sel" aria-label="LM Studio model" disabled><option>qwen3.8-4b</option><option>nvidia-nemotron-3.5-bolt-e4b</option></select></dd>
        <dt>GPU</dt><dd><span>Takes turns with the listeners (Smart): loads the model as soon as a transcript is ready, never unloads mid-answer.</span></dd>
        ${v3 ? `<dt>Passed through</dt><dd class="block"><span>OpenAI 'Conversations' (<code>/v1/chat/completions</code>) · OpenAI 'Responses' (<code>/v1/responses</code>) · Anthropic 'Messages' (<code>/v1/messages</code>)</span>
          <span class="p56-also">Plus the model list (<code>/v1/models</code>), <code>/v1/completions</code> and LM Studio's read-only model info.</span>
          <div class="sub" style="margin-top:3px">Download, delete and settings are never passed through, and neither is LM Studio's own chat (<code>/api/v1/chat</code>).</div></dd>
        <dt><label for="p56-hal">Load and unload</label></dt><dd><span class="sw2"><input id="p56-hal" type="checkbox"><i></i></span><span><b>Let Home Assistant load and unload models</b></span>
          <span class="sub">When on, the GPU sharing is told, and nothing is unloaded mid-answer.</span></dd>
        <dt><label for="p56-mcp">MCP servers</label></dt><dd><span class="sw2"><input id="p56-mcp" type="checkbox" aria-describedby="p56-mcph"><i></i></span><span><b>Let Home Assistant use MCP servers</b></span>
          <span class="sub" id="p56-mcph">Off: tools that point at outside servers are removed from requests. Home Assistant's own tools still work.</span></dd>` : `<dt>Passed through</dt><dd class="block"><span><code>/v1/models</code> · <code>/v1/chat/completions</code> (streaming, tool calls) · <code>/v1/completions</code> · <code>/v1/responses</code> · LM Studio's read-only model list, info and loaded state</span>
          <div class="sub" style="margin-top:3px">Download, delete and settings are never passed through.</div></dd>
        <dt><label for="p56-hal">Load and unload</label></dt><dd><span class="sw2"><input id="p56-hal" type="checkbox"><i></i></span><span><b>Let Home Assistant load and unload models</b></span>
          <span class="sub">When on, the GPU sharing is told, and nothing is unloaded mid-answer.</span></dd>`}
      </dl>
      <div class="p56-pfoot">
        <div><div class="subh">In Home Assistant → Local LLMs → LM Studio service</div>
          ${v3 ? `<span class="p56-be">In Home Assistant choose: <b>OpenAI Compatible 'Conversations' API</b></span>` : ""}
          <span class="p56-cp"><span class="lab">URL</span><code>http://${HOST}:${PX}/v1</code>${copyBtn("URL")}</span>
          <span class="p56-cp"><span class="lab">API key</span><code>${err ? "the key you saved" : "wsk_7Hq2…3f9a"}</code>${err ? "" : copyBtn("API key")}</span></div>
        <div><div class="subh">Last turns ${S}</div>
          <div class="tw"><table class="dt p56-rq p56-turns"><thead><tr><th>Time</th><th>Heard</th><th>Model</th><th class="num">Answer</th><th>GPU</th></tr></thead><tbody>
          ${turns.map((t) => `<tr><td class="mono">${t[0]}</td><td class="p56-txt">“${t[1]}” →${t[5] ? mcpTag : ""}</td><td class="mono">${t[2]}</td><td class="num mono">${t[3]}</td><td>${t[4]}</td></tr>`).join("")}
          </tbody></table></div>
          <div class="hint" style="padding:6px 0 0">Memory only, last 20. Text is never logged.</div></div>
      </div>
    </section>`;
  };

  P.injectCss = function () {
    let st = document.getElementById("p56-css");
    if (!st) { st = document.createElement("style"); st.id = "p56-css"; document.head.appendChild(st); }
    st.textContent = P.css;
  };

  // ---------- live injection on the real System page ----------
  P.apply = function (o) {
    P.injectCss();
    const strip = document.querySelector(".sttabs");
    if (strip && !document.getElementById("sttab-connections")) {
      const b = document.createElement("button");
      b.type = "button"; b.setAttribute("role", "tab"); b.id = "sttab-connections";
      b.setAttribute("aria-selected", "false"); b.setAttribute("aria-controls", "stpanel-connections"); b.tabIndex = -1;
      b.textContent = "Connections";
      strip.appendChild(b);
    }
    if (o.state && o.state !== "tab") {
      strip.querySelectorAll("[role=tab]").forEach((t) => { t.setAttribute("aria-selected", String(t.id === "sttab-connections")); t.tabIndex = t.id === "sttab-connections" ? 0 : -1; });
      document.querySelectorAll(".stpanel").forEach((p) => { if (p.id !== "stpanel-connections") p.hidden = true; });
      let panel = document.getElementById("stpanel-connections");
      if (!panel) {
        panel = document.createElement("div");
        panel.className = "stpanel sysgrid"; panel.id = "stpanel-connections"; panel.setAttribute("role", "tabpanel");
        panel.setAttribute("aria-labelledby", "sttab-connections"); panel.tabIndex = 0;
        document.querySelector("#p-system").appendChild(panel);
      }
      panel.hidden = false;
      panel.innerHTML = P.card(o.state, o);
      document.querySelector("main.page")?.scrollTo?.(0, 0);
    }
    window.__S52_APPLIED = true;
  };

  if (!window.__P56_SHEET) P.apply(window.__S52 || {});
})();
