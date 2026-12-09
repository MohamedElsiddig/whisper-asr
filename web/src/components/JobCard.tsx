import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api, ApiError, urls } from "../api/client";
import { loadDetail, removeJob, upsertJob, useStore } from "../api/store";
import type { Job, JobDetail } from "../api/types";
import { audioDeletedNote, jobLanguage, langLabel, fmtAudio, fmtChip, fmtClock, fmtLeft, fmtProgressBytes, fmtSec, plural, relTime } from "../lib/format";
import { healthView } from "../lib/health";
import { fetchPct, linkSite } from "../lib/link";
import { hrefFor, JOB_TABS, navigate, type JobTab } from "../lib/router";
import { jumpQuery } from "../lib/search";
import { cancelUpload, dismissUpload, type UploadState } from "../lib/upload";
import { useNow } from "../lib/useNow";
import { useCleanup } from "./Cleanup";
import { hiddenToggleWord, HiddenLinesToggle, useHiddenLines, type HiddenLinesApi } from "./HiddenLines";
import { ExportBar, PortalMenu, UploadAnother, useProviderMenu, type NewAction } from "./ExportBar";
import { canRerun, rerunLabel, rerunOrder, type RerunLang } from "../lib/rerun";
import { Icon } from "./Icons";
import { AudioPlayerBar, useAudio } from "./Player";
import { activeIndex, jumpIndex, markedOnly, SpeakerChip, TranscriptBody, useTranscriptView, ViewToggle } from "./Transcript";
import { LiveList } from "./Live";
import { useRecorderCtxOptional } from "../lib/RecorderContext";
import { liveBlocksEditing, useLiveState } from "../lib/liveSession";
import { useLineEditor } from "./LineEdit";
import { SpeakersStrip, useSpeakerUi } from "./Speakers";
import { useMeetingNames } from "./MeetingNames";
import { speakersError } from "../lib/speakers";
import { fallbackNote, modelKeyOf, MODELS } from "../lib/models";
import { isTurboAr, TURBO_AR_NAME, TURBO_AR_TIMINGS, turboArErrorText } from "../lib/turboAr";
import { quietChip } from "../lib/quiet";
import { QuietChip } from "./Quiet";
import { CloudJobChips } from "./Cloud";
import { cloudFailure, cloudState, epochSec, fmtClockAt, fmtCost, isCloud, localDefault, providerLabel, providerOf, runLocalLabel } from "../lib/cloud";
import type { WorkerInfo } from "../api/types";

/**
 * P6 (#67d4): a queued cloud job waiting for the provider: its provider and the resume time. The job's own
 * `cloud_wait_until` decides (review W8); an older backend falls back to its worker's rate-limit state.
 */
function rateLimitedOn(job: Job, workers: WorkerInfo[] | null): { provider: string | null; until: number | null } | null {
  if (job.status !== "queued") return null;
  const id = job.worker_id ?? job.worker_requested ?? null;
  const w = id ? workers?.find((x) => x.id === id) : null;
  const wait = epochSec(job.cloud_wait_until);
  if (wait != null && wait > Date.now() / 1000) return { provider: job.cloud_provider ?? providerOf(w) ?? null, until: wait };
  if (job.cloud_wait_until === undefined && w && isCloud(w) && cloudState(w) === "rate_limited") return { provider: providerOf(w), until: w.cloud?.rate_limited_until ?? null };
  return null;
}

function JobHeader({ job, children }: { job: JobDetail; children?: React.ReactNode }) {
  const now = useNow(5000);
  const workers = useStore((s) => s.workers);
  const limited = rateLimitedOn(job, workers);
  // P6 (#67d1): a cloud job names the service and its model ("on Groq · whisper-large-v3-turbo").
  const cloudP = job.cloud_provider ? providerLabel(job.cloud_provider) : null;
  const parts: string[] = [];
  if (job.status === "fetching") {
    // Change 36: where a worker name sits on other jobs, the site; then the length we know from the link.
    const site = linkSite(job);
    if (site) parts.push(site);
    if (job.audio_sec != null) parts.push(fmtClock(job.audio_sec));
  } else {
    if (job.audio_sec != null) parts.push(job.audio_sec < 60 ? `${fmtSec(job.audio_sec)} s` : fmtAudio(job.audio_sec));
    const langText = jobLanguage(job);
    if (langText !== "—") parts.push(langText);
    if (job.status === "done") {
      parts.push(plural(job.segment_count, "segment"));
      parts.push(relTime(job.finished_at ?? job.created_at, now));
    } else if (job.status === "running") parts.push(`started ${relTime(job.started_at ?? job.created_at, now)}`);
    else parts.push(relTime(job.created_at, now));
    if (cloudP) parts.push(`on ${cloudP}${job.cloud_model ? ` · ${job.cloud_model}` : ""}`);
    else if (job.worker_label && job.status !== "queued") parts.push(`on ${job.worker_label}`);
  }
  // P3.7: which local model produced it ("· turbo" / "· large-v3"). A cloud model is named above instead.
  const mk = cloudP ? null : modelKeyOf(job.model);
  if (mk) parts.push(MODELS[mk].short);
  // P3.8 · S2 (change 34c): what the quiet-speech boost did — its own line, so the meta line stays uncrowded.
  const qchip = job.status === "done" ? quietChip(job.quiet) : null;
  // Change 18: the status leads the meta line instead of a separate badge (text + colour, never colour alone).
  // Change 36: `● Fetching` is the same amber as `● Running`, with its own word.
  const status =
    job.status === "done" ? <span className="jst ok">✓ Done</span>
    : job.status === "running" ? <span className="jst run">● Running</span>
    : job.status === "fetching" ? <span className="jst run">● Fetching</span>
    : limited ? <span className="jst wait">Waiting · {providerLabel(limited.provider)} rate limit</span>
    : job.status === "queued" ? <span className="jst wait">Queued · #{job.queue_position ?? "?"}</span>
    : job.status === "failed" ? <span className="jst bad">✗ Failed</span>
    : <span className="jst wait">Cancelled</span>;
  return (
    <div className={`ch jh${qchip || cloudP ? " q2" : ""}`}>
      <span className="fic"><Icon name="note" size={12} /></span>
      <div className="fname">
        {/* P5 #80-10 B: a meeting's title is the heading; the file name stays in the tooltip. */}
        <h2 id={`h-job-${job.id}`} className="fn" title={job.filename}>{job.meeting?.title || job.filename}</h2>
        <small>
          {status} · {parts.join(" · ")}
          {job.status === "done" && job.mic_note === "no_speech" && <span className="nomicm"> · No speech detected on your mic</span>}
        </small>
      </div>
      {(qchip || cloudP) && (
        <div className={`qline${cloudP ? " cl-q" : ""}`}>
          <CloudJobChips job={job} soFar={job.status === "queued" || job.status === "running"} />
          {qchip && <QuietChip chip={qchip} />}
        </div>
      )}
      <div className="right">{children}</div>
    </div>
  );
}

