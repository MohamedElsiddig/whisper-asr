import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, urls } from "../api/client";
import { loadDetail, loadSettings, pollResidency, upsertJob, useStore } from "../api/store";
import type { Cleanup, CleanupCopy, CleanupRun } from "../api/types";
import { modelLabelOf } from "../components/Cleanup";
import { CleanupFoot, CleanupGrid, CleanupStrip, CleanupToolbar, audioLine } from "../components/CleanupPair";
import { MenuButton } from "../components/ExportBar";
import { Icon } from "../components/Icons";
import { TextModelPickButton, defaultPatch, overrideOf, type PickValue } from "../components/TextModelPick";
import {
  cleanupFraction,
  cleanupProgress,
  cloudAskText,
  failureReason,
  fmtAt,
  normaliseCleanup,
  normaliseRuns,
  pairRows,
  producerText,
  readOnlyDiff,
  runLogText,
  writeOnlyDiff,
} from "../lib/cleanup";
import { copyText } from "../lib/clipboard";
import { SOURCE_LABEL, cloudLabel } from "../lib/textmodel";
import { normaliseBuiltin, type BuiltinState } from "../lib/vram";
import { fmtAudio } from "../lib/format";
import { hrefFor } from "../lib/router";

/**
 * Change 46 (approved 2026-10-26, 46a–46i): **Cleaned vs Original**, side by side, with the text model for
 * this run chosen in the header.
 *
 * The original transcript is never changed — a clean-up is a second copy. This page shows both, aligned line by
 * line by `idx`, and names the model that produced the copy **at the moment it ran**, never the model that
 * happens to be selected now. Compare's card and grid are reused (`.card.cmp`, `.cstrip`, `.ctool`, `.cgrid`).
 */

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const POLL_MS = 1500;

/** A cloud run always asks first (D3), so a 409 that says "confirm" is the consent step, not a failure. */
const needsCloudConfirm = (e: unknown) => e instanceof ApiError && e.status === 409 && /confirm/i.test(e.message);

