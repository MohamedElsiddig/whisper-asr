/**
 * #68a1 / #68a2 (approved 7 Nov): System → Models, the `whisper-large-v3-turbo-ar` row (Turbo · Arabic dialects) and
 * every state of its two-step download (1 of 2 download, 2 of 2 convert). Shown only when the model
 * worker lists the row (`turboArRow`): the CUDA worker or (#68 Mac) the native Mac worker; a plain server never sees it.
 */
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { loadWorkers, pollResidency, useStore } from "../api/store";
import type { WorkerInfo, WyListener } from "../api/types";
import { fmtLeft, fmtProgressBytes } from "../lib/format";
import { modelGb, useRateLeft } from "../lib/models";
import {
  convertReason,
  fmtClock,
  isTurboAr,
  TURBO_AR_ABOUT,
  TURBO_AR_DOWNLOAD,
  TURBO_AR_ID,
  TURBO_AR_ROW_NAME,
  TURBO_AR_SHORT,
  TURBO_AR_SIZE,
  TURBO_AR_SPEED,
  turboArDownload,
  turboArRow,
  turboArState,
} from "../lib/turboAr";
import { useNow } from "../lib/useNow";
import { Icon } from "./Icons";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
/** W2: Retry conversion found nothing kept (409 `no_source`): say so plainly; the row then offers Retry download. */
const isNoSource = (e: unknown) =>
  e instanceof ApiError && e.status === 409 && ((e.body as { code?: string } | null)?.code === "no_source" || /no_source|nothing (is )?kept|download the model/i.test(e.message));
const WARN = (
  <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4.5 20.5 19.5h-17Z" /><path d="M12 10v4M12 17h.01" /></svg>
);

/** Whether the model worker offers the row and whether its download/convert is running (one download at a time). */
export function useTurboAr(owner: WorkerInfo | null) {
  const h = useStore((s) => s.health);
  const row = turboArRow(owner);
  const dl = row ? turboArDownload(owner, h) : null;
  return { row, dl, state: row ? turboArState(row, dl) : null, running: dl?.status === "running" };
}

