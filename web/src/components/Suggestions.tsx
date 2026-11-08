/**
 * P3.8 · S6 (change 40, approved): **Suggested from your edits**.
 *
 * Inside the Vocabulary card, under the list. Whisper's mistakes that the owner fixed by hand show up
 * here as candidates; nothing is ever added automatically (a candidate is `status=pending` until Add),
 * and A/B compare runs never produce one (the backend ignores them). Newest first, cap 20.
 */
import { useChange } from "../api/changes";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { jobEventListeners } from "../api/store";
import type { VocabCandidate, VocabularyTerm } from "../api/types";
import { fmtChip } from "../lib/format";
import { hrefFor } from "../lib/router";
import {
  CANDIDATE_CAP,
  candidateEdits,
  normaliseAcceptAll,
  normaliseAcceptedTerm,
  normaliseCandidates,
} from "../lib/vocabulary";

export interface AddedSuggestions {
  /** The card footer's confirmation: `Added “SABIC”` / `Added 3 terms`. */
  label: string;
  /** The created terms, when the backend sends them; empty = the card reloads to pick them up. */
  terms: VocabularyTerm[];
}

const ARABIC = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/;
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** "Nawaf" vs "nawaf": the vocabulary's own case-insensitive uniqueness (the backend casefolds). */
const sameTerm = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