export function CleanupPage({ jobId }: { jobId: string }) {
  const job = useStore((s) => s.details[jobId]);
  const settings = useStore((s) => s.settings);
  const providers = useStore((s) => s.providers);
  const [missing, setMissing] = useState(false);
  const [only, setOnly] = useState(readOnlyDiff);
  const [active, setActive] = useState<number | null>(null);
  const [runs, setRuns] = useState<CleanupRun[]>([]);
  const [runsTotal, setRunsTotal] = useState(0);
  const [runsOpen, setRunsOpen] = useState(false);
  const [confirm, setConfirm] = useState<"reclean" | "cloud" | "remove" | null>(null);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [pick, setPick] = useState<PickValue | null>(null);
  const [inFlight, setInFlight] = useState<PickValue | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [awaitingCopy, setAwaitingCopy] = useState(false);
  const [openPicker, setOpenPicker] = useState(0);
  const [builtin, setBuiltin] = useState<BuiltinState | null>(null);
  const [runsState, setRunsState] = useState<"loading" | "ready" | "failed">("loading");
  const askedBuiltin = useRef(false);
  const askedCopy = useRef(false);
  const primaryRef = useRef<HTMLButtonElement>(null);
  const audio = useRef<HTMLAudioElement>(null);

  const cleanup = useMemo(() => normaliseCleanup(job?.cleanup), [job?.cleanup]);
  const status = cleanup?.status ?? null;
  const segments = useMemo(() => job?.segments ?? [], [job]);
  const cleanedSegs = useMemo(() => job?.segments_cleaned ?? [], [job]);
  const copy = cleanup?.copy ?? null;
  const stale = cleanup?.stale_reason ?? null;
  const hasCopy = cleanedSegs.length > 0;
  const running = status === "running";
  const empty = !!job && segments.length === 0 && !hasCopy;
  const rows = useMemo(() => pairRows(segments, cleanedSegs, cleanup?.edited_idx), [segments, cleanedSegs, cleanup?.edited_idx]);

  // The saved Text model — the picker opens here (A7) and a run uses it until the owner picks another.
  const savedPick: PickValue | null = useMemo(() => {
    const src = settings?.text_model_source;
    if (!src) return null;
    // W4: the Built-in's saved value is its **card key** (`builtin.model`), never the shared `model` id —
    // `text_model_name` still holds the last LM Studio/Ollama model, and must never be shown as "Built-in · …".
    const model = src === "builtin" ? builtin?.model ?? "" : settings?.text_model_name ?? "";
    return { source: src, model, provider_id: settings?.text_model_provider_id ?? null };
  }, [settings, builtin]);
  /**
   * While a run is in flight the trigger names **that run's** model, not the picker's next choice. The run
   * row is the honest source (a re-run does not rewrite the copy's `provider`/`model`, #46f); `inFlight` is
   * the pick this page started, and the saved pick is the fallback for a page opened before the run log lands.
   */
  const activeRun = runs.find((r) => r.status === "running") ?? null;
  const runPick: PickValue | null = running
    ? inFlight ?? (activeRun?.source ? { source: activeRun.source, model: activeRun.model_label ?? activeRun.model ?? "" } : null) ?? savedPick
    : null;
  const triggerPick = running ? runPick : pick ?? savedPick;
  /** What the header's Model trigger shows (W4: the Built-in's row label, never its card key). */
  const shownPick = useMemo<PickValue>(
    () => (triggerPick ? { source: triggerPick.source, model: modelLabelOf(triggerPick, builtin), provider_id: triggerPick.provider_id ?? null } : { source: "lmstudio", model: "" }),
    [triggerPick, builtin],
  );

  /**
   * W4: the Built-in is named by the worker's own row label (`qwen2.5-3b-instruct`), not by its card key —
   * the block is a plain read of `GET /api/textmodel` (never a probe), asked for only when the Built-in is the
   * source in play. Without it the page names the source alone rather than guessing a model.
   */
  const readBuiltin = useCallback(async () => {
    try {
      const raw = (await api.textModel()) as unknown as { builtin?: unknown };
      setBuiltin(normaliseBuiltin(raw.builtin));
    } catch {
      /* nothing read: the page shows `Built-in` without inventing a model name */
    }
  }, []);
  const builtinWanted = triggerPick?.source === "builtin";

  // ---- the reads: the job detail on mount, the run log when there is a clean-up, polling while it runs.
  useEffect(() => {
    let live = true;
    void loadDetail(jobId).then((d) => {
      if (live && !d) setMissing(true);
    });
    return () => {
      live = false;
    };
  }, [jobId]);

  useEffect(() => {
    if (!builtinWanted || askedBuiltin.current) return;
    askedBuiltin.current = true;
    void readBuiltin();
  }, [builtinWanted, readBuiltin]);

  const loadRuns = useCallback(async () => {
    try {
      const r = normaliseRuns(await api.cleanupRuns(jobId));
      setRuns(r.runs);
      setRunsTotal(r.total);
      setRunsState("ready");
    } catch {
      setRuns([]);
      setRunsTotal(0);
      setRunsState("failed");
    }
  }, [jobId]);

  useEffect(() => {
    if (!status) return;
    void loadRuns();
  }, [status, loadRuns]);

  useEffect(() => {
    if (!running) return;
    let live = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      await loadDetail(jobId);
      if (live) t = setTimeout(() => void tick(), POLL_MS);
    };
    t = setTimeout(() => void tick(), POLL_MS);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [running, jobId]);

  // The cleaned lines only arrive with the job detail; if the summary says done before they are here, ask once.
  useEffect(() => {
    if (!job || askedCopy.current) return;
    if ((status === "done" || status === "stale") && (job.segments_cleaned?.length ?? 0) === 0) {
      askedCopy.current = true;
      setAwaitingCopy(true);
      void loadDetail(jobId).finally(() => setAwaitingCopy(false));
    }
  }, [job, status, jobId]);

  useEffect(() => setDismissed(false), [status]);

  // ---- actions
  const run = useCallback(
    async (cloudConfirmed = false) => {
      setConfirm(null);
      setErr(null);
      setBusy(true);
      try {
        const next = pick ?? savedPick;
        const j = await api.startCleanup(jobId, { pick: overrideOf(next, savedPick), confirmCloud: cloudConfirmed });
        upsertJob(j);
        setInFlight(next);
        // A run with the Built-in model loads it on the GPU (and evicts Whisper): the header pill and the Text
        // model card must follow that swap, not wait for the next 10 s health tick.
        pollResidency();
      } catch (e) {
        if (needsCloudConfirm(e)) {
          setConfirm("cloud");
          return;
        }
        setErr(errText(e));
      } finally {
        setBusy(false);
      }
    },
    [jobId, pick, savedPick],
  );

  const nextPick = pick ?? savedPick;
  const resolvedSource = nextPick?.source ?? null;
  // W4: the names the sentences print — the Built-in's row label, never its card key or another source's model.
  const nextLabel = modelLabelOf(nextPick, builtin);
  const nextName = nextPick ? (nextLabel ? `${SOURCE_LABEL[nextPick.source]} · ${nextLabel}` : SOURCE_LABEL[nextPick.source]) : "";
  const triggerName = modelLabelOf(triggerPick, builtin) || triggerPick?.model || "";

  const askRun = () => {
    if (busy || running) return;
    if (hasCopy) {
      setConfirm("reclean");
      return;
    }
    if (resolvedSource === "cloud") {
      setConfirm("cloud");
      return;
    }
    void run();
  };

  const again = () => (resolvedSource === "cloud" ? setConfirm("cloud") : void run());
  /** Esc or Cancel: close the note and put the owner back on the button that opened it. */
  const cancelConfirm = useCallback(() => {
    setConfirm(null);
    primaryRef.current?.focus();
  }, []);

  const stop = async () => {
    setStopping(true);
    try {
      upsertJob(await api.cancelCleanup(jobId));
      await loadRuns();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setStopping(false);
    }
  };

  const removeCopy = async () => {
    setConfirm(null);
    setBusy(true);
    try {
      await api.removeCleanup(jobId);
      setRuns([]);
      setRunsTotal(0);
      setRunsOpen(false);
      await loadDetail(jobId);
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const chooseModel = async (p: PickValue, makeDefault: boolean) => {
    setPick(p);
    setDismissed(false);
    if (!makeDefault) return;
    try {
      await api.saveTextModel(defaultPatch(p));
      await loadSettings();
      // The Built-in's saved key lives in the block, so re-read it: the next `savedPick` must be the new one.
      if (p.source === "builtin") await readBuiltin();
    } catch (e) {
      setErr(errText(e));
    }
  };

  const seek = (t: number, idx: number) => {
    setActive(idx);
    const a = audio.current;
    if (!a) return;
    try {
      a.currentTime = Math.max(0, t);
      const p = a.play();
      if (p && typeof p.catch === "function") p.catch(() => {});
    } catch {
      /* no audio element in this browser */
    }
  };

  const setOnlyDiff = (v: boolean) => {
    setOnly(v);
    writeOnlyDiff(v);
  };

  // The cloud confirm is asked on **every** run — before a first run (the start block) and before a re-run
  // (under the strip), so both branches render the same note.
  const cloudNote = confirm === "cloud" && (
    <ConfirmNote
      tone="ask"
      lead={cloudAskText(segments, cloudLabel(providers, pick?.provider_id ?? savedPick?.provider_id, pick?.model ?? savedPick?.model))}
      text="The text leaves this machine."
      confirmLabel="Send and clean up"
      busy={busy}
      onCancel={cancelConfirm}
      onConfirm={() => void run(true)}
    />
  );

  // ---- states
  if (missing)
    return (
      <main className="page" id="p-cleanup">
        <section className="card emptycard">
          <div className="empty">
            <h3>Job not found</h3>
            <p>
              It may have been deleted. <a className="btn sm" href={hrefFor.history}>Open History</a>
            </p>
          </div>
        </section>
      </main>
    );

  const header = (() => {
    if (!job)
      return (
        <div className="ch cmph">
          <a className="btn sm ghost" href={hrefFor.history} aria-label="Back to the transcript"><span aria-hidden="true">←</span></a>
          <h2 id="h-cleanup">Loading…</h2>
        </div>
      );
    if (empty)
      return (
        <div className="ch cmph">
          <a className="btn sm ghost" href={hrefFor.job(jobId)} aria-label="Back to the transcript"><span aria-hidden="true">←</span></a>
          <h2 id="h-cleanup" title={job.filename}>{job.filename}</h2>
          <span className="note left">{fmtAudio(job.audio_sec)} · no transcript</span>
        </div>
      );
    const primaryLabel = hasCopy ? "Clean up again" : "Clean up transcript";
    const showPrimary = !running && !(status === "failed" && !hasCopy) && stale !== "transcript";
    return (
      <div className="ch cmph">
        <a className="btn sm ghost" href={hrefFor.job(jobId)} aria-label="Back to the transcript"><span aria-hidden="true">←</span></a>
        <h2 id="h-cleanup" title={job.filename}>{job.filename}</h2>
        <span className="note left">{audioLine(job)}</span>
        <span className="end cmpacts">
          <span className="ml" aria-hidden="true">Model</span>
          <TextModelPickButton value={shownPick} disabled={running} onPick={chooseModel} openSignal={openPicker} />
          {showPrimary && (
            <button ref={primaryRef} type="button" className="btn sm primary" disabled={busy} onClick={askRun}>
              {busy ? <span className="spin" aria-hidden="true" /> : <Icon name="spark" />}
              {primaryLabel}
            </button>
          )}
          {hasCopy && (
            <MenuButton
              icon={<Icon name="more" />}
              label={null}
              ariaLabel="Clean-up options"
              title="Clean-up options"
              chevron={false}
              items={[
                { key: "delete", label: <><Icon name="x" /><span>Delete the cleaned copy</span></>, danger: true, onSelect: () => setConfirm("remove") },
                { key: "log", label: <><Icon name="copy" /><span>Copy the run log</span></>, disabled: runsState !== "ready", onSelect: () => void copyText(runLogText(runs, copy?.run_id ?? null)) },
                { key: "job", label: <><Icon name="note" /><span>Open the job</span></>, href: hrefFor.job(jobId) },
              ]}
            />
          )}
        </span>
      </div>
    );
  })();

  const body = (() => {
    if (!job) return loadingBlock();
    if (empty)
      return (
        <div className="cstart">
          <p>This recording has no transcript, so there is nothing to clean up.</p>
          <a className="btn sm" href={hrefFor.job(jobId)}>Back to the transcript</a>
        </div>
      );
    // The summary says a copy exists but its lines arrive with the detail: say so, never show an empty grid.
    if (awaitingCopy && !hasCopy) return loadingBlock();

    if (status === "failed" && !hasCopy)
      return (
        <div className="cstart">
          <p className="merr" role="alert">The clean-up failed: {failureReason(cleanup?.error)}.</p>
          <p>The original transcript is unchanged — nothing was replaced, and exports still use it.</p>
          <span className="acts">
            <button type="button" className="btn primary" disabled={busy} onClick={askRun}>Try again</button>
            <button type="button" className="btn" onClick={() => setOpenPicker((n) => n + 1)}>Change model</button>
          </span>
        </div>
      );

    if (running && !hasCopy) return progressBlock(false, cleanup, copy, runPick, builtin, stop, stopping);

    if (!hasCopy && !running)
      return (
        <>
          {err && <ErrorNote text={err} onDismiss={() => setErr(null)} />}
          {cloudNote}
          <div className="cstart">
            <p>Cleaning up fixes names, terms, capitalisation and punctuation. It never rewrites the meaning, and the original transcript stays exactly as it is.</p>
            <p className="muted">
              {nextPick ? (
                <>
                  <b>{nextName}</b> is selected. Change it with <b>Model</b> above;{" "}
                  {nextPick.source === "cloud"
                    ? "the text goes to that provider, and it asks before every clean-up."
                    : "the clean-up runs here on this machine."}
                </>
              ) : (
                <>No text model is chosen yet. Pick one with <b>Model</b> above.</>
              )}
            </p>
          </div>
        </>
      );

    const failedRun = runs[0]?.status === "failed" ? runs[0] : undefined;
    const failedAgain = status === "failed" && hasCopy && !dismissed;
    const editedLines = Math.max(0, cleanup?.lines_edited ?? 0) || (cleanup?.stale_count ?? 0);
    return (
      <>
        {running && progressBlock(true, cleanup, copy, runPick, builtin, stop, stopping)}
        <CleanupStrip
          copy={copy}
          cleanup={cleanup ?? blankCleanup}
          rows={rows}
          runs={runs}
          runsTotal={runsTotal}
          runsOpen={runsOpen}
          onRuns={setRunsOpen}
          currentRunId={copy?.run_id ?? null}
          lineCount={segments.length}
        />
        {confirm === "reclean" && (
          <ConfirmNote
            lead={`Clean up again with ${triggerName || "this model"}?`}
            text="The cleaned text is replaced. The original stays."
            confirmLabel="Clean up again"
            onCancel={cancelConfirm}
            onConfirm={again}
          />
        )}
        {cloudNote}
        {confirm === "remove" && (
          <ConfirmNote
            lead="Delete the cleaned copy?"
            text="The original transcript stays, and exports go back to the original."
            confirmLabel="Delete"
            danger
            busy={busy}
            onCancel={cancelConfirm}
            onConfirm={() => void removeCopy()}
          />
        )}
        {err && <ErrorNote text={err} onDismiss={() => setErr(null)} />}
        {failedAgain && (
          <div className="cunote err" role="alert">
            <Icon name="alert" />
            <span>
              <b>
                Cleaning up with {failedRun?.source ? `${SOURCE_LABEL[failedRun.source]} · ` : ""}
                {failedRun?.model_label ?? failedRun?.model ?? cleanup?.model ?? "the text model"} failed.
              </b>{" "}
              The copy below is still from {producerText(copy)}.
            </span>
            <span className="sp" />
            <button type="button" className="btn sm" onClick={() => { setDismissed(true); setOpenPicker((n) => n + 1); }}>Change model</button>
            <button type="button" className="btn sm" onClick={askRun}>Try again</button>
            <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setDismissed(true)}><Icon name="x" /></button>
          </div>
        )}
        {!failedAgain && stale === "edits" && (
          <div className="cunote info" role="status">
            <Icon name="note" />
            <span>
              <b>{editedLines} {editedLines === 1 ? "line edited" : "lines edited"} since this clean-up.</b>{" "}
              The original keeps your edits; this copy is out of date.
            </span>
          </div>
        )}
        {!failedAgain && stale === "filter" && (
          <div className="cunote info" role="status">
            <Icon name="note" />
            <span>
              <b>{cleanup?.stale_count ?? 0} hidden lines were shown after this clean-up.</b> The cleaned text doesn't cover them.
            </span>
          </div>
        )}
        {copy?.ready === false && (
          <div className="cunote err" role="alert">
            <Icon name="alert" />
            <span>
              {/*
                W2: `copy.reason` is the backend's **whole sentence** — it covers "the worker isn't answering"
                and "the card can't run this model" as well as "the model is gone". Using it under a hard-coded
                "isn't on this machine any more." claimed a cause that had not been read; the drawn pair is
                kept only for a backend that reports `ready: false` without a reason.
              */}
              {copy.reason ? (
                <b>{copy.reason}</b>
              ) : (
                <>
                  <b>{copy.model_label ?? copy.model} isn't on this machine any more.</b>{" "}
                  The copy below was made with it. Pick another model, or download it in System → Wording.
                </>
              )}
            </span>
            <span className="sp" />
            <button type="button" className="btn sm" onClick={() => setOpenPicker((n) => n + 1)}>Choose a model</button>
            <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setDismissed(true)}><Icon name="x" /></button>
          </div>
        )}
        {stale === "transcript" ? (
          <div className="cswap">
            <h3>The transcript was replaced after this clean-up.</h3>
            <p>
              The copy in this job was written from the previous transcript
              {copy?.transcript_model ? ` (${copy.transcript_model})` : ""} by {producerText(copy)} on {fmtAt(copy?.at)}, so its
              lines no longer line up with the one you have now. The original is safe — only the copy is out of date.
            </p>
            <span className="acts">
              <button type="button" className="btn primary" disabled={busy} onClick={askRun}>
                <Icon name="spark" />
                Clean up again
              </button>
            </span>
          </div>
        ) : (
          <>
            <CleanupToolbar rows={rows} only={only} onOnly={setOnlyDiff} job={job} />
            <CleanupGrid job={job} rows={rows} only={only} active={active} onSeek={seek} copy={copy} canSeek={!!job.audio_available} />
            <CleanupFoot />
          </>
        )}
      </>
    );
  })();

  return (
    <main className="page" id="p-cleanup">
      <section className="card cmp cpair" aria-labelledby="h-cleanup">
        {header}
        {body}
      </section>
      {job?.audio_available && <audio ref={audio} src={urls.audio(jobId)} preload="none" hidden />}
    </main>
  );
}

