import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Segment } from "../api/types";
import type { DiffToken, SegmentDiff } from "../lib/cleanup";
import { fmtChip, speakerName } from "../lib/format";
import { LineEditor, Pencil, SavedBar, type LineEditApi } from "./LineEdit";

// ---------------------------------------------------------------- view toggle (change 1a)
export type TranscriptView = "timestamps" | "full";
const VIEW_KEY = "transcriptView";

function readView(): TranscriptView {
  try {
    return localStorage.getItem(VIEW_KEY) === "full" ? "full" : "timestamps";
  } catch {
    return "timestamps";
  }
}

export function useTranscriptView(): [TranscriptView, (v: TranscriptView) => void] {
  const [v, setV] = useState<TranscriptView>(readView);
  const set = useCallback((n: TranscriptView) => {
    setV(n);
    try {
      localStorage.setItem(VIEW_KEY, n);
    } catch {
      /* private mode */
    }
  }, []);
  return [v, set];
}

export function ViewToggle({ view, onChange }: { view: TranscriptView; onChange: (v: TranscriptView) => void }) {
  return (
    <div className="seg vt" role="group" aria-label="Transcript view">
      <button type="button" aria-pressed={view === "timestamps"} onClick={() => onChange("timestamps")}>Timestamps</button>
      <button type="button" aria-pressed={view === "full"} onClick={() => onChange("full")}>Full text</button>
    </div>
  );
}

// ---------------------------------------------------------------- windowing
/** Below this many items everything is rendered (exact layout, card fits content). */
export const WINDOW_THRESHOLD = 250;
const OVERSCAN = 600; // px

type MeasureRef = (el: HTMLElement | null) => void;

interface WindowedProps {
  as: "ol" | "div";
  count: number;
  estimate: number;
  itemKey: (i: number) => string | number;
  /** Must render one element and attach `mref` to it. */
  renderItem: (i: number, mref: MeasureRef) => ReactNode;
  spacer: (h: number, key: string) => ReactNode;
  className: string;
  /** Index to keep in view (active segment while playing). */
  follow: number | null;
  /**
   * Change 39: an index that must be in the DOM even though the reader is somewhere else (a line being
   * edited, opened from Full text). The window moves to it once and stays until the reader scrolls.
   */
  reveal?: number | null;
  attrs?: Record<string, string | undefined>;
}

/**
 * Variable-height windowing: rows are measured after render (ResizeObserver) and cached by key,
 * unmeasured rows use `estimate`. Only rows inside the viewport ± OVERSCAN are in the DOM.
 */
