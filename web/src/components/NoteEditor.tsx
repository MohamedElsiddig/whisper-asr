import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError } from "../api/client";
import { upsertJob, useStore } from "../api/store";
import type { Note, NoteSend, NoteTemplate, NoteVersion, NoteVersionText, TextModelState } from "../api/types";
import { fmtDate, fmtTimeHM, plural } from "../lib/format";
import { hrefFor, navigate } from "../lib/router";
import { Icon } from "./Icons";
import { day, dirOf, notesError } from "./NoteBar";
import { refusal, TimeRef } from "./NoteSummary";
import { linkLabel, SERVICE } from "./SendDialog";
import { arabicOf } from "../lib/noteTemplates";

/*
 * P9 79-3 A (approved 11 Nov): a light rich editor — H · B · I | list · checklist · link — stored as Markdown.
 * A contenteditable with the browser's own editing commands (no dependency); the body is turned into Markdown with
 * `htmlToMd` and back with `mdToHtml` (the subset: `## heading`, **bold**, *italic*, `code`, [link](url), `- list`,
 * `1. list`, `- [ ] / - [x] checklist`; anything else stays plain text).
 * shortcut: a literal `*` or `[` in the text is read as formatting on the way back; escape it if owners trip over it.
 */
const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const SAFE_URL = /^(https?:|mailto:)/i;
function inl(s: string): string {
  return esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, u) => (SAFE_URL.test(u) ? `<a href="${u}">${t}</a>` : m))
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<i>$2</i>");
}
const BOX = (on: boolean, off = false) => `<input type="checkbox" contenteditable="false" aria-label="Done"${on ? " checked" : ""}${off ? " disabled" : ""}>`;

/** Markdown → the editor's HTML. Every piece of text is escaped; only http(s) / mailto become links (others stay text).
 *  `readOnly` disables the checkboxes (Trash, a past version). */
export function mdToHtml(md: string, readOnly = false): string {
  let html = "", list: "ul" | "ck" | "ol" | null = null, para: string[] = [];
  const endPara = () => {
    if (para.length) html += `<p>${para.map(inl).join("<br>")}</p>`;
    para = [];
  };
  const endList = () => {
    if (list) html += list === "ol" ? "</ol>" : "</ul>";
    list = null;
  };
  const open = (k: "ul" | "ck" | "ol") => {
    endPara();
    if (list === k) return;
    endList();
    html += k === "ol" ? "<ol>" : k === "ck" ? '<ul class="ck">' : "<ul>";
    list = k;
  };
  for (const l of md.replace(/\r/g, "").split("\n")) {
    let m: RegExpMatchArray | null;
    if (!l.trim()) (endPara(), endList());
    else if ((m = l.match(/^#{1,6}\s+(.*)$/))) (endPara(), endList(), (html += `<h3>${inl(m[1])}</h3>`));
    else if ((m = l.match(/^\s*[-*]\s+\[([ xX])\]\s?(.*)$/))) (open("ck"), (html += `<li>${BOX(m[1] !== " ", readOnly)}${inl(m[2])}</li>`));
    else if ((m = l.match(/^\s*[-*]\s+(.*)$/))) (open("ul"), (html += `<li>${inl(m[1])}</li>`));
    else if ((m = l.match(/^\s*\d+[.)]\s+(.*)$/))) (open("ol"), (html += `<li>${inl(m[1])}</li>`));
    else (endList(), para.push(l));
  }
  endPara();
  endList();
  return html;
}

const BLOCK = /^(P|DIV|H[1-6]|UL|OL|BLOCKQUOTE|PRE)$/;
function inline(n: Node): string {
  if (n.nodeType === Node.TEXT_NODE) return (n.textContent ?? "").replace(/ /g, " ");
  if (!(n instanceof HTMLElement)) return "";
  const t = n.tagName;
  if (t === "BR") return "\n";
  if (t === "INPUT") return "";
  const s = [...n.childNodes].map(inline).join("");
  if (!s.trim()) return s;
  if (t === "B" || t === "STRONG") return `**${s}**`;
  if (t === "I" || t === "EM") return `*${s}*`;
  if (t === "CODE") return `\`${s}\``;
  if (t === "A") return `[${s}](${(n.getAttribute("href") ?? "").replace(/[()\s]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0")}`)})`;
  return s;
}
/** The editor's HTML → Markdown (the subset above). */
export function htmlToMd(root: HTMLElement): string {
  const out: string[] = [];
  const walk = (el: HTMLElement) => {
    let line = "";
    const flush = () => {
      if (line.trim()) out.push(line.replace(/^\n+|\s+$/g, ""));
      line = "";
    };
    for (const n of el.childNodes) {
      if (!(n instanceof HTMLElement) || !BLOCK.test(n.tagName)) {
        line += inline(n);
        continue;
      }
      flush();
      const t = n.tagName;
      if (/^H[1-6]$/.test(t)) {
        const h = inline(n).trim();
        if (h) out.push(`## ${h}`);
      } else if (t === "UL" || t === "OL") {
        const ck = n.classList.contains("ck");
        const items = [...n.children].filter((li) => li.tagName === "LI").map((li, i) => {
          const box = li.querySelector<HTMLInputElement>("input[type=checkbox]");
          const pre = ck || box ? `- [${box?.checked ? "x" : " "}] ` : t === "OL" ? `${i + 1}. ` : "- ";
          return pre + inline(li).replace(/\n+/g, " ").trim();
        });
        if (items.length) out.push(items.join("\n"));
      } else walk(n);
    }
    flush();
  };
  walk(root);
  return out.join("\n\n");
}