export function Suggestions({ terms, onAdded, onError }: {
  /** The saved vocabulary, for the duplicate state (a term already in the list needs no request). */
  terms: VocabularyTerm[];
  onAdded: (e: AddedSuggestions) => void;
  /** A failure the panel has no row for (e.g. Add all); shown in the card's own message bar. */
  onError: (text: string) => void;
}) {
  const [items, setItems] = useState<VocabCandidate[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<Set<string>>(new Set());
  const [dupes, setDupes] = useState<Set<string>>(new Set());
  const [dismissed, setDismissed] = useState(0);
  const [dismissedRows, setDismissedRows] = useState<VocabCandidate[]>([]);
  const [reload, setReload] = useState(0);
  const reloadTimer = useRef<number | null>(null);
  const busyRef = useRef<string | null>(null);
  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  // The panel is not drawn while loading, and a backend without the endpoint simply has no panel (the
  // card's own Loading/error states cover the vocabulary itself).
  useEffect(() => {
    let alive = true;
    api
      .vocabCandidates()
      .then((raw) => {
        // A row being added/dismissed right now: the local state is ahead of this snapshot.
        if (alive && busyRef.current == null) setItems(normaliseCandidates(raw));
      })
      .catch(() => {
        if (alive) setItems(null);
      });
    return () => {
      alive = false;
    };
  }, [reload]);

  /**
   * A suggestion is produced by a saved line edit, which lands as a `job` + `segments` event — in this tab
   * or another one. Re-read on those events (coalesced: a running job ticks every second) and whenever the
   * tab becomes visible again, so a suggestion learned later actually appears.
   */
  const bump = useCallback(() => {
    if (reloadTimer.current != null) return;
    reloadTimer.current = window.setTimeout(() => {
      reloadTimer.current = null;
      setReload((n) => n + 1);
    }, 1500);
  }, []);
  useEffect(() => {
    const onEvent = () => bump();
    const onVisible = () => {
      if (document.visibilityState !== "hidden") bump();
    };
    jobEventListeners.add(onEvent);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      jobEventListeners.delete(onEvent);
      document.removeEventListener("visibilitychange", onVisible);
      if (reloadTimer.current != null) window.clearTimeout(reloadTimer.current);
    };
  }, [bump]);

  // #69: a suggestion added, dismissed or learned elsewhere (`vocab_candidates` is part of the vocabulary topic).
  useChange("vocabulary", () => setReload((n) => n + 1));

  // Newest first, cap 20: the 21st drops the oldest (the backend keeps the same 20).
  const list = useMemo(() => {
    if (!items) return [];
    return [...items]
      .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))
      .slice(0, CANDIDATE_CAP);
  }, [items]);

  const isDup = (c: VocabCandidate) => dupes.has(c.id) || terms.some((t) => sameTerm(t.term, c.term));
  const n = list.length;
  const caughtUp = n === 0 && dismissed > 0;

  async function accept(c: VocabCandidate) {
    if (busy) return;
    setBusy(c.id);
    setFailed((prev) => {
      if (!prev.has(c.id)) return prev;
      const next = new Set(prev);
      next.delete(c.id);
      return next;
    });
    try {
      const term = normaliseAcceptedTerm(await api.acceptCandidate(c.id));
      setItems((prev) => (prev ? prev.filter((x) => x.id !== c.id) : prev));
      onAdded({ label: `Added “${term?.term ?? c.term}”`, terms: term ? [term] : [] });
    } catch (e) {
      // The vocabulary is case-insensitively unique: an existing term is a state, not an error.
      if (e instanceof ApiError && e.status === 409) setDupes((prev) => new Set(prev).add(c.id));
      else setFailed((prev) => new Set(prev).add(c.id));
    } finally {
      setBusy(null);
      bump();
    }
  }

  async function acceptAll() {
    const ids = list.map((c) => c.id);
    if (!ids.length || busy) return;
    setBusy("all");
    try {
      const res = normaliseAcceptAll(await api.acceptAllCandidates(ids));
      const skipped = new Set(res.skipped.map((s) => s.id));
      setItems((prev) => (prev ? prev.filter((x) => !ids.includes(x.id) || skipped.has(x.id)) : prev));
      const dupIds = res.skipped.filter((s) => /duplicat/i.test(s.why)).map((s) => s.id);
      if (dupIds.length) setDupes((prev) => new Set([...prev, ...dupIds]));
      if (res.added > 0) onAdded({ label: res.added === 1 ? "Added 1 term" : `Added ${res.added} terms`, terms: res.terms });
    } catch (e) {
      onError(`Couldn't save that change. ${errText(e)}`);
    } finally {
      setBusy(null);
      bump();
    }
  }

  async function dismiss(c: VocabCandidate) {
    if (busy) return;
    setBusy(c.id);
    setItems((prev) => (prev ? prev.filter((x) => x.id !== c.id) : prev));
    setDismissed((count) => count + 1);
    setDismissedRows((rows) => [...rows, c]);
    try {
      await api.dismissCandidate(c.id);
    } catch (e) {
      // Put the row back where it was: a failed dismiss must not hide a pending suggestion.
      setItems((prev) => (prev ? [c, ...prev] : prev));
      setDismissed((count) => Math.max(0, count - 1));
      setDismissedRows((rows) => rows.filter((x) => x.id !== c.id));
      onError(`Couldn't save that change. ${errText(e)}`);
    } finally {
      setBusy(null);
      bump();
    }
  }

  /**
   * Undo of "All caught up": restores the rows on screen only. The backend has no restore call for a
   * dismissed candidate (it keeps the row so an identical edit does not resurface immediately), so a
   * reload hides them again — this keeps the 8 s promise without inventing a request.
   */
  function undoDismissed() {
    setItems((prev) => [...dismissedRows, ...(prev ?? [])]);
    setDismissed(0);
    setDismissedRows([]);
  }

  if (items === null) return null;

  return (
    <section className="sug" aria-labelledby="h-sug">
      <div className="sug-h">
        <h3 id="h-sug">
          Suggested from your edits {n > 0 && <span className="sug-n">{n}</span>}
        </h3>
        <span className="sug-x">Only from your own edits — nothing is added until you press Add. A/B compare runs are ignored.</span>
        {n > 0 && (
          <button type="button" className="btn sm sug-all" disabled={busy != null} onClick={() => void acceptAll()}>
            {n > 1 ? `Add all ${n}` : "Add all"}
          </button>
        )}
      </div>
      {n === 0 ? (
        <div className="sug-empty">
          {caughtUp ? (
            <>
              <b>All caught up.</b> You dismissed {dismissed} suggestion{dismissed === 1 ? "" : "s"}.
              <button type="button" className="lnk" onClick={undoDismissed}>
                Undo
              </button>
            </>
          ) : (
            <>
              <b>Nothing yet.</b> Correct a line in a transcript and the fix shows up here.
            </>
          )}
        </div>
      ) : (
        <>
          <ul className="sug-list" aria-label="Suggested terms">
            {list.map((c) => {
              const dup = isDup(c);
              const failedRow = failed.has(c.id);
              const link = !!(c.job_id && c.t != null);
              return (
                <li className="sug-row" key={c.id}>
                  <div className="sug-t2">
                    <b dir="auto" lang={ARABIC.test(c.term) ? "ar" : undefined}>{c.term}</b>
                    {c.from && (
                      <span className="sug-f">
                        from <bdi>“{c.from}”</bdi>
                      </span>
                    )}
                  </div>
                  <div className="sug-a">
                    {!dup && (
                      <button
                        type="button"
                        className="btn sm"
                        disabled={busy != null}
                        aria-label={failedRow ? `Retry adding “${c.term}”` : `Add “${c.term}”`}
                        onClick={() => void accept(c)}
                      >
                        {failedRow ? "Retry" : "Add"}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn sm"
                      disabled={busy != null}
                      aria-label={`Dismiss “${c.term}”`}
                      onClick={() => void dismiss(c)}
                    >
                      Dismiss
                    </button>
                  </div>
                  {dup ? (
                    <div className="sug-c">Already in your vocabulary</div>
                  ) : (
                    <div className="sug-c">
                      {c.context && (
                        <>
                          <bdi>“{c.context}”</bdi> ·{" "}
                        </>
                      )}
                      {link ? (
                        <a href={hrefFor.job(c.job_id!, c.t!)}>
                          {c.filename || "Open recording"} · {fmtChip(c.t!)}
                        </a>
                      ) : (
                        c.filename && <span>{c.filename}</span>
                      )}
                      {(c.context || link || c.filename) && " · "}
                      {candidateEdits(c.edits)}
                    </div>
                  )}
                  {failedRow && (
                    <div className="sug-err" role="alert">
                      Couldn't add “{c.term}”. Try again.
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {n >= CANDIDATE_CAP && <div className="sug-cap">Only the newest {CANDIDATE_CAP} are kept — older suggestions are dropped.</div>}
        </>
      )}
    </section>
  );
}
