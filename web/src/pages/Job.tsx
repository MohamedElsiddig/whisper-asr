import { useEffect, useRef, useState } from "react";
import { loadDetail, useStore } from "../api/store";
import { Icon } from "../components/Icons";
import { JobCard } from "../components/JobCard";
import { Kpis, RuntimeLine } from "../components/Kpis";
import { TabStrip, type SectionTab } from "../components/SectionTabs";
import { type NewAction } from "../components/ExportBar";
import { requestNew } from "../lib/newIntent";
import { hrefFor, navigate, type JobTab } from "../lib/router";
import { scrollPageTop } from "../lib/scroll";
import { CleanupPanel } from "./CleanupPage";
import { ComparePanel } from "./Compare";
import { SpeakersPanel } from "../components/Speakers";

/** P9 owns the summary; the tab exists so the page has a home for it, with an honest placeholder. */
function SummaryPanel() {
  return (
    <div className="sempty">
      <div className="ic"><Icon name="spark" /></div>
      <h3>No summary yet</h3>
      <p>A short summary, decisions and next steps from this transcript, written by your text model.</p>
      <button type="button" className="btn primary" disabled title="Not built yet — planned for P9">
        <Icon name="spark" />Write summary
      </button>
      <p className="hint2">This arrives with notes (P9) — nothing is written yet.</p>
    </div>
  );
}

/**
 * Change 52c (approved 2026-10-27): **the transcript page is the hub.** `#/job/{id}` shows one recording:
 * the shipped job header (with `Upload another ▾`), the System page's tab strip — `Transcript · Compare models ·
 * Clean up · Summary` — and the panel each one owns. `Speakers` (P4) and `Action items` (P5) join the strip when
 * their phase ships, never as disabled placeholders. The KPI cards and the runtime line stay at the top
 * (owner modification: f2 rejected — they are never removed or collapsed, on any page or width).
 */
export function JobPage({ jobId, tab, at }: { jobId: string; tab: JobTab; at: number | null }) {
  const job = useStore((s) => s.details[jobId]);
  const [missing, setMissing] = useState(false);
  const pageRef = useRef<HTMLElement>(null);

  // 52c phone: the strip scrolls in one row, so the open tab is brought into view inside that one row
  // (a deep link to `Summary` would otherwise open off-screen). Phone fit (2 Nov): the scroller is the rounded
  // track itself (`.jtabs .sttabs`), so the tabs never spill past its edge; only its own scrollLeft moves —
  // the page never jumps, so the KPI cards stay where they are.
  useEffect(() => {
    const strip = pageRef.current?.querySelector<HTMLElement>(".jtabs .sttabs");
    const el = strip?.querySelector<HTMLElement>(`#jtab-${tab}`);
    if (!strip || !el) return;
    const r = el.getBoundingClientRect();
    const box = strip.getBoundingClientRect();
    if (r.left < box.left) strip.scrollLeft -= box.left - r.left + 8;
    else if (r.right > box.right) strip.scrollLeft += r.right - box.right + 8;
  }, [tab, job?.status]);

  // The transcript is not in the store yet (a deep link, a reload): ask for it once.
  useEffect(() => {
    if (job) return;
    let live = true;
    void loadDetail(jobId).then((d) => live && setMissing(!d));
    return () => {
      live = false;
    };
  }, [jobId, job]);

  const done = job?.status === "done";
  // Change 52c: a running clean-up shows the existing progress in its panel, plus a dot on the tab.
  const cleaning = job?.cleanup?.status === "running";
  // #78-5 (approved): Speakers right after Transcript, with the count, a dot while running; hidden until speakers are
  // asked for (a short recording finds them from Re-run ▾, answer 6).
  const sst = job?.speakers?.status;
  const finding = sst === "running" || sst === "queued";
  const showSpeakers = finding || sst === "done" || sst === "failed" || !!job?.speakers_list?.length;
  const tabs: SectionTab<JobTab>[] = [
    { id: "transcript", label: "Transcript" },
    ...(showSpeakers
      ? [{ id: "speakers" as const, label: "Speakers", count: finding ? null : job?.speakers_list?.length, dot: finding, ...(finding ? { a11y: "Speakers, running" } : {}) }]
      : []),
    { id: "compare", label: "Compare models", short: "Compare" },
    { id: "cleanup", label: "Clean up", dot: cleaning, ...(cleaning ? { a11y: "Clean up, running" } : {}) },
    { id: "summary", label: "Summary" },
  ];
  const active: JobTab = tab;

  // Owner request (29 Oct 2026): a tab click lands at the top of the page, like the nav and the System tabs.
  const go = (next: JobTab) => {
    scrollPageTop();
    navigate(hrefFor.jobTab(jobId, next));
  };

  // One element per tab lives in the card; only the open one is given content, so the heavy panels are
  // still mounted lazily (nothing hidden behind the tabs is fetching or polling).
  const panels = {
    speakers: job ? <SpeakersPanel job={job} /> : null,
    compare: <ComparePanel jobId={jobId} />,
    cleanup: <CleanupPanel jobId={jobId} />,
    summary: <SummaryPanel />,
  };

  return (
    <main className="page" id="p-job" ref={pageRef}>
      <Kpis />
      <RuntimeLine />
      {missing ? (
        <section className="card emptycard">
          <div className="sempty">
            <div className="ic"><Icon name="alert" /></div>
            <h3>Job not found</h3>
            <p>It may have been deleted.</p>
            <a className="btn" href={hrefFor.history}>Open History</a>
          </div>
        </section>
      ) : !job ? (
        <section className="card job" aria-busy="true" aria-label="Loading recording">
          <div className="ch jh">
            <span className="fic"><Icon name="note" size={12} /></span>
            <div className="fname" style={{ flex: 1 }}><div className="skeleton" style={{ width: 160 }} /></div>
          </div>
          <div className="tbox">Loading transcript…</div>
        </section>
      ) : (
        <JobCard
          job={job}
          onNew={(a: NewAction) => requestNew(a)}
          at={active === "transcript" ? at : null}
          tab={active}
          panels={done ? panels : undefined}
          tabs={
            done ? (
              <div className="jtabs">
                <TabStrip tabs={tabs} value={active} onChange={go} label={`${job.filename} views`} idPrefix="jtab" panelPrefix="jpanel" />
              </div>
            ) : undefined
          }
        />
      )}
    </main>
  );
}
