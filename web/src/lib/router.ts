import { useSyncExternalStore } from "react";
import { dictationHref, parseDictationFilters, type DictationFilters } from "./dictations";
import { historyHref, parseHistoryFilters, type HistoryFilters } from "./history";
import { parseSystemQuery, systemUrl, tabOfSection, type SystemSectionId, type SystemTabAlias } from "./systemSections";

/**
 * Change 52a (approved 2026-10-27): four pages. `job` is the transcript hub (`#/job/{id}`), reached from
 * History — it lights **History** in the nav. Compare and Clean up are tabs of it, not pages; the Search page
 * folded into History. The old hashes keep working through `legacyRedirect`.
 */
export type Page = "transcribe" | "history" | "dictation" | "people" | "job" | "system" | "api";

/**
 * Design change 32a: the System page's sections (`#/system?tab=<id>`); #33 appended `text`.
 * Change 51 (approved): `dictionary` splits the vocabulary out of `text` — it is inserted **before**
 * `text`, whose id stays "text" so old `?tab=text` bookmarks and in-app links still open Wording.
 */
/*
 * #56m option A (approved 2026-10-29, MU56): five tabs — Machines & models (`machine` = This machine + Workers &
 * models) · Dictionary · Text & documents (`text` = Wording + Documents) · Storage & access · Connections. Group ids
 * reuse the first member's id, so `?tab=machine|text|storage|dictionary` links work unchanged; the two retired ids
 * are **sections**: `?tab=workers` opens Machines & models at its WORKERS & MODELS heading, `?tab=docs` opens Text
 * & documents at DOCUMENTS.
 */
export const SYSTEM_TABS = ["machine", "dictionary", "text", "storage", "connections"] as const;
export type SystemTab = (typeof SYSTEM_TABS)[number];
export const isSystemTab = (v: string | null | undefined): v is SystemTab =>
  v != null && (SYSTEM_TABS as readonly string[]).includes(v);
/* #71: the sections inside each tab (and the retired `workers` / `docs` / new `models` aliases) live in
   lib/systemSections.ts. */

/**
 * Change 52c: the tabs under a finished recording's header. `Speakers` (P4) and `Action items` (P5) join this
 * list when their phase ships — never rendered as disabled placeholders.
 */
export const JOB_TABS = ["transcript", "speakers", "compare", "cleanup", "summary"] as const;
export type JobTab = (typeof JOB_TABS)[number];
export const isJobTab = (v: string | null | undefined): v is JobTab =>
  v != null && (JOB_TABS as readonly string[]).includes(v);

export interface Route {
  page: Page;
  jobId: string | null;
  /** System page deep link. Unknown or missing `?tab=` values stay undefined (the page picks a default). */
  tab?: SystemTab;
  /** #71: the open section (`?sec=`, or the section an alias such as `?tab=workers` stands for). */
  sec?: SystemSectionId;
  /** Change 52c: the open transcript's tab (`#/job/{id}?tab=compare`). */
  jobTab?: JobTab;
  /** Change 35d: `#/job/{id}?t=812.4` — the second to open the transcript at; null when absent. */
  t: number | null;
  /** Change 52b: the History filters, in the URL (`#/history?q=…&lang=…&range=…&model=…`). */
  q?: HistoryFilters["q"];
  lang?: HistoryFilters["lang"];
  range?: HistoryFilters["range"];
  model?: HistoryFilters["model"];
  source?: HistoryFilters["source"];
  status?: HistoryFilters["status"];
  filtered?: boolean;
  /** Change 41: `&by=meaning` — the meaning mode is on for this link. */
  by?: boolean;
  /** #72: the Dictation page's filters (`#/dictation?q=…&client=…&status=…&mode=…&range=…`). */
  dictation?: Partial<DictationFilters>;
}

const parseAt = (raw: string | null): number | null => {
  if (raw == null || raw.trim() === "") return null;
  const n = Number(raw);
  return isFinite(n) && n >= 0 ? n : null;
};

