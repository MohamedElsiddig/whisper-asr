import { modelKeyOf, MODELS } from "../lib/models";
import { api } from "../api/client";
import type { TextModelState } from "../api/types";
import { SOURCE_LABEL } from "../lib/textmodel";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { fmtChip, langName } from "../lib/format";
import { subKey, useLiveState, type LiveState } from "../lib/liveSession";
import { LATENCY_HINT, LATENCY_LABEL, type LiveLatency, type LiveSeg } from "../lib/liveWindow";
import { useRecorderCtx, type Mark } from "../lib/RecorderContext";
import { MenuButton } from "./ExportBar";
import { Icon } from "./Icons";
import { SpeakerChip, textDir } from "./Transcript";

const LATS: LiveLatency[] = ["faster", "balanced", "accurate"];
const pausedState = (s: LiveState) => s.status === "paused" || s.status === "offline" || s.status === "error";

/** role=switch "Live transcript · on/off" (all instances read the same remembered value). */
/**
 * role=switch for Live transcript. Change 25: inside a labelled row (`stateText`) it shows just On / Off / Paused,
 * named by the row label; standalone it carries its own "Live transcript · on/off" label.
 */
export function LiveSwitch({ compact = false, stateText = false, labelledBy }: { compact?: boolean; stateText?: boolean; labelledBy?: string }) {
  const { liveOn, setLiveOn, live } = useRecorderCtx();
  const ls = useLiveState(live);
  const paused = liveOn && pausedState(ls);
  const state = paused ? "paused" : liveOn ? "on" : "off";
  return (
    <button
      type="button"
      role="switch"
      aria-checked={liveOn}
      aria-labelledby={labelledBy}
      aria-label={labelledBy ? undefined : "Live transcript"}
      className={`lswitch${liveOn ? " on" : ""}${compact ? " compact" : ""}`}
      onClick={() => setLiveOn(!liveOn)}
    >
      <span className="ltrack" aria-hidden="true"><i /></span>
      {stateText ? (
        <span className={`lstate solo${paused ? " paused" : ""}`}>{state[0].toUpperCase() + state.slice(1)}</span>
      ) : (
        <span className="llab">
          Live transcript <span className={`lstate${paused ? " paused" : ""}`}>· {state}</span>
        </span>
      )}
    </button>
  );
}

/** #96: role=switch "English subtitles" (On/Off, named by its row label), only while Live is on. */
export function SubsSwitch({ compact = false, labelledBy }: { compact?: boolean; labelledBy: string }) {
  const { liveOn, subsOn, setSubsOn } = useRecorderCtx();
  if (!liveOn) return null;
  return (
    <button type="button" role="switch" aria-checked={subsOn} aria-labelledby={labelledBy} className={`lswitch${subsOn ? " on" : ""}${compact ? " compact" : ""}`} onClick={() => setSubsOn(!subsOn)}>
      <span className="ltrack" aria-hidden="true"><i /></span>
      <span className="lstate solo">{subsOn ? "On" : "Off"}</span>
    </button>
  );
}

/** #96: the Options hint; the source name is the Translate-with source (a free GET, no model call). */
export function SubsHint() {
  const [tm, setTm] = useState<TextModelState | null>(null);
  useEffect(() => {
    api.textModel().then(setTm, () => {});
  }, []);
  const src = tm && (tm.translate_source && tm.translate_source !== "same" ? tm.translate_source : tm.source);
  return <>An English line under each finished line{src ? ` · by ${SOURCE_LABEL[src]}` : ""} · not saved</>;
}

/** 23a: Faster / Balanced / Accurate, visible while Live is on; a change applies from the next slice. */
export function LatencySeg({ labelledBy }: { labelledBy?: string }) {
  const { liveOn, latency, setLatency } = useRecorderCtx();
  if (!liveOn) return null;
  return (
    <div className="seg sm latseg" role="group" aria-labelledby={labelledBy} aria-label={labelledBy ? undefined : "Live speed"}>
      {LATS.map((l) => (
        <button key={l} type="button" aria-pressed={latency === l} title={LATENCY_HINT[l]} onClick={() => setLatency(l)}>
          {LATENCY_LABEL[l]}
        </button>
      ))}
    </div>
  );
}

/** "Live speed [Faster|Balanced|Accurate]" for the recorder's top row (only while Live is on). */
export function LiveSpeedLabelled() {
  const { liveOn } = useRecorderCtx();
  if (!liveOn) return null;
  // One group, so the label never ends up alone at the end of a line with its control on the next (QA r6, 1440 px).
  return (
    <span className="lspeed">
      <span className="olab" id="rec-opt-lat">Live speed</span>
      <LatencySeg labelledBy="rec-opt-lat" />
    </span>
  );
}

