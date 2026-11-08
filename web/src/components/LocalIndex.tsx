/**
 * P3.8 · S7 (change 41c/41d, approved): the Local index strip, its `Details ⌄` drawer, and the
 * "no index yet" callout.
 *
 * The Search page owns one `useLocalIndex(enabled)` and renders both parts from it: the strip sits
 * between the filters and the count line, the callout above whatever word results exist (decision 41d
 * — the page never dead-ends). The hook polls `/api/index/status` only while a build runs and only
 * while the mode is on (turning the mode off hides the strip but never cancels the build).
 */
import { useChange } from "../api/changes";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { IndexState, IndexStatus } from "../api/types";
import { fmtBytes, fmtDate, fmtLeft, plural, relTime } from "../lib/format";
import { INDEX_POLL_MS, estimateEta, modelSize, normaliseIndexStatus, progressPct } from "../lib/localIndex";
import { Icon } from "./Icons";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

type Action = "build" | "rebuild" | "stop" | "delete";

export interface LocalIndexApi {
  /** null until the first status answer (the strip renders nothing rather than a fake zero). */
  status: IndexStatus | null;
  /** The status request failed: the strip says so and offers Retry instead of lying. */
  loadErr: string | null;
  /** The build/rebuild/stop/delete request in flight. */
  busy: Action | null;
  /** The last action's own error ("Couldn't update the index: …"). */
  actErr: string | null;
  /** Incremental build (the callout's Build index, the error strip's Retry). */
  build: () => void;
  /** Full rebuild (the drawer's Rebuild index). */
  rebuild: () => void;
  stop: () => void;
  remove: () => void;
  reload: () => void;
}

