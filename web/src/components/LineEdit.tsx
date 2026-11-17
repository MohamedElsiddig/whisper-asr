/**
 * P3.8 · S6 (change 39, approved): **edit a line**.
 *
 * One editor at a time. The row's pencil opens a field in the same grid area, `Enter` saves and `Esc`
 * cancels; saving is a round trip (no optimistic text) and leaves `✓ Line saved` + a one-step `Undo`
 * inside the row for 8 s. Undo re-saves the previous text — the server compares against the ASR text, so
 * reverting also withdraws the vocabulary suggestion the edit produced.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "../api/client";
import { EMPTY_LINE, lineSaveError, normaliseSegmentEdit } from "../lib/edits";
import { fmtChip } from "../lib/format";

/** How long `✓ Line saved` + Undo stays under a line. */
export const SAVED_MS = 8000;

export interface SavedLine {
  /** The text before the save; Undo PATCHes it back. */
  previous: string;
  /** A failed Undo keeps the bar and says so. */
  error: string | null;
  /** When the save happened (the 8 s window). */
  at: number;
}

export interface LineEditApi {
  /** The line being edited, or null. */
  idx: number | null;
  draft: string;
  saving: boolean;
  error: string | null;
  /** Per line: the saved confirmation (8 s) with the text Undo restores. */
  saved: Record<number, SavedLine>;
  /** Saved text per line, applied on top of the server's segments until the detail reloads. */
  edits: Record<number, string>;
  open: (idx: number, text: string) => void;
  cancel: () => void;
  setDraft: (v: string) => void;
  save: () => void;
  undo: (idx: number) => void;
  reset: () => void;
  /** Drop the saved-text overlay (the segments were reloaded: the server's text is the truth). */
  clearEdits: () => void;
  /** Focus bookkeeping: cancel/save return focus to the row's pencil. */
  registerPencil: (idx: number, el: HTMLButtonElement | null) => void;
}

/**
 * The editor's state and round trips. The parent passes `onSaved` to refresh the job detail (the backend
 * marks the cleaned copy stale in the same transaction), and `reset` runs on every job change.
 */
export function useLineEditor({ jobId, onSaved }: { jobId: string; onSaved?: () => void }): LineEditApi {
  const [idx, setIdx] = useState<number | null>(null);
  const [draft, setDraftState] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Record<number, SavedLine>>({});
  const [edits, setEdits] = useState<Record<number, string>>({});

  // Refs keep the callbacks stable while typing (save reads the current draft, not a stale closure).
  const idxRef = useRef<number | null>(null);
  const draftRef = useRef("");
  const savingRef = useRef(false);
  const savedRef = useRef<Record<number, SavedLine>>({});
  const onSavedRef = useRef(onSaved);
  const pencils = useRef(new Map<number, HTMLButtonElement>());
  useEffect(() => {
    savedRef.current = saved;
  }, [saved]);
  useEffect(() => {
    onSavedRef.current = onSaved;
  }, [onSaved]);

  const registerPencil = useCallback((i: number, el: HTMLButtonElement | null) => {
    if (el) pencils.current.set(i, el);
    else pencils.current.delete(i);
  }, []);

  /** After a save: the next line's pencil (or this row's when it is the last one). */
  const focusPencil = useCallback((i: number) => {
    const next = [...pencils.current.entries()].filter(([k]) => k > i).sort((a, b) => a[0] - b[0])[0]?.[1] ?? pencils.current.get(i);
    if (next) window.setTimeout(() => next.focus(), 0);
  }, []);

  // Prune the saved bars once their own 8 s is up.
  useEffect(() => {
    const at = Object.values(saved).map((s) => s.at);
    if (!at.length) return;
    const wait = Math.max(0, Math.min(...at) + SAVED_MS - Date.now()) + 1;
    const id = window.setTimeout(() => {
      setSaved((prev) => {
        const keep = Object.fromEntries(Object.entries(prev).filter(([, v]) => v.at + SAVED_MS > Date.now()));
        return Object.keys(keep).length === Object.keys(prev).length ? prev : keep;
      });
    }, wait);
    return () => window.clearTimeout(id);
  }, [saved]);

  const setDraft = useCallback((v: string) => {
    draftRef.current = v;
    setDraftState(v);
    setError((e) => (e === EMPTY_LINE ? null : e));
  }, []);

  const open = useCallback((i: number, text: string) => {
    idxRef.current = i;
    draftRef.current = text;
    setIdx(i);
    setDraftState(text);
    setError(null);
  }, []);

  const cancel = useCallback(() => {
    const i = idxRef.current;
    idxRef.current = null;
    draftRef.current = "";
    setIdx(null);
    setDraftState("");
    setError(null);
    if (i != null) focusPencil(i);
  }, [focusPencil]);

  const save = useCallback(async () => {
    const i = idxRef.current;
    if (i == null || savingRef.current) return;
    const text = draftRef.current.trim();
    // One line is one sentence block: an empty field never reaches the API.
    if (!text) {
      setError(EMPTY_LINE);
      return;
    }
    savingRef.current = true;
    setSaving(true);
    setError(null);
    try {
      const res = normaliseSegmentEdit(await api.editSegment(jobId, i, text), i, text);
      setEdits((prev) => ({ ...prev, [i]: res.text }));
      // A save that changed nothing (the same text, or whitespace only) gets no "✓ Line saved" + Undo.
      if (res.previous !== res.text) setSaved((prev) => ({ ...prev, [i]: { previous: res.previous, error: null, at: Date.now() } }));
      idxRef.current = null;
      draftRef.current = "";
      setIdx(null);
      setDraftState("");
      onSavedRef.current?.();
      focusPencil(i);
    } catch (e) {
      // The draft stays so the owner can retry (or copy it); a 4xx says why (see lineSaveError).
      setError(lineSaveError(e));
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }, [focusPencil, jobId]);

  const undo = useCallback(
    async (i: number) => {
      const entry = savedRef.current[i];
      if (!entry) return;
      try {
        const res = normaliseSegmentEdit(await api.editSegment(jobId, i, entry.previous), i, entry.previous);
        setEdits((prev) => ({ ...prev, [i]: res.text }));
        setSaved((prev) => {
          const next = { ...prev };
          delete next[i];
          return next;
        });
        onSavedRef.current?.();
      } catch (e) {
        setSaved((prev) => (prev[i] ? { ...prev, [i]: { ...prev[i], error: lineSaveError(e) } } : prev));
      }
    },
    [jobId],
  );

  const clearEdits = useCallback(() => setEdits((prev) => (Object.keys(prev).length ? {} : prev)), []);

  const reset = useCallback(() => {
    idxRef.current = null;
    draftRef.current = "";
    savingRef.current = false;
    setIdx(null);
    setDraftState("");
    setSaving(false);
    setError(null);
    setSaved({});
    setEdits({});
    pencils.current.clear();
  }, []);

  return { idx, draft, saving, error, saved, edits, open, cancel, setDraft, save, undo, reset, clearEdits, registerPencil };
}

const PencilIcon = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 20h4L19 9a2.83 2.83 0 0 0-4-4L4 16v4z" />
    <path d="M13.5 6.5 17.5 10.5" />
  </svg>
);

