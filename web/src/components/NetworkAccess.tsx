/**
 * #56b / 56b2–b5 + 56k (MU56, approved 2026-10-29): "Let Home Assistant reach this machine" from the console — no
 * `.env` anywhere. The row says where the listeners are reachable; the inline panel picks one of this machine's
 * addresses (host helper) and the port range, then `POST /api/wyoming/network` runs the helper action
 * `wyoming_network` (save → restart the app → check the ports), shown live in the #50i step pattern.
 *
 * MW3 is the backend (shipped). `available` is false only when `GET /api/wyoming/network` answers 404 — an app
 * image from before MW3 (in practice a dev or preview console pointed at an older app): the row then shows
 * the bind the app runs with (from `GET /api/wyoming`) and the button is disabled with "update the app".
 */
import { useEffect, useId, useRef, useState } from "react";
import { api } from "../api/client";
import type { WyListener, WyNetStep, WyNetwork, WyNetworkPost } from "../api/types";
import { addressLine, errInfo, fmtElapsed, isBindAll, MAX_PORT_SPAN, netErrorText, type NetView } from "../lib/wyoming";
import { I } from "./WyomingForm";

type Phase =
  | { kind: "idle" }
  | { kind: "panel" }
  /**
   * C1: the refused change remembers its mode, so "Wait and apply automatically" re-sends the same one.
   * S4: `why` = a transcription runs (409 jobs_running) or the host helper is busy (409 helper_busy).
   */
  | { kind: "busy"; count: number; mode: "local" | "lan"; why: "jobs" | "helper" }
  /** `bind` null = not known (a progress picked up without its params): the card says it in words (S2). */
  | { kind: "progress"; id: string | null; mode: "local" | "lan"; bind: string | null; ports: { from: number; to: number }; started: number }
  | { kind: "done"; mode: "local" | "lan"; bind: string | null; ports: { from: number; to: number }; at: string | null }
  | { kind: "failed"; text: string }
  /** S3: the apply outlived the give-up time — it may still be running, so this is not a failure. */
  | { kind: "slow" };

/** S3: the backend allows a 300 s recreate + a 90 s port check; give up watching after ~7 min. */
const GIVE_UP_MS = 420_000;
/** A known, single address (never 0.0.0.0), else null. */
const oneBind = (b: string | null | undefined) => (b && !isBindAll(b) ? b : null);

const hm = (iso: string | null) => {
  if (!iso) return null;
  const d = new Date(iso);
  return isNaN(d.getTime()) ? null : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
};

/** Why the Network access buttons are disabled (null when they work). Also shown by the proxy card's buttons (#64 S4). */
export function netDisabledWhy(view: Pick<NetView, "available">, net: Pick<WyNetwork, "helper"> | null): string | null {
  if (!view.available) return "This app version can't change network access. Update the app (make up).";
  if (net && !net.helper.online) return "Start the host helper first (System → Machines & models → This machine).";
  return null;
}

/** #64 S4: lets another card open this panel (the proxy's `Change…` / `Let Home Assistant reach this machine…`). */
export type NetControl = { open: () => void };