/**
 * P11 (#57b + #57g + owner Q2): one neutral strip between the job header and the tabs — why the model in the meta
 * line is not the one asked for, and that Parakeet skipped the Dictionary. Not a warning: nothing went wrong.
 */
export function ModelNotes({ job }: { job: Job }) {
  const fb = fallbackNote(job);
  const skipped = job.vocab_skipped === "parakeet_no_prompt";
  // #68: Turbo · Arabic dialects takes no prompt (owner, 7 Nov), so a job with names/terms says it skipped them.
  const arSkipped = job.vocab_skipped === "turbo_ar_no_prompt";
  const coSkipped = job.vocab_skipped === "cohere_no_prompt";
  // #93: the backend's note, as-is; skipped when the timings note (by the transcript) or the Parakeet strip says it.
  const note = job.timestamps_approximate || fb ? null : job.model_note;
  if (!fb && !skipped && !arSkipped && !coSkipped && !note) return null;
  return (
    <>
      {fb && (
        <div className="p57-strip" role="note">
          <Icon name="alert" />
          <span>
            <b>{fb.asked}</b> <span className="p57-sep">·</span> {fb.why} <span className="p57-sep">·</span> {fb.ran}
          </span>
        </div>
      )}
      {skipped && (
        <div className="p57-strip" role="note">
          <Icon name="alert" />
          <span><b>Dictionary not used</b> — {MODELS["parakeet-v2"].label} can't take a word list.</span>
        </div>
      )}
      {arSkipped && (
        <div className="p57-strip" role="note">
          <Icon name="alert" />
          <span><b>Dictionary not used</b> — {TURBO_AR_NAME} can't take a word list.</span>
        </div>
      )}
      {coSkipped && (
        <div className="p57-strip" role="note">
          <Icon name="alert" />
          <span><b>Dictionary not used</b> — {MODELS.cohere.label} can't take a word list.</span>
        </div>
      )}
      {note && (
        <div className="p57-strip" role="note">
          <Icon name="note" />
          <span>{note}</span>
        </div>
      )}
    </>
  );
}

/** Seconds under a minute ("1.38 s"), clock format above ("3:12:00.0"). */
function dur(sec: number | null, digits: number) {
  if (sec == null) return "—";
  return sec < 60 ? <>{fmtSec(sec, digits)}<small>s</small></> : fmtAudio(sec);
}

function Stats({ job }: { job: Job }) {
  const dash = job.status !== "done";
  return (
    <div className="stats">
      <div><div className="micro">Audio</div><b>{dur(job.audio_sec, 1)}</b></div>
      <div><div className="micro">Processed</div><b>{dash ? "—" : dur(job.processing_sec, 2)}</b></div>
      <div><div className="micro">Speed</div><b>{!dash && job.speed_x != null ? <>{job.speed_x.toFixed(1)}<small>×</small></> : "—"}</b></div>
      <div><div className="micro">Language</div><b>{job.status === "done" && job.segment_count === 0 ? "No speech" : job.language ? langLabel(job.language) : "—"}</b></div>
      <div><div className="micro">Segments</div><b>{dash && !job.segment_count ? "—" : job.segment_count}</b></div>
    </div>
  );
}

export function QueueList({ exclude }: { exclude?: string }) {
  const jobs = useStore((s) => s.jobs);
  const queued = useMemo(
    () => jobs.filter((j) => j.status === "queued" && j.id !== exclude).sort((a, b) => (a.queue_position ?? 1e9) - (b.queue_position ?? 1e9) || a.created_at.localeCompare(b.created_at)),
    [jobs, exclude],
  );
  if (!queued.length) return null;
  return (
    <div className="queue" aria-label="Queue">
      <div className="qh"><span className="micro">Queued · {queued.length}</span><span className="micro plain">one job at a time on the GPU</span></div>
      {queued.map((j, i) => (
        <div className="qr" key={j.id}>
          <span className="badge wait">{j.queue_position ?? i + 1}</span>
          <div className="n"><a href={hrefFor.job(j.id)} title={j.filename}>{j.filename}</a></div>
          <span className="d">{fmtAudio(j.audio_sec)}</span>
          <button
            type="button"
            className="iconbtn"
            aria-label={`Remove ${j.filename} from queue`}
            onClick={async () => {
              try {
                upsertJob(await api.cancel(j.id));
              } catch {
                /* the job event will correct it */
              }
            }}
          >
            <Icon name="x" />
          </button>
        </div>
      ))}
    </div>
  );
}

function fmtEta(s: number | null): string {
  return s == null || !isFinite(s) ? "" : `~${fmtLeft(s)}`;
}

