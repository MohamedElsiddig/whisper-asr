/**
 * P3.5: one live session per recording (contract "Live transcription").
 * create → send windows (per channel) → delete. 409 busy / 503 offline pause it; the next window tries again,
 * so it resumes by itself when the worker frees up. Recording is never affected.
 */
import { useSyncExternalStore } from "react";
import type { QuietReason, WorkerInfo } from "../api/types";
import { getState } from "../api/store";
import { CLIENT_ID, CLIENT_ID_HEADER } from "../api/client";
import { mergeLive, type LiveSeg, type LiveWindow } from "./liveWindow";

export type LiveStatus = "off" | "starting" | "live" | "paused" | "offline" | "error" | "ended";

export interface LiveState {
  status: LiveStatus;
  reason: string | null;
  lines: LiveSeg[];
  language: string | null;
  lagSec: number | null; // measured: how old the newest live text is (recording time − its end), averaged over the last ~10 s
  sessionId: string | null;
  /** The language was requested as auto, so the server detects it. */
  auto: boolean;
  /** P3.8 · S2: the quiet-speech gain measured once after 5 s, or null when the backend reports none. */
  gainDb: number | null;
  /** Why there is no boost ("noisy" = refused); null when the backend says nothing. */
  quietReason: QuietReason | null;
  /** The gain was capped by the clipping guard (Live records the same shape as a job). */
  quietLimited: boolean | null;
}

const LAG_SAMPLE_MS = 500, LAG_WINDOW = 20; // 20 × 0.5 s = 10 s, more than one Accurate slice
const initial: LiveState = { status: "off", reason: null, lines: [], language: null, lagSec: null, sessionId: null, auto: true, gainDb: null, quietReason: null, quietLimited: null };

export interface LiveOpts {
  channels: 1 | 2;
  language: string;
  prompt: string;
  workerId: string | null;
  /** P3.7: live model ("turbo" | "large-v3"); omitted = the server default. */
  model?: string | null;
}

const BUSY_REASON = "Live is paused while another job transcribes; recording continues.";
const OFFLINE_REASON = "Live is paused: the worker is offline; recording continues.";

function f32le(a: Float32Array): ArrayBuffer {
  // Float32Array is little-endian on every platform browsers run on; copy to a standalone buffer.
  return a.slice().buffer;
}

const QUIET_REASONS = ["boost", "noisy", "loud", "off"] as const;

/**
 * P3.8 · S2: the worker reports the quiet-speech gain on the session (`gain_db`) and on every audio
 * reply as `quiet`, a record shaped exactly like a job's: `{ reason, gain_db, limited? }`. Read both.
 */
function readLiveQuiet(d: unknown): { gainDb?: number; quietReason?: QuietReason; quietLimited?: boolean } {
  const o = d as { gain_db?: unknown; quiet?: unknown } | null;
  const q = (o?.quiet ?? null) as { gain_db?: unknown; reason?: unknown; limited?: unknown } | null;
  const gain = typeof o?.gain_db === "number" ? o.gain_db : typeof q?.gain_db === "number" ? q.gain_db : undefined;
  const raw = typeof q?.reason === "string" ? q.reason : undefined;
  const out: { gainDb?: number; quietReason?: QuietReason; quietLimited?: boolean } = {};
  if (gain !== undefined) out.gainDb = gain;
  if (raw && (QUIET_REASONS as readonly string[]).includes(raw)) out.quietReason = raw as QuietReason;
  if (typeof q?.limited === "boolean") out.quietLimited = q.limited;
  return out;
}

/**
 * P6 (#67c2, plan F21): Live never runs on a cloud worker. A job sent to Groq / OpenAI keeps its Live session on the
 * local default, so the session is created with `worker_id: null` (the server refuses a cloud id with 422 anyway).
 */
