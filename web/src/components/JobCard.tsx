import { useEffect, useMemo, useRef, useState } from "react";
import { api, urls } from "../api/client";
import { loadDetail, removeJob, upsertJob, useStore } from "../api/store";
import type { Job, JobDetail, Segment } from "../api/types";
import { audioDeletedNote, jobLanguage, langLabel, fmtAudio, fmtChip, fmtClock, fmtLeft, fmtProgressBytes, fmtSec, plural, relTime } from "../lib/format";
import { healthView } from "../lib/health";
import { fetchPct, linkSite } from "../lib/link";
import { hrefFor, JOB_TABS, navigate, type JobTab } from "../lib/router";
import { jumpQuery } from "../lib/search";
import { cancelUpload, dismissUpload, type UploadState } from "../lib/upload";
import { useNow } from "../lib/useNow";
import { useCleanup } from "./Cleanup";
import { ExportBar, PortalMenu, UploadAnother, useProviderMenu, type NewAction } from "./ExportBar";
import { canRerun, rerunLabel, rerunOrder, type RerunLang } from "../lib/rerun";
import { Icon } from "./Icons";
import { AudioPlayerBar, useAudio } from "./Player";
import { activeIndex, jumpIndex, markedOnly, SpeakerChip, TranscriptBody, useTranscriptView, ViewToggle } from "./Transcript";
import { LiveList } from "./Live";
import { useRecorderCtxOptional } from "../lib/RecorderContext";
import { liveBlocksEditing, useLiveState } from "../lib/liveSession";
import { useLineEditor } from "./LineEdit";
import { fallbackNote, modelKeyOf, MODELS } from "../lib/models";
import { quietChip } from "../lib/quiet";
import { QuietChip } from "./Quiet";