/**
 * 46e/46c: one inline confirm (`confirm` = red-soft, `ask` = amber-soft). It takes focus on the safe action,
 * closes on Escape, and gives focus back to the primary through `onCancel` — one keyboard model for all three.
 */
function ConfirmNote({
  lead,
  text,
  confirmLabel,
  tone = "confirm",
  danger = false,
  busy = false,
  onCancel,
  onConfirm,
}: {
  lead: string;
  text: string;
  confirmLabel: string;
  tone?: "confirm" | "ask";
  danger?: boolean;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.querySelector<HTMLButtonElement>("button")?.focus({ preventScroll: true });
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onCancel();
      }
    };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onCancel]);
  return (
    <div className={`cunote ${tone}`} role="status" ref={box}>
      <Icon name="alert" />
      <span>
        <b>{lead}</b> {text}
      </span>
      <span className="sp" />
      <button type="button" className="btn sm" onClick={onCancel}>Cancel</button>
      <button type="button" className={`btn sm${danger ? " dangerfill" : " primary"}`} disabled={busy} onClick={onConfirm}>
        {confirmLabel}
      </button>
    </div>
  );
}

function loadingBlock() {
  return (
    <div className="cprog" role="status" aria-live="polite">
      <div className="line">
        <span className="spin" aria-hidden="true" />
        <b>Loading the cleaned text…</b>
      </div>
    </div>
  );
}

