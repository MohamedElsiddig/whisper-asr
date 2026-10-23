import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { cleanMicLabel, QuietWatch } from "./mics";

// ============================================================ state machine (pure, unit-tested)
export type RecMode = "mic" | "call";
export type RecPhase = "idle" | "mic" | "picking" | "recording" | "error";
/** System-audio side in call mode: ok, no audio track shared, silent > 4 s, or the user stopped sharing. */
export type CallStatus = "ok" | "none" | "silent" | "ended";

export interface RecState {
  phase: RecPhase;
  mode: RecMode;
  call: CallStatus | null;
  retrying: boolean; // a new share dialog is open while the mic keeps recording
  error: string | null;
  notice: string | null;
}

export type RecEvent =
  | { t: "start"; mode: RecMode }
  | { t: "mic_ok" }
  | { t: "mic_fail"; error: string }
  | { t: "pick_ok"; audio: boolean }
  | { t: "pick_cancel" }
  | { t: "pick_fail"; error: string }
  | { t: "call_silent" }
  | { t: "call_signal" }
  | { t: "call_ended" }
  | { t: "retry" }
  | { t: "stop" }
  | { t: "discard" };

export const initialRec: RecState = { phase: "idle", mode: "mic", call: null, retrying: false, error: null, notice: null };

export function recReducer(s: RecState, e: RecEvent): RecState {
  switch (e.t) {
    case "start":
      if (s.phase !== "idle" && s.phase !== "error") return s;
      return { ...initialRec, phase: "mic", mode: e.mode };
    case "mic_ok":
      if (s.phase !== "mic") return s;
      return s.mode === "call" ? { ...s, phase: "picking" } : { ...s, phase: "recording", call: null };
    case "mic_fail":
      return s.phase === "mic" ? { ...initialRec, mode: s.mode, phase: "error", error: e.error } : s;
    case "pick_ok":
      if (s.phase === "picking" || (s.phase === "recording" && s.retrying)) return { ...s, phase: "recording", call: e.audio ? "ok" : "none", retrying: false };
      return s;
    case "pick_cancel":
      if (s.phase === "picking") return { ...initialRec, mode: s.mode, notice: "Screen sharing was cancelled, so nothing was recorded. Pick Entire screen and turn on Share system audio, or switch to Mic only." };
      if (s.phase === "recording" && s.retrying) return { ...s, retrying: false };
      return s;
    case "pick_fail":
      if (s.phase === "picking") return { ...initialRec, mode: s.mode, phase: "error", error: e.error };
      if (s.phase === "recording" && s.retrying) return { ...s, retrying: false };
      return s;
    case "call_silent":
      return s.phase === "recording" && s.call === "ok" ? { ...s, call: "silent" } : s;
    case "call_signal":
      return s.phase === "recording" && s.call === "silent" ? { ...s, call: "ok" } : s;
    case "call_ended":
      return s.phase === "recording" && s.mode === "call" ? { ...s, call: "ended" } : s;
    case "retry":
      return s.phase === "recording" && s.mode === "call" && !s.retrying ? { ...s, retrying: true } : s;
    case "stop":
    case "discard":
      return { ...initialRec, mode: s.mode };
  }
}

/** The amber warning shows while call audio is missing, silent or stopped. */
export const callWarning = (s: RecState) => s.phase === "recording" && s.mode === "call" && (s.call === "none" || s.call === "silent" || s.call === "ended");

// ============================================================ capability + preference
/** System audio capture works in Chromium browsers (Chrome, Brave, Edge); Safari and Firefox on macOS give no audio. */
export function supportsCallAudio(nav: Navigator | undefined = typeof navigator === "undefined" ? undefined : navigator): boolean {
  if (!nav?.mediaDevices || typeof nav.mediaDevices.getDisplayMedia !== "function") return false;
  const brands = (nav as Navigator & { userAgentData?: { brands?: { brand: string }[] } }).userAgentData?.brands;
  if (brands?.some((b) => /Chromium|Google Chrome|Brave|Microsoft Edge/.test(b.brand))) return true;
  return /Chrome\/|Chromium\//.test(nav.userAgent) && !/Firefox\//.test(nav.userAgent);
}

