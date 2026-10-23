import { useLayoutEffect, useRef, useState } from "react";
import { fmtChip } from "../lib/format";
import { useRecorderCtx } from "../lib/RecorderContext";
import { hrefFor, navigate, type Page } from "../lib/router";
import { Icon } from "./Icons";
import { LatencyMenu, LatestLiveLine, MarkButton } from "./Live";

function MiniLevel({ who, level, muted, bad }: { who: string; level: number; muted?: boolean; bad?: boolean }) {
  const p = muted || bad ? 0 : Math.round(Math.min(1, level * 1.6) * 100);
  return (
    <span className="rbl">
      <span className="rbl-who">{who}</span>
      <span className="rbl-m" role="meter" aria-label={`${who} level${muted ? " (muted)" : ""}`} aria-valuenow={p} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${p}%` }} />
      </span>
    </span>
  );
}

/** P3.4: shown on every other page while a recording runs, so it is never out of sight (pending owner review). */
export function GlobalRecordingBar({ page }: { page: Page }) {
  const { rec, active, stopAndUpload, setMicPickerWanted } = useRecorderCtx();
  const [busy, setBusy] = useState(false);
  const bar = useRef<HTMLDivElement>(null);
  // This bar sticks to the top of the scroller above everything (z-index 7). Change 32a: the System tab
  // strip sticks under it, so publish the bar's measured height (`--recbar-h`, read by `.stbar` in
  // styles.css) — it wraps differently on the phone and in the two-line/live states.
  const shown = active && page !== "transcribe";
  useLayoutEffect(() => {
    const el = bar.current;
    const scroller = el?.closest<HTMLElement>(".main");
    if (!el || !scroller) return;
    const apply = () => scroller.style.setProperty("--recbar-h", `${el.offsetHeight}px`);
    apply();
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(apply);
    ro?.observe(el);
    return () => {
      ro?.disconnect();
      scroller.style.removeProperty("--recbar-h");
    };
  }, [shown]);
  if (!shown) return null;
  const call = rec.st.mode === "call";
  const recording = rec.st.phase === "recording";
  return (
    <div className="recbar" role="region" aria-label="Recording in progress" ref={bar}>
      <span className="recdot" aria-hidden="true" />
      <b>{recording ? "Recording" : "Starting recording…"}</b>
      <span className="timer mono" role="timer" aria-label="Elapsed">{fmtChip(rec.elapsed)}</span>
      {recording && (
        <span className="rb-levels">
          <MiniLevel who="You" level={rec.mic.level} muted={rec.mic.muted} />
          {call && <MiniLevel who="Others" level={rec.sys.level} muted={rec.sys.muted} bad={rec.st.call !== "ok"} />}
        </span>
      )}
      {recording && call && rec.st.call === "ended" && (
        <span className="rb-stopped" role="alert">
          <Icon name="alert" />Call audio stopped
          <button type="button" className="btn sm danger" onClick={rec.retryCall} disabled={rec.st.retrying}>
            {rec.st.retrying ? "waiting for Chrome…" : "Re-share"}
          </button>
        </span>
      )}
      {/* Change 27b: the quiet-mic warning follows you to every page */}
      {recording && rec.quiet && (
        <button
          type="button"
          className="rbq"
          onClick={() => {
            setMicPickerWanted(true);
            navigate(hrefFor.transcribe);
          }}
        >
          Mic very quiet · Change
        </button>
      )}
      {recording && <LatestLiveLine />}
      <span className="sp" />
      {recording && <LatencyMenu />}
      {recording && <MarkButton small />}
      <button
        type="button"
        className="btn sm primary"
        disabled={!recording || busy}
        onClick={async () => {
          setBusy(true);
          try {
            await stopAndUpload();
          } finally {
            setBusy(false);
          }
        }}
      >
        <Icon name="stop" style={{ fill: "currentColor", stroke: "none" }} />
        Stop &amp; transcribe
      </button>
      <button type="button" className="btn sm" onClick={() => navigate(hrefFor.transcribe)}>Go to recorder</button>
    </div>
  );
}

/** Crash safety: an unfinished recording found in the browser's backup. */
export function RecoveryCard() {
  const { recovery, uploadRecovery, discardRecovery } = useRecorderCtx();
  const [busy, setBusy] = useState(false);
  if (!recovery) return null;
  const when = new Date(recovery.meta.startedAt);
  return (
    <div className="mbanner recover" role="alert">
      <span className="mic2" aria-hidden="true">!</span>
      <div className="mt">
        <b>Recover unsaved recording ({fmtChip(recovery.meta.durationSec)})</b>
        <span>
          {recovery.meta.channels === 2 ? "Call recording (You / Others)" : "Mic recording"} started {when.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}. It was not uploaded.
        </span>
      </div>
      <button type="button" className="btn sm danger" disabled={busy} onClick={() => discardRecovery()}>Discard</button>
      <button
        type="button"
        className="btn sm primary"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await uploadRecovery();
          } finally {
            setBusy(false);
          }
        }}
      >
        <Icon name="up" />Upload
      </button>
    </div>
  );
}

/** After an unexpected end, say what happened; the partial audio was already uploaded. */
export function EndedEarlyNotice() {
  const { endedEarly, dismissEndedEarly } = useRecorderCtx();
  if (!endedEarly) return null;
  return (
    <div className="mbanner" role="status">
      <span className="mic2" aria-hidden="true">!</span>
      <div className="mt">
        <b>Recording ended early: {endedEarly.reason}</b>
        <span>The {fmtChip(endedEarly.durationSec)} recorded so far was kept and uploaded for transcription.</span>
      </div>
      <button type="button" className="btn sm" onClick={dismissEndedEarly}>Dismiss</button>
    </div>
  );
}
