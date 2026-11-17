import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { api, urls } from "../api/client";
import { useChange } from "../api/changes";
import { deletedListeners, removeJob, upsertJob, useStore } from "../api/store";
import type { Job, Person, SearchHit, SearchQuery, SearchSemantic } from "../api/types";
import { PortalMenu, useProviderMenu } from "../components/ExportBar";
import { historySub } from "../lib/meetings";
import { Icon } from "../components/Icons";
import { IndexCallout, LocalIndex, useLocalIndex } from "../components/LocalIndex";
import { Snippet, SNIPPETS_PER_GROUP } from "../components/Snippet";
import { audioDeletedNote, fmtAudio, fmtDate, fmtSpeed, jobLanguage } from "../lib/format";
import { fetchPct } from "../lib/link";
import { canRerun, rerunLabel, rerunOrder } from "../lib/rerun";
import {
  DEFAULT_HISTORY,
  MODEL_OPTIONS,
  SOURCE_LABEL,
  SOURCE_OPTIONS,
  historyFiltersFromRoute,
  historyHref,
  isFiltered,
  modelFallbackOf,
  modelLabelOf,
  hiddenByDefault,
  jobSourceQuery,
  looksLikeDictation,
  passesLocalFilters,
  sinceFor,
  sourceOf,
  toCsv,
  type HistoryFilters,
  type SourceFilter,
} from "../lib/history";
import { hrefFor, navigate, parseHash, useRoute } from "../lib/router";
import { SEARCH_RANGES, groupHits, isMixed, isSearchable, meaningCount, meaningNote, mergeHits, readMeaningPref, recordingBody, searchBody, type SearchGroup } from "../lib/search";
import type { JobStatus } from "../api/types";

export type Range = HistoryFilters["range"];
export type Filters = HistoryFilters;

/** 250 ms after the last keystroke (the same debounce the retired Search page used). */
const SEARCH_DEBOUNCE_MS = 250;

type Phase = "idle" | "loading" | "ready" | "error";

const LANGS = [["", "All"], ["ar", "Arabic"], ["en", "English"]] as const;

const STATUSES: { value: "" | JobStatus; label: string }[] = [
  { value: "", label: "All statuses" },
  { value: "done", label: "ok" },
  { value: "failed", label: "failed" },
  { value: "running", label: "running" },
  { value: "fetching", label: "fetching" },
  { value: "queued", label: "queued" },
  { value: "cancelled", label: "cancelled" },
];

function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function StatusCell({ j }: { j: Job }) {
  if (j.status === "done") return <span className="status ok"><span className="dot" />ok</span>;
  if (j.status === "failed")
    return (
      <span className="status fail" title={j.error ?? undefined}>
        <span className="dot" />failed{j.error && <span className="why">· {j.error}</span>}
      </span>
    );
  if (j.status === "running") return <span className="status run"><span className="dot" />running · {Math.round(j.progress * 100)}%</span>;
  // Change 36: one vocabulary with running — "fetching · 43%" in the same amber, with the dot.
  if (j.status === "fetching") return <span className="status run"><span className="dot" />fetching · {fetchPct(j)}%</span>;
  if (j.status === "queued") return <span className="status wait"><span className="dot" />queued{j.queue_position ? ` · #${j.queue_position}` : ""}</span>;
  return <span className="status off"><span className="dot" />cancelled</span>;
}

/**
 * The row's ⋯ menu. BUG-13: it renders through the shared portal (on `document.body`), so no later row — a phone
 * row's actions cell is its own stacking layer, with Retry inside it — can draw over it, and the desktop table's
 * sideways scroller can't clip it. Keyboard: ↑↓ move, Esc closes and returns focus to ⋯, Tab closes.
 */
