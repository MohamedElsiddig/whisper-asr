import { useEffect, useMemo, useRef, useState } from "react";
import { api, urls } from "../api/client";
import { deletedListeners, removeJob, upsertJob, useStore } from "../api/store";
import type { Job, JobQuery, JobStatus } from "../api/types";
import { Icon } from "../components/Icons";
import { audioDeletedNote, fmtAudio, fmtDate, fmtSpeed, jobLanguage } from "../lib/format";
import { fetchPct } from "../lib/link";
import { hrefFor, navigate } from "../lib/router";

export type Range = "today" | "7d" | "30d" | "all";
export interface Filters {
  q: string;
  language: "" | "ar" | "en";
  status: "" | JobStatus;
  range: Range;
}

export function sinceFor(range: Range, now = new Date()): string | undefined {
  if (range === "all") return undefined;
  const d = new Date(now);
  if (range === "today") d.setHours(0, 0, 0, 0);
  else d.setDate(d.getDate() - (range === "7d" ? 7 : 30));
  return d.toISOString();
}

/** Maps the UI filters to GET /api/jobs query params. */
export function toQuery(f: Filters, cursor?: string, now?: Date): JobQuery {
  return { q: f.q.trim() || undefined, language: f.language || undefined, status: f.status || undefined, since: sinceFor(f.range, now), limit: 50, cursor };
}

export function toCsv(rows: Job[]): string {
  const esc = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const head = ["id", "created_at", "filename", "source", "audio_sec", "language", "worker", "status", "processing_sec", "speed_x", "segments", "error"];
  const lines = rows.map((j) => [j.id, j.created_at, j.filename, j.source, j.audio_sec, j.language ?? "", j.worker_label ?? "", j.status, j.processing_sec, j.speed_x, j.segment_count, j.error ?? ""].map(esc).join(","));
  return [head.join(","), ...lines].join("\n");
}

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