function JobHeader({ job, children }: { job: JobDetail; children?: React.ReactNode }) {
  const now = useNow(5000);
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
    if (job.worker_label && job.status !== "queued") parts.push(`on ${job.worker_label}`);
  }
  // P3.7: which local model produced it ("· turbo" / "· large-v3").
  const mk = modelKeyOf(job.model);
  if (mk) parts.push(MODELS[mk].short);
  // P3.8 · S2 (change 34c): what the quiet-speech boost did — its own line, so the meta line stays uncrowded.
  const qchip = job.status === "done" ? quietChip(job.quiet) : null;
  // Change 18: the status leads the meta line instead of a separate badge (text + colour, never colour alone).
  // Change 36: `● Fetching` is the same amber as `● Running`, with its own word.
  const status =
    job.status === "done" ? <span className="jst ok">✓ Done</span>
    : job.status === "running" ? <span className="jst run">● Running</span>
    : job.status === "fetching" ? <span className="jst run">● Fetching</span>
    : job.status === "queued" ? <span className="jst wait">Queued · #{job.queue_position ?? "?"}</span>
    : job.status === "failed" ? <span className="jst bad">✗ Failed</span>
    : <span className="jst wait">Cancelled</span>;
  return (
    <div className={`ch jh${qchip ? " q2" : ""}`}>
      <span className="fic"><Icon name="note" size={12} /></span>
      <div className="fname">
        <h2 id={`h-job-${job.id}`} className="fn" title={job.filename}>{job.filename}</h2>
        <small>
          {status} · {parts.join(" · ")}
          {job.status === "done" && job.mic_note === "no_speech" && <span className="nomicm"> · No speech detected on your mic</span>}
        </small>
      </div>
      {qchip && <div className="qline"><QuietChip chip={qchip} /></div>}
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
  if (!fb && !skipped) return null;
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

function CancelButton({ job }: { job: Job }) {
  const [busy, setBusy] = useState(false);
  return (
    <button
      type="button"
      className="btn sm"
      disabled={busy}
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
 * BUG-10 (owner Q3 A, mockup waived): "Re-run as Arabic / English" on a finished job — a new job from the same
 * audio with the language fixed, shown like Retry shows its new job. The language that differs from the job's
 * own comes first; the other is one step away in the ▾ menu. On a phone it is its own full-width 44 px row.
 */
export function RerunButton({ job }: { job: Job }) {
  const defaultLang = useStore((s) => s.settings?.default_language ?? null);
  const m = useProviderMenu();
  const [busy, setBusy] = useState<RerunLang | null>(null);
  const [err, setErr] = useState<string | null>(null);
  // Phone pass (2 Nov): a recording with no speech has no language to correct, so no re-run button.
  if (!canRerun(job) || job.segment_count === 0) return null;
  const [first, second] = rerunOrder(job, defaultLang);
  const run = async (l: RerunLang) => {
    m.setOpen(false);
    setBusy(l);
    setErr(null);
    try {
      const n = await api.retry(job.id, l);
      upsertJob(n);
      navigate(hrefFor.job(n.id));
    } catch (e) {
      setErr(`Couldn't start the re-run. ${e instanceof Error ? e.message : String(e)}`);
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
              <button type="button" role="menuitem" onClick={() => void run(second)}>
                <Icon name="restart" />{rerunLabel(second)}<span className="sub">new job</span>
              </button>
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
  return (
    <section className="card job" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job}>
        <CancelButton job={job} />
      </JobHeader>
      <div className="tbox">
        {blocked ? (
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
  // Change 36: a link whose download never finished has its own copy — nothing was saved.
  const linkNoAudio = job.source === "link" && !job.audio_sec;
  return (
    <section className="card job" aria-labelledby={`h-job-${job.id}`}>
      <JobHeader job={job} />
      <div className={`tbox${failed ? " err" : ""}`} role={failed ? "alert" : undefined}>
        {failed ? (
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
        <button type="button" className="btn sm primary push" onClick={() => onNew("file")}><Icon name="up" />Upload another</button>
      </div>
    </section>
  );
}

/**
 * Change 27b: a job whose mic had no real speech says so, with "Hidden lines: N (show)".
 * Show fetches the job once with include_filtered=1 and mixes the hidden You lines back in (dimmed, tagged).
 */
function useHiddenLines(job: JobDetail) {
  const [show, setShow] = useState(false);
  const [all, setAll] = useState<Segment[] | null>(null);
  const [state, setState] = useState<"idle" | "loading" | "error">("idle");
  useEffect(() => {
    setShow(false);
    setAll(null);
    setState("idle");
  }, [job.id, job.finished_at]);
  const toggle = async () => {
    if (show) return setShow(false);
    if (!all) {
      setState("loading");
      try {
        const d = await api.job(job.id, true);
        setAll(d.segments ?? []);
        setState("idle");
      } catch {
        setState("error");
        return;
      }
    }
    setShow(true);
  };
  const merged = useMemo(() => {
    if (!show || !all) return null;
    const hidden = all.filter((x) => x.filtered && x.speaker === "you");
    return [...(job.segments ?? []), ...hidden].sort((a, b) => a.start - b.start || a.idx - b.idx);
  }, [show, all, job.segments]);
  return { show, toggle, state, merged };
}

function NoMicNotice({ job, h }: { job: Job; h: ReturnType<typeof useHiddenLines> }) {
  const n = job.hidden_count?.you ?? null;
  return (
    <>
      <SpeakerChip who="you" />{" "}
      <b>No speech detected on your mic</b>{" "}
      {n != null && <span className="hl">· Hidden lines: {n}</span>}{" "}
      {(n == null || n > 0) && (
        <button type="button" className="lnk" aria-expanded={h.show} disabled={h.state === "loading"} onClick={() => void h.toggle()}>
          {h.state === "loading" ? "(loading…)" : h.state === "error" ? "(couldn't load · try again)" : h.show ? "(hide)" : n == null ? "(show hidden lines)" : "(show)"}
        </button>
      )}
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
}: {
  job: JobDetail;
  onNew: (a: NewAction) => void;
  at: number | null;
  /** Change 52c: the transcript hub's tab strip; present only on the hub, not on a standalone card. */
  tabs?: React.ReactNode;
  tab?: JobTab;
  panels?: Partial<Record<JobTab, React.ReactNode>>;
}) {
  const [view, setView] = useTranscriptView();
  const retention = useStore((s) => s.settings?.audio_retention_days);
  const audioRef = useRef<HTMLAudioElement>(null);
  const hidden = useHiddenLines(job);
  const nomic = job.mic_note === "no_speech";
  const segs = (nomic && hidden.merged) || job.segments || [];
  // Change 38: the clean-up switch picks the copy on screen; the original stays untouched beside it.
  const cl = useCleanup(job);
  const shown = cl.mode === "cleaned" && cl.cleaned ? cl.cleaned : segs;
  const dur = job.audio_sec ?? (shown.length ? shown[shown.length - 1].end : 0);
  const a = useAudio(audioRef, dur);
  // Change 39: editing the original in place. One editor for the whole card; a saved edit is also
  // applied on top of the server's segments until the refreshed detail arrives.
  const edit = useLineEditor({ jobId: job.id, onSaved: () => void loadDetail(job.id) });
  const { reset: resetEdit } = edit;
  useEffect(() => {
    resetEdit();
  }, [job.id, resetEdit]);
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
      <ExportBar job={job} view={segs.length > 0 ? view : null} onView={setView} marksOnly={marksOnly} onMarksOnly={setMarksOnly} onMark={jumpTo} cleanup={cl} segments={editedSegs} />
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
      {shown.length ? (
        <>
          {cl.mode === "cleaned" && (
            <p className="ednote">
              <Icon name="note" />
              Editing applies to the original. Cleaned lines follow it.
            </p>
          )}
          <TranscriptBody
            notice={nomic ? <NoMicNotice job={job} h={hidden} /> : undefined}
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

export function JobCard({
  job,
  onNew,
  at = null,
  tabs,
  tab = "transcript",
  panels,
}: {
  job: JobDetail;
  onNew: (a: NewAction) => void;
  at?: number | null;
  /** Change 52c: the transcript hub's tab strip, rendered under the job header. */
  tabs?: React.ReactNode;
  /** The open tab; every tab still gets its own panel element (hidden unless open). */
  tab?: JobTab;
  panels?: Partial<Record<JobTab, React.ReactNode>>;
}) {
  switch (job.status) {
    case "fetching":
      return <FetchingCard job={job} />;
    case "running":
      return <RunningCard job={job} />;
    case "queued":
      return <QueuedCard job={job} />;
    case "done":
      return <DoneCard job={job} onNew={onNew} at={at} tabs={tabs} tab={tab} panels={panels} />;
    default:
      return <EndedCard job={job} onNew={onNew} />;
  }
}
