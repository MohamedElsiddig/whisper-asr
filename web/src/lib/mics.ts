/**
 * Change 27b (decision 30): microphone choice.
 * - The list comes from enumerateDevices (no prompt). Mic permission is asked only when the picker opens
 *   and the browser hides the names.
 * - The choice is remembered in localStorage; `null` = follow the system input ("default").
 * - If the saved device is gone, the default is used (and the saved choice is kept for when it comes back).
 */
import { useEffect, useRef, useState } from "react";

const KEY = "micDevice", LABEL_KEY = "micDeviceLabel";

export function readMicId(): string | null {
  try {
    return localStorage.getItem(KEY) || null;
  } catch {
    return null;
  }
}
export function readMicLabel(): string | null {
  try {
    return localStorage.getItem(LABEL_KEY) || null;
  } catch {
    return null;
  }
}
export function saveMic(id: string | null, label: string | null) {
  try {
    if (id) localStorage.setItem(KEY, id);
    else localStorage.removeItem(KEY);
    if (label) localStorage.setItem(LABEL_KEY, label);
    else localStorage.removeItem(LABEL_KEY);
  } catch {
    /* private mode: the choice lasts for this tab only */
  }
}

/** "Default - MacBook Pro Microphone (Built-in)" → "MacBook Pro Microphone"; "USB Headset (0d8c:0014)" → "USB Headset". */
export function cleanMicLabel(label: string): string {
  return label
    .replace(/^(Default|Communications)\s*-\s*/i, "")
    .replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)\s*$/i, "")
    .replace(/\s*\(Built-in\)\s*$/i, "")
    .trim();
}

export interface MicOption {
  /** null = the system default input (what the browser calls "default"). */
  id: string | null;
  /** What getUserMedia gets for the level meter ("" = no constraint). */
  deviceId: string;
  label: string;
  isDefault: boolean;
}

/** Inputs in display order: the system default first (once), then the other devices. */
export function micOptions(devs: Pick<MediaDeviceInfo, "kind" | "deviceId" | "label" | "groupId">[]): MicOption[] {
  const ins = devs.filter((d) => d.kind === "audioinput" && d.deviceId !== "communications");
  if (!ins.length) return [];
  const def = ins.find((d) => d.deviceId === "default");
  const out: MicOption[] = [];
  let n = 0;
  const name = (l: string) => cleanMicLabel(l) || `Microphone ${++n}`;
  if (def) out.push({ id: null, deviceId: "default", label: name(def.label), isDefault: true });
  const defName = def ? cleanMicLabel(def.label) : null;
  ins.forEach((d, i) => {
    if (d.deviceId === "default") return;
    // Chrome lists the default device twice ("Default - X" and "X"): show it once.
    if (def && defName && d.groupId === def.groupId && cleanMicLabel(d.label) === defName) return;
    // No "default" entry (Safari, Firefox): the first input is the system default.
    if (!def && i === 0) out.push({ id: null, deviceId: d.deviceId, label: name(d.label), isDefault: true });
    else out.push({ id: d.deviceId || null, deviceId: d.deviceId, label: name(d.label), isDefault: false });
  });
  return out.filter((o, i) => o.id !== null || i === 0);
}

/** The option in use: the saved one if it's still there, else the default. */
export function resolveMic(saved: string | null, opts: MicOption[]): MicOption | null {
  return (saved && opts.find((o) => o.id === saved)) || opts[0] || null;
}

export const micDisplayName = (o: Pick<MicOption, "label" | "isDefault">) => (o.isDefault ? `${o.label} (default)` : o.label);

export type MicPerm = "unknown" | "asking" | "granted" | "denied" | "unsupported";

async function enumerate(): Promise<MicOption[]> {
  const md = typeof navigator !== "undefined" ? navigator.mediaDevices : undefined;
  if (!md?.enumerateDevices) return [];
  try {
    return micOptions(await md.enumerateDevices());
  } catch {
    return [];
  }
}
const named = (opts: MicOption[]) => opts.length > 0 && opts.every((o) => !/^Microphone \d+$/.test(o.label));

/**
 * Microphones for the picker. `open` asks for permission when the names are hidden and keeps
 * a small live level per device (each input gets its own stream while the picker is open).
 */
