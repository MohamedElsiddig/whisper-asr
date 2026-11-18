import { describe, expect, it } from "vitest";
import { hrefFor, parseHash } from "../lib/router";
import {
  firstSection,
  parseSystemUrl,
  SYSTEM_LAYOUT,
  sectionsOf,
  systemCrumbText,
  systemUrl,
  tabOfSection,
  type SystemLoc,
} from "../lib/systemSections";

/** #71 rulings · 1: the System URL `#/system?tab=<tab>&sec=<section>`. */
describe("#71 System sections registry", () => {
  it("has the approved section ids, in tile order", () => {
    expect(SYSTEM_LAYOUT.map((t) => [t.tab, sectionsOf(t.tab).map((s) => s.id)])).toEqual([
      ["machine", ["this-machine", "dictation", "assistant", "workers", "models", "voices"]],
      ["dictionary", ["dictionary"]],
      ["text", ["text-model", "tone-per-app", "documents", "prompts"]],
      ["storage", ["retention", "transcription", "notes", "access", "api-keys"]],
      ["connections", ["home-assistant", "lm-proxy", "connectors", "calendars"]],
    ]);
    expect(firstSection("storage")).toBe("retention");
    expect(tabOfSection("lm-proxy")).toBe("connections");
  });

  it("round-trips every section through its canonical URL", () => {
    for (const t of SYSTEM_LAYOUT) {
      for (const s of sectionsOf(t.tab)) {
        const loc: SystemLoc = { tab: t.tab, sec: s.id };
        expect(parseSystemUrl(systemUrl(loc))).toEqual(loc);
        expect(hrefFor.systemSection(s.id)).toBe(systemUrl(loc));
      }
    }
  });

  it("drops sec for a tab's first section; bare #/system is machine / this-machine", () => {
    expect(systemUrl({ tab: "machine", sec: "this-machine" })).toBe("#/system");
    expect(systemUrl({ tab: "text", sec: "text-model" })).toBe("#/system?tab=text");
    expect(systemUrl({ tab: "machine", sec: "workers" })).toBe("#/system?tab=machine&sec=workers");
    expect(systemUrl({ tab: "storage", sec: "api-keys" })).toBe("#/system?tab=storage&sec=api-keys");
    expect(parseSystemUrl("#/system")).toEqual({ tab: "machine", sec: "this-machine" });
  });

  it("#73: the Mac's \"Edit Tone per app ↗\" link lands on Text & documents · Tone per app (and ?sec= alone infers the tab)", () => {
    expect(parseSystemUrl("#/system?tab=text&sec=tone-per-app")).toEqual({ tab: "text", sec: "tone-per-app" });
    expect(parseSystemUrl("#/system?sec=tone-per-app")).toEqual({ tab: "text", sec: "tone-per-app" });
    expect(systemUrl({ tab: "text", sec: "tone-per-app" })).toBe("#/system?tab=text&sec=tone-per-app");
    expect(hrefFor.systemSection("tone-per-app")).toBe("#/system?tab=text&sec=tone-per-app");
  });

  it("aliases: workers, docs, models, transcription, dictation and the legacy ?providers", () => {
    expect(parseSystemUrl("#/system?tab=workers")).toEqual({ tab: "machine", sec: "workers" });
    expect(parseSystemUrl("#/system?tab=docs")).toEqual({ tab: "text", sec: "documents" });
    expect(parseSystemUrl("#/system?tab=models")).toEqual({ tab: "machine", sec: "models" });
    expect(parseSystemUrl("#/system?tab=transcription")).toEqual({ tab: "storage", sec: "transcription" });
    expect(parseSystemUrl("#/system?tab=dictation")).toEqual({ tab: "machine", sec: "dictation" });
    expect(parseSystemUrl("#/system?providers")).toEqual({ tab: "text", sec: "documents" });
    // an explicit tab outranks ?providers
    expect(parseSystemUrl("#/system?providers&tab=storage")).toEqual({ tab: "storage", sec: "retention" });
    expect(hrefFor.systemTab("models")).toBe("#/system?tab=models");
  });

  it("?sec= alone infers the tab", () => {
    expect(parseSystemUrl("#/system?sec=models")).toEqual({ tab: "machine", sec: "models" });
    expect(parseSystemUrl("#/system?sec=api-keys")).toEqual({ tab: "storage", sec: "api-keys" });
  });

  it("unknown values fall back: unknown sec → the tab's first section; unknown tab → machine", () => {
    expect(parseSystemUrl("#/system?tab=storage&sec=bogus")).toEqual({ tab: "storage", sec: "retention" });
    expect(parseSystemUrl("#/system?tab=bogus")).toEqual({ tab: "machine", sec: "this-machine" });
    expect(parseSystemUrl("#/system?sec=bogus")).toEqual({ tab: "machine", sec: "this-machine" });
    expect(parseSystemUrl("#/system?tab=")).toEqual({ tab: "machine", sec: "this-machine" });
  });

  it("a sec from another tab is ignored: the tab wins and opens its first section", () => {
    expect(parseSystemUrl("#/system?tab=text&sec=workers")).toEqual({ tab: "text", sec: "text-model" });
    expect(parseSystemUrl("#/system?tab=connections&sec=api-keys")).toEqual({ tab: "connections", sec: "home-assistant" });
  });

  it("the router keeps only what the URL asked for", () => {
    expect(parseHash("#/system")).toEqual({ page: "system", jobId: null, t: null });
    expect(parseHash("#/system?sec=voices")).toMatchObject({ tab: "machine", sec: "voices" });
    expect(parseHash("#/system?tab=text")).toEqual({ page: "system", jobId: null, t: null, tab: "text" });
  });

  it("crumb text names the tab and the section", () => {
    expect(systemCrumbText({ tab: "machine", sec: "workers" })).toBe("Machines & models · Workers");
    expect(systemCrumbText({ tab: "storage", sec: "api-keys" })).toBe("Storage & access · API keys");
    expect(systemCrumbText({ tab: "connections", sec: "lm-proxy" })).toBe("Connections · LM Studio proxy");
  });
});
