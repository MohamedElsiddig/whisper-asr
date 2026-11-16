import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { DEFER, useChange } from "../api/changes";
import type { Note, NoteFolder, NoteListItem, NoteSearchGroup } from "../api/types";
import { PortalMenu, useProviderMenu } from "../components/ExportBar";
import { Icon } from "../components/Icons";
import { Kpis, RuntimeLine } from "../components/Kpis";
import { NoteBar, TRASH_DAYS, day, dirOf, notesError, purgeIn, useNote } from "../components/NoteBar";
import { NoteEditor } from "../components/NoteEditor";
import { TabStrip } from "../components/SectionTabs";
import { NoteChat } from "../components/NoteChat";
import { NoteSummary, TimeRef as PartRef, codeOf } from "../components/NoteSummary";
import { useDialogKeys } from "../components/Speakers";
import { SkeletonRows, SysEmpty, SysError } from "../components/SysStates";
import { fmtChip, fmtDate, plural } from "../lib/format";
import { useMediaQuery } from "../lib/media";
import { hrefFor, navigate, parseHash, rememberNoteTab, type JobTab } from "../lib/router";
import { isSearchable, markedSnippet } from "../lib/search";
import { NameForm } from "./People";

/**
 * P9 79-1M (owner, 11 Nov: a mix of A and B): a window ≥ 1600 px shows folders · list · a read-only preview of the
 * selected note (Open note, or double-click the row); narrower shows folders · list and a click opens the note page;
 * a phone shows a folder picker above the list. Folder and selection live in the URL (`#/notes?folder=&sel=`).
 */
const WIDE = "(min-width: 1600px)";
const LIMIT = 100;
const SEARCH_DEBOUNCE_MS = 250;
const HIT = { title: "Title", body: "Your notes", summary: "Summary", transcript: "Transcript" } as const;

const byPosition = (f: NoteFolder[]) => [...f].sort((a, b) => a.position - b.position);

type Act = (fn: () => Promise<unknown>) => Promise<void>;

