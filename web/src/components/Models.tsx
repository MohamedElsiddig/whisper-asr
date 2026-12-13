/**
 * P3.7 (change 26 + owner modification): local models section, model selects, the Live model control,
 * and the fresh-Mac setup banner. Change 31a–31c: the same card and controls on the Linux/CUDA worker.
 */
import { Fragment, useId, useState } from "react";
import { api } from "../api/client";
import { loadHealth, pollResidency, setSettings, useStore } from "../api/store";
import type { Lang, ModelKey, Settings, WorkerInfo } from "../api/types";
import { fmtLeft, fmtProgressBytes } from "../lib/format";
import { ALL_MODEL_KEYS, COHERE, turboArJobUsable, fallbackOf, FALLBACK_KEYS, isEnglishOnly, isInstalled, isOffered, liveModelFor, MODEL_KEYS, MODELS, modelGb, modelsFolder, modelWorker, managedWorker, PARAKEET, readLiveDelay, setupMissing, useRateLeft, useWorkerModels, type FallbackKey, type ModelView } from "../lib/models";
import { useRecorderCtx } from "../lib/RecorderContext";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";
import { useTileReport } from "./SystemLayout";
import { SkeletonRows, SysError } from "./SysStates";
import { CloudIcon } from "./Cloud";
import { hrefFor } from "../lib/router";
import { TurboArRow, useTurboAr } from "./TurboArRow";
import { TURBO_AR, TURBO_AR_SHORT, turboArPick } from "../lib/turboAr";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** 31a: the host folder behind the worker's `/models` (compose default; backend ask: `models_dir_host`). */
const CUDA_CACHE_HOST = "worker/cuda/models";
const VRAM_RE = /\bvram\b/i;

/** The VRAM-short block appears only when the worker's own error says VRAM — it is never guessed. */
const vramError = (text: string | null | undefined) => (text && VRAM_RE.test(text) ? text : null);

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
      // A download start changes what the worker reports (and its `/health` poll rate), so read at once and
      // keep reading for a moment: the row's progress and the header pill follow without a refresh.
      pollResidency();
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

type ModelPatch = Pick<Settings, "final_model"> | Pick<Settings, "live_model"> | Pick<Settings, "parakeet_fallback_model">;
async function saveModelSetting(p: ModelPatch) {
  setSettings(await api.saveSettings(p));
}

/** #57a: `English only` — a neutral chip (never a warning colour); the title says what happens to the rest. */
function EnglishOnlyChip() {
  return <span className="ktag p57-en" title="Transcribes English only; other languages use Whisper">English only</span>;
}

/**
 * #57a + owner Q3 (1 Nov): where Parakeet runs is NOT a switch — one read-only line in the switch's place.
 * `auto` (the worker default): short clips (voice commands) on the processor, longer recordings on the card.
 */
export function runsOnText(provider: ModelView["provider"]): string | null {
  if (provider === "auto") return "Commands on the processor · recordings on the graphics card";
  if (provider === "cpu") return "On the processor · no graphics memory";
  if (provider === "cuda") return "On the graphics card";
  return null;
}