export function liveWorkerId(workerId: string | null, workers: WorkerInfo[] | null | undefined = getState().workers): string | null {
  if (!workerId) return null;
  const w = workers?.find((x) => x.id === workerId);
  return w?.kind === "cloud" ? null : workerId;
}

async function refusedCloud(r: Response): Promise<boolean> {
  try {
    const b = (await r.clone().json()) as Record<string, unknown> | null;
    const d = (b?.detail ?? null) as Record<string, unknown> | null;
    return [b?.reason, b?.code, b?.error, d?.reason, d?.code].includes("cloud_not_allowed");
  } catch {
    return false;
  }
}

export class LiveSession {
  state: LiveState = { ...initial };
  private subs = new Set<() => void>();
  private creating: Promise<void> | null = null;
  private inflight = false;
  private pending: LiveWindow | null = null;
  private ended = false;
  // Lag is sampled continuously, not only when a reply lands: between slices the newest text keeps ageing.
  private lastEnd: number | null = null;
  private lagSamples: number[] = [];
  private lagTimer: ReturnType<typeof setInterval> | null = null;

  constructor(readonly opts: LiveOpts, private elapsed: () => number, private fetchFn: typeof fetch = (...a) => fetch(...a)) {
    this.state = { ...initial, auto: !opts.language || opts.language === "auto" };
  }

  subscribe = (f: () => void) => {
    this.subs.add(f);
    return () => {
      this.subs.delete(f);
    };
  };
  private set(p: Partial<LiveState>) {
    this.state = { ...this.state, ...p };
    this.subs.forEach((f) => f());
  }

  /** Create the server session (on Record). A busy/offline worker leaves it paused; sending retries creation. */
  start(): Promise<void> {
    this.set({ status: "starting" });
    return this.ensure();
  }

  private ensure(): Promise<void> {
    if (this.state.sessionId || this.ended) return Promise.resolve();
    if (this.creating) return this.creating;
    this.creating = (async () => {
      try {
        const body: Record<string, unknown> = { channels: this.opts.channels, language: this.opts.language || "auto", prompt: this.opts.prompt };
        if (this.opts.workerId) body.worker_id = liveWorkerId(this.opts.workerId);
        if (this.opts.model) body.model = this.opts.model;
        let r = await this.fetchFn("/api/live/sessions", { method: "POST", headers: { "Content-Type": "application/json", [CLIENT_ID_HEADER]: CLIENT_ID }, body: JSON.stringify(body) });
        if (this.ended) return;
        // Review nit: the worker list wasn't loaded, so a cloud id could not be told apart — the server refuses it
        // (422 cloud_not_allowed) and Live goes to the local default instead, as with a known cloud id.
        if (r.status === 422 && body.worker_id && (await refusedCloud(r))) {
          body.worker_id = null;
          r = await this.fetchFn("/api/live/sessions", { method: "POST", headers: { "Content-Type": "application/json", [CLIENT_ID_HEADER]: CLIENT_ID }, body: JSON.stringify(body) });
          if (this.ended) return;
        }
        if (r.ok) {
          const body = (await r.json()) as { session_id: string };
          const { session_id } = body;
          if (this.ended) {
            void this.fetchFn(`/api/live/sessions/${encodeURIComponent(session_id)}`, { method: "DELETE", headers: { [CLIENT_ID_HEADER]: CLIENT_ID } });
            return;
          }
          this.set({ sessionId: session_id, status: "live", reason: null, ...readLiveQuiet(body) });
        } else this.pause(r.status);
      } catch {
        if (!this.ended) this.set({ status: "error", reason: "Live is unavailable right now; recording continues." });
      } finally {
        this.creating = null;
      }
    })();
    return this.creating;
  }

  private pause(status: number) {
    if (status === 409) this.set({ status: "paused", reason: BUSY_REASON });
    else if (status === 503) this.set({ status: "offline", reason: OFFLINE_REASON });
    else this.set({ status: "error", reason: `Live failed (${status}); recording continues.` });
  }

