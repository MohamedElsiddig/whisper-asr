import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useChange } from "../api/changes";
import { api } from "../api/client";
import { useStore } from "../api/store";
import type { Dictation, DictateInfo, DictationStyle } from "../api/types";
import { DictationEntry, type EntryCtx } from "../components/DictationEntry";
import { Icon } from "../components/Icons";
import { SysError } from "../components/SysStates";
import { linuxChord, macChord } from "../lib/dictate";
import {
  DEFAULT_DICTATION_FILTERS,
  DICTATION_CLIENTS,
  DICTATION_MODES,
  DICTATION_RANGES,
  DICTATION_STATUSES,
  dictationErrorText,
  dictationFiltered,
  dictationHref,
  dictationQuery,
  errorCode,
  mergeLive,
  isBusy,
  retranscribeChoices,
  type DictationFilters,
} from "../lib/dictations";
import { audioDeletedNote, plural } from "../lib/format";
import { modelWorker, turboArJobUsable, useWorkerModels } from "../lib/models";
import { machineNoun, useHostPlatform } from "../lib/platform";
import { hrefFor, parseHash, useRoute } from "../lib/router";

/** The search box waits this long after the last keystroke (History's debounce). */
export const DICTATION_SEARCH_MS = 250;
/** A take is re-transcribing and the live stream is down: read the list this often until it settles. */
export const DICTATION_BUSY_POLL_MS = 5000;

type Phase = "loading" | "ready" | "error";

/** `Right ⌥` / `⌃⌥D` / `Right Alt`: the dictate shortcut as the owner presses it, never the stored `RightAlt`. */
export function shortcutLabel(info: DictateInfo | null, hostMac: boolean, which: "dictate" | "edit" | "assistant" = "dictate"): string | null {
  const raw = info?.shortcuts?.[which];
  if (!raw) return null;
  const mac = info?.platform === "darwin" || (info?.platform !== "linux" && hostMac);
  return (mac ? macChord(raw) : linuxChord(raw)) || null;
}

const STYLES: readonly DictationStyle[] = ["light", "standard", "formal", "casual", "plain", "auto"];
const NO_MODELS: never[] = [];

/**
 * #72-1 option B (owner-approved 9 Nov): every dictation take on its own page, `#/dictation` — search (text + app),
 * Mac/Linux, time, status and mode, rows text-first that open in place, and Clear dictation history… with a red
 * confirm. New takes appear at the top through the `dictations` live topic (#69), without a highlight.
 */