/** #96: "English subtitles [On]" for the recorder's top row, after Live speed. */
export function SubsLabelled() {
  const { liveOn } = useRecorderCtx();
  if (!liveOn) return null;
  return (
    <span className="lspeed">
      <span className="olab" id="rec-opt-subs">English subtitles</span>
      <SubsSwitch compact labelledBy="rec-opt-subs" />
    </span>
  );
}

/** Compact "⏱ Balanced ▾" for the global bar. */
export function LatencyMenu() {
  const { liveOn, latency, setLatency } = useRecorderCtx();
  if (!liveOn) return null;
  return (
    <MenuButton
      icon={<span aria-hidden="true">⏱</span>}
      label={LATENCY_LABEL[latency]}
      title="Live latency"
      items={LATS.map((l) => ({ key: l, label: <><b>{l === latency ? "✓ " : ""}{LATENCY_LABEL[l]}</b><span className="sub">{LATENCY_HINT[l]}</span></>, onSelect: () => setLatency(l) }))}
    />
  );
}

export function LiveReason() {
  const { liveOn, live } = useRecorderCtx();
  const ls = useLiveState(live);
  if (!liveOn || !pausedState(ls) || !ls.reason) return null;
  return <p className="lreason" role="status"><Icon name="alert" />{ls.reason}</p>;
}

/** #96: subtitles stopped (no model, LM Studio down…); Live carries on. Retry resends the oldest waiting group. */
function SubsReason() {
  const { live, subsOn } = useRecorderCtx();
  const ls = useLiveState(live);
  if (!subsOn || !live || !ls.subsPaused) return null;
  return (
    <p className="lreason subs-pause" role="status">
      <Icon name="alert" /><span>Subtitles paused — {ls.subsPaused}</span>
      <button type="button" className="btn sm" onClick={() => live.retrySubs()}>Retry</button>
    </p>
  );
}

export function MarkButton({ small = false }: { small?: boolean }) {
  const { marks, addMark, rec } = useRecorderCtx();
  return (
    <button type="button" className={`btn markbtn${small ? " sm" : ""}`} onClick={addMark} disabled={rec.st.phase !== "recording"} aria-keyshortcuts="M" title="Mark this moment (M)">
      <span aria-hidden="true">⚑</span>Mark<kbd aria-hidden="true">M</kbd>
      {marks.length > 0 && <span className="mcount" aria-label={`${marks.length} marks`}>{marks.length}</span>}
    </button>
  );
}

/** "⚑ Marked 12:34 [Add a note (optional)]" — Enter saves, Esc skips. */
export function MarkRow({ m, i, editable }: { m: Mark; i: number; editable: boolean }) {
  const { editingMark, setMarkNote, closeMarkNote } = useRecorderCtx();
  const editing = editable && editingMark === i;
  const [v, setV] = useState(m.note);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (editing) ref.current?.focus({ preventScroll: true });
  }, [editing]);
  return (
    <li className="lmark" data-mark={i}>
      <span className="lmt">⚑ Marked {fmtChip(m.t)}</span>
      {editing ? (
        <>
          <input
            ref={ref}
            className="lmnote"
            value={v}
            placeholder="Add a note (optional)"
            aria-label={`Note for the mark at ${fmtChip(m.t)}`}
            onChange={(e) => setV(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") setMarkNote(i, v);
              else if (e.key === "Escape") closeMarkNote();
            }}
            onBlur={() => setMarkNote(i, v)}
          />
          <kbd aria-hidden="true">Enter</kbd>
        </>
      ) : (
        m.note && <span className="lmn">· {m.note}</span>
      )}
    </li>
  );
}

type Item = { k: "line"; l: LiveSeg } | { k: "mark"; m: Mark; i: number };
const TAIL = 300; // long meetings: only the newest rows are in the DOM

const SUB_TEXT: Record<string, string> = { wait: "Loading translator…", behind: "not translated (behind)" };

function LiveRow({ l, two, sub }: { l: LiveSeg; two: boolean; sub?: string }) {
  return (
    <li className={`lline${l.final ? "" : " partial"}`}>
      <span className="ts" dir="ltr">{fmtChip(l.start)}</span>
      {two && (l.speaker ? <SpeakerChip who={l.speaker} /> : <span aria-hidden="true" />)}
      <p dir={textDir(l.text)}>{l.final ? l.text : <>{l.text} <span className="lli">… listening</span></>}</p>
      {l.final && sub && <p className={`lsub${SUB_TEXT[sub] ? " pending" : ""}`} lang="en" dir="ltr">{SUB_TEXT[sub] ?? sub}</p>}
    </li>
  );
}