export function NotesPage({ folder, sel }: { folder?: string; sel?: string }) {
  const wide = useMediaQuery(WIDE);
  const trash = folder === "trash";
  const [folders, setFolders] = useState<NoteFolder[] | null>(null);
  const [list, setList] = useState<{ items: NoteListItem[]; next: string | null } | null>(null);
  const [trashN, setTrashN] = useState(0);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  /** One folder form at a time, shared by the sidebar and the phone picker: `{}` = New folder, `{rename}` = Rename. */
  const [form, setForm] = useState<{ rename?: string } | null>(null);
  const [emptying, setEmptying] = useState(false);
  const gen = useRef(0);
  // 79-9 search: the words typed, the debounced query, and its grouped results (null = searching).
  const [q, setQ] = useState("");
  const [sq, setSq] = useState("");
  const [meaning, setMeaning] = useState(false);
  const [found, setFound] = useState<{ items: NoteSearchGroup[]; next: string | null } | null>(null);
  const [sErr, setSErr] = useState<string | null>(null);
  const [moreErr, setMoreErr] = useState<string | null>(null);
  const [moreBusy, setMoreBusy] = useState(false);
  const sgen = useRef(0);
  // 79-16b: the right pane (>= 1600 px) switches Preview | Chat once Chat was opened; narrower, a side sheet.
  const [pane, setPane] = useState<"preview" | "chat" | null>(null);
  const [sheet, setSheet] = useState(false);
  const queryOf = (fo: string | undefined) => ({ folder: fo === "trash" ? undefined : fo, trash: fo === "trash", limit: LIMIT });

  const load = async () => {
    if (busy) return DEFER;
    const g = ++gen.current;
    // The URL is the truth: an action that just navigated (new / deleted folder) reads the folder it moved to.
    const fo = location.hash.startsWith("#/notes") ? parseHash(location.hash).folder : folder;
    const q = queryOf(fo);
    try {
      // shortcut: the Trash count is the first 100 trashed notes; add a count to the API if Trash ever grows past that
      // The folder column shows as soon as it arrives (79-1MS loading: folders listed, rows still skeletons).
      const folderRead = api.noteFolders().then((f) => {
        if (g !== gen.current) return;
        setFolders(byPosition(f));
        if (fo && !q.trash && !f.some((x) => x.id === fo)) navigate(hrefFor.notes); // a gone or made-up folder
      });
      const [, l, t] = await Promise.all([folderRead, api.notes(q), q.trash ? null : api.notes({ trash: true, limit: LIMIT })]);
      if (g !== gen.current) return; // a newer folder's read took over
      setList({ items: l.items, next: l.next_cursor });
      setTrashN((t ?? l).items.length);
      setErr(null);
    } catch (e) {
      if (g === gen.current) setErr(notesError(e));
    }
  };
  useEffect(() => {
    setList(null);
    void load();
  }, [folder]); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("notes", load, { skipOwn: true });

  /** Every write: one request, then the lists again. */
  const act: Act = async (fn) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      setMsg(notesError(e));
    }
    setBusy(false);
    await load(); // this render's `load`: `busy` was false when the action started (its buttons are disabled while busy)
  };
  const more = async () => {
    if (!list?.next) return;
    const g = gen.current;
    try {
      const l = await api.notes({ ...queryOf(folder), cursor: list.next });
      if (g !== gen.current) return; // the list was read again (or another folder opened) meanwhile
      setList((x) => x && { items: [...x.items, ...l.items], next: l.next_cursor });
    } catch (e) {
      setMsg(notesError(e));
    }
  };

  useEffect(() => {
    const t = setTimeout(() => setSq(q.trim()), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(t);
  }, [q]);
  const scope = trash ? undefined : folder;
  // Trash has no search box; a query of only one-letter words is not sent (the index has no such terms).
  const searching = !trash && isSearchable(sq);
  const search = async (cursor?: string) => {
    if (cursor && moreBusy) return; // one page at a time
    const g = cursor ? sgen.current : ++sgen.current;
    setMoreErr(null);
    if (cursor) setMoreBusy(true);
    try {
      const r = await api.searchNotes({ q: sq, mode: meaning ? "meaning" : "words", folder: scope, cursor });
      if (g === sgen.current) { // else a newer query took over
        // a note already listed (it moved up between pages) is not shown twice
        setFound((x) => ({ items: cursor && x ? [...x.items, ...r.items.filter((n) => !x.items.some((o) => o.note.id === n.note.id))] : r.items, next: r.next_cursor }));
        setSErr(null);
      }
    } catch (e) {
      const msg = codeOf(e) === "index_off" ? "Search by meaning needs the meaning index, which is off — switch it off here to search by words." : notesError(e);
      // a failed next page keeps what is listed and says so by Show more
      if (g === sgen.current) (cursor ? setMoreErr : setSErr)(msg);
    }
    if (cursor) setMoreBusy(false);
  };
  // shortcut: results are not re-read on a `notes` change; the next keystroke or Clear refreshes them
  useEffect(() => {
    setFound(null);
    setSErr(null);
    setMoreErr(null);
    if (searching) void search();
    else ++sgen.current;
  }, [sq, meaning, scope, trash]); // eslint-disable-line react-hooks/exhaustive-deps

  const current = folders?.find((f) => f.id === folder);
  const total = (folders ?? []).reduce((a, f) => a + f.count, 0);
  const items = list?.items ?? [];
  const shown = searching ? (found?.items.map((g) => g.note) ?? []) : items;
  const preview = wide && !trash && shown.length > 0;
  // A `sel` no longer in the list (deleted, moved, another folder) falls back to the first row.
  const selected = preview ? (shown.some((n) => n.id === sel) ? sel : shown[0].id) : undefined;
  const openChat = () => (preview ? setPane("chat") : setSheet(true));
  const tabs = pane && (
    <div className="nt-ptabs">
      <span className="seg sm" role="group" aria-label="Right pane">
        <button type="button" aria-pressed={pane === "preview"} onClick={() => setPane("preview")}>Preview</button>
        <button type="button" aria-pressed={pane === "chat"} onClick={() => setPane("chat")}>Chat</button>
      </span>
    </div>
  );
  const chat = (bare?: boolean) => <NoteChat key={scope ?? ""} folder={scope} notes={shown} folders={folders ?? []} bare={bare} />;
  const newNote = () =>
    void act(async () => {
      const n = await api.createNote(current ? { folder_id: current.id } : {});
      navigate(hrefFor.note(n));
    });
  const folderName = (id: string) => folders?.find((f) => f.id === id)?.name ?? "";
  const newBtn = <button type="button" className="btn primary" disabled={busy} onClick={newNote}>+ New note</button>;

  const matches = found?.items.reduce((a, g) => a + g.hits.length, 0) ?? 0;
  const listBody = searching ? (
    sErr ? (
      <div className="spstrip bad" role="alert"><Icon name="alert" /><span>{sErr}</span><button type="button" className="btn sm" onClick={() => void search()}>Try again</button></div>
    ) : found == null ? (
      <SkeletonRows rows={3} label="Searching your notes…" />
    ) : found.items.length === 0 ? (
      <SysEmpty title={`No matches for “${sq}”`} icon={<Icon name="search" />}>Your notes, their summaries and what was said in each recording were searched{current ? ` in ${current.name}` : ""}.</SysEmpty>
    ) : (
      <>
        <ul className="nt-list">
          {found.items.map((g) => (
            <SearchRow key={g.note.id} g={g} wide={wide} cur={g.note.id === selected} folder={folder} folderName={folder ? undefined : folderName(g.note.folder_id)} />
          ))}
        </ul>
        {found.next && (
          <p className="nt-more">
            <button type="button" className="btn sm" disabled={moreBusy} onClick={() => void search(found.next!)}>Show more</button>
            {moreErr && <span className="nt-sub" role="alert"> Couldn't load more. {moreErr}</span>}
          </p>
        )}
      </>
    )
  ) : list == null ? (
      err ? null : <SkeletonRows rows={4} label="Loading notes…" />
    ) : items.length === 0 ? (
      trash ? (
        <SysEmpty title="Trash is empty" icon={<Icon name="trash" />}>Deleted notes stay here for {TRASH_DAYS} days, then they're deleted for good.</SysEmpty>
      ) : current ? (
        <SysEmpty title={`No notes in ${current.name}`} icon={<Icon name="folder" />} action={newBtn}>Write a new one here, or move a note in from its ⋯ menu.</SysEmpty>
      ) : (
        <SysEmpty title="No notes yet" icon={<Icon name="notes" />} action={newBtn}>
          Every recording you make, upload or import from a link gets a note here. You can also write one without audio.
        </SysEmpty>
      )
    ) : (
      <>
        <ul className="nt-list">
          {items.map((n) => (
            <NoteRow key={n.id} n={n} trash={trash} wide={wide} cur={n.id === selected} folder={folder} busy={busy} act={act}
              folderName={folder ? undefined : folderName(n.folder_id)} folders={folders ?? []} />
          ))}
        </ul>
        {list.next && <p className="nt-more"><button type="button" className="btn sm" onClick={() => void more()}>Show more</button></p>}
      </>
    );

  return (
    <main className="page" id="p-notes">
      <section className="card nt" aria-labelledby="nt-h">
        <div className="ch">
          <h2 id="nt-h">Notes</h2>
          {folders && total > 0 && <span className="note left">{plural(total, "note")} · {plural(folders.length, "folder")}</span>}
          <span className="end">
            <button type="button" className="btn sm" aria-pressed={pane === "chat" || sheet} onClick={openChat}><Icon name="ask" />Chat</button>
            <button type="button" className="btn sm primary" disabled={busy} onClick={newNote}>+ New note</button>
          </span>
        </div>
        {!trash && <div className="srch nt-srch">
          <div className="sbar" role="search">
            <div className="sfield">
              <Icon name="search" />
              <input type="search" aria-label="Search notes and what was said" placeholder="Search notes and what was said" value={q} onChange={(e) => setQ(e.target.value)} />
              {q && <button type="button" className="iconbtn clr" aria-label="Clear search" onClick={() => setQ("")}><Icon name="x" /></button>}
            </div>
            <label className="mean">
              <span className="sw2">
                <input type="checkbox" role="switch" aria-label="Search by meaning" aria-describedby="nt-mh" checked={meaning} onChange={(e) => setMeaning(e.target.checked)} />
                <i />
              </span>
              <span className="sw-lab">Search by meaning</span>
            </label>
            <span className="nt-sub nt-mh" id="nt-mh">Meaning search covers the recordings; your text is searched by words</span>
          </div>
        </div>}
        {msg && (
          <div className="spstrip bad" role="alert">
            <Icon name="alert" /><span>{msg}</span>
            <button type="button" className="iconbtn" aria-label="Dismiss" onClick={() => setMsg(null)}><Icon name="x" /></button>
          </div>
        )}
        {err && <SysError onRetry={() => void load()}>Couldn't load your notes. {err}</SysError>}
        <div className="nt-fsel">
          <select className="sel" aria-label="Folder" value={folder ?? ""} onChange={(e) => navigate(hrefFor.notesAt(e.target.value))}>
            <option value="">All notes · {total}</option>
            {(folders ?? []).map((f) => <option key={f.id} value={f.id}>{f.name} · {f.count}</option>)}
            <option value="trash">Trash · {trashN}</option>
          </select>
          {current && <FolderMenu f={current} folders={folders ?? []} cur={folder} busy={busy} act={act} onRename={() => setForm({ rename: current.id })} />}
          <button type="button" className="btn" onClick={() => setForm({})}>+ Folder</button>
        </div>
        {form && (
          <NameForm key={form.rename ?? "+"} label={form.rename ? "Folder name" : "New folder name"} submit={form.rename ? "Rename" : "Add"} max={60}
            initial={form.rename ? folderName(form.rename) : ""} busy={busy} onCancel={() => setForm(null)}
            onSave={(name) => void act(async () => {
              if (form.rename) await api.patchNoteFolder(form.rename, { name });
              else navigate(hrefFor.notesAt((await api.createNoteFolder(name)).id));
              setForm(null);
            })} />
        )}
        <div className="nt-wsb">
          <nav className="nt-fold" aria-label="Folders">
            <a className="nt-fi" href={hrefFor.notesAt()} aria-current={!folder ? "page" : undefined}>
              <Icon name="notes" />All notes<span className="n">{total}</span>
            </a>
            <div className="g">Folders</div>
            {(folders ?? []).map((f) => (
              <div className="nt-fr" key={f.id}>
                <a className="nt-fi" href={hrefFor.notesAt(f.id)} aria-current={folder === f.id ? "page" : undefined}>
                  <Icon name="folder" /><span className="nm">{f.name}</span><span className="n">{f.count}</span>
                </a>
                <FolderMenu f={f} folders={folders ?? []} cur={folder} busy={busy} act={act} onRename={() => setForm({ rename: f.id })} />
              </div>
            ))}
            <button type="button" className="nt-fi add" onClick={() => setForm({})}>+ New folder</button>
            <hr />
            <a className="nt-fi" href={hrefFor.notesAt("trash")} aria-current={trash ? "page" : undefined}>
              <Icon name="trash" />Trash<span className="n">{trashN}</span>
            </a>
          </nav>
          <div className="nt-main">
            {searching && found && found.items.length > 0 && (
              <div className="nt-lh">
                <b>{plural(found.items.length, "note")}{found.next ? "+" : ""}</b>
                <span>· {plural(matches, "match", "matches")} for “{sq}”, newest first</span>
                <span className="end"><button type="button" className="btn sm" onClick={() => setQ("")}>Clear</button></span>
              </div>
            )}
            {!searching && list != null && items.length > 0 && (
              <div className="nt-lh">
                <b>{trash ? "Trash" : current?.name ?? "All notes"}</b>
                <span>{trash ? `Notes here are deleted for good after ${TRASH_DAYS} days.` : current ? plural(current.count, "note") : "pinned first, then newest"}</span>
                {trash && (
                  <span className="end">
                    <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => setEmptying(true)}>Empty Trash…</button>
                  </span>
                )}
              </div>
            )}
            {emptying && (
              <div className="confirm" role="alertdialog" aria-labelledby="nt-empty">
                <p id="nt-empty"><b>Empty Trash?</b> {list?.next ? `${items.length}+ notes are` : `${plural(items.length, "note")} ${items.length === 1 ? "is" : "are"}`} deleted for good, with {items.length === 1 && !list?.next ? "its" : "their"} summaries, chats and versions. Recordings stay.</p>
                <div className="cbtns">
                  <button type="button" className="btn sm" onClick={() => setEmptying(false)}>Cancel</button>
                  <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void act(api.emptyNotesTrash).then(() => setEmptying(false))}>Empty Trash</button>
                </div>
              </div>
            )}
            {listBody}
          </div>
          {preview && selected && pane && (
            // stays mounted while Preview shows, so the thread and the typed question are kept
            <aside className="nt-prev" aria-label="Chat with your notes" hidden={pane !== "chat"}>{tabs}{chat()}</aside>
          )}
          {preview && selected && pane !== "chat" && <Preview key={selected} id={selected} folderName={folderName} tabs={tabs} />}
        </div>
      </section>
      {sheet && <ChatSheet onClose={() => setSheet(false)}>{chat(true)}</ChatSheet>}
    </main>
  );
}

