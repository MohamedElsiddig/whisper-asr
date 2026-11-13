import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { loadBuiltinText, loadDetail, loadSettings, upsertJob, useStore } from "../api/store";
import type { CleanedSegment, Cleanup, Job, JobDetail } from "../api/types";
import {
  cloudAskText,
  diffOf,
  failureText,
  normaliseCleanup,
  type SegmentDiff,
} from "../lib/cleanup";
import { cloudLabel, isTextSource } from "../lib/textmodel";
import type { BuiltinState } from "../lib/vram";
import { defaultPatch, overrideOf, savedPick as savedPickOf, type PickValue } from "./TextModelPick";
import { Icon } from "./Icons";

/**
 * Design change 38 (approved): **Clean up transcript** on a finished job.
 *
 * The original is never touched: a clean-up is a second copy (`segments_cleaned`), and the Original |
 * Cleaned switch picks which one is shown and exported (D9). The view always opens on Original (D8);
 * nothing flips by itself. The backend also stores the switch (`PATCH {cleanup_mode}`) so documents and
 * exports follow it; this hook keeps the view state and drives the polls.
 */

export type CleanupMode = "original" | "cleaned";

/**
 * W4 (change 46d): the model name a pick is **shown** with.
 *
 * Every source but the Built-in already carries the model id it runs. The Built-in's saved value is a card key
 * (`"3b"`/`"7b"`), while a run uses the worker's effective row and the strip and the run log print that row's
 * **label** (`Built-in · qwen2.5-3b-instruct`). So resolve the label from the `/api/textmodel` `builtin` block:
 * the row the pick names, else the worker's effective row (`builtin.model`), else the resident one
 * (`builtin.loaded`), else the first installed row. `""` when nothing was read — the caller then names the
 * source alone, and never the stale `text_model_name` of another source.
 */
export function modelLabelOf(pick: PickValue | null, builtin: BuiltinState | null | undefined): string {
  if (!pick) return "";
  if (pick.source !== "builtin") return pick.model;
  const rows = builtin?.models ?? [];
  const rowFor = (v: string | null | undefined) =>
    v ? rows.find((m) => m.key === v || m.id === v || m.label === v) : undefined;
  if (!builtin) return "";
  return (
    rowFor(pick.model)?.label ??
    rowFor(builtin.model)?.label ??
    rowFor(builtin.loaded)?.label ??
    rows.find((m) => m.installed)?.label ??
    rows[0]?.label ??
    ""
  );
}

export type CleanupAction = "viewCleaned" | "openPair" | "tryAgain" | "dismiss" | "cancel" | "remove" | "send" | "retryLoad" | "setUp";

/** One row under the toolbar. `tone` picks the colour + icon; `actions` says which buttons it gets. */
export interface CleanupNote {
  tone: "info" | "ok" | "err" | "confirm" | "ask";
  lead?: string;
  text?: string;
  /** Rendered as `<code>` at the end of `text` (the `…_cleaned.txt` note). */
  code?: string;
  actions: CleanupAction[];
}