export function useMicDevices(open: boolean) {
  const [opts, setOpts] = useState<MicOption[]>([]);
  const [perm, setPerm] = useState<MicPerm>("unknown");
  const [levels, setLevels] = useState<Record<string, number>>({});
  const asked = useRef(false);

  // List without prompting (names show once permission was given before); follow plug/unplug.
  useEffect(() => {
    let alive = true;
    const md = typeof navigator !== "undefined" ? navigator.mediaDevices : undefined;
    if (!md?.enumerateDevices) {
      setPerm("unsupported");
      return;
    }
    const refresh = () => enumerate().then((o) => {
      if (!alive) return;
      setOpts(o);
      if (named(o)) setPerm("granted");
    });
    void refresh();
    md.addEventListener?.("devicechange", refresh);
    return () => {
      alive = false;
      md.removeEventListener?.("devicechange", refresh);
    };
  }, []);

  // Opening the picker: ask once (lazily) so the browser reveals the device names.
  useEffect(() => {
    if (!open || perm === "granted" || perm === "unsupported" || asked.current) return;
    const md = navigator.mediaDevices;
    if (!md?.getUserMedia) return setPerm("unsupported");
    asked.current = true;
    let alive = true;
    setPerm("asking");
    md.getUserMedia({ audio: true })
      .then(async (s) => {
        s.getTracks().forEach((t) => t.stop());
        const o = await enumerate();
        if (!alive) return;
        setOpts(o);
        setPerm("granted");
      })
      .catch((e) => {
        if (!alive) return;
        asked.current = false;
        setPerm(e?.name === "NotAllowedError" || e?.name === "SecurityError" ? "denied" : "unknown");
      });
    return () => {
      alive = false;
    };
  }, [open, perm]);

  // Live level per device while the picker is open.
  const ids = opts.map((o) => o.deviceId).join("|");
  useEffect(() => {
    if (!open || perm !== "granted" || !opts.length) return;
    const Ctx = typeof window !== "undefined" ? window.AudioContext || (window as any).webkitAudioContext : undefined;
    const md = navigator.mediaDevices;
    if (!Ctx || !md?.getUserMedia) return;
    let alive = true;
    const ctx: AudioContext = new Ctx();
    const streams: MediaStream[] = [];
    const meters: { id: string; an: AnalyserNode; buf: Float32Array<ArrayBuffer>; level: number }[] = [];
    opts.slice(0, 6).forEach((o) => {
      md.getUserMedia({ audio: o.deviceId ? { deviceId: { exact: o.deviceId } } : true })
        .then((s) => {
          if (!alive) return s.getTracks().forEach((t) => t.stop());
          streams.push(s);
          const an = ctx.createAnalyser();
          an.fftSize = 1024;
          ctx.createMediaStreamSource(s).connect(an);
          meters.push({ id: o.deviceId, an, buf: new Float32Array(new ArrayBuffer(an.fftSize * 4)), level: 0 });
        })
        .catch(() => {
          /* a busy or vanished device just shows no level */
        });
    });
    const t = setInterval(() => {
      const next: Record<string, number> = {};
      for (const m of meters) {
        m.an.getFloatTimeDomainData(m.buf);
        let sum = 0;
        for (let i = 0; i < m.buf.length; i++) sum += m.buf[i] * m.buf[i];
        const rms = Math.sqrt(sum / m.buf.length);
        m.level = m.level * 0.6 + Math.min(1, rms * 4) * 0.4;
        next[m.id] = m.level;
      }
      setLevels(next);
    }, 100);
    return () => {
      alive = false;
      clearInterval(t);
      streams.forEach((s) => s.getTracks().forEach((x) => x.stop()));
      ctx.close().catch(() => {});
      setLevels({});
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, perm, ids]);

  return { opts, perm, levels };
}

// ------------------------------------------------------------------ quiet-mic watch (pure, unit-tested)
export const QUIET_DB = -50;
/** Call mode: You quiet for this long while Others has audio. */
export const QUIET_CALL_MS = 20_000;
/** Mic only: near silence for this long. */
export const QUIET_MIC_MS = 30_000;
/** Level back above the threshold for this long clears the warning. */
export const RECOVER_MS = 250;

export class QuietWatch {
  quiet = false;
  private acc = 0;
  private loudFor = 0;
  private last = 0;
  /**
   * @param db You (mic) level of this frame in dBFS; null = digital silence.
   * @param othersActive call mode: Others has audio right now; null in mic-only mode.
   * @param muted You is muted on purpose: never warn.
   */
  push(now: number, db: number | null, othersActive: boolean | null, muted = false): boolean {
    const dt = this.last ? Math.max(0, Math.min(250, now - this.last)) : 0;
    this.last = now;
    if (muted) {
      this.reset();
      return false;
    }
    if (db != null && db >= QUIET_DB) {
      this.loudFor += dt;
      if (this.loudFor >= RECOVER_MS) {
        this.acc = 0;
        this.quiet = false;
      }
      return this.quiet;
    }
    this.loudFor = 0;
    if (othersActive === null || othersActive) this.acc += dt;
    if (this.acc >= (othersActive === null ? QUIET_MIC_MS : QUIET_CALL_MS)) this.quiet = true;
    return this.quiet;
  }
  reset() {
    this.acc = 0;
    this.loudFor = 0;
    this.quiet = false;
  }
}
