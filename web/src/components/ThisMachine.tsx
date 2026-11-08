/**
 * Change 27a (decision 29): "This machine" card at the top of System.
 * The host helper (started by `make up`) detects this machine and runs an allowlisted action
 * (setup / start / stop / uninstall / start_gpu). While an action runs we poll it; when it ends,
 * workers, health and the host info are refreshed.
 */
import { useChange } from "../api/changes";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { loadHealth, loadHost, loadWorkers, useStore } from "../api/store";
import type { HostAction, HostActionKind, HostActionRef, HostInfo, WorkerInfo } from "../api/types";
import { fmtGB, relTime } from "../lib/format";
import { MODELS } from "../lib/models";
import { tildePath } from "./ExportBar";

export type HostView = "offline" | "detecting" | "busy" | "ready" | "stopped" | "missing" | "apponly" | "linux" | "error";

const RUNNING = (s: string | undefined) => s === "queued" || s === "running";
const ENDED = (s: string | undefined) => s === "done" || s === "failed" || s === "cancelled";

/** Which state the card shows (pure, unit-tested). `act` is the action this tab is polling, if any. */
export function hostView(h: HostInfo, act: HostActionRef | null): HostView {
  if (!h.helper.online) return "offline";
  if (h.platform === "unknown") return "detecting";
  if ((act && RUNNING(act.status)) || (!act && RUNNING(h.action?.status)) || h.worker.state === "setting_up") return "busy";
  if (h.platform === "linux") return h.worker.state === "error" ? "error" : "linux";
  switch (h.worker.state) {
    case "ready":
      return "ready";
    case "stopped":
      return "stopped";
    case "error":
      return "error";
    default:
      return h.mode === "app-only" ? "apponly" : "missing";
  }
}

/** Step progress: "step 2 of 4" and a percentage (a running step counts half). */
export function stepProgress(a: Pick<HostAction, "steps" | "status"> | null): { n: number; total: number; pct: number } {
  const steps = a?.steps ?? [];
  const total = steps.length;
  if (!total) return { n: 0, total: 0, pct: a?.status === "done" ? 100 : 4 };
  const done = steps.filter((s) => s.status === "done" || s.status === "skipped").length;
  const running = steps.some((s) => s.status === "running");
  const first = steps.findIndex((s) => s.status !== "done" && s.status !== "skipped");
  return { n: first < 0 ? total : first + 1, total, pct: Math.max(4, Math.round(((done + (running ? 0.5 : 0)) / total) * 100)) };
}

const machineNoun = (h: HostInfo) => (h.platform === "darwin" ? "this Mac" : "this machine");
function actionTitle(a: HostActionKind, h: HostInfo): string {
  const m = machineNoun(h);
  return {
    setup: `Setting up ${m} as a worker`,
    start: "Starting the worker",
    stop: "Stopping the worker",
    uninstall: `Removing the worker from ${m}`,
    start_gpu: "Starting the GPU worker",
    detect: `Detecting ${m}`,
  }[a];
}
const ACTION_NAME: Record<HostActionKind, string> = { detect: "Detection", setup: "Setup", start: "Start", stop: "Stop", uninstall: "Remove", start_gpu: "GPU worker start" };

function systemLine(h: HostInfo): string {
  const mem = h.memory_bytes ? `${fmtGB(h.memory_bytes, 0)} GB${h.platform === "linux" ? " RAM" : ""}` : null;
  if (h.platform === "unknown" && !h.os) return "not detected yet";
  const os = h.os || (h.platform === "darwin" ? "macOS" : "Linux");
  const hw = h.platform === "linux" ? h.gpu?.name ?? h.chip : h.chip;
  return [os, hw, mem].filter(Boolean).join(" · ");
}

const Ok = () => <span className="okc">✓</span>;

