import { useEffect, useRef, useState } from "react";
import { api, HistoryBusyError } from "../api/client";
import { loadJobs, useStore } from "../api/store";
import { fmtBytes, fmtGB } from "../lib/format";
import type { HistoryClearStatus, HistorySummary } from "../api/types";

/** P8 · S1 (change 43, approved): the delete is polled once a second while it runs. */
export const HISTORY_POLL_MS = 1000;

/** The approved copy (design 43 · "Exact copy"; #79-11 adds notes), kept verbatim. */
const DESCRIPTION =
  "Deletes every recording, transcript and document, and clears both search indexes. " +
  "Kept: notes (unless you tick them), workers, settings, vocabulary, providers.";

/** A job that is still using the app (or fetching a link) blocks the delete — the backend's own rule. */
const isActive = (status: string) => status === "queued" || status === "running" || status === "fetching";

/** 1,284 — the design's thousands separators. */
const nf = (n: number) => n.toLocaleString("en-US");
/** "1 recording" / "1,284 recordings" */
const things = (n: number, one: string) => `${nf(n)} ${n === 1 ? one : `${one}s`}`;
/** "3.2 GB" (the design's one decimal), falling back to the app's byte units below a gigabyte. */
const size = (b: number) => (b >= 1024 ** 3 ? `${fmtGB(b)} GB` : fmtBytes(b));
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** The backend's own sentence without its full stop: the line adds its own. */
const sentence = (s: string) => s.trim().replace(/[.\s]+$/, "");

type Phase = "idle" | "confirm" | "running" | "done" | "failed";

/** A terminal status that is word-for-word the run the card showed before this clear started. */
function isStaleTerminal(
  st: HistoryClearStatus,
  base: { started: string | null; finished: string | null } | null,
): boolean {
  if (!base?.finished) return false;
  if (st.state !== "done" && st.state !== "failed") return false;
  return st.finished_at === base.finished && st.started_at === base.started;
}

/**
 * Change 43 (approved): "Clear all history" at the end of Settings → Storage & access, under Access.
 * Idle row → the app's own `.confirm` alertdialog → progress (polled) → a green done line or a red
 * partial line. Kept deliberately plain: it reuses `.subh` / `.kv` / `.confirm` / `.fbar` / `.perr`.
 */