/** One model row: name · size · speed · status/tags, plus the download error or the VRAM-short block. */
function ModelRow({ m, linux, offline, noSetup, uses, dl, anyDownloading, owner, manageable }: {
  m: ModelView;
  linux: boolean;
  offline: boolean;
  noSetup: boolean;
  uses: string[];
  dl: ReturnType<typeof useModelDownload>;
  anyDownloading: boolean;
  /** The worker these rows belong to (the one downloads go to); null while none is configured. */
  owner: WorkerInfo | null;
  /** That worker manages its own files (the CUDA worker) — only then is Remove from disk offered. */
  manageable: boolean;
}) {
  /**
   * 26 Oct 2026: Unload / Remove from disk for one row. The worker's own remove state (`disk_mb`,
   * `can_remove`, `remove_reason`, #48) is preferred; a worker that does not send it keeps the plain row and
   * the route answers for itself. Nothing here is estimated from a platform.
   */
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState<"" | "unload" | "remove">("");
  const [result, setResult] = useState<string | null>(null);
  const [actErr, setActErr] = useState<string | null>(null);
  const own = owner?.models?.find((x) => x.id === m.model_id) ?? null;
  const diskMb = own?.disk_mb ?? m.disk_mb ?? null;
  const canRemove = own?.can_remove ?? m.can_remove ?? null;
  const removeReason = own?.remove_reason ?? m.remove_reason ?? null;
  /** What the confirm promises to free: the folder's real bytes when the worker measured them. */
  const frees = modelGb(diskMb != null ? diskMb * 1024 ** 2 : m.size_bytes);
  const freedOf = (mb: number | null | undefined) => (mb && mb > 0 ? modelGb(mb * 1024 ** 2) : null);

  async function unload() {
    if (!owner) return;
    setBusy("unload");
    setActErr(null);
    setResult(null);
    try {
      const res = await api.unloadWorkerModel(owner.id, m.model_id);
      const freed = freedOf(res?.freed_mb);
      setResult(freed ? `Unloaded — ${freed} freed.` : "Unloaded.");
      // The header pill and the Text model card follow the same worker: read both at once, then once a second.
      pollResidency();
    } catch (e) {
      setActErr(errText(e));
    } finally {
      setBusy("");
    }
  }

  async function remove() {
    if (!owner) return;
    setBusy("remove");
    setActErr(null);
    setResult(null);
    try {
      const res = await api.removeWorkerModel(owner.id, m.model_id);
      setResult(`Removed — ${freedOf(res?.freed_mb) ?? frees} freed.`);
      // The file is gone: the row's own size/remove state and the header pill come from the worker, live.
      pollResidency();
    } catch (e) {
      // The worker's own sentence (409 in use / downloading / transcribing, 500 read-only) is the answer.
      setActErr(errText(e));
    } finally {
      setBusy("");
      setConfirming(false);
    }
  }

  const e = dl.err?.key === m.key ? dl.err.text : m.download?.status === "failed" ? m.download.error || "download failed" : null;
  const vram = linux ? vramError(e) : null;
  const delay = m.installed && !linux ? delayText(m) : null;
  const btn = (
    <button type="button" className="btn sm" disabled={!dl.canStart || dl.busy === m.key || anyDownloading} title={anyDownloading ? "One download at a time" : undefined} onClick={() => dl.start(m)}>
      {dl.busy === m.key ? <span className="spin" aria-hidden="true" /> : <Icon name="dl" />}
      {e ? "Retry download" : m.download?.status === "cancelled" ? "Download again" : "Download"}
    </button>
  );
  const englishOnly = isEnglishOnly(m.key);
  // QA S1: from the model worker's Parakeet row (`provider`), whatever the host platform is.
  const runsOn = englishOnly ? runsOnText(m.provider) : null;
  // Parakeet's `auto` copy may sit in RAM (a short clip ran on the processor), so "in VRAM" would be a guess.
  const memWord = englishOnly && m.provider !== "cuda" ? "loaded" : "in VRAM";
  let status;
  if (offline) {
    status = <span className="wsdot off"><span className="dot" />not available</span>;
  } else if (!m.offered) {
    // #57h: the model worker doesn't list Parakeet (an older CUDA worker): no Download that can't work.
    status = <span className="wsdot off"><span className="dot" />{`Not available on ${owner?.name ?? "this worker"} — update the worker`}</span>;
  } else if (noSetup) {
    status = <span className="wsdot warn"><span className="dot" />not set up</span>;
  } else if (m.downloading) {
    status = <DownloadProgress m={m} busy={dl.busy === m.key} onCancel={() => dl.cancel(m)} />;
  } else if (m.installed) {
    status = (
      <>
        <span className="wsdot ok"><span className="dot" />installed</span>
        {uses.map((u) => <span className="tag" key={u}>{u}</span>)}
        {linux && m.loaded && <span className="mem"><span className="dot" />{memWord}</span>}
        {manageable && m.loaded && (
          <button
            type="button"
            className="btn sm"
            disabled={busy === "unload"}
            aria-label={`Unload ${m.meta.label}`}
            title={`Unload ${m.meta.label} — the files stay on disk`}
            onClick={() => void unload()}
          >
            {busy === "unload" ? "Unloading…" : "Unload"}
          </button>
        )}
        {manageable && !m.loaded && (
          <button
            type="button"
            className="btn sm ghost danger"
            disabled={busy === "remove" || canRemove === false}
            aria-label={`Remove from disk — ${m.meta.label}`}
            title={canRemove === false ? (removeReason ?? "This model can't be removed right now") : `Frees ${frees}`}
            onClick={() => setConfirming(true)}
          >
            Remove from disk
          </button>
        )}
      </>
    );
  } else {
    status = (
      <>
        {linux && <span className={`wsdot ${e ? "bad" : "off"}`}><span className="dot" />not downloaded</span>}
        {btn}
      </>
    );
  }
  return (
    <li className="mrow">
      <div className="mid"><code>{m.meta.name}</code><span className="mnm">{m.meta.label}</span>{englishOnly && <EnglishOnlyChip />}</div>
      <span className="msz">{modelGb(m.size_bytes)}</span>
      <span className="mspd">
        {m.meta.speed}
        {delay && <span className="mdelay"> · {delay}</span>}
        {m.meta.licence && <small className="p57-lic">{m.meta.licence}</small>}
      </span>
      <span className="mst">{status}</span>
      {runsOn && m.offered && (
        <div
          className="p57-dev"
          title={m.provider === "auto" && m.cpu_max_audio_s ? `Clips up to ${m.cpu_max_audio_s} s run on the processor (no graphics memory); longer ones on the graphics card` : undefined}
        >
          <b>Runs on</b>
          <span>{runsOn}</span>
        </div>
      )}
      {confirming && (
        <div
          className="confirm mrm"
          role="alertdialog"
          aria-label={`Remove ${m.meta.name} from disk?`}
          onKeyDown={(e) => {
            if (e.key === "Escape") setConfirming(false);
          }}
        >
          <p><b>Remove {m.meta.name} from disk?</b> {`Frees ${frees}. Recordings and transcripts are not touched.`}</p>
          <div className="cbtns">
            <button type="button" className="btn sm" autoFocus onClick={() => setConfirming(false)}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy === "remove"} onClick={() => void remove()}>
              {busy === "remove" ? "Removing…" : "Remove"}
            </button>
          </div>
        </div>
      )}
      {canRemove === false && m.installed && !m.loaded && removeReason && <span className="mreason">{removeReason}</span>}
      {result && <span className="mres ok" role="status">{result}</span>}
      {actErr && <span className="merr" role="alert">{actErr}</span>}
      {vram ? (
        <div className="mvram" role="alert">
          <span><b>Not enough VRAM to load {m.meta.label}.</b> {vram}</span>
          <button type="button" className="btn sm" disabled={dl.busy === m.key} onClick={() => dl.start(m)}>Retry</button>
        </div>
      ) : (
        e && <span className="merr" role="alert">{`Download failed: ${e}`}</span>
      )}
    </li>
  );
}

