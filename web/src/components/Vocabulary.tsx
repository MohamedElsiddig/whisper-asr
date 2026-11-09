import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { DEFER, useChange } from "../api/changes";
import { api, urls } from "../api/client";
import type { VocabularyTerm } from "../api/types";
import { Icon } from "./Icons";
import { SkeletonRows, SysError } from "./SysStates";
import { useTileReport } from "./SystemLayout";
import { Suggestions, type AddedSuggestions } from "./Suggestions";
import { isOffered, PARAKEET, useWorkerModels } from "../lib/models";
import {
  VOCAB_BUDGET,
  normalizeVocabulary,
  planImport,
  promptBudget,
  skippedCount,
  skippedReasons,
} from "../lib/vocabulary";

/**
 * Design change 33 (approved): the owner's Vocabulary (P3.8 · S1), change 51: the whole of the System
 * page's **Dictionary** tab (it used to be the first card inside Wording). Terms are sent as the Whisper
 * prompt with every final transcript and the next Live session; `/v1` clients keep their own prompt.
 * The meter counts the **term block only** — the owner's own prompt is never part of the budget.
 *
 * All card state is local: filter, import panel, export menu, the undo stack, busy/error.
 */

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** How long a removed term can be restored, each on its own bar. */
const UNDO_MS = 8000;

/** One removed term awaiting Undo; `at` drives its own expiry, `index` its place in the prompt order. */
interface UndoEntry {
  term: VocabularyTerm;
  index: number;
  at: number;
}

const Trash = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13M10 11v6M14 11v6" />
  </svg>
);
const Chevron = () => (
  <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.4} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="m6 9 6 6 6-6" />
  </svg>
);
const Bookmark = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M6 4h12v17l-6-4.5L6 21z" />
  </svg>
);

const hintOf = (t: VocabularyTerm) => (t.kind && t.lang ? `${t.kind} · ${t.lang}` : t.kind || t.lang || "");

/** The backend's list order (`ORDER BY enabled DESC, …`): enabled terms first, stable for the rest. */
const enabledFirst = (list: VocabularyTerm[]) => [...list].sort((a, b) => Number(b.enabled) - Number(a.enabled));

/** "1 duplicate skipped", "2 lines rejected" — the preview and the result share these words. */
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function TermRow({ t, notSent, onToggle, onDelete }: {
  t: VocabularyTerm;
  notSent: boolean;
  onToggle: (t: VocabularyTerm) => void;
  onDelete: (t: VocabularyTerm) => void;
}) {
  const hint = hintOf(t);
  return (
    <li className={`voc-row${t.enabled ? "" : " off"}`}>
      <span className="t">
        <b dir="auto" lang={t.lang === "ar" ? "ar" : undefined}>{t.term}</b>
        {hint && <span className="k">{hint}</span>}
      </span>
      {notSent && <span className="ns">not sent</span>}
      <label className="sw2">
        <input
          type="checkbox"
          checked={t.enabled}
          aria-label={`Send “${t.term}” in the prompt`}
          onChange={() => onToggle(t)}
        />
        <i aria-hidden="true" />
      </label>
      <button type="button" className="iconbtn" aria-label={`Delete “${t.term}”`} onClick={() => onDelete(t)}>
        <Trash />
      </button>
    </li>
  );
}