function Windowed({ as: Tag, count, estimate, itemKey, renderItem, spacer, className, follow, reveal, attrs }: WindowedProps) {
  const box = useRef<HTMLElement | null>(null);
  const heights = useRef(new Map<string, number>());
  const els = useRef(new Map<string, HTMLElement>());
  const [, bump] = useState(0);
  const [view, setView] = useState({ top: 0, h: 620 });
  /** The row a reveal asked for; cleared by the next scroll (ours or the reader's). */
  const [pinned, setPinned] = useState<number | null>(null);
  const ro = useRef<ResizeObserver | null>(null);

  useLayoutEffect(() => {
    const el = box.current!;
    const upd = () => setView({ top: el.scrollTop, h: el.clientHeight || 620 });
    upd();
    const r = new ResizeObserver(upd);
    r.observe(el);
    return () => r.disconnect();
  }, []);

  if (!ro.current && typeof ResizeObserver !== "undefined")
    ro.current = new ResizeObserver((entries) => {
      let changed = false;
      for (const e of entries) {
        const el = e.target as HTMLElement;
        const h = el.offsetHeight;
        const k = el.dataset.vk;
        if (k && h && heights.current.get(k) !== h) {
          heights.current.set(k, h);
          changed = true;
        }
      }
      if (changed) bump((x) => x + 1);
    });
  useEffect(() => () => ro.current?.disconnect(), []);

  const offsets = new Float64Array(count + 1);
  for (let i = 0; i < count; i++) offsets[i + 1] = offsets[i] + (heights.current.get(String(itemKey(i))) ?? estimate);
  const find = (y: number) => {
    let lo = 0, hi = count;
    while (lo < hi) {
      const m = (lo + hi) >> 1;
      if (offsets[m + 1] <= y) lo = m + 1;
      else hi = m;
    }
    return Math.min(lo, Math.max(0, count - 1));
  };
  // Change 39: a reveal keeps the row it points at inside the rendered window. The window is anchored
  // on that row (not on `view.top`), so it is in the DOM on the very first pass — no scroll event needed,
  // which also makes it testable in jsdom. The next scroll releases it.
  useEffect(() => {
    setPinned(reveal != null && reveal >= 0 && reveal < count ? reveal : null);
  }, [reveal, count]);
  const anchorTop = pinned != null ? Math.max(0, offsets[pinned] - view.h / 3) : view.top;
  const start = count ? find(Math.max(0, anchorTop - OVERSCAN)) : 0;
  const end = count ? find(anchorTop + view.h + OVERSCAN) : -1;

  // Bring a revealed row into view once (the row is already rendered by the anchored window above).
  useEffect(() => {
    if (pinned == null) return;
    const el = box.current!;
    el.scrollTop = Math.max(0, offsets[pinned] - el.clientHeight / 3);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pinned]);

  // Keep the followed row visible (without moving the page).
  useEffect(() => {
    if (follow == null || follow < 0 || follow >= count) return;
    const el = box.current!;
    const top = offsets[follow], bot = offsets[follow + 1];
    if (top < el.scrollTop || bot > el.scrollTop + el.clientHeight) el.scrollTop = Math.max(0, top - el.clientHeight / 3);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [follow]);

  const mrefFor = (k: string): MeasureRef => (el) => {
    const old = els.current.get(k);
    if (old && old !== el) ro.current?.unobserve(old);
    if (el) {
      el.dataset.vk = k;
      els.current.set(k, el);
      ro.current?.observe(el);
    } else els.current.delete(k);
  };

  const items: ReactNode[] = [];
  for (let i = start; i <= end; i++) items.push(renderItem(i, mrefFor(String(itemKey(i)))));

  return (
    <Tag
      ref={box as never}
      className={`${className} virt`}
      onScroll={(e: React.UIEvent<HTMLElement>) => {
        // A scroll — the reader's, or the one that brought the revealed row into view — ends the pin.
        setPinned(null);
        setView({ top: e.currentTarget.scrollTop, h: e.currentTarget.clientHeight });
      }}
      {...attrs}
    >
      {spacer(offsets[start], "sp-top")}
      {items}
      {spacer(Math.max(0, offsets[count] - offsets[end + 1]), "sp-bot")}
    </Tag>
  );
}

// ---------------------------------------------------------------- shared helpers
const ARABIC = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/;
/**
 * dir="auto" picks the first strong character, so an Arabic line that opens with an English term
 * ("requestor يمشي ليه") would flip to LTR. Lines containing Arabic are RTL; everything else stays auto.
 */
export function textDir(text: string): "rtl" | "auto" {
  return ARABIC.test(text) ? "rtl" : "auto";
}

export function activeIndex(segments: Segment[], t: number): number {
  let lo = 0, hi = segments.length - 1, ans = -1;
  while (lo <= hi) {
    const m = (lo + hi) >> 1;
    if (segments[m].start <= t + 0.05) {
      ans = m;
      lo = m + 1;
    } else hi = m - 1;
  }
  return ans;
}

/**
 * Change 35d: the segment to open a search hit on. A `t` past the last line uses the last one, one
 * under the first uses the first (a hit can point at a moment a filtered line used to cover).
 */
export function jumpIndex(segments: Segment[], t: number): number {
  if (!segments.length) return -1;
  const i = activeIndex(segments, t);
  return i < 0 ? 0 : i;
}

export interface FlagMark {
  t: number;
  note: string;
}
/** Segments within ±15 s of a mark ("Show only marked moments"). */
export function markedOnly(segments: Segment[], marks: FlagMark[]): Segment[] {
  return segments.filter((s) => marks.some((m) => s.end >= m.t - 15 && s.start <= m.t + 15));
}

/** Change 27b: the tag on a hidden (filtered) line that "show" reveals. */
export function hiddenTag(reason: Segment["filter_reason"]): string {
  return reason === "filler" ? "hidden · filler" : "hidden · not speech";
}

interface ViewProps {
  /** Change 27b: a notice shown before the first line (e.g. "No speech detected on your mic"). */
  notice?: ReactNode;
  marks?: FlagMark[];
  onMark?: (t: number) => void;
  segments: Segment[];
  active: number;
  onSeek?: (t: number) => void;
  language: string | null;
  partial?: number | null; // start time of the next, not-yet-transcribed segment (running)
  canSeek: boolean;
  follow?: boolean;
  /** Running job: cap the height and stick to the newest text unless the reader scrolled up. */
  live?: boolean;
  /** Change 35d: segment index to scroll to, focus and highlight (opened at `?t=`). */
  jump?: number | null;
  /** Change 38: the "Show changes" marks, computed once when the owner turns the switch on. */
  diff?: SegmentDiff | null;
  /** Change 39: the original transcript of a finished job may be edited in place. */
  editable?: boolean;
  /** Change 39: an editor is open but paused (a Live session started) — keep the draft, do not save it. */
  editPaused?: boolean;
  /** Change 39: the one open editor (state lives in the job card, so only one row can be open). */
  editor?: LineEditApi;
  /** Change 39 (answer A): a Full-text sentence pencil opens that line in Timestamps. */
  onEditSentence?: (idx: number) => void;
}

function useStickToBottom(ref: React.RefObject<HTMLElement | null>, live: boolean | undefined, dep: number) {
  const pinned = useRef(true);
  useEffect(() => {
    const el = ref.current;
    if (!live || !el) return;
    const onScroll = () => (pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60);
    el.addEventListener("scroll", onScroll);
    return () => el.removeEventListener("scroll", onScroll);
  }, [ref, live]);
  useLayoutEffect(() => {
    const el = ref.current;
    if (live && el && pinned.current) el.scrollTop = el.scrollHeight;
  }, [ref, live, dep]);
}

// ---------------------------------------------------------------- Timestamps view
export function SpeakerChip({ who }: { who: "you" | "others" }) {
  return <span className={`spk ${who === "you" ? "you" : "oth"}`}>{speakerName(who)}</span>;
}

/**
 * Change 38: the cleaned line with its changed words marked. The dotted underline is a shape signal (not
 * colour alone); the tooltip names the word it replaced, and flips to the right edge in the second half
 * of a line so it cannot run past the card on a phone.
 */
export function MarkedWords({ tokens }: { tokens: DiffToken[] }) {
  return (
    <>
      {tokens.map((t, i) => (
        <Fragment key={i}>
          {t.changed ? (
            <span
              className="cdw"
              data-tip={t.was ? `was: ${t.was}` : undefined}
              data-side={i * 2 > tokens.length ? "end" : undefined}
              title={t.was ? `was: ${t.was}` : "changed"}
            >
              {t.text}
              <span className="sr">{t.was ? ` (was: ${t.was})` : " (changed)"}</span>
            </span>
          ) : (
            t.text
          )}
          {i < tokens.length - 1 ? " " : ""}
        </Fragment>
      ))}
    </>
  );
}

function SegRow({ s, on, canSeek, onSeek, mref, two, jump, diff, changed, editable, paused, editor }: { s: Segment; on: boolean; canSeek: boolean; onSeek?: (t: number) => void; mref?: MeasureRef; two?: boolean; jump?: boolean; diff?: DiffToken[]; changed?: boolean; editable?: boolean; paused?: boolean; editor?: LineEditApi }) {
  // Change 39: the saved text stands in until the job detail reloads; the editor replaces the line.
  const text = editor?.edits[s.idx] ?? s.text;
  // A Live session can start while a draft is open: the editor stays (disabled) so the draft is not lost.
  const editing = !!editor && editor.idx === s.idx && (!!editable || !!paused);
  const saved = editable ? editor?.saved[s.idx] : undefined;
  return (
    <li
      ref={mref}
      data-idx={s.idx}
      className={[on ? "on" : "", two ? "two" : "", s.filtered ? "hid" : "", jump ? "jump" : "", changed ? "cchg" : "", editable ? "er" : "", editing ? "editing" : ""].filter(Boolean).join(" ") || undefined}
      aria-current={on ? "true" : undefined}
      tabIndex={jump ? -1 : undefined}
      data-jump={jump ? "1" : undefined}
    >
      <button
        type="button"
        className="ts"
        dir="ltr"
        disabled={!canSeek}
        aria-label={canSeek ? `Play from ${fmtChip(s.start)}` : `Starts at ${fmtChip(s.start)}`}
        onClick={() => onSeek?.(s.start)}
      >
        {fmtChip(s.start)}
      </button>
      {two && (s.speaker ? <SpeakerChip who={s.speaker} /> : <span aria-hidden="true" />)}
      {editing && editor ? (
        <LineEditor
          text={text}
          draft={editor.draft}
          start={s.start}
          dir={textDir(text)}
          saving={editor.saving}
          paused={!editable && !!paused}
          error={editor.error}
          onDraft={editor.setDraft}
          onSave={editor.save}
          onCancel={editor.cancel}
        />
      ) : (
        <p dir={textDir(text)}>
          {diff ? <MarkedWords tokens={diff} /> : text.trim()}
          {s.filtered && <span className="htag">{hiddenTag(s.filter_reason)}</span>}
        </p>
      )}
      {editable && !editing && editor && editor.idx == null && (
        <Pencil label="Edit this line" register={(el) => editor.registerPencil(s.idx, el)} onClick={() => editor.open(s.idx, text)} />
      )}
      {saved && editor && <SavedBar start={s.start} error={saved.error} onUndo={() => editor.undo(s.idx)} />}
    </li>
  );
}

function MarkFlagRow({ m, onMark, mref }: { m: FlagMark; onMark?: (t: number) => void; mref?: MeasureRef }) {
  return (
    <li ref={mref} className="smark">
      <button type="button" className="smt" onClick={() => onMark?.(m.t)} aria-label={`Marked moment ${fmtChip(m.t)}${m.note ? `: ${m.note}` : ""}`}>⚑ {fmtChip(m.t)}</button>
      <span className={m.note ? "smn" : "smn none"} dir="auto">{m.note || "no note"}</span>
    </li>
  );
}

type Row = { k: "s"; s: Segment; i: number } | { k: "m"; m: FlagMark; n: number };
/** Segments with mark rows placed at their time (a mark sits after the segment it falls in). */
function withMarks(segments: Segment[], marks: FlagMark[] | undefined): Row[] {
  const rows: Row[] = segments.map((s, i) => ({ k: "s", s, i }));
  if (!marks?.length) return rows;
  const sorted = [...marks].map((m, n) => ({ m, n })).sort((a, b) => a.m.t - b.m.t);
  const out: Row[] = [];
  let mi = 0;
  for (let r = 0; r < rows.length; r++) {
    const seg = (rows[r] as { s: Segment }).s;
    const next = segments[r + 1]?.start ?? Infinity;
    out.push(rows[r]);
    while (mi < sorted.length && sorted[mi].m.t < next && (sorted[mi].m.t >= seg.start || r === 0)) out.push({ k: "m", ...sorted[mi++] });
  }
  while (mi < sorted.length) out.push({ k: "m", ...sorted[mi++] });
  return out;
}

export function SegmentList({ segments, active, onSeek, language, partial, canSeek, follow, live, marks, onMark, notice, jump, diff, editable, editPaused, editor }: ViewProps) {
  const list = useRef<HTMLOListElement>(null);
  useStickToBottom(list, live, segments.length);
  // Language not known yet (auto, still detecting): follow the text itself.
  const rtl = language === "ar" || (!language && !!segments[0] && textDir(segments[0].text) === "rtl");
  const attrs = { dir: rtl ? "rtl" : "ltr", lang: language ?? undefined, "aria-label": "Transcript segments" };
  const rows = useMemo(() => withMarks(segments, marks), [segments, marks]);
  const activeRow = active < 0 ? -1 : rows.findIndex((r) => r.k === "s" && r.i === active);
  const jumpRow = jump != null && jump >= 0 ? rows.findIndex((r) => r.k === "s" && r.i === jump) : -1;
  const partialRow = (mref?: MeasureRef) =>
    partial != null ? (
      <li ref={mref} className="partial" aria-label="Transcribing" key="partial">
        <button type="button" className="ts" dir="ltr" disabled tabIndex={-1}>{fmtChip(partial)}</button>
        <p dir={rtl ? "rtl" : "ltr"}>…</p>
      </li>
    ) : null;

  // Change 35d: bring the opened segment to the middle, focus it (a screen reader reads it next) and let
  // the CSS flash it. Long transcripts render windowed, so retry for a few frames until the row exists.
  useEffect(() => {
    if (jumpRow < 0) return;
    const ol = list.current;
    if (!ol) return;
    let tries = 0;
    let raf = 0;
    const tick = () => {
      const li = ol.querySelector<HTMLElement>('li[data-jump="1"]');
      if (li) {
        li.scrollIntoView?.({ block: "center" });
        li.focus({ preventScroll: true });
        return;
      }
      if (++tries > 8 || typeof requestAnimationFrame !== "function") return;
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => {
      if (raf) cancelAnimationFrame(raf);
    };
  }, [jumpRow, rows.length]);

  // Change 39: opening a line (a Full-text sentence, or a pencil further down) brings it to the middle,
  // retrying while a windowed row mounts — the same dance as the search jump above. If the row still
  // cannot be mounted (the list changed under us), the editor closes instead of sitting on an invisible line.
  const editIdx = editor?.idx != null && (editable || editPaused) ? editor.idx : null;
  const editRow = editIdx != null ? rows.findIndex((r) => r.k === "s" && r.s.idx === editIdx) : -1;
  const cancelEdit = editor?.cancel;
  useEffect(() => {
    if (editIdx == null || !cancelEdit) return;
    const ol = list.current;
    if (!ol) return;
    let tries = 0;
    let raf = 0;
    const tick = () => {
      const li = ol.querySelector<HTMLElement>(`li[data-idx="${editIdx}"]`);
      if (li) {
        li.scrollIntoView?.({ block: "center" });
        return;
      }
      if (++tries > 8 || typeof requestAnimationFrame !== "function") {
        cancelEdit();
        return;
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => {
      if (raf) cancelAnimationFrame(raf);
    };
  }, [editIdx, cancelEdit, rows.length]);

  // Small transcripts: plain list, the card fits its content.
  useEffect(() => {
    if (!follow || activeRow < 0 || rows.length > WINDOW_THRESHOLD) return;
    const ol = list.current, li = ol?.children[activeRow] as HTMLElement | undefined;
    if (!ol || !li || ol.scrollHeight <= ol.clientHeight) return;
    const top = li.offsetTop - ol.offsetTop;
    if (top < ol.scrollTop || top + li.offsetHeight > ol.scrollTop + ol.clientHeight) ol.scrollTop = top - ol.clientHeight / 3;
  }, [activeRow, follow, rows.length]);

  const two = segments.some((x) => x.speaker);
  const renderRow = (r: Row, mref?: MeasureRef) =>
    r.k === "s" ? (
      <SegRow
        key={r.s.idx}
        mref={mref}
        s={r.s}
        on={r.i === active}
        canSeek={canSeek}
        onSeek={onSeek}
        two={two}
        jump={r.i === jump}
        diff={diff?.tokens.get(r.s.idx)}
        changed={diff?.lines.has(r.s.idx)}
        editable={editable}
        paused={editPaused}
        editor={editor}
      />
    ) : (
      <MarkFlagRow key={`m${r.n}`} m={r.m} onMark={onMark} mref={mref} />
    );
  const itemKey = useCallback((i: number) => (i < rows.length ? (rows[i].k === "s" ? (rows[i] as { s: Segment }).s.idx : `m${(rows[i] as { n: number }).n}`) : "partial"), [rows]);
  if (rows.length <= WINDOW_THRESHOLD)
    return (
      <ol className={`segs${live ? " live" : ""}`} ref={list} {...attrs}>
        {notice && <li className="nomic">{notice}</li>}
        {rows.map((r) => renderRow(r))}
        {partialRow()}
      </ol>
    );
  const count = rows.length + (partial != null ? 1 : 0);
  return (
    <>
    {notice && <div className="nomicw"><div className="nomic">{notice}</div></div>}
    <Windowed
      as="ol"
      className={`segs${live ? " live" : ""}`}
      count={count}
      estimate={44}
      itemKey={itemKey}
      follow={live ? count - 1 : follow ? activeRow : jumpRow >= 0 ? jumpRow : null}
      reveal={editRow >= 0 ? editRow : null}
      attrs={attrs}
      spacer={(h, key) => <li key={key} className="vsp" aria-hidden="true" style={{ height: h }} />}
      renderItem={(i, mref) => (i < rows.length ? renderRow(rows[i], mref) : partialRow(mref))}
    />
    </>
  );
}

// ---------------------------------------------------------------- Full text view
const PARA_GAP = 2; // seconds of silence that start a new paragraph
const PARA_MAX = 60; // segments per paragraph cap (keeps windowed items bounded)

export function paragraphs(segments: Segment[]): number[][] {
  const out: number[][] = [];
  let cur: number[] = [];
  segments.forEach((s, i) => {
    const prev = segments[i - 1];
    if (cur.length && (s.start - prev.end > PARA_GAP || cur.length >= PARA_MAX || (s.speaker ?? null) !== (prev.speaker ?? null))) {
      out.push(cur);
      cur = [];
    }
    cur.push(i);
  });
  if (cur.length) out.push(cur);
  return out;
}

function Para({ idx, segments, active, canSeek, onSeek, tail, mref, marks, onMark, diff, editable, onEditSentence }: { idx: number[]; segments: Segment[]; active: number; canSeek: boolean; onSeek?: (t: number) => void; tail?: boolean; mref?: MeasureRef; marks?: FlagMark[]; onMark?: (t: number) => void; diff?: SegmentDiff | null; editable?: boolean; onEditSentence?: (idx: number) => void }) {
  return (
    <p dir={textDir(idx.map((i) => segments[i].text).join(" "))} ref={mref}>
      {/* each paragraph starts at a speaker change (or a pause), so the label leads it */}
      {segments[idx[0]]?.speaker && (idx[0] === 0 || segments[idx[0] - 1].speaker !== segments[idx[0]].speaker) && <SpeakerChip who={segments[idx[0]].speaker!} />}
      {idx.map((i) => {
        const s = segments[i];
        const d = diff?.tokens.get(s.idx);
        return (
          <span
            key={s.idx}
            className={`fs${i === active ? " on" : ""}${canSeek ? " seek" : ""}${s.filtered ? " hid" : ""}${diff?.lines.has(s.idx) ? " cchg" : ""}`}
            title={canSeek ? `Play from ${fmtChip(s.start)}` : fmtChip(s.start)}
            onClick={canSeek ? () => onSeek?.(s.start) : undefined}
          >
            {d ? <MarkedWords tokens={d} /> : s.text.trim()}{s.filtered && <span className="htag">{hiddenTag(s.filter_reason)}</span>}
            {/* Change 39 (answer A): the pencil hands the line to Timestamps — one editor, one set of states. */}
            {editable && onEditSentence && <Pencil label="Edit this sentence" className="fsed" onClick={() => onEditSentence(s.idx)} />}{" "}
            {marks
              ?.filter((m) => m.t >= (i === 0 ? -Infinity : s.start) && m.t < (segments[i + 1]?.start ?? Infinity))
              .map((m) => (
                <button key={`m${m.t}`} type="button" className="fmark" onClick={(e) => { e.stopPropagation(); onMark?.(m.t); }} title={m.note || "marked moment"}>
                  ⚑ {fmtChip(m.t)}
                </button>
              ))}
          </span>
        );
      })}
      {tail && <span className="fs partial">…</span>}
    </p>
  );
}

export function FullText({ segments, active, onSeek, language, partial, canSeek, follow, live, marks, onMark, notice, diff, editable, editor, onEditSentence }: ViewProps) {
  const paras = useMemo(() => paragraphs(segments), [segments]);
  const activePara = useMemo(() => (active < 0 ? -1 : paras.findIndex((p) => p[0] <= active && active <= p[p.length - 1])), [paras, active]);
  const box = useRef<HTMLDivElement>(null);
  const attrs = { lang: language ?? undefined, dir: "auto", "aria-label": "Full transcript" };
  const tail = partial != null;
  // Change 39: one editor at a time. While a draft is open, a second sentence must not replace it.
  const sentenceEditable = !!editable && editor?.idx == null;
  useStickToBottom(box, live, segments.length);

  useEffect(() => {
    if (!follow || active < 0 || segments.length > WINDOW_THRESHOLD) return;
    const el = box.current, sp = el?.querySelector<HTMLElement>(".fs.on");
    if (!el || !sp || el.scrollHeight <= el.clientHeight) return;
    const top = sp.offsetTop - el.offsetTop;
    if (top < el.scrollTop || top + sp.offsetHeight > el.scrollTop + el.clientHeight) el.scrollTop = top - el.clientHeight / 3;
  }, [active, follow, segments.length]);

  const itemKey = useCallback((i: number) => `p${paras[i]?.[0] ?? i}`, [paras]);
  if (segments.length <= WINDOW_THRESHOLD)
    return (
      <div className={`ftext${live ? " live" : ""}`} ref={box} {...attrs}>
        {notice && <p className="nomicp">{notice}</p>}
        {paras.map((p, i) => <Para key={p[0]} idx={p} segments={segments} active={active} canSeek={canSeek} onSeek={onSeek} tail={tail && i === paras.length - 1} marks={marks} onMark={onMark} diff={diff} editable={sentenceEditable} onEditSentence={onEditSentence} />)}
        {tail && !paras.length && <p className="fs partial">…</p>}
      </div>
    );
  return (
    <>
    {notice && <div className="nomicw"><div className="ftext"><p className="nomicp">{notice}</p></div></div>}
    <Windowed
      as="div"
      className={`ftext${live ? " live" : ""}`}
      count={paras.length}
      estimate={180}
      itemKey={itemKey}
      follow={live ? paras.length - 1 : follow ? activePara : null}
      attrs={attrs}
      spacer={(h, key) => <div key={key} aria-hidden="true" style={{ height: h }} />}
      renderItem={(i, mref) => <Para key={paras[i][0]} mref={mref} idx={paras[i]} segments={segments} active={active} canSeek={canSeek} onSeek={onSeek} tail={tail && i === paras.length - 1} marks={marks} onMark={onMark} diff={diff} editable={sentenceEditable} onEditSentence={onEditSentence} />}
    />
    </>
  );
}

export function TranscriptBody(props: ViewProps & { view: TranscriptView }) {
  return props.view === "full" ? <FullText {...props} /> : <SegmentList {...props} />;
}
