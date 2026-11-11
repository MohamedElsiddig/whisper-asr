/**
 * Change 27a (decision 29): "This machine" card at the top of System.
 * The host helper (started by `make up`) detects this machine and runs an allowlisted action
 * (setup / start / stop / restart / uninstall / start_gpu / stop_gpu / restart_gpu). While an action runs we poll it; when it ends,
 * workers, health and the host info are refreshed.
 */
import { useChange } from "../api/changes";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import { loadHealth, loadHost, loadWorkers, useStore } from "../api/store";
import type { HostAction, HostActionKind, HostActionRef, HostInfo, WorkerInfo } from "../api/types";
import { fmtUptime, relTime } from "../lib/format";
import { hostView, systemLine, workerState, type StateView } from "../lib/health";
import { machineNoun, type HostPlatform } from "../lib/platform";
import { API_BASE } from "../lib/constants";
import { StatusChip } from "./StatusChip";
import { useTileReport, type TileReport } from "./SystemLayout";
import { SkeletonRows, SysError } from "./SysStates";
import { MODELS } from "../lib/models";
import { tildePath } from "./ExportBar";

// #71: the host state and the system line moved to lib/health.ts (the System tiles use them too).
export { hostView, systemLine, type HostView } from "../lib/health";
const RUNNING = (s: string | undefined) => s === "queued" || s === "running";
const ENDED = (s: string | undefined) => s === "done" || s === "failed" || s === "cancelled";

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

function actionTitle(a: HostActionKind, h: HostInfo): string {
  const m = machineNoun(h.platform);
  return {
    setup: `Setting up ${m} as a worker`,
    start: "Starting the worker",
    stop: "Stopping the worker",
    restart: "Restarting the worker",
    stop_gpu: "Stopping the GPU worker",
    restart_gpu: "Restarting the GPU worker",
    uninstall: `Removing the worker from ${m}`,
    start_gpu: "Starting the GPU worker",
    detect: `Detecting ${m}`,
  }[a];
}
const ACTION_NAME: Record<HostActionKind, string> = { detect: "Detection", setup: "Setup", start: "Start", stop: "Stop", restart: "Restart", uninstall: "Remove", start_gpu: "GPU worker start", stop_gpu: "GPU worker stop", restart_gpu: "GPU worker restart" };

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

const Noun = (p: HostPlatform) => { const n = machineNoun(p); return n[0].toUpperCase() + n.slice(1); };

/** The app's own port, from the API address the console talks to. */
function appPort(): string {
  try {
    return new URL(API_BASE).port || "80";
  } catch {
    return "9000";
  }
}

/**
 * #71-4 (approved 9 Nov): the one-row Containers card folded into one App line at the foot of This machine:
 * "App · 0.1.0 · ● Running · up 1 h 35 m · web UI + API on :9000 · history in the whisper-data volume".
 * Today's Mac/Linux sentence about where the worker runs is the line's tooltip.
 */
function AppLine({ platform }: { platform: HostPlatform }) {
  const h = useStore((s) => s.health);
  const err = useStore((s) => s.healthError);
  const hint = platform === "linux"
    ? "The worker runs in its own container (worker/cuda) and uses the NVIDIA GPU. Job history is SQLite in the whisper-data volume."
    : "The worker runs outside Docker so it can use the Metal GPU. Job history is SQLite in the whisper-data volume.";
  return (
    <div className="sysfoot hmapp">
      <b>App</b>
      <span className="mono">{h?.app.version ?? "—"}</span>
      {h ? <StatusChip tone="ok" word="Running" /> : err ? <StatusChip tone="bad" word="Unreachable" /> : <StatusChip tone="off" word="Checking…" />}
      <span>{h ? `up ${fmtUptime(h.app.uptime_sec)} · ` : ""}web UI + API on :{appPort()}</span>
      <span title={hint}>· history in the <code>whisper-data</code> volume</span>
    </div>
  );
}

function workerOf(h: HostInfo, workers: WorkerInfo[] | null): WorkerInfo | null {
  return (h.worker.worker_id && workers?.find((w) => w.id === h.worker.worker_id)) || null;
}

/** The host-only words (no health yet): the same vocabulary as `workerState` (rulings 12). */
function hostOnlyState(h: HostInfo, view: ReturnType<typeof hostView>, workers: WorkerInfo[] | null): StateView {
  const def = workers?.find((x) => x.is_default) ?? null;
  switch (view) {
    case "ready":
      return { tone: "ok", word: "Ready" };
    case "linux":
      return def && def.kind === "openai_compatible" && def.status === "ready" ? { tone: "ok", word: "Ready" } : h.worker.state === "not_set_up" ? { tone: "warn", word: "Not set up" } : { tone: "bad", word: "Offline" };
    case "missing":
      return { tone: "warn", word: "Not set up" };
    case "apponly":
      return { tone: "off", word: "Off", sub: `App-only mode · ${machineNoun(h.platform)} isn't transcribing` };
    case "offline":
      return { tone: "bad", word: "Offline", sub: "Host helper offline" };
    case "detecting":
      return { tone: "off", word: "Checking…" };
    default:
      return { tone: "bad", word: "Offline" };
  }
}

