import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { SearchHit, SearchSemantic } from "../api/types";
import { Icon } from "../components/Icons";
import { IndexCallout, LocalIndex, useLocalIndex } from "../components/LocalIndex";
import { SearchResults } from "../components/SearchResults";
import { parseHash, useRoute } from "../lib/router";
import {
  DEFAULT_SEARCH,
  SEARCH_RANGES,
  isSearchable,
  meaningCount,
  meaningNote,
  mergeHits,
  readMeaningPref,
  recordingBody,
  searchBody,
  searchHref,
  writeMeaningPref,
  type SearchFilters,
  type SearchRange,
} from "../lib/search";

type Phase = "idle" | "loading" | "ready" | "error";

/** 250 ms after the last keystroke (the same debounce History uses). */
export const SEARCH_DEBOUNCE_MS = 250;

const LANGS = [["", "All"], ["ar", "Arabic"], ["en", "English"]] as const;

function BeforeTyping() {
  return (
    <div className="sempty">
      <div className="ic"><Icon name="search" /></div>
      <h3>Search every transcript</h3>
      <p>Words and names, Arabic or English. A result opens the recording at the moment it was said.</p>
      <p className="hint2">Every finished transcript is searched, even when its audio has been deleted.</p>
    </div>
  );
}

/** Change 41: with the meaning layer answering, "no matches" is a different sentence. */
function NoResults({ q, filtered, meaning }: { q: string; filtered: boolean; meaning: boolean }) {
  return (
    <div className="sempty">
      <div className="ic"><Icon name="search" /></div>
      <h3>No matches for “{q}”</h3>
      {meaning ? (
        <>
          <p>No line has these words, and nothing in the index was close in meaning.</p>
          <p className="hint2">Try a shorter phrase, the way you would say it out loud. Lines hidden as Whisper filler are not searched.</p>
        </>
      ) : (
        <>
          <p>Try a shorter word — search matches the start of words. Arabic and English are matched as written.</p>
          <p className="hint2">Lines hidden as Whisper filler are not searched{filtered ? "" : " — include them above"}.</p>
        </>
      )}
    </div>
  );
}