function RowMenu({ j, onDeleted }: { j: Job; onDeleted: () => void }) {
  const m = useProviderMenu();
  const { open, setOpen } = m;
  const defaultLang = useStore((s) => s.settings?.default_language ?? null);
  return (
    <span className="mbtn" ref={m.wrap}>
      <button ref={m.toggle} type="button" className="iconbtn" aria-label={`More actions for ${j.filename}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="more" />
      </button>
      {open && (
        <PortalMenu anchor={m.toggle} onClose={() => setOpen(false)} width={220}>
        <div className="menu pmenu rowmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label={`Actions for ${j.filename}`}>
          {j.status === "done" &&
            (["srt", "vtt", "json"] as const).map((f) => (
              <a key={f} role="menuitem" href={urls.exportFile(j.id, f)} download onClick={() => setOpen(false)}>
                <Icon name="dl" />Download .{f}
              </a>
            ))}
          {/* BUG-10: re-run a finished job in a fixed language (a new job; the other language than its own first) */}
          {canRerun(j) &&
            rerunOrder(j, defaultLang).map((l) => (
              <button
                key={l}
                type="button"
                role="menuitem"
                className="rr"
                onClick={async () => {
                  setOpen(false);
                  try {
                    const n = await api.retry(j.id, l);
                    upsertJob(n);
                    navigate(hrefFor.job(n.id));
                  } catch (e) {
                    alert(`Couldn't start the re-run. ${e instanceof Error ? e.message : String(e)}`);
                  }
                }}
              >
                <Icon name="restart" />{rerunLabel(l)}
              </button>
            ))}
          <button
            type="button"
            role="menuitem"
            className="danger"
            onClick={async () => {
              setOpen(false);
              if (!confirm(`Delete ${j.filename}? This removes its audio, transcript and documents.`)) return;
              try {
                await api.remove(j.id);
                removeJob(j.id);
                onDeleted();
              } catch (e) {
                alert(e instanceof Error ? e.message : String(e));
              }
            }}
          >
            <Icon name="x" />Delete
          </button>
        </div>
        </PortalMenu>
      )}
    </span>
  );
}

/** The ⋯ menu / buttons a row carries: today's actions, minus everything a phone hides behind the menu. */
function RowActions({ j, onDeleted }: { j: Job; onDeleted: () => void }) {
  return (
    <div className="rowacts">
      {j.status === "fetching" ? (
        <>
          {/* Change 36: a stuck download is cancellable without opening the job */}
          <button
            type="button"
            className="btn sm ract"
            onClick={async () => {
              try {
                upsertJob(await api.cancel(j.id));
              } catch {
                /* the job event will correct it */
              }
            }}
          >
            Cancel
          </button>
          <a className="btn sm" href={hrefFor.job(j.id)} aria-label={`Open ${j.filename}`}>Open</a>
        </>
      ) : j.status === "failed" || j.status === "cancelled" ? (
        <button
          type="button"
          className="btn sm ract"
          disabled={!j.audio_available && !(j.source === "link" && !!j.source_url)}
          title={j.audio_available ? undefined : j.source === "link" && j.source_url ? "download the link again" : "audio deleted"}
          onClick={async () => {
            const n = await api.retry(j.id);
            upsertJob(n);
            navigate(hrefFor.job(n.id));
          }}
        >
          Retry
        </button>
      ) : (
        <a className="btn sm" href={hrefFor.job(j.id)} aria-label={`Open ${j.filename}`}>Open</a>
      )}
      {j.status === "done" && <a className="btn sm ghost" href={urls.exportFile(j.id, "txt")} download aria-label={`Download ${j.filename} as .txt`}>.txt</a>}
      <RowMenu j={j} onDeleted={onDeleted} />
    </div>
  );
}

/** The phone's second line: `date · duration · language · status`. Hidden on desktop (the columns say it). */
function rowMeta(j: Job): string {
  return [fmtDate(j.created_at), fmtAudio(j.audio_sec), jobLanguage(j), j.status === "done" ? "ok" : j.status]
    .filter(Boolean)
    .join(" · ");
}

/**
 * Change 52b (approved 2026-10-27): **one card, every recording**. An empty field is today's table (now with
 * Model and Source columns); a typed query keeps only the recordings whose file name **or** spoken lines match,
 * with a `n matches` chip and up to three snippet links under each row (#35b's anatomy, #41b's word/meaning
 * badges). The URL carries the filters, so `#/search?q=…` redirects into it and any result set is bookmarkable.
 */