/**
 * #71-5 (approved 9 Nov): Models is its own System section and tile (Voices moved to their own card). The header
 * note says where the files live; the footnotes are one line plus "How this works ▾".
 */
export function ModelsCard() {
  const h = useStore((s) => s.health);
  const linux = useStore((s) => s.host?.platform === "linux");
  const settings = useStore((s) => s.settings);
  const models = useWorkerModels();
  const folder = modelsFolder(h);
  const cache = h?.worker.models_dir || "/models";
  const installed = models.filter((m) => m.installed).length;
  // 71-11: amber when nothing is installed — transcription needs one.
  const healthError = useStore((s) => s.healthError);
  useTileReport(
    "models",
    !h
      ? healthError
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true }
      : {
          tone: installed ? "ok" : "warn",
          word: installed ? `${installed} installed` : "None installed",
          value: settings ? `final ${MODELS[settings.final_model ?? "turbo"]?.label ?? "—"} · live ${MODELS[settings.live_model ?? "turbo"]?.label ?? "—"}` : undefined,
        },
  );
  return (
    <section className="card sysmodels" id="models" aria-labelledby="h-models">
      <div className="ch">
        <h2 id="h-models">Models</h2>
        {linux ? (
          <span className="note left">worker cache: <code>{CUDA_CACHE_HOST}</code> → <code>{cache}</code></span>
        ) : (
          <span className="note left">
            {folder.lmstudio ? "saved to " : "app models folder: "}
            <code>{folder.path}</code>
          </span>
        )}
      </div>
      {/* #71-11: the model rows need the worker's health; until it arrives, the one skeleton / error strip pattern. */}
      {h ? (
        <ModelsSection inCard />
      ) : healthError ? (
        <SysError onRetry={() => void loadHealth()}>Couldn&apos;t read the worker&apos;s models: {healthError}</SysError>
      ) : (
        <SkeletonRows rows={3} label="Loading models…" />
      )}
    </section>
  );
}