/** 79-16b below 1600 px and on a phone: the workspace chat in a side sheet. */
function ChatSheet({ onClose, children }: { onClose: () => void; children: React.ReactNode }) {
  const dlg = useRef<HTMLDivElement>(null);
  // Declared before useDialogKeys: effects run in order, so this reads the opener before the input takes focus.
  useEffect(() => {
    const back = document.activeElement as HTMLElement | null;
    return () => back?.focus(); // focus returns to the Chat button
  }, []);
  useDialogKeys(dlg, onClose);
  return createPortal(
    <>
      <div className="li-back" aria-hidden="true" onMouseDown={(e) => (e.preventDefault(), onClose())} />
      <div className="nch-sheet" role="dialog" aria-modal="true" aria-labelledby="nch-sh" ref={dlg}>
        <div className="dh"><Icon name="ask" /><h2 id="nch-sh">Chat with your notes</h2><button type="button" className="iconbtn" aria-label="Close" onClick={onClose}><Icon name="x" /></button></div>
        <div className="db">{children}</div>
      </div>
    </>,
    document.body,
  );
}

/**
 * 79-9: one note's search hits (<= 3: Title · Your notes · Summary · Transcript + its part time). The snippet is the
 * server's HTML-escaped text with `<mark>`; `markedSnippet` keeps only `<mark>` and renders everything else as text.
 */
