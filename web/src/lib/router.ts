import { useSyncExternalStore } from "react";

export type Page = "transcribe" | "history" | "system" | "api" | "compare";

/** Design change 32a: the System page's sections (`#/system?tab=<id>`); #33 appended `text` last. */
export const SYSTEM_TABS = ["machine", "workers", "docs", "storage", "text"] as const;
export type SystemTab = (typeof SYSTEM_TABS)[number];
export const isSystemTab = (v: string | null | undefined): v is SystemTab =>
  v != null && (SYSTEM_TABS as readonly string[]).includes(v);

export interface Route {
  page: Page;
  jobId: string | null;
  /** System page deep link. Unknown or missing `?tab=` values stay undefined (the page picks a default). */
  tab?: SystemTab;
}

/** Hash routes, so deep links work without server-side SPA fallback: #/ #/job/:id #/history #/system #/api-docs */
export function parseHash(hash: string): Route {
  const [rawPath, rawQuery = ""] = hash.replace(/^#/, "").split("?");
  const path = rawPath || "/";
  const m = path.match(/^\/job\/([^/]+)/);
  if (m) return { page: "transcribe", jobId: decodeURIComponent(m[1]) };
  const c = path.match(/^\/compare\/([^/]+)/);
  if (c) return { page: "compare", jobId: decodeURIComponent(c[1]) };
  if (path.startsWith("/history")) return { page: "history", jobId: null };
  if (path.startsWith("/system")) {
    const tab = new URLSearchParams(rawQuery).get("tab");
    return { page: "system", jobId: null, ...(isSystemTab(tab) ? { tab } : {}) };
  }
  if (path.startsWith("/api-docs")) return { page: "api", jobId: null };
  return { page: "transcribe", jobId: null };
}

export const hrefFor = {
  transcribe: "#/",
  history: "#/history",
  system: "#/system",
  api: "#/api-docs",
  job: (id: string) => `#/job/${encodeURIComponent(id)}`,
  compare: (id: string) => `#/compare/${encodeURIComponent(id)}`,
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
