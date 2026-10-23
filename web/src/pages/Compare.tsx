/**
 * P3.7 (change 26): Compare models. The same recording transcribed by the job's model (A) and the other
 * local model (B), side by side in one table (rows scroll together), word-level diff, All / Only differences.
 * Keep A = discard the variant; Use B = the variant becomes the job's transcript.
 */
import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import { loadDetail, upsertJob, useStore } from "../api/store";
import type { JobDetail, ModelKey, Variant } from "../api/types";
import { Icon } from "../components/Icons";
import { textDir } from "../components/Transcript";
import { alignRows, summarize, type Tok } from "../lib/compare";
import { fmtAudio, fmtChip, fmtLeft, fmtSpeed } from "../lib/format";
import { isInstalled, MODELS, modelKeyOf, otherModel, useWorkerModels } from "../lib/models";
import { hrefFor, navigate } from "../lib/router";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const POLL_MS = 1500;

export function fmtDur(sec: number | null | undefined): string {
  if (sec == null || !isFinite(sec)) return "—";
  const s = Math.round(sec);
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60), r = s % 60;
  return r ? `${m} min ${r} s` : `${m} min`;
}

/** Hash flag set by the toolbar menu: start the comparison on arrival. */
const wantsRun = () => /[?&]run=1\b/.test(location.hash);