function SearchRow({ g, wide, cur, folder, folderName }: { g: NoteSearchGroup; wide: boolean; cur: boolean; folder?: string; folderName?: string }) {
  const n = g.note;
  const href = wide ? hrefFor.notesAt(folder, n.id) : hrefFor.note(n);
  return (
    <li className="nt-li" aria-current={cur ? "true" : undefined} onDoubleClick={wide ? () => navigate(hrefFor.note(n)) : undefined}>
      <div className="tt">
        {n.pinned && <Icon name="pin" />}
        <a href={href} {...dirOf(n.lang)}>{n.title}</a>
      </div>
      <div className="dt">{fmtDate(n.updated_at)}</div>
      {g.hits.map((h, i) => (
        <div className="hit" key={i}>
          <span className="k">{HIT[h.kind] ?? h.kind}</span>
          <span className="x" dir="auto">
            {h.kind === "transcript" && <PartRef r={h} note={n} />}
            {markedSnippet(h.snippet).map((p, k) => (p.mark ? <mark key={k}>{p.text}</mark> : <span key={k}>{p.text}</span>))}
          </span>
        </div>
      ))}
      <div className="mt"><Chips n={n} folderName={folderName} /></div>
    </li>
  );
}

function Chips({ n, folderName }: { n: NoteListItem; folderName?: string }) {
  const audio = n.jobs.length
    ? `${n.total_sec != null ? fmtChip(n.total_sec) : plural(n.jobs.length, "recording")}${n.jobs.length > 1 ? ` · ${n.jobs.length} parts` : ""}${n.jobs.every((j) => !j.audio_available) ? " · audio deleted" : ""}`
    : null;
  return (
    <>
      {folderName && <span className="nt-chip"><Icon name="folder" />{folderName}</span>}
      {audio ? (
        <span className="nt-chip"><Icon name="note" />{audio}</span>
      ) : (
        <span className="nt-chip"><Icon name="notes" />{n.recording_deleted_at ? `Recording deleted ${day(n.recording_deleted_at)}` : "Text only"}</span>
      )}
      {n.summary === "done" && <span className="nt-chip ok"><Icon name="spark" />Summary</span>}
      {n.summary === "stale" && <span className="nt-chip amb"><Icon name="spark" />Out of date</span>}
      {n.summary === "running" && <span className="nt-chip run"><Icon name="spark" />Writing</span>}
      {(n.origin === "mac" || n.origin === "linux") && <span className="nt-chip ask"><Icon name="dict" />From Whisper Dictate</span>}
    </>
  );
}