/** Change 51: the Dictionary tab's card — the later stage (change 38) lives on the job view. */
export function VocabularyCard({ onCount }: { onCount?: (n: number) => void }) {
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [terms, setTerms] = useState<VocabularyTerm[]>([]);
  const [budget, setBudget] = useState(VOCAB_BUDGET);
  /** The `vocabulary_on` setting: false = nothing is sent, the meter stays at 0. */
  const [on, setOn] = useState(true);
  const [chars, setChars] = useState(0);
  const [omitted, setOmitted] = useState<Set<string>>(new Set());
  const [reload, setReload] = useState(0);
  const [filter, setFilter] = useState("");
  const [cutOnly, setCutOnly] = useState(false);
  const [draft, setDraft] = useState("");
  const [importing, setImporting] = useState(false);
  const [paste, setPaste] = useState("");
  const [menu, setMenu] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  /** Removed terms still restorable, oldest first — one bar and one Undo each. */
  const [undo, setUndo] = useState<UndoEntry[]>([]);
  /** Change 40: the terms a suggestion just added ("Added “SABIC”" + Undo, 8 s). */
  const [added, setAdded] = useState<AddedSuggestions | null>(null);
  const menuRef = useRef<HTMLSpanElement>(null);

  const loadSeq = useRef(0);
  const busyNow = useRef(false);
  busyNow.current = busy;
  /** One read of the list. `quiet` (a #69 change event): no Loading state, the menu stays, a failure keeps the list. */
  const read = useCallback(async (quiet: boolean) => {
    const my = ++loadSeq.current;
    if (!quiet) {
      setStatus("loading");
      setMenu(false);
    }
    try {
      const raw = await api.vocabulary();
      // A newer read, or a write of this card in flight (its answer is ahead of this snapshot).
      if (my !== loadSeq.current || (quiet && busyNow.current)) return;
      const v = normalizeVocabulary(raw);
      setTerms(v.terms);
      setBudget(v.budget);
      setOn(v.on);
      setChars(v.chars_used);
      setOmitted(new Set(v.omitted));
      setStatus("ready");
    } catch {
      if (my === loadSeq.current && !quiet) setStatus("error");
    }
  }, []);
  useEffect(() => {
    void read(false);
    return () => {
      loadSeq.current++;
    };
  }, [reload, read]);
  // #69: a term added, edited or removed elsewhere (another tab, the API, MCP). The count chip on the Dictionary
  // tab follows too, so this card reads even while its panel is hidden (a hidden browser tab still waits).
  useChange("vocabulary", () => (busyNow.current ? DEFER : read(true)), { anyPanel: true, skipOwn: true });

  // #71-11: the Dictionary tile — a skeleton while the list loads, "Couldn't load" when it fails, else the term count.
  const n = terms.length;
  useTileReport(
    "dictionary",
    status === "loading"
      ? { loading: true }
      : status === "error"
        ? { tone: "bad", word: "Couldn't load" }
        : { tone: "off", word: `${n} term${n === 1 ? "" : "s"}`, value: "names and words Whisper gets wrong" },
  );

  // The System page's count chip: every saved term (enabled or not); 0 hides it.
  useEffect(() => {
    onCount?.(terms.length);
  }, [terms.length, onCount]);

  // Each undo bar lives 8 s from its own removal; the earliest one sets the next timeout.
  useEffect(() => {
    if (!undo.length) return;
    const wait = Math.max(0, undo[0].at + UNDO_MS - Date.now()) + 1;
    const id = window.setTimeout(() => {
      setUndo((list) => {
        const keep = list.filter((u) => u.at + UNDO_MS > Date.now());
        return keep.length === list.length ? list : keep;
      });
    }, wait);
    return () => window.clearTimeout(id);
  }, [undo]);

  // Change 40: the "Added …" bar has the same 8 s.
  useEffect(() => {
    if (!added) return;
    const id = window.setTimeout(() => setAdded(null), UNDO_MS);
    return () => window.clearTimeout(id);
  }, [added]);

  // Close the export menu on an outside click.
  useEffect(() => {
    if (!menu) return;
    const onDown = (e: MouseEvent) => {
      if (!menuRef.current?.contains(e.target as Node)) setMenu(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [menu]);

  /** Apply a new list and re-derive the meter with the same terms-only rule the backend uses. */
  function applyTerms(next: VocabularyTerm[], nextOn = on) {
    setTerms(next);
    const b = promptBudget(next, budget, nextOn);
    setChars(b.chars);
    setOmitted(b.omitted);
  }

  const ready = status === "ready";
  const pkOffered = isOffered(useWorkerModels(), PARAKEET);
  const q = filter.trim().toLowerCase();
  const matched = q ? terms.filter((t) => t.term.toLowerCase().includes(q)) : terms;
  const shown = cutOnly ? matched.filter((t) => omitted.has(String(t.id))) : matched;
  const cut = omitted.size;
  const over = cut > 0;
  const pct = budget > 0 ? Math.min(100, Math.round((chars / budget) * 100)) : 0;
  const plan = useMemo(() => planImport(paste, terms), [paste, terms]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const term = draft.trim();
    if (!term || busy || !ready) return;
    setBusy(true);
    setMsg(null);
    try {
      const row = await api.addVocabularyTerm({ term });
      applyTerms(enabledFirst([...terms, row]));
      setDraft("");
    } catch (err) {
      setMsg({ tone: "err", text: `Couldn't add the term. ${errText(err)}` });
    } finally {
      setBusy(false);
    }
  }

  async function toggle(t: VocabularyTerm) {
    const enabled = !t.enabled;
    const optimistic = enabledFirst(terms.map((x) => (x.id === t.id ? { ...x, enabled } : x)));
    applyTerms(optimistic);
    setMsg(null);
    try {
      const row = await api.updateVocabularyTerm(t.id, { enabled });
      if (row && row.id != null) applyTerms(optimistic.map((x) => (x.id === row.id ? { ...x, ...row } : x)));
    } catch (err) {
      applyTerms(terms);
      setMsg({ tone: "err", text: `Couldn't save that change. ${errText(err)}` });
    }
  }

  async function remove(t: VocabularyTerm) {
    const index = terms.findIndex((x) => x.id === t.id);
    const entry: UndoEntry = { term: t, index, at: Date.now() };
    applyTerms(terms.filter((x) => x.id !== t.id));
    setUndo((list) => [...list, entry]);
    setMsg(null);
    try {
      await api.updateVocabularyTerm(t.id, { deleted: true });
    } catch (err) {
      applyTerms(terms);
      setUndo((list) => list.filter((u) => u !== entry));
      setMsg({ tone: "err", text: `Couldn't delete “${t.term}”. ${errText(err)}` });
    }
  }

  async function undoDelete(entry: UndoEntry) {
    setUndo((list) => list.filter((u) => u !== entry));
    const { term, index } = entry;
    // Terms still removed above this one are absent from `terms`, so their slots shift it up.
    const shifted = undo.filter((u) => u !== entry && u.index < index).length;
    const next = [...terms];
    next.splice(Math.max(0, Math.min(index - shifted, next.length)), 0, term);
    applyTerms(next);
    try {
      // Soft delete: the same row comes back — id, note, weight and prompt order are kept.
      const row = await api.updateVocabularyTerm(term.id, { deleted: false });
      if (row && row.id != null) applyTerms(next.map((x) => (x.id === term.id ? { ...x, ...row } : x)));
    } catch {
      // A legacy backend whose `deleted: true` was a hard delete cannot restore by id: add it back.
      try {
        const row = await api.addVocabularyTerm({ term: term.term, kind: term.kind, lang: term.lang, enabled: term.enabled });
        applyTerms(next.map((x) => (x.id === term.id ? row : x)));
      } catch (err) {
        applyTerms(terms);
        setMsg({ tone: "err", text: `Couldn't restore “${term.term}”. ${errText(err)}` });
      }
    }
  }

  function openImport() {
    setImporting(true);
    setPaste("");
    setMenu(false);
    setMsg(null);
  }

  function cancelImport() {
    setImporting(false);
    setPaste("");
  }

  async function runImport() {
    if (!plan.rows.length || busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await api.importVocabulary(paste);
      if (res.terms) {
        const known = new Set(terms.map((t) => t.id));
        applyTerms(enabledFirst([...terms, ...res.terms.filter((t) => !known.has(t.id))]));
      } else {
        setReload((n) => n + 1);
      }
      setImporting(false);
      setPaste("");
      // Reasons when the server sends them (duplicates vs rejected lines), else a bare count.
      const reasons = skippedReasons(res);
      const dupes = reasons.filter((r) => r.why === "duplicate").length;
      const bad = reasons.length - dupes;
      const total = skippedCount(res);
      const rest = reasons.length ? "" : total ? ` · ${plural(total, "line")} skipped` : "";
      setMsg({
        tone: "ok",
        text: `${res.added} new` +
          (dupes ? ` · ${plural(dupes, "duplicate")} skipped` : "") +
          (bad ? ` · ${plural(bad, "line")} rejected` : "") +
          rest,
      });
    } catch (err) {
      setMsg({ tone: "err", text: `Couldn't import the terms. ${errText(err)}` });
    } finally {
      setBusy(false);
    }
  }

  /**
   * Change 40: a suggestion was added. The row joins the list (the backend's own term) unless it sent none
   * — then the card reloads instead of guessing ids, which deleting and toggling depend on.
   */
  function takeAdded(e: AddedSuggestions) {
    setMsg(null);
    setAdded(e);
    if (!e.terms.length) {
      setReload((n) => n + 1);
      return;
    }
    const known = new Set(terms.map((t) => String(t.id)));
    applyTerms(enabledFirst([...terms, ...e.terms.filter((t) => !known.has(String(t.id)))]));
  }

  /** Undo of an added suggestion: remove the term again (the soft delete keeps its row server-side). */
  async function undoAdded(e: AddedSuggestions) {
    setAdded(null);
    if (!e.terms.length) return;
    const ids = new Set(e.terms.map((t) => String(t.id)));
    applyTerms(terms.filter((t) => !ids.has(String(t.id))));
    await Promise.all(e.terms.map((t) => api.updateVocabularyTerm(t.id, { deleted: true }).catch(() => {})));
  }

  const filteredHeader = cutOnly ? (
    <span className="voc-fl">
      <span className="voc-fc">{cut} not sent</span>
      <button type="button" className="show" onClick={() => setCutOnly(false)}>Back to all</button>
    </span>
  ) : filter ? (
    <span className="voc-fl">
      <span className="voc-fc">{matched.length} of {terms.length}</span>
      <button type="button" className="show" onClick={() => setFilter("")}>Clear</button>
    </span>
  ) : null;

  return (
    <section className="card voc" aria-labelledby="h-voc">
      <div className="ch">
        <h2 id="h-voc">Dictionary</h2>
        <span className="note left">names and words Whisper gets wrong</span>
        <span className="end">
          {filteredHeader}
          <span className="field fld">
            <Icon name="search" size={13} />
            <input
              id="voc-filter"
              dir="auto"
              placeholder="Filter terms"
              aria-label="Filter terms"
              value={filter}
              disabled={!ready}
              onChange={(e) => setFilter(e.target.value)}
            />
          </span>
          <button type="button" className="btn sm" disabled={!ready} onClick={openImport}>Import</button>
          <span className="mwrap" ref={menuRef} onKeyDown={(e) => { if (e.key === "Escape") setMenu(false); }}>
            <button type="button" className="btn sm" aria-haspopup="menu" aria-expanded={menu} disabled={!ready} onClick={() => setMenu((v) => !v)}>
              Export <Chevron />
            </button>
            {menu && (
              <div className="menu" role="menu" aria-label="Export vocabulary">
                <a role="menuitem" href={urls.vocabularyExport("txt")} download="vocabulary.txt" onClick={() => setMenu(false)}>
                  Export as .txt<span className="sub">{terms.length} terms</span>
                </a>
                <a role="menuitem" href={urls.vocabularyExport("json")} download="vocabulary.json" onClick={() => setMenu(false)}>
                  Export as .json<span className="sub">all fields</span>
                </a>
              </div>
            )}
          </span>
        </span>
      </div>

      <form className="voc-add" onSubmit={add}>
        <span className="field">
          <input
            id="voc-new"
            dir="auto"
            placeholder="Add a name or word…"
            aria-label="New term"
            value={draft}
            disabled={!ready || busy}
            onChange={(e) => setDraft(e.target.value)}
          />
        </span>
        <button type="submit" className="btn sm primary" disabled={!ready || busy || !draft.trim()}>Add</button>
      </form>

      {/* #71-11: the one skeleton / error strip pattern. */}
      {status === "loading" && <SkeletonRows rows={3} label="Loading vocabulary…" />}

      {status === "error" && <SysError onRetry={() => setReload((n) => n + 1)}>Couldn't load the vocabulary.</SysError>}

      {ready && msg && (
        <div className="fbar" role={msg.tone === "err" ? "alert" : "status"}>
          <span className={`msg ${msg.tone}`}>{msg.text}</span>
        </div>
      )}

      {ready && importing && (
        <div className="voc-imp">
          <div className="voc-imph">
            <b>Import terms</b>
            <span className="sub">One per line — <code>term</code> or <code>term,kind,lang</code></span>
          </div>
          <textarea
            className="ptext recta"
            dir="ltr"
            aria-label="Terms to import"
            spellCheck={false}
            autoFocus
            value={paste}
            onChange={(e) => setPaste(e.target.value)}
          />
          {plan.invalid.length > 0 && (
            <ul className="voc-why" aria-label="Lines that will be skipped">
              {plan.invalid.slice(0, 5).map((r, i) => (
                <li key={`${r.term}-${i}`}><b dir="auto">{r.term}</b> — {r.why}</li>
              ))}
              {plan.invalid.length > 5 && <li>and {plan.invalid.length - 5} more</li>}
            </ul>
          )}
          <div className="voc-impf">
            <span className="voc-prev">
              {plan.rows.length} new
              {plan.duplicates ? ` · ${plural(plan.duplicates, "duplicate")} skipped` : ""}
              {plan.invalid.length ? ` · ${plural(plan.invalid.length, "line")} rejected` : ""}
            </span>
            <button type="button" className="btn sm" onClick={cancelImport}>Cancel</button>
            <button type="button" className="btn sm primary" disabled={!plan.rows.length || busy} onClick={runImport}>
              Import {plan.rows.length} term{plan.rows.length === 1 ? "" : "s"}
            </button>
          </div>
        </div>
      )}

      {ready && terms.length > 0 && (
        <div className="voc-budget">
          <div className="voc-bt">
            <span><b>{chars}</b> / {budget} characters <span>used for the Whisper prompt</span></span>
            {over && (
              <button
                type="button"
                className="pill warn voc-cut"
                onClick={() => { setCutOnly(true); setFilter(""); }}
              >
                {cut} term{cut === 1 ? "" : "s"} won't fit
              </button>
            )}
          </div>
          <div className={`bar voc-bar${over ? " over" : ""}`} role="img" aria-label={`${chars} of ${budget} characters used for the Whisper prompt`}>
            <i style={{ width: `${pct}%` }} />
          </div>
          <div className="voc-note">
            {on
              ? `Whisper reads a short prompt only — past ${budget} characters it ignores the end of the list.`
              : "Vocabulary is off in Settings, so nothing is sent and the meter stays at 0."}
          </div>
        </div>
      )}

      {ready && terms.length > 0 && (
        <div className="voc-listwrap">
          <ul className="voc-list" aria-label="Vocabulary terms" tabIndex={0}>
            {shown.length === 0 ? (
              <li className="voc-nores">
                No terms match “{filter}”.{" "}
                <button type="button" className="show" onClick={() => setFilter("")}>Clear filter</button>
              </li>
            ) : (
              shown.map((t) => (
                <TermRow key={t.id} t={t} notSent={omitted.has(String(t.id))} onToggle={toggle} onDelete={remove} />
              ))
            )}
          </ul>
        </div>
      )}

      {ready && terms.length === 0 && (
        <div className="voc-empty">
          <div className="ic"><Bookmark /></div>
          <p><b>No terms yet</b>Add names or words Whisper gets wrong — people, products, places.</p>
          <button type="button" className="btn sm" onClick={openImport}>Paste a list…</button>
        </div>
      )}

      {/* Change 40: pending suggestions from the owner's own line edits, between the list and the footnote. */}
      {ready && <Suggestions terms={terms} onAdded={takeAdded} onError={(text) => setMsg({ tone: "err", text })} />}

      {ready && (
        <div className="hint top voc-foot">
          {on ? (
            <>
              Sent with every final transcript and the next Live session. API clients on <code>/v1</code> keep their own prompt.
              {/* #57g: LFM3-Audio's clause is left out until it is a console engine (it isn't offered yet). */}
              {pkOffered && <span className="p57-dnote">Whisper models use these words. Parakeet v2 can't take a word list.</span>}
            </>
          ) : (
            "Vocabulary is off in Settings — saved terms are kept but not sent."
          )}
        </div>
      )}

      {undo.map((entry) => (
        <div className="fbar voc-undo" role="status" key={`${entry.term.id}-${entry.at}`}>
          <span className="msg">Removed “{entry.term.term}”</span>
          <button
            type="button"
            className="btn sm"
            aria-label={`Undo removing “${entry.term.term}”`}
            onClick={() => undoDelete(entry)}
          >
            Undo
          </button>
        </div>
      ))}

      {added && (
        <div className="fbar voc-undo" role="status">
          <span className="msg ok">{added.label}</span>
          <button type="button" className="btn sm" onClick={() => void undoAdded(added)}>
            Undo
          </button>
        </div>
      )}
    </section>
  );
}