/** Chunk N of M for long audio (~15-min chunks). Uses chunks_* when sent, else derives from progress. */
export function chunkLabel(job: Pick<Job, "progress" | "chunks_done" | "chunks_total">): string | null {
  const total = job.chunks_total;
  if (!total || total < 2) return null;
  const done = job.chunks_done ?? Math.floor(job.progress * total);
  return `chunk ${Math.min(total, done + 1)} of ${total}`;
}

export function UploadCard({ u }: { u: UploadState }) {
  const now = useNow(1000);
  const pct = u.total ? Math.min(100, Math.round((u.loaded / u.total) * 100)) : 0;
  const elapsed = (performance.now() - u.startedAt) / 1000;
  const rate = elapsed > 0.5 ? u.loaded / elapsed : 0;
  const left = rate > 0 && u.loaded < u.total ? (u.total - u.loaded) / rate : null;
  void now;
  return (
    <section className="card job" aria-label={`Uploading ${u.name}`}>
      <div className="ch jh">
        <span className="fic"><Icon name="up" size={12} /></span>
        <div className="fname">
          <h2 className="fn" title={u.name}>{u.name}</h2>
          <small>{u.error ? "upload failed" : pct >= 100 ? "upload done · waiting for the server…" : "uploading to the server"}</small>
        </div>
        <div className="right">
          {u.error ? (
            <>
              <span className="badge fail">failed</span>
              <button type="button" className="btn sm" onClick={dismissUpload}>Dismiss</button>
            </>
          ) : (
            <>
              <span className="badge run"><span className="dot" />uploading</span>
              <button type="button" className="btn sm" onClick={cancelUpload}>Cancel</button>
            </>
          )}
        </div>
      </div>
      {u.error ? (
        <div className="tbox err" role="alert">{u.error}</div>
      ) : (
        <div className="prog" aria-live="polite" style={{ paddingBottom: 14 }}>
          <div className="line">
            <b>Uploading… {pct}%</b>
            <span className="mono" style={{ fontSize: 11.5 }}>· {fmtProgressBytes(u.loaded, u.total)}{left != null ? ` · ${fmtLeft(left)}` : ""}</span>
          </div>
          <div className="pbar" role="progressbar" aria-label="Upload progress" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
            <i style={{ width: `${pct}%` }} />
          </div>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- P6 Run on This Mac (#67d3/#67d4, review W2/W3)
/** Per job: in flight + the last error, outside React so a double click, or the card remounting, sees the same. */
const runLocalState = new Map<string, { busy: boolean; err: string | null }>();
const runLocalSubs = new Set<() => void>();
const RL_IDLE = { busy: false, err: null };
function setRunLocal(id: string, v: { busy: boolean; err: string | null }) {
  runLocalState.set(id, v);
  runLocalSubs.forEach((f) => f());
}
function useRunLocal(id: string): { busy: boolean; err: string | null } {
  return useSyncExternalStore(
    (f) => {
      runLocalSubs.add(f);
      return () => runLocalSubs.delete(f);
    },
    () => runLocalState.get(id) ?? RL_IDLE,
  );
}
export function resetRunLocalForTests() {
  runLocalState.clear();
}
const msgOf = (e: unknown) => (e instanceof Error ? e.message : String(e));

/**
 * A new job on the local default, never automatic (plan 4A). The replacement is started FIRST; the old job is
 * cancelled only after that, best effort, so a failed retry never leaves it silently cancelled. The server only
 * retries an ended job, so a queued one (waiting on a rate limit) that is refused with 409 is cancelled and retried
 * once; if that second try fails too, the error says the job is cancelled now and the ended card offers this again.
 */
export async function runLocal(job: Job, local: WorkerInfo): Promise<void> {
  if (runLocalState.get(job.id)?.busy) return; // a double click
  setRunLocal(job.id, { busy: true, err: null });
  let cancelled = false;
  try {
    let n: Job;
    try {
      n = await api.retry(job.id, undefined, local.id);
    } catch (e) {
      if (!(job.status === "queued" && e instanceof ApiError && e.status === 409)) throw e;
      upsertJob(await api.cancel(job.id));
      cancelled = true;
      n = await api.retry(job.id, undefined, local.id);
    }
    if (job.status === "queued" && !cancelled) {
      try {
        upsertJob(await api.cancel(job.id));
      } catch {
        /* best effort: the new job is already running locally */
      }
    }
    upsertJob(n);
    setRunLocal(job.id, RL_IDLE);
    navigate(hrefFor.job(n.id));
  } catch (e) {
    setRunLocal(job.id, {
      busy: false,
      err: `Couldn't start it on ${local.name}: ${msgOf(e)}${cancelled ? " This job is cancelled now; try again from here." : ""}`,
    });
  }
}

function CancelButton({ job }: { job: Job }) {
  const [busy, setBusy] = useState(false);
  // Review W3: no Cancel while Run on This Mac is starting the replacement (it cancels the old job itself).
  const moving = useRunLocal(job.id).busy;
  return (
    <button
      type="button"
      className="btn sm"
      disabled={busy || moving}
      onClick={async () => {
        setBusy(true);
        try {
          upsertJob(await api.cancel(job.id));
        } finally {
          setBusy(false);
        }
      }}
    >
      Cancel
    </button>
  );
}

/** Change 36: a cancelled download is worth deleting, not retrying (the link can be added again). */
function DeleteJobButton({ job }: { job: Job }) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="btn sm"
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          await api.remove(job.id);
          removeJob(job.id);
          navigate(hrefFor.history);
        } finally {
          setBusy(false);
        }
      }}
    >
      Delete
    </button>
  );
}

