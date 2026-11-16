import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useChange } from "../api/changes";
import type { Chat, ChatCitation, ChatItem, ChatMessage, NoteFolder, NoteListItem, TextModelState } from "../api/types";
import { copyText } from "../lib/clipboard";
import { fmtDate, plural } from "../lib/format";
import { hrefFor } from "../lib/router";
import { CloudIcon } from "./Cloud";
import { PortalMenu, useProviderMenu } from "./ExportBar";
import { Icon } from "./Icons";
import { dirOf, notesError } from "./NoteBar";
import { TEXT_MODEL, TimeRef, codeOf } from "./NoteSummary";
import { SkeletonRows } from "./SysStates";

type CiteNote = Pick<NoteListItem, "id" | "title" | "jobs" | "lang">;

const REFUSE: Record<string, string> = {
  no_text_model: "No text model yet — set one up in System → Text model.",
  cloud_off: "Your text model is a Cloud model and sending text to the cloud is off. Turn it on, or pick a local model, in System → Text model.",
  running: "Still answering the last question — wait for it, then send this one.",
  busy: "Two note AI runs are already going — try again in a moment.",
  too_long: "A question is up to 500 characters.",
};
const KIND = { notes: "Your notes", summary: "AI summary", transcript: "Transcript" } as const;

/** `[n]` in the plain answer text → a superscript cite when that citation exists (the text is never HTML). */
const withCites = (t: string, cites: ChatCitation[]) =>
  t.split(/\[(\d+)\]/).map((x, i) => (i % 2 === 0 ? x : cites.some((c) => c.n === +x) ? <sup key={i}>{x}</sup> : `[${x}]`));

function failLine(e: ChatMessage["error"]): string {
  return e?.detail || "This answer couldn't be written.";
}

/**
 * P9 F4 — 79-16 chat (approved 11 Nov): saved threads about one note (79-16a, beside the summary) or across the notes
 * (79-16b, scope All notes / a folder). A chat is made on the first Send, so New chat never leaves empty threads behind.
 * Answers are polled every second while running (contract: 202 + poll; the `notes` topic also fires).
 */