const SRC_KEY = "recSrc";
export function readRecMode(): RecMode {
  try {
    return localStorage.getItem(SRC_KEY) === "call" ? "call" : "mic";
  } catch {
    return "mic";
  }
}
export function saveRecMode(m: RecMode) {
  try {
    localStorage.setItem(SRC_KEY, m);
  } catch {
    /* private mode */
  }
}

// ============================================================ media helpers
function pickMime(): string {
  if (typeof MediaRecorder === "undefined") return "";
  for (const m of ["audio/webm;codecs=opus", "audio/webm", "audio/ogg;codecs=opus", "audio/mp4"]) if (MediaRecorder.isTypeSupported?.(m)) return m;
  return "";
}
const extFor = (mime: string) => (mime.includes("ogg") ? "ogg" : mime.includes("mp4") ? "m4a" : "webm");

const SILENT_RMS = 0.003; // below this the system side counts as silent
const SILENT_MS = 4000;

export interface Track {
  level: number; // 0..1 smoothed
  db: number | null; // dBFS of the last frame (null = no signal)
  levels: number[]; // peak per ~100 ms
  muted: boolean;
  label: string;
}

function micErrorText(e: any): string {
  const n = e?.name;
  if (n === "NotAllowedError" || n === "SecurityError") return "Microphone access was blocked. Allow it in the browser's site settings.";
  if (n === "NotFoundError") return "No microphone found.";
  return `Could not start recording: ${e?.message ?? e}`;
}

// ============================================================ hook
/** Result handed back on Stop or on an unexpected end; nothing recorded is ever dropped silently. */
export interface RecResult {
  blob: Blob;
  ext: string;
  channels: 1 | 2;
  durationSec: number;
  mime: string;
}

export interface ChunkInfo {
  seq: number;
  mime: string;
  ext: string;
  channels: 1 | 2;
  elapsedSec: number;
}

/** P3.4: callbacks for the app-level provider (backup, partial upload) and later Live (P3.5) streaming. */
export interface RecorderCallbacks {
  onChunk?: (blob: Blob, info: ChunkInfo) => void;
  /** Mic ended, or the recorder stopped/errored by itself: the partial audio is passed on. (A stopped share keeps recording.) */
  onUnexpectedEnd?: (r: RecResult, reason: string) => void;
  /** P3.5: the mixed graph once recording runs (mic source, or the stereo merger L = You / R = Others). */
  onGraph?: (g: { ctx: AudioContext; node: AudioNode; channels: 1 | 2 }) => void;
}

/** Chunks every ~5 s, so the crash backup is at most a few seconds behind. */
export const TIMESLICE_MS = 5000;

export interface Recorder {
  st: RecState;
  /** Compatibility with the mic-only panel. */
  state: "idle" | "starting" | "recording" | "error";
  error: string | null;
  elapsed: number;
  level: number;
  micName: string;
  levels: number[];
  mic: Track;
  sys: Track;
  /** Change 27b: You stays near silent (~20 s while Others talks; ~30 s mic only). Clears when the level recovers. */
  quiet: boolean;
  /**
   * P3.8 · S2 (change 34f): the loudest mic level (dBFS) of the last finished recording, or null when
   * there is none yet. The caller compares it with Settings → Quiet speech to decide whether to say the
   * take was quiet; it is cleared when the next recording starts.
   */
  lastPeakDb: number | null;
  /** `deviceId`: the chosen microphone (null/undefined = the system default). A missing device falls back to the default. */
  start: (mode?: RecMode, deviceId?: string | null) => Promise<void>;
  stop: () => Promise<RecResult | null>;
  /** Seconds recorded right now (not the value from the last render). */
  getElapsed: () => number;
  discard: () => void;
  retryCall: () => void;
  toggleMute: (which: "mic" | "sys") => void;
}