function Skeleton() {
  const groups = [
    [260, 62, 74],
    [300, 58, 70],
    [220, 66, 52],
  ];
  return (
    <div className="sload">
      {groups.map(([head, ...rows], i) => (
        <div className="skg" key={i}>
          <div className="skel skh" style={{ width: head }} />
          {rows.map((w) => (
            <div className="skrow" key={w}>
              <div className="skel" style={{ width: 44, height: 16 }} />
              <div className="skel" style={{ width: `${w}%` }} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function SearchPage() {
  const route = useRoute();
  // The route is the deep link; the page then owns its state and mirrors it back with replaceState.
  // Change 41: a link without `&by=meaning` keeps this browser's remembered mode (off by default).
  const [f, setF] = useState<SearchFilters>(() => ({
    ...DEFAULT_SEARCH,
    q: route.q ?? "",
    lang: route.lang ?? "",
    range: route.range ?? "any",
    filtered: route.filtered ?? false,
    by: route.by ?? readMeaningPref(),
  }));
  const [q, setQ] = useState(f.q);
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [total, setTotal] = useState(0);
  const [recordings, setRecordings] = useState(0);
  const [byMeaning, setByMeaning] = useState(0);
  const [semantic, setSemantic] = useState<SearchSemantic | null>(null);
  const [cursor, setCursor] = useState<string | null>(null);
  const [phase, setPhase] = useState<Phase>(isSearchable(f.q) ? "loading" : "idle");
  const [err, setErr] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [paging, setPaging] = useState(false);
  // "Show N more in this recording": the rest of one recording's matches, keyed by job id.
  const [expanded, setExpanded] = useState<Record<string, SearchHit[]>>({});
  const [moreBusy, setMoreBusy] = useState<Record<string, boolean>>({});
  const [moreErr, setMoreErr] = useState<Record<string, string>>({});
  const reqId = useRef(0);
  // Change 41: the index status only exists for this page while the mode is on; the strip reports it.
  const index = useLocalIndex(!!f.by);

  /** Clear the per-recording expansions: they belong to one query + filter set. */
  const resetExpanded = () => {
    setExpanded({});
    setMoreBusy({});
    setMoreErr({});
  };

  // Debounce the box; the filters apply at once.
  useEffect(() => {
    const t = setTimeout(() => setF((x) => (x.q === q ? x : { ...x, q })), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [q]);

  // A deep link that arrives while this page is already open (`#/search?q=…`) replaces the state. This
  // listens to hashchange rather than the router snapshot: the page's own URL writes use replaceState
  // (no event), so they can never bounce back into the box and undo a filter click.
  useEffect(() => {
    const onHash = () => {
      const r = parseHash(location.hash);
      if (r.page !== "search") return;
      const next: SearchFilters = {
        q: r.q ?? "",
        lang: r.lang ?? "",
        range: r.range ?? "any",
        filtered: r.filtered ?? false,
        // A shared link that names the mode wins; a bare one keeps this browser's preference.
        by: r.by ?? readMeaningPref(),
      };
      setF((x) =>
        x.q === next.q && x.lang === next.lang && x.range === next.range && x.filtered === next.filtered && !!x.by === next.by ? x : next,
      );
      setQ((x) => (x === next.q ? x : next.q));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    // Words under 2 characters are dropped by the backend (and a query left with none is a 400):
    // until there is one real word the page stays on the before-typing state.
    if (!isSearchable(f.q)) {
      reqId.current++;
      setHits([]);
      setTotal(0);
      setRecordings(0);
      setByMeaning(0);
      setSemantic(null);
      setCursor(null);
      setPhase("idle");
      resetExpanded();
      return;
    }
    const id = ++reqId.current;
    setPhase("loading");
    setSemantic(null);
    resetExpanded();
    api
      .search(searchBody(f))
      .then((r) => {
        if (id !== reqId.current) return;
        const list = r.hits ?? [];
        setHits(list);
        setTotal(r.total ?? 0);
        setRecordings(r.recordings ?? 0);
        setByMeaning(meaningCount(list, r.by_meaning));
        setSemantic(r.semantic ?? null);
        setCursor(r.next_cursor ?? null);
        setPhase("ready");
      })
      .catch((e) => {
        if (id !== reqId.current) return;
        setErr(e instanceof Error ? e.message : String(e));
        setPhase("error");
      });
  }, [f, retry]);

  // `#/search?q=…` stays bookmarkable; replaceState means Back does not replay every keystroke.
  useEffect(() => {
    const href = searchHref(f);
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
    setRetry((n) => n + 1);
  }, [index.status?.state, f.by]);

  const setMeaning = (on: boolean) => {
    writeMeaningPref(on);
    resetExpanded();
    setF((x) => ({ ...x, by: on }));
  };

  async function more() {
    if (!cursor || paging) return;
    const id = reqId.current;
    setPaging(true);
    try {
      const r = await api.search(searchBody(f, cursor));
      // A page-2 answer for a query the user already replaced must not land in the new list or
      // install its cursor.
      if (id !== reqId.current) return;
      setHits((x) => mergeHits(x, r.hits ?? []));
      setTotal(r.total ?? total);
      setRecordings(r.recordings ?? recordings);
      if (typeof r.by_meaning === "number") setByMeaning(r.by_meaning);
      if (r.semantic) setSemantic(r.semantic);
      setCursor(r.next_cursor ?? null);
    } catch (e) {
      if (id !== reqId.current) return;
      setErr(e instanceof Error ? e.message : String(e));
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
      const r = await api.search(recordingBody(f, jobId));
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

  const clear = () => {
    setQ("");
    setF((x) => ({ ...x, q: "" }));
  };

  const note = meaningNote({ on: !!f.by, index: index.status?.state ?? null, semantic, byMeaning });
  // "Nothing was close in meaning" is only true when the index actually answered.
  const meaningAnswered = !!f.by && (semantic?.used === true || (semantic == null && index.status?.state === "ready"));
  const showCallout = !!f.by && index.status?.state === "none";

  return (
    <main className="page" id="p-search">
      <section className="card srch" aria-label="Search transcripts">
        <div className="sbar">
          <div className="sfield">
            <Icon name="search" />
            <input
              type="search"
              aria-label="Search all transcripts"
              placeholder="Search all transcripts"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            {q && (
              <button type="button" className="iconbtn clr" aria-label="Clear search" onClick={clear}>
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
          <div className="seg" role="group" aria-label="Language">
            {LANGS.map(([v, label]) => (
              <button key={v} type="button" aria-pressed={f.lang === v} onClick={() => setF((x) => ({ ...x, lang: v }))}>
                {label}
              </button>
            ))}
          </div>
          <select
            className="sel"
            aria-label="Date range"
            value={f.range}
            onChange={(e) => setF((x) => ({ ...x, range: e.target.value as SearchRange }))}
          >
            {SEARCH_RANGES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
          <label className="sw-lab" title="Whisper filler lines that are hidden in the transcript">
            <span className="sw2">
              <input type="checkbox" checked={f.filtered} onChange={(e) => setF((x) => ({ ...x, filtered: e.target.checked }))} />
              <i />
            </span>
            Include filtered lines
          </label>
        </div>

        {/* Change 41c: the index strip exists only while the mode is on. */}
        {f.by && <LocalIndex index={index} />}

        {phase === "idle" ? null : phase === "loading" ? (
          <div className="smeta" aria-live="polite">Searching…</div>
        ) : phase === "error" ? null : hits.length ? (
          <div className="smeta" aria-live="polite">
            <b>{total}</b> {total === 1 ? "result" : "results"} in <b>{recordings}</b>{" "}
            {recordings === 1 ? "recording" : "recordings"}
            {byMeaning > 0 && <> · <b>{byMeaning}</b> by meaning</>}
            {f.filtered ? " · includes hidden filler lines" : ""}
            <span className="right">{note}</span>
          </div>
        ) : null}

        <div className="sres" aria-busy={phase === "loading"}>
          {/* Change 41d: the callout sits above whatever word results exist. */}
          {showCallout && <IndexCallout index={index} onTurnOff={() => setMeaning(false)} />}
          {phase === "idle" ? (
            <BeforeTyping />
          ) : phase === "loading" ? (
            <Skeleton />
          ) : phase === "error" ? (
            <div className="serr" role="alert">
              <Icon name="alert" />
              <span>Couldn't search: {err}{/[.!?]$/.test(err ?? "") ? "" : "."}</span>
              <button type="button" className="btn sm" onClick={() => setRetry((n) => n + 1)}>Retry</button>
            </div>
          ) : !hits.length ? (
            <NoResults q={f.q.trim()} filtered={f.filtered} meaning={meaningAnswered} />
          ) : (
            <SearchResults
              hits={hits}
              query={f.q.trim()}
              expanded={expanded}
              busy={moreBusy}
              errors={moreErr}
              onShowMore={showMore}
            />
          )}
        </div>

        {phase === "ready" && cursor && (
          <div className="tfoot">
            <span aria-live="polite">Showing {hits.length} of {total} results</span>
            <button type="button" className="btn sm" onClick={more} disabled={paging}>
              {paging ? "Loading…" : "Show more results"}
            </button>
          </div>
        )}
      </section>
    </main>
  );
}
