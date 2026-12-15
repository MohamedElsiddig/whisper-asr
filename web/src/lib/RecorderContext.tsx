/**
 * P3.4 Safe recording: one recorder for the whole app, above the router, so changing pages never stops it.
 * - Unexpected ends (mic gone, share stopped, recorder error) upload the partial audio instead of dropping it.
 * - Chunks are backed up to IndexedDB; an unfinished recording can be recovered after a crash or reload.
 * - Only an explicit Discard throws audio away (confirmed when over 10 s).
 * - `subscribeChunks` is the hook point for Live transcription (P3.5).
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { CalendarEvent, Lang } from "../api/types";
import { fmtChip } from "./format";
import { backupChunk, clearSession, findUnfinished, newSessionId, type RecoveredRecording, type RecSessionMeta } from "./recBackup";
import { useRecorder, type ChunkInfo, type RecMode, type Recorder, type RecResult } from "./recorder";
import { startUpload } from "./upload";
import { useStore } from "../api/store";
import type { ModelKey } from "../api/types";
import { liveModelFor, saveLiveDelay } from "./models";
import { createLiveTap, type LiveTap } from "./liveTap";
import { LiveSession } from "./liveSession";
import { readMicId, readMicLabel, saveMic } from "./mics";
import { LiveWindower, resampleTo16k, STEP_SEC, type LiveLatency, type LiveSeg } from "./liveWindow";

export interface Mark {
  t: number;
  note: string;
}
/** What the finalizing view shows for a just-uploaded recording (live draft + marks). */
export interface LiveDraft {
  lines: LiveSeg[];
  marks: Mark[];
}

const LIVE_KEY = "liveOn", SUBS_KEY = "liveSubs", LAT_KEY = "liveLatency", LMODEL_KEY = "liveModel";
function readPref<T extends string>(k: string, allowed: readonly T[]): T | null {
  try {
    const v = localStorage.getItem(k);
    return v && (allowed as readonly string[]).includes(v) ? (v as T) : null;
  } catch {
    return null;
  }
}
function savePref(k: string, v: string) {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* private mode */
  }
}

export interface SessionOpts {
  language: Lang;
  prompt: string;
  workerId: string | null;
  /** P3.7: model for the final transcript; null/omitted = the default. */
  model?: string | null;
  /** #82-2: the note this recording goes into (sent with the final upload; Live takes none). */
  noteId?: string | null;
}

export interface EndedEarly {
  reason: string;
  durationSec: number;
}

export type ChunkListener = (blob: Blob, info: ChunkInfo) => void;

export interface RecorderCtx {
  rec: Recorder;
  /** True from the mic prompt until Stop/Discard (also while the share dialog is open). */
  active: boolean;
  /** #82-3: the note the current recording goes into (meaningful while `active`). */
  noteId: string | null;
  /** #80-16: the calendar event this take is linked to (Link, before or during the recording; never set on its own). */
  event: CalendarEvent | null;
  setEvent: (e: CalendarEvent | null) => void;
  start: (mode: RecMode, opts: SessionOpts) => void;
  stopAndUpload: () => Promise<void>;
  /** Explicit discard; asks first when more than 10 s were recorded. Returns false if the user kept it. */
  discard: () => boolean;
  endedEarly: EndedEarly | null;
  dismissEndedEarly: () => void;
  recovery: RecoveredRecording | null;
  uploadRecovery: () => Promise<void>;
  discardRecovery: () => boolean;
  uploadError: string | null;
  subscribeChunks: (fn: ChunkListener) => () => void;
  // ---- P3.5 Live transcription
  liveOn: boolean;
  setLiveOn: (on: boolean) => void;
  latency: LiveLatency;
  setLatency: (l: LiveLatency) => void;
  /** P3.7 (owner): the Live model is selectable too (default from Settings.live_model, else Turbo). */
  liveModel: ModelKey;
  setLiveModel: (m: ModelKey) => void;
  /** #96: English subtitles under finished Live lines (remembered, default Off). */
  subsOn: boolean;
  setSubsOn: (on: boolean) => void;
  /** The current (or last) live session; null when Live was off. */
  live: LiveSession | null;
  marks: Mark[];
  /** Index of the mark whose note field is open. */
  editingMark: number | null;
  addMark: () => void;
  setMarkNote: (i: number, note: string) => void;
  closeMarkNote: () => void;
  draftFor: (jobId: string) => LiveDraft | null;
  // ---- Change 27b: microphone choice (remembered; null = the system default). Applies to the next recording.
  micId: string | null;
  micLabel: string | null;
  setMic: (id: string | null, label: string | null) => void;
  /** The global bar's "Mic very quiet · Change" asks the recorder to open its picker. */
  micPickerWanted: boolean;
  setMicPickerWanted: (v: boolean) => void;
}