export function NetworkAccess({
  view,
  net,
  mac,
  listeners = [],
  onPanel,
  onChanged,
  control,
}: {
  view: NetView;
  net: WyNetwork | null;
  mac: boolean;
  /** W2: names the listeners that block a change (409 / pending `listeners_outside_range`). */
  listeners?: Pick<WyListener, "id" | "name">[];
  /** The panel or the progress is open: the card's own `Add listener` is disabled meanwhile (one primary). */
  onPanel: (open: boolean) => void;
  /** Re-read `/api/wyoming` and `/api/wyoming/network` (after an apply or a dropped wait). */
  onChanged: () => void;
  /** Filled with an `open()` that scrolls to this row and opens the panel (or focuses it when it is already open). */
  control?: React.RefObject<NetControl | null>;
}) {
  const uid = useId();
  const [phase, setPhase] = useState<Phase>({ kind: "idle" });
  const [addr, setAddr] = useState<string>("");
  const [from, setFrom] = useState(String(view.ports.from));
  const [to, setTo] = useState(String(view.ports.to));
  const [err, setErr] = useState<{ field: "bind" | "ports" | null; text: string } | null>(null);
  const [sending, setSending] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [why, setWhy] = useState(false);
  const [steps, setSteps] = useState<WyNetStep[] | null>(null);
  const alive = useRef(true);
  const rowRef = useRef<HTMLDivElement>(null);
  /** The panel was opened from another card (the proxy) — focus its first control once it renders. */
  const focusPanel = useRef(false);
  useEffect(() => {
    alive.current = true;
    return () => void (alive.current = false);
  }, []);

  // A page opened while an apply runs (or after a reload mid-restart) picks the live progress up again.
  useEffect(() => {
    if (!net) return;
    if (net.state === "applying" && net.action && phase.kind !== "progress") {
      const p = net.action.params;
      // S2: without params the address is unknown — never fall back to a raw 0.0.0.0.
      setPhase({ kind: "progress", id: net.action.id, mode: p?.mode ?? "lan", bind: oneBind(p?.bind ?? net.bind), ports: p?.ports ?? net.ports, started: Date.now() });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [net?.state, net?.action?.id]);

  const open = phase.kind === "panel" || phase.kind === "busy" || phase.kind === "progress";
  useEffect(() => onPanel(open), [open, onPanel]);
  useEffect(() => {
    if (!focusPanel.current || phase.kind !== "panel") return;
    focusPanel.current = false;
    firstControl()?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase.kind]);
  // An unmounted panel leaves no control behind for the proxy card to call.
  useEffect(() => () => {
    if (control) control.current = null;
  }, [control]);

  // Live progress: poll every 1 s; while the app restarts the request fails → "Reconnecting…", every 2 s.
  useEffect(() => {
    if (phase.kind !== "progress") return;
    let t: ReturnType<typeof setTimeout> | null = null;
    const tick = setInterval(() => setNow(Date.now()), 1000);
    const poll = async () => {
      let delay = 1000;
      // S8 / S3: never spin for ever — after ~7 min the card stops watching, without claiming a failure.
      if (Date.now() - phase.started > GIVE_UP_MS) {
        setReconnecting(false);
        setPhase({ kind: "slow" });
        onChanged();
        return;
      }
      try {
        const n = await api.wyomingNetwork();
        if (!alive.current) return;
        setReconnecting(false);
        const a = n.action;
        const mine = a && (phase.id == null || a.id === phase.id);
        if (mine && a.status === "done") {
          setPhase({ kind: "done", mode: phase.mode, bind: phase.bind, ports: phase.ports, at: n.last_applied?.at ?? new Date().toISOString() });
          onChanged();
          return;
        }
        if (mine && (a.status === "failed" || a.status === "cancelled")) {
          setPhase({ kind: "failed", text: netErrorText(a.code, null, a.error ?? "") });
          onChanged();
          return;
        }
        setSteps(a && mine ? a.steps : null);
      } catch {
        if (!alive.current) return;
        setReconnecting(true);
        delay = 2000;
      }
      t = setTimeout(poll, delay);
    };
    t = setTimeout(poll, 1000);
    return () => {
      if (t) clearTimeout(t);
      clearInterval(tick);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase.kind === "progress" ? phase.id : null, phase.kind]);

  const usable = (net?.addresses ?? []).filter((a) => a.usable && a.address !== "0.0.0.0");
  /** The live bind is 0.0.0.0 (backend `bind_all` / warning `all_addresses`, e.g. the laptop today). */
  const allAddrs = !!net?.bind_all || !!net?.warnings.includes("all_addresses") || view.bind === "0.0.0.0";
  const openPanel = () => {
    const rec = usable.find((a) => a.recommended) ?? usable[0];
    // 0.0.0.0 is never offered as a choice: open on all addresses → preselect the recommended one.
    setAddr(view.lan && !allAddrs ? view.bind : rec?.address ?? "");
    setFrom(String(view.ports.from));
    setTo(String(view.ports.to));
    setErr(null);
    setPhase({ kind: "panel" });
  };

  /** W2: the error body with the blocking listeners' names, so the sentence can say which ones. */
  const withNames = (body: any) => {
    const ids: unknown = body?.ids;
    if (!Array.isArray(ids)) return body;
    const names = ids.map((id) => listeners.find((l) => l.id === id)?.name).filter((n): n is string => !!n);
    return { ...body, names };
  };

  async function apply(mode: "local" | "lan", wait = false) {
    const ports = { from: Number(from), to: Number(to) };
    if (mode === "lan") {
      if (!addr) return setErr({ field: "bind", text: "Pick the address Home Assistant should use." });
      if (!Number.isInteger(ports.from) || !Number.isInteger(ports.to) || ports.from < 1024 || ports.to > 65535 || ports.from > ports.to)
        return setErr({ field: "ports", text: netErrorText("invalid_ports", null, "") });
      if (ports.to - ports.from + 1 > MAX_PORT_SPAN) return setErr({ field: "ports", text: netErrorText("port_span", null, "") });
    }
    setSending(true);
    setErr(null);
    try {
      const body = mode === "lan" ? { mode, bind: addr, ports, ...(wait ? { wait: true } : {}) } : { mode, ...(wait ? { wait: true } : {}) };
      const r: WyNetworkPost = await api.applyWyomingNetwork(body);
      if (r.changed === false) {
        setPhase({ kind: "done", mode, bind: mode === "lan" ? addr : "127.0.0.1", ports: mode === "lan" ? ports : view.ports, at: r.network.last_applied?.at ?? null });
        onChanged();
      } else if (r.pending) {
        setPhase({ kind: "idle" });
        onChanged();
      } else {
        setSteps(r.network.action?.steps ?? null);
        setPhase({ kind: "progress", id: r.id ?? null, mode, bind: mode === "lan" ? addr : "127.0.0.1", ports: mode === "lan" ? ports : view.ports, started: Date.now() });
      }
    } catch (e) {
      const i = errInfo(e);
      if (i.status === 409 && (i.code === "jobs_running" || i.code === "helper_busy")) {
        // S4: with `wait: true` the backend also waits for a busy helper.
        setPhase({ kind: "busy", count: typeof i.body?.count === "number" ? i.body.count : 1, mode, why: i.code === "helper_busy" ? "helper" : "jobs" });
      } else {
        const f = i.field === "bind" || i.field === "ports" ? i.field : null;
        // No answer at all (the app is down or the network dropped): say so instead of the browser's words.
        const text = i.status === 0 && !i.code ? "Couldn't reach the app. Check that it is running, then try again." : netErrorText(i.code, withNames(i.body), i.text);
        // W-b: inside the address panel (incl. its busy state) the error stays in the panel. Anywhere else — Turn off,
        // a failed "Wait and apply" from the Turn off strip, a second try after an earlier failure — it replaces the
        // card's message, so a refusal is never invisible and an old message never lingers.
        const inPanel = phase.kind === "panel" || (phase.kind === "busy" && phase.mode === "lan");
        if (inPanel) setErr({ field: f, text });
        else setPhase({ kind: "failed", text });
      }
    } finally {
      setSending(false);
    }
  }

  async function dropPending() {
    setSending(true);
    try {
      await api.dropWyomingPending();
    } catch {
      /* already gone */
    } finally {
      setSending(false);
      onChanged();
    }
  }

  const pending = net?.pending ?? null;
  const progress = phase.kind === "progress" ? phase : null;
  const lanRow = view.lan;
  const disabledWhy = netDisabledWhy(view, net);
  function firstControl() {
    return document.getElementById(`${uid}-np`)?.querySelector<HTMLElement>("input:not(:disabled), select:not(:disabled), button:not(:disabled)") ?? null;
  }
  if (control) {
    control.current = {
      open: () => {
        const el = rowRef.current;
        el?.scrollIntoView?.({ block: "center" });
        if (disabledWhy) return;
        if (!open && !sending) {
          focusPanel.current = true;
          openPanel();
        } else firstControl()?.focus();
      },
    };
  }

  const row = lanRow ? (
    <div ref={rowRef} className="ha-net lan ha-x">
      {I.warn}
      <div className="ha-tx">
        <b>Network access · Your network · {allAddrs ? "Open on all network addresses" : <span className="mono">{view.bind}</span>}</b>
        <span>Ports {view.ports.from}–{view.ports.to}. Devices on your network can connect to these ports. Each listener still only accepts the addresses you allow.</span>
        {disabledWhy && <span className="ha-na">{disabledWhy}</span>}
      </div>
      <span className="ha-nb">
        <button type="button" className="btn sm" disabled={!!disabledWhy || open || sending} aria-expanded={phase.kind === "panel" || phase.kind === "busy"} aria-controls={`${uid}-np`} onClick={openPanel}>Change…</button>
        <button type="button" className="btn sm ghost" disabled={!!disabledWhy || open || sending} onClick={() => void apply("local")}>Turn off</button>
      </span>
    </div>
  ) : (
    <div ref={rowRef} className="ha-net ha-x">
      {I.lock}
      <div className="ha-tx">
        <b>Network access · Only this machine</b>
        <span>Home Assistant on another device can't connect yet.</span>
        {disabledWhy && <span className="ha-na">{disabledWhy}</span>}
      </div>
      <span className="ha-nb">
        <button type="button" className="btn sm" disabled={!!disabledWhy || open} aria-expanded={phase.kind === "panel" || phase.kind === "busy" || !!progress} aria-controls={`${uid}-np`} onClick={openPanel}>
          Let Home Assistant reach this machine…
        </button>
      </span>
    </div>
  );

  const macNote = mac && (view.lan || phase.kind === "panel") && (
    <div className="tmnote ha-x ha-amber">
      {I.warn}
      <div className="ha-tx">
        <b>This Mac can't see who is connecting</b>
        <span>Docker Desktop hides the caller's address, so allowlists can't protect these ports. Serve Home Assistant from the laptop instead: its allowlist works and its GPU is faster.</span>
        <div className="tmlinks">
          <button type="button" className="link" aria-expanded={why} onClick={() => setWhy((w) => !w)}>Why this happens</button>
        </div>
        {why && <p className="ha-why-more">Every connection from your network reaches the app through Docker Desktop's own gateway, so the app sees one address for every caller. On Linux, Docker passes the real address on.</p>}
      </div>
    </div>
  );

  let below: React.ReactNode = null;
  if (progress) {
    const shown = steps ?? [
      { key: "save", label: "Saving settings", status: "running" },
      { key: "restart", label: "Restarting the app", status: "pending" },
      { key: "check", label: "Checking the ports", status: "pending" },
    ];
    below = (
      <div className="ha-np ha-x" role="region" aria-label={progress.mode === "lan" ? "Opening ports" : "Closing ports"} id={`${uid}-np`}>
        <div className="w50-name">
          <b>{progress.mode === "lan" ? "Opening ports to your network" : "Closing ports"}</b>
          <span className={`w50-live${reconnecting ? " wait" : ""}`} role={reconnecting ? "status" : undefined}>
            <span className="dot" aria-hidden="true" />
            {reconnecting ? "Reconnecting…" : "Live"}
          </span>
          <span className="sp" />
          <span className="w50-exp">{fmtElapsed((now - progress.started) / 1000)}</span>
        </div>
        <ol className="w50-steps" aria-live="polite">
          {shown.map((s) => {
            const cls = s.status === "done" ? "done" : s.status === "running" ? "now" : s.status === "failed" ? "bad" : undefined;
            const v =
              s.key === "save" ? `${progress.mode === "lan" ? progress.bind ?? "your network" : "this machine only"} · ${progress.ports.from}–${progress.ports.to}`
              : s.key === "restart" && s.status === "running" ? "this page reconnects by itself (about 10 s)"
              : null;
            return (
              <li key={s.key} className={cls} aria-current={s.status === "running" ? "step" : undefined}>
                {s.status === "running" ? <span className="spin" aria-hidden="true" /> : <span className="w50-g" aria-hidden="true">{s.status === "done" ? I.tick : s.status === "failed" ? "✗" : ""}</span>}
                {s.label}
                {v && <span className="ha-v">{v}</span>}
              </li>
            );
          })}
        </ol>
      </div>
    );
  } else if (phase.kind === "done") {
    below = (
      <div className="w50-ok ha-x ha-done" role="status">
        {I.tick}
        <span>
          {phase.mode === "lan" ? (
            <><b>{phase.bind ? `Home Assistant can reach ${phase.bind}:${phase.ports.from}–${phase.ports.to}` : `Home Assistant can reach this machine on ports ${phase.ports.from}–${phase.ports.to}`}</b>{hm(phase.at) ? ` · ports checked ${hm(phase.at)}` : ""}</>
          ) : (
            <><b>Only this machine can reach the listeners now.</b>{hm(phase.at) ? ` · ${hm(phase.at)}` : ""}</>
          )}
        </span>
      </div>
    );
  } else if (phase.kind === "failed") {
    below = (
      <div className="ha-why red ha-x" role="alert" style={{ marginTop: 8 }}>
        {I.stop}
        <span><b>Couldn't change network access.</b> {phase.text}</span>
        <span className="sp" />
        <button type="button" className="btn sm" onClick={() => setPhase({ kind: "idle" })}>OK</button>
      </div>
    );
  } else if (phase.kind === "slow") {
    // S3: the change may still finish — amber, not "Couldn't change".
    below = (
      <div className="ha-why amber ha-x" role="status" style={{ marginTop: 8 }}>
        {I.warn}
        <span><b>Still running — check <code>make status</code>.</b> The change is taking longer than usual. This card catches up when you open it again.</span>
        <span className="sp" />
        <button type="button" className="btn sm" onClick={() => setPhase({ kind: "idle" })}>OK</button>
      </div>
    );
  } else if (phase.kind === "busy" && phase.mode === "local") {
    // C1: Turn off refused while a job runs (or the helper is busy, S4) — a short strip, not the address panel.
    below = (
      <div className="ha-why amber ha-x" role="alert" style={{ marginTop: 8 }}>
        {I.warn}
        {phase.why === "helper" ? (
          <span><b>The host helper is busy with another task.</b> Closing ports can wait until it is free.</span>
        ) : (
          <span><b>A transcription is running.</b> Closing ports waits for the transcription to finish: restarting now would stop it.</span>
        )}
        <span className="sp" />
        <button type="button" className="btn sm" disabled={sending} onClick={() => void apply("local", true)}>Wait and apply automatically</button>
        <button type="button" className="btn sm ghost" onClick={() => setPhase({ kind: "idle" })}>Cancel</button>
      </div>
    );
  } else if (phase.kind === "panel" || phase.kind === "busy") {
    const busy = phase.kind === "busy";
    const addrs = (net?.addresses ?? []).filter((a) => a.address !== "0.0.0.0");
    below = (
      <div className="ha-np ha-x" role="region" aria-labelledby={`${uid}-nq`} id={`${uid}-np`}>
        <h3 id={`${uid}-nq`}>Which address should Home Assistant use?</h3>
        {addrs.length === 0 ? (
          <p className="fh" style={{ margin: "0 0 12px" }}>No addresses detected yet. The host helper reports them; update it if this stays empty.</p>
        ) : (
          <div className="ha-addr" role="radiogroup" aria-labelledby={`${uid}-nq`}>
            {addrs.map((a) => {
              const t = addressLine(a);
              return (
                <label key={a.address} className={`radio${a.usable ? "" : " dis"}`}>
                  <input type="radio" name={`${uid}-addr`} checked={addr === a.address} disabled={!a.usable} onChange={() => { setAddr(a.address); setErr(null); }} />
                  <span>
                    <b className="mono">{a.address}</b> · {t.label}
                    {a.recommended && <> <span className="tag">recommended</span></>}
                    <small>{t.hint}</small>
                  </span>
                </label>
              );
            })}
          </div>
        )}
        {err?.field === "bind" && <span className="ferr" role="alert">{I.warn}{err.text}</span>}
        <div className="ha-ports">
          <span className="lab" id={`${uid}-pl`}>Ports</span>
          <span className={`field${err?.field === "ports" ? " bad" : ""}`}>
            <input className="mono" inputMode="numeric" value={from} aria-label="First port" aria-invalid={err?.field === "ports"} onChange={(e) => { setFrom(e.target.value); setErr(null); }} />
          </span>
          <span>–</span>
          <span className={`field${err?.field === "ports" ? " bad" : ""}`}>
            <input className="mono" inputMode="numeric" value={to} aria-label="Last port" aria-invalid={err?.field === "ports"} onChange={(e) => { setTo(e.target.value); setErr(null); }} />
          </span>
          <span className="fh">one per listener</span>
        </div>
        {err?.field === "ports" && <span className="ferr" role="alert">{I.warn}{err.text}</span>}
        <div className="w50-note amber">{I.warn} Devices on your network can connect to these ports. Each listener still only accepts the addresses you allow.</div>
        {busy && (
          <div className="ha-why amber" role="alert" style={{ marginTop: 10 }}>
            {I.warn}
            {phase.kind === "busy" && phase.why === "helper" ? (
              <span><b>The host helper is busy with another task.</b> Try again in a moment, or let the change apply when it is free.</span>
            ) : (
              <span><b>A transcription is running — try again when it finishes.</b> Restarting now would stop it.</span>
            )}
            <span className="sp" />
            <button type="button" className="btn sm" disabled={sending} onClick={() => void apply(phase.kind === "busy" ? phase.mode : "lan", true)}>Wait and apply automatically</button>
          </div>
        )}
        {err && err.field === null && <div className="ha-why red" role="alert" style={{ marginTop: 10 }}>{I.stop}<span>{err.text}</span></div>}
        <div className="ha-fbar">
          <span className="sp">{busy ? "" : "Detected by the host helper. Nothing changes until you apply."}</span>
          <button type="button" className="btn sm ghost" onClick={() => setPhase({ kind: "idle" })}>Cancel</button>
          <button type="button" className="btn sm primary" disabled={busy || sending || !addr} onClick={() => void apply("lan")}>
            {sending ? "Applying…" : "Apply — restarts the app (about 10 s)"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <>
      {row}
      {pending && phase.kind === "idle" && (
        <div className="ha-why amber ha-x ha-pending" role="status">
          {I.info}
          {pending.blocked ? (
            // W2: a listener enabled during the wait sits outside the new range — the change keeps waiting.
            <span>
              <b>This change is waiting.</b> {netErrorText("listeners_outside_range", withNames(pending.blocked), "")}
            </span>
          ) : (
            <span>
              <b>Waiting for the transcription to finish.</b> Then the app restarts by itself and {pending.mode === "lan" ? (oneBind(pending.bind) ? `opens ${pending.bind}:${pending.ports.from}–${pending.ports.to}` : `opens ports ${pending.ports.from}–${pending.ports.to}`) : "closes the ports"}.
            </span>
          )}
          <span className="sp" />
          <button type="button" className="btn sm ghost" disabled={sending} onClick={() => void dropPending()}>Don't wait</button>
        </div>
      )}
      {net?.state === "restart_needed" && phase.kind === "idle" && (
        <div className="ha-why amber ha-x" role="status">
          {I.warn}
          <span><b>Saved network settings aren't live yet.</b> Restart the app (make up) to use them.</span>
        </div>
      )}
      {below}
      {macNote}
    </>
  );
}
