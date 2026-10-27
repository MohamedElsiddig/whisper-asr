import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

// Read the real stylesheet (Vitest stubs CSS imports with css:false).
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8"); // vitest runs from web/

/** WCAG relative luminance / contrast for #rrggbb. */
const lum = (hex: string) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const ratio = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
  return (x + 0.05) / (y + 0.05);
};
/** First value of a custom property inside a block that starts with `selector {`. */
function token(selector: string, name: string): string {
  const start = css.indexOf(`${selector} {`);
  expect(start, `block ${selector}`).toBeGreaterThanOrEqual(0);
  const block = css.slice(start, css.indexOf("}", start));
  const m = block.match(new RegExp(`${name.replace(/-/g, "\\-")}:\\s*(#[0-9a-fA-F]{6})`));
  expect(m, `${name} in ${selector}`).not.toBeNull();
  return m![1];
}

describe("change 19: button/control outlines ≥ 3:1", () => {
  for (const [theme, sel] of [["light", ":root"], ["dark", "[data-theme=dark]"]] as const) {
    it(`${theme}: --btn-border vs --surface and --inset`, () => {
      const border = token(sel, "--btn-border");
      for (const bg of ["--surface", "--inset"]) {
        const r = ratio(border, token(sel, bg));
        expect(r, `${theme} ${border} on ${bg}`).toBeGreaterThanOrEqual(3);
      }
    });
  }
  it("uses the approved values", () => {
    expect(token(":root", "--btn-border")).toBe("#838b9b");
    expect(token("[data-theme=dark]", "--btn-border")).toBe("#646e83");
  });
});

describe("change 52e6: the `Others` speaker chip reaches 4.5:1 in light", () => {
  it("light: `--faint` on `--inset` (was `--muted` at 4.48:1)", () => {
    const r = ratio(token(":root", "--faint"), token(":root", "--inset"));
    expect(r, `light ${token(":root", "--faint")} on ${token(":root", "--inset")}`).toBeGreaterThanOrEqual(4.5);
    // and the rule that applies it is light-only: dark keeps the shipped `--muted` chip
    expect(css).toMatch(/:root:not\(\[data-theme=dark\]\) \.spk\.oth \{ color: var\(--faint\); \}/);
    expect(css).toMatch(/\.spk\.oth \{ background: var\(--inset\); color: var\(--muted\);/);
  });
  it("dark: unchanged and still ≥ 4.5:1", () => {
    const r = ratio(token("[data-theme=dark]", "--muted"), token("[data-theme=dark]", "--inset"));
    expect(r).toBeGreaterThanOrEqual(4.5);
  });
});