/** System → Models. Mac: LM Studio folder. Linux: the CUDA worker's own cache and `/download`. */
export function ModelsSection({ inCard = false }: { inCard?: boolean } = {}) {
  const h = useStore((s) => s.health);
  const host = useStore((s) => s.host);
  const workers = useStore((s) => s.workers);
  const linux = host?.platform === "linux";
  const settings = useStore((s) => s.settings);
  const models = useWorkerModels();
  const dl = useModelDownload();
  // The rows belong to the same worker downloads go to (the CUDA worker / the builtin Mac worker).
  const owner = modelWorker(workers);
  // Only a worker that manages its own files can be asked to unload or delete one (the native Mac cannot).
  const manageable = !!managedWorker(owner);
  // The Mac worker environment doesn't exist on Linux: the CUDA worker arrives as an ordinary worker.
  const noSetup = !linux && setupMissing(h);
  const folder = modelsFolder(h);
  const cache = h?.worker.models_dir || "/models";
  const finalM: ModelKey = settings?.final_model ?? "turbo";
  const liveM: ModelKey = settings?.live_model ?? "turbo";
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const uid = useId();
  const save = async (p: ModelPatch) => {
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
  // #68: Turbo · Arabic dialects, only when the model worker lists it (CUDA, or a Mac worker with #68); it shares "one download at a time".
  const ar = useTurboAr(owner);
  const [how, setHow] = useState(false);
  const anyDownloading = models.some((m) => m.downloading) || ar.running;
  const offline = linux && h?.worker.online === false;
  // 31a: the CUDA worker keeps one model resident, so a row is either Live, Final, or both.
  const usesOf = (m: ModelView): string[] => {
    if (!linux) return [finalM === m.key && "Final transcripts", liveM === m.key && "Live"].filter(Boolean) as string[];
    if (liveM === m.key && finalM === m.key) return ["Live · Final"];
    if (liveM === m.key) return ["Live"];
    if (finalM === m.key) return ["Final"];
    return [];
  };

  return (
    <div className={`models${inCard ? " incard" : ""}`} aria-labelledby={inCard ? "h-models" : `${uid}-h`}>
      {!inCard && (
        <div className="mh2">
          <span className="micro" id={`${uid}-h`}>Models</span>
          {linux ? (
            <span className="fold">Worker cache: <code>{CUDA_CACHE_HOST}</code> → <code>{cache}</code></span>
          ) : (
            <span className="fold">
              {folder.lmstudio ? "Saved to " : "App models folder: "}
              <code>{folder.path}</code>
            </span>
          )}
        </div>
      )}
      <ul className="mlist">
        {models.map((m) => (
          <Fragment key={m.key}>
            <ModelRow m={m} linux={linux} offline={offline} noSetup={noSetup} uses={usesOf(m)} dl={dl} anyDownloading={anyDownloading} owner={owner} manageable={manageable} />
            {/* 68a1: after Large-v3 and before Parakeet, so the Whisper rows stay together */}
            {m.key === "large-v3" && ar.row && owner && <TurboArRow owner={owner} offline={offline} otherDownloading={models.some((x) => x.downloading)} />}
          </Fragment>
        ))}
      </ul>
      <DefaultRadios legend="Final transcripts:" name={`${uid}-final`} value={finalM} models={models} extra={[COHERE]} disabled={saving || noSetup} onChange={(v) => save({ final_model: v })}>
        {/* #93: Cohere as the Final default still hands these jobs to other models (backend routing). */}
        {finalM === COHERE && (
          <span className="p57-fb" role="note">Dictation and the API use Turbo; clips under 4 s use Turbo, translations follow Translate with (System → Text & documents); Auto language needs Turbo downloaded, or jobs are refused.</span>
        )}
        {finalM === PARAKEET && isOffered(models, PARAKEET) && (
          <FallbackPick value={fallbackOf(settings)} models={models} disabled={saving || noSetup} onChange={(v) => save({ parakeet_fallback_model: v })} />
        )}
      </DefaultRadios>
      <DefaultRadios legend="Live:" name={`${uid}-live`} value={liveM} models={models} extra={[COHERE]} disabled={saving || noSetup} onChange={(v) => save({ live_model: v })}>
        {/* #93-6: Live on Cohere still hands some windows to Turbo (backend routing). */}
        {liveM === COHERE && <span className="p57-fb" role="note">Live on Cohere: the language check and windows under 4 s use Turbo (needs Turbo downloaded); names &amp; terms aren't used.</span>}
      </DefaultRadios>
      {err && <p className="merr" role="alert">{err}</p>}
      {/* #71-5: one footnote line + "How this works ▾" (the notes stay in the DOM, hidden, until opened). */}
      <div className="sysfoot mfoot">
        <span>{owner?.kind === "native" ? "Managed by LM Studio · cloud models are set on their worker row." : "Cloud models are set on their worker row."}</span>
        <button type="button" className="sysdisc" aria-expanded={how} aria-controls={`${uid}-how`} onClick={() => setHow((o) => !o)}>
          How this works <span aria-hidden="true">{how ? "▴" : "▾"}</span>
        </button>
      </div>
      <div className="mhow" id={`${uid}-how`} hidden={!how}>
        <p className="mnote">
          {linux
            ? isOffered(models, PARAKEET)
              ? "Only one Whisper model stays in VRAM: the other one is unloaded first, so switching takes a few seconds."
              : "Only one model stays in VRAM: the other one is unloaded first, so switching takes a few seconds."
            : "Turbo gives Live the shortest delay; Large-v3 gives better text and runs slower. You can change the Live model next to Live speed when you record."}
        </p>
        {ar.row && <p className="mnote">{`${TURBO_AR_SHORT} is Arabic only: pick it per transcription (Model) or for Home Assistant's Arabic listeners — it isn't offered for Final or Live.`}</p>}
        {isOffered(models, PARAKEET) && (finalM === PARAKEET || liveM === PARAKEET) && (
          <p className="mnote">
            {`Parakeet v2 is English only: Arabic, and anything Auto doesn't hear as English, uses the model you pick here. Live uses Parakeet only when you set the language to English.`}
          </p>
        )}
        {/* P6 (#67e, owner: A): cloud models are not listed here — nothing is downloaded, each cloud row sets its own. */}
        <p className="mnote cl-mnote">
          <CloudIcon />
          <span>
            Cloud services aren't listed here: nothing is downloaded, and each cloud worker's model is set on its row in <a href={hrefFor.systemSection("workers")}>Workers</a>.
          </span>
        </p>
      </div>
    </div>
  );
}

function DefaultRadios({ legend, name, value, models, extra = [], disabled, onChange, children }: { legend: string; name: string; value: ModelKey; models: ModelView[]; extra?: ModelKey[]; disabled: boolean; onChange: (v: ModelKey) => void; children?: React.ReactNode }) {
  // Parakeet is opt-in: it never joins the "download … first" nag, its own radio says it in a title.
  const missing = MODEL_KEYS.filter((k) => !isInstalled(models, k));
  const keys = [...ALL_MODEL_KEYS, ...extra].filter((k) => isOffered(models, k));
  return (
    <fieldset className="mdef">
      <legend>{legend}</legend>
      {keys.map((k) => {
        const off = !isInstalled(models, k);
        const en = isEnglishOnly(k);
        return (
          <label className={`radio${off ? " off" : ""}`} key={k} title={off && en ? `Download ${MODELS[k].label} first` : undefined}>
            <input type="radio" name={name} checked={value === k} disabled={disabled || off} onChange={() => onChange(k)} />
            <span>
              {MODELS[k].label}
              {en && <span className="muted"> (English)</span>}
            </span>
          </label>
        );
      })}
      {missing.length > 0 && <span className="muted">download {missing.map((k) => MODELS[k].label).join(" and ")} first</span>}
      {children}
    </fieldset>
  );
}

/** #57d: with Parakeet as Final, `Other languages use [Large-v3 ▾]` (`parakeet_fallback_model`). */
function FallbackPick({ value, models, disabled, onChange }: { value: FallbackKey; models: ModelView[]; disabled: boolean; onChange: (v: FallbackKey) => void }) {
  const uid = useId();
  return (
    <span className="p57-fb">
      <label htmlFor={`${uid}-fb`}>Other languages use</label>
      <select id={`${uid}-fb`} className="sel" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as FallbackKey)}>
        {/* Cohere only where the worker offers it (never on a Mac), or when already saved so the select never lies. */}
        {FALLBACK_KEYS.filter((k) => k !== COHERE || k === value || isOffered(models, k)).map((k) => (
          <option key={k} value={k} disabled={!isInstalled(models, k) && k !== value}>
            {k === COHERE ? "Cohere Transcribe 2 (best for Arabic)" : MODELS[k].label}{isInstalled(models, k) ? "" : " · not downloaded"}
          </option>
        ))}
      </select>
      <span>· Auto picks Parakeet only when it's clearly English</span>
    </span>
  );
}

