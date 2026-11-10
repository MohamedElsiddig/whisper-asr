/**
 * #73 (owner-approved 10 Nov): the pure rules of Tone per app — the server's resolution order, the tile, the editor's
 * words, and every row of the Dictation page table (design/whisper-ui/mockups/p73-tone-per-app.md §6).
 */
import { describe, expect, it } from "vitest";
import type { Dictation } from "../api/types";
import { statusOf, stepsOf, textRowsOf, toneMetaOf } from "../lib/dictations";
import {
  addRuleError,
  categoryApps,
  changeCount,
  knownName,
  normaliseMatch,
  rebaseTones,
  resolveTone,
  resolvedWhy,
  ruleName,
  saveRefusal,
  seenMatch,
  seenName,
  tileSummary,
  toneWords,
  tryTarget,
  valueWord,
} from "../lib/tones";
import { dict } from "./dictationFixtures";
import { BUILTIN, DEFAULTS, RULES, SEEN, answer } from "./toneFixtures";

describe("#73 resolveTone: the server's order", () => {
  it("a site rule beats an app rule, which beats the site's category, the app's category, then the default", () => {
    const s = {
      ...DEFAULTS,
      rules: [
        { match: "com.google.Chrome", name: null, tone: "plain" as const },
        { match: "site:gmail", name: null, tone: "casual" as const },
      ],
    };
    expect(resolveTone(s, BUILTIN, "com.google.Chrome", "gmail")).toEqual({ tone: "casual", source: "rule", match: "site:gmail" });
    // no site rule for slack → the app rule wins over the site's category
    expect(resolveTone(s, BUILTIN, "com.google.Chrome", "slack")).toEqual({ tone: "plain", source: "rule", match: "com.google.Chrome" });
    // no rules: the site's category beats the browser category
    expect(resolveTone(DEFAULTS, BUILTIN, "com.google.Chrome", "gmail")).toEqual({ tone: "formal", source: "site", match: "site:gmail" });
    expect(resolveTone(DEFAULTS, BUILTIN, "com.apple.mail", null)).toEqual({ tone: "formal", source: "category", match: "email" });
    expect(resolveTone(DEFAULTS, BUILTIN, "com.apple.iWork.Pages", null)).toEqual({ tone: "light", source: "default", match: null });
    expect(resolveTone(DEFAULTS, BUILTIN, null, null)).toEqual({ tone: "light", source: "default", match: null });
  });

  it("`default` follows the default tone; matching is case-insensitive; prefixes match; an unknown site is ignored", () => {
    const s = { ...DEFAULTS, default: "standard" as const, rules: [{ match: "COM.APPLE.NOTES", name: null, tone: "default" as const }] };
    expect(resolveTone(s, BUILTIN, "com.apple.notes", null)).toEqual({ tone: "standard", source: "rule", match: "COM.APPLE.NOTES" });
    // browser = default → the default tone
    expect(resolveTone(s, BUILTIN, "com.apple.Safari", null)).toEqual({ tone: "standard", source: "category", match: "browser" });
    expect(resolveTone(DEFAULTS, BUILTIN, "com.jetbrains.pycharm", null)).toEqual({ tone: "plain", source: "category", match: "code" });
    expect(resolveTone(DEFAULTS, BUILTIN, "com.apple.Safari", "nope")).toEqual({ tone: "light", source: "category", match: "browser" });
  });

  it("the why words after a tone tag", () => {
    expect(resolvedWhy({ source: "category", match: "email" }, BUILTIN.sites)).toBe("Email (built-in)");
    expect(resolvedWhy({ source: "site", match: "site:gmail" }, BUILTIN.sites)).toBe("Email (built-in site Gmail)");
    expect(resolvedWhy({ source: "rule", match: "x" }, BUILTIN.sites)).toBe("your rule");
    expect(resolvedWhy({ source: "default", match: null }, BUILTIN.sites)).toBe("default");
    expect(resolvedWhy({ source: "category", match: "code" }, BUILTIN.sites)).toBe("Code & terminals (built-in)");
  });

  it("Try an app's input: site:<key> is a site, anything else an app id", () => {
    expect(tryTarget(" site:Gmail ")).toEqual({ site: "gmail" });
    expect(tryTarget("com.apple.mail")).toEqual({ app_id: "com.apple.mail" });
    expect(tryTarget("  ")).toBeNull();
  });
});

