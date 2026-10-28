import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

/**
 * Mobile-native polish pass (29 Oct 2026), stage D of the queue.
 *
 * The owner measured the live app read-only at 390×844 / 820×1180 / 1024×1366: no horizontal scroll, `dvh`
 * already in place, phone inputs already 16 px and the safe areas already present. What it found instead was
 * a set of touch *feel* defects — 18–36 px targets, 59 `:hover` rules with no `(hover: hover)` guard, no tap
 * highlight reset, no scroll containment, and two `vh` bottom sheets. Those are fixed in `styles.css`; jsdom
 * cannot lay any of it out, so the pixel measurements live in the browser pass and this file pins the rules
 * that produced them.
 */
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

type Rule = { sel: string; body: string; at: string[] };

/** Every style rule in the sheet, with the at-rules it sits inside (comments stripped). */
function rules(src: string): Rule[] {
  const text = src.replace(/\/\*[\s\S]*?\*\//g, " ");
  const out: Rule[] = [];
  let i = 0;
  const walk = (end: number, at: string[]) => {
    while (i < end) {
      const open = text.indexOf("{", i);
      if (open === -1 || open >= end) return; // the block ends before the next rule starts
      const semi = text.indexOf(";", i);
      if (semi !== -1 && semi < open) {
        i = semi + 1;
        continue;
      }
      const prelude = text.slice(i, open).trim();
      let depth = 0;
      let j = open;
      for (; j < end; j++) {
        if (text[j] === "{") depth++;
        else if (text[j] === "}") {
          depth--;
          if (depth === 0) break;
        }
      }
      if (prelude.startsWith("@")) {
        if (!/^@(keyframes|-webkit-keyframes|font-face|property)\b/.test(prelude)) {
          i = open + 1;
          walk(j, [...at, prelude.replace(/\s+/g, " ")]);
        }
        i = j + 1;
        continue;
      }
      out.push({ sel: prelude.replace(/\s+/g, " "), body: text.slice(open + 1, j), at });
      i = j + 1;
    }
  };
  walk(text.length, []);
  return out;
}

/** A selector list split on its top-level commas. */
function splitSel(sel: string): string[] {
  const out: string[] = [];
  let depth = 0;
  let buf = "";
  for (const c of sel) {
    if (c === "(" || c === "[") depth++;
    else if (c === ")" || c === "]") depth--;
    if (c === "," && depth === 0) {
      out.push(buf.trim());
      buf = "";
    } else buf += c;
  }
  if (buf.trim()) out.push(buf.trim());
  return out;
}

const ALL = rules(css);
const flat = (s: string) => s.replace(/\s+/g, " ").trim();
const guarded = (r: Rule) => r.at.includes("@media (hover: hover)");
/** Rules that list `sel` and declare `prop: value` (whitespace-insensitive). */
const decl = (sel: string, prop: string, value: string) =>
  ALL.filter((r) => splitSel(r.sel).includes(sel) && flat(r.body).includes(`${prop}: ${value}`));

describe("sticky hover: hover-only styling exists only where hover does", () => {
  it("every `:hover` rule is inside an `@media (hover: hover)` block", () => {
    const hover = ALL.filter((r) => r.sel.includes(":hover"));
    expect(hover.length).toBeGreaterThan(50); // 59 in the audit; a split may add one
    const loose = hover.filter((r) => !guarded(r));
    expect(loose.map((r) => r.sel)).toEqual([]);
  });

  it("keeps the focus rings outside the guard", () => {
    for (const sel of [".btn:focus-visible", ".segs .ed:focus-visible", ".micb:focus-visible", ".sttabs [role=tab]:focus-visible"]) {
      const r = ALL.filter((x) => x.sel === sel);
      expect(r.length, sel).toBeGreaterThan(0);
      for (const rule of r) expect(guarded(rule), `${sel} must not need hover`).toBe(false);
    }
  });

  it("keeps the focus-within / tap-revealed states outside the guard", () => {
    // A tapped row shows its pencil (`.tipshow`) with no hover involved; only the hover half may be guarded.
    for (const sel of [".segs li.er:focus-within .ed", ".ftext p:focus-within .ed", ".cdw.tipshow:after"]) {
      const r = ALL.filter((x) => x.sel === sel);
      expect(r.length, sel).toBe(1);
      expect(guarded(r[0]), sel).toBe(false);
    }
  });

  it("a disabled destructive button keeps its flat look without a hover", () => {
    const base = decl(".btn.ghost.danger:disabled", "color", "var(--faint)").filter((r) => !r.sel.includes(":hover"));
    expect(base.length, "the disabled ghost-danger rule").toBe(1);
    expect(guarded(base[0])).toBe(false);
    expect(base[0].sel).toContain(":active"); // active is a touch state, not a hover one
    // and its hover half is guarded, so a tap cannot leave it looking pressed
    expect(decl(".btn.ghost.danger:disabled:hover", "background", "var(--inset)").every(guarded)).toBe(true);
  });

  it("the mouse keeps what it had: the rules are wrapped in place, not moved or re-scoped", () => {
    // `.nav a:hover` must still sit BEFORE `[aria-current=page]` in the sheet, or hovering the current page
    // would paint the hover inset over the active pill (they have the same specificity).
    const order = ALL.findIndex((r) => r.sel === ".nav a:hover");
    const current = ALL.findIndex((r) => r.sel === ".nav a[aria-current=page]");
    expect(order).toBeGreaterThan(-1);
    expect(current).toBeGreaterThan(order);
  });
});

describe("tap highlight, selection and the 300 ms delay", () => {
  it("resets the grey tap flash on the page and on every interactive element", () => {
    expect(decl("html", "-webkit-tap-highlight-color", "transparent").length).toBe(1);
    const interactive = ALL.filter((r) => r.body.includes("-webkit-tap-highlight") && splitSel(r.sel).length > 1);
    expect(interactive.length).toBe(1);
    for (const tag of ["a", "button", "summary", "label", "input", "select", "textarea"]) {
      expect(splitSel(interactive[0].sel), tag).toContain(tag);
    }
  });

  it("makes controls tap-first: no selection handle, no click delay", () => {
    const [rule] = ALL.filter((r) => r.body.includes("touch-action: manipulation") && r.body.includes("user-select: none"));
    expect(rule, "the control rule").toBeDefined();
    expect(rule.body).toContain("-webkit-user-select: none");
    for (const sel of ["button", "[role=tab]", ".btn", ".iconbtn", ".mtabs a", ".nav a"]) {
      expect(splitSel(rule.sel), sel).toContain(sel);
    }
  });

  it("leaves text selectable and keeps the drag areas as drag areas", () => {
    // No rule turns selection off on body text, the transcript or the transcript rows.
    for (const r of ALL) {
      if (!/user-select: none/.test(r.body)) continue;
      expect(r.sel, "user-select: none is for controls only").not.toMatch(/\.segs|\.ftext|\.kv|body|\.card/);
    }
    expect(decl(".scrub", "touch-action", "none").length).toBe(1);
  });
});

describe("scroll containment", () => {
  it("keeps a page scroll inside the console (no rubber-band, no pull-to-refresh)", () => {
    const shell = ALL.filter((r) => r.sel === "html, body" && r.body.includes("overscroll-behavior-y: contain"));
    expect(shell.length).toBe(1);
    expect(decl(".app", "overscroll-behavior-y", "contain").length).toBe(1);
    expect(decl(".main", "overscroll-behavior", "contain").length).toBe(1);
  });

  it("stops a sideways scroller from becoming a back/forward swipe", () => {
    const [rule] = ALL.filter((r) => r.body.includes("overscroll-behavior-x: contain"));
    expect(rule).toBeDefined();
    for (const sel of [".tw", ".mtabs", ".jtabs", ".actsbar .acts"]) {
      expect(splitSel(rule.sel), sel).toContain(sel);
    }
  });
});

describe("dynamic viewport units: no full-height box left on `vh` alone", () => {
  it("the phone bottom sheets fall back to `vh` and then use `dvh`", () => {
    const sheet = decl(".li-dlg", "max-height", "92vh")[0];
    expect(sheet).toBeDefined();
    expect(sheet.at).toContain("@media (max-width: 700px)");
    expect(sheet.body).toContain("max-height: 92dvh");
    const pop = decl(".pkpop", "max-height", "78vh")[0];
    expect(pop).toBeDefined();
    expect(pop.body).toContain("max-height: 78dvh");
  });

  it("the app shell still pairs its `vh` with `dvh`", () => {
    expect(css).toContain(".app { display: flex; height: 100vh; height: 100dvh;");
  });
});

describe("safe areas under the home indicator", () => {
  it("every bottom-anchored surface pads itself by the inset", () => {
    expect(decl(".li-dlg .lf", "padding", "12px 16px calc(14px + env(safe-area-inset-bottom))").length).toBe(1);
    expect(decl(".pkft", "padding", "10px 16px calc(10px + env(safe-area-inset-bottom))").length).toBe(1);
    const runpop = decl(".cpair .runpop", "bottom", "calc(8px + env(safe-area-inset-bottom, 0px))");
    expect(runpop.length).toBe(1);
    expect(runpop[0].at).toContain("@media (max-width: 700px)");
  });

  it("the app shell still pads the notch and the page keeps the home-indicator gutter", () => {
    expect(css).toContain("padding-left: env(safe-area-inset-left, 0px)");
    expect(css).toContain("padding-right: env(safe-area-inset-right, 0px)");
    expect(css).toContain("calc(24px + env(safe-area-inset-bottom, 0px))");
  });
});

/**
 * The measured list from the audit (390×844 / 820×1180 / 1024×1366), one row per control. 40 px is the
 * deliberate size for a control inside the 60 px top bar or a card's header/footer; everything a finger has
 * to find on its own is ≥44.
 */
describe("touch targets: phone and iPad are finger-sized", () => {
  const TARGETS: [string, number][] = [
    [".nav a", 44],
    [".mtabs a", 44],
    [".top .iconbtn", 44],
    [".top .unl", 40],
    ["#p-history .sfilt .seg button", 40],
    ["#p-history .sfilt .sw-lab", 44], // min-height
    [".tmseg .seg button", 40],
    [".tmodel .ch .end .btn", 40],
    [".tmodel .fbar .cbtns .btn", 40],
    [".dict .ch .end .btn", 40],
    [".dict .rmrow .btn", 40],
    [".hist .histrow .btn", 40],
    [".tmodel .kv dd > .btn", 40],
    [".tmodel .kv dd > .btn.rmbtn", 40],
    [".p44fix .btn", 40],
    [".p47ctx-acts .btn", 40],
  ];

  for (const [sel, px] of TARGETS) {
    it(`${sel} is ${px} px at every width up to 1180`, () => {
      const prop = sel.includes("sw-lab") ? "min-height" : "height";
      const hits = decl(sel, prop, `${px}px`);
      const guardedHits = hits.filter((r) => r.at.includes("@media (max-width: 1180px)"));
      expect(guardedHits.length, `${sel} ${prop}: ${px}px inside (max-width: 1180px)`).toBeGreaterThan(0);
    });
  }

  it("the touch-target block is last, so it beats the phone's own 36/40 px rules", () => {
    const at = css.indexOf("/* ===================== TOUCH TARGETS (29 Oct 2026, mobile-native pass)");
    expect(at).toBeGreaterThan(-1);
    // nothing but this block follows it
    expect(css.slice(at)).not.toContain("@media (max-width: 700px)");
    // the phone's own smaller value is still declared first, i.e. the audit was measured on it
    const phoneRule = ALL.findIndex((r) => r.sel === ".tmseg .seg button" && /height: 36px/.test(r.body));
    const touchRule = ALL.findIndex((r) => r.sel === ".tmseg .seg button" && /height: 40px/.test(r.body));
    expect(phoneRule).toBeGreaterThan(-1);
    expect(touchRule).toBeGreaterThan(phoneRule);
  });

  it("a desktop keeps its density: the base sizes are untouched", () => {
    expect(css).toMatch(/\.nav a \{[^}]*height: 33px/);
    expect(css).toMatch(/\.iconbtn \{ width: 30px; height: 30px;/);
    expect(css).toMatch(/\.top \.unl \{ height: 24px;/);
    expect(css).toMatch(/\.seg button, \.tabs \[role=tab\] \{ height: 30px;/);
    // and every raised size is behind a max-width guard, never global
    for (const r of ALL) {
      if (!/height: 44px/.test(r.body)) continue;
      const raised = [".nav a", ".mtabs a", ".top .iconbtn"].some((s) => splitSel(r.sel).includes(s));
      if (raised) expect(r.at.join(" "), r.sel).toMatch(/max-width: (700|1180)px/);
    }
  });
});

describe("History rows: the whole row is the recording's link", () => {
  const rule = (sel: string) => ALL.filter((r) => splitSel(r.sel).includes(sel));

  it("stretches the file-name link over its row instead of leaving an 18 px line", () => {
    const row = rule("#p-history .dt tbody tr:not(.sn)").filter((r) => r.body.includes("position: relative"));
    expect(row.length).toBe(1);
    expect(row[0].at).toContain("@media (max-width: 1180px)");
    const after = rule("#p-history .dt td.wrap .fcell a::after");
    expect(after.length).toBe(1);
    expect(after[0].body).toContain('content: ""');
    expect(after[0].body).toContain("position: absolute");
    expect(after[0].body).toContain("inset: 0");
    expect(after[0].at).toContain("@media (max-width: 1180px)");
  });

  it("keeps the row's own menu button above the stretched area", () => {
    const last = rule("#p-history .dt td:last-child").filter((r) => r.body.includes("z-index: 1"));
    expect(last.length).toBe(1);
    expect(last[0].body).toContain("position: relative");
  });

  it("gives the row 44 px, and leaves the snippet rows alone", () => {
    const row = rule("#p-history .dt tbody tr:not(.sn) td").filter((r) => r.body.includes("height: 44px"));
    expect(row.length).toBe(1);
    expect(css).toMatch(/#p-history \.dt tr\.sn \{ display: block; padding: 0 14px 8px;/);
  });
});