function Chips({ h, worker }: { h: HostInfo; worker: React.ReactNode }) {
  const models = h.models ?? [];
  return (
    <ul className="det" aria-label="Detected on this machine">
      <li><span className="dk">System</span><span>{systemLine(h)}</span></li>
      {h.platform === "unknown" ? null : h.platform === "darwin" ? (
        <li title={h.lmstudio.path ? tildePath(h.lmstudio.path) : undefined}>
          <span className="dk">LM Studio</span>
          {h.lmstudio.found ? <span className="okc">found ✓</span> : <span className="muted">not found</span>}
        </li>
      ) : (
        <li><span className="dk">Docker GPU</span>{h.gpu?.docker_gpu ? <Ok /> : <span className="muted">not available</span>}</li>
      )}
      {h.platform === "darwin" && <li>
        <span className="dk">Models</span>
        {models.length === 0 ? (
          <span className="muted">none downloaded</span>
        ) : (
          <span>
            {models.map((m, i) => (
              <span key={m.key}>
                {i > 0 && " · "}
                {MODELS[m.key]?.label ?? m.key} {m.installed ? <Ok /> : <span className="muted">not downloaded</span>}
              </span>
            ))}
          </span>
        )}
      </li>}
      <li className="wstate"><span className="dk">Worker</span>{worker}</li>
    </ul>
  );
}

function workerOf(h: HostInfo, workers: WorkerInfo[] | null): WorkerInfo | null {
  return (h.worker.worker_id && workers?.find((w) => w.id === h.worker.worker_id)) || null;
}

