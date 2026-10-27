/**
 * "Open worker dashboard" (owner decision 2026-10-27, option 1).
 *
 * The app signs a **short-lived, single-use ticket** for one worker row (`POST /api/workers/{id}/dashboard-ticket`);
 * the worker exchanges it for an HttpOnly session cookie and redirects to `/`. The owner never sees or copies the
 * worker token. Three rules follow from the ticket being single-use, and they are why this lives in one place:
 *
 *   · it is opened straight in a new tab and never kept — no React state, no storage, no document title, no log;
 *   · every click asks the app again (a spent ticket can only be replayed once);
 *   · the new tab must not hand the worker page an `opener` back into the console.
 */
import type { WorkerInfo } from "../api/types";

/** The name the app gives the CUDA worker row it registers for itself (`workers.py` → LOCAL_CUDA_NAME). */
const LOCAL_CUDA_NAME = "GPU worker (this machine)";
/** The container alias that row is registered at by default — no worker on another machine uses it. */
const LOCAL_ALIAS_HOST = /^(host|gateway)\.docker\.internal$/i;

/** The host of a worker URL; "" when it has none. (Rows always carry http(s), but a hand-typed value may not.) */
function hostOf(url: string): string {
  try {
    return new URL((url || "").trim()).hostname;
  } catch {
    return "";
  }
}

/**
 * The app's own CUDA worker row (`worker/cuda`): an `openai_compatible` row the app registers itself, and whose
 * token the app takes from `WORKER_TOKEN` in `.env` when the row has none (`seed_local_cuda_token`). It is not
 * `builtin` in the DB (that flag is the native "This Mac"), so its name — or the container alias it is
 * registered at — is what tells it apart from a row the owner added for another machine.
 */
export function isLocalCuda(w: WorkerInfo): boolean {
  if (w.kind !== "openai_compatible" || w.builtin) return false;
  return w.name === LOCAL_CUDA_NAME || LOCAL_ALIAS_HOST.test(hostOf(w.url));
}

export type DashboardAccess = { ok: true } | { ok: false; why: string };

/**
 * Whether this row can be given a dashboard session, plus the one line that says why not. A row that cannot is
 * shown **disabled with that line** rather than hidden, so the owner can see the option exists (the shipped
 * disabled-action pattern, as in History → Clear all history).
 */
export function dashboardAccess(w: WorkerInfo): DashboardAccess {
  if (w.kind !== "openai_compatible") {
    return { ok: false, why: "Not a web server, so it has no dashboard." };
  }
  // The local CUDA row is signed with `.env` when it has no stored token; any other row needs its own.
  if (w.has_token || isLocalCuda(w)) return { ok: true };
  return { ok: false, why: "Add this worker's token first — the app needs it to sign the dashboard session." };
}

/**
 * The empty tab, taken **inside** the click handler: a popup opened after an `await` (the ticket request) is
 * usually blocked. It stays blank until `openInNewTab` points it at the one-time link, and is closed again when
 * the app refuses to sign one.
 */
export function newTab(): Window | null {
  return window.open("", "_blank");
}

/**
 * Point a tab at the one-time link and cut its connection to the console. Returns false when the browser refused
 * the tab (popup blocked), so the caller can offer a plain link while the ticket is still alive.
 *
 * Why the tab is opened empty: `window.open(url, "_blank", "noopener")` drops the handle by design and returns null
 * **even when the tab opened**, so it cannot tell a blocked popup from an opened one. Its `opener` is cleared
 * before the ticket is ever in the tab's URL, and `replace` leaves no history entry for it.
 */
export function openInNewTab(tab: Window | null, url: string): boolean {
  if (!tab) return false;
  try {
    tab.opener = null;
  } catch {
    /* already severed (a Cross-Origin-Opener-Policy on the worker) — nothing to do */
  }
  tab.location.replace(url);
  return true;
}