/** Whether `a` and `b` are the same Markdown once both went through the editor (what a save would send). */
const same = (a: string, b: string) => {
  const d = document.createElement("div");
  d.innerHTML = mdToHtml(b);
  return a === htmlToMd(d);
};

/** "Today 13:40" · "Yesterday 17:12" · "10 Nov 09:03", as the versions list is drawn. */
const when = (iso: string) => {
  const d = new Date(iso).toDateString(), t = new Date();
  const k = d === t.toDateString() ? "Today" : d === new Date(+t - 86_400_000).toDateString() ? "Yesterday" : null;
  return k ? `${k} ${fmtTimeHM(iso)}` : fmtDate(iso);
};
/** Text that left the editor unsaved (the leave-save failed or hit a conflict), kept in this browser per note. */
const DRAFT = (id: string) => `notes.draft.${id}`;
export const draft = {
  get(id: string): { body: string; at: string } | null {
    try {
      return JSON.parse(localStorage.getItem(DRAFT(id)) ?? "null");
    } catch {
      return null;
    }
  },
  put(id: string, body: string) {
    try {
      localStorage.setItem(DRAFT(id), JSON.stringify({ body, at: new Date().toISOString() }));
    } catch {
      /* storage full or off: the leave-save is the only copy */
    }
  },
  drop(id: string) {
    try {
      localStorage.removeItem(DRAFT(id));
    } catch {
      /* nothing kept */
    }
  },
};
type Save ={ k: "saved"; at: string } | { k: "saving" } | { k: "conflict"; theirs: Note } | { k: "failed"; retry: boolean; msg?: string };
const RETRY_MS = 5000;
const DEBOUNCE_MS = 1000;

/**
 * 79-3 A: the Your notes tab — toolbar, ● Saved hh:mm, Versions · N, the text, Marks from the recording. Autosave 1 s
 * after typing stops (`PATCH` with `base_updated_at`); 409 `edited_elsewhere` = the amber "changed in another tab"
 * strip (Show theirs / Keep mine); no answer = the red "couldn't save" strip, retried every 5 s, the text stays here.
 * A note in Trash is read-only.
 */