/** The row's pencil: always in the DOM (Tab reaches it), revealed by CSS on hover / focus / phone. */
export function Pencil({ label, onClick, register, className }: { label: string; onClick: () => void; register?: (el: HTMLButtonElement | null) => void; className?: string }) {
  return (
    <button
      type="button"
      className={`ed${className ? ` ${className}` : ""}`}
      aria-label={label}
      title={label}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
      ref={(el) => {
        register?.(el);
      }}
    >
      <PencilIcon />
    </button>
  );
}

/**
 * The field: same font and line-height as the line, auto-growing to 32 % of the window height and then
 * scrolling. The footer stays LTR, so `Save` is always the last button even in an Arabic line.
 */
export function LineEditor({
  text,
  draft,
  start,
  dir,
  saving,
  paused,
  error,
  onDraft,
  onSave,
  onCancel,
}: {
  /** The stored line (the field starts on the draft, which is this text). */
  text: string;
  draft: string;
  start: number;
  dir: "rtl" | "auto";
  saving: boolean;
  /** Change 39: a Live session started while this draft was open — keep it, but do not save it now. */
  paused?: boolean;
  error: string | null;
  onDraft: (v: string) => void;
  onSave: () => void;
  onCancel: () => void;
}): ReactNode {
  const ref = useRef<HTMLTextAreaElement>(null);
  const locked = saving || !!paused;

  // Grow to the text, cap at 32 % of the window, then scroll inside.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    const cap = Math.round(window.innerHeight * 0.32);
    el.style.height = `${Math.min(el.scrollHeight, cap)}px`;
  }, [draft, saving]);

  // Open: focus the field with the caret at the end.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus();
    const n = el.value.length;
    el.setSelectionRange(n, n);
  }, []);

  return (
    <span className="edw">
      <textarea
        ref={ref}
        className="edf"
        dir={dir}
        rows={1}
        spellCheck={false}
        aria-label={`Edit line at ${fmtChip(start)}`}
        aria-busy={saving}
        disabled={locked}
        title={text}
        value={draft}
        onChange={(e) => onDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            // A line is one sentence block: Shift+Enter does nothing either.
            e.preventDefault();
            if (!e.shiftKey && !paused) onSave();
          } else if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            onCancel();
          }
        }}
      />
      <span className="edfoot">
        <span className="edhint">{paused ? "Editing is paused while Live records — the draft is kept." : "Enter to save · Esc to cancel"}</span>
        <span className="edsp" />
        <button type="button" className="btn sm" disabled={saving} onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="btn sm primary" disabled={locked || !draft.trim()} onClick={onSave}>
          {saving ? "Saving…" : "Save"}
        </button>
      </span>
      {error && (
        <span className="ederr" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}

/** `✓ Line saved` + Undo, inside the row, for 8 s. The label names the line, so two bars never collide. */
export function SavedBar({ start, error, onUndo }: { start: number; error: string | null; onUndo: () => void }) {
  return (
    <span className="edok" role="status">
      <span className="ok" dir="ltr">✓ Line saved</span>
      <button type="button" className="lnk" aria-label={`Undo the edit at ${fmtChip(start)}`} onClick={onUndo}>
        Undo
      </button>
      {error && (
        <span className="ederr" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}
