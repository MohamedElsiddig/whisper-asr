/**
 * #50 S2 (approved 50a–50i): setting a worker up on *another* machine, in one dialog.
 *
 * `Add worker` opens a chooser (50a). The automatic path asks this app for one command and one single-use
 * code (50b), then polls `GET /api/workers/setup/{id}` **every 1 000 ms** and patches the card in place —
 * no refresh, a `● Live` pill, the current step's live detail, the log tail and a ticking clock (50i).
 * The manual path is the shipped form, unchanged (50e); `Set up this machine` is the short local body (50f).
 *
 * Everything the card shows about the other machine comes from the server: a step is never derived here,
 * and a failure is the server's own sentence (the mockup's invented failure copy was not shipped). No token
 * is ever rendered: the create answer carries the code and the command only.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError } from "../api/client";
import { loadWorkers, setWorkers, useStore } from "../api/store";
import type { HostActionKind, WorkerSetupCreated, WorkerSetupProgress, WorkerSetupTarget, WorkerTest } from "../api/types";
import { copyText } from "../lib/clipboard";
import { fmtClock } from "../lib/format";
import { Icon } from "./Icons";
import { CloudWorkerForm } from "./CloudWorkerForm";
import { WorkerForm } from "./WorkerForm";

type View = "choose" | "url" | "cloud" | "machine" | "code" | "progress" | "done" | "failed";

export interface WorkerSetupProps {
  /** Called on close; the new worker's id when one was created, so the card can highlight its row (50d). */
  onClose: (freshWorkerId?: string) => void;
}