function ErrorNote({ text, onDismiss }: { text: string; onDismiss: () => void }) {
  return (
    <div className="cunote err" role="alert">
      <Icon name="alert" />
      <span>{text}</span>
      <span className="sp" />
      <a className="btn sm" href={hrefFor.systemTab("text")}>Open System → Wording</a>
      <button type="button" className="iconbtn" aria-label="Dismiss" onClick={onDismiss}><Icon name="x" /></button>
    </div>
  );
}

function progressBlock(
  again: boolean,
  cleanup: Cleanup | null,
  copy: CleanupCopy | null,
  runPick: PickValue | null,
  builtin: BuiltinState | null,
  stop: () => void,
  stopping: boolean,
) {
  const pct = Math.round(cleanupFraction(cleanup) * 100);
  const batches = cleanupProgress(cleanup);
  // First run: "Cleaning up with qwen2.5-3b-instruct…"; re-run: "Cleaning up with LM Studio · qwen2.5-7b…".
  // W4: the name is the label the strip and the run log print, never the Built-in's card key.
  const name = modelLabelOf(runPick, builtin);
  const who = runPick ? (again ? `${SOURCE_LABEL[runPick.source]}${name ? ` · ${name}` : ""}` : name || "the text model") : "the text model";
  return (
    <div className="cprog" role="status" aria-live="polite">
      <div className="line">
        <b>{`Cleaning up with ${who}…`}</b>
        <span className="mono">{pct}%</span>
        {batches && <span className="muted">{batches.done} of {batches.total} batches</span>}
        <span className="sp" />
        <button type="button" className="btn sm stop" disabled={stopping} onClick={stop}>
          {stopping ? <span className="spin" aria-hidden="true" /> : <Icon name="stop" />}
          Stop
        </button>
      </div>
      <div className="pbar" role="progressbar" aria-label="Clean-up progress" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${pct}%` }} />
      </div>
      <p className="muted">
        {again ? (
          <>
            The copy below was made by <b>{producerText(copy)}</b> and stays until the new one is ready.
          </>
        ) : (
          "The original transcript stays as it is; nothing is replaced until the clean-up finishes."
        )}
      </p>
    </div>
  );
}

/** A `Cleanup` with nothing in it, so the strip can render while the payload catches up. */
const blankCleanup: Cleanup = {
  status: "done",
  progress: 1,
  batches: 0,
  batches_done: 0,
  failed_batches: 0,
  lines_changed: 0,
  words_changed: 0,
  provider: null,
  model: null,
  error: null,
  sec: null,
  created_at: "",
  mode: "original",
  lines_edited: 0,
};
