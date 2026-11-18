/**
 * #71 (approved 9 Nov, layout d): the System page as tabs → sections. One registry decides the tile order, the
 * section titles (tile, crumb), the URL (`#/system?tab=<tab>&sec=<section>`) and the old deep-link aliases.
 *
 * URL rules (tech-lead rulings, #71 · 1):
 *  - kebab ids; the canonical URL drops `sec` when it is the tab's first section, and `#/system` alone is
 *    machine / this-machine;
 *  - `?sec=` alone infers its tab; a `sec` from another tab is ignored (the tab wins, first section);
 *  - aliases: `?tab=workers` → machine/workers, `?tab=docs` and the legacy `?providers` → text/documents,
 *    `?tab=models` → machine/models, and the spec's checklist links `?tab=transcription` → storage/transcription
 *    and `?tab=dictation` → machine/dictation (under option C neither section moved tab);
 *  - anything unknown falls back to the tab's first section, or machine / this-machine.
 *
 * Nothing here is remembered between visits (owner, 29 Oct 2026): every plain visit starts at the first section.
 * Only types are imported from the router, so there is no import cycle (the router imports this file).
 */
import { useSyncExternalStore } from "react";
import type { SystemTab } from "./router";

export type SystemSectionId =
  | "this-machine"
  | "dictation"
  | "assistant"
  | "workers"
  | "models"
  | "voices"
  | "dictionary"
  | "text-model"
  | "tone-per-app"
  | "documents"
  | "prompts"
  | "retention"
  | "transcription"
  | "notes"
  | "access"
  | "api-keys"
  | "home-assistant"
  | "lm-proxy"
  | "connectors"
  | "calendars";

export interface SystemSectionDef {
  id: SystemSectionId;
  /** Tile title and the crumb's second half ("System / Machines & models · Workers"). */
  title: string;
}
export interface SystemGroupDef {
  /** Shown above its tiles only on a tab with two or more groups (desktop only). */
  label: string;
  sections: SystemSectionDef[];
}
export interface SystemTabDef {
  tab: SystemTab;
  label: string;
  groups: SystemGroupDef[];
}

export const SYSTEM_LAYOUT: readonly SystemTabDef[] = [
  {
    tab: "machine",
    label: "Machines & models",
    groups: [
      // #75-3 A (owner, 10 Nov): the Assistant has its own tile, right after Dictation (its key lives there).
      {
        label: "This machine",
        sections: [
          { id: "this-machine", title: "This machine" },
          { id: "dictation", title: "Dictation" },
          { id: "assistant", title: "Assistant" },
        ],
      },
      { label: "Workers & models", sections: [{ id: "workers", title: "Workers" }, { id: "models", title: "Models" }, { id: "voices", title: "Voices" }] },
    ],
  },
  { tab: "dictionary", label: "Dictionary", groups: [{ label: "", sections: [{ id: "dictionary", title: "Dictionary" }] }] },
  {
    tab: "text",
    label: "Text & documents",
    groups: [
      // #73-1 A (owner, 10 Nov): Tone per app sits in Wording, after Text model.
      { label: "Wording", sections: [{ id: "text-model", title: "Text model" }, { id: "tone-per-app", title: "Tone per app" }] },
      // #81-1 A (owner, 13 Nov): the provider keys are their own "Cloud" group; the section id stays `documents`.
      { label: "Cloud", sections: [{ id: "documents", title: "Cloud AI" }] },
      { label: "Documents", sections: [{ id: "prompts", title: "Prompts" }] },
    ],
  },
  {
    tab: "storage",
    label: "Storage & access",
    groups: [
      {
        label: "",
        sections: [
          { id: "retention", title: "Retention" },
          { id: "transcription", title: "Transcription defaults" },
          // #79-12 (owner, 11 Nov): the Notes tile after Transcription defaults.
          { id: "notes", title: "Notes" },
          { id: "access", title: "Access password" },
          { id: "api-keys", title: "API keys" },
        ],
      },
    ],
  },
  {
    tab: "connections",
    label: "Connections",
    groups: [{ label: "", sections: [{ id: "home-assistant", title: "Home Assistant" }, { id: "lm-proxy", title: "LM Studio proxy" }, { id: "connectors", title: "Connectors" }, { id: "calendars", title: "Calendars" }] }],
  },
];

const TAB_DEF = new Map(SYSTEM_LAYOUT.map((t) => [t.tab, t]));
const SECTION_TAB = new Map<SystemSectionId, SystemTab>();
const SECTION_DEF = new Map<SystemSectionId, SystemSectionDef>();
for (const t of SYSTEM_LAYOUT) for (const g of t.groups) for (const s of g.sections) {
  SECTION_TAB.set(s.id, t.tab);
  SECTION_DEF.set(s.id, s);
}