const Ctx = createContext<RecorderCtx | null>(null);

/** For components that also render outside the provider (job cards in isolation). */
export function useRecorderCtxOptional(): RecorderCtx | null {
  return useContext(Ctx);
}

export function useRecorderCtx(): RecorderCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useRecorderCtx needs <RecorderProvider>");
  return c;
}

const stamp = (t: number) => {
  const d = new Date(t), p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}${p(d.getSeconds())}`;
};
export const recordingName = (channels: 1 | 2, startedAt: number, ext: string, suffix = "") => `${channels === 2 ? "call" : "recording"}-${stamp(startedAt)}${suffix}.${ext}`;

/** #80-16: the upload's `meeting` field, clamped to the server's limits (title 200, 300 attendees, name 120, email 254)
 * so a large calendar invite can't get the take refused. A 422 anyway falls back to source=record (lib/upload). */
export function meetingField(ev: CalendarEvent) {
  const title = ev.title.slice(0, 200);
  const attendees = ev.attendees
    .filter((a) => a.name?.trim())
    .slice(0, 300)
    .map((a) => ({ name: a.name.trim().slice(0, 120), email: a.email && a.email.length <= 254 ? a.email : null }));
  return { title, platform: ev.platform, event: { ...ev, title, attendees } };
}

interface Session {
  sid: string;
  startedAt: number;
  opts: SessionOpts;
}

export function RecorderProvider({ children, confirmFn = (m: string) => window.confirm(m) }: { children: ReactNode; confirmFn?: (msg: string) => boolean }) {
  const session = useRef<Session | null>(null);
  const listeners = useRef(new Set<ChunkListener>());
  /** Sessions the user discarded: a backup write still in flight must not resurrect them. */
  const discarded = useRef(new Set<string>());
  const [endedEarly, setEndedEarly] = useState<EndedEarly | null>(null);
  const [recovery, setRecovery] = useState<RecoveredRecording | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);

  // ---- P3.5 state: Live on/off + latency are remembered; Settings give the defaults
  const settings = useStore((x) => x.settings);
  const [liveStored, setLiveStored] = useState<"on" | "off" | null>(() => readPref(LIVE_KEY, ["on", "off"] as const));
  const [latStored, setLatStored] = useState<LiveLatency | null>(() => readPref(LAT_KEY, ["faster", "balanced", "accurate"] as const));
  const liveOn = liveStored ? liveStored === "on" : !!settings?.live_default; // default OFF
  const [subsOn, setSubsStored] = useState(() => readPref(SUBS_KEY, ["on", "off"] as const) === "on");
  const subsRef = useRef(subsOn);
  subsRef.current = subsOn;
  const latency: LiveLatency = latStored ?? settings?.live_latency ?? "balanced";
  const [liveModelStored, setLiveModelStored] = useState<ModelKey | null>(() => readPref(LMODEL_KEY, ["turbo", "large-v3", "parakeet-v2", "cohere"] as const));
  const liveModel: ModelKey = liveModelStored ?? settings?.live_model ?? "turbo";
  const liveModelRef = useRef(liveModel);
  liveModelRef.current = liveModel;
  const latencyRef = useRef(latency);
  latencyRef.current = latency;
  const [live, setLive] = useState<LiveSession | null>(null);
  const liveRef = useRef<LiveSession | null>(null);
  const tapRef = useRef<LiveTap | null>(null);
  const graphRef = useRef<{ ctx: AudioContext; node: AudioNode; channels: 1 | 2 } | null>(null);
  const [marks, setMarks] = useState<Mark[]>([]);
  const marksRef = useRef<Mark[]>([]);
  marksRef.current = marks;
  const [editingMark, setEditingMark] = useState<number | null>(null);
  const drafts = useRef(new Map<string, LiveDraft>());
  const [mic, setMicState] = useState<{ id: string | null; label: string | null }>(() => ({ id: readMicId(), label: readMicLabel() }));
  const micRef = useRef(mic.id);
  micRef.current = mic.id;
  const [micPickerWanted, setMicPickerWanted] = useState(false);
  const setMic = useCallback((id: string | null, label: string | null) => {
    setMicState({ id, label });
    saveMic(id, label);
  }, []);

  const [event, setEventState] = useState<CalendarEvent | null>(null);
  const eventRef = useRef<CalendarEvent | null>(null);
  const setEvent = useCallback((e: CalendarEvent | null) => {
    eventRef.current = e;
    setEventState(e);
  }, []);

  const upload = useCallback(async (r: RecResult, s: Session | null, suffix = "", m: Mark[] = [], draft: LiveSeg[] = []) => {
    // #80-16: the link is per take, so the next one starts unlinked. It is not in the backup meta: a recovered take
    // has no link (the job page's Meeting box can link it).
    const ev = eventRef.current;
    setEvent(null);
    const sess = s ?? { sid: newSessionId(), startedAt: Date.now() - r.durationSec * 1000, opts: { language: "auto" as Lang, prompt: "", workerId: null } };
    if (!r.blob.size) {
      setUploadError("The recording is empty. Check the microphone and try again.");
      await clearSession(sess.sid);
      return;
    }
    setUploadError(null);
    const job = await startUpload(r.blob, recordingName(r.channels, sess.startedAt, r.ext, suffix), {
      language: sess.opts.language,
      prompt: sess.opts.prompt,
      ...(ev ? { source: "meeting" as const, meeting: meetingField(ev) } : { source: "record" as const }),
      workerId: sess.opts.workerId,
      model: sess.opts.model ?? null,
      channels: r.channels,
      marks: m.length ? m : undefined,
      noteId: sess.opts.noteId ?? null,
    });
    // Keep the backup until the server has it; a failed upload stays recoverable.
    if (job) {
      if (draft.length || m.length) drafts.current.set(job.id, { lines: draft, marks: m });
      await clearSession(sess.sid);
    }
  }, [setEvent]);

  // ---- live helpers
  const attachTap = useCallback(async (ls: LiveSession) => {
    const g = graphRef.current;
    if (!g || tapRef.current) return;
    const win = new LiveWindower(g.channels, () => STEP_SEC[latencyRef.current]); // 23a: re-read every slice
    try {
      tapRef.current = await createLiveTap(g, (blocks, rate) => {
        const w = win.push(blocks.map((b) => resampleTo16k(b, rate)));
        if (w) ls.send(w);
      });
    } catch {
      /* live is optional; recording continues */
    }
  }, []);
  const endLive = useCallback(() => {
    tapRef.current?.stop();
    tapRef.current = null;
    const ls = liveRef.current;
    liveRef.current = null;
    if (ls) {
      // P3.7: remember the measured delay per live model (shown in System → Models and the Live model hint).
      if (ls.state.lagSec != null && ls.opts.model) saveLiveDelay(ls.opts.model, ls.state.lagSec);
      void ls.end();
    }
    return ls;
  }, []);
  const beginLive = useCallback(
    (opts: SessionOpts, channels: 1 | 2, elapsed: () => number) => {
      const ls = new LiveSession({ channels, language: opts.language, prompt: opts.prompt, workerId: opts.workerId, model: liveModelFor(liveModelRef.current, opts.language) }, elapsed);
      liveRef.current = ls;
      ls.setSubs(subsRef.current);
      setLive(ls);
      void ls.start();
      if (graphRef.current) void attachTap(ls);
    },
    [attachTap],
  );

  const rec = useRecorder({
    onChunk: (blob, info) => {
      const s = session.current;
      if (s) {
        const meta: RecSessionMeta = {
          sid: s.sid, startedAt: s.startedAt, updatedAt: Date.now(), mime: info.mime, ext: info.ext, channels: info.channels,
          durationSec: info.elapsedSec, language: s.opts.language, prompt: s.opts.prompt, workerId: s.opts.workerId, marks: marksRef.current, noteId: s.opts.noteId ?? null,
        };
        void backupChunk(meta, info.seq, blob).then(() => {
          if (discarded.current.has(meta.sid)) void clearSession(meta.sid);
        });
      }
      listeners.current.forEach((fn) => {
        try {
          fn(blob, info);
        } catch {
          /* a listener must never break recording */
        }
      });
    },
    onUnexpectedEnd: (r, reason) => {
      const s = session.current;
      session.current = null;
      graphRef.current = null;
      const ls = endLive();
      setEndedEarly({ reason, durationSec: r.durationSec });
      void upload(r, s, "-ended-early", marksRef.current, ls?.state.lines ?? []);
    },
    onGraph: (g) => {
      graphRef.current = g;
      if (liveRef.current) void attachTap(liveRef.current);
    },
  });

  const [noteId, setNoteId] = useState<string | null>(null);
  const active = rec.st.phase === "mic" || rec.st.phase === "picking" || rec.st.phase === "recording";

  // Crash safety: offer an unfinished recording left in IndexedDB (only when nothing is recording now).
  useEffect(() => {
    let live = true;
    findUnfinished().then((r) => live && r && setRecovery(r));
    return () => {
      live = false;
    };
  }, []);

  // Closing or reloading the tab while recording asks first.
  useEffect(() => {
    if (!active) return;
    const f = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
      return "";
    };
    window.addEventListener("beforeunload", f);
    return () => window.removeEventListener("beforeunload", f);
  }, [active]);

  const start = useCallback(
    (mode: RecMode, opts: SessionOpts) => {
      setEndedEarly(null);
      setUploadError(null);
      setMarks([]);
      setEditingMark(null);
      graphRef.current = null;
      // #80-16: a link made earlier but never used doesn't carry over to an event that is already over.
      if (eventRef.current && Date.parse(eventRef.current.ends_at) <= Date.now()) setEvent(null);
      session.current = { sid: newSessionId(), startedAt: Date.now(), opts };
      setNoteId(opts.noteId ?? null);
      // Live off → no /api/live calls at all.
      if (liveOn) beginLive(opts, mode === "call" ? 2 : 1, rec.getElapsed);
      else setLive(null);
      void rec.start(mode, micRef.current);
    },
    [rec, liveOn, beginLive, setEvent],
  );

  const stopAndUpload = useCallback(async () => {
    const s = session.current;
    const ls = endLive();
    const r = await rec.stop();
    session.current = null;
    graphRef.current = null;
    if (r) await upload(r, s, "", marksRef.current, ls?.state.lines ?? []);
  }, [rec, upload, endLive]);

  const discard = useCallback(() => {
    const secs = rec.getElapsed();
    if (secs > 10 && !confirmFn(`Discard this ${fmtChip(secs)} recording? It can't be recovered.`)) return false;
    const s = session.current;
    session.current = null;
    endLive();
    setLive(null);
    setMarks([]);
    graphRef.current = null;
    rec.discard();
    setEvent(null);
    if (s) {
      discarded.current.add(s.sid);
      void clearSession(s.sid);
    }
    return true;
  }, [rec, confirmFn, endLive, setEvent]);

  const uploadRecovery = useCallback(async () => {
    const r = recovery;
    if (!r) return;
    setRecovery(null);
    const job = await startUpload(r.blob, recordingName(r.meta.channels, r.meta.startedAt, r.meta.ext, "-recovered"), {
      language: (r.meta.language as Lang) || "auto",
      prompt: r.meta.prompt,
      source: "record",
      workerId: r.meta.workerId,
      channels: r.meta.channels,
      marks: r.meta.marks?.length ? r.meta.marks : undefined,
      noteId: r.meta.noteId ?? null,
    });
    if (job) await clearSession(r.meta.sid);
    else setRecovery(r); // still recoverable
  }, [recovery]);

  const discardRecovery = useCallback(() => {
    const r = recovery;
    if (!r) return true;
    if (!confirmFn(`Discard the unsaved ${fmtChip(r.meta.durationSec)} recording? It can't be recovered.`)) return false;
    setRecovery(null);
    void clearSession(r.meta.sid);
    return true;
  }, [recovery, confirmFn]);

  // ---- marks (button + M key + optional note)
  const addMark = useCallback(() => {
    if (rec.st.phase !== "recording") return;
    const t = Math.round(rec.getElapsed() * 10) / 10;
    setMarks((m) => {
      setEditingMark(m.length);
      return [...m, { t, note: "" }];
    });
  }, [rec]);
  const setMarkNote = useCallback((i: number, note: string) => {
    setMarks((m) => m.map((x, j) => (j === i ? { ...x, note: note.trim() } : x)));
    setEditingMark(null);
  }, []);
  useEffect(() => {
    if (rec.st.phase !== "recording") return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "m" && e.key !== "M") return;
      if (e.ctrlKey || e.metaKey || e.altKey || e.repeat) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return; // not while typing
      e.preventDefault();
      addMark();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [rec.st.phase, addMark]);

  const setLiveOn = useCallback(
    (on: boolean) => {
      setLiveStored(on ? "on" : "off");
      savePref(LIVE_KEY, on ? "on" : "off");
      if (!active || !session.current) return;
      if (on && !liveRef.current) beginLive(session.current.opts, rec.st.mode === "call" ? 2 : 1, rec.getElapsed);
      else if (!on && liveRef.current) {
        endLive();
        setLive(null);
      }
    },
    [active, beginLive, endLive, rec],
  );
  const setSubsOn = useCallback((on: boolean) => {
    setSubsStored(on);
    savePref(SUBS_KEY, on ? "on" : "off");
    liveRef.current?.setSubs(on);
  }, []);
  const setLiveModel = useCallback((m: ModelKey) => {
    setLiveModelStored(m);
    savePref(LMODEL_KEY, m);
  }, []);
  const setLatency = useCallback((l: LiveLatency) => {
    setLatStored(l);
    savePref(LAT_KEY, l);
  }, []);

  const subscribeChunks = useCallback((fn: ChunkListener) => {
    listeners.current.add(fn);
    return () => {
      listeners.current.delete(fn);
    };
  }, []);

  const value = useMemo<RecorderCtx>(
    () => ({
      rec, active, noteId, event, setEvent, start, stopAndUpload, discard, endedEarly, dismissEndedEarly: () => setEndedEarly(null),
      recovery: active ? null : recovery, uploadRecovery, discardRecovery, uploadError, subscribeChunks,
      liveOn, setLiveOn, latency, setLatency, liveModel, setLiveModel, subsOn, setSubsOn, live, marks, editingMark, addMark, setMarkNote, closeMarkNote: () => setEditingMark(null),
      draftFor: (id: string) => drafts.current.get(id) ?? null,
      micId: mic.id, micLabel: mic.label, setMic, micPickerWanted, setMicPickerWanted,
    }),
    [rec, active, noteId, event, setEvent, start, stopAndUpload, discard, endedEarly, recovery, uploadRecovery, discardRecovery, uploadError, subscribeChunks, liveOn, setLiveOn, latency, setLatency, liveModel, setLiveModel, subsOn, setSubsOn, live, marks, editingMark, addMark, setMarkNote, mic, setMic, micPickerWanted],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
