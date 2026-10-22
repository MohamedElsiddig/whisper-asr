import { useSyncExternalStore } from "react";

export type Page = "transcribe" | "history" | "system" | "api" | "compare";
export interface Route {
  page: Page;
  jobId: string | null;
}

/** Hash routes, so deep links work without server-side SPA fallback: #/ #/job/:id #/history #/system #/api-docs */
export function parseHash(hash: string): Route {
  const path = hash.replace(/^#/, "").split("?")[0] || "/";
  const m = path.match(/^\/job\/([^/]+)/);
  if (m) return { page: "transcribe", jobId: decodeURIComponent(m[1]) };
  const c = path.match(/^\/compare\/([^/]+)/);
  if (c) return { page: "compare", jobId: decodeURIComponent(c[1]) };
  if (path.startsWith("/history")) return { page: "history", jobId: null };
  if (path.startsWith("/system")) return { page: "system", jobId: null };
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