function RetryButton({ job }: { job: Job }) {
  const [err, setErr] = useState<string | null>(null);
  // Change 36: a link job has no audio yet, but Retry can fetch the link again (approved answer 6).
  const relink = job.source === "link" && !!job.source_url;
  if (!job.audio_available && !relink) return <span className="note">audio deleted · can't retry</span>;
  return (
    <>
      {err && <span className="note" role="alert" style={{ color: "var(--red)" }}>{err}</span>}
      <button
        type="button"
        className="btn sm"
        title={relink && !job.audio_available ? "download the link again" : undefined}
        onClick={async () => {
          try {
            const n = await api.retry(job.id);
            upsertJob(n);
            navigate(hrefFor.job(n.id));
          } catch (e) {
            setErr(e instanceof Error ? e.message : String(e));
          }
        }}
      >
        <Icon name="restart" />Retry
      </button>
    </>
  );
}

/**
 * P6 (#67d3/#67d4, plan 4A): run this recording on the local default worker instead — a new job, never automatic.
 * A queued job (waiting on a rate limit) is cancelled first: the server only retries an ended job.
 */
function RunLocalButton({ job }: { job: Job }) {
  const local = localDefault(useStore((s) => s.workers));
  const run = useRunLocal(job.id);
  if (!local || (!job.audio_available && !(job.source === "link" && job.source_url))) return null;
  const label = runLocalLabel(local);
  return (
    <>
      {/* The error lives in the run-local store, so it survives the card switching (queued → cancelled). */}
      {run.err && <span className="note" role="alert" style={{ color: "var(--red)" }}>{run.err}</span>}
      <button
        type="button"
        className="btn sm"
        disabled={run.busy}
        aria-busy={run.busy || undefined}
        title={`A new job on ${local.name}; nothing more is sent to the cloud`}
        onClick={() => void runLocal(job, local)}
      >
        {run.busy ? <span className="spin" aria-hidden="true" /> : <Icon name="srv" />}
        {label}
      </button>
    </>
  );
}

/**
 * BUG-10 (owner Q3 A, mockup waived): "Re-run as Arabic / English" on a finished job — a new job from the same
 * audio with the language fixed, shown like Retry shows its new job. The language that differs from the job's
 * own comes first; the other is one step away in the ▾ menu. On a phone it is its own full-width 44 px row.
 */
export function RerunButton({ job }: { job: Job }) {
  const defaultLang = useStore((s) => s.settings?.default_language ?? null);
  const engine = useStore((s) => !!s.settings?.speakers_engine);
  const m = useProviderMenu();
  const [busy, setBusy] = useState<RerunLang | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // Phone pass (2 Nov): a recording with no speech has no language to correct, so no re-run button.
  if (!canRerun(job) || job.segment_count === 0) return null;
  // #68: a re-run keeps the model, and Turbo · Arabic dialects reads Arabic only — Arabic first, English greyed.
  const arOnly = isTurboAr(job.model);
  const [first, second] = arOnly ? (["ar", "en"] as const) : rerunOrder(job, defaultLang);
  // #78-5 answer 6: a recording without speakers (under 1 minute, or never asked) finds them from this menu.
  const sst = job.speakers?.status;
  // Skipped for `no_engine` (uploaded before the engine existed): runnable once the server has one.
  const canFind = !!job.speakers && (sst === "none" || (sst === "skipped" && (job.speakers.error !== "no_engine" || engine))) && job.audio_available;
  const findSpeakers = async () => {
    m.setOpen(false);
    setErr(null);
    try {
      upsertJob(await api.speakers.run(job.id));
      navigate(hrefFor.jobTab(job.id, "speakers"));
    } catch (e) {
      setErr(speakersError(e));
    }
  };
  const run = async (l: RerunLang) => {
    m.setOpen(false);
    setBusy(l);
    setErr(null);
    try {
      const n = await api.retry(job.id, l);
      upsertJob(n);
      navigate(hrefFor.job(n.id));
    } catch (e) {
      setErr(`Couldn't start the re-run. ${turboArErrorText(e, job.model)}`);
    } finally {
      setBusy(null);
    }
  };
  return (
    <span className="rerun">
      {err && <span className="note rrerr" role="alert">{err}</span>}
      {/* Phone pass (2 Nov): the same soft split as `Upload another` beside it — one split style per header. */}
      <span className="split soft" ref={m.wrap}>
        <button
          type="button"
          className="btn sm"
          disabled={busy != null}
          title="Transcribe this recording again in that language — a new job; this one is kept"
          onClick={() => void run(first)}
        >
          {busy ? <span className="spin" aria-hidden="true" /> : <Icon name="restart" />}
          <span className="rl">{busy ? "Starting…" : rerunLabel(first)}</span>
        </button>
        <button
          ref={m.toggle}
          type="button"
          className="btn sm"
          aria-label="More re-run languages"
          aria-haspopup="menu"
          aria-expanded={m.open}
          disabled={busy != null}
          onClick={() => m.setOpen((o) => !o)}
        >
          <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6" /></svg>
        </button>
        {m.open && (
          <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)}>
            <div className="menu pmenu rrmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label="Re-run in another language">
              <button
                type="button"
                role="menuitem"
                disabled={arOnly && second === "en"}
                title={arOnly && second === "en" ? `${TURBO_AR_NAME} reads Arabic only — compare with another model instead` : undefined}
                onClick={() => void run(second)}
              >
                <Icon name="restart" />{rerunLabel(second)}<span className="sub">{arOnly && second === "en" ? "Arabic-only model" : "new job"}</span>
              </button>
              {canFind && (
                <button type="button" role="menuitem" onClick={() => void findSpeakers()}>
                  <Icon name="people" />Find speakers<span className="sub">who said what</span>
                </button>
              )}
            </div>
          </PortalMenu>
        )}
      </span>
    </span>
  );
}

