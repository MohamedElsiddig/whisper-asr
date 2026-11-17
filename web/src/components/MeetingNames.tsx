import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import { loadDetail } from "../api/store";
import type { JobDetail, NameRow, NamesProposal } from "../api/types";
import { plural } from "../lib/format";
import { codeOf, importError, lineUp, namesToApply } from "../lib/meetings";
import { Icon } from "./Icons";
import { NameChip } from "./Speakers";
import { SysError } from "./SysStates";

/**
 * P5 S7 · #80-12 (approved) + #80-11 A (owner, 11 Nov): one strip under the Transcript toolbar. No file yet → Import
 * transcript…; a file → the names review (speaker → name · confidence, Apply N names through P4's rename, Undo); a
 * recording without P4 speakers → a `likely <name>` hint on each Others line (`hints`, drawn by the transcript).
 * Data: `POST …/meeting/transcript-file`, `GET …/meeting/names`, `POST …/meeting/names/apply`.
 */
type Box = null | "choose" | "found" | { code: string | null; message: string };
type Applied = { speaker_key: string; name: string | null; previous_label: string | null }[];
const MAX = 10 * 1024 * 1024;
const list = (xs: string[]) => (xs.length > 1 ? `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}` : xs[0] ?? "");

function conf(r: NameRow, first: boolean) {
  if (r.speaker_key === "you") return "your mic channel";
  const pct = (n: number) => `${Math.round(n * 100)} %`;
  if (r.confidence === "high") return <><b className="hi">Sure</b> · {pct(r.share ?? 0)}{first && " of their time"}</>;
  if (r.confidence === "unsure") return <><b className="un">Not sure</b> · {r.candidates.map((c) => `${c.name} ${pct(c.share)}`).join(", ")} — pick or leave unnamed</>;
  return "no lines lined up with the file";
}

