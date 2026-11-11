/**
 * #56 + #60 (MU56, approved 2026-10-29/30): System → Connections → **Home Assistant (Wyoming)**. One card for
 * speech-to-text and text-to-speech listeners: the network access row (56b), the listeners table (56c, phone blocks
 * 56l), Add / Edit (56d/56e/60a/60c), the security strips (56f), Test (56g/60c), "Add it in Home Assistant" (56h),
 * Last requests (56i/60d), the error strips (56j) and the Mac note (56k).
 *
 * Reads `GET /api/wyoming` (+ `/api/wyoming/network`, `/api/tts/models`) on mount, then every 5 s while the
 * Connections tab is open. Every write is one of the listener routes in docs/API-CONTRACT.md.
 */
import { DEFER, useChange } from "../api/changes";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError } from "../api/client";
import { Switch } from "./Switch";
import { loadWorkers, pollResidency, useStore } from "../api/store";
import type { VoiceModels, WyListener, WyNetwork, WyOverview, WyRecentStt, WyRecentTts, WyTest } from "../api/types";
import { CopyButton } from "./ExportBar";
import { Icon } from "./Icons";
import { NetworkAccess, netDisabledWhy, type NetControl } from "./NetworkAccess";
import { LmProxyCard } from "./LmProxy";
import { useTileReport } from "./SystemLayout";
import { SkeletonRows, SysError } from "./SysStates";
import { I, ListenerForm, SamplePlayerProvider, useSamplePlayer, useSamplePlayerImpl, type FormSeed } from "./WyomingForm";
import { relTime } from "../lib/format";
import { fmtClock, isTurboAr, languageHintLine, listenerWorker, onArFallback, TURBO_AR_ID, TURBO_AR_NAME, turboArDownload, turboArRow, turboArState } from "../lib/turboAr";
import {
  clockOf,
  engineLabel,
  engineSub,
  errInfo,
  fallbackTag,
  fmtAudioSec,
  fmtMs,
  headerPill,
  isBindAll,
  langLabel,
  listenerStatus,
  modelShort,
  netView,
  requestsHint,
  stripText,
  sttOutcome,
  sttTestLine,
  testErr,
  ttsOutcome,
  ttsTestLine,
  voiceShort,
} from "../lib/wyoming";

/** S1: a poll request that hangs is aborted after 15 s, and a load still "running" after 20 s is treated as dead. */
const REQ_TIMEOUT_MS = 15_000;
const DEAD_LOAD_MS = 20_000;
/** Run one request with its own timeout; a timed-out request fails with a plain sentence. */
async function timed<T>(f: (signal: AbortSignal) => Promise<T>): Promise<T> {
  const ac = new AbortController();
  const t = setTimeout(() => ac.abort(), REQ_TIMEOUT_MS);
  try {
    return await f(ac.signal);
  } catch (e) {
    if (ac.signal.aborted) throw new Error("The app didn't answer in time.");
    throw e;
  } finally {
    clearTimeout(t);
  }
}
const openWorkersModels = () => {
  window.location.hash = "#/system?tab=workers";
};

function Pill({ tone, icon, text }: { tone: string; icon: "dot" | "stop" | "warn"; text: string }) {
  return (
    <span className={`pill ${tone}`}>
      {icon === "dot" ? <span className="dot" aria-hidden="true" /> : I[icon]}
      {text}
    </span>
  );
}

const kindTag = (
  <span className="ktag tts-kind" title="Home Assistant uses it as the pipeline's Text-to-speech">
    {I.spk}Text-to-speech
  </span>
);

function presetLabel(p: WyOverview["presets"][number]) {
  const eng = engineLabel(p);
  return p.type === "tts" ? `Speak · ${langLabel(p.language)} · ${eng}${p.voice ? ` (${voiceShort(p.voice)})` : ""}` : `${langLabel(p.language)} · ${eng}`;
}

type TestState = { busy: boolean; res?: WyTest; err?: string };

/**
 * `proxySlot` (#71 S2): where the LM Studio proxy card goes. Omitted → right after this card (standalone use);
 * null → nowhere yet (the System page's slot is not mounted); an element → portalled into it, so the proxy keeps
 * this card's shared state and context while it has its own section and tile.
 */
function placeProxy(slot: HTMLElement | null | undefined, card: React.ReactElement): React.ReactNode {
  if (slot === undefined) return card;
  return slot ? createPortal(card, slot, "lm-proxy") : null;
}