export interface CleanupController {
  cleanup: Cleanup | null;
  cleaned: CleanedSegment[] | null;
  mode: CleanupMode;
  showChanges: boolean;
  busy: boolean;
  note: CleanupNote | null;
  /** Only when Show changes is on (built once from the backend's per-line diff). */
  diff: SegmentDiff | null;
  /**
   * Change 46c: what the picker shows — the **value** it matches rows against (the Built-in's card key, so its
   * row is the current one, QA D1) and the **name** it prints (the Built-in's row label, or the running run's
   * model while one is in flight, so the button never claims a choice the run did not use).
   */
  picker: { value: PickValue | null; label: string };
  /** `Make it my default` is the one act that writes the global Text model (`PUT /api/textmodel`). */
  choose: (pick: PickValue, makeDefault: boolean) => void;
  start: () => void;
  /** Opens the inline "Remove the cleaned text?" confirm. */
  remove: () => void;
  flip: (mode: CleanupMode) => void;
  setShowChanges: (v: boolean) => void;
  dismiss: () => void;
  act: (a: CleanupAction) => void;
}

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** A 409 that means "you cannot start yet", versus a surprise (already running, not finished). */
const cannotStart = (e: unknown) =>
  e instanceof ApiError && e.status === 409 && !/already running|not finished|no transcript/i.test(e.message);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function useCleanup(job: JobDetail): CleanupController {
  const settings = useStore((s) => s.settings);
  const providers = useStore((s) => s.providers);
  const builtinText = useStore((s) => s.builtinText);
  const [cleanup, setCleanup] = useState<Cleanup | null>(job.cleanup ?? null);
  const [cleaned, setCleaned] = useState<CleanedSegment[] | null>(job.segments_cleaned ?? null);
  const [mode, setMode] = useState<CleanupMode>("original");
  const [showChanges, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  /** Change 46c: the owner's pick for the **next** run only; `null` = the saved Text model (A7). */
  const [pick, setPick] = useState<PickValue | null>(null);
  const [confirm, setConfirm] = useState<"remove" | "cloud" | null>(null);
  const [notice, setNotice] = useState<{ kind: "nomodel" | "blocked" | "loadErr" | "removeErr" | "cleanedLoading" | "pickErr"; detail?: string } | null>(null);
  const [dismissed, setDismissed] = useState<"done" | "failed" | null>(null);
  const alive = useRef(true);
  const pollId = useRef<number | null>(null);
  /** One poll chain at a time: a job opened mid-clean-up resumes watching it. */
  const polling = useRef(false);
  /** The stored switch is reconciled once per job open (see the effect below). */
  const reconciled = useRef<string | null>(null);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      if (pollId.current != null) window.clearTimeout(pollId.current);
    };
  }, []);

  // Opening another job starts clean: Original, no diff, no stale notes (D8).
  useEffect(() => {
    setCleanup(job.cleanup ?? null);
    setCleaned(job.segments_cleaned ?? null);
    setMode("original");
    setShow(false);
    setBusy(false);
    setPick(null);
    setConfirm(null);
    setNotice(null);
    setDismissed(null);
    reconciled.current = null;
  }, [job.id]);

  /**
   * D8/D9: the view opens on Original. If the job was left on Cleaned, put the stored switch back so
   * downloads and documents agree with the screen (the export links also carry an explicit `cleaned=0`).
   * Once per job: a later flip is the owner's move and must not be undone.
   */
  useEffect(() => {
    if (!job.cleanup || reconciled.current === job.id) return;
    reconciled.current = job.id;
    if (job.cleanup.mode === "cleaned") {
      void api.setCleanupMode(job.id, "original").then((j) => upsertJob(j)).catch(() => {});
    }
  }, [job.id, job.cleanup]);

  // Opening another job stops watching the previous one's clean-up.
  useEffect(
    () => () => {
      if (pollId.current != null) window.clearTimeout(pollId.current);
      polling.current = false;
    },
    [job.id],
  );

  // A store update (SSE / detail reload) brings the backend's own clean-up fields in.
  useEffect(() => {
    if (job.cleanup) setCleanup(job.cleanup);
    if (job.segments_cleaned?.length) setCleaned(job.segments_cleaned);
  }, [job.cleanup, job.segments_cleaned]);

  const schedule = useCallback((id: string) => {
    if (polling.current) return;
    polling.current = true;
    if (pollId.current != null) window.clearTimeout(pollId.current);
    const tick = async (failures: number) => {
      await sleep(1500);
      if (!alive.current) return;
      let next: Cleanup | null = null;
      try {
        next = normaliseCleanup(await api.cleanupState(id));
      } catch {
        if (failures + 1 >= 3) {
          polling.current = false;
          setBusy(false);
          setNotice({ kind: "loadErr" });
          setCleanup((c) => (c ? { ...c, status: "failed", error: "Couldn't read the clean-up." } : c));
          return;
        }
        pollId.current = window.setTimeout(() => void tick(failures + 1), 0);
        return;
      }
      if (!alive.current) return;
      if (next) setCleanup(next);
      if (next?.status === "running") {
        pollId.current = window.setTimeout(() => void tick(0), 0);
        return;
      }
      polling.current = false;
      setBusy(false);
      setNotice(null);
      // The cleaned lines themselves only come with the job detail, not with the summary.
      void loadDetail(id);
    };
    pollId.current = window.setTimeout(() => void tick(0), 0);
  }, []);

  // A job opened while its clean-up is still running keeps watching it (not only after a POST here).
  useEffect(() => {
    if (cleanup?.status === "running") schedule(job.id);
  }, [cleanup?.status, job.id, schedule]);

  /**
   * Change 46c (A7), S1: the saved Text model is where the picker opens, and the run's model until the owner
   * changes it here — built by the **shared** `savedPick()` so the job page and the pair page cannot drift.
   */
  const savedPick = useMemo(() => savedPickOf(settings, builtinText), [settings, builtinText]);
  /**
   * The run in flight, as the backend recorded it (the honest source: the picker's pick may be newer).
   *
   * Stage A/W1: the payload's `run` names **that run's** own producer, and it can differ from
   * `provider`/`model` — those describe the copy on screen, which a re-run does not replace until it lands. The
   * picker must name the run it is describing, so the model above and the warning below agree. An older
   * payload has no `run`, and then the copy's own fields are the only honest answer left.
   */
  const runPick = useMemo<PickValue | null>(() => {
    if (cleanup?.status !== "running") return null;
    const latest = cleanup.run;
    if (latest?.status === "running" && isTextSource(latest.provider)) {
      return { source: latest.provider, model: latest.model ?? "" };
    }
    if (!isTextSource(cleanup.provider)) return null;
    return { source: cleanup.provider, model: cleanup.model ?? "" };
  }, [cleanup?.status, cleanup?.run?.status, cleanup?.run?.provider, cleanup?.run?.model, cleanup?.provider, cleanup?.model]);
  const nextPick = pick ?? savedPick;
  const triggerPick = runPick ?? nextPick;
  /** What the trigger prints: the Built-in's row label, never its card key (`modelLabelOf`, W4). */
  const pickerLabel = useMemo(() => (triggerPick ? modelLabelOf(triggerPick, builtinText) || triggerPick.model : ""), [triggerPick, builtinText]);
  // The Built-in's row label comes from the app's block (`/api/textmodel`), read on demand only.
  const builtinWanted = triggerPick?.source === "builtin";
  useEffect(() => {
    if (builtinWanted && !builtinText) void loadBuiltinText();
  }, [builtinWanted, builtinText]);

  const run = useCallback(
    async (confirmCloud = false) => {
      setConfirm(null);
      setNotice(null);
      setDismissed(null);
      if (mode === "cleaned") {
        setMode("original");
        setShow(false);
        void api.setCleanupMode(job.id, "original").catch(() => {});
      }
      setBusy(true);
      try {
        // Change 46c: the pick goes in the start body only — an untouched picker sends nothing and the
        // backend keeps using the saved Text model. Nothing here writes the global setting.
        const res: Job = await api.startCleanup(job.id, { pick: overrideOf(nextPick, savedPick), confirmCloud });
        if (!alive.current) return;
        const c = normaliseCleanup(res.cleanup);
        if (c) setCleanup(c);
        if (!c || c.status === "running") schedule(job.id);
        else setBusy(false);
      } catch (e) {
        if (!alive.current) return;
        setBusy(false);
        // A stale screen (the source went cloud after this page loaded) still gets its consent step.
        if (e instanceof ApiError && e.status === 409 && /confirm/i.test(e.message)) {
          setConfirm("cloud");
          return;
        }
        if (cannotStart(e)) {
          const m = errText(e);
          // "Cloud clean-up is off" / "Confirm…" are their own instructions, not the no-model copy.
          setNotice(/cloud|confirm/i.test(m) ? { kind: "blocked", detail: m } : { kind: "nomodel", detail: m });
          return;
        }
        if (e instanceof ApiError && e.status === 409) {
          setNotice({ kind: "blocked", detail: e.message });
          return;
        }
        setCleanup({ status: "failed", progress: 0, batches: 0, batches_done: 0, failed_batches: 0, lines_changed: 0, words_changed: 0, provider: null, model: null, error: errText(e), sec: null, created_at: "", mode: "original", lines_edited: 0 });
      }
    },
    [job.id, mode, schedule, nextPick, savedPick],
  );

  /**
   * Change 46c: picking a model never writes anything. `Make it my default` (off by default) is the one act
   * that saves the global Text model, with the picker's existing default path (`defaultPatch`).
   */
  const choose = useCallback((p: PickValue, makeDefault: boolean) => {
    setPick(p);
    setDismissed(null);
    if (!makeDefault) return;
    void (async () => {
      try {
        await api.saveTextModel(defaultPatch(p));
        await loadSettings();
        // The Built-in's saved key lives in its block, so re-read it: the next saved pick must be the new one.
        if (p.source === "builtin") await loadBuiltinText(true);
      } catch (e) {
        if (alive.current) setNotice({ kind: "pickErr", detail: errText(e) });
      }
    })();
  }, []);

  const loadCleaned = useCallback(async () => {
    setNotice({ kind: "cleanedLoading" });
    try {
      const d = await loadDetail(job.id);
      if (!alive.current) return;
      if (d?.segments_cleaned?.length) {
        setCleaned(d.segments_cleaned);
        setNotice(null);
        return;
      }
      setNotice({ kind: "loadErr" });
    } catch {
      if (alive.current) setNotice({ kind: "loadErr" });
    }
  }, [job.id]);

  const flip = useCallback(
    (m: CleanupMode) => {
      setMode(m);
      if (m === "original") setShow(false);
      // The backend stores the switch so exports and documents follow it (D9). A failed PATCH is not fatal
      // here because every export link carries `?cleaned=1` explicitly.
      void api.setCleanupMode(job.id, m).then((j) => upsertJob(j)).catch(() => {});
      if (m === "cleaned" && !cleaned) void loadCleaned();
    },
    [job.id, cleaned, loadCleaned],
  );

  const start = useCallback(() => {
    if (busy) return;
    // Cloud asks every time (D3) — for the model this run would use, not only the saved one.
    if (nextPick?.source === "cloud") setConfirm("cloud");
    else void run();
  }, [busy, nextPick, run]);

  const remove = useCallback(async () => {
    setBusy(true);
    try {
      await api.removeCleanup(job.id);
      if (!alive.current) return;
      setCleanup(null);
      setCleaned(null);
      setMode("original");
      setShow(false);
      setConfirm(null);
      setNotice(null);
      setDismissed(null);
    } catch (e) {
      if (alive.current) {
        setConfirm(null);
        setNotice({ kind: "removeErr", detail: errText(e) });
      }
    } finally {
      if (alive.current) setBusy(false);
    }
  }, [job.id]);

  const dismiss = useCallback(() => {
    if (cleanup?.status === "done") setDismissed("done");
    else if (cleanup?.status === "failed") setDismissed("failed");
    setNotice((n) => (n && n.kind !== "cleanedLoading" ? null : n));
  }, [cleanup?.status]);

  const act = useCallback(
    (a: CleanupAction) => {
      if (a === "cancel") return setConfirm(null);
      if (a === "remove") return void remove();
      if (a === "send") return void run(true);
      if (a === "dismiss") return dismiss();
      if (a === "viewCleaned") {
        setDismissed("done");
        flip("cleaned");
        return;
      }
      if (a === "tryAgain") return start();
      if (a === "retryLoad") return void loadCleaned();
    },
    [remove, run, dismiss, flip, start, loadCleaned],
  );

  /** The run a consent step would send with: the chosen pick when it is cloud, else the saved one (D3). */
  const cloudPick = nextPick?.source === "cloud" ? nextPick : savedPick;
  const cloudTitle = cloudAskText(
    job.segments ?? [],
    cloudLabel(providers, cloudPick?.provider_id, cloudPick?.model),
  );

  const note: CleanupNote | null = (() => {
    if (confirm === "remove")
      return {
        tone: "confirm",
        lead: "Remove the cleaned text?",
        text: "The original transcript stays, and exports go back to the original.",
        actions: ["cancel", "remove"],
      };
    if (confirm === "cloud")
      return { tone: "ask", lead: cloudTitle, text: "The text leaves this machine.", actions: ["cancel", "send"] };
    if (notice?.kind === "nomodel")
      return {
        tone: "err",
        lead: "No text model yet.",
        text: "Set one up in System → Text model to clean up a transcript.",
        actions: ["setUp", "dismiss"],
      };
    if (notice?.kind === "blocked")
      return { tone: "err", text: notice.detail, actions: ["dismiss"] };
    if (notice?.kind === "removeErr")
      return {
        tone: "err",
        text: `Couldn't remove the cleaned text.${notice.detail ? ` ${notice.detail}` : ""}`,
        actions: ["dismiss"],
      };
    if (notice?.kind === "pickErr")
      return {
        tone: "err",
        text: `Couldn't save that as your default.${notice.detail ? ` ${notice.detail}` : ""}`,
        actions: ["dismiss"],
      };
    // Change 39: a saved line edit makes the cleaned copy out of date. It stays viewable and exportable,
    // but never looks current; "Clean up again" lives in the toolbar's ⋯ menu (change 38).
    if (cleanup?.status === "stale") {
      const n = Math.max(0, cleanup.lines_edited);
      return {
        tone: "info",
        text: `${n} ${n === 1 ? "line" : "lines"} edited since the clean-up.`,
        actions: [],
      };
    }
    if (cleanup?.status === "failed" && dismissed !== "failed") {
      const f = failureText(cleanup.error);
      return { tone: "err", lead: f.lead, text: f.text, actions: ["tryAgain", "dismiss"] };
    }
    if (cleanup?.status === "done" && dismissed !== "done")
      return {
        tone: "ok",
        lead: "Cleaned text is ready",
        text: cleanup.lines_changed != null ? `· ${cleanup.lines_changed} ${cleanup.lines_changed === 1 ? "line" : "lines"} changed` : undefined,
        // Change 46a (A8): the pair page is one click from the note; the switch itself is unchanged.
        actions: ["viewCleaned", "openPair", "dismiss"],
      };
    if (notice?.kind === "loadErr")
      return { tone: "err", text: "Couldn't load the cleaned text.", actions: ["retryLoad", "dismiss"] };
    if (notice?.kind === "cleanedLoading" && mode === "cleaned")
      return { tone: "info", text: "Loading the cleaned text…", actions: [] };
    if (mode === "cleaned")
      return {
        tone: "info",
        text: "Exports and documents use the cleaned text — files are saved as ",
        code: "…_cleaned.txt",
        actions: [],
      };
    return null;
  })();

  const diff = useMemo(
    () => (showChanges && mode === "cleaned" && cleaned ? diffOf(cleaned) : null),
    [showChanges, mode, cleaned],
  );

  return {
    cleanup,
    cleaned,
    mode,
    showChanges,
    busy,
    note,
    diff,
    picker: { value: triggerPick, label: pickerLabel },
    choose,
    start,
    remove: () => setConfirm("remove"),
    flip,
    setShowChanges: setShow,
    dismiss,
    act,
  };
}