interface Analyser {
  an: AnalyserNode;
  buf: Float32Array<ArrayBuffer>;
  level: number;
  peak: number;
  db: number | null;
  levels: number[];
}

export function useRecorder(callbacks: RecorderCallbacks = {}): Recorder {
  const cb = useRef(callbacks);
  cb.current = callbacks;
  const [st, dispatch] = useReducer(recReducer, initialRec);
  const stRef = useRef(st);
  stRef.current = st;
  const [, setTick] = useState(0);
  const [micName, setMicName] = useState("");
  const [muted, setMuted] = useState({ mic: false, sys: false });
  const mutedRef = useRef(muted);
  mutedRef.current = muted;
  const [quiet, setQuiet] = useState(false);
  const quietW = useRef(new QuietWatch());
  /** P3.8 · S2: the loudest mic level of the take being recorded / of the last finished one. */
  const lastPeak = useRef<number | null>(null);
  const g = useRef({
    gen: 0, // invalidates late async results (e.g. a share dialog resolved after Cancel)
    mic: null as MediaStream | null,
    sys: null as MediaStream | null,
    ctx: null as AudioContext | null,
    micGain: null as GainNode | null,
    sysGain: null as GainNode | null,
    sysSrc: null as MediaStreamAudioSourceNode | null,
    micA: null as Analyser | null,
    sysA: null as Analyser | null,
    rec: null as MediaRecorder | null,
    chunks: [] as Blob[],
    mime: "",
    raf: 0,
    timer: 0 as unknown as ReturnType<typeof setInterval>,
    t0: 0,
    silentSince: 0,
    channels: 1 as 1 | 2,
    /** P3.8 · S2: the loudest mic RMS of this take (dBFS), null until speech is seen. */
    maxDb: null as number | null,
  });

  const stopStream = (s: MediaStream | null) => s?.getTracks().forEach((t) => t.stop());
  const cleanup = useCallback(() => {
    const x = g.current;
    x.gen++;
    cancelAnimationFrame(x.raf);
    clearInterval(x.timer);
    stopStream(x.mic);
    stopStream(x.sys);
    x.ctx?.close().catch(() => {});
    Object.assign(x, { mic: null, sys: null, ctx: null, micGain: null, sysGain: null, sysSrc: null, micA: null, sysA: null, rec: null });
  }, []);
  useEffect(() => cleanup, [cleanup]);

  const analyser = (ctx: AudioContext, node: AudioNode): Analyser => {
    const an = ctx.createAnalyser();
    an.fftSize = 1024;
    node.connect(an);
    return { an, buf: new Float32Array(new ArrayBuffer(an.fftSize * 4)), level: 0, peak: 0, db: null, levels: [] };
  };
  const sample = (a: Analyser | null) => {
    if (!a) return 0;
    a.an.getFloatTimeDomainData(a.buf);
    let sum = 0, pk = 0;
    for (let i = 0; i < a.buf.length; i++) {
      const v = a.buf[i];
      sum += v * v;
      if (Math.abs(v) > pk) pk = Math.abs(v);
    }
    const rms = Math.sqrt(sum / a.buf.length);
    a.level = a.level * 0.7 + Math.min(1, rms * 4) * 0.3;
    a.peak = Math.max(a.peak, Math.min(1, pk * 1.4));
    a.db = rms > 1e-5 ? Math.round(20 * Math.log10(rms)) : null;
    return rms;
  };

  /** Connect a shared display stream's audio to the R channel (first share and Retry). */
  const attachSystem = (ds: MediaStream) => {
    const x = g.current;
    ds.getVideoTracks().forEach((t) => {
      t.stop(); // only the audio is kept; the video is dropped right away
      ds.removeTrack(t);
    });
    const audio = ds.getAudioTracks()[0];
    stopStream(x.sys);
    x.sys = ds;
    x.sysSrc?.disconnect();
    x.sysSrc = null;
    if (!audio || !x.ctx || !x.sysGain) return false;
    const src = x.ctx.createMediaStreamSource(new MediaStream([audio]));
    src.connect(x.sysGain);
    x.sysSrc = src;
    x.sysA = analyser(x.ctx, src);
    x.silentSince = 0;
    const gen = x.gen;
    // Owner decision 22a: stopping the share keeps recording the mic (R stays silent) and offers Re-share;
    // it is still one job and nothing is discarded.
    audio.addEventListener("ended", () => {
      if (gen !== g.current.gen || g.current.sysSrc !== src) return; // a re-share already replaced this track
      dispatch({ t: "call_ended" });
    });
    return true;
  };

  /** Opens the browser's share dialog. Resolves "ok" once the system side is attached (with or without audio). */
  const share = async (gen: number): Promise<"ok" | "cancel" | "fail" | "stale"> => {
    try {
      const ds = await navigator.mediaDevices.getDisplayMedia({ video: true, audio: true, systemAudio: "include" } as DisplayMediaStreamOptions);
      if (gen !== g.current.gen) {
        stopStream(ds); // cancelled meanwhile
        return "stale";
      }
      dispatch({ t: "pick_ok", audio: attachSystem(ds) });
      return "ok";
    } catch (e: any) {
      if (gen !== g.current.gen) return "stale";
      if (e?.name === "NotAllowedError" || e?.name === "AbortError") {
        dispatch({ t: "pick_cancel" });
        return "cancel";
      }
      dispatch({ t: "pick_fail", error: `Could not share audio: ${e?.message ?? e}` });
      return "fail";
    }
  };

  const beginRecording = (stream: MediaStream, channels: 1 | 2) => {
    const x = g.current;
    x.mime = pickMime();
    const rec = new MediaRecorder(stream, x.mime ? { mimeType: x.mime, audioBitsPerSecond: channels === 2 ? 128000 : undefined } : undefined);
    x.mime = rec.mimeType || x.mime || "audio/webm";
    x.chunks = [];
    x.channels = channels;
    const gen = x.gen;
    rec.ondataavailable = (e) => {
      if (!e.data.size) return;
      x.chunks.push(e.data);
      try {
        cb.current.onChunk?.(e.data, { seq: x.chunks.length - 1, mime: x.mime, ext: extFor(x.mime), channels: x.channels, elapsedSec: x.t0 ? (performance.now() - x.t0) / 1000 : 0 });
      } catch {
        /* a backup failure must never break recording */
      }
    };
    // P3.4: the recorder stopping or failing on its own is an unexpected end → keep and upload the audio.
    rec.addEventListener("stop", () => {
      if (gen === g.current.gen && !stopping.current) finishEarlyRef.current("recording stopped unexpectedly");
    });
    rec.addEventListener("error", () => {
      if (gen === g.current.gen && !stopping.current) finishEarlyRef.current("recorder error");
    });
    rec.start(TIMESLICE_MS);
    x.rec = rec;
    x.t0 = performance.now();
    x.maxDb = null;
    quietW.current.reset();
    const loop = () => {
      const micRms = sample(x.micA);
      const rms = sample(x.sysA);
      // P3.8 · S2: remember the loudest speech of the take (the quiet-take hint after Stop).
      const micDb = x.micA?.db;
      if (micDb != null) x.maxDb = x.maxDb == null ? micDb : Math.max(x.maxDb, micDb);
      // 27b quiet-mic watch: You below about -50 dBFS (while Others has audio in call mode).
      const othersActive = x.channels === 2 ? !!x.sysA && rms >= SILENT_RMS : null;
      const wasQuiet = quietW.current.quiet;
      const q = quietW.current.push(performance.now(), x.micA && micRms > 1e-5 ? 20 * Math.log10(micRms) : null, othersActive, mutedRef.current.mic);
      if (q !== wasQuiet) setQuiet(q);
      // silence watch on the system side (call mode)
      if (x.channels === 2 && x.sysA) {
        const now = performance.now();
        if (rms < SILENT_RMS) {
          if (!x.silentSince) x.silentSince = now;
          else if (now - x.silentSince > SILENT_MS) dispatch({ t: "call_silent" });
        } else {
          x.silentSince = 0;
          dispatch({ t: "call_signal" });
        }
      }
      x.raf = requestAnimationFrame(loop);
    };
    loop();
    x.timer = setInterval(() => {
      for (const a of [x.micA, x.sysA]) {
        if (!a) continue;
        a.levels.push(a.peak);
        if (a.levels.length > 4000) a.levels.splice(0, 1000);
        a.peak = 0;
      }
      setTick((t) => t + 1);
    }, 100);
  };

  const start = useCallback(
    async (mode: RecMode = "mic", deviceId?: string | null) => {
      if (stRef.current.phase !== "idle" && stRef.current.phase !== "error") return;
      cleanup();
      const x = g.current;
      const gen = x.gen;
      setMuted({ mic: false, sys: false });
      setQuiet(false);
      quietW.current.reset();
      lastPeak.current = null; // P3.8 · S2: the previous take's level no longer describes this one
      dispatch({ t: "start", mode });
      if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
        dispatch({ t: "mic_fail", error: "Recording isn't supported in this browser." });
        return;
      }
      try {
        const base: MediaTrackConstraints = mode === "call" ? { echoCancellation: true, noiseSuppression: true } : {};
        let mic: MediaStream;
        try {
          mic = await navigator.mediaDevices.getUserMedia({ audio: deviceId ? { ...base, deviceId: { exact: deviceId } } : mode === "call" ? base : true });
        } catch (e: any) {
          // 27b: the chosen mic is gone (unplugged, AirPods away): fall back to the system default.
          if (!deviceId || (e?.name !== "OverconstrainedError" && e?.name !== "NotFoundError" && e?.name !== "NotReadableError")) throw e;
          if (gen !== x.gen) return;
          mic = await navigator.mediaDevices.getUserMedia({ audio: mode === "call" ? base : true });
        }
        if (gen !== x.gen) return stopStream(mic);
        x.mic = mic;
        const track = mic.getAudioTracks()[0];
        track?.addEventListener?.("ended", () => {
          if (gen === g.current.gen && g.current.rec) finishEarlyRef.current("microphone disconnected");
        });
        let name = track?.label || "";
        try {
          const id = track?.getSettings().deviceId;
          const devs = await navigator.mediaDevices.enumerateDevices();
          name = (devs.find((d) => d.kind === "audioinput" && d.deviceId === id) ?? devs.find((d) => d.kind === "audioinput" && d.label))?.label || name;
        } catch {
          /* keep label */
        }
        setMicName(cleanMicLabel(name) || "Default microphone");

        const Ctx = window.AudioContext || (window as any).webkitAudioContext;
        const ctx: AudioContext = new Ctx();
        x.ctx = ctx;
        const micSrc = ctx.createMediaStreamSource(mic);
        x.micA = analyser(ctx, micSrc);
        if (mode === "mic") {
          dispatch({ t: "mic_ok" });
          beginRecording(mic, 1);
          cb.current.onGraph?.({ ctx, node: micSrc, channels: 1 });
          return;
        }
        // Call mode: mic → L, system → R, each with a gain for Mute; record the merged stereo stream.
        const merger = ctx.createChannelMerger(2);
        x.micGain = ctx.createGain();
        x.sysGain = ctx.createGain();
        micSrc.connect(x.micGain).connect(merger, 0, 0);
        x.sysGain.connect(merger, 0, 1);
        const dest = ctx.createMediaStreamDestination();
        dest.channelCount = 2;
        merger.connect(dest);
        dispatch({ t: "mic_ok" }); // → picking (Step 2 card)
        const r = await share(gen);
        if (r === "stale") return;
        if (r !== "ok") return cleanup(); // dialog cancelled or failed: nothing was recorded
        beginRecording(dest.stream, 2);
        cb.current.onGraph?.({ ctx, node: merger, channels: 2 });
      } catch (e) {
        if (gen !== x.gen) return;
        cleanup();
        dispatch({ t: "mic_fail", error: micErrorText(e) });
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [cleanup],
  );

  const retryCall = useCallback(() => {
    if (stRef.current.phase !== "recording" || stRef.current.mode !== "call") return;
    dispatch({ t: "retry" });
    share(g.current.gen);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /**
   * QA 2026-10-21 (flaky Record upload): the recorder may already have stopped by itself (mic track ended), so
   * don't wait for a "stop" event that never comes; and a double Stop must give exactly one result.
   */
  const stopping = useRef(false);
  const stop = useCallback(async () => {
    if (stopping.current) return null;
    const x = g.current;
    const rec = x.rec;
    if (!rec) {
      cleanup();
      dispatch({ t: "discard" });
      return null;
    }
    stopping.current = true;
    try {
      if (rec.state !== "inactive") {
        const done = new Promise<void>((res) => rec.addEventListener("stop", () => res(), { once: true }));
        rec.stop();
        await Promise.race([done, new Promise((r) => setTimeout(r, 3000))]);
      }
      const blob = new Blob(x.chunks, { type: x.mime.split(";")[0] });
      const out: RecResult = { blob, ext: extFor(x.mime), channels: x.channels, durationSec: x.t0 ? (performance.now() - x.t0) / 1000 : 0, mime: x.mime };
      lastPeak.current = x.maxDb; // P3.8 · S2: read before cleanup; the hint after Stop uses it
      cleanup();
      dispatch({ t: "stop" });
      return out;
    } finally {
      stopping.current = false;
    }
  }, [cleanup]);

  /** Unexpected end: stop cleanly, then hand the partial recording to the provider (which uploads it). */
  const finishEarlyRef = useRef<(reason: string) => void>(() => {});
  finishEarlyRef.current = (reason: string) => {
    if (stopping.current || !g.current.rec) return;
    stop().then((out) => {
      if (out) cb.current.onUnexpectedEnd?.(out, reason);
    });
  };

  const discard = useCallback(() => {
    const x = g.current;
    try {
      if (x.rec && x.rec.state !== "inactive") x.rec.stop();
    } catch {
      /* ignore */
    }
    x.chunks = [];
    cleanup();
    dispatch({ t: "discard" });
  }, [cleanup]);

  const toggleMute = useCallback((which: "mic" | "sys") => {
    setMuted((m) => {
      const n = { ...m, [which]: !m[which] };
      const node = which === "mic" ? g.current.micGain : g.current.sysGain;
      if (node) node.gain.value = n[which] ? 0 : 1; // Mute drops that input's gain to 0
      return n;
    });
  }, []);

  const x = g.current;
  const track = (a: Analyser | null, m: boolean, label: string): Track => ({ level: a?.level ?? 0, db: a?.db ?? null, levels: a?.levels ?? [], muted: m, label });
  const compat = st.phase === "recording" ? "recording" : st.phase === "mic" || st.phase === "picking" ? "starting" : st.phase === "error" ? "error" : "idle";
  return {
    st,
    state: compat,
    error: st.error,
    elapsed: st.phase === "recording" && x.t0 ? (performance.now() - x.t0) / 1000 : 0,
    level: x.micA?.level ?? 0,
    micName,
    levels: x.micA?.levels ?? [],
    mic: track(x.micA, muted.mic, micName || "Microphone"),
    sys: track(x.sysA, muted.sys, "Call · system audio"),
    quiet: st.phase === "recording" && quiet,
    lastPeakDb: lastPeak.current,
    start,
    stop,
    getElapsed: () => (g.current.rec && g.current.t0 ? (performance.now() - g.current.t0) / 1000 : 0),
    discard,
    retryCall,
    toggleMute,
  };
}
