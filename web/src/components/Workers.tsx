import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import { loadHealth, loadWorkers, setRouting, setSettings, setWorkers, useStore } from "../api/store";
import type { Routing, WorkerInfo, WorkerKind, WorkerTest } from "../api/types";
import { fmtLeft, fmtProgressBytes, relTime } from "../lib/format";
import { modelState, shortModelId, useDownloadLeft } from "../lib/modelState";
import { downloadWorker, managedDefault, managedWorker, MODELS, missingModel, modelGb, setupMissing, shownWorkers, useRateLeft, useWorkerModels, type ModelNeed } from "../lib/models";
import { dashboardAccess, newTab, openInNewTab } from "../lib/dashboard";
import { isLinux, machineNoun, useHostPlatform, type HostPlatform } from "../lib/platform";
import { rowState, workerState, type StateView } from "../lib/health";
import { MenuButton } from "./ExportBar";
import { StatusChip } from "./StatusChip";
import { WorkerDetails } from "./WorkerDetails";
import { SysError, SkeletonRows } from "./SysStates";
import { useTileReport } from "./SystemLayout";
import { Icon } from "./Icons";
import { AddButton } from "./Buttons";
import { testText, WorkerForm } from "./WorkerForm";
import { WorkerSetup } from "./WorkerSetup";
import { CloudBadge, CloudIcon, PrivacyNote } from "./Cloud";
import { CloudWorkerForm } from "./CloudWorkerForm";
import { cloudOptionNote, cloudPriceLine, cloudState, cloudTestText, cloudUsable, fmtClockAt, isCloud, PROVIDER_HOST, providerLabel, providerOf } from "../lib/cloud";

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));
export const KIND_TAG: Record<WorkerKind, string> = { native: "native MLX", openai_compatible: "OpenAI-compatible", cloud: "cloud" };
const usableWorker = (w: WorkerInfo) => w.enabled && (w.status === "ready" || w.status === "busy");
/** "This Mac" / "This machine" (never a hard-coded Mac name on Linux). */
const Noun = (p: HostPlatform) => { const n = machineNoun(p); return n[0].toUpperCase() + n.slice(1); };

/** The system default worker. P6: never a cloud row (a cloud worker can't be the default). */
export function defaultWorker(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  const local = (list ?? []).filter((w) => !isCloud(w));
  return local.find((w) => w.is_default) ?? local[0] ?? null;
}

/**
 * P6 (#67b/#67c3): the cloud worker new uploads, recordings and links use when none is picked; null = the local
 * default. It is returned even when its key is missing or rejected (review W6): the server then refuses new jobs
 * (409 cloud_no_key), so the screens must say so — check `cloudUsable` before treating it as a working default.
 */
export function jobDefaultCloud(list: WorkerInfo[] | null | undefined, id: string | null | undefined): WorkerInfo | null {
  if (!id) return null;
  const w = (list ?? []).find((x) => x.id === id);
  return w && isCloud(w) && w.enabled ? w : null;
}