export function ThisMachineCard() {
  const host = useStore((s) => s.host);
  const status = useStore((s) => s.hostStatus);
  const hostError = useStore((s) => s.hostError);
  const workers = useStore((s) => s.workers);
  const [act, setAct] = useState<HostAction | null>(null);
  const [actId, setActId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);

  // Host info on open. #69: the 15 s refresh became events — the helper's own `host` event (online/offline, an
  // action) updates the store directly, and a worker or model change re-reads it here.
  useEffect(() => {
    void loadHost();
  }, []);
  useChange(["workers", "models"], loadHost, { enabled: !actId });

  // An action already running (another tab, or started before a reload): follow it.
  const running = host?.action && RUNNING(host.action.status) ? host.action.id : null;
  useEffect(() => {
    if (running && !actId) setActId(running);
  }, [running, actId]);

  // Poll the action until it ends; then refresh workers + health + host.
  useEffect(() => {
    if (!actId) return;
    let alive = true;
    let t: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const a = await api.hostActionStatus(actId);
        if (!alive) return;
        setAct(a);
        if (ENDED(a.status)) {
          setActId(null);
          void loadWorkers(true);
          void loadHealth();
          void loadHost();
          return;
        }
      } catch (e) {
        if (!alive) return;
        if (e instanceof ApiError && e.status === 404) {
          setActId(null);
          void loadHost();
          return;
        }
      }
      t = setTimeout(tick, 1000);
    };
    void tick();
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [actId]);

  if (status === "absent") return null; // older backend without the host helper API

  const run = async (action: HostActionKind, reuseEnv?: boolean) => {
    setErr(null);
    setBusy(true);
    setConfirm(false);
    try {
      const { id } = await api.hostAction(action, reuseEnv);
      setAct({ id, action, status: "queued", steps: [], error: null, log_tail: null });
      setActId(id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setErr("Another action is already running on this machine.");
      else if (e instanceof ApiError && e.status === 503) setErr("The host helper is offline. Run make up to enable it.");
      else setErr(e instanceof Error ? e.message : String(e));
      void loadHost();
    } finally {
      setBusy(false);
    }
  };
  const cancel = async () => {
    if (!actId) return;
    setBusy(true);
    try {
      await api.cancelHostAction(actId);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const head = (
    <div className="ch">
      <h2 id="h-hm">This machine</h2>
      <span className="note left">detected by the host helper</span>
    </div>
  );

  if (!host)
    return (
      <section className="card hmcard" aria-labelledby="h-hm" style={{ gridColumn: "1 / -1" }}>
        {head}
        <div className="hmb">
          {status === "error" ? (
            <div className="hma">
              <span className="muted" role="alert">Couldn't read this machine: {hostError}</span>
              <button type="button" className="btn sm" onClick={() => void loadHost()}>Try again</button>
            </div>
          ) : (
            <span className="muted" aria-busy="true">Checking this machine…</span>
          )}
        </div>
      </section>
    );

  // The action this tab polls wins; else the one the host reports.
  const live = act && !ENDED(act.status) ? act : null;
  const cur: HostActionRef | null = live ?? (host.action && RUNNING(host.action.status) ? host.action : null);
  const view = hostView(host, live);
  const curKind: HostActionKind = cur?.action ?? "setup";
  const w = workerOf(host, workers);
  const name = w?.name ?? (host.platform === "darwin" ? "This Mac" : "GPU worker");
  const isDefault = !!w?.is_default;
  const def = workers?.find((x) => x.is_default) ?? null;
  const mac = host.platform === "darwin";
  const m = machineNoun(host);

  const wstate = (() => {
    switch (view) {
      case "busy":
        return <span className="wsdot busy"><span className="dot" />{curKind === "uninstall" ? "Removing…" : curKind === "stop" ? "Stopping…" : curKind === "setup" ? "Setting up…" : "Starting…"}</span>;
      case "ready":
        return <span className="wsdot ok"><span className="dot" />{name} · ready{isDefault ? " · default" : ""}</span>;
      case "linux":
        // This machine's GPU is reached through the CUDA container, not the native MLX worker.
        {
          const gpu = def && def.kind === "openai_compatible" ? def : null;
          return gpu?.status === "ready"
            ? <span className="wsdot ok"><span className="dot" />{gpu.name} · ready{gpu.is_default ? " · default" : ""}</span>
            : <span className="wsdot off"><span className="dot" />GPU worker not running</span>;
        }
      case "stopped":
        return <span className="wsdot off"><span className="dot" />Stopped</span>;
      case "error":
        return <span className="wsdot bad"><span className="dot" />Error</span>;
      case "apponly":
        return <span className="wsdot off"><span className="dot" />App-only mode · {machineNoun(host)} isn't transcribing</span>;
      case "missing":
        return <span className="wsdot warn"><span className="dot" />Worker not set up</span>;
      default: {
        const st = host.worker.state;
        return <span className="wsdot off"><span className="dot" />{st === "ready" ? `${name} · ready` : st === "not_set_up" ? "not set up" : st === "stopped" ? "stopped" : st === "error" ? "error" : "unknown"}</span>;
      }
    }
  })();

  const remove = mac && (view === "ready" || view === "stopped" || view === "error") && (
    <div className="rmw">
      <button type="button" className="btn sm danger" aria-expanded={confirm} aria-controls="hm-rm" disabled={busy} onClick={() => setConfirm((c) => !c)}>
        Remove worker from this machine
      </button>
      {confirm && (
        <div className="confirm rmc" id="hm-rm" role="alertdialog" aria-labelledby="hm-rm-t">
          <p id="hm-rm-t"><b>Remove the worker from {m}?</b> Deletes the Python environment in the app folder (~1.2 GB). Models, recordings and jobs stay.</p>
          <div className="cbtns">
            <button type="button" className="btn sm danger" disabled={busy} onClick={() => void run("uninstall")}>Remove</button>
            <button type="button" className="btn sm" autoFocus onClick={() => setConfirm(false)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );

  const prog = stepProgress(live && live.id === cur?.id ? live : null);
  const steps = live && live.id === cur?.id ? live.steps : [];

  return (
    <section className="card hmcard" aria-labelledby="h-hm" style={{ gridColumn: "1 / -1" }}>
      {head}
      <div className="hmb">
        <div className="hmv">
          <Chips h={host} worker={wstate} />

          {view === "detecting" && (
            <div className="hma" aria-busy="true">
              <span className="wsdot busy"><span className="spin" aria-hidden="true" />Detecting this machine…</span>
              <span className="muted">the host helper is checking the system, LM Studio and the worker</span>
            </div>
          )}

          {view === "offline" && (
            <div className="hma">
              <span className="wsdot off"><span className="dot" />Host helper offline</span>
              <span className="muted">
                Run <code>make up</code> to enable {mac ? "setting up and starting the worker" : "starting the GPU worker"} from here
                {host.helper.last_seen ? ` · last seen ${relTime(host.helper.last_seen)}` : ""}
              </span>
            </div>
          )}

          {view === "busy" && (
            <div className="hmp" role="status" aria-live="polite">
              <div className="hmpl">
                <b>{actionTitle(curKind, host)}</b>
                {prog.total > 0 && <span className="mono muted">step {prog.n} of {prog.total}</span>}
                <button type="button" className="btn sm push" disabled={busy || !actId} onClick={() => void cancel()}>Cancel</button>
              </div>
              <div className="pbar" role="progressbar" aria-label={actionTitle(curKind, host)} aria-valuenow={prog.pct} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${prog.pct}%` }} /></div>
              {steps.length > 0 ? (
                <ol className="hsteps">
                  {steps.map((s) => (
                    <li key={s.key} className={s.status === "done" || s.status === "skipped" ? "ok" : s.status === "running" ? "now" : s.status === "failed" ? "bad" : undefined}>
                      {s.status === "running" && <span className="spin" aria-hidden="true" />}
                      {s.label}
                      {s.status === "done" ? " ✓" : s.status === "running" ? "…" : s.status === "failed" ? " ✗" : ""}
                      <span className="sr">{s.status === "done" ? " (done)" : s.status === "running" ? " (in progress)" : s.status === "failed" ? " (failed)" : " (waiting)"}</span>
                    </li>
                  ))}
                </ol>
              ) : (
                <span className="muted">waiting for the host helper…</span>
              )}
            </div>
          )}

          {/* The last action this tab followed ended badly: say so (with the log tail). */}
          {view !== "busy" && act && (act.status === "failed" || act.status === "cancelled") && (
            <div className={act.status === "failed" ? "hmerr" : "hmnote"} role={act.status === "failed" ? "alert" : "status"}>
              <span>
                <b>{ACTION_NAME[act.action]} {act.status === "failed" ? "failed" : "cancelled"}</b>
                {act.error ? `: ${act.error}` : act.status === "cancelled" ? " · nothing else was changed" : ""}
              </span>
              {act.log_tail && (
                <details>
                  <summary>Show log</summary>
                  <pre>{act.log_tail}</pre>
                </details>
              )}
              <button type="button" className="btn sm" onClick={() => setAct(null)}>Dismiss</button>
            </div>
          )}

          {view === "ready" && remove}

          {view === "stopped" && (
            <>
              <div className="hma">
                <button type="button" className="btn primary" disabled={busy} onClick={() => void run("start")}>Start worker</button>
                <span className="muted">the environment is installed · the worker isn't running</span>
              </div>
              {remove}
            </>
          )}

          {view === "error" && (
            <>
              {host.worker.detail && <div className="hmerr" role="alert"><span>{host.worker.detail}</span></div>}
              <div className="hma">
                {mac ? (
                  <>
                    <button type="button" className="btn primary" disabled={busy} onClick={() => void run("start")}>Start worker</button>
                    <button type="button" className="btn" disabled={busy} onClick={() => void run("setup")}>Set up again</button>
                  </>
                ) : (
                  <button type="button" className="btn primary" disabled={busy || (host.gpu ? !host.gpu.docker_gpu : false)} onClick={() => void run("start_gpu")}>Start the GPU worker</button>
                )}
              </div>
              {remove}
            </>
          )}

          {view === "missing" && (
            <>
              <div className="hma">
                <button type="button" className="btn primary" disabled={busy} onClick={() => void run("setup")}>Set up {m} as a worker</button>
                <span className="muted">~2 min · installs a small Python environment in the app folder only</span>
              </div>
              {host.existing_env?.ok && (
                <div className="hma">
                  <button type="button" className="btn" disabled={busy} onClick={() => void run("setup", true)}>Use my existing {tildePath(host.existing_env.path)}</button>
                  <span className="muted">no install · uses the Python environment you already have</span>
                </div>
              )}
            </>
          )}

          {view === "apponly" && (
            <div className="hma">
              <button type="button" className="btn primary" disabled={busy} onClick={() => void run("setup", host.existing_env?.ok || undefined)}>Use {m} as a worker too</button>
              <span className="muted">
                {def && def.id !== host.worker.worker_id && (def.status === "ready" || def.status === "busy")
                  ? `jobs go to ${def.name} until then`
                  : `add a remote worker under Workers, or use ${m}`}
              </span>
            </div>
          )}

          {view === "linux" && host.worker.state !== "ready" && (
            <div className="hma">
              <button type="button" className="btn primary" disabled={busy || (host.gpu ? !host.gpu.docker_gpu : false)} onClick={() => void run("start_gpu")}>
                {host.worker.state === "not_set_up" ? "Set up this machine as a GPU worker" : "Start the GPU worker"}
              </button>
              <span className="muted">{host.gpu && !host.gpu.docker_gpu ? "Docker can't see the GPU · install the NVIDIA Container Toolkit" : "builds and starts worker/cuda on the NVIDIA GPU"}</span>
            </div>
          )}

          {err && <p className="err hmerrline" role="alert">{err}</p>}
        </div>
      </div>
    </section>
  );
}