/** The live list: role=log, newest at the bottom, auto-scroll with "Jump to latest" when scrolled up. */
export function LiveList({ lines, marks, two, language, dim = false, editable = true, subs }: { lines: LiveSeg[]; marks: Mark[]; two: boolean; language: string | null; dim?: boolean; editable?: boolean; subs?: Record<string, string> }) {
  const box = useRef<HTMLOListElement>(null);
  const [pinned, setPinned] = useState(true);
  const [showAll, setShowAll] = useState(false);
  const items: Item[] = [...lines.map((l) => ({ k: "line" as const, l })), ...marks.map((m, i) => ({ k: "mark" as const, m, i }))].sort(
    (a, b) => (a.k === "line" ? a.l.start : a.m.t) - (b.k === "line" ? b.l.start : b.m.t),
  );
  const shown = showAll ? items : items.slice(-TAIL);
  useLayoutEffect(() => {
    const el = box.current;
    if (el && pinned) el.scrollTop = el.scrollHeight;
  });
  const rtl = language === "ar";
  return (
    <div className={`llist-wrap${dim ? " dim" : ""}`}>
      <ol
        ref={box}
        className="llist"
        role="log"
        aria-live={dim ? "off" : "polite"}
        aria-label="Live transcript"
        dir={rtl ? "rtl" : "ltr"}
        lang={language ?? undefined}
        onScroll={(e) => {
          const el = e.currentTarget;
          setPinned(el.scrollHeight - el.scrollTop - el.clientHeight < 40);
        }}
      >
        {!showAll && items.length > TAIL && (
          <li className="lmore">
            <button type="button" className="btn sm" onClick={() => setShowAll(true)}>Show {items.length - TAIL} earlier lines</button>
          </li>
        )}
        {shown.map((it) => (it.k === "line" ? <LiveRow key={`l${it.l.start}-${it.l.speaker ?? ""}-${it.l.final}`} l={it.l} two={two} sub={subs?.[subKey(it.l)]} /> : <MarkRow key={`m${it.i}`} m={it.m} i={it.i} editable={editable} />))}
        {!items.length && <li className="lempty">Waiting for speech…</li>}
      </ol>
      {!pinned && !dim && (
        <button type="button" className="btn sm jumplatest" onClick={() => { setPinned(true); const el = box.current; if (el) el.scrollTop = el.scrollHeight; }}>
          ↓ Jump to latest
        </button>
      )}
    </div>
  );
}

/** Live panel under the recorder while recording with Live on. */
export function LivePanel() {
  const { live, liveOn, marks, rec, subsOn } = useRecorderCtx();
  const ls = useLiveState(live);
  if (!liveOn || !live) return null;
  const paused = pausedState(ls);
  const en = live.opts.language === "en" || ls.language === "en";
  return (
    <section className="livep" aria-label="Live transcript">
      <div className="lhead">
        <span className={`ldot${paused ? " paused" : ls.status === "live" ? " on" : ""}`} aria-hidden="true" />
        <b>Live</b>
        <span className="muted">
          {paused ? "· paused" : ls.lagSec != null ? `· ~${Math.max(1, Math.round(ls.lagSec))} s behind (measured)` : "· starting…"}
          {modelKeyOf(live.opts.model) ? ` · ${MODELS[modelKeyOf(live.opts.model)!].label}` : ""}
          {ls.language ? ` · ${langName(ls.language).replace(/ \(\w+\)$/, "")}${ls.auto ? " (auto-detected)" : ""}` : ""}
        </span>
        {subsOn && en && <span className="muted">· English speech, no subtitles needed</span>}
        <span className="sp" />
        {marks.length > 0 && <span className="lmarks">⚑ {marks.length} {marks.length === 1 ? "mark" : "marks"}</span>}
      </div>
      <LiveReason />
      <SubsReason />
      <LiveList lines={ls.lines} marks={marks} two={rec.st.mode === "call"} language={ls.language} subs={subsOn ? ls.subs : undefined} />
    </section>
  );
}

/** Marks while Live is off: the newest mark with its note field, under the recorder. */
export function MarksStrip() {
  const { liveOn, marks } = useRecorderCtx();
  if (liveOn || !marks.length) return null;
  const i = marks.length - 1;
  return (
    <ol className="llist marks-only" aria-label="Marks">
      <MarkRow m={marks[i]} i={i} editable />
    </ol>
  );
}

/** Newest live line for the global bar (truncated). */
export function LatestLiveLine() {
  const { live, liveOn } = useRecorderCtx();
  const ls = useLiveState(live);
  if (!liveOn || !live) return null;
  const last = [...ls.lines].reverse().find((l) => l.text.trim());
  if (pausedState(ls)) return <span className="rb-live paused" title={ls.reason ?? undefined}>Live paused</span>;
  return last ? (
    <span className="rb-live" dir="auto" title={last.text}>
      <span className="ldot on" aria-hidden="true" />
      {last.text}
    </span>
  ) : null;
}