export function HistoryPage() {
  const route = useRoute();
  // The route is the deep link; the page owns the state and mirrors it back with replaceState.
  const [f, setF] = useState<HistoryFilters>(() => ({
    ...historyFiltersFromRoute(route),
    // A shared link that names the mode wins; a bare one keeps this browser's preference.
    by: route.by ?? readMeaningPref(),
  }));
  const [q, setQ] = useState(f.q);
  const [rows, setRows] = useState<Job[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error" | "more">("loading");
  const [err, setErr] = useState<string | null>(null);
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [total, setTotal] = useState(0);
  const [recordings, setRecordings] = useState(0);
  const [byMeaning, setByMeaning] = useState(0);
  const [semantic, setSemantic] = useState<SearchSemantic | null>(null);
  const [searchCursor, setSearchCursor] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>(isSearchable(f.q) ? "loading" : "idle");
  const [serr, setSerr] = useState<string | null>(null);
  const [sretry, setSretry] = useState(0);
  const [paging, setPaging] = useState(false);
  // "Show N more in this recording": the rest of one recording's matches, keyed by job id.
  const [expanded, setExpanded] = useState<Record<string, SearchHit[]>>({});
  const [moreBusy, setMoreBusy] = useState<Record<string, boolean>>({});
  const [moreErr, setMoreErr] = useState<Record<string, string>>({});
  const live = useStore((s) => s.jobs);
  const retention = useStore((s) => s.settings?.audio_retention_days);
  const reqId = useRef(0);
  const jobReq = useRef(0);
  // Change 41: the index status exists only while the meaning mode is on; the strip reports it.
  const index = useLocalIndex(!!f.by);
  // 78-14: "Who spoke" — the search API's `speaker` (a person id, `you`, `unnamed`; word search only, so it is hidden in
  // meaning mode). The answer holds every matching line of that speaker, so the rows show them all.
  const [who, setWho] = useState("");
  const [people, setPeople] = useState<Person[]>([]);
  const searchOn = !!f.q.trim();
  const byWho = searchOn && !f.by && who ? who : "";
  const loadPeople = () => api.people.list().then((ps) => setPeople(Array.isArray(ps) ? ps.filter((p) => !p.is_me) : []), () => undefined);
  useEffect(() => {
    if (searchOn && !people.length) void loadPeople();
  }, [searchOn, people.length]); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("people", loadPeople, { enabled: searchOn });
  const withWho = (b: SearchQuery): SearchQuery => (byWho ? { ...b, speaker: byWho } : b);

  /** Clear the per-recording expansions: they belong to one query + filter set. */
  const resetExpanded = () => {
    setExpanded({});
    setMoreBusy({});
    setMoreErr({});
  };

  // job_deleted (DELETE elsewhere or transcript retention) drops the row.
  useEffect(() => {
    const f = (id: string) => setRows((x) => x.filter((r) => r.id !== id));
    deletedListeners.add(f);
    return () => {
      deletedListeners.delete(f);
    };
  }, []);

  // Debounce the box; the filters apply at once.
  useEffect(() => {
    const t = setTimeout(() => setF((x) => (x.q === q ? x : { ...x, q })), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [q]);

  // A deep link that arrives while this page is already open (`#/history?q=…`) replaces the state. This
  // listens to hashchange rather than the router snapshot: the page's own URL writes use replaceState
  // (no event), so they can never bounce back into the box and undo a filter click.
  useEffect(() => {
    const onHash = () => {
      const r = parseHash(location.hash);
      if (r.page !== "history") return;
      const next: HistoryFilters = { ...historyFiltersFromRoute(r), by: r.by ?? readMeaningPref() };
      setF((x) =>
        x.q === next.q && x.lang === next.lang && x.range === next.range && x.model === next.model && x.source === next.source && x.status === next.status && x.filtered === next.filtered && !!x.by === next.by ? x : next,
      );
      setQ((x) => (x === next.q ? x : next.q));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  // ---- the recordings: GET /api/jobs (file names, language, date, status — Model/Source filter here).
  const since = sinceFor(f.range);
  useEffect(() => {
    const id = ++jobReq.current;
    setState("loading");
    api
      .jobs({ q: f.q.trim() || undefined, language: f.lang || undefined, status: f.status || undefined, since, limit: 50, ...jobSourceQuery(f) })
      .then((r) => {
        if (id !== jobReq.current) return;
        setRows(Array.isArray(r.items) ? r.items : []);
        setCursor(r.next_cursor ?? null);
        setState("ready");
      })
      .catch((e) => {
        if (id !== jobReq.current) return;
        setErr(e instanceof Error ? e.message : String(e));
        setState("error");
      });
    // `since` is derived from `f.range`; keep the dependency list on the request inputs (#72: Dictation is server-side).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [f.q, f.lang, f.status, f.range, f.source === "dictation"]);

  // ---- the words: POST /api/search whenever the query has a real word in it.
  useEffect(() => {
    // Words under 2 characters are dropped by the backend (and a query left with none is a 400):
    // until there is one real word the page shows the plain table.
    if (!isSearchable(f.q)) {
      reqId.current++;
      setHits([]);
      setTotal(0);
      setRecordings(0);
      setByMeaning(0);
      setSemantic(null);
      setSearchCursor(null);
      setSerr(null);
      setPhase("idle");
      resetExpanded();
      return;
    }
    const id = ++reqId.current;
    setPhase("loading");
    setSemantic(null);
    resetExpanded();
    api
      .search(withWho(searchBody(f)))
      .then((r) => {
        if (id !== reqId.current) return;
        const list = r.hits ?? [];
        setHits(list);
        setTotal(r.total ?? 0);
        setRecordings(r.recordings ?? 0);
        setByMeaning(meaningCount(list, r.by_meaning));
        setSemantic(r.semantic ?? null);
        setSearchCursor(r.next_cursor ?? null);
        setPhase("ready");
      })
      .catch((e) => {
        if (id !== reqId.current) return;
        setSerr(e instanceof Error ? e.message : String(e));
        setPhase("error");
      });
  }, [f.q, f.lang, f.range, f.filtered, f.by, sretry, byWho]);

  // `#/history?q=…` stays bookmarkable; replaceState means Back does not replay every keystroke.
  useEffect(() => {
    const href = historyHref(f);
    if (location.hash !== href) history.replaceState(null, "", href);
  }, [f]);

  // Change 41: a build finishing (or the index being deleted) changes what this query can return, so it
  // runs again once. The first status answer for a mode is the baseline (the request already asked for
  // meaning); only a later ready ⇄ not-ready change is a reason to re-run.
  const wasReady = useRef<boolean | null>(null);
  useEffect(() => {
    wasReady.current = null;
  }, [!!f.by]);
  useEffect(() => {
    if (index.status == null) return;
    const ready = index.status.state === "ready";
    const prev = wasReady.current;
    wasReady.current = ready;
    if (prev == null || !f.by || prev === ready) return;
    setSretry((n) => n + 1);
  }, [index.status?.state, f.by]);

  const setMeaning = (on: boolean) => {
    // Remembered per browser, exactly like the retired Search page did (change 41).
    try {
      localStorage.setItem("search.meaning", on ? "1" : "0");
    } catch {
      /* storage disabled: the switch still works for this page */
    }
    resetExpanded();
    setF((x) => ({ ...x, by: on }));
  };

  const clear = () => {
    setQ("");
    resetExpanded();
    setF({ ...DEFAULT_HISTORY, by: f.by });
  };

  // Overlay live status from the event stream on the loaded rows.
  const view = useMemo(() => {
    const byId = new Map(live.map((j) => [j.id, j]));
    return rows.map((r) => byId.get(r.id) ?? r);
  }, [rows, live]);

  const groups = useMemo(() => groupHits(hits), [hits]);
  const groupOf = useMemo(() => new Map(groups.map((g) => [g.job_id, g])), [groups]);
  const mixed = useMemo(() => isMixed(hits), [hits]);

  /**
   * Every recording that matches by **name or words**, before this page's own filters, in one order: the
   * live/job list (newest first, as the API returns it), each carrying its hits when the query found any; a
   * matching recording the jobs page did not return (a >50-job archive) gets a row built from the search
   * response. A name match with no spoken hit stays, with no snippets under it.
   */
  const candidates = useMemo(() => {
    // #72-1: a dictation take hidden by default is not a "match the filters hide" either — it isn't in play at all.
    const inPlay = view.filter((j) => !hiddenByDefault(j, f));
    const out: { job: Job | null; group: SearchGroup | null }[] = inPlay.map((j) => ({ job: j, group: groupOf.get(j.id) ?? null }));
    const seen = new Set(view.map((j) => j.id));
    for (const g of groups) if (!seen.has(g.job_id) && !(!f.source && looksLikeDictation(g.filename))) out.push({ job: null, group: g });
    return out;
  }, [view, groups, groupOf, f]);

  /**
   * The two filters the API cannot answer are applied here. A job row answers them; a search-only row cannot
   * (a hit carries no source or model), so it is not claimed while one of them is set.
   */
  const shown = useMemo(
    () => candidates.filter((r) => (byWho && !r.group ? false : r.job ? passesLocalFilters(r.job, f) : !(f.model || f.source || f.status))),
    [candidates, f, byWho],
  );
  /** How many matching recordings the page-side filters hide — the empty state and count line use it. */
  const hiddenByFilters = candidates.length - shown.length;
  /**
   * W1: the number the table can show — a **name-only** match is a row the search's `recordings` count does
   * not know about, so the union is reported (`max`), never a "0 recordings" above a listed row.
   */
  const recordingsInPlay = Math.max(recordings, candidates.length);

  const searching = isSearchable(f.q);

  async function moreJobs() {
    if (!cursor) return;
    // W2: the same generation guard as the main effect — a filter/query change while this page is in flight
    // makes its answer stale, and appending it would mix rows into the new list.
    const id = ++jobReq.current;
    setState("more");
    try {
      const r = await api.jobs({ q: f.q.trim() || undefined, language: f.lang || undefined, status: f.status || undefined, since, limit: 50, cursor, ...jobSourceQuery(f) });
      if (id !== jobReq.current) return;
      setRows((x) => [...x, ...(r.items ?? []).filter((j) => !x.some((y) => y.id === j.id))]);
      setCursor(r.next_cursor ?? null);
      setState("ready");
    } catch (e) {
      if (id !== jobReq.current) return;
      setErr(e instanceof Error ? e.message : String(e));
      setState("error");
    }
  }

  async function moreMatches() {
    if (!searchCursor || paging) return;
    const id = reqId.current;
    setPaging(true);
    try {
      const r = await api.search(withWho(searchBody(f, searchCursor)));
      // A page-2 answer for a query the user already replaced must not land in the new list or
      // install its cursor.
      if (id !== reqId.current) return;
      setHits((x) => mergeHits(x, r.hits ?? []));
      setTotal(r.total ?? total);
      setRecordings(r.recordings ?? recordings);
      if (typeof r.by_meaning === "number") setByMeaning(r.by_meaning);
      if (r.semantic) setSemantic(r.semantic);
      setSearchCursor(r.next_cursor ?? null);
    } catch (e) {
      if (id !== reqId.current) return;
      setSerr(e instanceof Error ? e.message : String(e));
      setPhase("error");
    } finally {
      setPaging(false);
    }
  }

  /** Load every match for one recording (the API caps at 50) and append what is new, in order. */
  async function showMore(jobId: string) {
    if (moreBusy[jobId]) return;
    const id = reqId.current;
    setMoreBusy((x) => ({ ...x, [jobId]: true }));
    setMoreErr((x) => {
      const next = { ...x };
      delete next[jobId];
      return next;
    });
    try {
      const r = await api.search(withWho(recordingBody(f, jobId)));
      if (id !== reqId.current) return;
      setExpanded((x) => ({ ...x, [jobId]: mergeHits(x[jobId] ?? [], (r.hits ?? []).filter((h) => h.job_id === jobId)) }));
    } catch (e) {
      if (id !== reqId.current) return;
      setMoreErr((x) => ({ ...x, [jobId]: e instanceof Error ? e.message : String(e) }));
    } finally {
      setMoreBusy((x) => {
        const next = { ...x };
        delete next[jobId];
        return next;
      });
    }
  }

  const note = meaningNote({ on: !!f.by, index: index.status?.state ?? null, semantic, byMeaning });
  // "Nothing was close in meaning" is only true when the index actually answered.
  const meaningAnswered = !!f.by && (semantic?.used === true || (semantic == null && index.status?.state === "ready"));
  const showCallout = !!f.by && index.status?.state === "none";
  const filtered = isFiltered({ ...f, q: "" });
  const colCount = 9;
  const busy = state === "loading" || (searching && phase === "loading");

  const emptyState = (() => {
    // D2: the query found recordings and the Source/Model/Status filters hide them all. Blaming the words
    // ("No matches for …") would contradict the count line, so the filters get the message.
    if (shown.length === 0 && candidates.length > 0) {
      return (
        <div className="sempty">
          <div className="ic"><Icon name="search" /></div>
          <h3>No recordings match these filters</h3>
          <p>
            {searching
              ? <>{candidates.length} {candidates.length === 1 ? "recording matches" : "recordings match"} “{f.q.trim()}”, but the filters hide {candidates.length === 1 ? "it." : "them all."}</>
              : "Try another source, model or status — or clear them to see everything again."}
          </p>
          <button type="button" className="btn" onClick={clear}>Clear filters</button>
        </div>
      );
    }
    if (searching && phase === "ready") {
      return (
        <div className="sempty">
          <div className="ic"><Icon name="search" /></div>
          <h3>No matches for “{f.q.trim()}”</h3>
          {meaningAnswered ? (
            <>
              <p>No line has these words, and nothing in the index was close in meaning.</p>
              <p className="hint2">Try a shorter phrase, the way you would say it out loud. Lines hidden as Whisper filler are not searched.</p>
            </>
          ) : (
            <>
              <p>Try a shorter word — search matches the start of words. Arabic and English are matched as written.</p>
              <p className="hint2">Lines hidden as Whisper filler are not searched{f.filtered ? "" : " — include them above"}.</p>
            </>
          )}
          <button type="button" className="btn" onClick={clear}>Clear filters</button>
        </div>
      );
    }
    return (
      <div className="sempty">
        <div className="ic"><Icon name={filtered ? "search" : "hist"} /></div>
        <h3>{filtered ? "No recordings match" : "No recordings yet"}</h3>
        <p>{filtered ? "Try another word, or widen the date range." : "Record or upload one on the Transcribe page."}</p>
        {filtered ? (
          <button type="button" className="btn" onClick={clear}>Clear filters</button>
        ) : (
          <a className="btn" href={hrefFor.transcribe}>Open Transcribe</a>
        )}
      </div>
    );
  })();

  return (
    <main className="page" id="p-history">
      <section className="card srch" aria-labelledby="h-hist">
        <div className="ch">
          <h2 id="h-hist">All recordings</h2>
          <span className="note left">newest first</span>
          <button type="button" className="btn sm" style={{ marginLeft: "auto" }} disabled={!shown.length} onClick={() => download(`whisper-jobs-${new Date().toISOString().slice(0, 10)}.csv`, toCsv(shown.map((r) => r.job).filter(Boolean) as Job[]))}>
            <Icon name="dl" />Export CSV
          </button>
        </div>
        <div className="sbar" role="search">
          <div className="sfield">
            <Icon name="search" />
            <input
              type="search"
              aria-label="Search file names and what was said"
              placeholder="Search file names and what was said"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            {q && (
              <button type="button" className="iconbtn clr" aria-label="Clear search" onClick={() => { setQ(""); setF((x) => ({ ...x, q: "" })); }}>
                <Icon name="x" />
              </button>
            )}
          </div>
          {/* Change 41a: a mode, not a filter — it sits next to the field, not in the filter row. */}
          <label className="mean" title="Finds lines with the same meaning, not just the same words. Runs on this machine.">
            <span className="sw-lab">Search by meaning</span>
            <span className="sw2">
              <input
                type="checkbox"
                role="switch"
                aria-label="Search by meaning"
                aria-describedby={f.by ? "snote41" : undefined}
                checked={!!f.by}
                onChange={(e) => setMeaning(e.target.checked)}
              />
              <i />
            </span>
          </label>
        </div>

        {f.by && (
          <div className="snote" id="snote41">
            <Icon name="spark" />
            <span>Finds the same meaning, not just the same words — runs on this machine.</span>
          </div>
        )}

        <div className="sfilt">
          <div className="seg sm" role="group" aria-label="Language">
            {LANGS.map(([v, label]) => (
              <button key={v} type="button" aria-pressed={f.lang === v} onClick={() => setF((x) => ({ ...x, lang: v }))}>
                {label}
              </button>
            ))}
          </div>
          <select className="sel" aria-label="Date range" value={f.range} onChange={(e) => setF((x) => ({ ...x, range: e.target.value as Range }))}>
            {SEARCH_RANGES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
          <select className="sel" aria-label="Model" value={f.model} onChange={(e) => setF((x) => ({ ...x, model: e.target.value as HistoryFilters["model"] }))}>
            {MODEL_OPTIONS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </select>
          <select className="sel" aria-label="Source" value={f.source} onChange={(e) => setF((x) => ({ ...x, source: e.target.value as SourceFilter }))}>
            {SOURCE_OPTIONS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          <select className="sel" aria-label="Status" value={f.status} onChange={(e) => setF((x) => ({ ...x, status: e.target.value as Filters["status"] }))}>
            {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          {searchOn && !f.by && (
            <select className="sel" aria-label="Who spoke" value={who} onChange={(e) => setWho(e.target.value)}>
              <option value="">Anyone</option>
              <option value="you">You</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              <option value="unnamed">Speaker not named</option>
            </select>
          )}
          {/* Change 52b: "Include filtered lines" belongs with the status/search options it qualifies. */}
          <label className="sw-lab" title="Whisper filler lines that are hidden in the transcript">
            <span className="sw2">
              <input type="checkbox" aria-label="Include filtered lines" checked={f.filtered} onChange={(e) => setF((x) => ({ ...x, filtered: e.target.checked }))} />
              <i />
            </span>
            Include filtered lines
          </label>
          {isFiltered(f) && (
            <button type="button" className="clr" onClick={clear}>Clear</button>
          )}
        </div>

        {/* Change 41c: the index strip exists only while the mode is on. */}
        {f.by && <LocalIndex index={index} />}

        {f.q.trim() && (
          <div className="smeta" aria-live="polite">
            {searching ? (
              phase === "loading" ? (
                "Searching…"
              ) : phase === "error" ? (
                <span>Couldn't search: {serr}</span>
              ) : (
                <>
                  {hiddenByFilters > 0 ? (
                    <>
                      <b>{shown.length}</b> of <b>{recordingsInPlay}</b> {recordingsInPlay === 1 ? "recording" : "recordings"}
                    </>
                  ) : (
                    <>
                      <b>{recordingsInPlay}</b> {recordingsInPlay === 1 ? "recording" : "recordings"}
                    </>
                  )}{" "}
                  · <b>{total}</b> {total === 1 ? "match" : "matches"} for “{f.q.trim()}”
                  {byMeaning > 0 && <> · <b>{byMeaning}</b> by meaning</>}
                  {f.filtered ? " · includes hidden filler lines" : ""}
                  <span className="right">{note}</span>
                </>
              )
            ) : (
              <><b>{shown.length}</b> {shown.length === 1 ? "recording" : "recordings"} for “{f.q.trim()}”</>
            )}
          </div>
        )}

        {showCallout && <IndexCallout index={index} onTurnOff={() => setMeaning(false)} />}

        <div className="tw">
          <table className="dt" aria-busy={busy}>
            <thead>
              <tr><th>Date</th><th>File</th><th className="num">Duration</th><th>Language</th><th>Model</th><th>Source</th><th className="num">Speed</th><th>Status</th><th className="num"><span className="sr">Actions</span></th></tr>
            </thead>
            <tbody>
              {state === "error" ? (
                <tr><td colSpan={colCount} className="msg" role="alert">Couldn't load jobs: {err}</td></tr>
              ) : searching && phase === "error" ? (
                <tr><td colSpan={colCount} className="smsg">
                  <div className="serr" role="alert">
                    <Icon name="alert" />
                    <span>Couldn't search: {serr}{/[.!?]$/.test(serr ?? "") ? "" : "."}</span>
                    <button type="button" className="btn sm" onClick={() => setSretry((n) => n + 1)}>Retry</button>
                  </div>
                </td></tr>
              ) : busy && !shown.length ? (
                // D6: the first load shows the shipped rows skeleton too, never a bare "Loading…" row.
                <tr><td colSpan={colCount} className="smsg"><Skeleton /></td></tr>
              ) : !shown.length ? (
                <tr><td colSpan={colCount} className="smsg">{emptyState}</td></tr>
              ) : (
                shown.map(({ job: j, group: g }) => (
                  <Fragment key={j ? j.id : g!.job_id}>
                    {j ? (
                      <JobRow
                        j={j}
                        matches={g?.matched ?? 0}
                        onDeleted={() => setRows((x) => x.filter((r) => r.id !== j.id))}
                        retention={retention}
                      />
                    ) : (
                      <GroupRow group={g!} />
                    )}
                    {g && (
                      <HitsRow
                        group={g}
                        query={f.q.trim()}
                        mixed={mixed}
                        extra={byWho ? [] : expanded[g.job_id]}
                        busy={moreBusy[g.job_id]}
                        error={moreErr[g.job_id]}
                        onShowMore={showMore}
                        colCount={colCount}
                      />
                    )}
                  </Fragment>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div className="tfoot">
          <span aria-live="polite">
            {state === "loading" ? "Loading…" : `Showing ${shown.length} ${shown.length === 1 ? "recording" : "recordings"}${cursor ? " · more available" : ""}`}
          </span>
          {searchCursor && phase === "ready" && (
            <button type="button" className="btn sm" onClick={moreMatches} disabled={paging}>{paging ? "Loading…" : "Show more matches"}</button>
          )}
          {cursor && <button type="button" className="btn sm" onClick={moreJobs} disabled={state === "more"}>{state === "more" ? "Loading…" : "Load more"}</button>}
        </div>
      </section>
    </main>
  );
}

/** The shipped search skeleton, sized for a table row. */
function Skeleton() {
  const groups = [260, 300, 220];
  return (
    <div className="sload">
      {groups.map((w, i) => (
        <div className="skg" key={i}>
          <div className="skel skh" style={{ width: w }} />
          <div className="skrow"><div className="skel" style={{ width: 44, height: 16 }} /><div className="skel" style={{ width: `${60 + i * 10}%` }} /></div>
        </div>
      ))}
    </div>
  );
}

function JobRow({ j, matches, onDeleted, retention }: { j: Job; matches: number; onDeleted: () => void; retention: number | null | undefined }) {
  return (
    <tr
      className={matches > 0 ? "has-hits" : undefined}
      onClick={(e) => {
        // The row opens the recording; a button, link or menu inside keeps its own action. Review W1: the ⋯ menu
        // is portalled, so its clicks bubble here through React but are not inside the row's DOM — ignore them.
        if (!e.currentTarget.contains(e.target as Node)) return;
        if ((e.target as HTMLElement).closest("a,button")) return;
        navigate(hrefFor.job(j.id));
      }}
    >
      <td className="mono">{fmtDate(j.created_at)}</td>
      <td className="wrap">
        <div className="fcell">
          {/* P5 #80-14: a meeting shows its title; the file name moves to the line under it. */}
          <a href={hrefFor.job(j.id)} title={j.meeting?.title ? j.filename : undefined}><span className={j.meeting?.title ? "p80-ttl" : undefined}>{j.meeting?.title || j.filename}</span></a>
          {matches > 0 && <span className="mchip">{matches} {matches === 1 ? "match" : "matches"}</span>}
        </div>
        {j.meeting && <small className="p80-hs">{historySub(j.meeting, j.filename)}</small>}
        {/* P9 79-10: the note this recording belongs to. */}
        {j.note && (
          <a className="nlink" href={hrefFor.jobTab(j.id, "notes")}>
            <Icon name="notes" />Note · <bdi>{j.note.title}</bdi>{j.note.parts > 1 ? ` · part ${j.note.part} of ${j.note.parts}` : ""}{j.note.in_trash ? " (in Trash)" : ""}
          </a>
        )}
        {!j.audio_available && j.status !== "failed" && j.status !== "fetching" && !(j.source === "link" && !j.audio_sec) && <small className="mnote">{audioDeletedNote(retention)}</small>}
        {/* The phone's second line; the columns above say the same on a desktop. */}
        <small className="hmeta">{rowMeta(j)}</small>
      </td>
      <td className="num mono">{fmtAudio(j.audio_sec)}</td>
      <td>{jobLanguage(j)}</td>
      <td className="muted">
        {modelLabelOf(j)}
        {/* #57i: asked for Parakeet, every part ran on Whisper */}
        {modelFallbackOf(j) && <small className="p57-hfb">{modelFallbackOf(j)}</small>}
      </td>
      <td className="muted">{SOURCE_LABEL[sourceOf(j)]}</td>
      <td className="num"><b>{j.status === "done" ? fmtSpeed(j.speed_x) : "—"}</b></td>
      <td><StatusCell j={j} /></td>
      <td>
        <RowActions j={j} onDeleted={onDeleted} />
      </td>
    </tr>
  );
}

/** A matching recording the jobs page did not return (>50 recordings): what the search response knows. */
function GroupRow({ group }: { group: SearchGroup }) {
  return (
    <tr className="has-hits">
      <td className="mono">{fmtDate(group.created_at)}</td>
      <td className="wrap">
        <div className="fcell">
          <a href={hrefFor.job(group.job_id)}><span>{group.filename}</span></a>
          <span className="mchip">{group.matched} {group.matched === 1 ? "match" : "matches"}</span>
        </div>
        <small className="hmeta">{[fmtDate(group.created_at), fmtAudio(group.audio_sec), group.language ?? ""].filter(Boolean).join(" · ")}</small>
      </td>
      <td className="num mono">{fmtAudio(group.audio_sec)}</td>
      <td>{group.language ?? "—"}</td>
      <td className="muted">{modelLabelOf({ model: group.model })}</td>
      <td className="muted">—</td>
      <td className="num muted">—</td>
      <td className="muted">—</td>
      <td>
        <div className="rowacts"><a className="btn sm" href={hrefFor.job(group.job_id)} aria-label={`Open ${group.filename}`}>Open</a></div>
      </td>
    </tr>
  );
}

/**
 * The snippets under a matching recording (#35b anatomy): the matches chip lives in the row above, up to three
 * links here, and the rest behind the per-recording expander. Shared by a job row and a search-only row.
 */
function HitsRow({
  group,
  query,
  mixed,
  extra,
  busy,
  error,
  onShowMore,
  colCount,
}: {
  group: SearchGroup;
  query: string;
  mixed: boolean;
  extra?: SearchHit[];
  busy?: boolean;
  error?: string;
  onShowMore: (jobId: string) => void;
  colCount: number;
}) {
  return (
    <tr className="sn">
      <td aria-hidden="true" />
      <td colSpan={colCount - 1}>
        <div className={`snl snips${mixed ? " mixed" : ""}`}>
          {mergeShown(group, extra).map((h, i) => (
            <Snippet key={`${h.job_id}-${h.idx ?? h.start}-${i}`} hit={h} query={query} mixed={mixed} />
          ))}
          {error ? (
            <div className="sg-err" role="alert">
              <span>Couldn't load the rest: {error}</span>
              <button type="button" className="btn sm" onClick={() => onShowMore(group.job_id)}>Retry</button>
            </div>
          ) : canShowMore(group, extra) ? (
            <button
              type="button"
              className="sg-more"
              aria-expanded={extra != null}
              aria-busy={busy || undefined}
              disabled={busy}
              onClick={() => onShowMore(group.job_id)}
            >
              {busy ? "Loading…" : <>Show {remainingOf(group, extra)} more in this recording <Icon name="chev" /></>}
            </button>
          ) : (
            remainingOf(group, extra) > 0 && <span className="sg-note">+{remainingOf(group, extra)} not shown</span>
          )}
        </div>
      </td>
    </tr>
  );
}

const mergeShown = (g: SearchGroup, extra?: SearchHit[]) =>
  mergeHits(g.hits, extra ?? []).slice(0, extra != null ? undefined : SNIPPETS_PER_GROUP);

const remainingOf = (g: SearchGroup, extra?: SearchHit[]) =>
  Math.max(0, g.matched - mergeHits(g.hits, extra ?? []).length);

/** The per-recording expander only shows while the API can still return more for this recording. */
const canShowMore = (g: SearchGroup, extra?: SearchHit[]) =>
  remainingOf(g, extra) > 0 && mergeHits(g.hits, extra ?? []).length < 50;