/** This machine's one word: a running action first, then the worker truth (`workerState`), else the host's own view. */
function machineState(host: HostInfo, live: HostActionRef | null, health: Parameters<typeof workerState>[0], workers: WorkerInfo[] | null, jobs: Parameters<typeof workerState>[3], settings: Parameters<typeof workerState>[4]): StateView {
  const view = hostView(host, live);
  if (view === "busy") {
    const cur = live ?? (host.action && RUNNING(host.action.status) ? host.action : null);
    const k = cur?.action ?? "setup";
    return { tone: "busy", word: k === "uninstall" ? "Removing…" : k === "stop" || k === "stop_gpu" ? "Stopping…" : k === "restart" || k === "restart_gpu" ? "Restarting…" : k === "setup" ? "Setting up…" : "Starting…" };
  }
  if (view === "detecting") return { tone: "off", word: "Checking…" };
  // Ruling 12: the host's own out-of-vocabulary states keep their meaning even when the worker answers.
  if (view === "offline" || view === "apponly" || view === "missing" || view === "stopped" || view === "error") {
    const hv = hostOnlyState(host, view, workers);
    // A Mac whose worker still answers while the helper is offline keeps the worker's truth.
    if (view === "offline" && health) {
      const ws = workerState(health, host, workers, jobs, settings);
      if (!ws.loading) return ws;
    }
    return hv;
  }
  // A76: a stopped GPU container says so, instead of the worker row's generic "Offline".
  if (view === "linux" && host.worker.state === "stopped") return { tone: "off", word: "Stopped", sub: "GPU worker stopped" };
  if (!health) return hostOnlyState(host, view, workers);
  const ws = workerState(health, host, workers, jobs, settings);
  return ws.loading ? hostOnlyState(host, view, workers) : ws;
}