/** 1 s between polls, backing off to 2 s after three consecutive failures (50i). */
export const SETUP_POLL_MS = 1000;
export const SETUP_POLL_SLOW_MS = 2000;
const COPY_MS = 1600;

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** The link's own row: URL, GPU and a measured speed (the done screen). */
function shownUrl(url: string | null | undefined): string {
  if (!url) return "";
  return url.replace(/^https?:\/\//, "").replace(/\/v1\/?$/, "").replace(/\/$/, "");
}

function doneMeta(p: WorkerSetupProgress | null, test: WorkerTest | null): string[] {
  const gpu = p?.machine?.gpu ?? (test?.device || null);
  return [shownUrl(p?.worker?.url), gpu].filter((x): x is string => !!x);
}

function doneSpeed(test: WorkerTest | null): string | null {
  return test?.latency_ms != null ? `${Math.round(test.latency_ms)} ms` : null;
}

export function WorkerSetup({ onClose }: WorkerSetupProps) {
  const host = useStore((s) => s.host);
  const hostStatus = useStore((s) => s.hostStatus);
  const hostError = useStore((s) => s.hostError);
  // The action must follow the host helper's own answer, never a default while it is still loading (review W2).
  const platform = host?.platform ?? "unknown";
  const platformKnown = platform === "darwin" || platform === "linux";
  const linuxGpuOk = platform !== "linux" || !!host?.gpu?.docker_gpu;
  const canStart = hostStatus === "ok" && platformKnown && linuxGpuOk;
  const [view, setView] = useState<View>("choose");
  const [choice, setChoice] = useState<"auto" | "existing" | "cloud">("auto");
  // The honest default: the machine this app runs on points at the same kind of worker (Mac → Mac).
  const [target, setTarget] = useState<WorkerSetupTarget>(platform === "darwin" ? "mac" : "nvidia");
  const touchedTarget = useRef(false);
  // The host helper may answer after the dialog is already open on a Mac: follow it until the owner picks.
  useEffect(() => {
    if (!touchedTarget.current && platform === "darwin") setTarget("mac");
  }, [platform]);
  const [created, setCreated] = useState<WorkerSetupCreated | null>(null);
  const [prog, setProg] = useState<WorkerSetupProgress | null>(null);
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);
  const [reconnect, setReconnect] = useState(false);
  const [slowRetry, setSlowRetry] = useState(false);
  const [failText, setFailText] = useState<string | null>(null);
  const [cancelledByUser, setCancelledByUser] = useState(false);
  const [expires, setExpires] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [doneTest, setDoneTest] = useState<WorkerTest | null>(null);
  const [doneErr, setDoneErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<"" | "default" | "cancel" | "start">("");
  const [machineStarted, setMachineStarted] = useState(false);
  const [machineErr, setMachineErr] = useState<string | null>(null);

  const dlg = useRef<HTMLDivElement>(null);
  const logRef = useRef<HTMLPreElement>(null);
  const copyTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const failures = useRef(0);
  /** The in-flight POST that prints the code; closed with the dialog so nothing is left waiting (QA S1). */
  const createCtl = useRef<AbortController | null>(null);
  const closed = useRef(false);
  const live = view === "code" || view === "progress";
  const sid = created?.id ?? null;
  const logText = prog?.log_tail.slice(-4).join("\n") ?? "";
  const stepTotal = prog?.steps.length || 6;
  const currentStepName = prog?.steps.find((s) => s.state === "current")?.name ?? "";
  const reconnectLine = slowRetry
    ? "Lost contact with the app — retrying every 2 s. The setup carries on; nothing is lost."
    : "Lost contact with the app — retrying… The setup carries on; nothing is lost.";

  /** Close (X, Esc, backdrop, footer): stop the create/polling, then hand focus back to the card. */
  const close = useCallback(
    (freshWorkerId?: string) => {
      closed.current = true;
      createCtl.current?.abort();
      // Closing the code screen abandons that waiting code: discard it instead of leaving it valid for 30 min.
      if (view === "code" && created) void api.cancelWorkerSetup(created.id).catch(() => {});
      onClose(freshWorkerId);
    },
    [onClose, view, created],
  );

  useEffect(() => {
    // StrictMode double-invokes effects on mount: the setup must reset the flag, not inherit the fake cleanup.
    closed.current = false;
    return () => {
      closed.current = true;
      createCtl.current?.abort();
    };
  }, []);

  // The log tail is decoration: keep it scrolled to the newest line after each poll (50i).
  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [logText]);

  // Esc closes; Tab stays inside the dialog (the modal is the only thing on screen).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close(prog?.worker?.id);
        return;
      }
      if (e.key !== "Tab") return;
      const items = [...(dlg.current?.querySelectorAll<HTMLElement>('button:not(:disabled), input, a[href]') ?? [])];
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [close, prog?.worker?.id]);

  // One ticking clock while the code is waiting or the setup is running: elapsed time and the code's expiry
  // are read from the server on every poll and tick locally in between (50i).
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => {
      setElapsed((e) => e + 1);
      setExpires((x) => Math.max(0, x - 1));
    }, 1000);
    return () => clearInterval(t);
  }, [live]);

  /**
   * The 1 s poll (50i). A failed poll never replaces the card: the steps freeze, `Live` turns into
   * `Reconnecting…`, and the next success restores the numbers. Terminal phases stop the interval.
   */
  useEffect(() => {
    if (!sid || !live) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const schedule = (ms: number) => {
      if (alive) timer = setTimeout(tick, ms);
    };
    const tick = async () => {
      try {
        const p = await api.workerSetup(sid);
        if (!alive) return;
        failures.current = 0;
        setReconnect(false);
        setSlowRetry(false);
        setProg(p);
        setElapsed(p.elapsed_s);
        setExpires(p.expires_in_s);
        if (p.phase === "done") {
          setView("done");
          setFailText(null);
          return;
        }
        if (p.phase === "failed" || p.phase === "cancelled" || p.phase === "expired") {
          setFailText(p.error);
          setView("failed");
          return;
        }
        setView(p.phase === "waiting" ? "code" : "progress");
        schedule(failures.current >= 3 ? SETUP_POLL_SLOW_MS : SETUP_POLL_MS);
      } catch (e) {
        if (!alive) return;
        failures.current += 1;
        setSlowRetry(failures.current >= 3);
        // A vanished setup (app restarted, or evicted) cannot be recovered by retrying: say so and stop.
        if (e instanceof ApiError && e.status === 404) {
          setFailText(e.message);
          setView("failed");
          return;
        }
        setReconnect(true);
        schedule(failures.current >= 3 ? SETUP_POLL_SLOW_MS : SETUP_POLL_MS);
      }
    };
    schedule(SETUP_POLL_MS);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // `live` is the only gate: a poll must not restart because a payload arrived.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sid, live]);

  // On `done`, refresh the list and measure the new worker once, for the row's speed. Never fatal.
  useEffect(() => {
    if (view !== "done") return;
    const id = prog?.worker?.id;
    if (!id) return;
    let alive = true;
    void loadWorkers(true);
    api
      .testWorker(id)
      .then((t) => {
        if (alive) setDoneTest(t);
      })
      .catch(() => {
        /* the done row still shows the URL and GPU */
      });
    return () => {
      alive = false;
    };
  }, [view, prog?.worker?.id]);

  useEffect(() => () => clearTimeout(copyTimer.current), []);

  const start = useCallback(
    async (which: WorkerSetupTarget = target) => {
      setCreating(true);
      setCreateError(null);
      setFailText(null);
      setCancelledByUser(false);
      setReconnect(false);
      setSlowRetry(false);
      setCopied(false);
      setCopyFailed(false);
      setProg(null);
      setDoneTest(null);
      setDoneErr(null);
      failures.current = 0;
      createCtl.current?.abort();
      const ctl = new AbortController();
      createCtl.current = ctl;
      try {
        const c = await api.startWorkerSetup(which, undefined, ctl.signal);
        if (closed.current) {
          // The dialog was closed while this POST was in flight: do not leave a waiting code behind.
          void api.cancelWorkerSetup(c.id).catch(() => {});
          return;
        }
        setCreated(c);
        setExpires(c.expires_in_s);
        setElapsed(0);
        setView("code");
        setTimeout(() => dlg.current?.querySelector<HTMLElement>(".w50-copy")?.focus(), 0);
      } catch (e) {
        if (closed.current || (e instanceof DOMException && e.name === "AbortError")) return;
        setCreated(null);
        setCreateError(errText(e));
        setView("failed");
      } finally {
        if (createCtl.current === ctl) createCtl.current = null;
        if (!closed.current) setCreating(false);
      }
    },
    [target],
  );

  async function copyCommand() {
    if (!created) return;
    setCopyFailed(false);
    if (!(await copyText(created.command))) {
      setCopied(false);
      setCopyFailed(true);
      return;
    }
    setCopied(true);
    clearTimeout(copyTimer.current);
    copyTimer.current = setTimeout(() => setCopied(false), COPY_MS);
  }

  /** Cancel stops *this app's* interest and discards the code; it never reaches into the other machine. */
  async function cancelSetup() {
    if (!created) return;
    setBusy("cancel");
    try {
      const p = await api.cancelWorkerSetup(created.id);
      // The backend's cancel is a 200 no-op on a terminal phase and returns the current progress: a setup that
      // finished a moment ago must show its worker, not "Setup cancelled" (review W1).
      setProg(p);
      setExpires(p.expires_in_s);
      setElapsed(p.elapsed_s);
      if (p.phase === "done") {
        setCancelledByUser(false);
        setFailText(null);
        setView("done");
        return;
      }
      if (p.phase === "failed" || p.phase === "expired") {
        setCancelledByUser(false);
        setFailText(p.error);
        setView("failed");
        return;
      }
      setCancelledByUser(true);
      setFailText(null);
      setView("failed");
    } catch (e) {
      setFailText(errText(e));
      setView("failed");
    } finally {
      setBusy("");
    }
  }

  async function makeDefault() {
    const id = prog?.worker?.id;
    if (!id) return;
    setBusy("default");
    setDoneErr(null);
    try {
      await api.updateWorker(id, { is_default: true });
      setWorkers((list) => list.map((w) => ({ ...w, is_default: w.id === id })));
      void loadWorkers(true);
      close(id);
    } catch (e) {
      setDoneErr(errText(e));
    } finally {
      setBusy("");
    }
  }

  /** 50f: the host helper installs and starts the worker on this machine; the This machine card follows it. */
  async function startThisMachine() {
    // Never guess the action: while the platform is unknown, Start is not offered (review W2).
    if (!platformKnown || !canStart) return;
    setBusy("start");
    setMachineErr(null);
    // The same actions the This machine card uses: the CUDA worker on Linux, the native environment on a Mac.
    const action: HostActionKind = platform === "linux" ? "start_gpu" : "setup";
    try {
      await api.hostAction(action);
      setMachineStarted(true);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) setMachineErr("Another action is already running on this machine.");
      else if (e instanceof ApiError && e.status === 503) setMachineErr("The host helper is offline. Run make up to enable it.");
      else setMachineErr(errText(e));
    } finally {
      setBusy("");
    }
  }

  const mac = platform === "darwin";
  const stepChip = live ? `Step ${prog?.step ?? 1} of ${stepTotal}` : null;
  const failSentence = createError ?? failText;

  return createPortal(
    <>
      <div
        className="li-back"
        aria-hidden="true"
        onMouseDown={(e) => {
          // Prevent the browser's default mousedown focus, which would blur the focused content to <body>
          // after the dialog closes (QA D1). The card refocuses Add worker as it unmounts.
          e.preventDefault();
          close(prog?.worker?.id);
        }}
      />
      <div className="li-dlg w50" role="dialog" aria-modal="true" aria-labelledby="w50-h" ref={dlg}>
        <div className="lh">
          <h3 id="w50-h">Add a worker</h3>
          {stepChip && <span className="w50-step">{stepChip}</span>}
          <button type="button" className="iconbtn" aria-label="Close" onClick={() => close(prog?.worker?.id)}>
            <Icon name="x" />
          </button>
        </div>

        <div className="lb">
          {view === "choose" && (
            <>
              <h4 className="w50-h">How do you want to add a worker?</h4>
              <p className="w50-sub">
                A worker is what does the transcribing: this machine, another one on your network, or a cloud service.
              </p>
              <label className={`w50-src${choice === "auto" ? " on" : ""}`}>
                <input
                  type="radio"
                  name="w50-choice"
                  value="auto"
                  checked={choice === "auto"}
                  onChange={() => setChoice("auto")}
                  autoFocus
                />
                <span className="w50-src-t">
                  <b>Set up automatically</b>
                  <small>We print one command; the other machine installs the worker and calls back here.</small>
                </span>
                <span className="w50-eta">~10 min · PC GPU<br />~3 min · Mac</span>
              </label>
              {choice === "auto" && (
                <div className="w50-target">
                  <span className="w50-lbl" id="w50-target">The other machine</span>
                  <div className="seg sm" role="group" aria-labelledby="w50-target">
                    <button type="button" aria-pressed={target === "nvidia"} onClick={() => { touchedTarget.current = true; setTarget("nvidia"); }}>
                      PC GPU · ~10 min
                    </button>
                    <button type="button" aria-pressed={target === "mac"} onClick={() => { touchedTarget.current = true; setTarget("mac"); }}>
                      Mac · ~3 min
                    </button>
                  </div>
                </div>
              )}
              <label className={`w50-src${choice === "existing" ? " on" : ""}`}>
                <input
                  type="radio"
                  name="w50-choice"
                  value="existing"
                  checked={choice === "existing"}
                  onChange={() => setChoice("existing")}
                />
                <span className="w50-src-t">
                  <b>I already run a worker</b>
                  <small>Paste its URL and token — the same fields as today.</small>
                </span>
              </label>
              {/* P6 (#67a1): the third way — Groq or OpenAI with the owner's own key. */}
              <label className={`w50-src${choice === "cloud" ? " on" : ""}`}>
                <input
                  type="radio"
                  name="w50-choice"
                  value="cloud"
                  checked={choice === "cloud"}
                  onChange={() => setChoice("cloud")}
                />
                <span className="w50-src-t">
                  <b>Use a cloud service</b>
                  <small>Groq or OpenAI transcribes with your API key. Audio leaves this machine.</small>
                </span>
                <span className="w50-eta">Groq · OpenAI<br />pay per use</span>
              </label>
              <button type="button" className="w50-link" onClick={() => setView("machine")}>
                Run this app on the worker machine itself → Set up this machine
              </button>
            </>
          )}

          {view === "url" && (
            <>
              <h4 className="w50-h">Connect to a worker that is already running</h4>
              <p className="w50-sub">The worker's URL, plus its token if it has one.</p>
              <p className="w50-note">
                The token travels in plain HTTP on your LAN unless the worker is behind TLS. Anyone on the network can read it.
              </p>
              <WorkerForm cancelLabel="Back" onCancel={() => setView("choose")} onDone={() => close()} />
            </>
          )}

          {view === "cloud" && (
            <>
              <h4 className="w50-h">Add a cloud service</h4>
              <p className="w50-sub">Paste your API key, press Test, then pick a model.</p>
              <CloudWorkerForm onCancel={() => setView("choose")} onDone={(w) => close(w?.id)} />
            </>
          )}

          {view === "machine" && (
            <>
              <h4 className="w50-h">Set up this machine</h4>
              {!platformKnown ? (
                hostStatus === "absent" ? (
                  <p className="w50-note">The host helper isn't available in this build, so this machine can't set itself up from here.</p>
                ) : hostStatus === "error" ? (
                  <p className="w50-note amber" role="alert">
                    Couldn't read this machine{hostError ? `: ${hostError}` : "."}
                  </p>
                ) : (
                  <p className="w50-wait" role="status">
                    <span className="spin" aria-hidden="true" />
                    Checking this machine…
                  </p>
                )
              ) : (
                <>
                  <p className="w50-sub">
                    {mac
                      ? "The worker runs here, in this app's folder, and this app talks to it on 127.0.0.1. Nothing to copy."
                      : "The worker runs here, in Docker, and this app talks to it on 127.0.0.1. Nothing to copy."}
                  </p>
                  <ul className="w50-facts">
                    <li>
                      {mac
                        ? "Installs a small Python environment in this app's folder (about 1.2 GB) and starts the native worker. The model downloads after that."
                        : "Builds and starts the CUDA worker in Docker, then downloads the model. About 1.2 GB for the image; nothing leaves this machine."}
                    </li>
                    <li>The progress is followed in System → This machine; this window can be closed.</li>
                  </ul>
                  {/* #50 wording (clean-up batch): Apple Silicon runs the MLX worker on its GPU; an Intel Mac can't. Only said
                      when the host helper reported the chip. */}
                  {mac && !machineStarted && /apple/i.test(host?.chip ?? "") && (
                    <p className="w50-note">This Mac runs the worker on its GPU (Apple Silicon, MLX).</p>
                  )}
                  {mac && !machineStarted && /intel/i.test(host?.chip ?? "") && (
                    <p className="w50-note amber">Intel Macs can't run the MLX worker — use an Apple Silicon Mac or a PC with an NVIDIA GPU.</p>
                  )}
                  {platform === "linux" && !linuxGpuOk && (
                    <p className="w50-note amber">
                      Docker can't see the GPU on this machine · install the NVIDIA Container Toolkit, then try again.
                    </p>
                  )}
                  {machineStarted && (
                    <p className="w50-ok" role="status">
                      Setting it up — follow the progress in System → This machine. It carries on if you close this window.
                    </p>
                  )}
                  {hostStatus !== "ok" && !machineStarted && (
                    <p className="w50-note" role={hostStatus === "error" ? "alert" : "status"}>
                      {hostStatus === "error" ? `Couldn't read this machine${hostError ? `: ${hostError}` : "."}` : "The host helper hasn't answered yet."}
                    </p>
                  )}
                </>
              )}
              {machineErr && (
                <p className="w50-note amber" role="alert">
                  {machineErr}
                </p>
              )}
            </>
          )}

          {view === "code" && created && (
            <>
              <h4 className="w50-h">Run this on the other machine</h4>
              <p className="w50-sub">Ubuntu 22.04 or newer with an NVIDIA GPU, or a Mac with Python 3.10+.</p>
              <div className="w50-cmdwrap">
                <pre className="w50-cmd">{created.command}</pre>
                <button type="button" className="btn sm w50-copy" onClick={() => void copyCommand()}>
                  {copied ? "Copied" : "Copy"}
                </button>
                <span className="sr" aria-live="polite">{copied ? "Copied to clipboard" : ""}</span>
                {copyFailed && (
                  <p className="w50-copyfail" role="alert">
                    Select the command and copy it.
                  </p>
                )}
              </div>
              <div className="w50-coderow">
                <span className="w50-lbl">Code</span>
                <b className="mono w50-code">{created.code}</b>
                <span className={`w50-exp${expires > 0 && expires < 120 ? " low" : ""}`} aria-live="off">
                  Expires in {fmtClock(expires)}
                </span>
              </div>
              {created.plain_http && created.note && (
                <p className="w50-note amber">
                  <span aria-hidden="true">⚠ </span>
                  {created.note}
                </p>
              )}
              <p className="w50-wait" role="status">
                <span className="spin" aria-hidden="true" />
                Waiting for that machine…
              </p>
              {reconnect && (
                <p className="w50-note amber" role="status">
                  {reconnectLine}
                </p>
              )}
            </>
          )}

          {view === "progress" && prog && (
            <>
              <h4 className="w50-h w50-name">
                {prog.name}
                <span className={`w50-live${reconnect ? " wait" : ""}`} role={reconnect ? "status" : undefined}>
                  <span className="dot" aria-hidden="true" />
                  {reconnect ? "Reconnecting…" : "Live"}
                </span>
              </h4>
              <p className="w50-sub">Setting it up — you can close this window; it carries on.</p>
              <span className="sr" aria-live="polite" data-step-live>{currentStepName}</span>
              <ul className="w50-steps" aria-label="Setup steps">
                {prog.steps.map((s) => {
                  const detail = s.state === "current" ? [prog.pct != null ? `${prog.pct}%` : "", prog.detail ?? ""].filter(Boolean).join(" · ") : "";
                  return (
                    <li
                      key={s.n}
                      className={s.state === "done" ? "done" : s.state === "current" ? "now" : s.state === "failed" ? "bad" : undefined}
                      aria-current={s.state === "current" ? "step" : undefined}
                    >
                      <span className="w50-g" aria-hidden="true">
                        {s.state === "done" ? "✓" : s.state === "current" ? <span className="spin" /> : s.state === "failed" ? "✗" : ""}
                      </span>
                      <span className="w50-sname">{s.name}</span>
                      {detail && <span className="w50-sdetail mono">{detail}</span>}
                    </li>
                  );
                })}
              </ul>
              {prog.log_tail.length > 0 && (
                <pre className="w50-log" aria-hidden="true" ref={logRef}>
                  {logText}
                </pre>
              )}
              {reconnect && (
                <p className="w50-note amber" role="status">
                  {reconnectLine}
                </p>
              )}
            </>
          )}

          {view === "done" && (
            <>
              <h4 className="w50-h">Worker ready</h4>
              <p className="w50-sub">It is in your list and healthy — this app will use it when the default is set.</p>
              {prog?.worker && (
                <div className="w50-done">
                  <span className="w50-fic ok" aria-hidden="true">✓</span>
                  <span className="w50-done-t">
                    <b>{prog.worker.name}</b>
                    <span className="w50-done-m mono" title={prog.worker.url ?? undefined}>{doneMeta(prog, doneTest).join(" · ")}</span>
                  </span>
                  {doneSpeed(doneTest) && <span className="w50-done-x mono">{doneSpeed(doneTest)}</span>}
                </div>
              )}
              {created?.plain_http && (
                <p className="w50-note amber">
                  <span aria-hidden="true">⚠ </span>
                  The worker answers over plain HTTP on your LAN. Keep it on a trusted network, or put it behind TLS.
                </p>
              )}
              {doneErr && <p className="w50-note amber" role="alert">{doneErr}</p>}
            </>
          )}

          {view === "failed" && (
            <>
              <div className="w50-fail" role="alert">
                <span className="w50-fic" aria-hidden="true">!</span>
                <p>
                  {failSentence ||
                    (cancelledByUser || prog?.phase === "cancelled"
                      ? "Setup cancelled. This app stopped waiting and the code is no longer valid. Anything already installed on that machine is still there — the installer's --uninstall removes it."
                      : "The setup stopped.")}
                </p>
              </div>
            </>
          )}
        </div>

        {view !== "url" && view !== "cloud" && (
          <div className="lf w50-lf">
            {view === "choose" && (
              <>
                <button type="button" className="btn ghost" onClick={() => close()}>Cancel</button>
                <span className="sp" />
                <button
                  type="button"
                  className="btn primary"
                  disabled={creating}
                  onClick={() => (choice === "auto" ? void start() : setView(choice === "cloud" ? "cloud" : "url"))}
                >
                  {creating ? "Starting…" : "Continue"}
                </button>
              </>
            )}
            {view === "machine" && (
              <>
                <button type="button" className="btn ghost" onClick={() => setView("choose")}>Back</button>
                <span className="sp" />
                {machineStarted ? (
                  <button type="button" className="btn primary" onClick={() => close()}>Close</button>
                ) : platformKnown && hostStatus === "ok" ? (
                  <button type="button" className="btn primary" disabled={busy === "start" || !canStart} onClick={() => void startThisMachine()}>
                    {busy === "start" ? "Starting…" : "Start"}
                  </button>
                ) : null}
              </>
            )}
            {view === "code" && (
              <>
                <button type="button" className="btn ghost" disabled={busy === "cancel"} onClick={() => void cancelSetup()}>
                  {busy === "cancel" ? "Cancelling…" : "Cancel"}
                </button>
              </>
            )}
            {view === "progress" && (
              <>
                <span className="w50-clock mono" aria-live="off">
                  step {prog?.step ?? 1} of {stepTotal} · {fmtClock(elapsed)}
                </span>
                <span className="sp" />
                <button type="button" className="btn ghost" disabled={busy === "cancel"} onClick={() => void cancelSetup()}>
                  {busy === "cancel" ? "Cancelling…" : "Cancel"}
                </button>
              </>
            )}
            {view === "done" && (
              <>
                <button type="button" className="btn ghost" onClick={() => close(prog?.worker?.id)}>Close</button>
                <span className="sp" />
                <button type="button" className="btn primary" disabled={!prog?.worker || busy === "default"} onClick={() => void makeDefault()}>
                  {busy === "default" ? "Making it the default…" : "Make it the default"}
                </button>
              </>
            )}
            {view === "failed" && (
              <>
                <button type="button" className="btn ghost" onClick={() => close(prog?.worker?.id)}>Close</button>
                <span className="sp" />
                {cancelledByUser || prog?.phase === "cancelled" ? (
                  <button type="button" className="btn primary" disabled={creating} onClick={() => void start()}>
                    Copy a new command
                  </button>
                ) : prog?.phase === "expired" ? (
                  <button type="button" className="btn primary" disabled={creating} onClick={() => void start()}>
                    Copy a new command
                  </button>
                ) : (
                  <button type="button" className="btn primary" disabled={creating} onClick={() => void start()}>
                    {creating ? "Starting…" : "Try again"}
                  </button>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </>,
    document.body,
  );
}