/** The state line under the toolbar (`.cunote`, change 38). */
export function CleanupNoteBar({ note, onAction, pairHref }: { note: CleanupNote; onAction: (a: CleanupAction) => void; pairHref?: string }) {
  const icon = note.tone === "ok" ? "check" : note.tone === "info" ? "note" : "alert";
  return (
    <div className={`cunote ${note.tone}`} role={note.tone === "err" ? "alert" : "status"} aria-live="polite">
      <Icon name={icon} />
      <span>
        {note.lead && <b>{note.lead}</b>}
        {note.lead && note.text ? " " : ""}
        {note.text}
        {note.code && <code className="mono">{note.code}</code>}
        {note.code && "."}
      </span>
      <span className="sp" />
      {note.actions.map((a) => {
        if (a === "dismiss")
          return (
            <button key={a} type="button" className="iconbtn" aria-label="Dismiss" onClick={() => onAction(a)}>
              <Icon name="x" />
            </button>
          );
        if (a === "setUp")
          return (
            <a key={a} className="btn sm" href="#/system?tab=text">Set up a text model</a>
          );
        // Change 46a (A8): the job page's way into the pair — the Original | Cleaned switch is untouched.
        if (a === "openPair")
          return pairHref ? (
            <a key={a} className="btn sm" href={pairHref}>Open side by side</a>
          ) : null;
        return (
          <button
            key={a}
            type="button"
            className={`btn sm${a === "remove" ? " dangerfill" : ""}`}
            onClick={() => onAction(a)}
          >
            {{ viewCleaned: "View cleaned", tryAgain: "Try again", cancel: "Cancel", remove: "Remove", send: "Send and clean up", retryLoad: "Retry" }[a] ?? a}
          </button>
        );
      })}
    </div>
  );
}
