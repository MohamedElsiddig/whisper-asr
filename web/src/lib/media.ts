import { useEffect, useState } from "react";

/**
 * A media query as React state, for the layouts that must be a *different component* rather than a different
 * style (52d: the Options drawer is inline on a desktop and the shipped bottom sheet on a phone).
 *
 * jsdom has no `matchMedia`; there the query simply answers `false` and the desktop layout is rendered, which
 * is what the component tests exercise (the sheet itself is a browser check).
 */
export function useMediaQuery(query: string): boolean {
  const read = () => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [on, setOn] = useState(read);
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia(query);
    const f = () => setOn(mq.matches);
    f();
    mq.addEventListener?.("change", f);
    return () => mq.removeEventListener?.("change", f);
  }, [query]);
  return on;
}
