import { useEffect, useMemo, useRef } from "react";
import { urls } from "../api/client";
import type { Cleanup, CleanupCopy, CleanupRun, JobDetail } from "../api/types";
import { fmtAudio, fmtChip, transcriptText } from "../lib/format";
import { fmtAt, fmtSecs, producerText, runOutcome, sourceName, type PairRow } from "../lib/cleanup";
import { textDir } from "./Transcript";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";
import { Windowed, WINDOW_THRESHOLD, type MeasureRef } from "./Windowed";

/**
 * Change 46b: the pair itself. One grid row holds **both** cells, so "this line matches that line" and
 * "scroll together" are structural; rows are paired by `idx`, never by time. Per-side Copy/Download and the
 * run log live here too.
 */

function Words({ toks, side }: { toks: PairRow["aToks"]; side: "a" | "b" }) {
  return (
    <>
      {toks.map((t, i) => (
        <span key={i}>
          {i > 0 && " "}
          {t.diff ? side === "a" ? <del className="dw a">{t.w}</del> : <ins className="dw b">{t.w}</ins> : t.w}
        </span>
      ))}
    </>
  );
}

export interface StripProps {
  copy: CleanupCopy | null;
  cleanup: Cleanup;
  rows: PairRow[];
  runs: CleanupRun[];
  runsTotal: number;
  runsOpen: boolean;
  onRuns: (open: boolean) => void;
  currentRunId: string | null;
  lineCount: number;
}

/** 46d: `Cleaned by Built-in · Qwen3.5-2B · 2.4 s · 26 Oct, 09:42 │ 7 of 12 lines changed · 13 words`. */
export function CleanupStrip({ copy, cleanup, rows, runs, runsTotal, runsOpen, onRuns, currentRunId, lineCount }: StripProps) {
  // The run's own counts (`words_changed` counts both sides of a change; the grid's marks are a different
  // measure), so the strip and the job card can never disagree about the same run.
  const changed = copy?.lines_changed ?? cleanup.lines_changed;
  const words = copy?.words_changed ?? cleanup.words_changed;
  const dropped = Math.max(0, lineCount - rows.filter((r) => r.b !== "").length);
  // The run log closes on Escape (from its trigger or the panel) and on a click outside it.
  const runsRef = useRef<HTMLSpanElement>(null);
  const runBtn = useRef<HTMLButtonElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (wasOpen.current && !runsOpen) runBtn.current?.focus({ preventScroll: true });
    wasOpen.current = runsOpen;
  }, [runsOpen]);
  useEffect(() => {
    if (!runsOpen) return;
    const out = (e: KeyboardEvent) => e.key === "Escape" && onRuns(false);
    const click = (e: MouseEvent) => !runsRef.current?.contains(e.target as Node) && onRuns(false);
    document.addEventListener("keydown", out);
    document.addEventListener("mousedown", click);
    return () => {
      document.removeEventListener("keydown", out);
      document.removeEventListener("mousedown", click);
    };
  }, [runsOpen, onRuns]);
  const failed = Math.max(0, cleanup.failed_batches);
  return (
    <div className="cstrip" role="status">
      <span>
        <b>Cleaned by {producerText(copy)}</b> · {fmtSecs(copy?.sec)} · {fmtAt(copy?.at)}
      </span>
      <span>
        <b>{changed}</b> of {lineCount} lines changed · <b>{words}</b> words
      </span>
      <span>{dropped ? `${dropped} ${dropped === 1 ? "line" : "lines"} dropped` : "no line dropped"}</span>
      {failed > 0 && (
        <span>
          · {failed} {failed === 1 ? "part" : "parts"} kept as heard
        </span>
      )}
      <span className="xtra">same transcript, two versions</span>
      {runsTotal > 0 && (
        <span className="runs" ref={runsRef}>
          <button
            ref={runBtn}
            type="button"
            aria-expanded={runsOpen}
            aria-haspopup="dialog"
            onClick={() => onRuns(!runsOpen)}
            onKeyDown={(e) => {
              if (e.key === "Escape") onRuns(false);
            }}
          >
            {runsTotal} {runsTotal === 1 ? "run" : "runs"} on this transcript
          </button>
          {runsOpen && <RunLog runs={runs} total={runsTotal} currentRunId={currentRunId} onClose={() => onRuns(false)} />}
        </span>
      )}
    </div>
  );
}

