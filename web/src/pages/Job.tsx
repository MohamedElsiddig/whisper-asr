import { useEffect, useRef, useState } from "react";
import { loadDetail, useStore } from "../api/store";
import { useChange } from "../api/changes";
import { Icon } from "../components/Icons";
import { JobCard } from "../components/JobCard";
import { Kpis, RuntimeLine } from "../components/Kpis";
import { TabStrip, type SectionTab } from "../components/SectionTabs";
import { type NewAction } from "../components/ExportBar";
import { requestNew } from "../lib/newIntent";
import { hrefFor, navigate, rememberNoteTab, type JobTab } from "../lib/router";
import { scrollPageTop } from "../lib/scroll";
import { CleanupPanel } from "./CleanupPage";
import { ComparePanel } from "./Compare";
import { SpeakersPanel } from "../components/Speakers";
import { AddToNotes, NoteBar, useNote } from "../components/NoteBar";
import { NoteEditor } from "../components/NoteEditor";
import { NoteParts } from "../components/NoteParts";
import { setNoteGoneJob, useNoteGoneJob } from "../lib/upload";
import { NoteChat } from "../components/NoteChat";
import { NoteSummary } from "../components/NoteSummary";
import { SkeletonRows, SysError } from "../components/SysStates";
import { MeetingBox } from "../components/Meeting";
import { ActionItemsPanel } from "../components/ActionItems";

/**
 * Change 52c (approved 2026-10-27): **the transcript page is the hub.** `#/job/{id}` shows one recording:
 * the shipped job header (with `Upload another ▾`), the System page's tab strip — `Transcript · Compare models ·
 * Clean up · Summary` — and the panel each one owns. `Speakers` (P4) and `Action items` (P5) join the strip when
 * their phase ships, never as disabled placeholders. The KPI cards and the runtime line stay at the top
 * (owner modification: f2 rejected — they are never removed or collapsed, on any page or width).
 */
export function JobPage({ jobId, tab, at, fromNotes = false }: { jobId: string; tab: JobTab; at: number | null; fromNotes?: boolean }) {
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
  // P5 #80-13 A: Action items right after Transcript, with the open count, on a recording that has a meeting.
  // A meeting recording keeps the box and the tab after Unlink (link again, its items stay).
  // shortcut: another recording loses both after Unlink (its items stay in the API), until items get their own home.
  const meeting = job?.meeting;
  const meetingJob = !!meeting || job?.source === "meeting";
  const tabs: SectionTab<JobTab>[] = [
    { id: "transcript", label: "Transcript" },
    ...(meetingJob ? [{ id: "actions" as const, label: "Action items", count: meeting?.open_action_items }] : []),
    ...(showSpeakers
      ? [{ id: "speakers" as const, label: "Speakers", count: finding ? null : job?.speakers_list?.length, dot: finding, ...(finding ? { a11y: "Speakers, running" } : {}) }]
      : []),
    // P9 79-2 A: `Your notes · AI Summary` after the transcript; an older server (no `Job.note`) has no notes tab.
    ...(job?.note !== undefined ? [{ id: "notes" as const, label: "Your notes" }] : []),
    { id: "summary", label: "AI Summary" },
    { id: "compare", label: "Compare models", short: "Compare" },
    { id: "cleanup", label: "Clean up", dot: cleaning, ...(cleaning ? { a11y: "Clean up, running" } : {}) },
  ];
  // An older server has no notes: `?tab=notes` falls back to the transcript.
  const active: JobTab = (tab === "notes" && job && job.note === undefined) || (tab === "actions" && job && !meetingJob) ? "transcript" : tab;

  // Owner request (29 Oct 2026): a tab click lands at the top of the page, like the nav and the System tabs.
  const go = (next: JobTab) => {
    scrollPageTop();
    if (fromNotes) rememberNoteTab(next); // 79-1M: the note page opens on the tab used last
    navigate(hrefFor.jobTab(jobId, next, null, fromNotes));
  };

  // One element per tab lives in the card; only the open one is given content, so the heavy panels are
  // still mounted lazily (nothing hidden behind the tabs is fetching or polling).
  const nt = useNote(job?.note?.id);
  const noteGone = useNoteGoneJob() === jobId;
  // A recording without a note may get one (auto-create on finish, Add to notes in another tab): `Job.note` is not on
  // SSE job events, so the detail is read again on the `notes` topic while it has none.
  useChange("notes", () => loadDetail(jobId), { enabled: job?.note === null });
  // P5: the meeting summary (title, counts) is not on SSE job events either; read the detail again on `meetings`.
  useChange("meetings", () => loadDetail(jobId), { enabled: job?.meeting !== undefined });
  const panels = {
    notes: job?.note === null ? (
      <AddToNotes jobId={jobId} onAdded={() => void loadDetail(jobId)} />
    ) : nt.err ? (
      <SysError onRetry={() => void nt.load()}>Couldn't load this note. {nt.err}</SysError>
    ) : nt.note ? (
      <NoteEditor key={nt.note.id} note={nt.note} onNote={nt.setNote} />
    ) : (
      <SkeletonRows rows={3} label="Loading the note…" />
    ),
    speakers: job ? <SpeakersPanel job={job} /> : null,
    actions: job ? <ActionItemsPanel job={job} /> : null,
    compare: <ComparePanel jobId={jobId} />,
    cleanup: <CleanupPanel jobId={jobId} />,
    // Q5: a recording without a note (or an older server) still offers Write summary; it makes the note first.
    // The panel stays mounted while the note loads (`noteId`), so a refusal right after Q5's create is kept.
    summary: job?.note && nt.err ? (
      <SysError onRetry={() => void nt.load()}>Couldn't load this note. {nt.err}</SysError>
    ) : (
      <div className="nsplit">
        <NoteSummary note={nt.note} noteId={job?.note?.id} jobId={jobId} onCreated={() => void loadDetail(jobId)} />
        {nt.note && <NoteChat key={nt.note.id} noteId={nt.note.id} notes={[nt.note]} ro={!!nt.note.deleted_at} />}
      </div>
    ),
  };

  return (
    <main className="page" id="p-job" ref={pageRef}>
      <Kpis />
      <RuntimeLine />
      {/* #82-2: the target note went away before this job was made, so it got its own note */}
      {noteGone && (
        <div className="spstrip amb" role="status">
          <Icon name="alert" /><span>The note was deleted — this recording got its own note.</span>
          <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setNoteGoneJob(null)}><Icon name="x" /></button>
        </div>
      )}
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
          bar={done && nt.note ? (
            <>
              <NoteBar note={nt.note} onNote={nt.setNote} />
              <NoteParts note={nt.note} jobId={jobId} tab={active} fromNotes={fromNotes} onNote={nt.setNote} />
            </>
          ) : undefined}
          tabs={
            done ? (
              <>
                {meetingJob && <MeetingBox job={job} />}
                <div className="jtabs">
                  <TabStrip tabs={tabs} value={active} onChange={go} label={`${job.filename} views`} idPrefix="jtab" panelPrefix="jpanel" />
                </div>
              </>
            ) : undefined
          }
        />
      )}
    </main>
  );
}