const isTab = (v: string | null | undefined): v is SystemTab => v != null && TAB_DEF.has(v as SystemTab);
export const isSystemSectionId = (v: string | null | undefined): v is SystemSectionId => v != null && SECTION_TAB.has(v as SystemSectionId);

/** The tab's sections in tile order. */
export const sectionsOf = (tab: SystemTab): SystemSectionDef[] => TAB_DEF.get(tab)?.groups.flatMap((g) => g.sections) ?? [];
export const firstSection = (tab: SystemTab): SystemSectionId => sectionsOf(tab)[0].id;
export const tabOfSection = (sec: SystemSectionId): SystemTab => SECTION_TAB.get(sec)!;
export const tabLabel = (tab: SystemTab): string => TAB_DEF.get(tab)?.label ?? "";
export const sectionTitle = (sec: SystemSectionId): string => SECTION_DEF.get(sec)?.title ?? "";
export const tabDef = (tab: SystemTab): SystemTabDef => TAB_DEF.get(tab)!;

/** Retired `?tab=` ids that now open a section (#56m + #71). */
export const SYSTEM_TAB_ALIASES = {
  workers: { tab: "machine", sec: "workers" },
  docs: { tab: "text", sec: "documents" },
  models: { tab: "machine", sec: "models" },
  transcription: { tab: "storage", sec: "transcription" },
  dictation: { tab: "machine", sec: "dictation" },
} as const satisfies Record<string, SystemLoc>;
export type SystemTabAlias = keyof typeof SYSTEM_TAB_ALIASES;
export const isSystemTabAlias = (v: string | null | undefined): v is SystemTabAlias =>
  v != null && Object.prototype.hasOwnProperty.call(SYSTEM_TAB_ALIASES, v);

/** Where the System page is: always a full, valid pair. */
export interface SystemLoc {
  tab: SystemTab;
  sec: SystemSectionId;
}
export const DEFAULT_SYSTEM_LOC: SystemLoc = { tab: "machine", sec: "this-machine" };

/** What the query asked for, before defaults (the router keeps only what was explicit). */
export function parseSystemQuery(query: string): { tab?: SystemTab; sec?: SystemSectionId } {
  const p = new URLSearchParams(query);
  const rawTab = p.get("tab");
  const rawSec = p.get("sec");
  if (isSystemTabAlias(rawTab)) return { ...SYSTEM_TAB_ALIASES[rawTab] };
  if (isTab(rawTab)) {
    return isSystemSectionId(rawSec) && tabOfSection(rawSec) === rawTab ? { tab: rawTab, sec: rawSec } : { tab: rawTab };
  }
  if (isSystemSectionId(rawSec)) return { tab: tabOfSection(rawSec), sec: rawSec };
  if (rawTab == null && p.has("providers")) return { tab: "text", sec: "documents" };
  return {};
}

/** `#/system?…` (or only the part after `?`) → the tab and section to show. */
export function parseSystemUrl(hash: string = window.location.hash): SystemLoc {
  const q = parseSystemQuery(hash.includes("?") ? hash.slice(hash.indexOf("?") + 1) : "");
  const tab = q.tab ?? "machine";
  return { tab, sec: q.sec ?? firstSection(tab) };
}

/** The canonical URL of a location. */
export function systemUrl(loc: SystemLoc): string {
  const first = loc.sec === firstSection(loc.tab);
  if (first) return loc.tab === "machine" ? "#/system" : `#/system?tab=${loc.tab}`;
  return `#/system?tab=${loc.tab}&sec=${loc.sec}`;
}

/** "Machines & models · Workers" — the top bar prints it after "System /". */
export const systemCrumbText = (loc: SystemLoc): string => `${tabLabel(loc.tab)} · ${sectionTitle(loc.sec)}`;

// ---- the crumb store: the page writes where it is, the top bar reads it (no context needed across the shell).
let crumb: string | null = null;
const listeners = new Set<() => void>();
/** The System page calls this on every move and with null when it unmounts. */
export function setSystemCrumb(loc: SystemLoc | null) {
  const next = loc ? systemCrumbText(loc) : null;
  if (next === crumb) return;
  crumb = next;
  for (const f of listeners) f();
}
const subscribe = (f: () => void) => {
  listeners.add(f);
  return () => void listeners.delete(f);
};
const read = () => crumb;
/** The crumb text while the System page is mounted, else null. */
export function useSystemCrumb(): string | null {
  return useSyncExternalStore(subscribe, read, read);
}