/** Transcribe header: Model select after Worker. "" = the default for final transcripts. */
export function ModelSelect({
  value,
  onChange,
  disabled,
  wide,
  worker,
  language = "auto",
  translate = false,
  describedBy,
}: {
  value: string;
  onChange: (v: string) => void;
  disabled?: boolean;
  wide?: boolean;
  /** #68: the worker the job goes to; Turbo · Arabic dialects is offered only when it lists the row and has it. */
  worker?: WorkerInfo | null;
  /** #68: the job's language (Auto = Arabic on this model, with a hint) and task (it can't translate). */
  language?: Lang | string;
  translate?: boolean;
  /** The id of the note the parent shows under the controls (the Auto hint or the reason it can't run). */
  describedBy?: string;
}) {
  const settings = useStore((s) => s.settings);
  const models = useWorkerModels();
  const uid = useId();
  const def = MODELS[settings?.final_model ?? "turbo"] ?? MODELS.turbo;
  const arOn = turboArJobUsable(worker);
  const ar = turboArPick(language, translate);
  const arPicked = arOn && value === TURBO_AR;
  const whisperOptions = (
    <>
      <option value="turbo" disabled={!isInstalled(models, "turbo")}>Turbo (fast){isInstalled(models, "turbo") ? "" : " · not downloaded"}</option>
      <option value="large-v3" disabled={!isInstalled(models, "large-v3")}>Large-v3 (more accurate){isInstalled(models, "large-v3") ? "" : " · not downloaded"}</option>
    </>
  );
  const pk = isOffered(models, PARAKEET);
  const co = isOffered(models, COHERE);
  return (
    <label className={`wsel${wide ? " wide" : ""}`} htmlFor={`${uid}-m`}>
      <span className="lab">Model</span>
      <select
        id={`${uid}-m`}
        className="sel"
        value={value}
        disabled={disabled}
        title="This model runs the job; a switch reloads the GPU model (a few seconds)."
        aria-describedby={describedBy}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">Default · {def.label}</option>
        {pk || arOn || co ? (
          <>
            {/* #57c / #68: grouped by what each model can read; greyed options keep their reason in words */}
            <optgroup label="Any language">{whisperOptions}</optgroup>
            {pk && (
              <optgroup label="English only">
                <option value={PARAKEET} disabled={!isInstalled(models, PARAKEET)}>
                  Parakeet v2 (English only){isInstalled(models, PARAKEET) ? "" : " · not downloaded"}
                </option>
              </optgroup>
            )}
            {arOn && (
              <optgroup label="Arabic only">
                {/* a picked option stays selectable so the reason under it stays visible */}
                <option value={TURBO_AR} disabled={!!ar.off && value !== TURBO_AR}>
                  {TURBO_AR_SHORT} (Arabic only){ar.off ? ` · ${ar.off}` : ""}
                </option>
              </optgroup>
            )}
            {co && (
              <optgroup label="Recordings only">
                <option value={COHERE} disabled={!isInstalled(models, COHERE)}>
                  {MODELS[COHERE].label} (recordings){isInstalled(models, COHERE) ? "" : " · not downloaded"}
                </option>
              </optgroup>
            )}
          </>
        ) : (
          whisperOptions
        )}
      </select>
      {/* the option already says "(Arabic only)" to a screen reader; the chip is the visual cue */}
      {arPicked && <span className="ktag p68-ar p68-mchip" aria-hidden="true">Arabic only</span>}
    </label>
  );
}

