import { useEffect, useState, useSyncExternalStore } from "react";
import { api, ApiError } from "../api/client";
import { useChange } from "../api/changes";
import type { Note, NoteFolder } from "../api/types";
import { MONTHS, plural } from "../lib/format";
import { hrefFor, navigate } from "../lib/router";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { ExportDialog } from "./ExportDialog";
import { Icon } from "./Icons";
import { SendDialog } from "./SendDialog";

const CODES: Record<string, string> = {
  name_taken: "A folder with that name already exists.",
  invalid_name: "A folder name is 1 to 60 characters.",
  system_folder: "Personal, Meetings and Videos can be renamed, not deleted.",
  folder_not_found: "That folder no longer exists.",
  note_not_found: "That note no longer exists.",
  note_in_trash: "That note is in Trash — restore it first.",
  too_long: "That's too long — a title is up to 200 characters, a note up to 200 000.",
  invalid: "A title can't be empty.",
  bad_recipient: "One of the addresses isn't a plain email address (up to 20).",
  no_email: "No email draft yet — write one first.",
  // #84 Draft from what I said
  not_empty: "Your notes aren't empty any more — a draft only goes into an empty note.",
  no_owner_voice: "Your voice wasn't found in this recording.",
};
export function notesError(e: unknown): string {
  if (!(e instanceof ApiError)) return "The app isn't answering — check that it's running, then try again.";
  const code = (e.body as { code?: string } | null)?.code;
  return (code && CODES[code]) || e.detail || e.message;
}
/** Arabic titles and text are right-to-left (#79 §5); anything else lets the browser decide. */
export const dirOf = (lang: string | null) => (lang === "ar" ? { dir: "rtl" as const, lang: "ar" } : { dir: "auto" as const });
export const day = (iso: string) => {
  const d = new Date(iso);
  return isNaN(+d) ? "—" : `${d.getDate()} ${MONTHS[d.getMonth()]}`;
};
export const TRASH_DAYS = 30;
export const purgeIn = (iso: string) => Math.max(0, TRASH_DAYS - Math.floor((Date.now() - +new Date(iso)) / 86_400_000));

// The top bar's crumb on a note page (`Notes / Meetings / Thursday standup`): the bar writes it, the top bar reads it
// (the same pattern as lib/systemSections' crumb).
let crumb: string | null = null;
const crumbSubs = new Set<() => void>();
function setNoteCrumb(next: string | null) {
  if (next === crumb) return;
  crumb = next;
  crumbSubs.forEach((f) => f());
}
const subCrumb = (f: () => void) => (crumbSubs.add(f), () => void crumbSubs.delete(f));
const readCrumb = () => crumb;
export const useNoteCrumb = () => useSyncExternalStore(subCrumb, readCrumb, readCrumb);