export function NoteEditor({ note, onNote }: { note: Note; onNote: (n: Note) => void }) {
  const ro = !!note.deleted_at;
  const ed = useRef<HTMLDivElement>(null);
  /** The server version the text here sits on, and the Markdown last loaded into / saved from the editor. */
  const base = useRef(note.updated_at);
  const shown = useRef<string | null>(null);
  const dirty = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [st, setSt] = useState<Save>({ k: "saved", at: note.updated_at });
  const [empty, setEmpty] = useState(!note.body.trim());
  const [fmt, setFmt] = useState({ b: false, i: false });
  const [vers, setVers] = useState<NoteVersion[] | null | "err">(null);
  const [showVers, setShowVers] = useState(false);
  const versBtn = useRef<HTMLButtonElement>(null);
  const [pv, setPv] = useState<{ v: NoteVersion; text?: NoteVersionText; err?: boolean } | null>(null);
  const [kept, setKept] = useState<{ body: string; at: string } | null>(null);
  /** #84: a refused Draft / Find speakers click (its text), and a Draft click on its way. */
  const [drErr, setDrErr] = useState<string | null>(null);
  const [drBusy, setDrBusy] = useState(false);
  const [tm, setTm] = useState<TextModelState | null>(null);
  /** #92-3: the template just applied (its strip + Undo last until the text changes). */
  const [tpl, setTpl] = useState<{ name: string; body: string; ar: boolean } | null>(null);
  const templates = useStore((x) => x.settings?.note_templates) ?? [];
  // A draft left by an earlier visit: offered while it differs from the note (a late leave-save that landed drops it).
  useEffect(() => {
    const d = draft.get(note.id);
    if (d && same(d.body, note.body)) draft.drop(note.id);
    setKept(d && !same(d.body, note.body) ? d : null);
  }, [note.id, note.body]);

  const load = (n: Note) => {
    if (!ed.current) return;
    ed.current.innerHTML = mdToHtml(n.body, ro);
    shown.current = n.body;
    base.current = n.updated_at;
    dirty.current = false;
    setEmpty(!n.body.trim());
  };
  // A newer note from the server (a save here, the note bar, another tab): the same text only moves the base; other
  // text replaces the editor's unless something here is unsaved (then the next save answers 409 → the strip).
  useEffect(() => {
    if (shown.current === note.body) base.current = note.updated_at;
    else if (!dirty.current) {
      load(note);
      setSt({ k: "saved", at: note.updated_at });
    }
  }, [note.body, note.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps

  /** One save at a time: a second one waits for the first, so it sends the new base (never a 409 against itself). */
  const inflight = useRef<Promise<unknown> | null>(null);
  const onNoteRef = useRef(onNote);
  onNoteRef.current = onNote;
  // Trash ↔ restored while open: the checkboxes follow.
  useEffect(() => ed.current?.querySelectorAll("input").forEach((i) => void (i.disabled = ro)), [ro]);
  const save = async (): Promise<void> => {
    clearTimeout(timer.current);
    while (inflight.current) await inflight.current.catch(() => {});
    if (!dirty.current || !ed.current || ro) return;
    const body = htmlToMd(ed.current);
    dirty.current = false;
    // Typed back to what is saved: nothing to send (and a failed strip goes).
    if (same(body, shown.current ?? "")) return setSt({ k: "saved", at: base.current });
    setSt({ k: "saving" });
    const req = api.patchNote(note.id, { body, base_updated_at: base.current });
    inflight.current = req;
    try {
      const n = await req;
      shown.current = body;
      base.current = n.updated_at;
      draft.drop(note.id);
      onNote(n);
      if (!dirty.current) setSt({ k: "saved", at: n.updated_at });
    } catch (e) {
      dirty.current = true;
      const code = e instanceof ApiError ? (e.body as { code?: string } | null)?.code : undefined;
      if (code === "edited_elsewhere") setSt({ k: "conflict", theirs: (e as ApiError & { body: { note: Note } }).body.note });
      // No answer or a server error: retry. A refusal (too long, in Trash) won't change by retrying.
      else setSt({ k: "failed", retry: !(e instanceof ApiError) || e.status >= 500, msg: e instanceof ApiError && e.status < 500 ? notesError(e) : undefined });
    } finally {
      if (inflight.current === req) inflight.current = null;
    }
  };
  /** A restore/undo that lost to a save from another tab shows the same conflict strip as a save. */
  const restoreFailed = (e: unknown) => {
    const code = e instanceof ApiError ? (e.body as { code?: string } | null)?.code : undefined;
    if (code === "edited_elsewhere") setSt({ k: "conflict", theirs: (e as ApiError & { body: { note: Note } }).body.note });
    else setSt({ k: "failed", retry: false, msg: notesError(e) });
  };
  const saveRef = useRef(save);
  saveRef.current = save;
  useEffect(() => {
    if (st.k !== "failed" || !st.retry) return;
    const t = setTimeout(() => void saveRef.current(), RETRY_MS);
    return () => clearTimeout(t);
  }, [st]);
  // Leaving the page (another tab of the hub, another route) saves what is still unsaved; closing the browser warns.
  useEffect(() => {
    const el = ed.current;
    const warn = (e: BeforeUnloadEvent) => dirty.current && e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => {
      removeEventListener("beforeunload", warn);
      clearTimeout(timer.current);
      if (!dirty.current || !el || ro) return;
      const body = htmlToMd(el);
      if (same(body, shown.current ?? "")) return;
      // The text is kept in this browser until the save lands (a 409, no answer, or a strip still open leaves it there
      // for the next open: "Your unsaved text from hh:mm"). The page keeps the answer, so coming back to this tab shows
      // the saved text on the right base; changed elsewhere meanwhile: theirs is shown, with the draft strip on top.
      draft.put(note.id, body);
      void (inflight.current ?? Promise.resolve()).catch(() => {})
        .then(() => api.patchNote(note.id, { body, base_updated_at: base.current }))
        .then((n) => (draft.drop(note.id), onNoteRef.current(n)), (e) => {
          const theirs = e instanceof ApiError ? (e.body as { note?: Note } | null)?.note : undefined;
          if (theirs) onNoteRef.current(theirs);
        });
    };
  }, [note.id, ro]);

  const changed = () => {
    const el = ed.current;
    if (!el) return;
    // A new line in a checklist gets its box.
    el.querySelectorAll("ul.ck > li").forEach((li) => li.querySelector("input") || li.insertAdjacentHTML("afterbegin", BOX(false)));
    dirty.current = true; // compared with the saved text when the save runs
    setTpl(null);
    const isEmpty = !el.textContent?.trim() && !el.querySelector("input,li");
    // The browser leaves a <br> / empty block behind; clearing it puts the hint right after the caret (79-3 empty).
    if (isEmpty && el.innerHTML) el.innerHTML = "";
    setEmpty(isEmpty);
    if (st.k === "conflict") return; // the strip decides
    if (st.k !== "failed") setSt({ k: "saving" });
    clearTimeout(timer.current);
    timer.current = setTimeout(() => void saveRef.current(), DEBOUNCE_MS);
  };
  useEffect(() => {
    const on = () => {
      if (!ed.current?.contains(document.getSelection()?.anchorNode ?? null)) return;
      setFmt({ b: document.queryCommandState?.("bold") ?? false, i: document.queryCommandState?.("italic") ?? false });
    };
    document.addEventListener("selectionchange", on);
    return () => document.removeEventListener("selectionchange", on);
  }, []);

  const exec = (cmd: string, arg?: string) => {
    ed.current?.focus();
    document.execCommand(cmd, false, arg);
    changed();
  };
  const heading = () => {
    const b = document.getSelection()?.anchorNode;
    const inH = (b instanceof Element ? b : b?.parentElement)?.closest("h1,h2,h3,h4,h5,h6");
    exec("formatBlock", inH ? "p" : "h3");
  };
  const checklist = () => {
    ed.current?.focus();
    document.execCommand("insertUnorderedList");
    const a = document.getSelection()?.anchorNode;
    (a instanceof Element ? a : a?.parentElement)?.closest("ul")?.classList.add("ck");
    changed();
  };
  const link = () => {
    const u = prompt("Link address (https://…)");
    if (u && SAFE_URL.test(u.trim())) exec("createLink", u.trim());
  };
  const openVersions = async () => {
    setShowVers((v) => !v);
    setPv(null);
    if (showVers) return;
    setVers(null);
    try {
      setVers(await api.noteVersions(note.id));
    } catch {
      setVers("err");
    }
  };
  /** 79-3 versions: a past version opens read-only in the editor's place, with Restore this version. */
  const view = async (v: NoteVersion) => {
    setPv({ v });
    try {
      const text = await api.noteVersion(note.id, v.n);
      setPv((p) => (p?.v.n === v.n ? { v, text } : p));
    } catch {
      setPv((p) => (p?.v.n === v.n ? { v, err: true } : p));
    }
  };
  const restore = async (v: NoteVersion) => {
    await save(); // the restore keeps the current text as a version; unsaved typing goes in first
    if (dirty.current) return; // it didn't save: the strip says why, the typing stays
    try {
      const n = await api.restoreNoteVersion(note.id, v.n, base.current);
      setPv(null);
      load(n);
      onNote(n);
      setSt({ k: "saved", at: n.updated_at });
      setVers(await api.noteVersions(note.id));
    } catch (e) {
      restoreFailed(e);
    }
  };

  // #84 (approved 16 Nov): Draft from what I said — a strip above an empty Your notes (84-1), the drafted badge + Undo (84-2).
  const vo = note.owner_voice, dr = note.draft, part = note.jobs[0];
  // "too little speech" is hidden (owner, 16 Nov); a note without a recording has no voice to draft from.
  const offer = empty && !ro && !pv && !!part && !!vo && vo !== "too_little";
  useEffect(() => {
    if (offer && vo === "found" && !tm) api.textModel().then(setTm, () => {});
  }, [offer, vo]); // eslint-disable-line react-hooks/exhaustive-deps
  const startDraft = async () => {
    setDrErr(null);
    setDrBusy(true);
    try {
      onNote({ ...note, draft: await api.draftNote(note.id) });
    } catch (e) {
      setDrErr(refusal(e).text);
    } finally {
      setDrBusy(false);
    }
  };
  // shortcut: Find speakers runs on the first part without speakers (NotePart has no speakers status); the server refuses the rest.
  const noSpk = note.jobs.find((j) => j.speakers == null && j.audio_available);
  const findSpeakers = async () => {
    if (!noSpk) return;
    setDrErr(null);
    try {
      upsertJob(await api.speakers.run(noSpk.id));
      navigate(hrefFor.jobTab(noSpk.id, "speakers"));
    } catch (e) {
      setDrErr(notesError(e));
    }
  };
  /** Full draft: back to an empty note. Append: the version just before the newest `ai_todos` one (the text before the to-dos). */
  const undo = async () => {
    try {
      let n: Note;
      if (note.ai_draft) n = await api.patchNote(note.id, { body: "", base_updated_at: note.updated_at });
      else {
        const vs = (await api.noteVersions(note.id)).sort((a, b) => b.n - a.n);
        const ai = vs.find((x) => x.label === "ai_todos");
        const v = ai && vs.find((x) => x.n < ai.n);
        if (!v) return setSt({ k: "failed", retry: false, msg: "the text before the to-dos isn't in Versions any more — remove them by hand." });
        n = await api.restoreNoteVersion(note.id, v.n, base.current);
      }
      load(n);
      onNote(n);
      setSt({ k: "saved", at: n.updated_at });
      ed.current?.focus();
    } catch (e) {
      restoreFailed(e);
    }
  };
  /** #92-3: one PATCH with the template (an Arabic note gets an untouched built-in's Arabic headings); Undo = back to ''. */
  const applyTpl = async (t: NoteTemplate | null) => {
    const ar = t && note.lang === "ar" ? arabicOf(t) : null;
    const body = t ? (ar ?? t.body) : "";
    try {
      const n = await api.patchNote(note.id, { body, base_updated_at: base.current });
      load(n);
      onNote(n);
      setSt({ k: "saved", at: n.updated_at });
      setTpl(t && { name: t.name, body, ar: !!ar });
      ed.current?.focus();
    } catch (e) {
      restoreFailed(e);
    }
  };
  const strip = (cls: string, icon: ReactNode, text: ReactNode, action?: ReactNode) => (
    <div className={`spstrip ne-ai${cls}`} role={cls.includes("bad") ? "alert" : "status"}>
      {icon}
      <span>{text}</span>
      {action && <span className="end">{action}</span>}
    </div>
  );
  const fix = (t: string) => <span className="muted">{t}</span>;
  const speakersLink = part && <a className="btn sm" href={hrefFor.jobTab(part.id, "speakers")}>Open Speakers</a>;
  const pr = dr?.progress;
  const aiStrip = !offer ? null
    : drBusy || dr?.status === "running" ? strip("", <span className="spin" aria-hidden="true" />,
        <><b>Drafting from what you said…</b>{pr && pr.total > 1 ? ` part ${Math.min(pr.done + 1, pr.total)} of ${pr.total}` : ""} · you can leave this page. {fix("Typing here stops the draft.")}</>)
    : drErr || dr?.status === "failed" ? strip(" bad", <Icon name="alert" />,
        <><b>Couldn't draft</b> — {drErr ?? refusal(new ApiError(409, "the draft didn't finish.", dr?.error?.detail || null, dr?.error)).text}</>,
        <button type="button" className="btn sm" onClick={() => void startDraft()}>Try again</button>)
    : vo === "found" ? strip("", <Icon name="spark" />,
        <><b>Your voice is in this recording</b> — draft your notes and to-dos from your lines.{tm && <> {fix(`${tm.model} · ${tm.source === "cloud" ? "cloud: your lines leave this machine" : "local"}`)}</>}</>,
        <button type="button" className="btn sm primary" onClick={() => void startDraft()}><Icon name="spark" />Draft from what I said</button>)
    : vo === "no_me" ? strip("", <Icon name="people" />,
        <><b>Your voice isn't marked yet</b> — nobody is set as This is me. {fix("Fix: Speakers tab → ⋯ on your speaker → This is me.")}</>, speakersLink)
    : vo === "not_diarized" ? strip("", <Icon name="people" />,
        <><b>Speakers aren't found in this recording</b>, so your lines can't be picked out. {fix("Fix: Re-run ▾ → Find speakers.")}</>,
        noSpk && <button type="button" className="btn sm" onClick={() => void findSpeakers()}><Icon name="people" />Find speakers</button>)
    : strip("", <Icon name="people" />,
        <><b>No speaker here matched your voice</b> — 65 % needed. {fix("Fix: if one of them is you, Speakers tab → that speaker → This is me.")}</>, speakersLink);
  // #92-3: not while a #84 draft runs (a template would race it), nor on a past version or in Trash.
  const tplChips = empty && !ro && !pv && !drBusy && dr?.status !== "running" && templates.length > 0 && (
    <div className="nt-tpl" role="group" aria-labelledby="nt-tpl-l">
      <span className="micro" id="nt-tpl-l">{aiStrip ? "Or start from a template" : "Start from a template"}</span>
      {templates.map((t) => <button key={t.id} type="button" className="btn sm" onClick={() => void applyTpl(t)}>{t.name}</button>)}
      <a className="nt-tpl-ed" href={hrefFor.systemSection("notes")}>Edit templates</a>
    </div>
  );
  const undoBtn = <button type="button" className="btn sm" onClick={() => void undo()}>Undo</button>;
  // The badge goes with the first edit (typing here, or `ai_draft` / `updated_at` moving on the server).
  const badge = ro || pv || empty || st.k !== "saved" ? null
    : note.ai_draft ? strip(" drafted", <Icon name="spark" />, <><b>Drafted from what you said</b> · not used by the AI summary until you edit it</>, undoBtn)
    : dr?.status === "done" && dr.counts?.todos && dr.finished_at === note.updated_at
      ? strip(" drafted", <Icon name="spark" />, <><b>{plural(dr.counts.todos, "to-do")} added at the end</b> from what you said{dr.model ? ` · ${dr.model}` : ""}</>, undoBtn)
      : null;

  const pill =
    st.k === "saved" ? <span className="ne-save"><i />Saved {fmtTimeHM(st.at)}</span>
    : st.k === "saving" ? <span className="ne-save run"><i />Saving…</span>
    : <span className="ne-save bad"><i />{st.k === "failed" && st.retry ? "Not saved — retrying" : "Not saved"}</span>;
  const btn = (label: string, body: React.ReactNode, on: () => void, pressed?: boolean) => (
    <button type="button" className="tbb" title={label} aria-label={label} aria-pressed={pressed} disabled={ro || !!pv} onMouseDown={(e) => e.preventDefault()} onClick={on}>{body}</button>
  );

  return (
    <div className="ne-wrap">
      {kept && !ro && (
        <div className="spstrip amb" role="alert">
          <Icon name="alert" />
          <span><b>Your unsaved text from {fmtTimeHM(kept.at)}</b> didn't reach the app — it was kept in this browser.</span>
          <span className="end">
            <button type="button" className="btn sm" onClick={() => (draft.drop(note.id), setKept(null))}>Discard</button>
            <button type="button" className="btn sm primary" onClick={() => {
              if (!ed.current) return;
              ed.current.innerHTML = mdToHtml(kept.body);
              setKept(null);
              changed(); // saved over the current text like any edit; the draft goes once that save lands
            }}>Use it</button>
          </span>
        </div>
      )}
      {st.k === "conflict" && (
        <div className="spstrip amb" role="alert">
          <Icon name="alert" />
          <span><b>Changed in another tab at {fmtTimeHM(st.theirs.updated_at)}.</b> Your typing here is not saved yet.</span>
          <span className="end">
            <button type="button" className="btn sm" onClick={() => { load(st.theirs); onNote(st.theirs); setSt({ k: "saved", at: st.theirs.updated_at }); }}>Show theirs</button>
            <button type="button" className="btn sm primary" onClick={() => { base.current = st.theirs.updated_at; dirty.current = true; void save(); }}>Keep mine</button>
          </span>
        </div>
      )}
      {st.k === "failed" && (
        <div className="spstrip bad" role="alert">
          <Icon name="alert" />
          <span><b>Couldn't save</b> — {st.msg ?? "the app isn't answering. Your text stays in this tab; it retries every 5 s."}</span>
          <span className="end"><button type="button" className="btn sm" onClick={() => { dirty.current = true; void save(); }}>Try again</button></span>
        </div>
      )}
      {aiStrip}
      {badge}
      {tplChips}
      {tpl && !ro && !pv && note.body === tpl.body && (
        <div className="spstrip nt-tpl-st" role="status">
          <Icon name="notes" />
          <span><b>{tpl.name} template added</b>{tpl.ar && " · Arabic headings, as the note is in Arabic"}</span>
          <span className="end"><button type="button" className="btn sm" onClick={() => void applyTpl(null)}>Undo</button></span>
        </div>
      )}
      <div className={`ne${showVers ? " vers" : ""}`}>
        <div className="ne-main">
          <div className="ne-tb" role="toolbar" aria-label="Formatting">
            {btn("Heading", "H", heading)}
            {btn("Bold", <b>B</b>, () => exec("bold"), fmt.b)}
            {btn("Italic", <i>I</i>, () => exec("italic"), fmt.i)}
            <span className="sep" />
            {btn("Bulleted list", "•≡", () => exec("insertUnorderedList"))}
            {btn("Checklist", "☐", checklist)}
            {btn("Link", <Icon name="link" />, link)}
            <span className="end">
              {!ro && <span role="status">{pill}</span>}
              <button ref={versBtn} type="button" className="btn sm" aria-expanded={showVers} onClick={() => void openVersions()}>
                <Icon name="hist" />Versions · {note.versions}
              </button>
            </span>
          </div>
          {pv && (
            <>
              <div className="spstrip ne-pv" role="status">
                <Icon name="hist" />
                <span>Viewing the version from <b>{when(pv.v.created_at)}</b> — read-only.</span>
                {!ro && <span className="end"><button type="button" className="btn sm primary" disabled={!pv.text} onClick={() => void restore(pv.v)}>Restore this version</button></span>}
              </div>
              {pv.err ? (
                <p className="nt-sub ne-vm">Couldn't load this version.</p>
              ) : (
                <div className="ne-body ne-old" role="document" aria-label={`Version from ${when(pv.v.created_at)}`} {...dirOf(note.lang)}
                  dangerouslySetInnerHTML={{ __html: pv.text ? mdToHtml(pv.text.body, true) : "" }} />
              )}
            </>
          )}
          <div
            ref={ed}
            hidden={!!pv}
            className="ne-body"
            contentEditable={!ro}
            suppressContentEditableWarning
            role="textbox"
            aria-multiline="true"
            aria-label="Your notes"
            aria-readonly={ro || undefined}
            data-empty={empty || undefined}
            data-ph="Write your notes — agenda, decisions, to-dos. They feed the AI summary."
            {...dirOf(note.lang)}
            onInput={changed}
            onBlur={() => dirty.current && void save()}
            onPaste={(e) => {
              // Plain text only: pasted markup never reaches the stored note.
              e.preventDefault();
              document.execCommand("insertText", false, e.clipboardData.getData("text/plain"));
            }}
            onDrop={(e) => e.preventDefault()}
          />
          {note.marks.length > 0 && !pv && (
            <div className="ne-marks">
              {/* #82-9: a note with parts groups its marks per part (`Part 1 · 11 Nov 04:15`, links `P1 00:16`) */}
              <h4>{note.jobs.length > 1 ? "Marks from the recordings" : "Marks from the recording"}</h4>
              {note.jobs.length > 1
                ? note.jobs.map((p) => {
                    const ms = note.marks.filter((m) => m.job_id === p.id);
                    return ms.length ? (
                      <Fragment key={p.id}>
                        <h5>Part {p.n} · {day(p.created_at)} {fmtTimeHM(p.created_at)}</h5>
                        {ms.map((m, i) => <div key={i}><TimeRef r={m} note={note} /> {m.note}</div>)}
                      </Fragment>
                    ) : null;
                  })
                : note.marks.map((m, i) => <div key={i}><TimeRef r={m} note={note} /> {m.note}</div>)}
            </div>
          )}
        </div>
        {showVers && (
          <aside className="ne-vl" aria-label="Versions" onKeyDown={(e) => e.key === "Escape" && (setShowVers(false), setPv(null), versBtn.current?.focus())}>
            <div className="vh">
              Versions<span className="nt-sub">last 20 kept</span>
              <button type="button" className="iconbtn" aria-label="Close versions" onClick={() => { setShowVers(false); setPv(null); }}><Icon name="x" /></button>
            </div>
            <button type="button" className="ne-v" aria-current={!pv || undefined} onClick={() => setPv(null)}>
              <b>Now</b><span className="nt-sub">current{note.body ? ` · ${plural(note.body.length, "character")}` : ""}</span>
            </button>
            {vers === "err" ? (
              <p className="nt-sub ne-vm">Couldn't load the versions.</p>
            ) : vers == null ? (
              <p className="nt-sub ne-vm">Loading…</p>
            ) : vers.length === 0 ? (
              <p className="nt-sub ne-vm">No earlier versions yet — one is kept every 2 minutes of typing.</p>
            ) : (
              vers.map((v) => (
                <button type="button" className="ne-v" key={v.n} aria-current={pv?.v.n === v.n || undefined} onClick={() => void view(v)}>
                  <b>{when(v.created_at)}</b>
                  <span className="nt-sub">{plural(v.chars, "character")}</span>
                </button>
              ))
            )}
          </aside>
        )}
      </div>
      {!!note.sends?.length && (
        <section className="nt-sent" aria-label="Sent from this note">
          <h4>Sent</h4>
          <ul>{note.sends.slice(0, 10).map((s, i) => <SentLine key={i} s={s} />)}</ul>
        </section>
      )}
    </div>
  );
}

/** #92-2 one Sent log line: `✓ GitHub · acme/console  2 issues · today 14:05  #142 ↗`. The sent text is never stored. */
function SentLine({ s }: { s: NoteSend }) {
  const part = s.status === "partial";
  const what = s.kind === "issues"
    ? part ? `${s.count - s.failed} of ${plural(s.count, "issue")} · ${s.failed} failed` : plural(s.count, "issue")
    : s.what === "summary" ? `summary + ${plural(s.count, "next step")}` : s.what === "todos" ? `my to-dos · ${s.count}` : plural(s.count, "item");
  return (
    <li className={part ? "amb" : undefined}>
      <Icon name={part ? "alert" : "check"} />
      {SERVICE[s.connector_kind]} · {s.connector_kind === "github" ? s.target : s.connector_label}
      <span className="nt-sub">{what} · {when(s.at).replace(/^(Today|Yesterday)/, (w) => w.toLowerCase())}</span>
      {s.kind === "issues" && s.urls.map((u) => <a key={u} href={u} target="_blank" rel="noopener noreferrer">{linkLabel(u)} ↗</a>)}
    </li>
  );
}