/** One status request + polling + the three actions, for one Search page. */
export function useLocalIndex(enabled: boolean): LocalIndexApi {
  const [status, setStatus] = useState<IndexStatus | null>(null);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [busy, setBusy] = useState<Action | null>(null);
  const [actErr, setActErr] = useState<string | null>(null);
  const alive = useRef(true);
  /** The previous poll, for the "about 2 min left" estimate. */
  const lastPoll = useRef<{ done: number; at: number } | null>(null);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  /** Normalise, then add the estimated time left (the backend's own `eta_sec` wins). */
  const absorb = useCallback((raw: unknown, base: IndexStatus | null = null): IndexStatus => {
    const next = normaliseIndexStatus(raw, base);
    if (next.state === "building") {
      const now = Date.now();
      next.eta_sec = estimateEta(next, lastPoll.current, now);
      lastPoll.current = { done: next.done, at: now };
    } else {
      lastPoll.current = null;
    }
    return next;
  }, []);

  const reload = useCallback(() => {
    api
      .indexStatus()
      .then((raw) => {
        if (!alive.current) return;
        setStatus((prev) => absorb(raw, prev));
        setLoadErr(null);
      })
      .catch((e) => {
        if (!alive.current) return;
        setLoadErr(msg(e));
      });
  }, [absorb]);

  useEffect(() => {
    if (!enabled) return;
    reload();
  }, [enabled, reload]);

  // 2 s only while this page sees a build (its own or one it was told about): the progress poll stays. #69: the
  // old 15 s idle poll became the `search_index` event (a build started or ended, here or in another tab).
  // Hidden tabs do not poll.
  useEffect(() => {
    if (!enabled || status?.state !== "building") return;
    const t = setInterval(() => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      reload();
    }, INDEX_POLL_MS);
    return () => clearInterval(t);
  }, [enabled, status?.state, reload]);
  useChange("search_index", reload, { enabled });

  // Coming back to the tab asks once, so the strip is never stale after a background build.
  useEffect(() => {
    if (!enabled) return;
    const onVisible = () => {
      if (document.visibilityState === "visible") reload();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [enabled, reload]);

  const run = useCallback(
    (kind: Action, fn: () => Promise<unknown>) => {
      if (busy) return;
      setBusy(kind);
      setActErr(null);
      // The backend answers 409 until the app-wide switch is on (`search_semantic`, off by default).
      // Pressing Build/Rebuild is the owner's opt-in and nothing leaves the machine, so turn it on first;
      // the Settings page can turn it off again.
      const start = status?.enabled === false && (kind === "build" || kind === "rebuild")
        ? api.saveSettings({ search_semantic: true }).then(fn)
        : fn();
      start
        .then((raw) => {
          if (!alive.current) return;
          if (kind === "delete") {
            // 204: the vectors are gone. Keep the recording count — the callout still needs it.
            setStatus((prev) => ({
              ...(prev ?? normaliseIndexStatus({})),
              state: "none",
              recordings: 0,
              paragraphs: 0,
              bytes: 0,
              built_at: null,
              progress: 0,
              done: 0,
              eta_sec: null,
              error: null,
            }));
            lastPoll.current = null;
          } else {
            setStatus((prev) => {
              const next = absorb(raw, prev);
              const r = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : null;
              // `202 {started, state}` carries no counters: a fresh build starts at zero (the next poll
              // brings the real done/total) instead of showing the old index's 100%.
              const partial = !r || (typeof r.progress !== "number" && typeof r.done !== "number" && !r.building);
              if (next.state === "building" && partial) {
                next.done = 0;
                next.progress = 0;
                if (kind === "rebuild") next.paragraphs = 0;
              }
              return next;
            });
            // Change 41 review: one status read after every action, so a partial `202 {started, state}`
            // (and a build that finished immediately) lands on the strip without waiting for a poll.
            reload();
          }
        })
        .catch((e) => {
          if (alive.current) setActErr(msg(e));
        })
        .finally(() => {
          if (alive.current) setBusy(null);
        });
    },
    [absorb, busy, status?.enabled, reload],
  );

  return {
    status,
    loadErr,
    busy,
    actErr,
    build: () => run("build", api.buildIndex),
    rebuild: () => run("rebuild", api.rebuildIndex),
    stop: () => run("stop", api.stopIndex),
    remove: () => run("delete", api.deleteIndex),
    reload,
  };
}

// ---------------------------------------------------------------- the strip (41c)
function Dot({ kind }: { kind: "ok" | "busy" | "bad" }) {
  return <span className={`dot ${kind}`} aria-hidden="true" />;
}

function Drawer({ status, busy, onRebuild, onDelete }: {
  status: IndexStatus;
  busy: Action | null;
  onRebuild: () => void;
  onDelete: () => void;
}) {
  const model = status.model ?? "local model";
  return (
    <div className="idxpanel" id="idxpanel">
      <div className="row"><span>Built</span><b>{status.built_at ? `${fmtDate(status.built_at)} · ${relTime(status.built_at)}` : "—"}</b></div>
      <div className="row"><span>Indexed</span><b>{plural(status.recordings, "recording")} · {status.paragraphs.toLocaleString("en-US")} {status.paragraphs === 1 ? "paragraph" : "paragraphs"}</b></div>
      <div className="row"><span>Size</span><b>{fmtBytes(status.bytes)}</b></div>
      {/* Change 41 review: the model is baked into the image (~240 MB), never downloaded by the container. */}
      <div className="row"><span>Model</span><b>{model} · {modelSize(status.model_bytes)} shipped with the app</b></div>
      <p className="priv">Nothing leaves this machine — the text is embedded here and the vectors stay in the local database.</p>
      <div className="acts">
        <button type="button" className="btn sm" onClick={onRebuild} disabled={busy != null}>
          {busy === "rebuild" ? "Rebuilding…" : "Rebuild index"}
        </button>
        <button type="button" className="btn sm danger" onClick={onDelete} disabled={busy != null}>
          {busy === "delete" ? "Deleting…" : "Delete index"}
        </button>
      </div>
    </div>
  );
}

/** Only a state change is announced; the percentage changing every 2 s must not speak. */
const ANNOUNCE: Record<IndexState, string> = {
  none: "The local index was deleted.",
  building: "Building the local index.",
  ready: "The local index is ready.",
  error: "", // the error strip is role="alert" and announces its own sentence
};

/** The one-line status strip. Renders nothing for `none` — that state has the callout instead. */
export function LocalIndex({ index }: { index: LocalIndexApi }) {
  const [open, setOpen] = useState(false);
  // Change 41 review: the live region says only what changed, not the progress number every poll.
  const [announcement, setAnnouncement] = useState("");
  const seen = useRef<IndexState | null>(null);
  const s = index.status;
  const state = s?.state ?? null;

  useEffect(() => {
    if (state == null) return;
    if (seen.current == null) {
      seen.current = state; // the first answer is the page's starting point, not an event
      return;
    }
    if (seen.current === state) return;
    seen.current = state;
    setAnnouncement(ANNOUNCE[state]);
  }, [state]);

  const live = <span className="sr" role="status" aria-live="polite">{announcement}</span>;

  if (!s) {
    return (
      <>
        {live}
        {index.loadErr ? (
          <div className="idxbox">
            <div className="idx err" role="alert">
              <Dot kind="bad" />
              <span>Couldn't read the index status.</span>
              <span className="iright"><button type="button" className="idx-more" onClick={index.reload}>Retry</button></span>
            </div>
          </div>
        ) : null}
      </>
    );
  }

  if (s.state === "none") return <>{live}</>;

  if (s.state === "error") {
    const sentence = s.error ? ` — ${s.error.replace(/[.\s]+$/, "")}` : "";
    return (
      <>
        {live}
        <div className="idxbox">
          <div className="idx err" role="alert">
            <Dot kind="bad" />
            <span>Couldn't build the index{sentence}.</span>
            <span className="iright">
              <button type="button" className="idx-more" onClick={index.build} disabled={index.busy != null}>
                {index.busy === "build" ? "Starting…" : "Retry"}
              </button>
            </span>
          </div>
        </div>
      </>
    );
  }

  if (s.state === "building") {
    const pct = progressPct(s);
    return (
      <>
        {live}
        <div className="idxbox">
          <div className="idx">
            <Dot kind="busy" />
            <span>
              <b>Building index</b> · {pct}% · {s.done} of {s.total} recordings
            </span>
            {s.eta_sec != null && <span className="iright ihint">about {fmtLeft(s.eta_sec)}</span>}
            <button type="button" className="idx-more" onClick={index.stop} disabled={index.busy != null}>
              {index.busy === "stop" ? "Stopping…" : "Stop"}
            </button>
            <span className="pbar" aria-hidden="true"><i style={{ width: `${pct}%` }} /></span>
          </div>
          {index.actErr && <div className="idx-acterr" role="alert">Couldn't update the index: {index.actErr}.</div>}
        </div>
      </>
    );
  }

  // ready
  return (
    <>
      {live}
      <div className="idxbox">
        <div className="idx">
          <Dot kind="ok" />
          <span>
            <b>Local index</b> · {plural(s.recordings, "recording")} · {fmtBytes(s.bytes)}
          </span>
          {s.built_at && <span className="iright ihint">built {relTime(s.built_at)}</span>}
          <button
            type="button"
            className="idx-more"
            aria-expanded={open}
            aria-controls={open ? "idxpanel" : undefined}
            onClick={() => setOpen((v) => !v)}
          >
            Details <Icon name="chev" />
          </button>
        </div>
        {open && (
          <Drawer
            status={s}
            busy={index.busy}
            onRebuild={index.rebuild}
            onDelete={() => {
              setOpen(false);
              index.remove();
            }}
          />
        )}
        {index.actErr && <div className="idx-acterr" role="alert">Couldn't update the index: {index.actErr}.</div>}
      </div>
    </>
  );
}

/**
 * Decision 41d: the mode is on and no index exists yet. `Build index` starts the job; `Turn off` is the
 * one-click way back. The numbers are the backend's (recordings to index, size, time); the last lines state
 * the baked model (no runtime download) and, when the app-wide switch is still off, that Build turns it on.
 */
export function IndexCallout({ index, onTurnOff }: { index: LocalIndexApi; onTurnOff: () => void }) {
  const s = index.status;
  const bits: string[] = [];
  const n = s?.total || s?.recordings || 0;
  if (n > 0) bits.push(plural(n, "recording"));
  if (s?.eta_sec != null) bits.push(`about ${fmtLeft(s.eta_sec).replace(/ left$/, "")}`);
  if (s?.bytes) bits.push(fmtBytes(s.bytes));
  const size = bits.length ? ` — ${bits.join(", ")}` : "";
  return (
    <div className="sneed">
      <div className="ic"><Icon name="spark" /></div>
      <h3>Search by meaning needs a local index</h3>
      <p>It reads your transcripts once and stores a small vector for each paragraph{size}.</p>
      <div className="acts">
        <button type="button" className="btn primary" onClick={index.build} disabled={index.busy != null}>
          {index.busy === "build" ? "Starting…" : "Build index"}
        </button>
        <button type="button" className="btn" onClick={onTurnOff}>Turn off</button>
      </div>
      {index.actErr && <p className="sneed-err" role="alert">Couldn't start the index: {index.actErr}.</p>}
      <p className="hint2">Nothing leaves this machine.</p>
      {/* Change 41 review: the model is baked into the app image — the container never downloads it. */}
      <p className="hint2">
        The embedding model ({modelSize(s?.model_bytes)}) ships with the app — nothing is downloaded at run time.
      </p>
      {s?.enabled === false && (
        <p className="hint2">Build index also turns on meaning search for this app.</p>
      )}
    </div>
  );
}