export function HistoryBlock() {
  const [phase, setPhase] = useState<Phase>("idle");
  const [summary, setSummary] = useState<HistorySummary | null>(null);
  const [status, setStatus] = useState<HistoryClearStatus | null>(null);
  /** The 409's own count, until the shared job list has caught up with it. */
  const [blocked, setBlocked] = useState<number | null>(null);
  const [err, setErr] = useState("");
  /** #79-11: "Also delete notes", unticked every time the confirm opens. */
  const [withNotes, setWithNotes] = useState(false);
  /**
   * Polling only starts once POST /api/history/clear has answered 202: a GET issued before that can be
   * served by the previous clear's finished state, which would stop the poll and show the wrong result.
   */
  const [armed, setArmed] = useState(false);
  /** The terminal snapshot already on screen before this clear started, so it can never be mistaken for it. */
  const baseline = useRef<{ started: string | null; finished: string | null } | null>(null);
  const btn = useRef<HTMLButtonElement>(null);

  // The real source for "jobs are running" is the app's shared job list (store.jobs, kept live by SSE).
  const activeJobs = useStore((s) => s.jobs.filter((j) => isActive(j.status)).length);

  useEffect(() => {
    // Once the shared list knows about them, its number is the truth — and it clears when they finish,
    // so a stale 409 can never leave the button off for good.
    if (blocked != null && activeJobs > 0) setBlocked(null);
  }, [activeJobs, blocked]);

  const runningJobs = Math.max(activeJobs, blocked ?? 0);
  const busy = phase === "running";

  // What is there to delete (the bar's denominator), and a clear another tab already started.
  useEffect(() => {
    let live = true;
    api
      .historySummary()
      .then((s) => {
        if (live) setSummary(s);
      })
      .catch(() => {
        /* the row still works without it: the poll reports its own totals */
      });
    api
      .historyClear()
      .then((st) => {
        if (live && st?.state === "running") {
          setPhase("running");
          setArmed(true); // we are looking at a run that is already going: safe to poll for its end
        }
      })
      .catch(() => {
        /* no clear in flight (or an old backend): stay idle */
      });
    return () => {
      live = false;
    };
  }, []);

  // Poll while deleting; stop on done/failed, on unmount and when the section is left.
  useEffect(() => {
    if (phase !== "running" || !armed) return;
    let live = true;
    let timer: ReturnType<typeof setInterval> | undefined;
    const tick = async () => {
      try {
        const st = await api.historyClear();
        if (!live) return;
        // The previous run's own finished state (same start and finish) is not this clear's result.
        if (isStaleTerminal(st, baseline.current)) return;
        setStatus(st);
        if (st.state === "done" || st.state === "failed") {
          clearInterval(timer);
          setPhase(st.state);
          // The queue and History read the shared list: re-read it once the rows are gone.
          if (st.state === "done") loadJobs();
        }
      } catch {
        /* a lost poll keeps the last numbers — the delete itself runs on the server */
      }
    };
    tick();
    timer = setInterval(tick, HISTORY_POLL_MS);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [phase, armed]);

  async function startClear() {
    // What the card is showing right now is the previous run's result: remember it, do not poll until
    // the POST has created this one, and never accept the old snapshot as the new result.
    baseline.current = status ? { started: status.started_at, finished: status.finished_at } : null;
    setErr("");
    setBlocked(null);
    setStatus(null);
    setArmed(false);
    setPhase("running");
    try {
      const r = await api.clearHistory(withNotes);
      if (r?.summary) setSummary(r.summary);
      setArmed(true);
    } catch (e) {
      setPhase("idle");
      // A 409 with a usable job count is the "jobs are running" state; a 409 without one (another tab or
      // a /v1 client is already clearing) still has to say something and leave the button retryable.
      if (e instanceof HistoryBusyError && e.runningJobs) {
        setBlocked(e.runningJobs);
        return;
      }
      setErr(`Couldn't clear history — ${errText(e)}`);
    }
  }

  function cancel() {
    setPhase("idle");
    // Focus goes back where it came from, not to the top of the page.
    btn.current?.focus();
  }

  // `done`/`total` count every item kind (recordings + transcripts + documents): that is the bar.
  // The recording numbers on the line below are the real ones, from `per_kind.recordings`.
  const summaryTotal = summary ? summary.recordings + summary.transcripts + summary.documents : 0;
  const total = status?.total ?? summaryTotal;
  const done = status?.done ?? 0;
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  const per = status?.per_kind;

  const recDone = per?.recordings ?? 0;
  const recTotal = summary?.recordings ?? 0;
  const recLine = recTotal > 0 ? `${nf(recDone)} of ${nf(recTotal)} recordings` : things(recDone, "recording");

  const counts = [
    recLine,
    things(per?.transcripts ?? 0, "transcript"),
    things(per?.documents ?? 0, "document"),
    summary?.bytes ? `${size(summary.bytes)} in total` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const partial = [
    recLine,
    things(per?.transcripts ?? 0, "transcript"),
    things(per?.documents ?? 0, "document"),
  ].join(" · ");

  const doneLine =
    `Deleted ${things(per?.recordings ?? 0, "recording")}, ` +
    `${things(per?.transcripts ?? 0, "transcript")} and ` +
    `${things(per?.documents ?? 0, "document")} — ${size(status?.bytes_freed ?? 0)} freed.`;

  const why = sentence(status?.error ?? "");
  const failLine = why
    ? `Stopped at ${things(recDone, "recording")} — ${why}. Try again after fixing it.`
    : `Stopped at ${things(recDone, "recording")}. Try again after fixing it.`;

  const busyLine =
    runningJobs === 1
      ? "1 job is running. Clear history is off until it finishes."
      : `${nf(runningJobs)} jobs are running. Clear history is off until they finish.`;

  const bar = (
    <div
      className="pbar"
      role="progressbar"
      aria-valuemin={0}
      aria-valuemax={total}
      aria-valuenow={done}
      aria-label="Clearing history"
    >
      <i style={{ width: `${pct}%` }} />
    </div>
  );

  return (
    <div className="hist">
      <div className="subh kvh">History</div>
      <dl className="kv">
        <dt>Clear all history</dt>
        <dd>
          <div className="histrow">
            <span className="sub">{DESCRIPTION}</span>
            <button
              type="button"
              className="btn sm ghost danger"
              ref={btn}
              disabled={busy || runningJobs > 0}
              aria-disabled={busy || runningJobs > 0 ? true : undefined}
              aria-describedby={runningJobs > 0 && !busy ? "hist-busy" : undefined}
              onClick={() => {
                if (busy || runningJobs > 0) return;
                setWithNotes(false);
                setPhase("confirm");
              }}
            >
              Clear history…
            </button>
          </div>
        </dd>
      </dl>

      {runningJobs > 0 && !busy && (
        <div className="hprog">
          <div className="sub" id="hist-busy">{busyLine}</div>
        </div>
      )}

      {phase === "confirm" && (
        <div
          className="confirm"
          role="alertdialog"
          aria-labelledby="hist-confirm-t"
          aria-describedby="hist-confirm-d"
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              cancel();
            }
          }}
        >
          <p id="hist-confirm-t">
            Delete all recordings, transcripts and documents? This can't be undone.
            <span className="sub" id="hist-confirm-d">
              Search and the meaning index are cleared too. {withNotes ? "Workers" : "Notes, workers"}, settings, vocabulary and providers stay.
            </span>
          </p>
          <label className="spck clrnotes">
            <input type="checkbox" checked={withNotes} onChange={(e) => setWithNotes(e.target.checked)} />
            <b>Also delete notes</b>
            <small>
              {summary?.notes != null ? things(summary.notes, "note") : "Your notes"} with their summaries, questions and versions, the
              Trash and your folders. Unticked: notes stay and lose their recording.
            </small>
          </label>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={cancel}>Cancel</button>
            <button type="button" className="btn sm dangerfill" onClick={startClear}>Delete everything</button>
          </div>
        </div>
      )}

      {busy && (
        <div className="hprog" aria-live="polite" aria-busy="true">
          <div className="top"><span>Deleting…</span><span className="pct">{pct}%</span></div>
          {bar}
          <div className="sub">{counts}</div>
        </div>
      )}

      {phase === "done" && (
        <div className="fbar" role="status" aria-live="polite">
          <span className="msg ok">{doneLine}</span>
        </div>
      )}

      {phase === "failed" && (
        <>
          <div className="perr" role="alert">{failLine}</div>
          <div className="hprog" aria-live="polite">
            <div className="top"><span>Deleted so far</span><span className="pct">{nf(done)}</span></div>
            {bar}
            <div className="sub">{partial} deleted so far</div>
          </div>
        </>
      )}

      {err && <div className="perr" role="alert">{err}</div>}
    </div>
  );
}