// ---------------------------------------------------------------- model missing / download
function useStartDownload(explicit?: WorkerInfo | null) {
  const workers = useStore((s) => s.workers);
  const h = useStore((s) => s.health);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  // Health (model_present / suggested / download) describes the DEFAULT worker, so the download goes there too.
  // (QA 2026-10-21: it used to target the builtin "This Mac" even when another native worker was the default.)
  // 31d: a worker that manages its own models (the CUDA worker) serves the same /download, so it is a target too.
  // The 31d banner passes its own worker; otherwise the default one that can take a download (never a disabled row).
  const target = explicit === undefined ? downloadWorker(workers) : explicit;
  const modelId = h?.worker.suggested?.model_id ?? h?.worker.model_id ?? null;
  const start = async (id: string | null = modelId) => {
    if (!target || !id) return setErr("No worker or suggested model to download.");
    setBusy(true);
    setErr(null);
    try {
      await api.downloadModel(target.id, id);
      loadHealth();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const cancel = async () => {
    if (!target) return;
    setBusy(true);
    setErr(null);
    try {
      await api.cancelDownload(target.id);
      loadHealth();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return { start, cancel, busy, err, target, canStart: !!target && !!modelId };
}

/**
 * Transcribe page banner (and the System worker row uses the same states).
 * Mac (native worker): the change-11 banner, unchanged. 31d: the banner belongs to the WORKER, not the platform —
 * only a model-managing default (the CUDA worker) gets the "Large-v3 isn't downloaded" copy, so a plain
 * OpenAI-compatible server or a remote Mac worker never shows a Download button that can't work.
 */
export function ModelBanner({ inline = false, worker }: { inline?: boolean; worker?: WorkerInfo }) {
  const platform = useHostPlatform();
  const workers = useStore((s) => s.workers);
  const models = useWorkerModels();
  const settings = useStore((s) => s.settings);
  // `unknown` (the host helper hasn't answered yet) keeps the Mac copy — see lib/platform.ts.
  const owner = worker ? managedWorker(worker) : isLinux(platform) ? managedDefault(workers) : null;
  if (owner) {
    const need = missingModel(models, settings);
    return need.kind === "none" ? null : <MissingModelBanner need={need} worker={owner} inline={inline} />;
  }
  // A row-level banner only belongs to a native worker; a disabled row or a plain server shows none.
  if (worker && !(worker.enabled && worker.kind === "native")) return null;
  return <MacModelBanner inline={inline} />;
}

/** 31d: the CUDA worker's one missing model — `Large-v3 isn't downloaded on this machine`, with progress. */
function MissingModelBanner({ need, inline, worker }: { need: Exclude<ModelNeed, { kind: "none" }>; inline: boolean; worker: WorkerInfo }) {
  const dl = useStartDownload(worker);
  const running = need.kind === "downloading" ? need.model.download : null;
  const total = need.kind === "downloading" ? need.total : need.model.size_bytes;
  const left = useRateLeft(running, total);
  const label = need.model.meta.label;
  const other = need.other.meta.label;
  if (need.kind === "downloading") {
    return (
      <div className={inline ? "wsub dl" : "mbanner dl"} role="status" aria-live="polite">
        {!inline && <span className="mic2"><Icon name="dl" /></span>}
        <div className="mt">
          <b>Downloading {label}</b>
          <span className="mono">{need.pct}% · {fmtProgressBytes(need.bytes, need.total)}{left != null ? ` · ${fmtLeft(left)}` : ""}</span>
          <div className="pbar" role="progressbar" aria-label={`${label} download`} aria-valuenow={need.pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${need.pct}%` }} /></div>
          {dl.err && <span className="merr" role="alert">{dl.err}</span>}
        </div>
        <button type="button" className="btn sm" disabled={dl.busy} onClick={dl.cancel}>{dl.busy ? "Cancelling…" : "Cancel"}</button>
      </div>
    );
  }
  const title =
    need.kind === "failed" ? `${label} download failed`
      : need.kind === "cancelled" ? `${label} download cancelled`
        : `${label} isn't downloaded on this machine`;
  const sub =
    need.kind === "failed" ? `${need.error.replace(/[.\s]+$/, "")}. ${other} keeps working.`
      : need.kind === "cancelled" ? `Nothing was installed. ${other} keeps working.`
        : inline ? `${other} keeps working · ${modelGb(need.model.size_bytes)}`
          : `${other} keeps working until it's here — ${modelGb(need.model.size_bytes)}.`;
  const action = need.kind === "failed" ? "Retry download" : need.kind === "cancelled" ? `Download ${label} again` : `Download ${label}`;
  return (
    <div className={inline ? "wsub" : "mbanner"} role="status">
      {!inline && <span className="mic2" aria-hidden="true">!</span>}
      <div className="mt">
        <b>{title}</b>
        <span>{sub}</span>
        {dl.err && <span className="merr" role="alert">{dl.err}</span>}
      </div>
      <span className="mbtns">
        <button type="button" className="btn sm primary" disabled={dl.busy || !dl.target} onClick={() => dl.start(need.model.model_id)}>
          {dl.busy ? <span className="spin" aria-hidden="true" /> : <Icon name="dl" />}
          {action}
        </button>
      </span>
    </div>
  );
}

/** Native (Mac) worker: what change 11 reviewed — its model is missing, so offer Turbo and Large-v3. */
function MacModelBanner({ inline = false }: { inline?: boolean }) {
  const ms = modelState(useStore((s) => s.health));
  const left = useDownloadLeft();
  const dl = useStartDownload();
  const views = useWorkerModels();
  // The worker's own id (MLX repo on the Mac, "large-v3" on the CUDA worker) when it reports the model.
  const modelIdOf = (k: "turbo" | "large-v3") => views.find((m) => m.key === k)?.model_id ?? MODELS[k].repo;
  const modelId = useStore((s) => s.health?.worker.suggested?.model_id ?? s.health?.worker.model_id ?? "");
  if (ms.kind === "ok") return null;
  if (ms.kind === "downloading") {
    const name = shortModelId(modelId);
    return (
      <div className={inline ? "wsub dl" : "mbanner dl"} role="status" aria-live="polite">
        {!inline && <span className="mic2"><Icon name="dl" /></span>}
        <div className="mt">
          <b>Downloading {name || "model"}</b>
          <span className="mono">{ms.pct}% · {fmtProgressBytes(ms.bytes, ms.total)}{left != null ? ` · ${fmtLeft(left)}` : ""}</span>
          <div className="pbar" role="progressbar" aria-label="Model download" aria-valuenow={ms.pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${ms.pct}%` }} /></div>
          {dl.err && <span className="merr" role="alert">{dl.err}</span>}
        </div>
        <button type="button" className="btn sm" disabled={dl.busy} onClick={dl.cancel}>{dl.busy ? "Cancelling…" : "Cancel"}</button>
      </div>
    );
  }
  return (
    <div className={inline ? "wsub" : "mbanner"} role="status">
      {!inline && <span className="mic2" aria-hidden="true">!</span>}
      <div className="mt">
        <b>{ms.cancelled ? "Download cancelled" : "Model not downloaded"}</b>
        {/* P3.7: both models, Turbo recommended (also used for Live by default), Large-v3 optional. */}
        <span className="mopts">
          <span className="mo"><code>{MODELS.turbo.name}</code> <span className="tag">recommended</span> {((ms.suggested?.size_bytes ?? MODELS.turbo.size) / 1e9).toFixed(1)} GB · fast · used for Live</span>
          <span className="mo"><code>{MODELS["large-v3"].name}</code> {(MODELS["large-v3"].size / 1e9).toFixed(1)} GB · more accurate, slower <span className="muted">· optional</span></span>
          {ms.suggested?.reason && <span className="muted">why: {ms.suggested.reason}</span>}
        </span>
        {(ms.error || dl.err) && <span className="merr" role="alert">{dl.err ?? `last download failed: ${ms.error}`}</span>}
      </div>
      <span className="mbtns">
        <button type="button" className="btn sm primary" disabled={dl.busy || !dl.canStart} onClick={() => dl.start()}>
          {dl.busy ? <span className="spin" aria-hidden="true" /> : <Icon name="dl" />}
          {ms.error ? "Retry Turbo" : ms.cancelled ? "Download Turbo again" : "Download Turbo"}
        </button>
        {!inline && (
          <button type="button" className="btn sm" disabled={dl.busy || !dl.canStart} onClick={() => dl.start(modelIdOf("large-v3"))}>Download Large-v3</button>
        )}
      </span>
    </div>
  );
}

// ---------------------------------------------------------------- Transcribe: worker select
export function WorkerSelect({ value, onChange, disabled }: { value: string; onChange: (id: string) => void; disabled?: boolean }) {
  const workers = useStore((s) => s.workers);
  const linux = isLinux(useHostPlatform());
  const uid = useId();
  // On Linux there is no native MLX worker: the builtin "This Mac" row is Mac-only, so neither the
  // default label nor the option list may offer it (the CUDA worker is the machine).
  const jobDefault = useStore((s) => s.settings?.job_default_worker ?? null);
  const shown = shownWorkers(workers, linux);
  if (shown.length === 0) return null;
  const def = defaultWorker(shown);
  // 67c3: the cloud row new transcriptions use when none is picked (else the local default).
  const cloudDef = jobDefaultCloud(shown, jobDefault);
  const note = (w: WorkerInfo) =>
    isCloud(w) ? cloudOptionNote(w)
      : w.status === "offline" ? " (offline)" : w.status === "model_missing" ? " (model missing)" : w.status === "auth_failed" ? " (auth failed)" : w.status === "busy" ? " (busy)" : "";
  const on = shown.filter((w) => w.enabled);
  const local = on.filter((w) => !isCloud(w));
  const cloud = on.filter(isCloud);
  const opt = (w: WorkerInfo) =>
    isCloud(w) ? (
      // 67c1: a rejected / keyless cloud row stays visible but can't be picked, with its reason in words.
      <option key={w.id} value={w.id} disabled={!cloudUsable(w)}>
        {providerLabel(providerOf(w))} · {w.model}{w.name !== providerLabel(providerOf(w)) ? ` (${w.name})` : ""}{note(w)}
      </option>
    ) : (
      <option key={w.id} value={w.id} disabled={!usableWorker(w)}>
        {w.name}{note(w)}
      </option>
    );
  const defLabel = cloudDef ? `Default · ${cloudDef.name} (cloud${cloudUsable(cloudDef) ? "" : `, ${cloudOptionNote(cloudDef).trim().replace(/[()]/g, "")}`})` : `Default · ${def?.name ?? "—"}`;
  return (
    <label className="wsel" htmlFor={`${uid}-w`}>
      <span className="lab">Worker</span>
      <select id={`${uid}-w`} className="sel" aria-label="Worker" value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="" title={cloudDef ? `${cloudDef.name} (cloud)` : def ? `${def.name}${note(def)}` : undefined}>{defLabel}</option>
        {cloud.length ? (
          <>
            {/* 67c1: native optgroups — keyboard, screen reader and the phone picker all keep working. */}
            <optgroup label="Local">{local.map(opt)}</optgroup>
            <optgroup label="Cloud — audio leaves this machine">{cloud.map(opt)}</optgroup>
          </>
        ) : (
          local.map(opt)
        )}
      </select>
    </label>
  );
}

// ---------------------------------------------------------------- System: Workers card
/**
 * #71-3: a row's state in the System words. The default (non-cloud) row says what the Workers tile and This machine
 * say (`workerState`); any other row its own status (`rowState`). A builtin native row without its environment is
 * "Not set up" either way.
 */
function useStateOf(w: WorkerInfo | null): StateView | null {
  const h = useStore((s) => s.health);
  const host = useStore((s) => s.host);
  const workers = useStore((s) => s.workers);
  const jobs = useStore((s) => s.jobs);
  const settings = useStore((s) => s.settings);
  if (!w) return h ? workerState(h, host, workers, jobs, settings) : null;
  if (w.is_default && !isCloud(w) && h) return workerState(h, host, workers, jobs, settings);
  if ((w.builtin && w.kind === "native" && setupMissing(h)) || w.status === "not_set_up") return { tone: "warn", word: "Not set up" };
  return rowState(w, jobs);
}

// ---------------------------------------------------------------- System: a cloud row (#67b1–b3)
function CloudStatus({ w }: { w: WorkerInfo }) {
  const st = cloudState(w);
  const at = w.cloud?.last_test_at;
  const until = w.cloud?.rate_limited_until;
  // #71-3: the cloud words stay (#67), capitalised, in the one System chip.
  const { tone, word } = rowState(w);
  const sub =
    st === "ready" ? (at ? `tested ${relTime(new Date(at * 1000).toISOString())}` : "")
      : st === "untested" ? "press Test — free, no audio"
        : st === "rate_limited" ? (until ? `until ${fmtClockAt(until)} · jobs wait` : "jobs wait")
          : st === "auth_failed" ? "update the key · Edit"
            : st === "no_key" ? "add a key · Edit"
              : "jobs wait · Test to check";
  return (
    <div className="wst" aria-live="polite">
      <StatusChip tone={tone} word={word} />
      {sub && <small>{sub}</small>}
    </div>
  );
}

interface RowProps {
  w: WorkerInfo;
  fresh?: boolean;
  /** #69a: the worker is gone on the server; the row stays only while its Edit form is open. */
  removed?: boolean;
  onEditing?: (id: string, on: boolean) => void;
}

/** A row's Edit state, reported up so a worker removed elsewhere keeps its open form (#69a). */
function useEditing(id: string, onEditing?: (id: string, on: boolean) => void) {
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    onEditing?.(id, editing);
  }, [id, editing, onEditing]);
  useEffect(() => () => onEditing?.(id, false), [id, onEditing]);
  return [editing, setEditing] as const;
}

function CloudRow({ w, fresh, removed = false, onEditing }: RowProps) {
  const [editing, setEditing] = useEditing(w.id, onEditing);
  const [test, setTest] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState<"" | "test" | "remove" | "switch">("");
  const [err, setErr] = useState<string | null>(null);
  const jobDefault = useStore((s) => s.settings?.job_default_worker ?? null);
  const prov = providerOf(w) ?? "groq";
  const P = providerLabel(prov);
  const platform = useHostPlatform();
  const localDefaultName = defaultWorker(useStore((s) => s.workers))?.name ?? Noun(platform);
  const st = cloudState(w);
  const on = jobDefault === w.id;
  const usable = cloudUsable(w);
  const price = cloudPriceLine(w);
  const uid = useId();
  async function run(what: typeof busy, fn: () => Promise<void>) {
    setBusy(what);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  }
  // 67b2: one cloud row at a time — the setting names one worker, so turning this on moves it from another row.
  const toggle = () =>
    run("switch", async () => {
      setSettings(await api.saveSettings({ job_default_worker: on ? null : w.id }));
    });
  return (
    <li className={["cl-row", editing ? "editing" : "", fresh ? "fresh" : ""].filter(Boolean).join(" ")}>
      <div className="wrow">
        <div className="wname">
          <b>{w.name}</b>
          <CloudBadge />
          <small>{PROVIDER_HOST[prov]} · {w.model}</small>
          {w.has_token ? (
            <span className="kst on"><span className="dot" />Key saved <code>{w.token_hint ?? "••••"}</code></span>
          ) : (
            <span className="kst off"><span className="dot" />No key</span>
          )}
        </div>
        <CloudStatus w={w} />
        <div className="wdev cl-price">{price.price}<small>{price.sub}</small></div>
        <span className="cl-defcol" title="A cloud service can't be the system default">
          <span aria-hidden="true">—</span>
          <span className="sr">A cloud service can't be the system default</span>
        </span>
        <div className="pacts">
          <button
            type="button"
            className="btn sm"
            disabled={removed || busy === "test"}
            onClick={() =>
              run("test", async () => {
                setTest(cloudTestText(await api.testWorker(w.id), prov));
                loadWorkers(true);
              })
            }
          >
            {busy === "test" && <span className="spin" aria-hidden="true" />}Test
          </button>
          <button type="button" className="btn sm ghost" disabled={removed} aria-expanded={editing} onClick={() => setEditing((e) => !e)} style={editing ? { color: "var(--primary)" } : undefined}>Edit</button>
          <button
            type="button"
            className="btn sm ghost danger"
            disabled={removed || busy === "remove"}
            onClick={() => {
              if (!confirm(on ? `Remove ${w.name}? New transcriptions go to ${localDefaultName} again.` : `Remove ${w.name}?`)) return;
              run("remove", async () => {
                await api.removeWorker(w.id);
                setEditing(false); // W4: removed here, not elsewhere — the form just closes (and no ghost row)
                onEditing?.(w.id, false);
                setWorkers((l) => l.filter((x) => x.id !== w.id));
                if (on) setSettings(await api.settings());
              });
            }}
          >
            Remove
          </button>
        </div>
      </div>
      <div className="cl-rsub">
        <PrivacyNote provider={P} />
        <button
          type="button"
          role="switch"
          aria-checked={on}
          className={`lswitch${on ? " on" : ""}`}
          // A keyless / rejected row can't be turned on; one that is on can always be turned off.
          disabled={removed || busy === "switch" || (!on && !usable)}
          aria-describedby={`${uid}-sws`}
          title={!on && !usable ? "Needs a working key first" : undefined}
          onClick={toggle}
        >
          <span className="ltrack" aria-hidden="true"><i /></span>
          <span className="cl-swl">
            <span className="cl-sw-l">Default for new transcriptions</span>
            <span className="cl-sw-s" id={`${uid}-sws`}>{!on && !usable ? "needs a working key first" : "uploads, recordings and links"}</span>
          </span>
        </button>
      </div>
      {st === "auth_failed" && !test && <div className="perr" role="alert">✗ {P} rejected the API key. Edit to paste a new one.</div>}
      {test && <div className={test.ok ? "wtest" : "perr"} role={test.ok ? "status" : "alert"}>{test.text}</div>}
      {err && <div className="perr" role="alert">{err}</div>}
      {editing && (
        <div className="padd" style={{ paddingTop: 0 }}>
          <CloudWorkerForm initial={w} cancelLabel="Cancel" removed={removed} onDone={() => setEditing(false)} />
        </div>
      )}
    </li>
  );
}

/** 67b2: who uses what, once a cloud row is the default for new transcriptions. */
function CloudUses({ w, platform }: { w: WorkerInfo; platform: HostPlatform }) {
  const ok = cloudUsable(w);
  return (
    <div className="cl-uses" role="note">
      <span><CloudIcon /> <b>New transcriptions:</b> {w.name} (cloud)</span>
      {!ok && <span className="cl-bad">{cloudState(w) === "no_key" ? "It has no key" : "Its key was rejected"}: new transcriptions are refused until you fix the key or turn the switch off.</span>}
      <span><b>Live, dictation, Home Assistant, MCP and the API:</b> {Noun(platform)}</span>
    </div>
  );
}

function WorkerRow({ w, fresh, removed = false, onEditing }: RowProps) {
  const [editing, setEditing] = useEditing(w.id, onEditing);
  const [test, setTest] = useState<WorkerTest | null>(null);
  const [busy, setBusy] = useState<"" | "test" | "default" | "remove" | "dash">("");
  const [err, setErr] = useState<string | null>(null);
  // A blocked popup leaves the one-time link here, so the owner can still use it within its minute. It is the only
  // place a ticket is ever put in the page, and it is dropped as soon as it is followed.
  const [dashLink, setDashLink] = useState<{ url: string; sec: number } | null>(null);
  const uid = useId();
  const ms = modelState(useStore((s) => s.health));                          // health = the default worker
  const settings = useStore((s) => s.settings);
  const platform = useHostPlatform();
  const state = useStateOf(w)!;
  // #71-5: the default (non-cloud) worker's details open inline under its row; health describes only that worker.
  const hasDetails = w.is_default && !isCloud(w) && !removed;
  const [details, setDetails] = useState(false);
  const views = useWorkerModels();
  // 31d: native workers show the banner when health says their model is missing; a model-managing worker
  // (the CUDA worker) when the configured model isn't installed.
  const needBanner = w.kind === "native" ? ms.kind !== "ok" : missingModel(views, settings).kind !== "none";
  const showModel = w.is_default && (w.kind === "native" || !!w.models_capable) && needBanner;

  async function run(what: typeof busy, fn: () => Promise<void>) {
    setBusy(what);
    setErr(null);
    try {
      await fn();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  }
  const latency = test?.ok && test.latency_ms != null ? test.latency_ms : w.latency_ms;
  const noSetup = useStore((s) => w.builtin && w.kind === "native" && setupMissing(s.health)) || w.status === "not_set_up";
  const own = noSetup ? "run make setup-worker" : w.status === "offline" || w.status === "auth_failed" ? (w.last_seen_at ? `last seen ${relTime(w.last_seen_at)}` : "never seen") : latency != null ? `${Math.round(latency)} ms` : "";
  // #71-3: "Ready" + "model unloaded · loads on the next job · 7 ms" on the default row; the running file when busy.
  const sub = [state.sub, own].filter((x): x is string => !!x);
  const dev = noSetup ? `${w.device ?? machineNoun(platform)} · worker env not installed` : showModel && w.kind === "native" ? `${w.device ?? machineNoun(platform)} · ${ms.kind === "downloading" ? "downloading model" : "model not downloaded"}` : w.model_line ?? ([w.device, w.model].filter(Boolean).join(" · ") || "—");
  const dash = dashboardAccess(w);

  /**
   * Owner decision 2026-10-27: the worker's own statistics page, without ever handling its token. The tab is taken
   * inside the click (an empty one — a popup opened after the `await` gets blocked), then pointed at the one-time
   * link. A refusal closes that tab again and shows the server's sentence; a blocked popup offers the link once.
   */
  async function openDashboard() {
    if (!dash.ok) return;
    const tab = newTab();
    setBusy("dash");
    setErr(null);
    setDashLink(null);
    try {
      const t = await api.workerDashboardTicket(w.id);
      if (!openInNewTab(tab, t.dashboard_url)) setDashLink({ url: t.dashboard_url, sec: t.expires_in });
    } catch (e) {
      try {
        tab?.close();
      } catch {
        /* already gone */
      }
      setErr(errText(e));
    } finally {
      setBusy("");
    }
  }

  return (
    <li className={[editing ? "editing" : "", fresh ? "fresh" : "", hasDetails && details ? "wopen" : ""].filter(Boolean).join(" ") || undefined}>
      <div className="wrow">
        <div className="wname">
          <b>{w.name}</b>
          <span className="ktag">{KIND_TAG[w.kind]}</span>
          <small title={w.url}>{w.url}</small>
          {/* #71-6: the token sits under the URL */}
          {w.has_token ? (
            <span className="kst on"><span className="dot" />{w.kind === "native" ? "Token" : "Key"} saved <code>{w.token_hint ?? "••••"}</code></span>
          ) : (
            <span className="kst off"><span className="dot" />No auth</span>
          )}
        </div>
        <div className="wst" aria-live="polite">
          <StatusChip tone={state.tone} word={state.word} />
          {/* .dots: a wrapped line never ends on "Host helper offline ·" nor starts on "· never seen". */}
          {sub.length > 0 && <small className="dots">{sub.map((x) => <span key={x}>{x}</span>)}</small>}
        </div>
        <div className="wdev">{dev}</div>
        <label className="radio">
          <input
            type="radio"
            name="defwk"
            checked={w.is_default}
            disabled={removed || busy === "default" || !w.enabled}
            onChange={() =>
              run("default", async () => {
                await api.updateWorker(w.id, { is_default: true });
                setWorkers((l) => l.map((x) => ({ ...x, is_default: x.id === w.id })));
                loadWorkers(true);
              })
            }
          />
          <span>Default</span>
        </label>
        <div className="pacts">
          {hasDetails && (
            <button type="button" className="btn sm wexp" aria-expanded={details} aria-controls={`${uid}-det`} onClick={() => setDetails((d) => !d)}>
              {details ? "Hide details" : "Details"} <span aria-hidden="true">{details ? "▴" : "▾"}</span>
            </button>
          )}
          <button type="button" className="btn sm" disabled={removed || busy === "test"} onClick={() => run("test", async () => setTest(await api.testWorker(w.id)))}>
            {busy === "test" && <span className="spin" aria-hidden="true" />}Test
          </button>
          <button type="button" className="btn sm ghost" disabled={removed} aria-expanded={editing} onClick={() => setEditing((e) => !e)} style={editing ? { color: "var(--primary)" } : undefined}>Edit</button>
          {!w.builtin && (
            <button
              type="button"
              className="btn sm ghost danger"
              disabled={removed || busy === "remove" || w.is_default}
              title={w.is_default ? "Make another worker the default first" : undefined}
              onClick={() => {
                if (!confirm(`Remove ${w.name}?`)) return;
                run("remove", async () => {
                  await api.removeWorker(w.id);
                  setEditing(false); // W4: removed here, not elsewhere — the form just closes (and no ghost row)
                onEditing?.(w.id, false);
                  setWorkers((l) => l.filter((x) => x.id !== w.id));
                });
              }}
            >
              Remove
            </button>
          )}
          {/* #71-6 (ruling 5): only Dashboard and its reason move into ⋯; Test, Edit and Remove stay. */}
          <MenuButton
            icon={busy === "dash" ? <span className="spin" aria-hidden="true" /> : null}
            label={<span aria-hidden="true">⋯</span>}
            chevron={false}
            ariaLabel={`More actions for ${w.name}`}
            title={`More actions for ${w.name}`}
            disabled={removed}
            items={[
              {
                key: "dash",
                label: "Dashboard",
                sub: dash.ok ? undefined : dash.why,
                disabled: !dash.ok || busy === "dash",
                onSelect: () => void openDashboard(),
              },
            ]}
          />
        </div>
      </div>
      {hasDetails && (
        <div className="wdet-wrap" id={`${uid}-det`} hidden={!details}>
          {details && <WorkerDetails worker={w} />}
        </div>
      )}
      {test && !test.ok && <div className="perr" role="alert">✗ {test.error || "unreachable"}</div>}
      {test?.ok && <div className="wtest" role="status">{testText(test)}{test.device ? ` · ${test.device}` : ""}</div>}
      {dashLink && (
        <p className="whint" role="status">
          Your browser blocked the new tab.{" "}
          <a href={dashLink.url} target="_blank" rel="noopener noreferrer" onClick={() => setDashLink(null)}>Open the worker dashboard</a>{" "}
          — the link works once, within {dashLink.sec < 120 ? `${dashLink.sec} seconds` : "a minute"}.
        </p>
      )}
      {err && <div className="perr" role="alert">{err}</div>}
      {showModel && <ModelBanner inline worker={w} />}
      {editing && (
        <div className="padd" style={{ paddingTop: 0 }}>
          <WorkerForm initial={w} existing removed={removed} onDone={() => setEditing(false)} />
        </div>
      )}
    </li>
  );
}

export function WorkersCard() {
  const workers = useStore((s) => s.workers);
  const host = useStore((s) => s.host);
  const routing = useStore((s) => s.routing);
  const error = useStore((s) => s.workersError);
  const published = useStore((s) => s.settings?.app_published);        // A76: the footer follows the real publish
  const passwordSet = useStore((s) => s.settings?.access_password_set === true);
  const platform: HostPlatform = host?.platform ?? "unknown";
  const linux = platform === "linux";
  // On Linux there is no native MLX worker: the builtin "This Mac" row is Mac-only noise. Same helper as
  // the System count chip (change 32a), so the list and the number cannot drift apart.
  const shown = shownWorkers(workers, linux);
  const hasCloud = shown.some(isCloud);
  const cloudDef = jobDefaultCloud(shown, useStore((s) => s.settings?.job_default_worker ?? null));
  const [adding, setAdding] = useState(false);
  const [fresh, setFresh] = useState<string | null>(null);
  // #69a: a worker removed elsewhere while its Edit form is open keeps its row (same key, so the form and your edits
  // stay) until the form is closed; the form says "Removed elsewhere" and turns Save off.
  const [editingIds, setEditingIds] = useState<ReadonlySet<string>>(new Set());
  const lastSeen = useRef<Record<string, WorkerInfo>>({});
  for (const w of shown) lastSeen.current[w.id] = w;
  const onEditing = useCallback((id: string, on: boolean) => {
    setEditingIds((cur) => {
      if (cur.has(id) === on) return cur;
      const next = new Set(cur);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);
  // #71: the Workers tile says what the default row says (same `useStateOf`), plus the count and its name.
  const def = workers?.find((w) => w.is_default) ?? null;
  const defState = useStateOf(def);
  useTileReport(
    "workers",
    workers == null
      ? error
        ? { tone: "bad", word: "Couldn't load" }
        : { loading: true }
      : { ...(defState && !defState.loading ? { tone: defState.tone, word: defState.word } : {}), value: `${shown.length} worker${shown.length === 1 ? "" : "s"} · default ${def?.name ?? "—"}` },
  );
  const ghosts = [...editingIds].filter((id) => !shown.some((w) => w.id === id) && lastSeen.current[id]).map((id) => lastSeen.current[id]);
  const onlyLocal = shown.length === 1 && ghosts.length === 0 && !isCloud(shown[0]);
  const [rErr, setRErr] = useState<string | null>(null);
  // 50d: a worker added by the wizard is proposed, never made default; its row is highlighted briefly.
  useEffect(() => {
    if (!fresh) return;
    const t = setTimeout(() => setFresh(null), 8000);
    return () => clearTimeout(t);
  }, [fresh]);
  const closeSetup = (freshId?: string) => {
    setAdding(false);
    if (freshId) setFresh(freshId);
    // After the dialog unmounts: a backdrop mousedown would otherwise leave focus on <body> (QA D1).
    setTimeout(() => document.getElementById("w50-add-worker")?.focus(), 0);
  };
  const setRoute = async (fallback: Routing["fallback"]) => {
    setRErr(null);
    const prev = routing;
    setRouting({ fallback });
    try {
      setRouting(await api.setRouting({ fallback }));
    } catch (e) {
      if (prev) setRouting(prev);
      setRErr(errText(e));
    }
  };
  return (
    <section className="card" aria-labelledby="h-wk" id="workers" style={{ gridColumn: "1 / -1" }}>
      <div className="ch">
        <h2 id="h-wk">Workers</h2>
        <span className="note left">which machine transcribes</span>
      </div>
      {!workers ? (
        error ? (
          <SysError onRetry={() => void loadWorkers(true)}>Couldn't load workers: {error}</SysError>
        ) : (
          <SkeletonRows rows={2} label="Loading workers…" />
        )
      ) : (
        <ul className="prov wlist">
          {/* One array, so a row that turns into a ghost keeps its key, its state and its open form. */}
          {[...shown.map((w) => ({ w, removed: false })), ...ghosts.map((w) => ({ w, removed: true }))].map(({ w, removed }) =>
            isCloud(w) ? (
              <CloudRow key={w.id} w={w} fresh={fresh === w.id} removed={removed} onEditing={onEditing} />
            ) : (
              <WorkerRow key={w.id} w={w} fresh={fresh === w.id} removed={removed} onEditing={onEditing} />
            ),
          )}
          {/* #71-11: with only the local worker listed, the Add row is the dashed empty pattern that says why a second one
              helps. One <li> either way, so an open setup dialog is never remounted when the new worker lands. */}
          <li className={onlyLocal ? "padd wempty" : "padd"}>
            {onlyLocal && (
              <>
                <b>Add another machine or a cloud service</b>
                <span className="sub">A second worker takes jobs when {machineNoun(platform)} is busy or offline.</span>
              </>
            )}
            <AddButton id="w50-add-worker" aria-expanded={adding} onClick={() => setAdding((a) => !a)}>Add worker</AddButton>
            {adding && <WorkerSetup onClose={closeSetup} />}
          </li>
          <li className="padd" style={{ borderBottom: 0 }}>
            <fieldset className="route">
              <legend>If the default is offline:</legend>
              <label className="radio"><input type="radio" name="route" checked={routing?.fallback === "wait"} onChange={() => setRoute("wait")} /><span>wait</span></label>
              <label className="radio"><input type="radio" name="route" checked={(routing?.fallback ?? "next_ready") === "next_ready"} onChange={() => setRoute("next_ready")} /><span>use the next ready worker</span>{hasCloud && <span className="cl-never"> · never a cloud service</span>}</label>
              {rErr && <span className="tres bad" role="alert">{rErr}</span>}
            </fieldset>
          </li>
        </ul>
      )}
      {cloudDef && <CloudUses w={cloudDef} platform={platform} />}
      <div className="foot">
        {published === "network"
          ? `This app is open on the network${passwordSet ? " (access password set)" : " with no password"}. Remote workers are reached from ${machineNoun(platform)}; use a token on the LAN.`
          : `The app stays on localhost. Remote workers are reached from ${machineNoun(platform)} only; use a token on the LAN.`}
      </div>
    </section>
  );
}
