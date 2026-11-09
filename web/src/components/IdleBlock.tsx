/**
 * MI · S3 (design #64n option A + #64o, approved 2026-10-30): "Unload when idle" — one select per kind of model
 * (Whisper · Text model · Voice model) for one worker. Saved on change (an inline "Saved"; on an error the select
 * rolls back and says why). The countdown runs locally from `unloads_in_s`; the timers are re-read on a `workers` /
 * `models` change event (#69) and when the page becomes visible. Used by the Worker card (System) and the Edit panel of a worker (WorkerForm).
 */
import { DEFER, PanelActive, useChange } from "../api/changes";
import { useCallback, useContext, useEffect, useId, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { useStore } from "../api/store";
import type { IdleKind, IdleValue, WorkerIdle } from "../api/types";
import { decodeIdle, encodeIdle, errorKind, IDLE_KINDS, IDLE_UNREADABLE, idleUnusable, idleChoices, idleErrorText, idleReadText, idleStatus, KIND_LABEL, kindSub, reasonText, roomHint } from "../lib/idle";

export const IDLE_POLL_MS = 15000;
const SAVED_MS = 3000;

const visible = () => typeof document === "undefined" || document.visibilityState !== "hidden";

export interface IdleRead {
  data: WorkerIdle | null;
  /** Local time of the read: `unloads_in_s` counts from here (no clock agreement with the worker needed). */
  readAt: number;
  error: unknown;
  loading: boolean;
}

/**
 * Read one worker's timers. `poll` re-reads every 15 s while the page is visible (and at once when it becomes
 * visible again). `hold` is checked before a polled answer is applied, so a save in flight is never overwritten.
 */
export function useWorkerIdle(id: string | null | undefined, poll: boolean, hold?: () => boolean) {
  const [st, setSt] = useState<IdleRead>({ data: null, readAt: 0, error: null, loading: !!id });
  const seq = useRef(0);
  const holdRef = useRef(hold);
  holdRef.current = hold;
  // #71: a block inside a hidden System panel (the Workers row's Details, another tab open) reads nothing; the
  // change events it missed are read once when the panel is shown again (`useChange` keeps them stale).
  const panel = useContext(PanelActive);
  const panelRef = useRef(panel);
  panelRef.current = panel;
  // One read in flight: a newer read, a PUT answer, a worker change or unmount aborts the older one.
  const ctl = useRef<AbortController | null>(null);
  const abort = () => {
    ctl.current?.abort();
    ctl.current = null;
  };

  const read = useCallback(async () => {
    if (!id) return;
    const n = ++seq.current;
    abort();
    const c = new AbortController();
    ctl.current = c;
    try {
      const d = await api.workers.idle.get(id, c.signal);
      if (n !== seq.current || c.signal.aborted || holdRef.current?.()) return;
      setSt({ data: d, readAt: Date.now(), error: null, loading: false });
    } catch (e) {
      if (n !== seq.current || c.signal.aborted || holdRef.current?.()) return;
      setSt((x) => ({ ...x, error: e, loading: false }));
    } finally {
      if (ctl.current === c) ctl.current = null;
    }
  }, [id]);

  useEffect(() => {
    seq.current++;
    setSt({ data: null, readAt: 0, error: null, loading: !!id });
    void read();
    if (!poll || !id) return abort;
    const onVis = () => {
      if (visible() && panelRef.current) void read();
    };
    document.addEventListener("visibilitychange", onVis);
    return () => {
      document.removeEventListener("visibilitychange", onVis);
      seq.current++;
      abort();
    };
  }, [id, poll, read]);
  // #69: the 15 s re-read became events — a timer saved elsewhere (`workers`), or a model loaded / unloaded
  // (`models`, which restarts the countdown). The countdown itself still runs locally between reads.
  // W1: a save in flight holds the read (its answer would be dropped): DEFER until it settles.
  useChange(["workers", "models"], () => (holdRef.current?.() ? DEFER : read()), { enabled: poll && !!id });

  /** A PUT answer is a fresh read too. */
  const apply = useCallback((d: WorkerIdle) => {
    seq.current++;
    abort();
    setSt({ data: d, readAt: Date.now(), error: null, loading: false });
  }, []);
  return { ...st, read, apply };
}

/** Re-render on a 15 s beat while visible, so "about N min" moves even between reads. */
function useBeat(on: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!on) return;
    setNow(Date.now()); // panel shown again: refresh at once
    const tick = () => {
      if (visible()) setNow(Date.now());
    };
    const t = setInterval(tick, IDLE_POLL_MS);
    // Back from a hidden tab: move the countdown at once, not up to 15 s later.
    document.addEventListener("visibilitychange", tick);
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [on]);
  return now;
}

type RowMsg = { tone: "ok" | "err"; text: string } | null;

/** P6: a cloud worker has no idle unload (the server answers 409 not_applicable): the block is never drawn for one. */
export function IdleBlock(props: Parameters<typeof IdleBlockInner>[0]) {
  const cloud = useStore((s) => s.workers?.some((w) => w.id === props.workerId && w.kind === "cloud") ?? false);
  return cloud ? null : <IdleBlockInner {...props} />;
}