/**
 * Recorder options panel (change 25 layout): "Live model  [Turbo | Large-v3 | Parakeet v2 | Cohere]" with the measured
 * delay as hint. #57f: Parakeet is offered only when the worker has it, and only enabled with English — any
 * other language puts Live on Turbo (`liveModelFor`), so the pressed button is what will really run.
 */
export function LiveModelSeg({ labelledBy, language = "auto", hintId }: { labelledBy?: string; language?: Lang; hintId?: string }) {
  const { liveOn, liveModel, setLiveModel, active } = useRecorderCtx();
  const models = useWorkerModels();
  if (!liveOn) return null;
  const runs = liveModelFor(liveModel, language);
  const keys = [...ALL_MODEL_KEYS, COHERE].filter((k) => isOffered(models, k));
  return (
    <div className="seg sm" role="group" aria-labelledby={labelledBy} aria-label={labelledBy ? undefined : "Live model"}>
      {keys.map((k) => {
        const missing = !isInstalled(models, k);
        const notEn = isEnglishOnly(k) && language !== "en";
        const off = missing || notEn;
        const title = missing
          ? `Download ${MODELS[k].label} first (System → Models)`
          : notEn
            ? `Set the language to English to use ${MODELS[k].label} live`
            : active
              ? "Applies to the next recording"
              : undefined;
        return (
          <button key={k} type="button" aria-pressed={runs === k} disabled={off || active} title={title} aria-describedby={notEn && !missing ? hintId : undefined} onClick={() => setLiveModel(k)}>
            {MODELS[k].label}
          </button>
        );
      })}
    </div>
  );
}

