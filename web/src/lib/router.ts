import { useSyncExternalStore } from "react";
import { parseSearchFilters, searchHref, type SearchFilters } from "./search";

export type Page = "transcribe" | "history" | "search" | "system" | "api" | "compare" | "cleanup";

/**
 * Design change 32a: the System page's sections (`#/system?tab=<id>`); #33 appended `text`.
 * Change 51 (approved): `dictionary` splits the vocabulary out of `text` — it is inserted **before**
 * `text`, whose id stays "text" so old `?tab=text` bookmarks and in-app links still open Wording.
 */
export const SYSTEM_TABS = ["machine", "workers", "docs", "storage", "dictionary", "text"] as const;
export type SystemTab = (typeof SYSTEM_TABS)[number];
export const isSystemTab = (v: string | null | undefined): v is SystemTab =>
  v != null && (SYSTEM_TABS as readonly string[]).includes(v);

export interface Route {
  page: Page;
  jobId: string | null;
  /** System page deep link. Unknown or missing `?tab=` values stay undefined (the page picks a default). */
  tab?: SystemTab;
  /** Change 35d: `#/job/{id}?t=812.4` — the second to open the transcript at; null when absent. */
  t: number | null;
  /** Change 35a: the Search page's deep-linked state (`#/search?q=…&lang=…&range=…&filtered=1`). */
  q?: string;
  lang?: SearchFilters["lang"];
  range?: SearchFilters["range"];
  filtered?: boolean;
  /** Change 41: `#/search?q=…&by=meaning` — the meaning mode is on for this link. */
  by?: boolean;
}

const parseAt = (raw: string | null): number | null => {
  if (raw == null || raw.trim() === "") return null;
  const n = Number(raw);
  return isFinite(n) && n >= 0 ? n : null;
};

/** Hash routes, so deep links work without server-side SPA fallback: #/ #/job/:id #/history #/search #/system #/api-docs */
export function parseHash(hash: string): Route {
  const [rawPath, rawQuery = ""] = hash.replace(/^#/, "").split("?");
  const path = rawPath || "/";
  const m = path.match(/^\/job\/([^/]+)/);
  if (m) return { page: "transcribe", jobId: decodeURIComponent(m[1]), t: parseAt(new URLSearchParams(rawQuery).get("t")) };
  const c = path.match(/^\/compare\/([^/]+)/);
  if (c) return { page: "compare", jobId: decodeURIComponent(c[1]), t: null };
  // Change 46a: the cleaned-vs-original pair, a sibling of #/compare/{id}.
  const cl = path.match(/^\/cleanup\/([^/]+)/);
  if (cl) return { page: "cleanup", jobId: decodeURIComponent(cl[1]), t: null };
  if (path.startsWith("/history")) return { page: "history", jobId: null, t: null };
  if (path.startsWith("/search")) return { page: "search", jobId: null, t: null, ...parseSearchFilters(rawQuery) };
  if (path.startsWith("/system")) {
    const tab = new URLSearchParams(rawQuery).get("tab");
    return { page: "system", jobId: null, t: null, ...(isSystemTab(tab) ? { tab } : {}) };
  }
  if (path.startsWith("/api-docs")) return { page: "api", jobId: null, t: null };
  return { page: "transcribe", jobId: null, t: null };
}

/** `?t=` keeps one decimal ("812.4"), like the segment chips. */
const atQuery = (t: number) => `?t=${Number(t.toFixed(1))}`;

export const hrefFor = {
  transcribe: "#/",
  history: "#/history",
  search: (q?: string, opts?: { by?: boolean }) =>
    searchHref({ ...(q ? { q } : {}), ...(opts?.by ? { by: true } : {}) }),

  system: "#/system",
  api: "#/api-docs",
  /** Change 35d: `at` opens the job at that second (search jump). */
  job: (id: string, at?: number | null) =>
    `#/job/${encodeURIComponent(id)}${at != null && isFinite(at) && at >= 0 ? atQuery(at) : ""}`,
  compare: (id: string) => `#/compare/${encodeURIComponent(id)}`,
  /** Change 46a: the cleaned copy next to the original, one route, both copies on screen. */
  cleanup: (id: string) => `#/cleanup/${encodeURIComponent(id)}`,
  /** Deep link to one System section. `hrefFor.system` stays bare on purpose: it opens the section this
   *  browser remembers (the first one on a fresh browser), and the page then canonicalises the URL. */
  systemTab: (id: SystemTab) => `#/system?tab=${id}`,
};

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
