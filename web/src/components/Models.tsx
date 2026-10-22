/**
 * P3.7 (change 26 + owner modification): local models section, model selects, the Live model control,
 * and the fresh-Mac setup banner.
 */
import { useId, useState } from "react";
import { api } from "../api/client";
import { loadHealth, setSettings, useStore } from "../api/store";
import type { ModelKey, Settings, WorkerInfo } from "../api/types";
import { fmtBytes, fmtLeft, fmtProgressBytes } from "../lib/format";
import { isInstalled, MODEL_KEYS, MODELS, modelsFolder, readLiveDelay, setupMissing, useRateLeft, useWorkerModels, type ModelView } from "../lib/models";
import { useRecorderCtx } from "../lib/RecorderContext";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
const gb = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : fmtBytes(b));

/** The native worker that owns the models: the builtin "This Mac", else the default native worker. */
export function modelWorker(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  return list?.find((w) => w.builtin && w.kind === "native") ?? list?.find((w) => w.is_default && w.kind === "native") ?? null;
}

function useModelDownload() {
  const workers = useStore((s) => s.workers);
  const target = modelWorker(workers);
  const [busy, setBusy] = useState<ModelKey | null>(null);
  const [err, setErr] = useState<{ key: ModelKey; text: string } | null>(null);
  const run = async (key: ModelKey, fn: () => Promise<unknown>) => {
    setBusy(key);
    setErr(null);
    try {
      await fn();
      loadHealth();
    } catch (e) {
      setErr({ key, text: errText(e) });
    } finally {
      setBusy(null);
    }
  };
  return {
    canStart: !!target,
    busy,
    err,
    start: (m: ModelView) => target && run(m.key, () => api.downloadModel(target.id, m.model_id)),
    cancel: (m: ModelView) => target && run(m.key, () => api.cancelDownload(target.id)),
  };
}