describe("#73 the tile and the editor's words", () => {
  it("tile summary: the four effective category tones + the default", () => {
    expect(tileSummary(DEFAULTS)).toBe("email Formal · chat Casual · code Plain · others Light");
    expect(tileSummary({ ...DEFAULTS, default: "standard", categories: { ...DEFAULTS.categories, chat: "default", code: "off" } })).toBe(
      "email Formal · chat Standard · code Off · others Standard",
    );
  });

  it("value words: Default (Light)", () => {
    expect(valueWord("default", "light")).toBe("Default (Light)");
    expect(valueWord("off", "light")).toBe("Off");
  });

  it("names: a rule's name, a site, a seen app, a built-in, else the id", () => {
    const a = answer();
    expect(ruleName({ match: "com.apple.Notes", name: "Notes" }, a)).toBe("Notes");
    expect(ruleName({ match: "site:whatsapp", name: null }, a)).toBe("WhatsApp (site)");
    expect(ruleName({ match: "com.apple.iWork.Pages", name: null }, a)).toBe("Pages");
    expect(ruleName({ match: "com.apple.MobileSMS", name: null }, a)).toBe("Messages");
    expect(ruleName({ match: "org.example.unknown", name: null }, a)).toBe("org.example.unknown");
    expect(knownName("site:nope", a)).toBeNull();
    expect(seenName(SEEN[3], BUILTIN.sites)).toBe("Google Chrome · Gmail");
    expect(seenMatch(SEEN[3])).toBe("site:gmail");
    expect(seenMatch(SEEN[0])).toBe("com.tinyspeck.slackmacgap");
  });

  it("adding a rule: duplicates (case-insensitive), empty, unknown site", () => {
    const a = answer();
    expect(addRuleError("com.apple.notes", RULES.rules, a, "light")).toBe("Notes already has a rule (Standard) — change it in the list.");
    expect(addRuleError("SITE:WhatsApp", RULES.rules, a, "light")).toBe("WhatsApp (site) already has a rule (Light) — change it in the list.");
    expect(addRuleError("   ", RULES.rules, a, "light")).toMatch(/^Type an app id/);
    expect(addRuleError("site:nope", RULES.rules, a, "light")).toBe("Unknown site — use one of site:gmail, site:outlook, site:slack, site:whatsapp.");
    expect(addRuleError("com.apple.Pages", RULES.rules, a, "light")).toBeNull();
    expect(normaliseMatch("  Site: Gmail ")).toBe("site:gmail");
    expect(normaliseMatch(" com.apple.Notes ")).toBe("com.apple.Notes");
  });

  it("the unsaved change count: default, each category, each rule added / removed / changed", () => {
    expect(changeCount(RULES, RULES)).toBe(0);
    expect(changeCount(RULES, { ...RULES, default: "formal" })).toBe(1);
    expect(changeCount(RULES, { ...RULES, categories: { ...RULES.categories, chat: "standard", code: "light" } })).toBe(2);
    const rules = [{ ...RULES.rules[0], tone: "formal" as const }, RULES.rules[2], { match: "x.y", name: null, tone: "plain" as const }];
    expect(changeCount(RULES, { ...RULES, rules })).toBe(3); // changed + removed + added
  });

  it("a renamed rule counts as a change", () => {
    expect(changeCount(RULES, { ...RULES, rules: [{ ...RULES.rules[0], name: "Notes app" }, ...RULES.rules.slice(1)] })).toBe(1);
  });

  it("rebase (a save after Changed elsewhere): your edits win, the rest keeps the server's value", () => {
    const draft = {
      ...RULES,
      default: "standard" as const,
      categories: { ...RULES.categories, chat: "light" as const },
      // Notes retoned, 1Password removed, Pages added
      rules: [{ ...RULES.rules[0], tone: "formal" as const }, RULES.rules[2], { match: "com.apple.iWork.Pages", name: "Pages", tone: "plain" as const }],
    };
    const server = {
      ...RULES,
      categories: { ...RULES.categories, code: "light" as const, chat: "formal" as const },
      // elsewhere: WhatsApp removed, Slack added, Notes retoned
      rules: [{ ...RULES.rules[0], tone: "casual" as const }, RULES.rules[1], { match: "com.tinyspeck.slackmacgap", name: "Slack", tone: "casual" as const }],
    };
    expect(rebaseTones(RULES, draft, server)).toEqual({
      default: "standard",
      categories: { email: "formal", chat: "light", code: "light", browser: "default" },
      rules: [
        { match: "com.apple.Notes", name: "Notes", tone: "formal" },
        { match: "com.tinyspeck.slackmacgap", name: "Slack", tone: "casual" },
        { match: "com.apple.iWork.Pages", name: "Pages", tone: "plain" },
      ],
    });
    // nothing changed elsewhere: the rebase is the draft
    expect(rebaseTones(RULES, draft, RULES)).toEqual(draft);
  });

  it("a 422's detail names the rule", () => {
    expect(saveRefusal("rules[1].match: duplicate")).toEqual({ text: "Rule 2: duplicate", rule: 1 });
    expect(saveRefusal("default must be one of light")).toEqual({ text: "default must be one of light", rule: null });
    expect(saveRefusal(null).text).toBe("The app refused these settings.");
  });

  it("built-in apps: this platform's names, the full list in the title, the sites", () => {
    expect(categoryApps("email", BUILTIN, "mac")).toEqual({ short: "Mail, Outlook · sites Gmail, Outlook", full: "Mail, Outlook, KMail · sites Gmail, Outlook" });
    expect(categoryApps("code", BUILTIN, "linux").short).toBe("Konsole");
    expect(categoryApps("browser", BUILTIN, "mac").short).toBe("Safari, Chrome · a known site follows its category, other sites the default");
  });
});