function RowMenu({ j, onDeleted }: { j: Job; onDeleted: () => void }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const f = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false);
    const k = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", f);
    document.addEventListener("keydown", k);
    ref.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    return () => {
      document.removeEventListener("mousedown", f);
      document.removeEventListener("keydown", k);
    };
  }, [open]);
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button type="button" className="iconbtn" aria-label={`More actions for ${j.filename}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <Icon name="more" />
      </button>
      {open && (
        <div className="menu" role="menu">
          {j.status === "done" &&
            (["srt", "vtt", "json"] as const).map((f) => (
              <a key={f} role="menuitem" href={urls.exportFile(j.id, f)} download onClick={() => setOpen(false)}>
                <Icon name="dl" />Download .{f}
              </a>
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
      )}
    </div>
  );
}

export function HistoryPage() {
  const [f, setF] = useState<Filters>({ q: "", language: "", status: "", range: "7d" });
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Job[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "error" | "more">("loading");
  const [err, setErr] = useState<string | null>(null);
  const live = useStore((s) => s.jobs);
  const retention = useStore((s) => s.settings?.audio_retention_days);
  const reqId = useRef(0);

  // job_deleted (DELETE elsewhere or transcript retention) drops the row.
  useEffect(() => {
    const f = (id: string) => setRows((x) => x.filter((r) => r.id !== id));
    deletedListeners.add(f);
    return () => {
      deletedListeners.delete(f);
    };
  }, []);

  // Debounce the search box.
  useEffect(() => {
    const t = setTimeout(() => setF((x) => (x.q === q ? x : { ...x, q })), 250);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    const id = ++reqId.current;
    setState("loading");
    api
      .jobs(toQuery(f))
      .then((r) => {
        if (id !== reqId.current) return;
        setRows(r.items);
        setCursor(r.next_cursor);
        setState("ready");
      })
      .catch((e) => {
        if (id !== reqId.current) return;
        setErr(e instanceof Error ? e.message : String(e));
        setState("error");
      });
  }, [f]);

  async function more() {
    if (!cursor) return;
    setState("more");
    try {
      const r = await api.jobs(toQuery(f, cursor));
      setRows((x) => [...x, ...r.items.filter((j) => !x.some((y) => y.id === j.id))]);
      setCursor(r.next_cursor);
    } finally {
      setState("ready");
    }
  }

  // Overlay live status from the event stream on the loaded rows.
  const view = useMemo(() => {
    const byId = new Map(live.map((j) => [j.id, j]));
    return rows.map((r) => byId.get(r.id) ?? r);
  }, [rows, live]);

  const setLang = (language: Filters["language"]) => setF((x) => ({ ...x, language }));

  return (
    <main className="page" id="p-history">
      <section className="card" aria-labelledby="h-hist">
        <div className="ch">
          <h2 id="h-hist">All jobs</h2>
          <span className="note left">newest first</span>
          {/* Change 35c (approved): History searches file names; this goes to the page that searches every line.
              Desktop only — on a phone the Search tab is one tap away (CSS hides it at ≤700 px). */}
          <a className="srchlink" href={hrefFor.search()}>
            <Icon name="search" />Search transcripts
          </a>
          <button type="button" className="btn sm" style={{ marginLeft: "auto" }} disabled={!view.length} onClick={() => download(`whisper-jobs-${new Date().toISOString().slice(0, 10)}.csv`, toCsv(view))}>
            <Icon name="dl" />Export CSV
          </button>
        </div>
        <div className="toolbar" role="search">
          <label className="field">
            <Icon name="search" />
            <span className="sr">Search files</span>
            <input type="search" placeholder="Search file names" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
          <div className="seg" role="group" aria-label="Language">
            {([["", "All"], ["ar", "Arabic"], ["en", "English"]] as const).map(([v, l]) => (
              <button key={v} type="button" aria-pressed={f.language === v} onClick={() => setLang(v)}>{l}</button>
            ))}
          </div>
          <select className="sel" aria-label="Status" value={f.status} onChange={(e) => setF((x) => ({ ...x, status: e.target.value as Filters["status"] }))}>
            <option value="">All statuses</option>
            <option value="done">ok</option>
            <option value="failed">failed</option>
            <option value="running">running</option>
            <option value="fetching">fetching</option>
            <option value="queued">queued</option>
            <option value="cancelled">cancelled</option>
          </select>
          <select className="sel" aria-label="Date range" value={f.range} onChange={(e) => setF((x) => ({ ...x, range: e.target.value as Range }))}>
            <option value="7d">Last 7 days</option>
            <option value="today">Today</option>
            <option value="30d">Last 30 days</option>
            <option value="all">All time</option>
          </select>
        </div>
        <div className="tw">
          <table className="dt" aria-busy={state === "loading"}>
            <thead>
              <tr><th>Date</th><th>File</th><th className="num">Duration</th><th>Language</th><th>Worker</th><th className="num">Speed</th><th>Status</th><th className="num"><span className="sr">Actions</span></th></tr>
            </thead>
            <tbody>
              {state === "loading" && !view.length ? (
                <tr><td colSpan={8} className="msg">Loading…</td></tr>
              ) : state === "error" ? (
                <tr><td colSpan={8} className="msg" role="alert">Couldn't load jobs: {err}</td></tr>
              ) : !view.length ? (
                <tr><td colSpan={8} className="msg">{f.q || f.language || f.status || f.range !== "all" ? "No jobs match these filters." : "No jobs yet. Transcribe something on the Transcribe page."}</td></tr>
              ) : (
                view.map((j) => (
                  <tr key={j.id}>
                    <td className="mono">{fmtDate(j.created_at)}</td>
                    <td className="wrap">
                      <div className="fcell"><a href={hrefFor.job(j.id)}><span>{j.filename}</span></a></div>
                      {!j.audio_available && j.status !== "failed" && j.status !== "fetching" && !(j.source === "link" && !j.audio_sec) && <small className="mnote">{audioDeletedNote(retention)}</small>}
                    </td>
                    <td className="num mono">{fmtAudio(j.audio_sec)}</td>
                    <td>{jobLanguage(j)}</td>
                    <td className="muted">{j.worker_label ?? "—"}</td>
                    <td className="num"><b>{j.status === "done" ? fmtSpeed(j.speed_x) : "—"}</b></td>
                    <td><StatusCell j={j} /></td>
                    <td>
                      <div className="rowacts">
                        {j.status === "fetching" ? (
                          <>
                            {/* Change 36: a stuck download is cancellable without opening the job */}
                            <button
                              type="button"
                              className="btn sm"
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
                            className="btn sm"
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
                        <RowMenu j={j} onDeleted={() => setRows((x) => x.filter((r) => r.id !== j.id))} />
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        <div className="tfoot">
          <span aria-live="polite">{state === "loading" ? "Loading…" : `Showing ${view.length} ${view.length === 1 ? "job" : "jobs"}${cursor ? " · more available" : ""}`}</span>
          {cursor && <button type="button" className="btn sm" onClick={more} disabled={state === "more"}>{state === "more" ? "Loading…" : "Load more"}</button>}
        </div>
      </section>
    </main>
  );
}