function RunningCard({ job }: { job: JobDetail }) {
  const [view, setView] = useTranscriptView();
  const chunk = chunkLabel(job);
  const pct = Math.round(Math.min(1, Math.max(0, job.progress)) * 100);
  const pos = job.audio_sec != null ? job.progress * job.audio_sec : null;
  const segs = job.segments ?? [];
  const last = segs[segs.length - 1];
  // P3.5: a recording made with Live shows its live draft (dimmed) while the full-quality pass runs.
  const draft = useRecorderCtxOptional()?.draftFor(job.id) ?? null;
  return (
    <section className="card job" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job}>
        {!draft && <ViewToggle view={view} onChange={setView} />}
        <CancelButton job={job} />
      </JobHeader>
      <div className="prog" aria-live="polite">
        <div className="line">
          <b>{draft ? `Finalizing full-quality transcript… ${pct}%` : `transcribing… ${pct}%`}</b>
          {draft && draft.marks.length > 0 && <span className="chunk">· marks are kept</span>}
          {chunk && <span className="chunk">· {chunk}</span>}
          {pos != null && job.audio_sec != null && (
            <span className="mono" style={{ fontSize: 11.5 }}>
              · {fmtClock(pos)} of {fmtClock(job.audio_sec)}{job.eta_sec != null ? ` · ${fmtEta(job.eta_sec)}` : ""}
            </span>
          )}
        </div>
        <div className="pbar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Transcription progress (estimated)">
          <i style={{ width: `${pct}%` }} />
        </div>
      </div>
      {draft ? (
        <div className="ldraft">
          <div className="micro">Live draft · will be replaced</div>
          <LiveList lines={draft.lines} marks={draft.marks} two={job.channels === 2} language={job.language ?? null} dim editable={false} />
        </div>
      ) : (
        segs.length > 0 && (
          <div style={{ marginTop: 6 }}>
            <TranscriptBody view={view} segments={segs} active={-1} language={job.language ?? job.language_req} partial={last ? last.end : null} canSeek={false} live />
          </div>
        )
      )}
      <QueueList exclude={job.id} />
    </section>
  );
}

function QueuedCard({ job }: { job: JobDetail }) {
  const ahead = (job.queue_position ?? 1) - 1;
  const draft = useRecorderCtxOptional()?.draftFor(job.id) ?? null;
  // While the worker can't take jobs, say so instead of "starts after the current job" (QA 2026-10-21).
  const health = useStore((s) => s.health);
  const blocked = health?.error ? healthView(health, null) : null;
  const workers = useStore((s) => s.workers);
  const limited = rateLimitedOn(job, workers);
  const until = limited?.until ?? null;
  const P = limited ? providerLabel(limited.provider) : "";
  const done = job.chunks_done ?? 0;
  return (
    <section className="card job" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job}>
        {limited && <RunLocalButton job={job} />}
        <CancelButton job={job} />
      </JobHeader>
      <div className="tbox">
        {limited ? (
          // #67d4: a long rate limit requeues the job; finished parts are kept and not sent (or billed) again.
          <span className="cl-qtbox">
            <b>{P}'s rate limit is reached — this job resumes {until ? `about ${fmtClockAt(until)}` : "by itself"}.</b>
            <span>
              {done > 0 && job.chunks_total ? `${done} of ${job.chunks_total} parts are done and kept. ` : ""}
              {runLocalLabel(localDefault(workers))} to finish it now on your own machine.
            </span>
          </span>
        ) : blocked ? (
          <>{blocked.label}{blocked.hint ? ` (${blocked.hint})` : ""} · this job waits in the queue and starts when the worker is back{ahead > 0 ? ` · ${plural(ahead, "job")} ahead` : ""}.</>
        ) : (
          <>Waiting for the GPU{ahead > 0 ? ` · ${plural(ahead, "job")} ahead` : " · starts after the current job"}.</>
        )}
      </div>
      {draft && (
        <div className="ldraft">
          <div className="micro">Live draft · will be replaced{draft.marks.length ? " · marks are kept" : ""}</div>
          <LiveList lines={draft.lines} marks={draft.marks} two={job.channels === 2} language={job.language ?? null} dim editable={false} />
        </div>
      )}
      <QueueList exclude={job.id} />
    </section>
  );
}

/**
 * Change 36: the text (and aria value) moves in 5 % steps so a screen reader is not spammed; the bar keeps
 * the upload card's transition, so 5 % steps still look continuous.
 */
function useFetchPercent(pct: number, key: string): number {
  const [shown, setShown] = useState(pct);
  const last = useRef({ pct, key });
  useEffect(() => {
    if (last.current.key !== key) {
      last.current = { pct, key };
      setShown(pct);
      return;
    }
    if (pct >= 100 || Math.abs(pct - last.current.pct) >= 5) {
      last.current = { pct, key };
      setShown(pct);
    }
  }, [pct, key]);
  return shown;
}

/** The backend sends bytes, not an ETA: estimate it from the rate the bytes have actually arrived at. */
function useFetchEta(job: Pick<Job, "fetch_bytes" | "fetch_total">, key: string): number | null {
  const done = job.fetch_bytes ?? null;
  const total = job.fetch_total ?? null;
  const sample = useRef<{ t: number; done: number } | null>(null);
  const [eta, setEta] = useState<number | null>(null);
  useEffect(() => {
    sample.current = null;
    setEta(null);
  }, [key]);
  useEffect(() => {
    if (done == null || !total || done >= total) {
      setEta(null);
      return;
    }
    const now = performance.now();
    const s = sample.current;
    if (!s) {
      sample.current = { t: now, done };
      return;
    }
    const dt = (now - s.t) / 1000;
    if (dt < 1.5 || done <= s.done) return;
    sample.current = { t: now, done };
    setEta((total - done) / ((done - s.done) / dt));
  }, [done, total]);
  return eta;
}

