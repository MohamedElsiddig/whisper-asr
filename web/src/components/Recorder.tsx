import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { fmtChip } from "../lib/format";
import { callWarning, type Recorder, type Track } from "../lib/recorder";
import { Icon } from "./Icons";
import { LiveSpeedLabelled, LiveSwitch, MarkButton, SubsLabelled } from "./Live";
import { MicPicker } from "./MicPicker";
import { LiveQuietChip } from "./Quiet";

/** Change 27b: the quiet-mic message with "Change microphone" (opens the same picker as the options row). */
export function QuietMic() {
  return (
    <div className="quiet27" role="alert">
      <Icon name="alert" />
      <span>Your microphone is very quiet — is the right mic selected?</span>
      <MicPicker variant="button" align="end" listenWanted />
    </div>
  );
}

/** Bars: the last 3/4 show the recorded peaks; the remaining quarter is a dotted "future" baseline. */
function Wave({ levels, flat, className = "" }: { levels: number[]; flat?: boolean; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [n, setN] = useState(120);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setN(Math.max(30, Math.min(200, Math.floor(e.contentRect.width / 6)))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const pastCap = Math.round(n * 0.75);
  const past = levels.slice(-pastCap);
  const bars = [];
  for (let i = 0; i < n; i++) {
    if (i < past.length) bars.push(<i key={i} style={{ height: `${flat ? 2 : 4 + Math.round(past[i] * (className ? 28 : 38))}px` }} />);
    else bars.push(<i key={i} className="future" />);
  }
  return (
    <div className={`wave ${className}`} ref={ref} aria-hidden="true">
      {bars}
    </div>
  );
}

const pct = (level: number) => Math.round(Math.min(1, level * 1.6) * 100);

function Meter({ level, label }: { level: number; label: string }) {
  const p = pct(level);
  return (
    <div className="meter" role="meter" aria-label={label} aria-valuenow={p} aria-valuemin={0} aria-valuemax={100}>
      <i style={{ width: `${p}%` }} />
    </div>
  );
}

function TrackRow({ who, t, icon, onMute, bad, quiet }: { who: "you" | "others"; t: Track; icon: "mic" | "spkr"; onMute: () => void; bad?: boolean; quiet?: boolean }) {
  const name = who === "you" ? "You" : "Others";
  return (
    <div className={`trk${t.muted ? " muted" : ""}${bad ? " bad" : ""}${quiet ? " quiet" : ""}`}>
      <div className="tl">
        <span className={`spk ${who === "you" ? "you" : "oth"}`}>{name}</span>
        <span className="tsrc" title={t.label}>
          {icon === "mic" ? <Icon name="mic" /> : <Speaker />} {t.label}
        </span>
        <span className="lvl" aria-live="off">{t.muted ? <span className="nc-muted">Muted</span> : bad ? <span className="nc-bad">no signal</span> : quiet ? <span className="q27">{t.db != null ? `${t.db} dB · ` : ""}very quiet</span> : t.db != null ? `${t.db} dB` : "—"}</span>
        <button type="button" className="mute" aria-pressed={t.muted} aria-label={`${t.muted ? "Unmute" : "Mute"} ${name}`} onClick={onMute}>
          {icon === "mic" ? <Icon name="mic" /> : <Speaker />}
          {t.muted ? "Muted" : "Mute"}
        </button>
      </div>
      {/* muted or no signal: the input is dropped, so show it flat */}
      <Wave levels={t.levels} flat={bad || t.muted} className="w2" />
      <Meter level={bad || t.muted ? 0 : t.level} label={`${name} input level${t.muted ? " (muted)" : ""}`} />
      {quiet && <QuietMic />}
    </div>
  );
}

export function Speaker() {
  return (
    <svg className="i" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M11 5 6 9H3v6h3l5 4z" />
      <path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13" />
    </svg>
  );
}

/** Step 2 of 2 while the browser's share dialog is open (the mini dialog pictures Chrome's own UI). */
function PickStep({ onCancel }: { onCancel: () => void }) {
  return (
    <div className="dz dz-pick" role="status" aria-live="polite">
      <div className="pickc">
        <div className="ptxt">
          <span className="micro">Step 2 of 2</span>
          <b>
            Choose <u>Entire screen</u> + <u>Share system audio</u> in Chrome's dialog
          </b>
          <span>The dialog is Chrome's, not ours. Only the audio is kept; the video is dropped right away.</span>
          <div className="row">
            <button type="button" className="btn" onClick={onCancel}>Cancel</button>
            <span className="wait"><span className="spin" aria-hidden="true" />waiting for Chrome…</span>
          </div>
        </div>
        <div className="cdlg" aria-hidden="true">
          <div className="ct">Choose what to share</div>
          <div className="ctabs"><span>Chrome Tab</span><span>Window</span><span className="on">Entire screen</span></div>
          <div className="cthumb"><i /><i /><i /></div>
          <div className="ctog"><span className="sw on"><i /></span>Share system audio</div>
          <div className="cbtn"><span>Cancel</span><span className="b">Share</span></div>
        </div>
      </div>
    </div>
  );
}

/** `children` sit under the timer row (#80-16: the calendar event strip). */
export function RecorderPanel({ rec, onStop, busy, children }: { rec: Recorder; onStop: () => void; busy: boolean; children?: ReactNode }) {
  const st = rec.st;
  if (st.phase === "picking") return <PickStep onCancel={rec.discard} />;
  const call = st.mode === "call" && st.phase === "recording";
  const warn = callWarning(st);
  const p = pct(rec.level);
  const lv = p < 4 || rec.quiet ? "very quiet" : p > 92 ? "too loud" : "level ok";
  return (
    <div className={`dz rec${call ? " dz-call" : ""}`} aria-label="Recorder">
      <div className="rec-top">
        <span className="recdot" aria-hidden="true" />
        <span className="lbl">{st.phase === "recording" ? "Recording" : "Starting…"}</span>
        <span className="timer" role="timer" aria-label="Elapsed">{fmtChip(rec.elapsed)}</span>
        {call ? (
          <span className="chtag"><span className="dot" aria-hidden="true" />2 channels: You / Others</span>
        ) : (
          <span className="mic"><Icon name="mic" /><span>{rec.micName || "Microphone"}</span></span>
        )}
        {/* change 25: the same labels as the options panel */}
        <span className="rec-live">
          <span className="olab" id="rec-opt-live">Live transcript</span>
          <LiveSwitch compact stateText labelledBy="rec-opt-live" />
          <LiveSpeedLabelled />
          <SubsLabelled />
        </span>
      </div>
      {children}
      {call ? (
        <>
          {warn && st.call === "ended" ? (
            // 22a: sharing stopped → the mic keeps recording into the same job; one click re-shares the call side.
            <div className="nocall stopped" role="alert">
              <Icon name="alert" />
              <span>
                <b>Call audio stopped</b> · the mic is still recording into this job. Re-share to record the call again.
              </span>
              <button type="button" className="btn sm danger" onClick={rec.retryCall} disabled={st.retrying}>
                {st.retrying ? <><span className="spin" aria-hidden="true" />waiting for Chrome…</> : "Re-share"}
              </button>
            </div>
          ) : warn ? (
            <div className="nocall" role="alert">
              <Icon name="alert" />
              <span>
                <b>No call audio detected.</b> Stop and share again with ‘Share system audio’ on. Recording mic only for now.
              </span>
              <button type="button" className="btn sm" onClick={rec.retryCall} disabled={st.retrying}>
                {st.retrying ? <><span className="spin" aria-hidden="true" />waiting for Chrome…</> : "Retry"}
              </button>
            </div>
          ) : null}
          <div className="trks">
            <TrackRow who="you" t={rec.mic} icon="mic" onMute={() => rec.toggleMute("mic")} quiet={rec.quiet} />
            <TrackRow who="others" t={rec.sys} icon="spkr" onMute={() => rec.toggleMute("sys")} bad={warn} />
          </div>
        </>
      ) : (
        <>
          <Wave levels={rec.levels} flat={rec.quiet} />
          {rec.quiet && <QuietMic />}
        </>
      )}
      <div className="rec-bot">
        {!call && (
          <>
            <Meter level={rec.level} label="Input level" />
            <span className={`lv${lv === "level ok" ? "" : " warn"}`}>{lv}</span>
          </>
        )}
        {/* P3.8 · S2 (change 34): the Live session's quiet-speech gain, measured once after 5 s */}
        <LiveQuietChip />
        <div className="acts">
          <MarkButton />
          <button type="button" className="btn" onClick={rec.discard} disabled={busy}>Discard</button>
          <button type="button" className="btn primary" onClick={onStop} disabled={busy || st.phase !== "recording"}>
            <Icon name="stop" style={{ fill: "currentColor", stroke: "none" }} />
            Stop &amp; transcribe
          </button>
        </div>
      </div>
    </div>
  );
}