export function ComparePage({ jobId }: { jobId: string }) {
  const job = useStore((s) => s.details[jobId]);
  const settings = useStore((s) => s.settings);
  const models = useWorkerModels();
  const [variants, setVariants] = useState<Variant[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "start" | "keep" | "use" | "cancel">("");
  const [only, setOnly] = useState(false);
  const [missing, setMissing] = useState(false);

  useEffect(() => {
    if (!job) loadDetail(jobId).then((d) => setMissing(!d));
  }, [job, jobId]);

  const a: ModelKey = modelKeyOf(job?.model) ?? settings?.final_model ?? "turbo";
  const b = otherModel(a);
  const v = variants?.find((x) => x.model === b) ?? null;
  const running = v && (v.status === "queued" || v.status === "running");

  // Load variants; poll while one runs.
  useEffect(() => {
    let live = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const r = await api.variants(jobId);
        if (!live) return;
        setVariants(r.variants);
        setErr(null);
        if (r.variants.some((x) => x.status === "queued" || x.status === "running")) t = setTimeout(tick, POLL_MS);
      } catch (e) {
        if (!live) return;
        setVariants((cur) => cur ?? []);
        setErr(errText(e));
      }
    };
    void tick();
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [jobId, running]);

  const start = async () => {
    setBusy("start");
    setErr(null);
    try {
      const nv = await api.startVariant(jobId, b);
      setVariants((cur) => [...(cur ?? []).filter((x) => x.model !== b), nv]);
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  };
  // Started from the toolbar menu ("Compare models ▾"): run once on arrival.
  const [autoRan, setAutoRan] = useState(false);
  useEffect(() => {
    if (autoRan || !variants || !job || v || !wantsRun() || !isInstalled(models, b) || !job.audio_available) return;
    setAutoRan(true);
    void start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [variants, job, v, autoRan]);

  const keep = async () => {
    setBusy("keep");
    setErr(null);
    try {
      if (v) await api.discardVariant(jobId, b);
      navigate(hrefFor.job(jobId));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  };
  const use = async () => {
    setBusy("use");
    setErr(null);
    try {
      upsertJob(await api.useVariant(jobId, b));
      await loadDetail(jobId);
      navigate(hrefFor.job(jobId));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  };
  const cancel = async () => {
    setBusy("cancel");
    try {
      await api.discardVariant(jobId, b);
      setVariants((cur) => (cur ?? []).filter((x) => x.model !== b));
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  };

  if (missing)
    return (
      <main className="page" id="p-compare">
        <section className="card emptycard"><div className="empty"><h3>Job not found</h3><p>It may have been deleted. <a className="btn sm" href={hrefFor.history}>Open History</a></p></div></section>
      </main>
    );
  if (!job || variants == null)
    return (
      <main className="page" id="p-compare">
        <section className="card" aria-busy="true"><div className="tbox">Loading comparison…</div></section>
      </main>
    );

  const A = MODELS[a], B = MODELS[b];
  const done = v?.status === "done" && !!v.segments;

  return (
    <main className="page" id="p-compare">
      <section className="card cmp" aria-labelledby="h-cmp">
        <div className="ch cmph">
          <a className="btn sm ghost" href={hrefFor.job(jobId)} aria-label="Back to the transcript"><span aria-hidden="true">←</span></a>
          <h2 id="h-cmp" title={job.filename}>{job.filename}</h2>
          <span className="note left">{fmtAudio(job.audio_sec)} · same audio, two models</span>
          {done && (
            <span className="end cmpacts">
              <button type="button" className="btn sm" disabled={!!busy} onClick={keep}>{busy === "keep" && <span className="spin" aria-hidden="true" />}Keep {A.label} transcript</button>
              <button type="button" className="btn sm primary" disabled={!!busy} onClick={use}>{busy === "use" && <span className="spin" aria-hidden="true" />}Use {B.label} transcript</button>
            </span>
          )}
        </div>
        {err && <div className="perr" role="alert">{err}</div>}
        {done ? (
          <CompareTable job={job} a={a} b={b} v={v!} only={only} setOnly={setOnly} />
        ) : running ? (
          <div className="cprog" role="status" aria-live="polite">
            <div className="line">
              <b>Transcribing with {B.label}…</b>
              <span className="mono">{Math.round((v!.progress || 0) * 100)}%</span>
              {v!.status === "queued" ? <span className="muted">waiting for the worker</span> : v!.eta_sec != null ? <span className="muted">{fmtLeft(v!.eta_sec)}</span> : null}
              <span className="sp" />
              <button type="button" className="btn sm" disabled={busy === "cancel"} onClick={cancel}>Cancel</button>
            </div>
            <div className="pbar" role="progressbar" aria-label={`${B.label} transcription`} aria-valuenow={Math.round((v!.progress || 0) * 100)} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${Math.round((v!.progress || 0) * 100)}%` }} /></div>
            <p className="muted">Your {A.label} transcript stays as it is until you choose. {B.label} runs at ~10–15× realtime{job.audio_sec ? `, about ${fmtDur(job.audio_sec / 12)} for this recording` : ""}.</p>
          </div>
        ) : (
          <div className="cstart">
            {v?.status === "failed" && <p className="merr" role="alert">The {B.label} run failed: {v.error || "unknown error"}</p>}
            {!job.audio_available ? (
              <p>The audio for this recording was deleted (retention), so it can't be transcribed again.</p>
            ) : !isInstalled(models, b) ? (
              <p>
                {B.label} isn't downloaded yet. <a className="btn sm" href={hrefFor.systemTab("workers")}>Open System → Models</a>
              </p>
            ) : (
              <>
                <p>Transcribe this recording again with <b>{B.label}</b> ({B.speed}) and compare it with your {A.label} transcript line by line. Nothing leaves this machine.</p>
                <button type="button" className="btn primary" disabled={busy === "start"} onClick={start}>
                  {busy === "start" ? <span className="spin" aria-hidden="true" /> : <Icon name="restart" />}
                  {v?.status === "failed" ? "Try again" : `Run ${B.label}`}
                </button>
              </>
            )}
          </div>
        )}
      </section>
    </main>
  );
}

function Words({ toks, side }: { toks: Tok[]; side: "a" | "b" }) {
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

function CompareTable({ job, a, b, v, only, setOnly }: { job: JobDetail; a: ModelKey; b: ModelKey; v: Variant; only: boolean; setOnly: (v: boolean) => void }) {
  const A = MODELS[a], B = MODELS[b];
  const rows = useMemo(() => alignRows(job.segments, v.segments ?? []), [job.segments, v.segments]);
  const sum = useMemo(() => summarize(rows), [rows]);
  const shown = only ? rows.filter((r) => !r.same) : rows;
  const ar = job.language === "ar";
  return (
    <>
      <div className="cstrip" role="status">
        <b>{A.label} vs {B.label}:</b>
        <span><b>{sum.pctDiff}%</b> of words differ</span>
        {sum.names.length > 0 && (
          <span>names: {sum.names.map(([p, q], i) => <span key={i}>{i > 0 && ", "}<q>{p}</q> vs <q>{q}</q></span>)}</span>
        )}
        <span>speed <b>{fmtSpeed(job.speed_x).replace(".0×", "×")}</b> vs <b>{fmtSpeed(v.speed_x).replace(".0×", "×")}</b></span>
        <span>time <b>{fmtDur(job.processing_sec)}</b> vs <b>{fmtDur(v.processing_sec)}</b></span>
      </div>
      <div className="ctool">
        <div className="seg sm" role="group" aria-label="Rows">
          <button type="button" aria-pressed={!only} onClick={() => setOnly(false)}>All lines</button>
          <button type="button" aria-pressed={only} onClick={() => setOnly(true)}>Only differences{sum.rowsDiffer ? ` (${sum.rowsDiffer})` : ""}</button>
        </div>
        <span className="legend2"><span className="dw a">word</span> {A.label} only <span className="dw b">word</span> {B.label} only</span>
      </div>
      <div className="cgrid" role="table" aria-label={`${A.label} and ${B.label} transcripts by time`}>
        <div className="crow hd" role="row">
          <span role="columnheader" className="micro">Time</span>
          <span role="columnheader"><span className="ctag">{A.label}</span><span className="muted">{A.name} · {fmtSpeed(job.speed_x).replace(".0×", "×")} · {fmtDur(job.processing_sec)}</span></span>
          <span role="columnheader"><span className="ctag b">{B.label}</span><span className="muted">{B.name} · {fmtSpeed(v.speed_x).replace(".0×", "×")} · {fmtDur(v.processing_sec)}</span></span>
        </div>
        {shown.length === 0 && <div className="crow empty" role="row"><span role="cell" className="cnone">No differences: both models wrote the same text.</span></div>}
        {shown.map((r, i) => (
          <div className={`crow${r.same ? " same" : ""}`} role="row" key={i}>
            <span role="cell"><span className="ts">{fmtChip(r.t)}</span></span>
            <div role="cell">
              <span className="clab ctag">{A.label}</span>
              <p dir={textDir(r.a)} lang={ar ? "ar" : undefined}><Words toks={r.aToks} side="a" /></p>
            </div>
            <div role="cell">
              <span className="clab ctag b">{B.label}</span>
              <p dir={textDir(r.b)} lang={ar ? "ar" : undefined}><Words toks={r.bToks} side="b" /></p>
            </div>
          </div>
        ))}
      </div>
      <div className="foot">The comparison ran on this machine; nothing left it. Using {B.label} replaces the transcript; documents can be regenerated after.</div>
    </>
  );
}