/** 46d (A3): the run log — newest 10 of every run retained, metadata only. */
export function RunLog({ runs, total, currentRunId, onClose }: { runs: CleanupRun[]; total: number; currentRunId: string | null; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  // Read it next: the panel takes focus when it opens (Escape is handled on the document).
  useEffect(() => {
    box.current?.focus({ preventScroll: true });
  }, []);
  return (
    <div
      ref={box}
      tabIndex={-1}
      className="runpop"
      role="dialog"
      aria-label="Clean-up runs on this transcript"
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="rh">Runs on this transcript</div>
      <table>
        <tbody>
          {runs.slice(0, 10).map((r) => {
            const label = runOutcome(r, currentRunId);
            return (
              <tr key={r.id}>
                <td className="t">{fmtAt(r.started_at)}</td>
                <td className="m" title={r.model_label ?? r.model ?? undefined}>{r.model_label ?? r.model ?? "—"}</td>
                <td className="s" title={sourceName(r.source)}>{sourceName(r.source)}</td>
                <td className={`r${label.startsWith("kept") ? " ok" : label.startsWith("failed") ? " bad" : ""}`} title={label}>{label}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {total > 10 && <div className="rf">Newest 10 of {total} runs on this transcript.</div>}
    </div>
  );
}

export function CleanupToolbar({
  rows,
  only,
  onOnly,
  job,
}: {
  rows: PairRow[];
  only: boolean;
  onOnly: (v: boolean) => void;
  job: JobDetail;
}) {
  const changed = rows.filter((r) => !r.same).length;
  const original = useMemo(() => transcriptText(job.segments ?? []), [job.segments]);
  const cleaned = useMemo(() => transcriptText(job.segments_cleaned ?? []), [job.segments_cleaned]);
  const dl = (cleanedSide: boolean) => urls.exportFile(job.id, "txt", false, cleanedSide);
  return (
    <div className="ctool">
      <div className="seg sm" role="group" aria-label="Rows">
        <button type="button" aria-pressed={!only} onClick={() => onOnly(false)}>All lines</button>
        <button type="button" aria-pressed={only} onClick={() => onOnly(true)}>Only differences{changed ? ` (${changed})` : ""}</button>
      </div>
      <span className="legend2">
        <span className="dw a">word</span> original only <span className="dw b">word</span> cleaned only
      </span>
      <span className="sp" />
      <span className="sideacts">
        <span className="ctag">Original</span>
        <CopyButton text={original} label="Copy" ariaLabel="Copy the original text" />
        <a className="btn sm dl" href={dl(false)} download aria-label="Download the original as .txt">
          <Icon name="dl" />
          Download
        </a>
      </span>
      <span className="sideacts b">
        <span className="ctag b">Cleaned</span>
        <CopyButton text={cleaned} label="Copy" ariaLabel="Copy the cleaned text" />
        <a className="btn sm dl" href={dl(true)} download aria-label="Download the cleaned text as .txt">
          <Icon name="dl" />
          Download
        </a>
      </span>
    </div>
  );
}

const arOf = (job: JobDetail) => job.language === "ar";

function Row({ r, on, onSeek, editedShown, lang, canSeek, mref }: { r: PairRow; on: boolean; onSeek: (t: number) => void; editedShown: boolean; lang: string | null; canSeek: boolean; mref?: MeasureRef }) {
  return (
    <div
      ref={mref}
      className={[`crow`, r.same ? "same" : "", on ? "on" : "", editedShown ? "edited" : ""].filter(Boolean).join(" ")}
      role="row"
      aria-current={on ? "true" : undefined}
      onClick={canSeek ? () => onSeek(r.t) : undefined}
    >
      <span role="cell">
        <button
          type="button"
          className="ts"
          dir="ltr"
          disabled={!canSeek}
          aria-label={canSeek ? `Play from ${fmtChip(r.t)}` : `Starts at ${fmtChip(r.t)}`}
          onClick={(e) => {
            e.stopPropagation();
            onSeek(r.t);
          }}
        >
          {fmtChip(r.t)}
        </button>
        {editedShown && <span className="ed">edited</span>}
      </span>
      <div role="cell">
        <span className="clab ctag">Original</span>
        <p dir={textDir(r.a)} lang={lang ?? undefined}>
          <Words toks={r.aToks} side="a" />
        </p>
      </div>
      <div role="cell">
        <span className="clab ctag b">Cleaned</span>
        <p dir={textDir(r.b)} lang={lang ?? undefined}>
          <Words toks={r.bToks} side="b" />
        </p>
      </div>
    </div>
  );
}

export function CleanupGrid({
  job,
  rows,
  only,
  active,
  onSeek,
  copy,
  canSeek,
}: {
  job: JobDetail;
  rows: PairRow[];
  only: boolean;
  active: number | null;
  onSeek: (t: number, idx: number) => void;
  copy: CleanupCopy | null;
  /** False when the audio was deleted by retention: the time is a label, not a play button. */
  canSeek: boolean;
}) {
  const shown = only ? rows.filter((r) => !r.same) : rows;
  const lang = arOf(job) ? "ar" : null;
  const originalTag = job.model === "large-v3" ? "large-v3" : job.model ?? "Whisper";
  const cleanedTag = copy?.model_label ?? copy?.model ?? "cleaned";
  const header = (
    <div className="crow hd" role="row">
      <span role="columnheader" className="micro">Time</span>
      <span role="columnheader">
        <span className="ctag">Original</span>
        <span className="muted">{originalTag}</span>
      </span>
      <span role="columnheader">
        <span className="ctag b">Cleaned</span>
        <span className="muted">{cleanedTag}</span>
      </span>
    </div>
  );
  const render = (r: PairRow, mref?: MeasureRef) => (
    <Row
      key={r.idx}
      r={r}
      mref={mref}
      on={active === r.idx}
      onSeek={(t) => onSeek(t, r.idx)}
      editedShown={r.edited}
      lang={lang}
      canSeek={canSeek}
    />
  );
  if (shown.length === 0)
    return (
      <div className="cgrid" role="table" aria-label="Original and cleaned transcripts, line by line">
        {header}
        <div className="crow empty" role="row">
          <span role="cell" className="cnone">No differences: the clean-up left every line as it was.</span>
        </div>
      </div>
    );
  if (shown.length <= WINDOW_THRESHOLD)
    return (
      <div className="cgrid" role="table" aria-label="Original and cleaned transcripts, line by line">
        {header}
        {shown.map((r) => render(r))}
      </div>
    );
  return (
    <div className="cgrid" role="table" aria-label="Original and cleaned transcripts, line by line">
      {header}
      <Windowed
        as="div"
        className="crows"
        attrs={{ role: "rowgroup" }}
        count={shown.length}
        estimate={92}
        itemKey={(i) => shown[i]?.idx ?? i}
        follow={null}
        renderItem={(i, mref) => render(shown[i], mref)}
        spacer={(h, key) => <div key={key} className="vsp" aria-hidden="true" style={{ height: h }} />}
      />
    </div>
  );
}

export function CleanupFoot() {
  return (
    <div className="foot">
      The original transcript is never changed — a clean-up is a second copy. Copy and Download above take the side you pick;
      exports on the transcript page follow the Original | Cleaned switch.
    </div>
  );
}

/** The file line under the title: "1 min 12 s · 12 lines". */
export const audioLine = (job: JobDetail): string => `${fmtAudio(job.audio_sec)} · ${job.segments?.length ?? 0} lines`;