function NoteRow({ n, trash, wide, cur, folder, folderName, folders, busy, act }: {
  n: NoteListItem; trash: boolean; wide: boolean; cur: boolean; folder?: string; folderName?: string; folders: NoteFolder[]; busy: boolean; act: Act;
}) {
  const [forever, setForever] = useState(false);
  const m = useProviderMenu();
  const d = dirOf(n.lang);
  // ≥ 1600 px a click selects the row (the preview shows it); narrower, a click opens the note page.
  const href = wide ? hrefFor.notesAt(folder, n.id) : hrefFor.note(n);
  return (
    <li className="nt-li" aria-current={cur ? "true" : undefined} onDoubleClick={wide && !trash ? () => navigate(hrefFor.note(n)) : undefined}>
      <div className="tt">
        {n.pinned && <Icon name="pin" />}
        {trash ? <b {...d}>{n.title}</b> : <a href={href} {...d}>{n.title}</a>}
        {n.pinned && <span className="sr">(pinned)</span>}
      </div>
      <div className="dt">{trash && n.deleted_at ? `deleted ${day(n.deleted_at)}` : fmtDate(n.updated_at)}</div>
      {n.preview && <div className="pv" {...d}>{n.preview}</div>}
      <div className="mt">
        <Chips n={n} folderName={trash ? folders.find((f) => f.id === n.folder_id)?.name : folderName} />
        {trash && n.deleted_at && <span className="nt-chip amb">Deleted for good in {plural(purgeIn(n.deleted_at), "day")}</span>}
        {trash ? (
          <span className="nt-acts">
            <button type="button" className="btn sm" disabled={busy} onClick={() => void act(() => api.restoreNote(n.id))}>Restore</button>
            <button type="button" className="btn sm ghost danger" disabled={busy} onClick={() => setForever(true)}>Delete forever…</button>
          </span>
        ) : (
          <span className="nt-acts" ref={m.wrap}>
            <button ref={m.toggle} type="button" className="iconbtn" aria-label={`Actions for ${n.title}`} aria-haspopup="menu" aria-expanded={m.open}
              onClick={() => m.setOpen((o) => !o)}>
              <Icon name="more" />
            </button>
            {m.open && (
              <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={220}>
                <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label={`Actions for ${n.title}`}>
                  <a role="menuitem" href={hrefFor.note(n)} onClick={() => m.setOpen(false)}><Icon name="notes" />Open note</a>
                  <button type="button" role="menuitem" disabled={busy} onClick={() => { m.setOpen(false); void act(() => api.patchNote(n.id, { pinned: !n.pinned })); }}>
                    <Icon name="pin" />{n.pinned ? "Unpin" : "Pin"}
                  </button>
                  <div className="mh micro">Move to</div>
                  {folders.filter((f) => f.id !== n.folder_id).map((f) => (
                    <button key={f.id} type="button" role="menuitem" disabled={busy} onClick={() => { m.setOpen(false); void act(() => api.patchNote(n.id, { folder_id: f.id })); }}>
                      <Icon name="folder" />{f.name}
                    </button>
                  ))}
                  <hr />
                  <button type="button" role="menuitem" className="danger" disabled={busy} onClick={() => { m.setOpen(false); void act(() => api.deleteNote(n.id)); }}>
                    <Icon name="trash" />Move to Trash
                  </button>
                </div>
              </PortalMenu>
            )}
          </span>
        )}
      </div>
      {forever && (
        <div className="confirm rmc" role="alertdialog" aria-labelledby={`nt-f-${n.id}`}>
          <p id={`nt-f-${n.id}`}><b>Delete “{n.title}” for good?</b> Its text, summary, chats and versions can't be brought back. Its recordings stay in History.</p>
          <div className="cbtns">
            <button type="button" className="btn sm" onClick={() => setForever(false)}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void act(() => api.deleteNote(n.id, true)).then(() => setForever(false))}>Delete forever</button>
          </div>
        </div>
      )}
    </li>
  );
}

