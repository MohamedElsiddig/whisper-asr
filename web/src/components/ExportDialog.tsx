import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import type { Note, NoteExportBody } from "../api/types";
import { fmtDate, plural } from "../lib/format";
import { Icon } from "./Icons";
import { notesError } from "./NoteBar";
import { codeOf } from "./NoteSummary";
import { useDialogKeys } from "./Speakers";

type Fmt = NoteExportBody["format"];
type Part = NoteExportBody["parts"][number];
const FMT: [Fmt, string][] = [["pdf", "PDF"], ["html", "HTML"], ["md", "Markdown"]];
const COPY_DIR = "~/Downloads/whisper-asr/";
const ERR: Record<string, string> = {
  no_part: "Pick at least one part to export.",
  too_long: "The export would be over 25 MB — leave the transcript or the timestamps out.",
  copy_failed: "Couldn't save the copy in the app's export folder, so nothing was downloaded — try again, or untick “Also keep a copy”.",
};
type State = { k: "running" } | { k: "done"; name: string; saved: boolean } | { k: "failed"; pdf: boolean; text: string } | null;

/** 79-7 (owner, 11 Nov): Share · export this note — PDF / HTML / Markdown, what goes in, an optional copy. Never audio. */
export function ExportDialog({ note, onClose }: { note: Note; onClose: () => void }) {
  const dlg = useRef<HTMLDivElement>(null);
  const sd = note.summary_detail;
  const hasSum = sd?.status === "done"; // a failed or running summary is not offered
  const hasTr = note.jobs.length > 0;
  const [fmt, setFmt] = useState<Fmt>("pdf");
  const [inc, setInc] = useState<Record<Part, boolean>>({ notes: true, summary: hasSum, transcript: hasTr, timestamps: hasTr });
  const [save, setSave] = useState(false);
  const [st, setSt] = useState<State>(null);
  useEffect(() => {
    const back = document.activeElement as HTMLElement | null;
    return () => back?.focus();
  }, []);
  useDialogKeys(dlg, onClose);
  const label = FMT.find(([f]) => f === fmt)![1];
  const parts = (Object.keys(inc) as Part[]).filter((k) => inc[k] && (k !== "timestamps" || inc.transcript));
  const pick = (k: Part, on: boolean) => (setInc((x) => ({ ...x, [k]: on })), setSt(null));

  const run = async () => {
    setSt({ k: "running" });
    try {
      const { blob, filename } = await api.exportNote(note.id, { format: fmt, parts, ...(save ? { save_copy: true } : {}) });
      const name = filename ?? `${note.title}.${fmt}`;
      // the app's download pattern (History's CSV): a blob URL on a throwaway <a download>
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setSt({ k: "done", name, saved: save });
    } catch (e) {
      const code = codeOf(e) ?? "";
      setSt({ k: "failed", pdf: code === "pdf_failed", text: ERR[code] ?? notesError(e) });
    }
  };
  const min = Math.max(1, Math.round((note.total_sec ?? 0) / 60));
  const ck = (k: Part, title: string, sub: string | null, ok = true, ind = false) => (
    <label className={`nd-ck${ind ? " ind" : ""}`}>
      <input type="checkbox" checked={ok && inc[k]} disabled={!ok || st?.k === "running"} onChange={(e) => pick(k, e.target.checked)} />
      <span>{title}{sub && <span className="sub">{sub}</span>}</span>
    </label>
  );

  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={(e) => (e.preventDefault(), onClose())} />
      <div className="li-dlg nd-dlg" role="dialog" aria-modal="true" aria-labelledby="nd-sh" ref={dlg}>
        <div className="lh">
          <h3 id="nd-sh">Share · export this note</h3>
          <button type="button" className="iconbtn" aria-label="Close" onClick={onClose}><Icon name="x" /></button>
        </div>
        <div className="lb">
          <div className="nd-row">
            <span className="lab" id="nd-fmt">Format</span>
            <span className="seg" role="group" aria-labelledby="nd-fmt">
              {FMT.map(([f, l]) => (
                <button key={f} type="button" aria-pressed={fmt === f} disabled={st?.k === "running"} onClick={() => (setFmt(f), setSt(null))}>{l}</button>
              ))}
            </span>
          </div>
          <div className="nd-row al-start" role="group" aria-labelledby="nd-inc">
            <span className="lab" id="nd-inc">Include</span>
            <div>
              {ck("notes", "Your notes", plural(note.body.length, "character"))}
              {ck("summary", "AI summary", sd?.status === "done" ? fmtDate(sd.created_at) : sd?.status === "failed" ? "the last run failed — write it again first" : sd ? "being written" : "none written yet", hasSum)}
              {ck("transcript", "Transcript", hasTr ? `${note.jobs.length > 1 ? `${plural(note.jobs.length, "part")} · ` : ""}${min} min` : "no recording", hasTr)}
              {ck("timestamps", "with timestamps", null, hasTr && inc.transcript, true)}
              <label className="nd-ck">
                <input type="checkbox" checked={false} disabled />
                <span>Audio<span className="sub">never in an export — it carries other people's voices</span></span>
              </label>
            </div>
          </div>
          <div className="nd-row">
            <span className="lab">Save</span>
            <label className="nd-ck">
              <input type="checkbox" checked={save} disabled={st?.k === "running"} onChange={(e) => (setSave(e.target.checked), setSt(null))} />
              <span>Also keep a copy in <span className="mono">{COPY_DIR}</span></span>
            </label>
          </div>
          <div aria-live="polite">
            {st?.k === "running" && <div className="spstrip"><span className="nt-chip">Making the {label}…</span><span className="nt-sub">a few seconds</span></div>}
            {st?.k === "done" && (
              <div className="spstrip ok"><Icon name="check" /><span><b><bdi>{st.name}</bdi></b> downloaded{st.saved && <> · copy saved to <span className="mono">{COPY_DIR}</span></>}</span></div>
            )}
          </div>
          {st?.k === "failed" && (
            <div className="spstrip bad" role="alert">
              <Icon name="alert" />
              <span>{st.pdf ? <><b>Couldn't make the PDF</b> — the PDF tool didn't start. HTML and Markdown still work.</> : st.text}</span>
              <button type="button" className="btn sm" onClick={() => void run()}>Try again</button>
            </div>
          )}
          <p className="nt-sub nd-p">The file is yours to send — nothing is uploaded.</p>
        </div>
        <div className="lf">
          <span className="sp" />
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="button" className="btn primary" disabled={!parts.length || st?.k === "running"} onClick={() => void run()}><Icon name="dl" />Export {label}</button>
        </div>
      </div>
    </>,
    document.body,
  );
}