  /** Called every step with the newest window; older unsent windows are dropped (no backlog). */
  send(w: LiveWindow) {
    if (this.ended) return;
    this.pending = w;
    if (!this.inflight) void this.pump();
  }

  private async pump() {
    this.inflight = true;
    try {
      while (this.pending && !this.ended) {
        const w = this.pending;
        this.pending = null;
        await this.ensure();
        const id = this.state.sessionId;
        if (!id || this.ended) continue; // still paused: this window is skipped, the next one retries
        const chans: ("L" | "R")[] = w.channels.length === 2 ? ["L", "R"] : ["L"];
        for (let c = 0; c < chans.length; c++) {
          const r = await this.fetchFn(`/api/live/sessions/${encodeURIComponent(id)}/audio?channel=${chans[c]}&t0=${w.t0.toFixed(3)}`, {
            method: "POST",
            headers: { "Content-Type": "application/octet-stream", [CLIENT_ID_HEADER]: CLIENT_ID },
            body: f32le(w.channels[c]),
          }).catch(() => null);
          if (this.ended) return;
          if (!r) {
            this.set({ status: "error", reason: "Live lost its connection; recording continues." });
            break;
          }
          if (r.status === 404) {
            this.set({ sessionId: null }); // session expired: create a new one next time
            break;
          }
          if (!r.ok) {
            this.pause(r.status);
            break;
          }
          const d = (await r.json()) as { segments: LiveSeg[]; language?: string | null };
          const lines = mergeLive(this.state.lines, d.segments ?? []);
          const lastEnd = lines.length ? Math.max(...lines.map((l) => l.end)) : null;
          this.set({
            lines,
            status: "live",
            reason: null,
            language: d.language ?? this.state.language,
            ...readLiveQuiet(d),
          });
          if (lastEnd != null) {
            this.lastEnd = lastEnd;
            this.sampleLag(true);
            this.lagTimer ??= setInterval(() => this.sampleLag(false), LAG_SAMPLE_MS);
          }
        }
      }
    } finally {
      this.inflight = false;
    }
  }

  private sampleLag(force: boolean) {
    if (this.lastEnd == null || this.ended || this.state.status !== "live") return;
    this.lagSamples.push(Math.max(0, this.elapsed() - this.lastEnd));
    if (this.lagSamples.length > LAG_WINDOW) this.lagSamples.shift();
    const mean = this.lagSamples.reduce((a, b) => a + b, 0) / this.lagSamples.length;
    // Re-render only when the shown (rounded) value changes.
    if (force || this.state.lagSec == null || Math.round(mean) !== Math.round(this.state.lagSec)) this.set({ lagSec: mean });
  }

  /** Stop or Discard: delete the server session; the lines stay for the finalizing view. */
  async end() {
    this.ended = true;
    this.pending = null;
    if (this.lagTimer) clearInterval(this.lagTimer);
    this.lagTimer = null;
    const id = this.state.sessionId;
    this.set({ status: "ended" });
    if (id) await this.fetchFn(`/api/live/sessions/${encodeURIComponent(id)}`, { method: "DELETE", headers: { [CLIENT_ID_HEADER]: CLIENT_ID } }).catch(() => null);
  }
}

const EMPTY: LiveState = { ...initial };
export function useLiveState(s: LiveSession | null): LiveState {
  return useSyncExternalStore(
    (f) => (s ? s.subscribe(f) : () => {}),
    () => (s ? s.state : EMPTY),
    () => (s ? s.state : EMPTY),
  );
}

/**
 * P3.8 · S6 (change 39): while Live transcribes, a finished transcript stays read-only — the draft is not
 * the stored text, and the backend answers 409 on an edit then. "paused"/"offline" still belong to a
 * recording in progress (it continues and resumes), so they count too.
 */
export function liveBlocksEditing(status: LiveStatus): boolean {
  return status === "starting" || status === "live" || status === "paused" || status === "offline";
}
