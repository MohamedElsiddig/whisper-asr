/**
 * #69 live screen updates: a card refetches its own data when the app says one of its topics changed.
 *
 * `useChange(topics, refetch, { enabled })`:
 *   - collects `change` events for `topics` (and the reconnect `hello`'s stale topics) from the store;
 *   - waits 300 ms after the last one, so a burst (5 events) is one fetch;
 *   - runs one fetch at a time: an event during a fetch queues exactly one more fetch after it;
 *   - a hidden browser tab, an inactive System panel (`PanelActive`) or `enabled: false` only marks the card
 *     stale; it refetches once when it is shown / enabled again.
 * The tab that made the change skips its own refetch (the store drops events whose `origin` is this tab).
 */
import { createContext, useContext, useEffect, useRef } from "react";
import { onTopic, type Topic } from "./store";

/** The debounce between the last event of a burst and the refetch. */
export const CHANGE_DEBOUNCE_MS = 300;
/**
 * Return this from a refetch when the card can't read right now (its own load or save is in flight). The event is
 * not dropped: the hook asks again every CHANGE_DEBOUNCE_MS until the card reads, so one follow-up read is certain.
 */
export const DEFER: unique symbol = Symbol("defer");
/** A refetch still unanswered after this is treated as dead: it no longer holds the next one back. */
export const CHANGE_STUCK_MS = 20_000;

/**
 * Whether the System panel a card sits in is the one shown (every panel stays mounted, hidden). Cards outside the
 * System page get the default, `true`.
 */
export const PanelActive = createContext(true);

const tabVisible = () => typeof document === "undefined" || document.visibilityState !== "hidden";

export interface UseChangeOpts {
  /** `false` holds refetches (marked stale, run when it turns `true`). Default `true`. */
  enabled?: boolean;
  /** Read even while the System panel is hidden (a tab's count chip depends on it). The browser tab still counts. */
  anyPanel?: boolean;
  /**
   * The card that made the change already shows its own save's answer: skip events this tab caused. Only the writing
   * card sets this; every other card in the tab still reads (W2).
   */
  skipOwn?: boolean;
}

export function useChange(topics: Topic | readonly Topic[], refetch: () => unknown | typeof DEFER, opts: UseChangeOpts = {}): void {
  const panel = useContext(PanelActive);
  const enabled = (opts.enabled ?? true) && (panel || !!opts.anyPanel);
  const key = typeof topics === "string" ? topics : [...topics].sort().join(",");

  const fn = useRef(refetch);
  fn.current = refetch;
  const on = useRef(enabled);
  on.current = enabled;
  const skipOwn = useRef(!!opts.skipOwn);
  skipOwn.current = !!opts.skipOwn;

  const r = useRef({
    stale: false,
    timer: undefined as ReturnType<typeof setTimeout> | undefined,
    inflight: false,
    inflightAt: 0,
    again: false,
    alive: true,
  });

  const run = useRef<() => void>(() => {});
  run.current = () => {
    const st = r.current;
    if (!st.alive) return;
    if (!on.current || !tabVisible()) {
      st.stale = true;
      return;
    }
    if (st.inflight && Date.now() - st.inflightAt < CHANGE_STUCK_MS) {
      st.again = true;
      return;
    }
    st.stale = false;
    st.inflight = true;
    const at = (st.inflightAt = Date.now());
    let p: unknown;
    try {
      p = fn.current();
    } catch {
      p = undefined;
    }
    if (p === DEFER) {
      // Busy: try again shortly (no request was made), so the event is never lost.
      st.inflight = false;
      st.timer = setTimeout(() => run.current(), CHANGE_DEBOUNCE_MS);
      return;
    }
    void Promise.resolve(p)
      .catch(() => undefined)
      .finally(() => {
        if (st.inflightAt !== at) return; // a newer run took over from this stuck one
        st.inflight = false;
        if (st.again && st.alive) {
          st.again = false;
          schedule.current();
        }
      });
  };

  const schedule = useRef<() => void>(() => {});
  schedule.current = () => {
    const st = r.current;
    clearTimeout(st.timer);
    if (!on.current || !tabVisible()) {
      st.stale = true;
      return;
    }
    st.timer = setTimeout(() => run.current(), CHANGE_DEBOUNCE_MS);
  };

  useEffect(() => {
    const st = r.current;
    st.alive = true;
    const set = new Set(key.split(","));
    const off = onTopic((t, own) => {
      if (set.has(t) && !(own && skipOwn.current)) schedule.current();
    });
    const onVis = () => {
      if (tabVisible() && r.current.stale) schedule.current();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      st.alive = false;
      clearTimeout(st.timer);
      off();
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [key]);

  // Shown again (the panel, or `enabled`): a card that missed an event reads once.
  useEffect(() => {
    if (enabled && r.current.stale) schedule.current();
  }, [enabled]);
}