export function NoteChat({ noteId, folder, notes, folders, ro, bare }: {
  /** Set = the chat about this note; unset = the workspace chat. */
  noteId?: string;
  /** Workspace: the scope to start in ("" / undefined = All notes). */
  folder?: string;
  /** Titles and parts for the cites (the note itself on its page; the listed notes on the Notes page). */
  notes: CiteNote[];
  folders?: NoteFolder[];
  ro?: boolean;
  /** In the side sheet, which carries the title itself. */
  bare?: boolean;
}) {
  const [fold, setFold] = useState(folder ?? "");
  const [items, setItems] = useState<ChatItem[] | null>(null);
  const [chat, setChat] = useState<Chat | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [refused, setRefused] = useState<{ code: string; text: string } | null>(null);
  const [del, setDel] = useState(false);
  const [tm, setTm] = useState<TextModelState | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const seq = useRef(0); // only the newest chat read may set the thread
  const opened = useRef(false);
  const m = useProviderMenu();

  const open = async (id: string, poll = false) => {
    const my = ++seq.current;
    try {
      const c = await api.noteChat(id);
      if (my !== seq.current) return;
      setChat(c);
      if (!noteId) setFold(c.folder_id ?? "");
    } catch (e) {
      if (my !== seq.current) return;
      if (codeOf(e) === "chat_not_found") setChat(null); // deleted elsewhere
      else if (poll) setChat((c) => c && { ...c }); // keep the thread; a new object re-arms the 1 s poll
      else setErr(notesError(e));
    }
  };
  const load = async () => {
    try {
      const l = await api.noteChats(noteId ? { note_id: noteId } : {});
      setItems(l);
      setErr(null);
      // The newest saved chat opens first (79-16a); afterwards a reload only refreshes the open one.
      if (!opened.current) {
        opened.current = true;
        if (l[0]) await open(l[0].id);
      } else if (chat) await open(chat.id);
    } catch (e) {
      setErr(notesError(e));
    }
  };
  useEffect(() => {
    void load();
    api.textModel().then(setTm, () => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useChange("notes", load);
  const running = chat?.messages.some((x) => x.status === "running");
  useEffect(() => {
    if (!running || !chat) return;
    const t = setTimeout(() => void open(chat.id, true), 1000);
    return () => clearTimeout(t);
  }, [chat]); // eslint-disable-line react-hooks/exhaustive-deps

  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true);
    setRefused(null);
    let made: string | null = null;
    try {
      let id = chat?.id;
      if (!id) {
        const c = await api.createNoteChat(noteId ? { note_id: noteId } : fold ? { folder_id: fold } : {});
        id = made = c.id;
        setChat(c);
      }
      const my = ++seq.current;
      const c = await api.askNoteChat(id, q);
      if (my === seq.current) setChat(c);
      setText(""); // kept on a refusal, so the question is never lost
      void api.noteChats(noteId ? { note_id: noteId } : {}).then(setItems, () => {});
    } catch (x) {
      const code = codeOf(x) ?? "";
      setRefused({ code, text: REFUSE[code] ?? notesError(x) });
      // A refused first question leaves no empty chat behind (it would count toward the 50 kept).
      if (made) {
        const gone = made;
        ++seq.current;
        setChat(null);
        await api.deleteNoteChat(gone).catch(() => {});
        void api.noteChats(noteId ? { note_id: noteId } : {}).then(setItems, () => {});
      }
    }
    setBusy(false);
  };
  const newChat = () => {
    ++seq.current;
    setChat(null);
    setRefused(null);
    setDel(false);
  };
  const remove = async () => {
    if (!chat) return;
    setBusy(true);
    try {
      await api.deleteNoteChat(chat.id);
      newChat();
      setItems((l) => l && l.filter((x) => x.id !== chat.id));
    } catch (x) {
      setRefused({ code: codeOf(x) ?? "", text: notesError(x) });
    }
    setBusy(false);
  };
  const copy = async (id: string, t: string) => setCopied((await copyText(t)) ? id : null);

  const noteOf = (id: string) => notes.find((n) => n.id === id);
  const noModel = !!tm && !tm.ready && !!tm.reason && tm.source !== "cloud";
  const total = (folders ?? []).reduce((a, f) => a + f.count, 0);
  const msgs = chat?.messages ?? [];

  const cite = (c: ChatCitation) => {
    const n = noteOf(c.note_id);
    return (
      <li key={c.n}>
        <b>{c.n}</b>
        {/* shortcut: a cited note outside the listed ones shows "Open the note" (no title); fetch titles if owners ask */}
        {!noteId && <a className="nt" href={n ? hrefFor.note(n) : hrefFor.noteTab(c.note_id, "notes")} {...dirOf(n?.lang ?? null)}>{n?.title ?? "Open the note"}</a>}
        {c.t != null && c.job_id ? <TimeRef r={c} note={n ?? null} /> : <span className="k">{KIND[c.kind] ?? c.kind}</span>}
        {c.quote && <span className="q" dir="auto">“{c.quote}”</span>}
      </li>
    );
  };
  const bubble = (x: ChatMessage, i: number) => {
    if (x.role === "user") return <div key={x.id} className="nch-msg me" dir="auto">{x.text}</div>;
    if (x.status === "running") return <div key={x.id} className="nch-msg ai"><span className="nt-chip run">Answering…</span></div>;
    if (x.status === "failed") {
      return (
        <div key={x.id} className="nch-msg ai bad" role="alert">
          <span><Icon name="alert" />{failLine(x.error)}</span>
        </div>
      );
    }
    const follows = msgs.slice(0, i).some((y) => y.role === "assistant");
    const none = !x.citations.length;
    return (
      <div key={x.id} className={`nch-msg ai${none ? " none" : ""}`}>
        <span dir="auto">{withCites(x.text, x.citations)}</span>
        {!none && <ol className="nch-cites">{x.citations.map(cite)}</ol>}
        <div className="m" dir="ltr">
          {x.cloud && <span className="nt-chip"><CloudIcon className="i" />cloud{x.provider ? ` · ${x.provider}` : ""}</span>}
          <span>{[x.model, !x.cloud && (x.engine === "builtin" ? "built-in" : x.engine ? "local" : ""), follows && "follows on from the question above"].filter(Boolean).join(" · ")}</span>
          {!none && (
            <button type="button" className="btn sm" onClick={() => void copy(x.id, x.text)}>
              <Icon name="copy" />{copied === x.id ? "Copied" : "Copy"}
            </button>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="nch">
      <div className="nch-h">
        {!bare && <h3><Icon name="ask" />{noteId ? "Chat about this note" : "Chat with your notes"}</h3>}
        <span className="end" ref={m.wrap}>
          {!noteId && folders && (
            <select className="sel" aria-label="Chat scope" value={fold} disabled={busy}
              onChange={(e) => (setFold(e.target.value), newChat())}>
              <option value="">All notes · {total}</option>
              {folders.map((f) => <option key={f.id} value={f.id}>{f.name} · {f.count}</option>)}
            </select>
          )}
          {!!items?.length && (
            <button ref={m.toggle} type="button" className="btn sm" aria-haspopup="menu" aria-expanded={m.open} title="Saved chats" onClick={() => m.setOpen((o) => !o)}>
              <Icon name="hist" />Chats · {items.length}<Icon name="chev" />
            </button>
          )}
          {m.open && items && (
            <PortalMenu anchor={m.toggle} onClose={() => m.setOpen(false)} width={260}>
              <div className="menu pmenu nch-threads" role="menu" ref={m.menu} aria-label="Saved chats"
                // Esc closes only this menu, not the side sheet around it
                onKeyDown={(e) => (e.key === "Escape" && e.stopPropagation(), m.onMenuKey(e))}>
                {items.map((c) => (
                  <button key={c.id} type="button" role="menuitem" aria-current={c.id === chat?.id ? "true" : undefined}
                    onClick={() => { m.setOpen(false); setRefused(null); setDel(false); void open(c.id); }}>
                    <b dir="auto">{c.title}</b><span>{fmtDate(c.updated_at)} · {plural(c.message_count, "message")}</span>
                  </button>
                ))}
                {chat && !ro && (
                  <>
                    <hr />
                    <button type="button" role="menuitem" className="danger" onClick={() => { m.setOpen(false); setDel(true); }}>
                      <Icon name="trash" />Delete this chat…
                    </button>
                  </>
                )}
              </div>
            </PortalMenu>
          )}
          {!ro && <button type="button" className="btn sm" disabled={busy} onClick={newChat}>+ New chat</button>}
        </span>
      </div>
      <p className="nch-ctx">{noteId ? "Answers come only from this note · the chat is saved with it" : "Answers come only from your notes, their summaries and transcripts · every claim is cited"}</p>
      {del && chat && (
        <div className="confirm" role="alertdialog" aria-labelledby="nch-del">
          <p id="nch-del"><b>Delete “{chat.title}”?</b> Its questions and answers can't be brought back.</p>
          <div className="cbtns">
            <button type="button" className="btn sm" onClick={() => setDel(false)}>Cancel</button>
            <button type="button" className="btn sm dangerfill" disabled={busy} onClick={() => void remove()}>Delete chat</button>
          </div>
        </div>
      )}
      {err ? (
        <div className="spstrip bad" role="alert"><Icon name="alert" /><span>Couldn't load the chats. {err}</span><button type="button" className="btn sm" onClick={() => void load()}>Try again</button></div>
      ) : items == null ? (
        <SkeletonRows rows={2} label="Loading the chats…" />
      ) : (
        <div className="nch-thread" aria-live="polite">
          {msgs.length ? msgs.map(bubble) : (
            <p className="nt-sub">Try “What did we decide?” or “Who said they'd do what?”. Each answer points to the lines it used.</p>
          )}
        </div>
      )}
      {tm?.source === "cloud" && (
        <div className="spstrip nch-cloud">
          <CloudIcon className="i" />
          <span>{tm.cloud_allowed ? "Cloud text model: your notes and transcripts leave this machine for each answer." : "Cloud text model: sending text to the cloud is off — turn it on in System → Text model."}</span>
        </div>
      )}
      {noModel && (
        <div className="spstrip" role="status">
          <Icon name="alert" /><span>{tm?.reason}</span><a className="btn sm" href={TEXT_MODEL}>Open System → Text model</a>
        </div>
      )}
      {refused && (
        <div className="spstrip bad" role="alert">
          <Icon name="alert" /><span>{refused.text}</span>
          {(refused.code === "cloud_off" || refused.code === "no_text_model") && <a className="btn sm" href={TEXT_MODEL}>Open System → Text model</a>}
        </div>
      )}
      {ro ? (
        <p className="nt-sub">This note is in Trash — restore it to ask about it.</p>
      ) : (
        <form className="nch-comp" onSubmit={(e) => void send(e)}>
          <input className="nch-in" type="text" maxLength={500} value={text} onChange={(e) => setText(e.target.value)} dir="auto"
            aria-label={noteId ? "Ask about this note" : "Ask your notes"}
            placeholder={noteId ? (msgs.length ? "Ask a follow-up…" : "Ask about this note…") : "Ask your notes…"} />
          <button type="submit" className="btn primary" disabled={busy || running || noModel || !text.trim()}>Send</button>
        </form>
      )}
    </div>
  );
}