/** The listeners that use the model on `owner` (the `Assist AR` tag), read once from `/api/wyoming`. */
function useArListeners(owner: WorkerInfo | null): string[] {
  const [ls, setLs] = useState<WyListener[] | null>(null);
  useEffect(() => {
    let live = true;
    api
      .wyoming()
      .then((o) => live && Array.isArray(o?.listeners) && setLs(o.listeners))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  if (!ls || !owner) return [];
  return ls
    .filter((l) => l.type === "stt" && isTurboAr(l.model) && (l.worker_id ? l.worker_id === owner.id : owner.is_default))
    .map((l) => l.name);
}

/** The conversion's elapsed seconds, ticking between the worker's reports. */
function useElapsed(base: number | null, on: boolean): number | null {
  const at = useRef<{ base: number | null; t: number }>({ base, t: Date.now() });
  if (at.current.base !== base) at.current = { base, t: Date.now() };
  const now = useNow(on ? 1000 : 60_000);
  if (base == null) return null;
  return base + Math.max(0, Math.floor((now - at.current.t) / 1000));
}

export function TurboArRow({ owner, offline, otherDownloading }: { owner: WorkerInfo; offline: boolean; otherDownloading: boolean }) {
  const { row, dl, state } = useTurboAr(owner);
  const uses = useArListeners(owner);
  const [busy, setBusy] = useState<"" | "start" | "convert" | "cancel" | "unload" | "remove">("");
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const removeBtn = useRef<HTMLButtonElement>(null);
  /** S3: closing the confirm (Cancel, Escape, or after Remove) puts focus back on Remove from disk when it is still there. */
  const closeConfirm = () => {
    setConfirming(false);
    setTimeout(() => removeBtn.current?.focus(), 0);
  };
  const total = state?.kind === "downloading" ? state.total : TURBO_AR_DOWNLOAD;
  const left = useRateLeft(state?.kind === "downloading" ? dl : null, total);
  const elapsed = useElapsed(state?.kind === "converting" ? state.elapsed : null, state?.kind === "converting");
  // The worker rows refresh every ~8 s; once the health tick says done/failed, read them at once (present, convertible).
  const status = dl?.status ?? null;
  useEffect(() => {
    if (status === "done" || status === "failed" || status === "cancelled") void loadWorkers(true);
  }, [status]);
  if (!row || !state) return null;

  const run = async (k: typeof busy, fn: () => Promise<unknown>, ok?: (r: unknown) => string | null) => {
    setBusy(k);
    setErr(null);
    setResult(null);
    try {
      const r = await fn();
      if (ok) setResult(ok(r));
      pollResidency();
      void loadWorkers(true);
    } catch (e) {
      if (k === "convert" && isNoSource(e)) {
        setErr("The kept download is gone, so there is nothing to convert. Download it again (3.2 GB).");
        void loadWorkers(true);
      } else setErr(errText(e));
    } finally {
      setBusy("");
      if (k === "remove") closeConfirm();
    }
  };
  const start = () => run("start", () => api.downloadModel(owner.id, TURBO_AR_ID));
  const convert = () => run("convert", () => api.convertDownload(owner.id, TURBO_AR_ID));
  const cancel = () => run("cancel", () => api.cancelDownload(owner.id));
  const freed = (r: unknown) => {
    const mb = (r as { freed_mb?: number } | null)?.freed_mb;
    return mb && mb > 0 ? modelGb(mb * 1024 ** 2) : null;
  };
  const diskMb = row.disk_mb ?? null;
  const frees = modelGb(diskMb != null ? diskMb * 1024 ** 2 : TURBO_AR_SIZE);
  const unload = () => run("unload", () => api.unloadWorkerModel(owner.id, TURBO_AR_ID), (r) => (freed(r) ? `Unloaded — ${freed(r)} freed.` : "Unloaded."));
  const remove = () => run("remove", () => api.removeWorkerModel(owner.id, TURBO_AR_ID), (r) => `Removed — ${freed(r) ?? frees} freed.`);

  const blocked = otherDownloading;
  const dlBtn = (label: string) => (
    <button type="button" className="btn sm" disabled={busy === "start" || blocked} title={blocked ? "One download at a time" : undefined} onClick={() => void start()}>
      {busy === "start" ? <span className="spin" aria-hidden="true" /> : <Icon name="dl" />}
      {label}
    </button>
  );
  const convBtn = (
    <button type="button" className="btn sm" disabled={busy === "convert" || blocked} title={blocked ? "One download at a time" : "Converts the kept download again (a minute or so)"} onClick={() => void convert()}>
      {busy === "convert" ? <span className="spin" aria-hidden="true" /> : null}
      Retry conversion
    </button>
  );
  const cancelBtn = (
    <button type="button" className="btn sm" disabled={busy === "cancel"} onClick={() => void cancel()}>{busy === "cancel" ? "Cancelling…" : "Cancel"}</button>
  );
  const dot = (tone: "ok" | "off" | "bad", text: string) => <span className={`wsdot ${tone}`}><span className="dot" />{text}</span>;

  // #68 Mac: the native worker converts on the Mac itself and has no per-model Unload / Remove (same as its other rows).
  const mac = owner.kind === "native";
  let st: React.ReactNode;
  let line: React.ReactNode = null;
  const stepLine = <span className="p68-line">Step 2 converts it on {mac ? "this Mac" : "this machine's processor"} (a minute or so). Transcription keeps working meanwhile.</span>;
  if (offline) st = dot("off", "not available");
  else
    switch (state.kind) {
      case "downloading":
        st = (
          <span className="mdl">
            <span className="mdt mono">
              1 of 2 · {state.pct}% · {fmtProgressBytes(state.bytes, state.total, true)}
              {left != null ? ` · ${fmtLeft(left)}` : ""}
            </span>
            <span className="pbar" role="progressbar" aria-label={`${TURBO_AR_SHORT} download`} aria-valuenow={state.pct} aria-valuemin={0} aria-valuemax={100}>
              <i style={{ width: `${state.pct}%` }} />
            </span>
            {cancelBtn}
          </span>
        );
        line = stepLine;
        break;
      case "verifying":
        st = (
          <span className="mdl">
            <span className="mdt">1 of 2 · checking the download</span>
            <span className="pbar p68-ind" role="progressbar" aria-label={`${TURBO_AR_SHORT} check`} aria-valuetext="checking the download"><i /></span>
            {cancelBtn}
          </span>
        );
        line = stepLine;
        break;
      case "converting":
        st = (
          <span className="mdl">
            <span className="mdt">2 of 2 · converting · a minute or so{elapsed != null ? ` · ${fmtClock(elapsed)}` : ""}</span>
            <span className="pbar p68-ind" role="progressbar" aria-label={`${TURBO_AR_SHORT} conversion`} aria-valuetext="converting, a minute or so"><i /></span>
            {cancelBtn}
          </span>
        );
        line = (
          <span className="p68-line">
            {mac ? "Converting on this Mac." : "Converting on the processor, no graphics memory."} The 3.2 GB original is deleted once the 1.6 GB copy is ready. Cancel keeps the download, so converting again takes a minute or so.
          </span>
        );
        break;
      case "ready":
        st = (
          <>
            {dot("ok", "installed")}
            {uses.map((u) => <span className="tag" key={u}>{u}</span>)}
            {!mac && state.loaded && <span className="mem"><span className="dot" />in VRAM</span>}
            {mac ? null : state.loaded ? (
              <button type="button" className="btn sm" disabled={busy === "unload"} aria-label={`Unload ${TURBO_AR_SHORT}`} title={`Unload ${TURBO_AR_SHORT} — the files stay on disk`} onClick={() => void unload()}>
                {busy === "unload" ? "Unloading…" : "Unload"}
              </button>
            ) : (
              <button
                type="button"
                className="btn sm ghost danger"
                disabled={busy === "remove" || row.can_remove === false}
                aria-label={`Remove from disk — ${TURBO_AR_SHORT}`}
                title={row.can_remove === false ? (row.remove_reason ?? "This model can't be removed right now") : `Frees ${frees}`}
                ref={removeBtn}
                onClick={() => setConfirming(true)}
              >
                Remove from disk
              </button>
            )}
          </>
        );
        if (!mac && row.can_remove === false && !state.loaded && row.remove_reason) line = <span className="mreason">{row.remove_reason}</span>;
        break;
      case "convertible":
        st = <>{dot("off", "not converted")}{convBtn}</>;
        line = <span className="p68-line">The 3.2 GB download is kept, so converting it takes a minute or so.</span>;
        break;
      case "download_failed":
        st = <>{dot("bad", "not downloaded")}{dlBtn("Retry download")}</>;
        line = state.lost ? (
          <div className="p68-bad" role="alert">
            {WARN}
            <span><b>Conversion failed,</b> and the download wasn't kept{convertReason(state.error) ? ` (${convertReason(state.error).replace(/\.$/, "")})` : ""}. Retry downloads it again (3.2 GB, then a minute or so to convert).</span>
          </div>
        ) : (
          <span className="merr" role="alert">{`Download failed: ${state.error}`}</span>
        );
        break;
      case "conversion_failed": {
        const why = convertReason(state.error);
        st = <>{dot("bad", "not converted")}{convBtn}</>;
        line = (
          <div className="p68-bad" role="alert">
            {WARN}
            <span><b>Conversion failed.</b> {why ? `The converter stopped: ${why.replace(/\.$/, "")}. ` : ""}The 3.2 GB download is kept, so Retry only converts (a minute or so).</span>
          </div>
        );
        break;
      }
      case "checksum_mismatch":
        st = <>{dot("bad", "checksum mismatch")}{dlBtn("Retry download")}</>;
        line = (
          <div className="p68-bad" role="alert">
            {WARN}
            <span>
              <b>The download doesn't match the pinned file,</b> so it was deleted and nothing was installed. Retry downloads it again; if it happens twice, the file changed upstream — nothing will be used until the app is updated.
            </span>
          </div>
        );
        break;
      default:
        st = <>{dot("off", "not downloaded")}{dlBtn(state.again ? "Download again" : "Download")}</>;
    }

  // S3: screen readers hear the step changes, not every percentage tick.
  const phase =
    offline ? "" : state.kind === "downloading" ? "Step 1 of 2: downloading" : state.kind === "verifying" ? "Step 1 of 2: checking the download"
    : state.kind === "converting" ? "Step 2 of 2: converting, a minute or so" : state.kind === "ready" ? "Installed" : "";
  return (
    <li className="mrow p68-row" data-model={TURBO_AR_ID}>
      <span className="sr" role="status" aria-live="polite">{phase}</span>
      <div className="mid">
        <code>{TURBO_AR_ROW_NAME}</code>
        <span className="mnm">{TURBO_AR_SHORT}</span>
        <span className="ktag p68-ar" title="Transcribes Arabic only">Arabic only</span>
      </div>
      <span className="msz">{modelGb(TURBO_AR_SIZE)}</span>
      <span className="mspd">
        {TURBO_AR_SPEED}
        <small className="p57-lic">3.2 GB download · 1.6 GB on disk</small>
      </span>
      <span className="mst">{st}</span>
      <div className="p57-dev"><b>About</b><span>{TURBO_AR_ABOUT}</span></div>
      {confirming && (
        <div
          className="confirm mrm"
          role="alertdialog"
          aria-modal="true"
          aria-label={`Remove ${TURBO_AR_ROW_NAME} from disk?`}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              closeConfirm();
            }
          }}
        >
          <p><b>Remove {TURBO_AR_ROW_NAME} from disk?</b> {`Frees ${frees}. Recordings and transcripts are not touched.${uses.length ? ` ${uses.join(" and ")} then answer${uses.length === 1 ? "s" : ""} with Large-v3 until you download it again.` : ""}`}</p>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={closeConfirm}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy === "remove"} onClick={() => void remove()}>{busy === "remove" ? "Removing…" : "Remove"}</button>
          </div>
        </div>
      )}
      {!offline && line}
      {result && <span className="mres ok" role="status">{result}</span>}
      {err && <span className="merr" role="alert">{err}</span>}
    </li>
  );
}