export function useMeetingNames(job: JobDetail) {
  const uid = useId();
  const on = !!job.meeting;
  const [p, setP] = useState<NamesProposal | null | undefined>(undefined);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [box, setBox] = useState<Box>(null);
  const [file, setFile] = useState<string | null>(null);
  const [picks, setPicks] = useState<Record<string, string>>({});
  const [applied, setApplied] = useState<Applied | null>(null);
  const [review, setReview] = useState(false);
  const [hidden, setHidden] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [say, setSay] = useState("");
  const fileIn = useRef<HTMLInputElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  const later = (sel: string) => setTimeout(() => strip.current?.querySelector<HTMLElement>(sel)?.focus());

  const take = (x: NamesProposal | null) => {
    setP(x);
    setPicks(Object.fromEntries((x?.mapping ?? []).map((r) => [r.speaker_key, r.name ?? ""])));
  };
  const seq = useRef(0); // only the newest read lands (job id change, overlapping reads)
  const load = useCallback(async () => {
    const n = ++seq.current;
    setLoadErr(null);
    try {
      const x = await api.meeting.names(job.id);
      if (n === seq.current) take(x);
    } catch (e) {
      if (n !== seq.current) return;
      const c = codeOf(e);
      if (c === "no_transcript" || c === "meeting_not_found") take(null);
      else setLoadErr(e instanceof Error ? e.message : String(e));
    }
  }, [job.id]);
  useEffect(() => {
    if (on) void load();
  }, [on, load]);

  async function upload(f: File | undefined) {
    if (!f || busy) return;
    setFile(f.name);
    if (f.size > MAX) return setBox({ code: "upload_refused", message: "" });
    setBusy(true);
    setBox("choose");
    try {
      const x = await api.meeting.transcriptFile(job.id, f);
      take(x);
      setApplied(null);
      setHidden(false);
      setReview(true);
      setBox("found");
      setSay(`${f.name}: ${plural(x.names.length, "name")} found, ${lineUp(x).short}.`);
    } catch (e) {
      setBox({ code: codeOf(e), message: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  }
  const closeBox = () => {
    setBox(null);
    later(p ? "button, select" : ".p80-imp");
  };

  async function write(rows: { speaker_key: string; name: string | null }[], undo: boolean) {
    setBusy(true);
    setErr(null);
    try {
      const r = await api.meeting.applyNames(job.id, rows);
      setApplied(undo ? null : r.applied);
      if (undo) setReview(true);
      setSay(undo ? "Names undone." : `${plural(r.applied.length, "name")} applied.`);
      await loadDetail(job.id);
      later(undo ? ".btn.primary" : ".p80-undo");
    } catch (e) {
      setErr(codeOf(e) === "speakers_missing" ? "This recording has no speakers to name yet." : e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const hints = useMemo(() => (on && p && !p.mapping.length && p.lines.length && !hidden ? Object.fromEntries(p.lines.map((l) => [l.idx, l.name])) : undefined), [on, p, hidden]);
  if (!on) return { strip: null, hints };

  const input = (
    <input ref={fileIn} type="file" accept=".vtt,.docx,.txt" hidden onChange={(e) => { void upload(e.target.files?.[0]); e.target.value = ""; }} />
  );
  const choose = () => fileIn.current?.click();
  const live = <p className="sr" aria-live="polite">{say}</p>;
  const errLine = err && <p className="p80-err" role="alert">{err}</p>;
  const byKey = Object.fromEntries((job.speakers_list ?? []).map((s) => [s.key, s]));

  let body: React.ReactNode = null;
  if (box) {
    const bad = typeof box === "object";
    body = (
      <div className={`p80-box${box === "found" ? " ok" : bad ? " warn" : ""}`} role="group" aria-labelledby={`${uid}-h`} onKeyDown={(e) => e.key === "Escape" && closeBox()}>
        <div className="p80-row p80-mh">
          <h3 id={`${uid}-h`}><Icon name="doc" />Import the meeting's transcript</h3>
          <span className="end"><button type="button" className="btn sm ghost" onClick={closeBox}>Close</button></span>
        </div>
        {box === "choose" && (
          <>
            <div className="p80-drop" onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void upload(e.dataTransfer.files[0]); }}>
              {busy ? <span role="status">Reading {file}…</span> : <><b>Drop a file here</b> or <button type="button" className="p80-lnk" onClick={choose} autoFocus>choose one</button></>}
              <div className="sub">Teams .vtt or .docx · Google Meet transcript saved as .txt or .docx · up to 10 MB</div>
            </div>
            <p className="p80-note">The file only adds names and times. Your Whisper transcript stays the transcript.</p>
          </>
        )}
        {box === "found" && p && (
          <>
            <p><b className="p80-fn">{file}</b> · {plural(p.entries, "line")} · {plural(p.names.length, "name")}: {p.names.join(", ")}</p>
            <p className="p80-note">{lineUp(p).long}</p>
            <div className="p80-row p80-note">
              <button type="button" className="btn sm primary" autoFocus onClick={() => { setBox(null); later("select, button"); }}>Review names</button>
            </div>
          </>
        )}
        {bad && (
          <>
            <p role="alert"><b className="p80-fn">{file}</b> {importError(box.code, box.message)}</p>
            <p className="p80-note">Use the transcript file from Teams (Download → .vtt) or the Meet transcript document.</p>
            <div className="p80-row p80-note"><button type="button" className="btn sm" autoFocus onClick={choose}>Choose another file</button></div>
          </>
        )}
      </div>
    );
  } else if (loadErr) {
    body = <div className="p80-tstrip"><SysError onRetry={() => void load()}>Couldn't read the meeting's names. {loadErr}</SysError></div>;
  } else if (p === null) {
    body = (
      <div className="p80-tstrip">
        <Icon name="doc" />
        <span>Have the meeting's own transcript (Teams or Meet)? It puts real names on the lines.</span>
        <span className="end"><button type="button" className="btn sm p80-imp" onClick={() => setBox("choose")}>Import transcript…</button></span>
      </div>
    );
  } else if (p && !hidden) {
    const todo = namesToApply(p.mapping, picks);
    const silent = p.silent.map((s) => s.name);
    const options = [...new Set([...p.names, ...silent])];
    const rows = p.mapping.filter((r) => r.speaker_key !== "you");
    if (applied) {
      const unnamed = rows.filter((r) => !applied.some((a) => a.speaker_key === r.speaker_key) && !picks[r.speaker_key]).map((r) => r.label);
      const sub = [applied.length ? list(applied.map((a) => a.name ?? "")) : "Nothing changed", unnamed.length && `${list(unnamed)} left unnamed`, silent.length && `${list(silent)} ${silent.length > 1 ? "were" : "was"} silent`];
      body = (
        <div className="p80-tstrip">
          <span className="p80-yes" aria-hidden="true">✓</span>
          <b>Names applied</b>
          <span className="sub">{sub.filter(Boolean).join(" · ")}</span>
          <span className="end">
            <button type="button" className="btn sm ghost" disabled={busy} onClick={() => { setApplied(null); setReview(true); void load(); }}>Review again</button>
            {applied.length > 0 && <button type="button" className="btn sm ghost p80-undo" disabled={busy} onClick={() => void write(applied.map((a) => ({ speaker_key: a.speaker_key, name: a.previous_label })), true)}>Undo</button>}
          </span>
          {errLine}
        </div>
      );
    } else if (p.mapping.length && (review || todo.length)) {
      const matched = rows.filter((r) => r.confidence).length;
      let firstSure = true;
      body = (
        <div className="p80-tstrip p80-rev" role="group" aria-labelledby={`${uid}-n`}>
          <div className="p80-row">
            <b id={`${uid}-n`}>Names from the meeting</b>
            <span className="sub">{plural(matched, "speaker")} matched to the meeting's transcript ({file ? `${file}, ` : ""}{lineUp(p).short})</span>
            <span className="end">
              <button type="button" className="btn sm ghost" onClick={() => setHidden(true)}>Not now</button>
              <button type="button" className="btn sm primary" disabled={busy || !todo.length} onClick={() => void write(todo, false)}>Apply {plural(todo.length, "name")}</button>
            </span>
          </div>
          <div className="p80-names">
            {p.mapping.map((r) => {
              const sp = byKey[r.speaker_key] ?? { key: r.speaker_key, person: null, ordinal: 1 };
              const you = r.speaker_key === "you";
              const first = r.confidence === "high" && !you && firstSure;
              if (first) firstSure = false;
              return (
                <div key={r.speaker_key} className="p80-nrow">
                  <NameChip sp={sp} name={r.label} />
                  <span className="ar" aria-hidden="true">→</span>
                  {you ? (
                    <span className="p80-sel">{r.label}</span>
                  ) : (
                    <select className={`p80-sel${r.confidence === "unsure" && !picks[r.speaker_key] ? " un" : ""}`} aria-label={`Name for ${r.label}`} value={picks[r.speaker_key] ?? ""} onChange={(e) => setPicks((x) => ({ ...x, [r.speaker_key]: e.target.value }))}>
                      <option value="">Choose… (leave unnamed)</option>
                      {options.map((n) => <option key={n} value={n}>{n}</option>)}
                    </select>
                  )}
                  <span className="p80-conf">{conf(r, first)}</span>
                </div>
              );
            })}
          </div>
          <div className="sub">
            {silent.length > 0 && `Silent: ${list(silent)} (not in the file). `}Names are saved as speaker names; people stay separate until you link them.
          </div>
          {errLine}
        </div>
      );
    } else if (!p.mapping.length && p.lines.length) {
      body = (
        <div className="p80-tstrip">
          <b>Names from the meeting</b>
          <span className="sub">Each “Others” line shows who most likely said it — from the meeting's transcript.</span>
          <span className="end"><button type="button" className="btn sm" onClick={() => setHidden(true)}>Hide suggestions</button></span>
        </div>
      );
    } else if (!p.mapping.length) {
      body = (
        <div className="p80-tstrip">
          <span>The meeting's transcript is in, but none of its lines matched this recording.</span>
          <span className="end"><button type="button" className="btn sm p80-imp" onClick={() => setBox("choose")}>Import another file…</button></span>
        </div>
      );
    }
  }
  return { strip: <div ref={strip}>{body}{input}{live}</div>, hints };
}