/** "41% · 1.3 / 3.1 GB · 2 min left" + bar + Cancel (the change 11 download UI, per model). */
function DownloadProgress({ m, onCancel, busy }: { m: ModelView; onCancel: () => void; busy: boolean }) {
  const total = m.download?.total || m.size_bytes;
  const left = useRateLeft(m.download, total);
  return (
    <span className="mdl" role="status" aria-live="polite">
      <span className="mdt mono">
        {m.pct}% · {fmtProgressBytes(m.download?.bytes ?? 0, total)}
        {left != null ? ` · ${fmtLeft(left)}` : ""}
      </span>
      <span className="pbar" role="progressbar" aria-label={`${m.meta.label} download`} aria-valuenow={m.pct} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${m.pct}%` }} />
      </span>
      <button type="button" className="btn sm" disabled={busy} onClick={onCancel}>{busy ? "Cancelling…" : "Cancel"}</button>
    </span>
  );
}

function delayText(m: ModelView): string | null {
  const d = readLiveDelay(m.key, m.live_delay_sec);
  return d != null ? `live ~${Math.max(1, Math.round(d))} s behind (measured)` : null;
}

async function saveModelSetting(p: Pick<Settings, "final_model"> | Pick<Settings, "live_model">) {
  setSettings(await api.saveSettings(p));
}

/** System → Worker (this Mac) → Models. On Linux the CUDA worker owns the models. */
export function ModelsSection() {
  const h = useStore((s) => s.health);
  const host = useStore((s) => s.host);
  const linux = host?.platform === "linux";
  const settings = useStore((s) => s.settings);
  const models = useWorkerModels();
  const dl = useModelDownload();
  const noSetup = setupMissing(h);
  const folder = modelsFolder(h);
  const finalM: ModelKey = settings?.final_model ?? "turbo";
  const liveM: ModelKey = settings?.live_model ?? "turbo";
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const uid = useId();
  const save = async (p: Pick<Settings, "final_model"> | Pick<Settings, "live_model">) => {
    setSaving(true);
    setErr(null);
    try {
      await saveModelSetting(p);
    } catch (e) {
      setErr(errText(e));
    } finally {
      setSaving(false);
    }
  };
  const anyDownloading = models.some((m) => m.downloading);

  return (
    <div className="models" aria-labelledby={`${uid}-h`}>
      <div className="mh2">
        <span className="micro" id={`${uid}-h`}>Models</span>
        {!linux && (
          <span className="fold">
            {folder.lmstudio ? "Saved to " : "App models folder: "}
            <code>{folder.path}</code>
          </span>
        )}
      </div>
      {linux ? (
        <p className="mnote">
          Models are provided by the CUDA worker. Its 1.6 GB cache lives in <code>worker/cuda/models</code>{" "}
          (mounted into the container), so there is nothing to download here.
        </p>
      ) : (
        <>
          <ul className="mlist">
            {models.map((m) => {
              const e = dl.err?.key === m.key ? dl.err.text : m.download?.status === "failed" ? m.download.error || "download failed" : null;
              const uses = [finalM === m.key && "Final transcripts", liveM === m.key && "Live"].filter(Boolean) as string[];
              const delay = m.installed ? delayText(m) : null;
              return (
                <li className="mrow" key={m.key}>
                  <div className="mid"><code>{m.meta.name}</code><span className="mnm">{m.meta.label}</span></div>
                  <span className="msz">{gb(m.size_bytes)}</span>
                  <span className="mspd">
                    {m.meta.speed}
                    {delay && <span className="mdelay"> · {delay}</span>}
                  </span>
                  <span className="mst">
                    {noSetup ? (
                      <span className="wsdot warn"><span className="dot" />not set up</span>
                    ) : m.downloading ? (
                      <DownloadProgress m={m} busy={dl.busy === m.key} onCancel={() => dl.cancel(m)} />
                    ) : m.installed ? (
                      <>
                        <span className="wsdot ok"><span className="dot" />installed</span>
                        {uses.map((u) => <span className="tag" key={u}>{u}</span>)}
                      </>
                    ) : (
                      <button type="button" className="btn sm" disabled={!dl.canStart || dl.busy === m.key || anyDownloading} title={anyDownloading ? "One download at a time" : undefined} onClick={() => dl.start(m)}>
                        {dl.busy === m.key ? <span className="spin" aria-hidden="true" /> : <Icon name="dl" />}
                        {e ? "Retry download" : m.download?.status === "cancelled" ? "Download again" : "Download"}
                      </button>
                    )}
                  </span>
                  {e && <span className="merr" role="alert">{`Download failed: ${e}`}</span>}
                </li>
              );
            })}
          </ul>
          <DefaultRadios legend="Final transcripts:" name={`${uid}-final`} value={finalM} models={models} disabled={saving || noSetup} onChange={(v) => save({ final_model: v })} />
          <DefaultRadios legend="Live:" name={`${uid}-live`} value={liveM} models={models} disabled={saving || noSetup} onChange={(v) => save({ live_model: v })} />
          <p className="mnote">Turbo gives Live the shortest delay; Large-v3 gives better text and runs slower. You can change the Live model next to Live speed when you record.</p>
          {err && <p className="merr" role="alert">{err}</p>}
        </>
      )}
    </div>
  );
}

function DefaultRadios({ legend, name, value, models, disabled, onChange }: { legend: string; name: string; value: ModelKey; models: ModelView[]; disabled: boolean; onChange: (v: ModelKey) => void }) {
  const missing = MODEL_KEYS.filter((k) => !isInstalled(models, k));
  return (
    <fieldset className="mdef">
      <legend>{legend}</legend>
      {MODEL_KEYS.map((k) => {
        const off = !isInstalled(models, k);
        return (
          <label className={`radio${off ? " off" : ""}`} key={k}>
            <input type="radio" name={name} checked={value === k} disabled={disabled || off} onChange={() => onChange(k)} />
            <span>{MODELS[k].label}</span>
          </label>
        );
      })}
      {missing.length > 0 && <span className="muted">download {missing.map((k) => MODELS[k].label).join(" and ")} first</span>}
    </fieldset>
  );
}

/** Transcribe header: Model select after Worker. "" = the default for final transcripts. */
export function ModelSelect({ value, onChange, disabled }: { value: string; onChange: (v: string) => void; disabled?: boolean }) {
  const settings = useStore((s) => s.settings);
  const models = useWorkerModels();
  const uid = useId();
  const def = MODELS[settings?.final_model ?? "turbo"];
  return (
    <label className="wsel" htmlFor={`${uid}-m`}>
      <span className="lab">Model</span>
      <select id={`${uid}-m`} className="sel" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="">Default · {def.label}</option>
        <option value="turbo" disabled={!isInstalled(models, "turbo")}>Turbo (fast){isInstalled(models, "turbo") ? "" : " · not downloaded"}</option>
        <option value="large-v3" disabled={!isInstalled(models, "large-v3")}>Large-v3 (more accurate){isInstalled(models, "large-v3") ? "" : " · not downloaded"}</option>
      </select>
    </label>
  );
}

/** Recorder options panel (change 25 layout): "Live model  [Turbo | Large-v3]" with the measured delay as hint. */
export function LiveModelSeg({ labelledBy }: { labelledBy?: string }) {
  const { liveOn, liveModel, setLiveModel, active } = useRecorderCtx();
  const models = useWorkerModels();
  if (!liveOn) return null;
  return (
    <div className="seg sm" role="group" aria-labelledby={labelledBy} aria-label={labelledBy ? undefined : "Live model"}>
      {MODEL_KEYS.map((k) => {
        const off = !isInstalled(models, k);
        return (
          <button key={k} type="button" aria-pressed={liveModel === k} disabled={off || active} title={off ? `Download ${MODELS[k].label} first (System → Models)` : active ? "Applies to the next recording" : undefined} onClick={() => setLiveModel(k)}>
            {MODELS[k].label}
          </button>
        );
      })}
    </div>
  );
}

export function liveModelHint(models: ModelView[]): string {
  const parts = models.map((m) => {
    const d = readLiveDelay(m.key, m.live_delay_sec);
    return d != null ? `${m.meta.label} ~${Math.max(1, Math.round(d))} s behind (measured)` : null;
  });
  const known = parts.filter(Boolean);
  if (known.length) return known.join(" · ");
  return isInstalled(models, "large-v3") ? "Turbo: shortest delay · Large-v3: better live text, more delay" : "Turbo: shortest delay · download Large-v3 in System → Models for better live text";
}

const SETUP_CMD = "make setup-worker && make up";

/** Fresh Mac: the worker environment isn't installed (Transcribe + System). The CUDA worker needs no Mac setup. */
export function SetupBanner() {
  const h = useStore((s) => s.health);
  const host = useStore((s) => s.host);
  if (host?.platform === "linux") return null;
  if (!setupMissing(h)) return null;
  return (
    <div className="mbanner setup" role="status">
      <span className="mic2" aria-hidden="true">!</span>
      <div className="mt">
        <b>Worker not set up on this Mac</b>
        <ol className="steps">
          <li className="ok"><span className="n" aria-hidden="true">✓</span><span className="sr">Done: </span>Install Docker Desktop</li>
          <li><span className="n" aria-hidden="true">2</span>Run <code>make setup-worker</code> <span className="muted">one-time, ~2 min, installs a small Python environment in the app folder</span></li>
          <li><span className="n" aria-hidden="true">3</span>Run <code>make up</code></li>
        </ol>
      </div>
      <CopyButton text={SETUP_CMD} label="Copy command" className="btn sm primary" ariaLabel={`Copy command: ${SETUP_CMD}`} />
    </div>
  );
}