/** Folder ⋯: Rename · Move up · Delete folder… (its notes move to another folder; the three seeded ones can't be deleted). */
function FolderMenu({ f, folders, cur, busy, act, onRename }: { f: NoteFolder; folders: NoteFolder[]; cur?: string; busy: boolean; act: Act; onRename: () => void }) {
  const m = useProviderMenu();
  const [del, setDel] = useState(false);
  const others = folders.filter((x) => x.id !== f.id);
  const [pick, setTo] = useState("");
  // The picked folder may have gone (a live update): fall back to the first one left.
  const to = others.some((x) => x.id === pick) ? pick : others[0]?.id ?? "";
  const i = folders.findIndex((x) => x.id === f.id);
  return (
    <span className="nt-fm" ref={m.wrap}>
      <button ref={m.toggle} type="button" className="iconbtn" aria-label={`Actions for folder ${f.name}`} aria-haspopup="menu" aria-expanded={m.open}
        onClick={() => { setDel(false); m.setOpen((o) => !o); }}>
        <Icon name="more" />
      </button>
      {m.open && (
        <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={250} align="start">
          <div className="menu pmenu" role="menu" ref={m.menu} onKeyDown={m.onMenuKey} aria-label={`Folder ${f.name}`}>
            <button type="button" role="menuitem" onClick={() => { m.setOpen(false); onRename(); }}>Rename</button>
            {/* `position` = the folder's new 0-based place in the shown order; the server inserts it there and shifts the rest. */}
            <button type="button" role="menuitem" disabled={i < 1 || busy} onClick={() => {
              m.setOpen(false);
              void act(() => api.patchNoteFolder(f.id, { position: i - 1 }));
            }}>Move up</button>
            {!f.system && (
              <>
                <hr />
                <button type="button" role="menuitem" className="danger" aria-expanded={del} onClick={() => setDel(true)}><Icon name="trash" />Delete folder…</button>
                {del && (
                  // The select and button handle their own keys (the menu's arrow / Tab keys would close it).
                  <div className="nt-mv" onKeyDown={(e) => e.key !== "Escape" && e.stopPropagation()}>
                    <label>
                      {f.count ? `Its ${plural(f.count, "note")} ${f.count === 1 ? "moves" : "move"} to` : "Any notes from it in Trash move to"}
                      <select className="sel" value={to} autoFocus onChange={(e) => setTo(e.target.value)}>
                        {others.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                      </select>
                    </label>
                    <button type="button" className="btn sm dangerfill" disabled={busy || !to} onClick={() => {
                      m.setOpen(false);
                      void act(async () => {
                        await api.deleteNoteFolder(f.id, to);
                        if (cur === f.id) navigate(hrefFor.notesAt(to));
                      });
                    }}>Delete folder</button>
                  </div>
                )}
              </>
            )}
          </div>
        </PortalMenu>
      )}
    </span>
  );
}

/** 79-1M: the read-only preview of the selected note (≥ 1600 px only). */
function Preview({ id, folderName, tabs }: { id: string; folderName: (id: string) => string; tabs?: React.ReactNode }) {
  const [n, setN] = useState<Note | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = async () => {
    try {
      setN(await api.note(id));
      setErr(null);
    } catch (e) {
      setErr(notesError(e));
    }
  };
  useEffect(() => void load(), []); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("notes", load);
  if (err) return <aside className="nt-prev">{tabs}<SysError onRetry={() => void load()}>Couldn't load this note. {err}</SysError></aside>;
  if (!n) return <aside className="nt-prev">{tabs}<SkeletonRows rows={4} label="Loading the note…" /></aside>;
  const s = n.summary_detail;
  return (
    <aside className="nt-prev" aria-label={`Preview: ${n.title}`}>
      {tabs}
      <div className="nt-ph">
        <Chips n={n} folderName={folderName(n.folder_id)} />
        <span className="end">
          <span className="nt-sub">or double-click the row</span>
          <a className="btn sm primary" href={hrefFor.note(n)}>Open note</a>
        </span>
      </div>
      <h3 {...dirOf(n.lang)}>{n.title}</h3>
      <span className="nt-sub nt-when">{fmtDate(n.created_at)}{n.jobs.length > 0 && ` · ${n.jobs.map((j) => j.filename).join(", ")}`}</span>
      <div className="nt-pb" {...dirOf(n.lang)}>
        {s?.purpose && <><h4>AI summary · purpose</h4><p>{s.purpose}</p></>}
        {!!s?.next_steps.length && (
          <><h4>Immediate next steps</h4>
            <ul>{s.next_steps.map((x, i) => <li key={i}>{x.owner && <span className="nt-chip who">{x.owner}</span>} {x.text} <PartRef r={x} note={n} /></li>)}</ul></>
        )}
        {!!s?.outcomes.length && <><h4>Major outcomes</h4><ul>{s.outcomes.map((x, i) => <li key={i}>{x}</li>)}</ul></>}
        {/* shortcut: the body shows as plain Markdown text, clamped to 12 lines (.nt-pb .nt-body); format it if owners ask */}
        {n.body.trim() && <><h4>Your notes</h4><p className="nt-body">{n.body}</p></>}
      </div>
      <p className="nt-sub">Read-only preview · edit, ask and export on the note page.</p>
    </aside>
  );
}

/**
 * P9 Q2 (approved 13 Nov): `#/note/{id}` — the 79-2 A note page for a note without a recording: the KPI cards, the note
 * bar, no job header (or the "Recording deleted" line when its recording went), tabs `Your notes · AI Summary`.
 */
export function NotePage({ id, tab = "notes" }: { id: string; tab?: JobTab }) {
  const { note: n, setNote, err, load } = useNote(id);
  const t = tab === "summary" ? "summary" : "notes";
  return (
    <main className="page" id="p-job">
      <Kpis />
      <RuntimeLine />
      {err ? (
        <section className="card"><SysError onRetry={() => void load()}>Couldn't load this note. {err}</SysError></section>
      ) : !n ? (
        <section className="card job"><SkeletonRows rows={3} label="Loading the note…" /></section>
      ) : (
        <section className="card job done hub" aria-label={n.title}>
          <NoteBar note={n} onNote={setNote} />
          {n.recording_deleted_at && (
            <div className="ch jh">
              <span className="fic"><Icon name="note" size={12} /></span>
              <div className="fname"><small>Recording deleted {day(n.recording_deleted_at)} — your notes, the AI summary and questions are kept.</small></div>
            </div>
          )}
          <div className="jtabs">
            <TabStrip tabs={[{ id: "notes" as const, label: "Your notes" }, { id: "summary" as const, label: "AI Summary" }]} value={t}
              onChange={(x) => (rememberNoteTab(x), navigate(hrefFor.noteTab(id, x)))} label={`${n.title} views`} idPrefix="jtab" panelPrefix="jpanel" />
          </div>
          <div className="jpanel" role="tabpanel" id={`jpanel-${t}`} aria-labelledby={`jtab-${t}`} tabIndex={0}>
            {t === "notes" ? <NoteEditor key={n.id} note={n} onNote={setNote} /> : (
              <div className="nsplit">
                <NoteSummary note={n} />
                <NoteChat key={n.id} noteId={n.id} notes={[n]} ro={!!n.deleted_at} />
              </div>
            )}
          </div>
        </section>
      )}
    </main>
  );
}