function IdleBlockInner({ workerId, place = "the graphics card", mem = "GPU memory", fallback = null }: {
  workerId: string;
  /** #64o: where the space is ("the graphics card", "the Mac's memory"). */
  place?: string;
  /** The amber Never line's memory ("GPU memory", "memory"). */
  mem?: string;
  /** Shown when the app has no idle route yet (an older backend). */
  fallback?: React.ReactNode;
}) {
  const uid = useId();
  const saving = useRef(0);
  const idle = useWorkerIdle(workerId, true, () => saving.current > 0);
  const shown = useContext(PanelActive);
  const beat = useBeat(!!idle.data && shown);
  const [msg, setMsg] = useState<Partial<Record<IdleKind, RowMsg>>>({});
  const [pending, setPending] = useState<Partial<Record<IdleKind, IdleValue>>>({});
  const timers = useRef<Partial<Record<IdleKind, ReturnType<typeof setTimeout>>>>({});
  // A save can settle after the block is gone (the Edit panel closed): no state updates then.
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      Object.values(timers.current).forEach((t) => clearTimeout(t));
    };
  }, []);

  const say = (k: IdleKind, m: RowMsg) => {
    if (!mounted.current) return;
    clearTimeout(timers.current[k]);
    setMsg((x) => ({ ...x, [k]: m }));
    if (m?.tone === "ok") timers.current[k] = setTimeout(() => setMsg((x) => ({ ...x, [k]: null })), SAVED_MS);
  };

  async function change(k: IdleKind, raw: string) {
    // W2: the select stays focusable while saving (aria-disabled, not disabled); a change then is ignored.
    if (pending[k] !== undefined) return;
    const v = decodeIdle(raw);
    say(k, null);
    setPending((x) => ({ ...x, [k]: v }));
    saving.current++;
    let reread = false;
    try {
      idle.apply(await api.workers.idle.put(workerId, { [k]: v }));
      say(k, { tone: "ok", text: "Saved" });
    } catch (e) {
      // Roll back (the pending value is dropped, so the select shows the last read) and say why.
      // The 422's `detail` goes next to the select its `field` names (the one changed when it names none).
      say(errorKind(e, k), { tone: "err", text: idleErrorText(e, k) });
      // A 503 can come after the worker applied it; a 502 / kind / never refusal means the worker moved on: re-read.
      const code = e instanceof ApiError ? (e.body as { error?: string } | null)?.error : null;
      reread = e instanceof ApiError && (e.status === 503 || e.status === 502 || code === "kind_unsupported" || code === "never_unsupported");
    } finally {
      saving.current = Math.max(0, saving.current - 1);
      if (mounted.current) setPending((x) => ({ ...x, [k]: undefined }));
    }
    if (reread && mounted.current) void idle.read();
  }

  if (!idle.data) {
    if (idle.loading) return <span className="sub" aria-busy="true">reading the worker…</span>;
    const why = idleReadText(idle.error);
    if (why === null) return <>{fallback ?? "—"}</>;
    return (
      <span className="idle-err">
        <span className="sub">— {why}</span>
        <button type="button" className="link" onClick={() => void idle.read()}>Try again</button>
      </span>
    );
  }

  const d = idle.data;
  if (idleUnusable(d)) {
    return (
      <span className="idle-err">
        <span className="sub">— {IDLE_UNREADABLE}</span>
        <button type="button" className="link" onClick={() => void idle.read()}>Try again</button>
      </span>
    );
  }
  const legacy = d.mode === "legacy";
  return (
    <div className="idleb" role="group" aria-label="Unload when idle">
      {IDLE_KINDS.map((k) => {
        const s = d.kinds[k] ?? { supported: false, reason: "worker_update_needed" };
        const shown = pending[k] !== undefined ? pending[k]! : s.minutes ?? null;
        const sub = s.supported ? kindSub(s) : "";
        const stId = `${uid}-${k}-st`;
        const m = msg[k];
        if (!s.supported) {
          return (
            <div key={k} className="irow off">
              <span className="lab">{KIND_LABEL[k]}</span>
              <span className="dash" aria-hidden="true">—</span>
              <span className="st" id={stId}><span className="sr">{KIND_LABEL[k]}: not settable · </span>{reasonText(k, s.reason)}</span>
            </div>
          );
        }
        const status = idleStatus(k, s, idle.readAt, beat > idle.readAt ? beat : idle.readAt, mem);
        return (
          <div key={k} className="irow">
            <span className="lab">{KIND_LABEL[k]}{sub && <small>{sub}</small>}</span>
            <select
              className="sel"
              aria-label={`Unload ${KIND_LABEL[k]} after`}
              aria-describedby={stId}
              value={shown == null ? "" : encodeIdle(shown)}
              aria-disabled={pending[k] !== undefined || undefined}
              aria-busy={pending[k] !== undefined || undefined}
              onChange={(e) => void change(k, e.target.value)}
            >
              {shown == null && <option value="">—</option>}
              {idleChoices(d.options, shown, d.mode).map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
            <span className="st" id={stId}>
              <span className={`dot${status.on ? " on" : ""}`} aria-hidden="true" />
              <span>{status.text}</span>
              {status.amber && <span className="am">· {status.amber}</span>}
              {/* W3: a persistent polite region (filled with "Saved"), so it is announced; an error is an alert. */}
              <span className="smsg ok" aria-live="polite">{m?.tone === "ok" ? m.text : ""}</span>
              {m?.tone === "err" && <span className="smsg err" role="alert">{m.text}</span>}
            </span>
          </div>
        );
      })}
      <div className="ihint">
        <svg className="i" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></svg>
        <span><b>Room for other work:</b> {roomHint(d, place)}</span>
      </div>
      <span className="sub inote">
        {legacy
          ? "Saved in the app and sent to this worker; it can set Whisper only until it is updated. "
          : "Saved on the worker. "}
        Shorter frees memory sooner; the next request then waits a few seconds while the model loads. LM Studio's own models follow LM Studio's settings.
      </span>
    </div>
  );
}