/** Change 36: a link job downloading its audio, before it joins the queue. */
function FetchingCard({ job }: { job: JobDetail }) {
  const shown = useFetchPercent(fetchPct(job), job.id);
  const eta = useFetchEta(job, job.id);
  const bytes = job.fetch_bytes != null && job.fetch_total ? fmtProgressBytes(job.fetch_bytes, job.fetch_total) : "";
  return (
    <section className="card job" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job}>
        <CancelButton job={job} />
      </JobHeader>
      <div className="prog li-prog" aria-live="polite">
        <div className="line">
          <b>Downloading… {shown}%</b>
          {bytes && (
            <span className="mono" style={{ fontSize: 11.5 }}>
              · {bytes}{eta != null ? ` · ${fmtEta(eta)}` : ""}
            </span>
          )}
        </div>
        <div className="pbar" role="progressbar" aria-label="Download progress" aria-valuenow={shown} aria-valuemin={0} aria-valuemax={100}>
          <i style={{ width: `${shown}%` }} />
        </div>
        <p className="sub">Then it joins the queue like any other recording.</p>
      </div>
    </section>
  );
}

function EndedCard({ job, onNew }: { job: JobDetail; onNew: (a: NewAction) => void }) {
  const failed = job.status === "failed";
  // P6 (#67d3): a cloud failure leads with one sentence; nothing switches by itself (plan 4A).
  const cf = failed && job.cloud_provider ? cloudFailure(job) : null;
  // Review W2: a cancelled cloud job (e.g. a rate-limited one) can be run locally too.
  const cloudEnded = !!job.cloud_provider && (failed || job.status === "cancelled");
  // Change 36: a link whose download never finished has its own copy — nothing was saved.
  const linkNoAudio = job.source === "link" && !job.audio_sec;
  const workers = useStore((s) => s.workers);
  return (
    <section className="card job" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job} />
      <div className={`tbox${failed ? " err" : ""}`} role={failed ? "alert" : undefined}>
        {cf ? (
          <span className="cl-jerr">
            <b>{cf.sentence}</b>
            <span className="cl-m">{job.cost_usd_est ? `Audio sent before it stopped may be billed (≈ ${fmtCost(job.cost_usd_est)}). ` : "Nothing was transcribed and nothing was billed. "}{runLocalLabel(localDefault(workers))} uses your own machine instead.</span>
          </span>
        ) : failed ? (
          <>{linkNoAudio ? "Download failed" : "Transcription failed"}: {job.error ?? "unknown error"}</>
        ) : linkNoAudio ? (
          "The download was cancelled. Nothing was saved, and no transcript was made."
        ) : (
          "This job was cancelled before it finished."
        )}
      </div>
      <Stats job={job} />
      <div className="acts">
        {linkNoAudio && !failed ? <DeleteJobButton job={job} /> : <RetryButton job={job} />}
        {cloudEnded && <RunLocalButton job={job} />}
        {cf?.workersLink && <a className="cl-lnk" href={hrefFor.systemTab("workers")}>Open Workers</a>}
        <button type="button" className="btn sm primary push" onClick={() => onNew("file")}><Icon name="up" />Upload another</button>
      </div>
    </section>
  );
}

/**
 * Change 27b: a job whose mic had no real speech says so, with "Hidden lines: N (show)". It shares the card's
 * one useHiddenLines (HiddenLines.tsx) with the toolbar control: one fetch, one on/off state.
 */
function NoMicNotice({ job, h }: { job: Job; h: HiddenLinesApi }) {
  const n = job.hidden_count?.you ?? null;
  return (
    <>
      <SpeakerChip who="you" />{" "}
      <b>No speech detected on your mic</b>{" "}
      {n != null && <span className="hl">· Hidden lines: {n}</span>}{" "}
      {(n == null || n > 0) && (
        <button type="button" className="lnk" aria-expanded={h.show} disabled={h.state === "loading"} onClick={() => void h.toggle()}>
          {hiddenToggleWord(h, n)}
        </button>
      )}
    </>
  );
}

/**
 * P4 S5 (78-9): a call whose echo lines were hidden says so once, at the top of the list, with Show them / Hide them
 * (the card's one useHiddenLines, so it toggles every hidden line, like the toolbar). With "Hide call echo" off and
 * echo found (and so left in), it says where to turn it on.
 */
function EchoNotice({ n, h }: { n: number; h: HiddenLinesApi }) {
  if (n === 0)
    return (
      <>
        <Icon name="alert" />
        <span>
          <b>Call echo isn't hidden</b> — “Hide call echo” is off in System → Storage &amp; access → Transcription defaults. Lines your mic picked up from the speakers stay in the transcript.
        </span>
      </>
    );
  return (
    <>
      <Icon name="alert" />
      <span>
        <b>{plural(n, "line")} hidden as call echo</b> — your mic picked up the call from your speakers. Headphones avoid it.
      </span>{" "}
      <button type="button" className="lnk" aria-expanded={h.show} disabled={h.state === "loading"} onClick={() => void h.toggle()}>
        {h.state === "idle" ? (h.show ? "Hide them" : "Show them") : hiddenToggleWord(h, n)}
      </button>
    </>
  );
}