export function HomeAssistantCard({ active = true, proxySlot }: { active?: boolean; proxySlot?: HTMLElement | null }) {
  const uid = useId();
  const [ov, setOv] = useState<WyOverview | null>(null);
  const [loadErr, setLoadErr] = useState<{ missing: boolean; text: string } | null>(null);
  const [net, setNet] = useState<WyNetwork | null>(null);
  const [netAvail, setNetAvail] = useState(false);
  const [voices, setVoices] = useState<VoiceModels | null>(null);
  const [form, setForm] = useState<{ editing: WyListener | null; seed: FormSeed | null; focus?: "port" | "allow" | null; reloaded?: boolean } | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const [tests, setTests] = useState<Record<string, TestState>>({});
  const [rowBusy, setRowBusy] = useState<ReadonlySet<string>>(new Set());
  const busyOn = (id: string, on: boolean) =>
    setRowBusy((s) => {
      const n = new Set(s);
      if (on) n.add(id);
      else n.delete(id);
      return n;
    });
  const [rowErr, setRowErr] = useState<{ id: string; text: string } | null>(null);
  const [confirmAny, setConfirmAny] = useState<string | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const anyOpener = useRef<HTMLElement | null>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  /** #64 S4: the proxy card opens Network access through this, not by querying the DOM. */
  const netCtl = useRef<NetControl | null>(null);
  const workers = useStore((s) => s.workers) ?? [];
  const health = useStore((s) => s.health);
  const [arBusy, setArBusy] = useState(false);
  const player = useSamplePlayerImpl();
  const stopPlayer = useRef(player.stop);
  stopPlayer.current = player.stop;
  // S-c: leaving the Connections tab stops any sample that is playing.
  useEffect(() => {
    if (!active) stopPlayer.current();
  }, [active]);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => void (alive.current = false);
  }, []);

  /**
   * W1: every load and every write takes a ticket; an answer older than the newest one is dropped, so a slow poll
   * can never undo a switch flip or a save. `loading` lets the poll skip a tick while a load is still running.
   */
  const seq = useRef(0);
  /** W-a: the ticket of the load that is running (null when none). Cleared by its owner, whatever bumped `seq`. */
  const inflight = useRef<number | null>(null);
  /** S1: when the running load started (a load older than DEAD_LOAD_MS no longer holds the poll back). */
  const inflightAt = useRef(0);
  /** W2 / low: MW3 answered 404 — stop asking until the tab is opened again. */
  const netMissing = useRef(false);
  const bump = () => void (seq.current += 1);
  const load = useCallback(async (o: { recheckNet?: boolean } = {}) => {
    const my = ++seq.current;
    inflight.current = my;
    inflightAt.current = Date.now();
    try {
      try {
        const r = await timed((sig) => api.wyoming(sig));
        if (!alive.current || my !== seq.current) return;
        if (!r || !Array.isArray(r.listeners)) throw new ApiError(404, "not found");
        setOv({ ...r, warnings: r.warnings ?? [], presets: r.presets ?? [], reserved_ports: r.reserved_ports ?? [] });
        setLoadErr(null);
      } catch (e) {
        if (!alive.current || my !== seq.current) return;
        const i = errInfo(e);
        setLoadErr({ missing: i.status === 404, text: i.text });
      }
      if (netMissing.current && !o.recheckNet) return;
      try {
        const n = await timed((sig) => api.wyomingNetwork(sig));
        if (!alive.current || my !== seq.current) return;
        if (!n || !Array.isArray(n.addresses)) throw new ApiError(404, "not found");
        netMissing.current = false;
        setNet(n);
        setNetAvail(true);
      } catch (e) {
        if (!alive.current || my !== seq.current) return;
        // W2: only a 404 means "not in this version"; any other failure (the app restarting after an apply, a
        // network blip) keeps the last state.
        if (errInfo(e).status === 404) {
          netMissing.current = true;
          setNetAvail(false);
        }
      }
    } finally {
      if (inflight.current === my) inflight.current = null;
    }
  }, []);
  const loadVoices = useCallback(async () => {
    try {
      const v = await api.voiceModels();
      if (alive.current && v && Array.isArray(v.models)) setVoices(v);
    } catch {
      /* the form says "Loading the voices…" and Play stays off */
    }
  }, []);

  useEffect(() => {
    void loadVoices();
  }, [loadVoices]);
  // W6: read at once when the Connections tab opens (and on mount); a missing MW3 is re-checked then too.
  useEffect(() => {
    if (active || !ov) void load({ recheckNet: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, load]);
  // #69: the 5 s poll became events — a listener added, edited, (re)started, stopped or failing to bind, and its Recent
  // requests, here or elsewhere. Only while the Connections tab is open; the Network access panel holds it (the card
  // reads once the panel closes). An open listener form follows the change itself (#69a).
  const writing = useRef(false);
  writing.current = rowBusy.size > 0 || arBusy;
  useChange("wyoming", () => {
    // S1: a load still running after DEAD_LOAD_MS is dead (its answer is dropped by the newer ticket).
    const idle = inflight.current == null || Date.now() - inflightAt.current > DEAD_LOAD_MS;
    // W1: a load or a write in flight → DEFER (asked again shortly), so the event is never lost.
    return idle && !writing.current ? load() : DEFER;
  }, { enabled: active && !panelOpen, skipOwn: true });
  // The owner's original case: a voice downloaded on another device shows up in the Speak picker without a reload.
  useChange("voices", loadVoices);
  const onPanel = useCallback((o: boolean) => setPanelOpen(o), []);

  // P11 S1b: the native Mac worker sets Parakeet up with `make setup-parakeet`, so its copy differs.
  const workerKind = (id: string | null) => (id ? workers.find((x) => x.id === id) : workers.find((x) => x.is_default))?.kind ?? null;
  const workerName = (id: string | null) => {
    const w = id ? workers.find((x) => x.id === id) : workers.find((x) => x.is_default);
    return w ? w.name : id ? "a removed worker" : "the default worker";
  };
  const patchRow = (l: WyListener) => {
    bump();
    setOv((o) => (o ? { ...o, listeners: o.listeners.map((x) => (x.id === l.id ? l : x)) } : o));
  };

  async function toggle(l: WyListener) {
    busyOn(l.id, true);
    setRowErr(null);
    try {
      patchRow(await (l.enabled ? api.stopListener(l.id) : api.startListener(l.id)));
    } catch (e) {
      setRowErr({ id: l.id, text: errInfo(e).text });
    } finally {
      busyOn(l.id, false);
    }
  }
  async function patch(l: WyListener, body: Parameters<typeof api.updateListener>[1]) {
    busyOn(l.id, true);
    setRowErr(null);
    try {
      patchRow(await api.updateListener(l.id, body));
      if (body.allow_any) closeAny(l.id);
      else setConfirmAny(null);
    } catch (e) {
      setRowErr({ id: l.id, text: errInfo(e).text });
    } finally {
      busyOn(l.id, false);
    }
  }
  async function test(l: WyListener) {
    setTests((t) => ({ ...t, [l.id]: { busy: true } }));
    try {
      const res = await api.testListener(l.id);
      setTests((t) => ({ ...t, [l.id]: { busy: false, res } }));
      void load();
    } catch (e) {
      const i = errInfo(e);
      setTests((t) => ({ ...t, [l.id]: { busy: false, err: i.code ? testErr(i.code) : i.text } }));
    }
  }

  /** #68b3: "Got it" on the one-time switch note, remembered on the server for every device. */
  async function arSeen(lid: string) {
    setArBusy(true);
    setRowErr(null);
    try {
      const sw = await api.arSwitchSeen();
      bump();
      setOv((o) => (o ? { ...o, ar_switch: sw && typeof sw === "object" ? { ...sw, seen: true } : o.ar_switch ? { ...o.ar_switch, seen: true } : null } : o));
    } catch (e) {
      setRowErr({ id: lid, text: errInfo(e).text });
    } finally {
      setArBusy(false);
    }
  }
  /** #68b4: the amber strip's Download starts the listener's worker download (nothing downloads by itself). */
  async function arDownload(l: WyListener) {
    const w = listenerWorker(workers, l.worker_id);
    if (!w) return;
    setArBusy(true);
    setRowErr(null);
    try {
      await api.downloadModel(w.id, TURBO_AR_ID);
      pollResidency();
      void loadWorkers(true);
    } catch (e) {
      setRowErr({ id: l.id, text: errInfo(e).text });
    } finally {
      setArBusy(false);
    }
  }

  // #71 S6: the Home Assistant tile — the header pill's words, and how many listeners there are.
  const pill = ov ? headerPill(ov.listeners) : null;
  const nls = ov?.listeners.length ?? 0;
  useTileReport(
    "home-assistant",
    !ov
      ? loadErr
        ? loadErr.missing
          ? { tone: "off", word: "Not available" }
          : { tone: "bad", word: "Couldn't load" }
        : { loading: true }
      : {
          tone: pill!.tone === "ok" ? "ok" : pill!.tone === "bad" ? "bad" : "off",
          word: pill!.text[0].toUpperCase() + pill!.text.slice(1),
          value: nls ? `${nls} listener${nls === 1 ? "" : "s"}` : "no listeners yet",
        },
  );

  if (!ov) {
    // W6: the proxy card doesn't depend on Wyoming — it shows while the listeners load or fail to load. It sits at the
    // same place in the tree as below (Provider > section, LmProxyCard), so it is not remounted when they arrive.
    return (
      <SamplePlayerProvider player={player}>
        <section className="card ha" aria-labelledby={`${uid}-h`}>
          <div className="ch"><h2 id={`${uid}-h`}>Home Assistant (Wyoming)</h2><span className="note left">speech-to-text and text-to-speech for Assist</span></div>
          {/* #71-11: an older app is a note, not an error; a failed read is the one error strip with Try again. */}
          {loadErr?.missing ? (
            <div className="hint" role="status"><b>Not available in this app version.</b> Update the app (make up) to use Home Assistant.</div>
          ) : loadErr ? (
            <SysError onRetry={() => void load()}><b>Couldn't read the listeners.</b> {loadErr.text}</SysError>
          ) : (
            <SkeletonRows rows={3} label="Loading Home Assistant listeners…" />
          )}
        </section>
        {placeProxy(proxySlot, <LmProxyCard active={active} networkWhy={loadErr ? "Network access couldn't be read — open Home Assistant and use Try again." : "Network access is still loading."} noUrlText="The address shows once Network access loads." />)}
      </SamplePlayerProvider>
    );
  }

  const ls = ov.listeners;
  const view = netView(ov, net, netAvail);
  const mac = ov.platform === "darwin" || ov.warnings.includes("mac_peer_hidden");
  const macChips = mac && view.lan;
  // W4: when the app can't see the caller's real address (Docker Desktop on a Mac), the "last caller" is Docker's
  // gateway — a one-click "Add <peer>" would admit everyone. Only "Add an address…" is offered then.
  const peerVisible = ov.peer_visible !== false && !ov.warnings.includes("mac_peer_hidden");
  const hp = headerPill(ls);
  const full = ls.length >= (ov.limits?.max_listeners ?? 8);
  const addDisabled = !!form || panelOpen || full;
  // Supertonic S5 (owner Q1 = B): LFM3-Audio is retired, so an old `lfm3` preset from a stale API is never offered.
  const presets = ov.presets.filter((p) => p.available && !(p.type === "tts" && p.engine === "lfm3"));
  const openForm = (editing: WyListener | null, seed: FormSeed | null = null, focus: "port" | "allow" | null = null) => {
    // S5: an open form is never thrown away by another Edit / strip button.
    if (form) return;
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setForm({ editing, seed, focus });
    if (!voices) void loadVoices();
  };
  /** QA-3: after Cancel / Save / Remove, focus goes back to what opened the form (else to Add listener). */
  const closeForm = () => {
    player.stop(); // S-c
    setForm(null);
    const back = opener.current;
    setTimeout(() => {
      if (back && back.isConnected && !(back as HTMLButtonElement).disabled) back.focus();
      else addRef.current?.focus();
    }, 0);
  };
  /** S-b: after Cancel / Escape / a successful Allow any, focus goes back to the opener — or, once the strip is gone,
   *  to that listener's Edit button. */
  const closeAny = (id?: string) => {
    setConfirmAny(null);
    const back = anyOpener.current;
    setTimeout(() => {
      if (back?.isConnected) back.focus();
      else if (id) document.querySelector<HTMLElement>(`[data-edit="${id.replace(/"/g, "")}"]`)?.focus();
    }, 0);
  };
  // Never show 0.0.0.0 as the Host Home Assistant should use: fall back to the helper's recommended address.
  const bindAll = !!net?.bind_all || !!net?.warnings.includes("all_addresses") || isBindAll(view.bind);
  const hostForHa = !view.lan ? null : !bindAll ? view.bind : net?.addresses.find((a) => a.usable && a.recommended && !isBindAll(a.address))?.address ?? null;
  /** #64: the proxy offers the Home Assistant listeners' own addresses ("Add 192.168.1.60"). */
  const haAddrs = [...new Set(ls.flatMap((l) => l.allow))];
  /** #64b `Change…` / #64g `Let Home Assistant reach this machine…`: open the Network access panel above. */
  const openNetwork = () => netCtl.current?.open();
  const notPublished = ov.warnings.includes("not_published");
  const badRange = ov.warnings.includes("bad_port_range");

  const formEl = form && (
    <ListenerForm
      key={form.editing?.id ?? form.seed?.name ?? "new"}
      reloaded={!!form.reloaded}
      onFollow={(l, reload) => setForm((f) => (f ? { ...f, editing: l, reloaded: reload } : f))}
      editing={form.editing}
      seed={form.seed}
      focus={form.focus}
      ov={ov}
      voices={voices}
      workers={workers}
      openModels={openWorkersModels}
      onCancel={closeForm}
      onSaved={(l) => {
        bump();
        closeForm();
        setOv((o) => (o ? { ...o, listeners: o.listeners.some((x) => x.id === l.id) ? o.listeners.map((x) => (x.id === l.id ? l : x)) : [...o.listeners, l] } : o));
        void load();
      }}
      onRemoved={(id) => {
        bump();
        closeForm();
        setOv((o) => (o ? { ...o, listeners: o.listeners.filter((x) => x.id !== id) } : o));
        void load();
      }}
    />
  );

  return (
    <SamplePlayerProvider player={player}>
      <section className="card ha" id="ha-card" aria-labelledby={`${uid}-h`}>
        <div className="ch">
          <h2 id={`${uid}-h`}>Home Assistant (Wyoming)</h2>
          <span className="note left">speech-to-text and text-to-speech for Assist</span>
          <span className="end">
            <Pill tone={hp.tone} icon={hp.icon} text={hp.text} />
            <button ref={addRef} type="button" className="btn sm primary" disabled={addDisabled} aria-disabled={addDisabled} title={full ? "That's the most listeners this app runs." : undefined} onClick={() => openForm(null)}>
              Add listener
            </button>
          </span>
        </div>
        <NetworkAccess view={view} net={net} mac={mac} listeners={ls} onPanel={onPanel} onChanged={() => void load({ recheckNet: true })} control={netCtl} />
        {notPublished && (
          <div className="ha-why amber ha-x" role="status" style={{ marginTop: 8 }}>
            {I.warn}
            <span><b>The listener ports aren't published yet,</b> so nothing outside the app can reach them. Apply Network access once to publish them.</span>
          </div>
        )}
        {badRange && (
          <div className="ha-why amber ha-x" role="status" style={{ marginTop: 8 }}>
            {I.warn}
            <span><b>The saved port range isn't valid,</b> so the app uses {ov.ports.from}–{ov.ports.to}. Apply Network access again to fix it.</span>
          </div>
        )}
        {ov.farfield && ls.some((l) => l.type === "stt") && (
          <FarfieldRow enhance={ov.farfield.enhance} onChanged={(v) => setOv((o) => (o ? { ...o, farfield: { enhance: v, from: "saved" } } : o))} />
        )}
        <div style={{ marginTop: 12 }}>
          {ls.length === 0 ? (
            <>
              {!form && (
                <div className="sempty">
                  <div className="ic">{I.home}</div>
                  <h3>No listeners yet</h3>
                  <p>A listener is a port Home Assistant connects to: one to hear Assist, one to speak its answers.</p>
                  {presets.length > 0 && (
                    <div className="ha-pre">
                      {presets.map((p) => (
                        <button
                          type="button"
                          key={p.key}
                          className={`btn${p.type === "tts" ? " tts-speak" : ""}`}
                          disabled={panelOpen}
                          onClick={() => openForm(null, { type: p.type, name: p.name, port: p.port, language: p.language, model: p.model, voice: p.voice, engine: p.engine, fallback_model: p.fallback_model ?? null })}
                        >
                          {presetLabel(p)} <small>:{p.port}</small>
                        </button>
                      ))}
                    </div>
                  )}
                  <p className="hint2" style={{ marginTop: 10 }}>
                    Presets fill in the form for your pipelines.
                    {(() => {
                      // #64i: the English preset on Parakeet names its fallback.
                      const pk = presets.find((p) => p.type === "stt" && p.engine === "parakeet");
                      return pk ? ` ${langLabel(pk.language)} falls back to ${engineLabel({ type: "stt", engine: "whisper", model: pk.fallback_model ?? "turbo" })}.` : "";
                    })()}{" "}
                    Speak gives Assist a voice.
                  </p>
                </div>
              )}
              {formEl}
            </>
          ) : (
            <>
              <div className="tw">
                <table className="dt ha-lt">
                  <thead>
                    <tr>
                      <th>Listener</th><th>Port</th><th>Language</th><th>Engine</th><th>Allowed</th><th>Status</th><th>Last request</th>
                      <th><span className="sr">On</span></th><th><span className="sr">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {ls.map((l) => {
                      const st = listenerStatus(l);
                      const isOpen = open.has(l.id);
                      const t = tests[l.id];
                      const last = l.recent?.[0];
                      const lanOpen = ov.warnings.includes(`lan_open:${l.id}`);
                      const strip = st.strip;
                      const subs: React.ReactNode[] = [];
                      const arSw = ov.ar_switch;
                      // #68b3 A: the one-time note under the first switched listener, until Got it (not while 68b4 shows).
                      const arNote =
                        !!arSw && !arSw.seen && arSw.listener_ids[0] != null && ls.find((x) => arSw.listener_ids.includes(x.id) && isTurboAr(x.model))?.id === l.id && strip?.kind !== "not_downloaded";
                      if (arNote) {
                        const names = ls.filter((x) => arSw!.listener_ids.includes(x.id) && isTurboAr(x.model)).map((x) => x.name);
                        const who = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
                        subs.push(
                          <div key="arsw" className="ha-why p68-info" role="status">
                            {I.info}
                            <span><b>{`${who} now ${names.length > 1 ? "use" : "uses"} ${TURBO_AR_NAME}.`}</b> It keeps the dialect words Large-v3 turned into formal Arabic. To go back, Edit → Whisper Large-v3.</span>
                            <span className="sp" />
                            <button type="button" className="btn sm" disabled={arBusy} onClick={() => void arSeen(l.id)}>Got it</button>
                          </div>,
                        );
                      }
                      if (strip?.kind === "not_downloaded") {
                        const tx = stripText(l, strip.kind, { workerName: workerName(l.worker_id), bind: view.bind, bindAll });
                        const w = listenerWorker(workers, l.worker_id);
                        const ast = turboArState(turboArRow(w), turboArDownload(w, health));
                        const progress =
                          ast.kind === "downloading" ? `Downloading · 1 of 2 · ${ast.pct}%`
                          : ast.kind === "verifying" ? "Checking the download · 1 of 2"
                          : ast.kind === "converting" ? `Converting · 2 of 2 · about a minute${ast.elapsed != null ? ` · ${fmtClock(ast.elapsed)}` : ""}`
                          : null;
                        const failed = ast.kind === "download_failed" || ast.kind === "conversion_failed" || ast.kind === "checksum_mismatch" || ast.kind === "convertible";
                        subs.push(
                          <div key="strip" className="ha-why amber" role="status">
                            {I.warn}
                            <span><b>{tx.b}</b>{tx.rest}{progress && <span className="p68-prog"> {progress}</span>}</span>
                            <span className="sp" />
                            {/* S4: a row already ready (engine_state not refreshed yet) offers no Download */}
                            {progress || ast.kind === "ready" ? null : failed || !w ? (
                              <button type="button" className="btn sm" onClick={openWorkersModels}>Open Workers &amp; models</button>
                            ) : (
                              <button type="button" className="btn sm" disabled={arBusy} aria-label={`Download ${TURBO_AR_NAME} (3.2 GB)`} onClick={() => void arDownload(l)}><Icon name="dl" />Download</button>
                            )}
                          </div>,
                        );
                      } else if (strip) {
                        const tx = stripText(l, strip.kind, { workerName: workerName(l.worker_id), workerNative: workerKind(l.worker_id) === "native", bind: view.bind, bindAll });
                        subs.push(
                          <div key="strip" className={`ha-why ${strip.tone}`} role={strip.tone === "red" ? "alert" : "status"}>
                            {strip.tone === "red" ? I.stop : I.warn}
                            <span><b>{tx.b}</b>{tx.rest}</span>
                            <span className="sp" />
                            {strip.kind === "refused" && (
                              <>
                                {l.last_denied?.peer && peerVisible ? (
                                  <button type="button" className="btn sm" disabled={rowBusy.has(l.id)} onClick={() => void patch(l, { allow: [...l.allow, l.last_denied!.peer] })}>Add {l.last_denied.peer}</button>
                                ) : (
                                  <button type="button" className="btn sm" disabled={!!form} onClick={() => openForm(l, null, "allow")}>Add an address…</button>
                                )}
                                <button type="button" className="btn sm ghost danger" onClick={(e) => { anyOpener.current = e.currentTarget; setConfirmAny(l.id); }}>Allow any address…</button>
                              </>
                            )}
                            {(strip.kind === "port" || strip.kind === "bind") && <button type="button" className="btn sm" disabled={!!form} onClick={() => openForm(l, null, "port")}>Edit port</button>}
                            {(strip.kind === "engine" || strip.kind === "fallback") &&
                              ((l.engine === "parakeet" || isTurboAr(l.model)) && l.engine_state?.reason === "not_supported" ? (
                                <button type="button" className="btn sm" disabled={!!form} onClick={() => openForm(l)}>Pick another worker</button>
                              ) : (
                                <button type="button" className="btn sm" onClick={openWorkersModels}>Open Workers &amp; models</button>
                              ))}
                          </div>,
                        );
                      }
                      if (lanOpen && !strip) {
                        subs.push(
                          <div key="any" className="ha-why red" role="status">
                            {I.warn}
                            <span><b>Any device on your network can use this listener</b>{l.type === "tts" ? "." : " and get back what it heard."}</span>
                            <span className="sp" />
                            <button type="button" className="btn sm" disabled={!!form} onClick={() => openForm(l, null, "allow")}>Limit to Home Assistant</button>
                          </div>,
                        );
                      }
                      if (confirmAny === l.id) {
                        subs.push(
                          <div key="conf" className="confirm" role="alertdialog" aria-labelledby={`${uid}-ca-${l.id}`} style={{ margin: 0 }} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); closeAny(); } }}>
                            <p id={`${uid}-ca-${l.id}`}><b>Anyone on your network will be able to use this listener.</b> Allow?</p>
                            <div className="cbtns">
                              <button type="button" className="btn sm" autoFocus onClick={() => closeAny()}>Cancel</button>
                              <button type="button" className="btn sm dangerfill" disabled={rowBusy.has(l.id)} onClick={() => void patch(l, { allow_any: true })}>Allow any address</button>
                            </div>
                          </div>,
                        );
                      }
                      if (rowErr?.id === l.id) subs.push(<div key="err" className="ha-why red" role="alert">{I.stop}<span>{rowErr.text}</span></div>);
                      if (t && !t.busy) subs.push(<TestLine key="test" l={l} t={t} />);
                      if (isOpen) subs.push(<Details key="det" l={l} host={hostForHa} lan={view.lan} />);
                      const hasSub = subs.length > 0;
                      return (
                        <ListenerRows
                          key={l.id}
                          l={l}
                          st={st}
                          last={last}
                          mac={macChips}
                          isOpen={isOpen}
                          testing={!!t?.busy}
                          busy={rowBusy.has(l.id)}
                          engineSubText={engineSub(l, workerName)}
                          engineNote={onArFallback(l) ? "Large-v3 answers until it's downloaded" : null}
                          sub={hasSub ? <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>{subs}</div> : null}
                          onToggle={() => void toggle(l)}
                          onTest={() => void test(l)}
                          editDisabled={!!form}
                          onEdit={() => openForm(l)}
                          onDetails={() => setOpen((s) => { const n = new Set(s); if (n.has(l.id)) n.delete(l.id); else n.add(l.id); return n; })}
                        />
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {formEl}
            </>
          )}
        </div>
        <div className="hint top">Each listener is one Wyoming service. Text is never written to the logs.</div>
      </section>
      {placeProxy(proxySlot, <LmProxyCard active={active} hostForHa={hostForHa} haAddrs={haAddrs} onNetwork={openNetwork} networkWhy={netDisabledWhy(view, net)} />)}
    </SamplePlayerProvider>
  );
}

function ListenerRows({
  l, st, last, mac, isOpen, testing, busy, engineSubText, engineNote, sub, editDisabled, onToggle, onTest, onEdit, onDetails,
}: {
  /** #68b4: the amber line under the engine while Large-v3 answers for Turbo · Arabic dialects. */
  engineNote?: string | null;
  editDisabled: boolean;
  l: WyListener;
  st: ReturnType<typeof listenerStatus>;
  last: WyRecentStt | WyRecentTts | undefined;
  mac: boolean;
  isOpen: boolean;
  testing: boolean;
  busy: boolean;
  engineSubText: string;
  sub: React.ReactNode;
  onToggle: () => void;
  onTest: () => void;
  onEdit: () => void;
  onDetails: () => void;
}) {
  const tts = l.type === "tts";
  const lastSub = last ? (tts ? fmtMs((last as WyRecentTts).gen_ms) : fmtMs((last as WyRecentStt).latency_ms)) : null;
  // #64l / P11 S5: a Parakeet listener's last request names the model that answered, tagged when it fell back.
  // #68b4: so does a Turbo · Arabic dialects listener (Large-v3 answers while it isn't downloaded).
  // Only when Large-v3 answered for it: the cell then names Large-v3 with the fallback chip (the mockup's 68b4).
  const lastAny = !tts ? (last as WyRecentStt | undefined) : undefined;
  const lastStt = l.engine === "parakeet" || (isTurboAr(l.model) && !!lastAny?.fallback_reason) ? lastAny : undefined;
  const lastTag = lastStt?.outcome === "ok" ? fallbackTag(lastStt) : undefined;
  return (
    <>
      <tr className={`ha-main${tts ? " tts-tts" : ""}${sub ? " ha-hasSub" : ""}`}>
        <td className="ha-nm">
          <b>{l.name}</b>
          {tts && kindTag}
          <small>Home Assistant shows “{l.name}”</small>
        </td>
        <td className="ha-meta" data-l="Port"><span className="ha-port">{l.port}</span></td>
        <td className="ha-meta" data-l="Language">{langLabel(l.language)} <span className="ktag" style={{ marginLeft: 4 }}>{l.language}</span></td>
        <td className="ha-meta" data-l="Engine">
          {engineLabel(l)}
          <small>{engineSubText}</small>
          {engineNote && <span className="p68-was p68-amb">{engineNote}</span>}
        </td>
        <td className="ha-meta" data-l="Allowed">
          {l.allow_any ? (
            <span className="chip ha-any">{I.warn} Any address</span>
          ) : l.allow.length === 0 ? (
            <span className="sub" style={{ color: "var(--muted)" }}>this machine only</span>
          ) : (
            <>
              {l.allow.map((a) => <span key={a} className={`chip${mac ? " ha-unk" : ""}`}>{a}</span>)}
              {mac && <small>not checked on a Mac</small>}
            </>
          )}
        </td>
        <td className="ha-st"><Pill tone={st.tone} icon={st.icon} text={st.text} /></td>
        <td className="ha-meta" data-l="Last request">
          {last ? (
            <>
              {relTime(last.at)}
              <small>
                {lastSub}
                {lastStt?.model && ` · ${modelShort(lastStt.model)}`}
                {lastTag && <span className="ha-fb" title={lastTag}>fallback</span>}
              </small>
            </>
          ) : (
            <span style={{ color: "var(--muted)" }}>none yet</span>
          )}
        </td>
        <td className="ha-on">
          <span className="sw2">
            <input type="checkbox" checked={l.enabled} disabled={busy} aria-label={`${l.name} on`} onChange={onToggle} />
            <i />
          </span>
        </td>
        <td className="ha-a">
          <div className="ha-acts">
            <button type="button" className="btn sm" disabled={testing || !l.enabled} title={l.enabled ? undefined : "Turn it on first"} onClick={onTest}>{testing ? "Testing…" : "Test"}</button>
            <button type="button" className="btn sm ghost" disabled={editDisabled} title={editDisabled ? "Finish or cancel the open form first" : undefined} onClick={onEdit} aria-label={`Edit ${l.name}`} data-edit={l.id}>Edit</button>
            <button type="button" className="btn sm ghost" aria-expanded={isOpen} aria-label={`Details for ${l.name}`} onClick={onDetails}>Details{I.chev}</button>
          </div>
        </td>
      </tr>
      {sub && (
        <tr className="ha-sub">
          <td colSpan={9}>{sub}</td>
        </tr>
      )}
    </>
  );
}

function TestLine({ l, t }: { l: WyListener; t: TestState }) {
  const pl = useSamplePlayer();
  const key = `test:${l.id}`;
  if (t.err) {
    return <p className="wtest ha-t" role="status"><span className="tres bad">{I.x}Test failed</span> · {t.err}</p>;
  }
  const r = t.res!;
  if (r.kind === "tts") {
    const v = ttsTestLine(r);
    return (
      <p className="wtest ha-t" role="status">
        <span className={`tres ${v.ok ? "ok" : "bad"}`}>{v.ok ? I.tick : I.x}{v.ok ? "Test passed" : "Test failed"}</span> · {v.text}
        {v.ok && r.audio_url && (
          pl.playing === key || pl.loading === key ? (
            <button type="button" className="btn sm tts-play" aria-pressed="true" aria-label="Stop the test audio" onClick={pl.stop}>{I.sq}Stop</button>
          ) : (
            <button type="button" className="btn sm tts-play" aria-label="Play the test audio" onClick={() => void pl.start(key, r.audio_url!)}>{I.play}Play</button>
          )
        )}
        {/* S6: a failed playback says why, on its own line. */}
        {pl.err?.key === key && <span className="ferr" role="alert">{I.warn}{pl.err.text}</span>}
      </p>
    );
  }
  const v = sttTestLine(r, l.language);
  return (
    <p className="wtest ha-t" role="status">
      <span className={`tres ${v.ok ? "ok" : "bad"}`}>{v.ok ? I.tick : I.x}{v.ok ? "Test passed" : "Test failed"}</span> · {v.text}
    </p>
  );
}

function Details({ l, host, lan }: { l: WyListener; host: string | null; lan: boolean }) {
  const tts = l.type === "tts";
  return (
    <div className="ha-det">
      <div>
        <div className="subh">Add it in Home Assistant</div>
        <ol className="ha-steps">
          <li><span>Settings → <b>Devices &amp; services</b> → <b>Add integration</b> → <b>Wyoming Protocol</b></span></li>
          <li>
            {host ? (
              <span>
                Enter these, then <b>Submit</b>:<br />
                <span className="ha-cp"><span className="lab">Host</span><code>{host}</code><CopyButton text={host} label="Copy" icon={false} ariaLabel="Copy host" /></span>
                <span className="ha-cp"><span className="lab">Port</span><code>{l.port}</code><CopyButton text={String(l.port)} label="Copy" icon={false} ariaLabel="Copy port" /></span>
              </span>
            ) : (
              lan ? (
                // S-f: listening on every address (0.0.0.0) and no address detected — never show 0.0.0.0 as the Host.
                <span>Enter <b>this machine's address on your network</b> as the Host (it listens on every address), port <code>{l.port}</code>, then <b>Submit</b>.</span>
              ) : (
                <span><b>Turn on Network access first</b> (above): Home Assistant on another device can't reach this machine yet. Port <code>{l.port}</code>.</span>
              )
            )}
          </li>
          <li>
            <span>
              Settings → <b>Voice assistants</b> → <b>{langLabel(l.language)}</b> → {tts ? <>Text-to-speech: <b>{l.name}</b> · Voice: <b>{voiceShort(l.voice)}</b></> : <>Speech-to-text: <b>{l.name}</b></>}
            </span>
          </li>
          {l.engine === "parakeet" && (
            <li><span>Home Assistant lists <b>Parakeet v2 (English)</b> for this entry; the {modelShort(l.fallback_model ?? "turbo")} fallback isn't listed.</span></li>
          )}
        </ol>
        <div className="hint">
          {tts
            ? `Each port is its own Wyoming entry: add this one next to your speech-to-text listener. Home Assistant lists all the voices; the one picked there wins.${l.engine === "paradee" ? " Already use Paradee on the Pi? Replace that Wyoming entry with this one." : ""}`
            : "The host is the address you chose in Network access. Home Assistant doesn't find it by itself: add it by host and port."}
        </div>
      </div>
      <div>
        <div className="subh">Last requests</div>
        {!l.recent?.length ? (
          <div className="ha-none">No requests yet. Ask your voice assistant something, or press Test.</div>
        ) : tts ? (
          <div className="tw">
            <table className="dt ha-rq tts-rq">
              <thead><tr><th>Time</th><th>From</th><th className="num">Characters</th><th>Voice</th><th className="num">Audio</th><th className="num">Generation</th><th>Result</th></tr></thead>
              <tbody>
                {(l.recent as WyRecentTts[]).map((r, i) => {
                  const o = ttsOutcome(r);
                  return (
                    <tr key={`${r.at}-${i}`}>
                      <td className="mono">{clockOf(r.at)}</td>
                      <td className="mono">{r.peer}</td>
                      <td className={`num mono${r.chars == null ? " tts-na" : ""}`} data-u="characters">{r.chars ?? "–"}</td>
                      <td className="tts-vt">
                        {voiceShort(r.voice)}
                        {r.voice_source === "ha" && <small>asked by Home Assistant</small>}
                        {r.voice_source === "unknown" && <small>asked for {r.requested_voice ?? "an unknown voice"}</small>}
                      </td>
                      <td className={`num mono${r.audio_sec == null ? " tts-na" : ""}`} data-u="audio">{fmtAudioSec(r.audio_sec)}</td>
                      <td className={`num mono${r.gen_ms == null ? " tts-na" : ""}`} data-u="to generate">{fmtMs(r.gen_ms)}</td>
                      <td><span className={`tres ${o.ok ? "ok" : "bad"}`}>{o.text}</span>{o.sub && <span className="ha-sm" style={{ display: "inline", marginLeft: 6 }}>{o.sub}</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="tw">
            <table className="dt ha-rq">
              <thead><tr><th>Time</th><th>From</th><th className="num">Length</th><th>Engine</th><th className="num">Latency</th><th>Result</th><th>Heard</th></tr></thead>
              <tbody>
                {(l.recent as WyRecentStt[]).map((r, i) => {
                  const o = sttOutcome(r);
                  const ask = languageHintLine(r, l.language);
                  return (
                    <tr key={`${r.at}-${i}`}>
                      <td className="mono">{clockOf(r.at)}</td>
                      <td className="mono">{r.peer}</td>
                      <td className="num mono">{fmtAudioSec(r.audio_sec)}</td>
                      <td>{modelShort(r.model)}</td>
                      <td className="num mono">{fmtMs(r.latency_ms)}</td>
                      <td>
                        <span className={`tres ${o.ok ? "ok" : "bad"}`}>{o.text}</span>
                        {o.tag && <span className="ha-fb">{o.tag}</span>}
                        {/* #68c: neutral, only when Home Assistant's language hint differs from the listener's */}
                        {ask && <span className="p68-ask">{ask}</span>}
                        <LevelTag level={r.level} />
                      </td>
                      <td className="ha-txt">{r.heard ? `“${r.heard}”` : <span style={{ color: "var(--faint)" }}>–</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {!!l.denied && (
          <div className="ha-den">
            <b>{l.denied} blocked</b> · not in allowlist{l.last_denied ? ` · last from ${l.last_denied.peer}, ${clockOf(l.last_denied.at)}` : ""}
          </div>
        )}
        <div className="hint">{requestsHint(l)}</div>
      </div>
    </div>
  );
}

const dbNum = (v: number | null | undefined) => (v == null ? null : Math.round(v));
const signed = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `\u2212${-n}` : "0");
const minus = (n: number) => (n < 0 ? `\u2212${-n}` : `${n}`);

/**
 * Clean-up batch (#70): the one global switch for the far-field boost. Applies to the next utterance, no restart. A write
 * that fails puts the switch back and says why. Off brings back the old fixed gate: quiet commands from across the room
 * can be thrown away, so the hint says so.
 */
function FarfieldRow({ enhance, onChanged }: { enhance: boolean; onChanged: (v: boolean) => void }) {
  const uid = useId();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const flip = async (next: boolean) => {
    setBusy(true);
    setErr(null);
    onChanged(next);
    try {
      await api.saveSettings({ wyoming_enhance: next });
    } catch (e) {
      onChanged(!next);
      setErr(`Couldn't change it: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="ha-ff" role="group" aria-labelledby={`${uid}-l`}>
      <div className="ha-ffl">
        <b id={`${uid}-l`}>Hear quiet commands from across the room</b>
        <span id={`${uid}-d`} className="muted">
          {enhance
            ? "Quiet speech is boosted before it is transcribed. Applies to every speech-to-text listener, from the next request."
            : "Boost is off: quiet commands from across the room may be thrown away (about 3 in 10 in testing). Applies to every speech-to-text listener."}
        </span>
      </div>
      <Switch checked={enhance} disabled={busy} describedBy={`${uid}-d`} labelledBy={`${uid}-l`} onChange={(v) => void flip(v)} />
      {err && <span className="err" role="alert">{err}</span>}
    </div>
  );
}

/** #70: the short label for a Recent row's audio level, null for no tag. */
export function levelLabel(lv: WyRecentStt["level"]): string | null {
  if (!lv || !lv.reason) return null;
  if (lv.reason === "off") return "boost off";      // clean-up batch: say so while the switch is off (muted tag)
  let t: string;
  if (lv.dropped === "no_speech") return "no speech heard";      // Whisper itself judged the boosted audio not to be speech
  if (lv.reason === "too_quiet") t = "too quiet to hear";
  else if (lv.reason === "low_snr") t = "noisy room";
  else if (lv.reason === "short") t = "too short";
  else if (lv.reason === "steady" || lv.reason === "not_speech") t = "no speech heard";
  else if (lv.reason === "boost" && lv.in_dbfs != null && lv.in_dbfs < -35) t = `quiet input \u00b7 ${signed(dbNum(lv.gain_db) ?? 0)} dB`;
  else if (lv.reason === "boost" || lv.reason === "ok") t = "level ok";
  else return null;
  if ((lv.denoise_db ?? 0) > 0) t += " \u00b7 noise reduced";
  return t;
}

/** #70: the full numbers, e.g. "in −41 dBFS · peak −18 · SNR 14 dB · +14 dB". */
export function levelDetail(lv: WyRecentStt["level"]): string {
  if (!lv) return "";
  const parts: string[] = [];
  const i = dbNum(lv.in_dbfs), p = dbNum(lv.peak_dbfs), s = dbNum(lv.snr_db), g = dbNum(lv.gain_db), d = dbNum(lv.denoise_db);
  if (i != null) parts.push(`in ${minus(i)} dBFS`);
  if (p != null) parts.push(`peak ${minus(p)}`);
  if (s != null) parts.push(`SNR ${s} dB`);
  if (g != null) parts.push(`${signed(g)} dB`);
  if (d != null && d > 0) parts.push(`noise \u2212${d} dB`);
  if (lv.limited) parts.push("limited");
  return parts.join(" \u00b7 ");
}

function LevelTag({ level }: { level: WyRecentStt["level"] }) {
  const label = levelLabel(level);
  if (!label) return null;
  const detail = levelDetail(level);
  return (
    <span className={`ha-fb ha-lv${level?.reason === "off" ? " ha-lv-off" : ""}`} title={detail || undefined}>{label}</span>
  );
}
