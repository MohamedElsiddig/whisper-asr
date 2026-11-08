/**
 * #69b (approved 8 Nov, option A): the live/offline chip in the top bar, left of Healthy. Always a word:
 * `Live` · `Reconnecting…` (after a 3 s grace) · `Offline` (after ~30 s) · `Signed out` (a 401) — and
 * `Connecting…` before the first open. It is a button: the details sit in a small popover with Retry now / Reload.
 */
import { useEffect, useId, useRef, useState } from "react";
import { getLastEventAt, retryNow, useStore, type State } from "../api/store";

export type LiveView = "live" | "connecting" | "rec" | "off" | "auth";

/** A drop shorter than this never flashes Reconnecting… */
export const LIVE_GRACE_MS = 3000;
/** Still down after this: Offline. */
export const LIVE_OFFLINE_MS = 30_000;

type LiveFields = Pick<State, "live" | "authRequired" | "liveDownSince" | "liveEverOpen">;

/** What the chip (and the Healthy pill) shows at `now`. */
export function liveViewAt(s: LiveFields, now: number): LiveView {
  if (s.authRequired) return "auth";
  if (s.live === "open") return "live";
  const gone = now - (s.liveDownSince ?? now);
  if (gone < LIVE_GRACE_MS) return s.liveEverOpen ? "live" : "connecting";
  return gone < LIVE_OFFLINE_MS ? "rec" : "off";
}

/** The view, re-rendered exactly when the grace or the offline mark passes (one timer, no render loop). */
export function useLiveView(): LiveView {
  const live = useStore((s) => s.live);
  const authRequired = useStore((s) => s.authRequired);
  const liveDownSince = useStore((s) => s.liveDownSince);
  const liveEverOpen = useStore((s) => s.liveEverOpen);
  const [tick, setTick] = useState(0);
  const view = liveViewAt({ live, authRequired, liveDownSince, liveEverOpen }, Date.now());
  useEffect(() => {
    if (authRequired || live === "open" || liveDownSince == null) return;
    const gone = Date.now() - liveDownSince;
    const next = gone < LIVE_GRACE_MS ? LIVE_GRACE_MS : gone < LIVE_OFFLINE_MS ? LIVE_OFFLINE_MS : null;
    if (next == null) return;
    const t = setTimeout(() => setTick((n) => n + 1), next - gone + 5);
    return () => clearTimeout(t);
  }, [live, authRequired, liveDownSince, tick]);
  return view;
}

const hm = (t: number) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
const hms = (t: number) => new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });

const WORD: Record<LiveView, string> = {
  live: "Live",
  connecting: "Connecting…",
  rec: "Reconnecting…",
  off: "Offline",
  auth: "Signed out",
};

function Details({ view, onRetry }: { view: LiveView; onRetry: () => void }) {
  const since = useStore((s) => s.liveDownSince);
  const nextRetryAt = useStore((s) => s.nextRetryAt);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const at = since != null ? hm(since) : null;
  const last = getLastEventAt();
  const inS = nextRetryAt != null ? Math.max(0, Math.ceil((nextRetryAt - now) / 1000)) : null;
  let title: string;
  let body: string;
  switch (view) {
    case "live":
    case "connecting":
      title = view === "live" ? "Live updates on" : "Connecting…";
      body =
        view === "live"
          ? "This page updates by itself when something changes — here, in another tab, on another device or on the Mac."
          : "Opening the live connection to the app. The page updates by itself once it's on.";
      break;
    case "rec":
      title = "Reconnecting…";
      body = `Lost the connection to the app${at ? ` at ${at}` : ""}. ${inS ? `Trying again in ${inS} s.` : "Trying again now…"} Anything that changes meanwhile shows up when it's back.`;
      break;
    case "off":
      title = at ? `Offline since ${at}` : "Offline";
      body = "Can't reach the app, so this page isn't updating and may be out of date. It keeps trying every 15 s.";
      break;
    case "auth":
      title = "Signed out";
      body = "A password was set or changed on another device. Reload to sign in again.";
      break;
  }
  return (
    <>
      <b>{title}</b>
      {body}
      {last != null && <div className="m">last update {hms(last)}</div>}
      {view === "rec" || view === "off" ? (
        <div className="r"><button type="button" className="btn sm" onClick={onRetry}>Retry now</button></div>
      ) : view === "auth" ? (
        <div className="r"><button type="button" className="btn sm primary" onClick={() => window.location.reload()}>Reload</button></div>
      ) : null}
    </>
  );
}

export function LiveChip() {
  const view = useLiveView();
  const [open, setOpen] = useState(false);
  const id = useId();
  const btn = useRef<HTMLButtonElement>(null);
  const wrap = useRef<HTMLSpanElement>(null);
  const pop = useRef<HTMLDivElement>(null);

  const close = (refocus: boolean) => {
    setOpen(false);
    if (refocus) btn.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    pop.current?.focus();
    const onDown = (e: MouseEvent | TouchEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("touchstart", onDown);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("touchstart", onDown);
    };
  }, [open]);

  const popId = `${id}-pop`;
  return (
    <span
      className="livew"
      ref={wrap}
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          e.stopPropagation();
          close(true);
        }
      }}
      onBlur={(e) => {
        // S2: focus leaving the chip and its details closes them (Tab past Retry now, or a click elsewhere).
        if (open && e.relatedTarget instanceof Node && !wrap.current?.contains(e.relatedTarget)) setOpen(false);
      }}
    >
      <button
        ref={btn}
        type="button"
        className="livec"
        data-s={view}
        aria-expanded={open}
        aria-controls={open ? popId : undefined}
        aria-label={`Connection: ${WORD[view]} — details`}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="d" aria-hidden="true" />
        <span aria-hidden="true">{WORD[view]}</span>
      </button>
      {/* S2: the live region sits beside the button (a status inside a button is not reliably announced). It is
          announced on a state change only (the word changes), never on each retry. */}
      <span className="sr" role="status" aria-live="polite">{WORD[view]}</span>
      {open && (
        <div
          ref={pop}
          className="livepop"
          id={popId}
          role="dialog"
          aria-modal="true"
          aria-label="Connection"
          tabIndex={-1}
        >
          <Details
            view={view}
            onRetry={() => {
              retryNow();
              close(true);
            }}
          />
        </div>
      )}
    </span>
  );
}
