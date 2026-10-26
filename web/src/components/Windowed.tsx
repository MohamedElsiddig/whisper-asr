import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

/**
 * Variable-height windowing for long lists (#46 extracted it from Transcript.tsx so the cleaned-vs-original
 * pair can window too — Compare still renders every row; that is a separate change).
 */
// ---------------------------------------------------------------- windowing
/** Below this many items everything is rendered (exact layout, card fits content). */
export const WINDOW_THRESHOLD = 250;
const OVERSCAN = 600; // px

export type MeasureRef = (el: HTMLElement | null) => void;

export interface WindowedProps {
  as: "ol" | "div";
  count: number;
  estimate: number;
  itemKey: (i: number) => string | number;
  /** Must render one element and attach `mref` to it. */
  renderItem: (i: number, mref: MeasureRef) => ReactNode;
  spacer: (h: number, key: string) => ReactNode;
  className: string;
  /** Index to keep in view (active segment while playing). */
  follow: number | null;
  /**
   * Change 39: an index that must be in the DOM even though the reader is somewhere else (a line being
   * edited, opened from Full text). The window moves to it once and stays until the reader scrolls.
   */
  reveal?: number | null;
  attrs?: Record<string, string | undefined>;
}

/**
 * Variable-height windowing: rows are measured after render (ResizeObserver) and cached by key,
 * unmeasured rows use `estimate`. Only rows inside the viewport ± OVERSCAN are in the DOM.
 */
export function Windowed({ as: Tag, count, estimate, itemKey, renderItem, spacer, className, follow, reveal, attrs }: WindowedProps) {
  const box = useRef<HTMLElement | null>(null);
  const heights = useRef(new Map<string, number>());
  const els = useRef(new Map<string, HTMLElement>());
  const [, bump] = useState(0);
  const [view, setView] = useState({ top: 0, h: 620 });
  /** The row a reveal asked for; cleared by the next scroll (ours or the reader's). */
  const [pinned, setPinned] = useState<number | null>(null);
  const ro = useRef<ResizeObserver | null>(null);

  useLayoutEffect(() => {
    const el = box.current!;
    const upd = () => setView({ top: el.scrollTop, h: el.clientHeight || 620 });
    upd();
    const r = new ResizeObserver(upd);
    r.observe(el);
    return () => r.disconnect();
  }, []);

  if (!ro.current && typeof ResizeObserver !== "undefined")
    ro.current = new ResizeObserver((entries) => {
      let changed = false;
      for (const e of entries) {
        const el = e.target as HTMLElement;
        const h = el.offsetHeight;
        const k = el.dataset.vk;
        if (k && h && heights.current.get(k) !== h) {
          heights.current.set(k, h);
          changed = true;
        }
      }
      if (changed) bump((x) => x + 1);
    });
  useEffect(() => () => ro.current?.disconnect(), []);

  const offsets = new Float64Array(count + 1);
  for (let i = 0; i < count; i++) offsets[i + 1] = offsets[i] + (heights.current.get(String(itemKey(i))) ?? estimate);
  const find = (y: number) => {
    let lo = 0, hi = count;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (offsets[m + 1] <= y) lo = m + 1;
      else hi = m;
    }
    return Math.min(lo, Math.max(0, count - 1));
  };
  // Change 39: a reveal keeps the row it points at inside the rendered window. The window is anchored
  // on that row (not on `view.top`), so it is in the DOM on the very first pass — no scroll event needed,
  // which also makes it testable in jsdom. The next scroll releases it.
  useEffect(() => {
    setPinned(reveal != null && reveal >= 0 && reveal < count ? reveal : null);
  }, [reveal, count]);
  const anchorTop = pinned != null ? Math.max(0, offsets[pinned] - view.h / 3) : view.top;
  const start = count ? find(Math.max(0, anchorTop - OVERSCAN)) : 0;
  const end = count ? find(anchorTop + view.h + OVERSCAN) : -1;

  // Bring a revealed row into view once (the row is already rendered by the anchored window above).
  useEffect(() => {
    if (pinned == null) return;
    const el = box.current!;
    el.scrollTop = Math.max(0, offsets[pinned] - el.clientHeight / 3);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pinned]);

  // Keep the followed row visible (without moving the page).
  useEffect(() => {
    if (follow == null || follow < 0 || follow >= count) return;
    const el = box.current!;
    const top = offsets[follow], bot = offsets[follow + 1];
    if (top < el.scrollTop || bot > el.scrollTop + el.clientHeight) el.scrollTop = Math.max(0, top - el.clientHeight / 3);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [follow]);

  const mrefFor = (k: string): MeasureRef => (el) => {
    const old = els.current.get(k);
    if (old && old !== el) ro.current?.unobserve(old);
    if (el) {
      el.dataset.vk = k;
      els.current.set(k, el);
      ro.current?.observe(el);
    } else els.current.delete(k);
  };

  const items: ReactNode[] = [];
  for (let i = start; i <= end; i++) items.push(renderItem(i, mrefFor(String(itemKey(i)))));

  return (
    <Tag
      ref={box as never}
      className={`${className} virt`}
      onScroll={(e: React.UIEvent<HTMLElement>) => {
        // A scroll — the reader's, or the one that brought the revealed row into view — ends the pin.
        setPinned(null);
        setView({ top: e.currentTarget.scrollTop, h: e.currentTarget.clientHeight });
      }}
      {...attrs}
    >
      {spacer(offsets[start], "sp-top")}
      {items}
      {spacer(Math.max(0, offsets[count] - offsets[end + 1]), "sp-bot")}
    </Tag>
  );
}