/** One note, read once and again on the `notes` topic (this tab's own writes answer with the note already). */
export function useNote(id: string | null | undefined) {
  const [note, setNote] = useState<Note | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = async () => {
    if (!id) return;
    try {
      setNote(await api.note(id));
      setErr(null);
    } catch (e) {
      setErr(notesError(e));
    }
  };
  useEffect(() => {
    setNote(null);
    void load();
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("notes", load, { skipOwn: true, enabled: !!id });
  return { note, setNote, err, load };
}

/**
 * 79-2 A note bar on top of the note page: ← Notes · NOTE · folder ▾ (move) · the title (click to rename) · pin · ⋯
 * (Rename, Pin, Move to Trash) · Share (79-7 export dialog). A note in Trash gets a read-only strip with Restore.
 */
export function NoteBar({ note, onNote }: { note: Note; onNote: (n: Note) => void }) {
  const [folders, setFolders] = useState<NoteFolder[]>([]);
  const [renaming, setRenaming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const [sending, setSending] = useState(false);
  const m = useProviderMenu();
  const ro = !!note.deleted_at;
  useEffect(() => {
    api.noteFolders().then((f) => setFolders([...f].sort((a, b) => a.position - b.position)), () => {});
  }, []);
  const act = async (fn: () => Promise<Note | undefined>) => {
    setBusy(true);
    setMsg(null);
    try {
      const n = await fn();
      if (n) onNote(n);
    } catch (e) {
      setMsg(notesError(e));
    }
    setBusy(false);
  };
  const patch = (b: { title?: string; folder_id?: string; pinned?: boolean }) => act(() => api.patchNote(note.id, b));
  const folderName = ro ? "Trash" : folders.find((f) => f.id === note.folder_id)?.name;
  useEffect(() => setNoteCrumb(folderName ? `/ ${folderName} / ${note.title}` : `/ ${note.title}`), [folderName, note.title]);
  useEffect(() => () => setNoteCrumb(null), []);
  const d = dirOf(note.lang);
  return (
    <>
      <div className="nb">
        <a className="btn sm nb-back" href={hrefFor.notesAt(ro ? "trash" : note.folder_id, note.id)} aria-label="Back to Notes">
          ←<span className="bt"> Notes</span>
        </a>
        <span className="micro nb-k">Note</span>
        <select className="sel nb-f" aria-label="Folder" value={note.folder_id} disabled={ro || busy} onChange={(e) => void patch({ folder_id: e.target.value })}>
          {!folders.some((f) => f.id === note.folder_id) && <option value={note.folder_id}>…</option>}
          {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
        </select>
        {renaming ? (
          <input
            className="field nb-ti"
            aria-label="Note title"
            defaultValue={note.title}
            maxLength={200}
            autoFocus
            {...d}
            onKeyDown={(e) => {
              if (e.key === "Escape") setRenaming(false);
              if (e.key === "Enter") e.currentTarget.blur();
            }}
            onBlur={(e) => {
              const t = e.currentTarget.value.trim();
              setRenaming(false);
              if (t && t !== note.title) void patch({ title: t });
            }}
          />
        ) : (
          <h2 className="nb-t" {...d}>
            {ro ? note.title : <button type="button" title="Rename" onClick={() => setRenaming(true)}>{note.title}</button>}
          </h2>
        )}
        <button type="button" className="iconbtn nb-pin" aria-pressed={note.pinned} aria-label="Pin note" title={note.pinned ? "Unpin" : "Pin"} disabled={ro || busy}
          onClick={() => void patch({ pinned: !note.pinned })}>
          <Icon name="pin" />
        </button>
        <span className="end" ref={m.wrap}>
          {/* #82-1: the next recording, upload or link goes into this note as its next part */}
          {!ro && <a className="btn sm nb-rec" href={hrefFor.transcribeInto(note.id)} title="Record or upload the next part of this note"><span className="rdot" aria-hidden="true" />Record more</a>}
          {!ro && <button type="button" className="btn sm" onClick={() => setSharing(true)}><Icon name="up" />Share</button>}
          {/* #92-2: the only way a note leaves for Slack / GitHub / Linear (preview + one click) */}
          {!ro && (
            <button type="button" className="btn sm nd-issues-send" aria-haspopup="dialog" aria-label="Send to Slack, GitHub or Linear" onClick={() => setSending(true)}>
              <Icon name="ext" /><span className="bt">Send</span>
            </button>
          )}
          <button ref={m.toggle} type="button" className="iconbtn" aria-label="More note actions" aria-haspopup="menu" aria-expanded={m.open} onClick={() => m.setOpen((o) => !o)}>
            <Icon name="more" />
          </button>
          {m.open && (
            <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={220}>
              <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label="Note actions">
                {ro ? (
                  <button type="button" role="menuitem" disabled={busy} onClick={() => { m.setOpen(false); void act(() => api.restoreNote(note.id)); }}>Restore</button>
                ) : (
                  <>
                    <button type="button" role="menuitem" onClick={() => { m.setOpen(false); navigate(hrefFor.transcribeInto(note.id)); }}><Icon name="mic" />Record more</button>
                    <button type="button" role="menuitem" onClick={() => { m.setOpen(false); setRenaming(true); }}><Icon name="pencil" />Rename</button>
                    <button type="button" role="menuitem" disabled={busy} onClick={() => { m.setOpen(false); void patch({ pinned: !note.pinned }); }}>
                      <Icon name="pin" />{note.pinned ? "Unpin" : "Pin"}
                    </button>
                    <hr />
                    <button type="button" role="menuitem" className="danger" disabled={busy}
                      onClick={() => { m.setOpen(false); void act(async () => (await api.deleteNote(note.id), api.note(note.id))); }}>
                      <Icon name="trash" />Move to Trash
                    </button>
                  </>
                )}
              </div>
            </PortalMenu>
          )}
        </span>
      </div>
      {sharing && <ExportDialog note={note} onClose={() => setSharing(false)} />}
      {sending && <SendDialog note={note} onClose={() => setSending(false)} onSent={() => void api.note(note.id).then(onNote, () => {})} />}
      {ro && note.deleted_at && (
        <div className="spstrip" role="status">
          <Icon name="trash" />
          <span><b>In Trash — read-only.</b> Deleted for good in {plural(purgeIn(note.deleted_at), "day")}. Its recordings stay in History.</span>
          <button type="button" className="btn sm" disabled={busy} onClick={() => void act(() => api.restoreNote(note.id))}>Restore</button>
        </div>
      )}
      {msg && (
        <div className="spstrip bad" role="alert">
          <Icon name="alert" /><span>{msg}</span>
          <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setMsg(null)}><Icon name="x" /></button>
        </div>
      )}
    </>
  );
}

/** 79-10: a recording without a note — "Not in Notes yet" + Add to notes [Meetings ▾]. */
export function AddToNotes({ jobId, onAdded }: { jobId: string; onAdded: () => void }) {
  const [folders, setFolders] = useState<NoteFolder[]>([]);
  const [to, setTo] = useState("meetings");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    api.noteFolders().then((f) => setFolders([...f].sort((a, b) => a.position - b.position)), () => {});
  }, []);
  const add = async () => {
    setBusy(true);
    setMsg(null);
    try {
      await api.createNote({ job_id: jobId, ...(folders.some((f) => f.id === to) ? { folder_id: to } : {}) });
      onAdded();
    } catch (e) {
      // Another tab added it meanwhile: the recording has its note, show it.
      if (e instanceof ApiError && (e.body as { code?: string } | null)?.code === "job_has_note") onAdded();
      else setMsg(notesError(e));
    }
    setBusy(false);
  };
  return (
    <div className="sempty">
      <div className="ic"><Icon name="notes" /></div>
      <h3>Not in Notes yet</h3>
      <p>Recordings from the API, MCP or Home Assistant, and older ones, don't get a note by themselves. Add this one to write notes and keep its summary.</p>
      <p className="nb-add">
        <button type="button" className="btn primary" disabled={busy} onClick={() => void add()}>+ Add to notes</button>
        {folders.length > 0 && (
          <select className="sel" aria-label="Add to folder" value={to} onChange={(e) => setTo(e.target.value)}>
            {folders.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
        )}
      </p>
      {msg && <p className="nt-sub" role="alert">{msg}</p>}
    </div>
  );
}