function DoneCard({
  job,
  onNew,
  at,
  tabs,
  tab = "transcript",
  panels,
  bar,
}: {
  job: JobDetail;
  onNew: (a: NewAction) => void;
  at: number | null;
  /** Change 52c: the transcript hub's tab strip; present only on the hub, not on a standalone card. */
  tabs?: React.ReactNode;
  tab?: JobTab;
  panels?: Partial<Record<JobTab, React.ReactNode>>;
  /** P9 79-2 A: the note bar, on top of the hub card when the recording has a note. */
  bar?: React.ReactNode;
}) {
  const [view, setView] = useTranscriptView();
  const retention = useStore((s) => s.settings?.audio_retention_days);
  const audioRef = useRef<HTMLAudioElement>(null);
  const hidden = useHiddenLines(job);
  const nomic = job.mic_note === "no_speech";
  const echoOn = useStore((s) => s.settings?.echo_filter) !== false;
  const echoN = job.echo_count ?? 0;
  // Hidden lines (every transcript): shown, they are mixed back in by time — the original view only.
  const segs = hidden.merged || job.segments || [];
  // Change 38: the clean-up switch picks the copy on screen; the original stays untouched beside it.
  const cl = useCleanup(job);
  const shown = cl.mode === "cleaned" && cl.cleaned ? cl.cleaned : segs;
  const dur = job.audio_sec ?? (shown.length ? shown[shown.length - 1].end : 0);
  const a = useAudio(audioRef, dur);
  // Change 39: editing the original in place. One editor for the whole card; a saved edit is also
  // applied on top of the server's segments until the refreshed detail arrives.
  const edit = useLineEditor({ jobId: job.id, onSaved: () => void loadDetail(job.id) });
  const spk = useSpeakerUi(job);
  const names = useMeetingNames(job);
  const { reset: resetEdit, clearEdits } = edit;
  useEffect(() => {
    resetEdit();
  }, [job.id, resetEdit]);
  // The overlay is keyed by idx: a reload (save, re-run, speaker split) may renumber, so the server's text wins.
  useEffect(() => {
    clearEdits();
  }, [job.segments, clearEdits]);
  // A Live session owns the transcript while it records: its draft is not the stored text, so saving is
  // paused — but an open draft is kept (disabled) rather than thrown away.
  const rec = useRecorderCtxOptional();
  const liveState = useLiveState(rec?.live ?? null);
  const liveOn = !!rec?.live && liveBlocksEditing(liveState.status);
  const originalMode = cl.mode === "original";
  const editable = originalMode && !liveOn;
  useEffect(() => {
    // Leaving the original shows another text; the draft does not belong to it. Live only pauses (above).
    if (!originalMode) edit.cancel();
  }, [originalMode, edit.cancel]);
  // Change 35d: the job was opened from a search hit (`#/job/{id}?t=812.4`). Dismissing the note clears
  // `?t=` with replaceState, so a reload does not flash again and a copied URL still points at the job.
  const [dismissed, setDismissed] = useState<string | null>(null);
  const jumpKey = at != null ? `${job.id}:${at}` : null;
  const jumpAt = at != null && dismissed !== jumpKey ? at : null;
  const jumpQ = jumpAt != null ? jumpQuery(jumpAt) : null;
  const jump = jumpAt != null ? jumpIndex(shown, jumpAt) : -1;
  useEffect(() => {
    if (jumpAt == null) return;
    setView("timestamps"); // a full-text block cannot be scrolled to a segment
    a.seek(jumpAt, false); // seeks and stays paused: autoplay would start a meeting in the room
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jumpAt, job.id]);
  const dismissJump = () => {
    setDismissed(jumpKey);
    history.replaceState(null, "", hrefFor.job(job.id));
  };
  // P3.5 marks: flag rows, jump list and "Show only marked moments"
  const marks = job.marks ?? [];
  const [marksOnly, setMarksOnly] = useState(false);
  const [jumping, setJumping] = useState(false);
  useEffect(() => {
    if (!jumping) return;
    const t = setTimeout(() => setJumping(false), 300);
    return () => clearTimeout(t);
  }, [jumping]);
  const jumpTo = (t: number) => {
    a.seek(t, false);
    setJumping(true); // scroll the list to the moment once
  };
  const active = job.audio_available ? activeIndex(shown, a.time) : -1;
  // Change 39: the saved edits applied on top of the server's segments (the cleaned view is never
  // overlaid — it is read-only). ExportBar gets these, so Copy already has a saved line.
  const editedSegs = useMemo(() => {
    if (!editable || !Object.keys(edit.edits).length) return shown;
    return shown.map((s) => (s.idx in edit.edits ? { ...s, text: edit.edits[s.idx] } : s));
  }, [shown, editable, edit.edits]);
  // Copy takes the transcript as kept: hidden lines on screen are a view, never part of the copy
  // (downloads are built by the server, which leaves them out too).
  const copySegs = useMemo(() => (hidden.merged ? editedSegs.filter((s) => !s.filtered) : editedSegs), [editedSegs, hidden.merged]);
  // The paragraph filter ("Show only marked moments") is a view, not a copy: keep it out of ExportBar.
  const viewSegs = useMemo(() => (marksOnly && marks.length ? markedOnly(editedSegs, marks) : editedSegs), [editedSegs, marks, marksOnly]);
  /** Change 39 (answer A): a Full-text pencil switches to Timestamps and opens that line's editor there. */
  const openSentence = (idx: number) => {
    setView("timestamps");
    // Look the line up by its stored idx: filtered lines leave gaps, so the array position is not the idx.
    const line = editedSegs.find((s) => s.idx === idx);
    edit.open(idx, line?.text ?? "");
  };
  // Reset the player when switching jobs.
  useEffect(() => {
    audioRef.current?.pause();
  }, [job.id]);
  /** Everything the Transcript tab owns: the jump note, the toolbar, the player, the text and the stats. */
  const transcript = (
    <>
      {jumpAt != null && (
        <div className="jumpnote">
          <Icon name="search" />
          <span>
            Opened at <b>{fmtChip(jumpAt)}</b>
            {jumpQ && <> · “<b>{jumpQ}</b>”</>}
          </span>
          <button type="button" className="iconbtn" aria-label="Dismiss" onClick={dismissJump}>
            <Icon name="x" />
          </button>
        </div>
      )}
      {/* Change 15/18: sticky grouped toolbar (View · Text · Transcript · Documents) + documents, then player, transcript, stats */}
      <ExportBar job={job} view={segs.length > 0 ? view : null} onView={setView} marksOnly={marksOnly} onMarksOnly={setMarksOnly} onMark={jumpTo} cleanup={cl} segments={copySegs} hidden={<HiddenLinesToggle h={hidden} cleaned={cl.mode === "cleaned"} />} />
      {names.strip}
      <SpeakersStrip job={job} ui={spk} />
      {spk.ui}
      {job.audio_available ? (
        <>
          <audio ref={audioRef} src={urls.audio(job.id)} preload="metadata" />
          <AudioPlayerBar audioRef={audioRef} time={a.time} playing={a.playing} duration={a.duration} segments={segs} seek={a.seek} />
        </>
      ) : (
        <div className="noaudio">
          <Icon name="note" />
          {audioDeletedNote(retention)} · the transcript is kept
        </div>
      )}
      {(job.note?.part ?? 0) > 1 && <PartSpeakers job={job} />}
      {shown.length ? (
        <>
          {/* #68: this model returns ~30 s blocks; the app spreads each block's time over its sentences */}
          {job.timestamps_approximate && (
            <p className="ednote p68-tnote">
              <Icon name="note" />
              {TURBO_AR_TIMINGS}
            </p>
          )}
          {cl.mode === "cleaned" && (
            <p className="ednote">
              <Icon name="note" />
              Editing applies to the original. Cleaned lines follow it.
            </p>
          )}
          <TranscriptBody
            notice={
              nomic ? <NoMicNotice job={job} h={hidden} />
              : echoN > 0 || (!echoOn && (job.echo_found ?? 0) > 0) ? <EchoNotice n={echoN} h={hidden} />
              : undefined
            }
            view={view}
            segments={viewSegs}
            diff={cl.showChanges ? cl.diff : null}
            active={marksOnly && marks.length ? -1 : active}
            onSeek={(t) => a.seek(t)}
            language={job.language}
            canSeek={job.audio_available}
            follow={(a.playing || jumping) && edit.idx == null}
            marks={marks}
            onMark={jumpTo}
            jump={jump >= 0 ? jump : null}
            editable={editable}
            editPaused={originalMode && liveOn}
            editor={edit}
            onEditSentence={openSentence}
            chat={{ byKey: spk.byKey, onName: spk.openName, onLine: originalMode ? spk.openLine : undefined, onSuggest: spk.suggest, hints: names.hints }}
          />
        </>
      ) : (
        <div className="tbox segs-empty">{job.segment_count ? "Loading transcript…" : nomic ? <span className="nomic"><NoMicNotice job={job} h={hidden} /></span> : "No speech was detected in this recording."}</div>
      )}
      <Stats job={job} />
    </>
  );
  // Change 52c: on the hub the strip sits under the job header and every tab owns a **persistent** panel
  // element, so each tab's `aria-controls` resolves whether or not it is the open one; only the selected
  // panel holds content (the same lazily-mounted panels as before). A standalone card has no strip and
  // keeps the direct children exactly as shipped.
  if (tabs)
    return (
      <section className="card job done hub" aria-labelledby={`h-job-${job.id}`}>
        {bar}
        <JobHeader job={job}>
          <RerunButton job={job} />
          <UploadAnother onNew={onNew} />
        </JobHeader>
        <ModelNotes job={job} />
        {tabs}
        {JOB_TABS.map((id) => (
          <div key={id} className="jpanel" role="tabpanel" id={`jpanel-${id}`} aria-labelledby={`jtab-${id}`} tabIndex={0} hidden={id !== tab}>
            {id === tab ? (id === "transcript" ? transcript : panels?.[id] ?? null) : null}
          </div>
        ))}
      </section>
    );
  return (
    <section className="card job done" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job}>
        <RerunButton job={job} />
        <UploadAnother onNew={onNew} />
      </JobHeader>
      <ModelNotes job={job} />
      {transcript}
    </section>
  );
}