/** Hash routes, so deep links work without server-side SPA fallback: #/ #/job/:id #/history #/system #/api-docs */
export function parseHash(hash: string): Route {
  const [rawPath, rawQuery = ""] = hash.replace(/^#/, "").split("?");
  const path = rawPath || "/";
  const params = new URLSearchParams(rawQuery);
  const m = path.match(/^\/job\/([^/]+)/);
  if (m) {
    const tab = params.get("tab");
    return {
      page: "job",
      jobId: decodeURIComponent(m[1]),
      ...(isJobTab(tab) ? { jobTab: tab } : {}),
      t: parseAt(params.get("t")),
    };
  }
  // Change 52c: the retired Compare and Clean up pages open the same recording on their tab. The URL is
  // rewritten by `legacyRedirect` on mount; parsing them here means a deep link works before that lands.
  const c = path.match(/^\/compare\/([^/]+)/);
  if (c) return { page: "job", jobId: decodeURIComponent(c[1]), jobTab: "compare", t: null };
  const cl = path.match(/^\/cleanup\/([^/]+)/);
  if (cl) return { page: "job", jobId: decodeURIComponent(cl[1]), jobTab: "cleanup", t: null };
  // Change 52b: the retired Search page is History with a query.
  if (path.startsWith("/history") || path.startsWith("/search")) {
    return { page: "history", jobId: null, t: null, ...parseHistoryFilters(rawQuery) };
  }
  // #72 (option B): every dictation take, on its own page.
  if (path === "/dictation" || path.startsWith("/dictation/")) {
    return { page: "dictation", jobId: null, t: null, dictation: parseDictationFilters(rawQuery) };
  }
  // #78-11 C (owner, 11 Nov): People & voices is its own page.
  if (path === "/people") return { page: "people", jobId: null, t: null };
  if (path.startsWith("/system")) {
    const q = parseSystemQuery(rawQuery);
    return { page: "system", jobId: null, t: null, ...(q.tab ? { tab: q.tab } : {}), ...(q.sec ? { sec: q.sec } : {}) };
  }
  if (path.startsWith("/api-docs")) return { page: "api", jobId: null, t: null };
  return { page: "transcribe", jobId: null, t: null };
}

/** `?t=` keeps one decimal ("812.4"), like the segment chips. */
const atQuery = (t: number) => `?t=${Number(t.toFixed(1))}`;

export const hrefFor = {
  transcribe: "#/",
  history: "#/history",
  /** #72: the Dictation page; `filteredDictation` keeps its filters. */
  dictation: "#/dictation",
  filteredDictation: (f: Partial<DictationFilters>) => dictationHref(f),
  people: "#/people",
  system: "#/system",
  api: "#/api-docs",
  /** Change 35d: `at` opens the job at that second (search jump). */
  job: (id: string, at?: number | null) =>
    `#/job/${encodeURIComponent(id)}${at != null && isFinite(at) && at >= 0 ? atQuery(at) : ""}`,
  /** Change 52c: one tab of the transcript hub; `at` keeps the search jump on the Transcript tab. */
  jobTab: (id: string, tab: JobTab, at?: number | null) =>
    `#/job/${encodeURIComponent(id)}?tab=${tab}${at != null && isFinite(at) && at >= 0 ? `&t=${Number(at.toFixed(1))}` : ""}`,
  /** Change 52b: the History page's own URL, filters included. */
  filtered: (f: Partial<HistoryFilters>) => historyHref(f),
  /** Deep link to one System section. `hrefFor.system` stays bare on purpose: the nav link always opens
   *  This machine (owner request, 29 Oct 2026); only an explicit `?tab=` opens another section. */
  systemTab: (id: SystemTab | SystemTabAlias) => `#/system?tab=${id}`,
  /** #71: one section of a System tab, canonical (`#/system?tab=machine&sec=models`). */
  systemSection: (sec: SystemSectionId) => systemUrl({ tab: tabOfSection(sec), sec }),
};

/**
 * Change 52a/52b/52c: the hashes that moved. Returns the URL they now have, or null for a current one.
 * The app rewrites the address bar with `replaceState` (no history entry, no reload), so an old bookmark
 * lands on the same content.
 */
export function legacyRedirect(hash: string): string | null {
  const [rawPath, rawQuery = ""] = hash.replace(/^#/, "").split("?");
  const path = rawPath || "/";
  const cmp = path.match(/^\/compare\/([^/]+)/);
  if (cmp) {
    // `?run=1` (the retired toolbar menu) still starts the comparison.
    const run = new URLSearchParams(rawQuery).get("run");
    return `#/job/${cmp[1]}?tab=compare${run === "1" ? "&run=1" : ""}`;
  }
  const cl = path.match(/^\/cleanup\/([^/]+)/);
  if (cl) return `#/job/${cl[1]}?tab=cleanup`;
  if (path === "/search" || path.startsWith("/search/")) return historyHref(parseHistoryFilters(rawQuery));
  return null;
}

export function navigate(href: string) {
  if (location.hash !== href) location.hash = href;
}

let cached = parseHash(location.hash);
let cachedHash = location.hash;
function snapshot() {
  if (location.hash !== cachedHash) {
    cachedHash = location.hash;
    cached = parseHash(cachedHash);
  }
  return cached;
}
const sub = (f: () => void) => {
  window.addEventListener("hashchange", f);
  return () => window.removeEventListener("hashchange", f);
};
export function useRoute(): Route {
  return useSyncExternalStore(sub, snapshot, snapshot);
}