// ---------------------------------------------------------------- 73-4 the Dictation page (spec §6)
const at = "2026-11-10T09:00:00.000Z";
const take = (o: { app?: Dictation["app"]; cleanup?: object; translate?: object; mode?: Dictation["mode"]; client?: Dictation["client"] }) =>
  dict({
    id: "t",
    mode: o.mode ?? "dictate",
    target: o.mode === "translate" ? "en" : null,
    client: o.client ?? "mac",
    app: o.app === undefined ? { id: "com.apple.mail", name: "Mail" } : o.app,
    text: { spoken: "hello", cleaned: o.cleanup ? "Hello." : null, translated: o.translate ? "Hello." : null, delivered: o.cleanup ? "cleaned" : "spoken" },
    steps: {
      transcribe: { status: "ok", at, sec: 1, model: "turbo" },
      ...(o.translate ? { translate: { at, ...o.translate } } : {}),
      ...(o.cleanup ? { cleanup: { at, ...o.cleanup } } : {}),
      paste: { status: "pasted", at, via: "cmd-v" },
    } as Dictation["steps"],
  });
const step = (d: Dictation, key: string, long = false) => stepsOf(d, long).find((s) => s.key === key)!;

describe("#73-4 the tone on a take", () => {
  it("Formal · Mail — built-in: Email · 2.4 s", () => {
    const d = take({ cleanup: { status: "ok", style: "formal", sec: 2.4, tone: { source: "category", match: "email" } } });
    expect(step(d, "cleanup")).toMatchObject({ tone: "ok", word: "Cleaned up", detail: "Formal · Mail" });
    expect(step(d, "cleanup", true).detail).toBe("Formal · Mail — built-in: Email · 2.4 s");
    expect(toneMetaOf(d)).toBe("Formal");
  });

  it("Casual · Slack (site) — built-in site in Google Chrome: Chat", () => {
    const d = take({ app: { id: "com.google.Chrome", name: "Google Chrome", site: "slack" }, cleanup: { status: "ok", style: "casual", sec: 1.9, tone: { source: "site", match: "site:slack" } } });
    expect(step(d, "cleanup").detail).toBe("Casual · Slack (site)");
    expect(step(d, "cleanup", true).detail).toBe("Casual · Slack (site) — built-in site in Google Chrome: Chat · 1.9 s");
  });

  it("Plain · Terminal — rules, no text model", () => {
    const d = take({ app: { id: "com.apple.Terminal", name: "Terminal" }, cleanup: { status: "ok", style: "plain", sec: 0.01, model: null, tone: { source: "category", match: "code" } } });
    expect(step(d, "cleanup").detail).toBe("Plain · Terminal");
    expect(step(d, "cleanup", true).detail).toBe("Plain · Terminal — built-in: Code & terminals · rules, no text model");
  });

  it("Translated → English  Standard · Notes — your rule · 1.2 s", () => {
    const d = take({ mode: "translate", app: { id: "com.apple.Notes", name: "Notes" }, translate: { status: "ok", path: "text_model", sec: 1.2, style: "standard", tone: { source: "rule", match: "com.apple.Notes" } } });
    expect(step(d, "translate")).toMatchObject({ word: "Translated → English", detail: "Standard · Notes" });
    expect(step(d, "translate", true).detail).toBe("Standard · Notes — your rule · 1.2 s");
    expect(toneMetaOf(d)).toBe("Standard");
  });

  it("Off · 1Password: a neutral Not cleaned, the status stays Pasted", () => {
    const d = take({ app: { id: "com.1password.1password", name: "1Password" }, cleanup: { status: "skipped", style: "off", reason: "tone:off", tone: { source: "rule", match: "com.1password.1password" } } });
    expect(step(d, "cleanup")).toEqual({ key: "cleanup", tone: "off", word: "Not cleaned", detail: "Off · 1Password" });
    expect(step(d, "cleanup", true).detail).toBe("Off · 1Password — your rule — pasted as spoken");
    expect(statusOf(d)).toEqual({ tone: "ok", word: "Pasted", why: "" });
    expect(textRowsOf(d).find((r) => r.key === "cleaned")!.note).toBe("not cleaned — Off · 1Password (your rule)");
    expect(toneMetaOf(d)).toBe("Off");
  });

  it("Light · default — no rule or category for Pages", () => {
    const d = take({ app: { id: "com.apple.iWork.Pages", name: "Pages" }, cleanup: { status: "ok", style: "light", sec: 1.6, tone: { source: "default", match: null } } });
    expect(step(d, "cleanup").detail).toBe("Light · default");
    expect(step(d, "cleanup", true).detail).toBe("Light · default — no rule or category for Pages · 1.6 s");
  });

  it("a site rule: Light · WhatsApp (site) — your rule", () => {
    const d = take({ app: { id: "com.google.Chrome", name: "Google Chrome", site: "whatsapp" }, cleanup: { status: "ok", style: "light", sec: 1, tone: { source: "rule", match: "site:whatsapp" } } });
    expect(step(d, "cleanup", true).detail).toBe("Light · WhatsApp (site) — your rule · 1 s");
  });

  it("an explicit style says only the style", () => {
    const d = take({ cleanup: { status: "ok", style: "standard", sec: 2, tone: { source: "explicit", match: null } } });
    expect(step(d, "cleanup").detail).toBe("Standard");
    expect(step(d, "cleanup", true).detail).toBe("Standard — the style the app sent · 2 s");
  });

  it("older takes (no tone) are unchanged; a translation with no style line says nothing about the tone", () => {
    const d = take({ cleanup: { status: "ok", style: "light", sec: 2.4 } });
    expect(step(d, "cleanup").detail).toBe("light");
    expect(step(d, "cleanup", true).detail).toBe("light · 2.4 s");
    expect(toneMetaOf(d)).toBe("");
    const t = take({ mode: "translate", translate: { status: "ok", path: "text_model", sec: 1.2, style: null, tone: { source: "rule", match: "x" } } });
    expect(step(t, "translate").detail).toBe("");
    expect(toneWords(t.steps.translate, t)).toBeNull();
    expect(toneMetaOf(t)).toBe("");
  });

  it("a Linux take with no app name", () => {
    const d = take({ client: "linux", app: null, cleanup: { status: "ok", style: "light", sec: 1, tone: { source: "default", match: null } } });
    expect(step(d, "cleanup", true).detail).toBe("Light · default — no rule or category for Linux desktop · 1 s");
  });
});
