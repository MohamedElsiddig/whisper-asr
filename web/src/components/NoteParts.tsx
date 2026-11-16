import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { removeJob } from "../api/store";
import type { Note, NotePart } from "../api/types";
import { fmtChip, fmtTimeHM } from "../lib/format";
import { useRecorderCtxOptional } from "../lib/RecorderContext";
import { hrefFor, navigate, type JobTab } from "../lib/router";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { Icon } from "./Icons";
import { day, notesError } from "./NoteBar";
import { useDialogKeys } from "./Speakers";

const when = (iso: string) => `${day(iso)} ${fmtTimeHM(iso)}`;

/**
 * #82-3 A (approved 13 Nov): the Parts row under the note bar — one button per recording of the note, the open one is
 * this page (`#/job/{id}`, the tab kept). Shown from 2 parts (one recording = no row), while a recording into this note
 * runs, and after a part's recording was deleted (#82-5 quiet line). Each part has a ⋯ menu (#82-5).
 */
export function NoteParts({ note, jobId, tab, fromNotes, onNote }: { note: Note; jobId: string; tab: JobTab; fromNotes?: boolean; onNote: (n: Note) => void }) {
  const rc = useRecorderCtxOptional();
  const recording = !!rc?.active && rc.noteId === note.id;
  const [msg, setMsg] = useState<string | null>(null);
  const row = useRef<HTMLDivElement>(null);
  const jobs = note.jobs;
  const gone = !!note.part_deleted_at && jobs.length > 0;
  if (jobs.length + (recording ? 1 : 0) < 2 && !gone) return null;
  const open = (id: string) => hrefFor.jobTab(id, tab, null, fromNotes);
  // A part left the note: the page follows the first part still in it (or the note's own page when none is left).
  const left = (n: Note | undefined, id: string) => {
    if (n) onNote(n);
    if (id !== jobId) return;
    navigate(n?.jobs[0] ? open(n.jobs[0].id) : n ? hrefFor.noteTab(n.id, "notes") : hrefFor.notes);
  };
  const run = async (fn: () => Promise<void>) => {
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      setMsg(notesError(e));
    }
  };
  // Arrow keys move between the parts (the ⋯ buttons stay on Tab); right to left, the arrows follow the reading order.
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const items = [...(row.current?.querySelectorAll<HTMLElement>(".np-pb") ?? [])];
    const i = items.indexOf(document.activeElement as HTMLElement);
    if (i < 0) return;
    e.preventDefault();
    const next = (e.key === "ArrowRight") !== (getComputedStyle(row.current!).direction === "rtl");
    items[(i + (next ? 1 : items.length - 1)) % items.length]?.focus();
  };
  return (
    <>
      <div className="np" role="group" aria-label="Parts of this note" ref={row} onKeyDown={onKey}>
        <span className="np-lab">Parts</span>
        <span className="np-tot">
          {jobs.length + (recording ? 1 : 0)}
          {note.total_sec != null && ` · ${fmtChip(note.total_sec)}${recording ? " so far" : ""}`}
        </span>
        {jobs.map((p) => (
          <Part key={p.id} p={p} cur={p.id === jobId} href={open(p.id)} ro={!!note.deleted_at}
            // 204 = an untouched auto note went with its last part: read the note again (gone → back to Notes)
            onRemove={() => run(async () => left((await api.removeNotePart(note.id, p.id)) ?? (await api.note(note.id).catch(() => undefined)), p.id))}
            onDelete={() => run(async () => {
              await api.remove(p.id);
              removeJob(p.id);
              left(await api.note(note.id).catch(() => undefined), p.id);
            })}
          />
        ))}
        {recording && rc && (
          <span className="np-p live">
            <span className="np-pb" tabIndex={0} aria-label={`Part ${jobs.length + 1}, recording, ${fmtChip(rc.rec.elapsed)}`}>
              <span className="n">{jobs.length + 1}</span><span className="rdot" aria-hidden="true" /><span>Recording · {fmtChip(rc.rec.elapsed)}</span>
            </span>
          </span>
        )}
        {gone && <span className="nt-sub np-gone">· a part was deleted {day(note.part_deleted_at!)} (its recording was deleted in History)</span>}
      </div>
      {msg && (
        <div className="spstrip bad" role="alert">
          <Icon name="alert" /><span>{msg}</span>
          <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setMsg(null)}><Icon name="x" /></button>
        </div>
      )}
    </>
  );
}

