import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { Job, JobDetail, Segment } from "../api/types";

/**
 * Hidden lines (change 27b, extended to every transcript — owner, 2 Nov). The backend keeps filtered lines
 * (fillers, silence, long stretched spans) and leaves them out of the job detail; "show" fetches the job once
 * with include_filtered=1 and mixes **all** of them back in by time, dimmed and tagged. One hook per job card:
 * the toolbar control and the no-mic notice share it, so there is one fetch and one on/off state.
 */

/** How many lines are hidden: `filtered_count` (every job), else the per-speaker counts, else unknown (null). */
export function hiddenCount(job: Job): number | null {
  if (typeof job.filtered_count === "number") return job.filtered_count;
  if (job.hidden_count) return (job.hidden_count.you ?? 0) + (job.hidden_count.others ?? 0);
  return null;
}

export function useHiddenLines(job: JobDetail) {
  const [show, setShow] = useState(false);
  const [all, setAll] = useState<Segment[] | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  // The card is not keyed by job: the hook outlives a job switch, a re-run or a refilter. Every reset bumps
  // the token, so a fetch that answers late can never land its lines on another job (or a stale count).
  const token = useRef(0);
  useEffect(() => {
    token.current += 1;
    setShow(false);
    setAll(null);
    setState("idle");
  }, [job.id, job.finished_at, job.filtered_count]);
  const toggle = async () => {
    if (show) return setShow(false);
    if (state === "loading") return;
    if (!all) {
      const mine = ++token.current;
      setState("loading");
      try {
        const d = await api.job(job.id, true);
        if (mine !== token.current) return;
        setAll(d.segments ?? []);
        setState("idle");
      } catch {
        if (mine !== token.current) return;
        setState("error");
        return;
      }
    }
    setShow(true);
  };
  /** The fetched hidden lines (null until the first show). */
  const hidden = useMemo(() => (all ? all.filter((x) => x.filtered) : null), [all]);
  const merged = useMemo(() => {
    if (!show || !hidden) return null;
    // A line kept since the fetch (refilter, edit reload) is in job.segments now: never show it twice.
    const kept = job.segments ?? [];
    const keptIdx = new Set(kept.map((s) => s.idx));
    return [...kept, ...hidden.filter((s) => !keptIdx.has(s.idx))].sort((a, b) => a.start - b.start || a.idx - b.idx);
  }, [show, hidden, job.segments]);
  /** The count to show: the job's, or — when the backend sends none — what the fetch found. */
  const count = hiddenCount(job) ?? (hidden ? hidden.length : null);
  return { show, toggle, state, merged, count };
}

export type HiddenLinesApi = ReturnType<typeof useHiddenLines>;

/** The words on the toggle: "(show)" / "(hide)", or the loading / error states (27b's wording). */
export function hiddenToggleWord(h: HiddenLinesApi, n: number | null): string {
  if (h.state === "loading") return "(loading…)";
  if (h.state === "error") return "(couldn't load · try again)";
  if (h.show) return "(hide)";
  return n == null ? "(show hidden lines)" : "(show)";
}

/**
 * The quiet toolbar control: `Hidden lines: N (show)` / `(hide)`. Nothing when the job has none. In the cleaned
 * view it says why it is off — hidden lines belong to the original, the cleaned copy never had them.
 */
export function HiddenLinesToggle({ h, cleaned = false }: { h: HiddenLinesApi; cleaned?: boolean }) {
  const n = h.count;
  if (n === 0) return null;
  return (
    <>
      <span className="tgrp hidl" role="group" aria-label="Hidden lines">
        {cleaned ? (
          <span className="hl" title="Hidden lines belong to the original transcript; the cleaned copy never had them. Switch to Original to show them.">
            {n == null ? "Hidden lines" : `Hidden lines: ${n}`} · Original only
            <span className="sr"> — switch to Original to show them</span>
          </span>
        ) : (
          <button type="button" className="lnk" aria-expanded={h.show} aria-busy={h.state === "loading" || undefined} onClick={() => void h.toggle()}>
            {n != null && <span className="hl">Hidden lines: {n} </span>}
            {hiddenToggleWord(h, n)}
          </button>
        )}
      </span>
      <span className="tsep" aria-hidden="true" />
    </>
  );
}