export function ThisMachineCard() {
  const host = useStore((s) => s.host);
  const status = useStore((s) => s.hostStatus);
  const hostError = useStore((s) => s.hostError);
  const workers = useStore((s) => s.workers);
  const health = useStore((s) => s.health);
  const jobs = useStore((s) => s.jobs);
  const settings = useStore((s) => s.settings);
  const [act, setAct] = useState<HostAction | null>(null);
  const [actId, setActId] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [ask, setAsk] = useState<"stop" | "restart" | null>(null);
  // A76: Restart / Stop refused with 409 jobs_running: the kind the owner may force ("Stop anyway").
  const [blocked, setBlocked] = useState<HostActionKind | null>(null);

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

  // #71-3: the Worker line's chip — the same `workerState` the Workers tile and the default row use. Before the
  // first health read it follows the host helper alone, so the card never waits on two sources.
  const live0 = act && !ENDED(act.status) ? act : null;
  const chip: StateView | null = host ? machineState(host, live0, health, workers, jobs, settings) : null;
  const report: TileReport =
    status === "absent" ? "hidden"
      : !host ? (status === "error" ? { tone: "bad", word: "Couldn't load" } : { loading: true })
        : { tone: chip!.tone, word: chip!.word, value: systemLine(host) };
  useTileReport("this-machine", report);

  if (status === "absent") return null; // older backend without the host helper API

  const run = async (action: HostActionKind, reuseEnv?: boolean, force?: boolean) => {
    setErr(null);
    setBusy(true);
    setConfirm(false);
    setAsk(null);
    setBlocked(null);
    try {
      const { id } = await (force ? api.hostAction(action, reuseEnv, true) : api.hostAction(action, reuseEnv));
      setAct({ id, action, status: "queued", steps: [], error: null, log_tail: null });
      setActId(id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409 && (e.body as { code?: string } | null)?.code === "jobs_running") setBlocked(action);
      else if (e instanceof ApiError && e.status === 409) setErr("Another action is already running on this machine.");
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
        {/* #71-11: the one error strip / skeleton pattern. */}
        {status === "error" ? (
          <SysError onRetry={() => void loadHost()}>Couldn't read this machine: {hostError}</SysError>
        ) : (
          <SkeletonRows rows={3} label="Checking this machine…" />
        )}
        <AppLine platform="unknown" />
      </section>
    );

  // The action this tab polls wins; else the one the host reports.
  const live = act && !ENDED(act.status) ? act : null;
  const cur: HostActionRef | null = live ?? (host.action && RUNNING(host.action.status) ? host.action : null);
  const view = hostView(host, live);
  const curKind: HostActionKind = cur?.action ?? "setup";
  const w = workerOf(host, workers);
  const name = w?.name ?? (host.platform === "linux" ? "GPU worker" : Noun(host.platform));
  const isDefault = !!w?.is_default;
  const def = workers?.find((x) => x.is_default) ?? null;
  const mac = host.platform === "darwin";
  const m = machineNoun(host.platform);

  const ready = chip!.tone === "ok";
  const gpu = view === "linux" && def && def.kind === "openai_compatible" ? def : null;
  const rest = ready
    ? `${gpu ? gpu.name : name}${(gpu ? gpu.is_default : isDefault) ? " · default" : ""}`
    : chip!.sub ?? (view === "linux" && !gpu ? "GPU worker not running" : null);
  const wstate = (
    <span className="hmws">
      <StatusChip tone={chip!.tone} word={chip!.word} />
      {rest && <span className="schip-sub">· {rest}</span>}
    </span>
  );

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

  // A76: Restart / Stop for the running worker (the Mac's native one, or the Linux CUDA container).
  const restartKind: HostActionKind = mac ? "restart" : "restart_gpu";
  const stopKind: HostActionKind = mac ? "stop" : "stop_gpu";
  const wName = mac ? "worker" : "GPU worker";
  const controls = (
    <>
      <div className="hma">
        {/* On Linux a restart re-creates the container: say what that drops before doing it (A76) */}
        <button type="button" className="btn" aria-expanded={ask === "restart"} aria-controls="hm-ask" disabled={busy} onClick={() => (mac ? void run(restartKind) : setAsk((c) => (c === "restart" ? null : "restart")))}>Restart {wName}</button>
        <button type="button" className="btn danger" aria-expanded={ask === "stop"} aria-controls="hm-ask" disabled={busy} onClick={() => setAsk((c) => (c === "stop" ? null : "stop"))}>Stop {wName}</button>
        <span className="muted">{mac ? "the worker runs natively on this Mac" : "stop keeps the container and its models"}</span>
      </div>
      {ask && (
        <div className="confirm rmc" id="hm-ask" role="alertdialog" aria-labelledby="hm-ask-t">
          <p id="hm-ask-t">
            {ask === "stop" ? (
              <>
                <b>Stop the {wName}?</b>{" "}
                {mac ? "Jobs wait until you start it again." : "Home Assistant voice commands (speech to text) and jobs on this worker stop until you start it again."}
              </>
            ) : (
              <>
                <b>Restart the {wName}?</b> The container is re-created (it re-reads .env and the code). Downloaded models and data stay, because they live in
                folders on this machine; whatever the worker is doing and the models it holds in GPU memory are dropped, and Home Assistant speech to text pauses for a minute.
              </>
            )}
          </p>
          <div className="cbtns">
            <button type="button" className="btn sm danger" disabled={busy} onClick={() => void run(ask === "stop" ? stopKind : restartKind)}>{ask === "stop" ? "Stop" : "Restart"}</button>
            <button type="button" className="btn sm" autoFocus onClick={() => setAsk(null)}>Cancel</button>
          </div>
        </div>
      )}
    </>
  );
  const blockedBar = blocked && (
    <div className="hmnote" role="alert">
      <span><b>A job is running on this worker.</b> {blocked === restartKind ? "Restarting" : "Stopping"} it now would break the job.</span>
      <button type="button" className="btn sm danger" disabled={busy} onClick={() => void run(blocked, undefined, true)}>{blocked === restartKind ? "Restart anyway" : "Stop anyway"}</button>
      <button type="button" className="btn sm" onClick={() => setBlocked(null)}>Cancel</button>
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

          {view === "ready" && <>{controls}{remove}</>}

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
                  <button type="button" className="btn primary" disabled={busy || (host.gpu ? !host.gpu.docker_gpu : false)} onClick={() => void run("restart_gpu")}>Restart the GPU worker</button>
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

          {view === "linux" && host.worker.state === "ready" && controls}

          {view === "linux" && host.worker.state !== "ready" && (
            <div className="hma">
              <button type="button" className="btn primary" disabled={busy || (host.gpu ? !host.gpu.docker_gpu : false)} onClick={() => void run("start_gpu")}>
                {host.worker.state === "not_set_up" ? "Set up this machine as a GPU worker" : "Start the GPU worker"}
              </button>
              <span className="muted">{host.gpu && !host.gpu.docker_gpu ? "Docker can't see the GPU · install the NVIDIA Container Toolkit" : "builds and starts worker/cuda on the NVIDIA GPU"}</span>
            </div>
          )}

          {blockedBar}
          {err && <p className="err hmerrline" role="alert">{err}</p>}
        </div>
      </div>
      <AppLine platform={host.platform} />
    </section>
  );
}