function Part({ p, cur, href, ro, onRemove, onDelete }: { p: NotePart; cur: boolean; href: string; ro: boolean; onRemove: () => Promise<void>; onDelete: () => Promise<void> }) {
  const m = useProviderMenu();
  const [confirming, setConfirming] = useState(false);
  const busy = p.status === "queued" || p.status === "running" || p.status === "fetching";
  const len = p.audio_sec != null ? fmtChip(p.audio_sec) : "";
  return (
    <span className="np-p" data-cur={cur || undefined} ref={m.wrap}>
      <a className="np-pb" href={href} aria-current={cur ? "page" : undefined} aria-label={`Part ${p.n}, ${when(p.created_at)}${len ? `, ${len}` : ""}${busy ? `, transcribing ${Math.round(p.progress * 100)}%` : ""}`}>
        <span className="n">{p.n}</span>
        <span className="dt">{when(p.created_at)}</span>
        {len && <span className="d">{len}</span>}
        {busy && <span className="nt-chip run">Transcribing {Math.round(p.progress * 100)}%</span>}
        {p.status === "failed" && <span className="nt-chip">failed</span>}
        {p.status === "done" && !p.audio_available && <span className="nt-chip">audio deleted</span>}
      </a>
      <button ref={m.toggle} type="button" className="np-m" aria-label={`Part ${p.n} actions`} title="Part actions" aria-haspopup="menu" aria-expanded={m.open} onClick={() => m.setOpen((o) => !o)}>
        <Icon name="more" />
      </button>
      {m.open && (
        <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={270}>
          <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label={`Part ${p.n} actions`}>
            <button type="button" role="menuitem" onClick={() => { m.setOpen(false); navigate(href); }}><Icon name="play" />Open part {p.n}</button>
            <button type="button" role="menuitem" onClick={() => { m.setOpen(false); navigate(hrefFor.filtered({ q: p.filename })); }}><Icon name="hist" />Show in History</button>
            {!ro && (
              <>
                <hr />
                <button type="button" role="menuitem" onClick={() => { m.setOpen(false); setConfirming(true); }}><Icon name="notes" />Remove from this note…</button>
                <button type="button" role="menuitem" className="danger"
                  onClick={() => {
                    m.setOpen(false);
                    // the existing History delete confirm, word for word
                    if (confirm(`Delete ${p.filename}? This removes its audio, transcript and documents.`)) void onDelete();
                  }}>
                  <Icon name="x" />Delete recording…
                </button>
              </>
            )}
          </div>
        </PortalMenu>
      )}
      {confirming && <RemoveDialog p={p} onCancel={() => (setConfirming(false), m.toggle.current?.focus())} onOk={() => (setConfirming(false), void onRemove())} />}
    </span>
  );
}

function RemoveDialog({ p, onCancel, onOk }: { p: NotePart; onCancel: () => void; onOk: () => void }) {
  const dlg = useRef<HTMLDivElement>(null);
  useDialogKeys(dlg, onCancel);
  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={onCancel} />
      <div className="li-dlg np-dlg" role="alertdialog" aria-modal="true" aria-labelledby="np-rm-h" aria-describedby="np-rm-p" ref={dlg}>
        <div className="lh"><h3 id="np-rm-h">Remove part {p.n} from this note?</h3></div>
        <div className="lb">
          <p id="np-rm-p">The recording <b><bdi>{p.filename}</bdi></b> stays in History, without a note. Your notes stay here; the AI summary is marked out of date.</p>
        </div>
        <div className="lf">
          <button type="button" className="btn" onClick={onCancel}>Cancel</button>
          <button type="button" className="btn primary" onClick={onOk}>Remove from note</button>
        </div>
      </div>
    </>,
    document.body,
  );
}