/** #57f: the Parakeet line under the Live model hint (null when Parakeet isn't offered or can't run). */
export function parakeetLiveHint(models: ModelView[], language: Lang, liveModel: ModelKey): string | null {
  if (!isOffered(models, PARAKEET) || !isInstalled(models, PARAKEET)) return null;
  if (language !== "en") return "Parakeet v2: set the language to English to use it live";
  return liveModel === PARAKEET ? "Parakeet v2: English only, shortest delay · switching the language back to Auto or Arabic puts Live on Turbo" : null;
}

/**
 * 31b: hint under the Live model switch. Measured delays come from `saveLiveDelay` / the worker's
 * `live_delay_sec`; before anything is measured the words stay qualitative; a missing Large-v3 points at the
 * download instead of promising text it can't produce — keeping a measured Turbo number when there is one.
 */
export function liveModelHint(models: ModelView[]): string {
  const large = models.find((m) => m.key === "large-v3");
  const turbo = models.find((m) => m.key === "turbo");
  const turboDelay = turbo ? readLiveDelay(turbo.key, turbo.live_delay_sec) : null;
  if (!large?.installed) {
    const tip = `download Large-v3 (${modelGb(large?.size_bytes ?? MODELS["large-v3"].size)}) in System → Models`;
    return turboDelay != null
      ? `Turbo ~${Math.max(1, Math.round(turboDelay))} s behind · ${tip}`
      : `Turbo: shortest delay · ${tip}`;
  }
  const measured = models
    .map((m) => {
      const d = readLiveDelay(m.key, m.live_delay_sec);
      return d != null ? `${m.meta.label} ~${Math.max(1, Math.round(d))} s behind` : null;
    })
    .filter(Boolean) as string[];
  if (measured.length) return `${measured.join(" · ")} (measured)`;
  return "Turbo: shortest delay · Large-v3: better text, more delay";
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
