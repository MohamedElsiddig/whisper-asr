/**
 * P3.5 Live transcription: pure helpers (unit-tested).
 * - resampleTo16k: any rate → 16 kHz mono float32 (linear interpolation, with averaging when downsampling).
 * - LiveWindower: collects 16 kHz samples per channel and, every `step` seconds, emits the last
 *   step + 2 s overlap window with its absolute start time. The step is read on every check, so a
 *   latency change mid-recording takes effect on the next slice (decision 23a).
 * - mergeLive: folds server segments into the displayed lines (overlap de-dup, one trailing in-progress line per speaker).
 */

export type LiveLatency = "faster" | "balanced" | "accurate";
export const STEP_SEC: Record<LiveLatency, number> = { faster: 2.5, balanced: 4, accurate: 6 };
export const OVERLAP_SEC = 2;
export const LIVE_RATE = 16000;
export const LATENCY_LABEL: Record<LiveLatency, string> = { faster: "Faster", balanced: "Balanced", accurate: "Accurate" };
export const LATENCY_HINT: Record<LiveLatency, string> = {
  faster: "~3 s behind, rougher text",
  balanced: "~5 s behind",
  accurate: "~8 s behind, best live quality",
};

export function resampleTo16k(input: Float32Array, fromRate: number): Float32Array {
  if (fromRate === LIVE_RATE) return new Float32Array(input);
  const ratio = fromRate / LIVE_RATE;
  const n = Math.floor(input.length / ratio);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const start = i * ratio;
    const end = Math.min(input.length, start + ratio);
    if (ratio > 1) {
      // average the input samples covered by this output sample (cheap anti-aliasing)
      let sum = 0, cnt = 0;
      for (let j = Math.floor(start); j < end; j++) {
        sum += input[j];
        cnt++;
      }
      out[i] = cnt ? sum / cnt : 0;
    } else {
      const j = Math.floor(start), f = start - j;
      out[i] = input[j] * (1 - f) + (input[j + 1] ?? input[j]) * f;
    }
  }
  return out;
}

export interface LiveWindow {
  t0: number; // absolute seconds from recording start
  channels: Float32Array[]; // [L] or [L, R], 16 kHz
}

export class LiveWindower {
  private bufs: Float32Array[];
  private total = 0; // 16 kHz samples received per channel
  private lastEmit = 0; // `total` at the last emitted window
  constructor(private nch: 1 | 2, private stepSec: () => number) {
    this.bufs = Array.from({ length: nch }, () => new Float32Array(0));
  }
  /** Push one block per channel (already at 16 kHz). Returns a window when a step has elapsed. */
  push(blocks: Float32Array[]): LiveWindow | null {
    const keep = Math.ceil((STEP_SEC.accurate + OVERLAP_SEC + 1) * LIVE_RATE);
    for (let c = 0; c < this.nch; c++) {
      const b = blocks[c] ?? new Float32Array(blocks[0].length); // missing R → silence
      const cur = this.bufs[c];
      const merged = new Float32Array(cur.length + b.length);
      merged.set(cur);
      merged.set(b, cur.length);
      this.bufs[c] = merged.length > keep ? merged.slice(merged.length - keep) : merged; // newest `keep` samples
    }
    this.total += blocks[0].length;
    const step = Math.round(this.stepSec() * LIVE_RATE);
    if (this.total - this.lastEmit < step) return null;
    this.lastEmit = this.total;
    const want = step + OVERLAP_SEC * LIVE_RATE;
    const len = Math.min(want, this.bufs[0].length);
    return {
      t0: (this.total - len) / LIVE_RATE,
      channels: this.bufs.map((b) => b.slice(b.length - len)),
    };
  }
}

export interface LiveSeg {
  start: number;
  end: number;
  text: string;
  speaker?: "you" | "others" | null;
  final: boolean;
}

const norm = (t: string) => t.replace(/\s+/g, " ").trim().toLowerCase();

/**
 * Merge a response into the displayed lines. The server already de-duplicates overlaps; the client also
 * guards against repeats: a final line that starts within 0.6 s of an existing final line of the same
 * speaker (or has the same text near it) replaces it. Non-final lines of that speaker are dropped when
 * new segments arrive, so only the latest "listening…" line remains.
 */
export function mergeLive(lines: LiveSeg[], incoming: LiveSeg[]): LiveSeg[] {
  if (!incoming.length) return lines;
  const speakers = new Set(incoming.map((s) => s.speaker ?? null));
  let out = lines.filter((l) => l.final || !speakers.has(l.speaker ?? null));
  for (const s of incoming) {
    const sp = s.speaker ?? null;
    if (!s.final) {
      out = out.filter((l) => l.final || (l.speaker ?? null) !== sp);
      out.push(s);
      continue;
    }
    const dup = out.findIndex(
      (l) => l.final && (l.speaker ?? null) === sp && (Math.abs(l.start - s.start) < 0.6 || (norm(l.text) === norm(s.text) && Math.abs(l.start - s.start) < OVERLAP_SEC + 1)),
    );
    if (dup >= 0) out[dup] = s;
    else out.push(s);
    // a final line supersedes an in-progress line it covers
    out = out.filter((l) => l.final || (l.speaker ?? null) !== sp || l.start >= s.end - 0.1);
  }
  return out.sort((a, b) => a.start - b.start || Number(a.final === false) - Number(b.final === false));
}