export function DictationPage() {
  const route = useRoute();
  const [f, setF] = useState<DictationFilters>(() => ({ ...DEFAULT_DICTATION_FILTERS, ...(route.dictation ?? {}) }));
  const [q, setQ] = useState(f.q);
  const [items, setItems] = useState<Dictation[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [keep, setKeep] = useState(true);
  const [phase, setPhase] = useState<Phase>("loading");
  const [err, setErr] = useState<string | null>(null);
  const [more, setMore] = useState<"idle" | "busy" | "error">("idle");
  const [openId, setOpenId] = useState<string | null>(null);
  const [clearOpen, setClearOpen] = useState(false);
  const [clearBusy, setClearBusy] = useState(false);
  const [clearMsg, setClearMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [info, setInfo] = useState<DictateInfo | null>(null);
  const [total, setTotal] = useState<number | null>(null);
  /** #75: the Text model's name for Ask again's note — read once, only when an assistant entry is on screen. */
  const [textModel, setTextModel] = useState<string | null>(null);
  const tmRead = useRef(false);
  /** The first-page reads (filter change or live). Show more has its own counter (review W1). */
  const gen = useRef(0);
  const moreGen = useRef(0);
  /** The filters the list on screen belongs to: a Show more answer for older filters is dropped. */
  const shownFor = useRef<DictationFilters | null>(null);
  const cursorRef = useRef<string | null>(null);
  cursorRef.current = cursor;
  const itemsRef = useRef<Dictation[]>([]);
  itemsRef.current = items;
  const clearBtn = useRef<HTMLButtonElement>(null);

  const platform = useHostPlatform();
  const settings = useStore((s) => s.settings);
  const workers = useStore((s) => s.workers);
  const live = useStore((s) => s.live);
  const health = useStore((s) => s.health);
  const workerList = useWorkerModels();
  // Without the worker's health the list is a guess (Cohere missing, Turbo "not downloaded"): grey nothing out, the backend checks.
  const models = health ? workerList : NO_MODELS;

  // ---- the list: the first page on every filter change (the skeleton only when there is nothing to show yet)
  const load = useCallback(
    async (opts: { quiet?: boolean } = {}) => {
      const id = ++gen.current;
      if (!opts.quiet) setPhase("loading");
      try {
        const r = await api.dictations(dictationQuery(f));
        if (id !== gen.current) return;
        const page = Array.isArray(r.items) ? r.items : [];
        const next = r.next_cursor ?? null;
        if (opts.quiet && shownFor.current === f) {
          // review S2: merge into the rows already paged in; their cursor stays
          const m = mergeLive(itemsRef.current, cursorRef.current, page, next);
          setItems(m.items);
          setCursor(m.cursor);
        } else {
          shownFor.current = f;
          moreGen.current++; // a new list: a Show more still in flight belongs to the old one
          setMore("idle");
          setItems(page);
          setCursor(next);
        }
        setTotal(typeof r.total === "number" ? r.total : null);
        setKeep(r.keep_history !== false);
        setErr(null);
        setPhase("ready");
      } catch (e) {
        if (id !== gen.current) return;
        setErr(e instanceof Error ? e.message : String(e));
        setPhase("error");
      }
    },
    [f],
  );

  useEffect(() => {
    void load();
  }, [load]);

  // #69: a new take, a step, a re-run or a delete anywhere shows here without a reload (no highlight, owner #69).
  useChange(["dictations", "assistant"], () => load({ quiet: true }));
  // the empty state names the real shortcut, and the "Clean up again" tick follows the dictation clean-up setting
  const readInfo = useCallback(() => {
    if (platform !== "darwin" && platform !== "linux") return;
    api
      .dictate()
      .then((r) => setInfo(r && typeof r === "object" && "shortcuts" in r ? r : null))
      .catch(() => setInfo(null));
  }, [platform]);
  useEffect(() => readInfo(), [readInfo]);
  useChange("dictate", readInfo);

  // A re-transcribe runs for a few seconds; the topic says when it lands. Without the stream, read until it settles.
  const anyBusy = items.some(isBusy);
  useEffect(() => {
    if (!anyBusy || live === "open") return;
    const t = setInterval(() => void load({ quiet: true }), DICTATION_BUSY_POLL_MS);
    return () => clearInterval(t);
  }, [anyBusy, live, load]);

  // ---- URL ⇄ filters (History's pattern: the box is debounced, the URL is replaced, a new deep link replaces it)
  useEffect(() => {
    const t = setTimeout(() => setF((x) => (x.q === q ? x : { ...x, q })), DICTATION_SEARCH_MS);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    const href = dictationHref(f);
    if (location.hash !== href) history.replaceState(null, "", href);
  }, [f]);
  useEffect(() => {
    const onHash = () => {
      const r = parseHash(location.hash);
      if (r.page !== "dictation") return;
      const next = { ...DEFAULT_DICTATION_FILTERS, ...(r.dictation ?? {}) };
      setF((x) => (dictationHref(x) === dictationHref(next) ? x : next));
      setQ((x) => (x === next.q ? x : next.q));
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  async function loadMore() {
    if (!cursor || more === "busy") return;
    const id = ++moreGen.current;
    const forF = shownFor.current;
    setMore("busy");
    try {
      const r = await api.dictations(dictationQuery(f, cursor));
      // review W1: a live refetch in between does not drop this page; only a new filter set (or a newer Show more) does
      if (id !== moreGen.current || forF !== shownFor.current) return;
      setItems((x) => [...x, ...(r.items ?? []).filter((n) => !x.some((o) => o.id === n.id))]);
      setCursor(r.next_cursor ?? null);
      if (typeof r.total === "number") setTotal(r.total);
      setMore("idle");
    } catch {
      if (id === moreGen.current) setMore("error");
    }
  }

  const clearFilters = () => {
    setQ("");
    setF(DEFAULT_DICTATION_FILTERS);
  };

  // ---- Clear dictation history…
  const closeClear = () => {
    setClearOpen(false);
    clearBtn.current?.focus();
  };
  async function clearAll() {
    setClearBusy(true);
    setClearMsg(null);
    try {
      const r = await api.clearDictations();
      setClearOpen(false);
      setOpenId(null);
      setClearMsg({ ok: true, text: `Deleted ${plural(r?.deleted ?? 0, "dictation")}.` });
      void load({ quiet: true });
      clearBtn.current?.focus();
    } catch (e) {
      const code = errorCode(e);
      setClearMsg({
        ok: false,
        text: code === "running" ? "Wait for the running re-transcription, then try again." : dictationErrorText(code, `Couldn't clear: ${e instanceof Error ? e.message : String(e)}`),
      });
    } finally {
      setClearBusy(false);
    }
  }
  useEffect(() => {
    if (!clearMsg?.ok) return;
    const t = setTimeout(() => setClearMsg(null), 6000);
    return () => clearTimeout(t);
  }, [clearMsg]);

  const hasAsk = items.some((d) => d.mode === "assistant");
  useEffect(() => {
    if (!hasAsk || tmRead.current) return;
    tmRead.current = true;
    let live = true;
    Promise.resolve()
      .then(() => api.textModel())
      .then((r) => live && setTextModel(typeof r?.model === "string" && r.model.trim() ? r.model.trim() : null))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [hasAsk]);

  // ---- what every row shares (stable while nothing it depends on changes)
  const worker = modelWorker(workers);
  const turboAr = turboArJobUsable(worker);
  const days = settings?.audio_retention_days;
  const infoStyle = info?.cleanup && info.cleanup.mode !== "off" && (STYLES as readonly string[]).includes(info.cleanup.style) ? info.cleanup.style : null;
  const now = useMemo(() => new Date(), [items]);
  const ctx = useMemo<EntryCtx>(
    () => ({
      mac: platform !== "linux",
      audioNote: audioDeletedNote(days),
      choices: (d) => retranscribeChoices(d, models, turboAr),
      cleanupStyle: infoStyle,
      workerName: worker?.name ?? machineNoun(platform),
      now,
      textModel,
    }),
    [platform, days, models, turboAr, infoStyle, worker?.name, now, textModel],
  );

  const update = useCallback((d: Dictation) => setItems((x) => x.map((o) => (o.id === d.id ? d : o))), []);
  const removed = useCallback((id: string) => {
    setItems((x) => x.filter((o) => o.id !== id));
    setOpenId((o) => (o === id ? null : o));
  }, []);

  const filtered = dictationFiltered(f);
  const key = shortcutLabel(info, platform !== "linux");
  const settingsLink = (
    <a className="btn" href={hrefFor.systemSection("dictation")}>Open Dictation settings</a>
  );
  // the backend's `total` counts every entry whatever the filters; an older backend: only when the list is all of them
  const knownTotal = total ?? (!cursor && !filtered ? items.length : null);

  let body: ReactNode;
  if (phase === "loading" && !items.length) {
    body = (
      <div aria-busy="true">
        <span className="sr">Loading dictations…</span>
        {[0, 1, 2, 3].map((i) => (
          <div className="dk-sk" key={i} aria-hidden="true">
            <div className="skel" style={{ width: 70 }} />
            <div className="skel" style={{ width: `${70 - i * 9}%` }} />
            <div className="skel" style={{ width: 120 }} />
            <div className="skel" style={{ width: 110 }} />
          </div>
        ))}
      </div>
    );
  } else if (phase === "error" && !items.length) {
    body = (
      <SysError onRetry={() => void load()}>
        Couldn&apos;t load dictations: {err}{/[.!?]$/.test(err ?? "") ? "" : "."}
      </SysError>
    );
  } else if (!items.length && f.mode === "edit" && !dictationFiltered({ ...f, mode: "" })) {
    // #74 §3.4: Mode = Edit and no edits yet — say how to make one, with the real key (never the stored spelling)
    const editKey = shortcutLabel(info, platform !== "linux", "edit");
    body = (
      <div className="sempty">
        <div className="ic"><Icon name="pencil" /></div>
        <h3>No edits yet</h3>
        <p>
          Select some text in any app, press {editKey ? <b>{editKey}</b> : "your Edit selection shortcut"} and say how to change it — “make it formal”, “shorter”, “translate to Arabic”.
        </p>
        <button type="button" className="btn" onClick={clearFilters}>Clear filters</button>
      </div>
    );
  } else if (!items.length && f.mode === "assistant" && !dictationFiltered({ ...f, mode: "" })) {
    // #75 §3.3: Mode = Assistant and no questions yet — say how to ask one, with the real key
    const askKey = shortcutLabel(info, platform !== "linux", "assistant");
    body = (
      <div className="sempty">
        <div className="ic"><Icon name="ask" /></div>
        <h3>No questions yet</h3>
        <p>
          Press {askKey ? <b>{askKey}</b> : "your Ask assistant shortcut"} and ask about your recordings — “summarise my last recording”, “what did we say about the budget?”,{" "}
          <bdi dir="rtl" className="dk-nowrap">«لخّص آخر تسجيل»</bdi>.
        </p>
        <button type="button" className="btn" onClick={clearFilters}>Clear filters</button>
      </div>
    );
  } else if (!items.length && filtered) {
    body = (
      <div className="sempty">
        <div className="ic"><Icon name="search" /></div>
        <h3>No dictations match</h3>
        <p>Try another word, or widen the filters.</p>
        <button type="button" className="btn" onClick={clearFilters}>Clear filters</button>
      </div>
    );
  } else if (!items.length && !keep) {
    body = (
      <div className="sempty">
        <div className="ic"><Icon name="mic" /></div>
        <h3>Dictation history is off</h3>
        <p>New takes aren&apos;t kept. Turn on <b>Keep dictation history</b> in System → Dictation.</p>
        {settingsLink}
      </div>
    );
  } else if (!items.length) {
    body = (
      <div className="sempty">
        <div className="ic"><Icon name="mic" /></div>
        <h3>No dictations yet</h3>
        <p>
          {key ? <>Press <b>{key}</b> and speak.</> : "Press your dictation shortcut and speak."} Every take is kept here — even when clean-up or paste fails.
        </p>
        {settingsLink}
      </div>
    );
  } else {
    body = (
      <>
        {phase === "error" && (
          <SysError onRetry={() => void load({ quiet: true })}>
            Couldn&apos;t refresh dictations: {err}{/[.!?]$/.test(err ?? "") ? "" : "."}
          </SysError>
        )}
        <ul className="dk-list" aria-label="Dictations" aria-busy={phase === "loading" || undefined}>
          {items.map((d) => (
            <DictationEntry
              key={d.id}
              d={d}
              open={openId === d.id}
              onToggle={(o) => setOpenId(o ? d.id : null)}
              onUpdate={update}
              onDeleted={removed}
              ctx={ctx}
            />
          ))}
        </ul>
        <div className="dk-foot">
          <span aria-live="polite">Showing {plural(items.length, "dictation")}{cursor ? " · more below" : ""}</span>
          <span>
            Kept by <a href={hrefFor.systemSection("retention")}>Storage &amp; access → Retention</a>
            {days === 0 ? " (audio removed after transcription)" : days != null ? ` (audio ${plural(days, "day")})` : ""}
          </span>
          {more === "error" && <span className="msg bad" role="alert">Couldn&apos;t load more.</span>}
          {cursor && (
            <button type="button" className="btn sm" disabled={more === "busy"} onClick={() => void loadMore()}>
              {more === "busy" ? "Loading…" : more === "error" ? "Try again" : "Show more"}
            </button>
          )}
        </div>
      </>
    );
  }

  return (
    <main className="page" id="p-dictation">
      <section className="card srch dkh" aria-labelledby="h-dicth">
        <div className="ch">
          <h2 id="h-dicth">Dictation history</h2>
          <span className="note left">newest first · kept even when a step fails</span>
          <span className="end">
            <button
              ref={clearBtn}
              type="button"
              className="btn sm ghost danger"
              aria-expanded={clearOpen}
              aria-controls={clearOpen ? "dk-clear" : undefined}
              disabled={!items.length && !filtered && !clearOpen}
              onClick={() => (clearOpen ? closeClear() : (setClearMsg(null), setClearOpen(true)))}
            >
              Clear dictation history…
            </button>
          </span>
        </div>
        {clearOpen && (
          <div
            className="confirm"
            id="dk-clear"
            role="alertdialog"
            aria-labelledby="dk-clear-t"
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                e.stopPropagation();
                closeClear();
              }
            }}
          >
            <p id="dk-clear-t">
              <b>{knownTotal != null ? `Delete all ${plural(knownTotal, "dictation")}?` : "Delete every dictation?"}</b>{" "}
              Their text and audio are deleted for good. Recordings, Live and other transcripts stay.
            </p>
            <div className="cbtns">
              <button type="button" className="btn sm" autoFocus onClick={closeClear}>Cancel</button>
              <button type="button" className="btn sm dangerfill" disabled={clearBusy} onClick={() => void clearAll()}>
                {clearBusy ? "Deleting…" : "Delete all"}
              </button>
            </div>
          </div>
        )}
        {clearMsg && (
          <div className={clearMsg.ok ? "dk-off" : "serr"} role={clearMsg.ok ? "status" : "alert"}>
            <span>{clearMsg.text}</span>
          </div>
        )}
        <div className="sbar" role="search">
          <div className="sfield">
            <Icon name="search" />
            <input
              type="search"
              aria-label="Search dictations"
              placeholder="Search what you said and app names"
              maxLength={200}
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            {q && (
              <button type="button" className="iconbtn clr" aria-label="Clear search" onClick={() => { setQ(""); setF((x) => ({ ...x, q: "" })); }}>
                <Icon name="x" />
              </button>
            )}
          </div>
        </div>
        <div className="sfilt">
          <div className="seg sm" role="group" aria-label="Device">
            {DICTATION_CLIENTS.map((c) => (
              <button key={c.value} type="button" aria-pressed={f.client === c.value} onClick={() => setF((x) => ({ ...x, client: c.value }))}>
                {c.label}
              </button>
            ))}
          </div>
          <select className="sel" aria-label="Time" value={f.range} onChange={(e) => setF((x) => ({ ...x, range: e.target.value as DictationFilters["range"] }))}>
            {DICTATION_RANGES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
          <select className="sel" aria-label="Status" value={f.status} onChange={(e) => setF((x) => ({ ...x, status: e.target.value as DictationFilters["status"] }))}>
            {DICTATION_STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          <select className="sel" aria-label="Mode" value={f.mode} onChange={(e) => setF((x) => ({ ...x, mode: e.target.value as DictationFilters["mode"] }))}>
            {DICTATION_MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
          </select>
          {filtered && <button type="button" className="clr" onClick={clearFilters}>Clear</button>}
        </div>
        {!keep && items.length > 0 && (
          <div className="dk-off" role="note">
            <Icon name="alert" />
            <span>Dictation history is off — new takes aren&apos;t kept. The ones below stay until you clear them.</span>
            <a href={hrefFor.systemSection("dictation")}>Turn it on</a>
          </div>
        )}
        {body}
      </section>
    </main>
  );
}