/** #82-7: speakers are found per part (P4); on part 2+ one line says who was named from a remembered voice and who is new. */
function PartSpeakers({ job }: { job: JobDetail }) {
  const list = job.speakers_list ?? [];
  if (!list.length) return null;
  const named = list.filter((s) => s.person && s.match === "auto" && !s.person.is_me).map((s) => s.person!.name);
  const fresh = list.filter((s) => !s.person && !s.label && s.lane !== "you").map((s) => s.name);
  const names = (xs: string[]) => xs.map((x, i) => <span key={x}>{i ? (i === xs.length - 1 ? " and " : ", ") : ""}<b>{x}</b></span>);
  return (
    <div className="spstrip" role="note">
      <Icon name="people" />
      <span>
        Speakers are found in each part on its own.
        {named.length > 0 && <> {names(named)} {named.length === 1 ? "was" : "were"} named from a remembered voice{fresh.length ? ";" : "."}</>}
        {fresh.length > 0 && <> {names(fresh)} {fresh.length === 1 ? "is" : "are"} new in this part — name {fresh.length === 1 ? "it" : "them"} here.</>}
      </span>
    </div>
  );
}

export function JobCard({
  job,
  onNew,
  at = null,
  tabs,
  tab = "transcript",
  panels,
  bar,
}: {
  job: JobDetail;
  onNew: (a: NewAction) => void;
  at?: number | null;
  /** Change 52c: the transcript hub's tab strip, rendered under the job header. */
  tabs?: React.ReactNode;
  /** The open tab; every tab still gets its own panel element (hidden unless open). */
  tab?: JobTab;
  panels?: Partial<Record<JobTab, React.ReactNode>>;
  bar?: React.ReactNode;
}) {
  switch (job.status) {
    case "fetching":
      return <FetchingCard job={job} />;
    case "running":
      return <RunningCard job={job} />;
    case "queued":
      return <QueuedCard job={job} />;
    case "done":
      return <DoneCard job={job} onNew={onNew} at={at} tabs={tabs} tab={tab} panels={panels} bar={bar} />;
    default:
      return <EndedCard job={job} onNew={onNew} />;
  }
}
