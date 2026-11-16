/**
 * P9 F1 — the Notes page (79-1M approved 11 Nov): nav entry, folders, list, preview ≥ 1600 px, Trash, folder ⋯,
 * new note, pin, move, empty / loading / error, live updates on the `notes` topic. `fetch` is stubbed with a tiny
 * in-memory server; every title and text is [sample].
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import type { Note, NoteFolder, NoteListItem } from "../api/types";
import { MobileTabs, Sidebar } from "../components/Shell";
import { hrefFor, parseHash } from "../lib/router";
import { NotePage, NotesPage } from "../pages/Notes";
import { emitChange } from "./changeFeed";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const item = (o: Partial<NoteListItem> & { id: string; title: string }): NoteListItem => ({
  folder_id: "personal", pinned: false, origin: "manual", preview: "", created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z",
  lang: "en", jobs: [], total_sec: null, summary: "none", recording_deleted_at: null, part_deleted_at: null, deleted_at: null, ...o,
});
const part = { id: "job-1", n: 1, filename: "standup.m4a", created_at: "2026-11-11T09:00:00Z", audio_sec: 1084, status: "done" as const, progress: 1, audio_available: true, speakers: 3 };

let folders: NoteFolder[];
let notes: NoteListItem[];
function seed() {
  folders = [
    { id: "personal", name: "Personal", system: "personal", position: 0, count: 0 },
    { id: "meetings", name: "Meetings", system: "meetings", position: 1, count: 0 },
    { id: "videos", name: "Videos", system: "videos", position: 2, count: 0 },
    { id: "clients", name: "Clients", system: null, position: 3, count: 0 },
  ];
  notes = [
    item({ id: "n-stand", title: "Thursday standup", folder_id: "meetings", pinned: true, jobs: [part], total_sec: 1084, summary: "done", preview: "Sara owns the rollout timeline." }),
    item({ id: "n-lina", title: "Call with Lina", folder_id: "meetings", summary: "stale", jobs: [{ ...part, id: "job-2", audio_available: false }], total_sec: 20 }),
    item({ id: "n-ar", title: "اجتماع المتابعة", folder_id: "meetings", lang: "ar", preview: "تأجيل الإطلاق" }),
    item({ id: "n-inbox", title: "Inbox", origin: "mac", preview: "14:02 Ask Omar" }),
    item({ id: "n-old", title: "Old draft", deleted_at: new Date(Date.now() - 8 * 86_400_000).toISOString() }),
  ];
}
const live = () => notes.filter((n) => !n.deleted_at);
const full = (n: NoteListItem): Note => ({
  ...n, body: n.id === "n-stand" ? "Agenda\n- rollout" : "", marks: [], email: null, versions: 0,
  summary_detail: n.id === "n-stand" ? {
    lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 0, parts: 1, audio_sec: 1084 }, progress: null, error: null,
    model: "sample-7b", engine: "local", cloud: false, provider: null, created_at: n.updated_at, flags: [],
    purpose: "Agree the rollout order.", subjects: [], outcomes: ["The API stays compatible."],
    next_steps: [{ text: "Share the timeline", owner: "Sara", t: 3, job_id: "job-1" }], discussion: [],
  } : null,
});

type Handler = (url: URL, init?: RequestInit) => Response | undefined;
function stub(handler: Handler = () => undefined) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://x");
    const m = init?.method ?? "GET";
    const hit = handler(url, init);
    if (hit) return hit;
    const p = url.pathname;
    if (p === "/api/notes/folders" && m === "GET") return json(folders.map((x) => ({ ...x, count: live().filter((n) => n.folder_id === x.id).length })));
    if (p === "/api/notes" && m === "GET") {
      const tr = url.searchParams.get("trash") === "1", fo = url.searchParams.get("folder");
      return json({ items: notes.filter((n) => !!n.deleted_at === tr && (!fo || n.folder_id === fo)), next_cursor: null });
    }
    const one = p.match(/^\/api\/notes\/([^/]+)$/);
    if (one && m === "GET") {
      const n = notes.find((x) => x.id === one[1]);
      return n ? json(full(n)) : json({ error: "gone", code: "note_not_found", detail: "gone" }, 404);
    }
    return json({ error: `no stub for ${m} ${p}` }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const calls = (f: ReturnType<typeof stub>, path: string, method: string) =>
  f.mock.calls.filter(([u, i]) => new URL(String(u), "http://x").pathname + new URL(String(u), "http://x").search === path && (i?.method ?? "GET") === method);
const body = (c: unknown[]) => JSON.parse(String((c[1] as RequestInit).body));
function setWide(on: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: on && q === "(min-width: 1600px)", media: q, addEventListener() {}, removeEventListener() {} }));
}
const list = () => document.querySelector(".nt-list") as HTMLElement;
const rows = () => [...list().querySelectorAll(".nt-li")] as HTMLElement[];
/** The page reads its folder from the URL (as the router gives it), so open it there. */
function openAt(folder?: string, sel?: string) {
  window.history.replaceState(null, "", hrefFor.notesAt(folder, sel));
  return render(<NotesPage folder={folder} sel={sel} />);
}

beforeEach(() => {
  seed();
  window.history.replaceState(null, "", "#/notes");
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("navigation (79-1M + 78-12T)", () => {
  it("Notes sits after History on both navs; a note page lights Notes; the Settings label stays before System", () => {
    render(<><Sidebar page="note" /><MobileTabs page="note" /></>);
    for (const name of ["Pages", "Pages (compact)"]) {
      const nav = screen.getByRole("navigation", { name });
      expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(["Transcribe", "History", "Notes", "Dictation", "People", "System", "API"]);
      expect(within(nav).getByRole("link", { name: "Notes" })).toHaveAttribute("href", "#/notes");
      expect(within(nav).getByRole("link", { name: "Notes" })).toHaveAttribute("aria-current", "page");
    }
    expect(document.querySelector(".nav .grp")!.nextElementSibling).toHaveAttribute("href", "#/system");
  });
  it("parses #/notes?folder=&sel= and #/note/{id}", () => {
    expect(parseHash("#/notes?folder=meetings&sel=n-1")).toMatchObject({ page: "notes", folder: "meetings", sel: "n-1" });
    expect(parseHash("#/notes")).toEqual({ page: "notes", jobId: null, t: null });
    expect(parseHash("#/note/n-2")).toMatchObject({ page: "note", noteId: "n-2" });
  });
});

describe("Notes page", () => {
  it("lists folders with counts and the notes in server order (pinned first), with chips", async () => {
    stub();
    render(<NotesPage />);
    await screen.findByText("Thursday standup");
    const fold = screen.getByRole("navigation", { name: "Folders" });
    expect(within(fold).getByRole("link", { name: /All notes\s*4/ })).toHaveAttribute("aria-current", "page");
    expect(within(fold).getByRole("link", { name: /Meetings\s*3/ })).toHaveAttribute("href", "#/notes?folder=meetings");
    expect(within(fold).getByRole("link", { name: /Trash\s*1/ })).toHaveAttribute("href", "#/notes?folder=trash");
    expect(screen.getByText("4 notes · 4 folders")).toBeInTheDocument();
    const r = rows();
    expect(r[0]).toHaveTextContent("Thursday standup");
    expect(r[0]).toHaveTextContent("(pinned)");
    expect(r[0]).toHaveTextContent("18:04");
    expect(within(r[0]).getByText("Summary")).toHaveClass("nt-chip", "ok");
    expect(within(r[1]).getByText("Out of date")).toHaveClass("amb");
    expect(r[1]).toHaveTextContent("audio deleted");
    expect(r[3]).toHaveTextContent("Text only");
    expect(r[3]).toHaveTextContent("From Whisper Dictate");
    // narrower than 1600 px: one click opens the note page (a recording's note = its job page; no recording = #/note)
    expect(within(r[0]).getByRole("link", { name: "Thursday standup" })).toHaveAttribute("href", "#/job/job-1?tab=notes&from=notes");
    expect(within(r[3]).getByRole("link", { name: "Inbox" })).toHaveAttribute("href", "#/note/n-inbox");
    expect(document.querySelector(".nt-prev")).toBeNull();
  });

  it("Arabic titles and previews are right-to-left", async () => {
    stub();
    render(<NotesPage />);
    const t = await screen.findByRole("link", { name: "اجتماع المتابعة" });
    expect(t).toHaveAttribute("dir", "rtl");
    expect(t).toHaveAttribute("lang", "ar");
    expect(screen.getByText("تأجيل الإطلاق")).toHaveAttribute("dir", "rtl");
  });

  it("a folder shows its own notes, without the folder chip", async () => {
    const f = stub();
    openAt("meetings");
    await screen.findByText("Thursday standup");
    expect(calls(f, "/api/notes?folder=meetings&limit=100", "GET").length).toBeGreaterThan(0);
    expect(rows()).toHaveLength(3);
    expect(list().querySelector(".nt-chip svg use[href='#i-folder']")).toBeNull();
    expect(document.querySelector(".nt-lh")).toHaveTextContent("Meetings3 notes");
  });

  it("≥ 1600 px: the first row is previewed; ?sel= restores the selection; a click selects, double-click opens", async () => {
    setWide(true);
    stub();
    const { unmount } = render(<NotesPage />);
    const prev = await screen.findByRole("complementary", { name: "Preview: Thursday standup" });
    expect(rows()[0]).toHaveAttribute("aria-current", "true");
    expect(prev).toHaveTextContent("Agree the rollout order.");
    expect(within(prev).getByText("Sara")).toHaveClass("who");
    expect(within(prev).getByRole("link", { name: "Play from 00:03" })).toHaveAttribute("href", "#/job/job-1?t=3");
    expect(within(prev).getByRole("link", { name: "Open note" })).toHaveAttribute("href", "#/job/job-1?tab=notes&from=notes");
    expect(within(rows()[3]).getByRole("link", { name: "Inbox" })).toHaveAttribute("href", "#/notes?sel=n-inbox");
    fireEvent.doubleClick(rows()[3]);
    expect(location.hash).toBe("#/note/n-inbox");
    unmount();
    openAt(undefined, "n-inbox");
    expect(await screen.findByRole("complementary", { name: "Preview: Inbox" })).toBeInTheDocument();
    expect(rows()[3]).toHaveAttribute("aria-current", "true");
    expect(rows()[0]).not.toHaveAttribute("aria-current");
  });

  it("pin and move go out as PATCH from the row ⋯ menu", async () => {
    const f = stub((u, i) => (u.pathname.startsWith("/api/notes/n-") && i?.method === "PATCH" ? json(full(notes[3])) : undefined));
    render(<NotesPage />);
    await screen.findByText("Inbox");
    fireEvent.click(screen.getByRole("button", { name: "Actions for Inbox" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Pin" }));
    await waitFor(() => expect(calls(f, "/api/notes/n-inbox", "PATCH")).toHaveLength(1));
    expect(body(calls(f, "/api/notes/n-inbox", "PATCH")[0])).toEqual({ pinned: true });
    fireEvent.click(screen.getByRole("button", { name: "Actions for Inbox" }));
    const menu = await screen.findByRole("menu", { name: "Actions for Inbox" });
    expect(within(menu).queryByRole("menuitem", { name: "Personal" })).toBeNull(); // its own folder isn't offered
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Clients" }));
    await waitFor(() => expect(calls(f, "/api/notes/n-inbox", "PATCH")).toHaveLength(2));
    expect(body(calls(f, "/api/notes/n-inbox", "PATCH")[1])).toEqual({ folder_id: "clients" });
    fireEvent.click(screen.getByRole("button", { name: "Actions for Inbox" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Move to Trash" }));
    await waitFor(() => expect(calls(f, "/api/notes/n-inbox", "DELETE")).toHaveLength(1));
  });

  it("+ New note creates it in the open folder and opens its page", async () => {
    const f = stub((u, i) => (u.pathname === "/api/notes" && i?.method === "POST" ? json(full(item({ id: "n-new", title: "Untitled note", folder_id: "clients" })), 201) : undefined));
    openAt("clients");
    fireEvent.click(await screen.findByRole("button", { name: "+ New note" }));
    await waitFor(() => expect(calls(f, "/api/notes", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/notes", "POST")[0])).toEqual({ folder_id: "clients" });
    await waitFor(() => expect(location.hash).toBe("#/note/n-new"));
  });

  it("Trash: days left, Restore, Delete forever (confirmed), Empty Trash", async () => {
    const f = stub((u, i) => {
      if (u.pathname === "/api/notes/n-old/restore") return json(full(notes[4]));
      if (u.pathname === "/api/notes/n-old" && i?.method === "DELETE") return json(undefined, 204);
      if (u.pathname === "/api/notes/trash/empty") return json({ deleted: 1 });
    });
    openAt("trash");
    await screen.findByText("Old draft");
    expect(document.querySelector(".nt-lh")).toHaveTextContent("Notes here are deleted for good after 30 days.");
    expect(rows()[0]).toHaveTextContent("Deleted for good in 22 days");
    expect(within(rows()[0]).queryByRole("link")).toBeNull(); // read-only: restore first
    fireEvent.click(screen.getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(calls(f, "/api/notes/n-old/restore", "POST")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Delete forever…" }));
    const c = screen.getByRole("alertdialog");
    expect(c).toHaveTextContent("Its recordings stay in History.");
    fireEvent.click(within(c).getByRole("button", { name: "Delete forever" }));
    await waitFor(() => expect(calls(f, "/api/notes/n-old?forever=1", "DELETE")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Empty Trash…" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Empty Trash" }));
    await waitFor(() => expect(calls(f, "/api/notes/trash/empty", "POST")).toHaveLength(1));
  });

  it("folders: create, rename, move up, delete (its notes move); seeded folders can't be deleted", async () => {
    const f = stub((u, i) => {
      if (u.pathname === "/api/notes/folders" && i?.method === "POST") { const x = { id: "fld-x", name: "Travel", system: null, position: 4, count: 0 } as const; folders.push(x); return json(x, 201); }
      if (u.pathname.startsWith("/api/notes/folders/") && i?.method === "PATCH") return json(folders[3]);
      if (u.pathname.startsWith("/api/notes/folders/") && i?.method === "DELETE") return json(undefined, 204);
    });
    openAt("clients");
    await screen.findByText("No notes in Clients");
    fireEvent.click(screen.getByRole("button", { name: "+ New folder" }));
    fireEvent.change(screen.getByRole("textbox", { name: "New folder name" }), { target: { value: "Travel" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls(f, "/api/notes/folders", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/notes/folders", "POST")[0])).toEqual({ name: "Travel" });
    await waitFor(() => expect(location.hash).toBe("#/notes?folder=fld-x"));

    const fold = screen.getByRole("navigation", { name: "Folders" });
    fireEvent.click(within(fold).getByRole("button", { name: "Actions for folder Clients" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Rename" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Folder name" }), { target: { value: "Customers" } });
    fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    await waitFor(() => expect(calls(f, "/api/notes/folders/clients", "PATCH")).toHaveLength(1));
    expect(body(calls(f, "/api/notes/folders/clients", "PATCH")[0])).toEqual({ name: "Customers" });

    fireEvent.click(within(fold).getByRole("button", { name: "Actions for folder Clients" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Move up" }));
    // one PATCH: the new 0-based place in the order (Clients is 4th → 2); the server shifts the rest
    await waitFor(() => expect(calls(f, "/api/notes/folders/clients", "PATCH")).toHaveLength(2));
    expect(body(calls(f, "/api/notes/folders/clients", "PATCH")[1])).toEqual({ position: 2 });
    expect(calls(f, "/api/notes/folders/videos", "PATCH")).toHaveLength(0);

    fireEvent.click(within(fold).getByRole("button", { name: "Actions for folder Clients" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Delete folder…" }));
    const menu = screen.getByRole("menu", { name: "Folder Clients" });
    fireEvent.change(within(menu).getByRole("combobox"), { target: { value: "meetings" } });
    fireEvent.click(within(menu).getByRole("button", { name: "Delete folder" }));
    await waitFor(() => expect(calls(f, "/api/notes/folders/clients?move_to=meetings", "DELETE")).toHaveLength(1));

    fireEvent.click(within(fold).getByRole("button", { name: "Actions for folder Personal" }));
    const pm = await screen.findByRole("menu", { name: "Folder Personal" });
    expect(within(pm).getByRole("menuitem", { name: "Move up" })).toBeDisabled();
    expect(within(pm).queryByRole("menuitem", { name: "Delete folder…" })).toBeNull();
  });

  it("a refused write shows its reason (name_taken)", async () => {
    stub((u, i) => (u.pathname === "/api/notes/folders" && i?.method === "POST" ? json({ error: "name taken", code: "name_taken", detail: "name taken" }, 409) : undefined));
    render(<NotesPage />);
    fireEvent.click(await screen.findByRole("button", { name: "+ New folder" }));
    fireEvent.change(screen.getByRole("textbox", { name: "New folder name" }), { target: { value: "Personal" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("A folder with that name already exists.");
  });

  it("empty: No notes yet with + New note; empty Trash", async () => {
    notes = [];
    stub();
    const { unmount } = render(<NotesPage />);
    expect(await screen.findByText("No notes yet")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "+ New note" })).toHaveLength(2);
    unmount();
    openAt("trash");
    expect(await screen.findByText("Trash is empty")).toBeInTheDocument();
  });

  it("loading shows skeleton rows; an error shows Try again, which reads again", async () => {
    let fail = true;
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const f = stub((u) => {
      if (u.pathname === "/api/notes/folders" && fail) return json({ error: "down" }, 500);
      return undefined;
    });
    f.mockImplementationOnce(async () => {
      await gate;
      return json({ error: "down" }, 500);
    });
    render(<NotesPage />);
    expect(screen.getByText("Loading notes…")).toBeInTheDocument();
    await act(async () => release());
    expect(await screen.findByText(/Couldn't load your notes/)).toBeInTheDocument();
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Thursday standup")).toBeInTheDocument();
    expect(screen.queryByText(/Couldn't load your notes/)).toBeNull();
  });

  it("live: a `notes` change from elsewhere reads the list again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      stub();
      render(<NotesPage />);
      await screen.findByText("Thursday standup");
      notes.push(item({ id: "n-late", title: "Added in another tab" }));
      emitChange("notes");
      await act(async () => vi.advanceTimersByTime(400));
      expect(await screen.findByText("Added in another tab")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("phone: a folder picker replaces the column; the list and preview never overflow 390 px", async () => {
    stub();
    render(<NotesPage />);
    const pick = await screen.findByRole("combobox", { name: "Folder" });
    await waitFor(() => expect(within(pick).getAllByRole("option").map((o) => o.textContent)).toEqual(["All notes · 4", "Personal · 1", "Meetings · 3", "Videos · 0", "Clients · 0", "Trash · 1"]));
    fireEvent.change(pick, { target: { value: "trash" } });
    expect(location.hash).toBe("#/notes?folder=trash");
    const phone = css.slice(css.indexOf("/* ===================== P9 #79 NOTES"), css.indexOf("/* ===================== TOUCH TARGETS"));
    expect(phone).toMatch(/@media \(max-width: 700px\) \{[^]*\.nt-wsb \{ grid-template-columns: minmax\(0, 1fr\)/);
    expect(phone).toMatch(/\.nt-fold, \.nt-prev:not\(\.nt-page\) \{ display: none; \}/);
    expect(phone).toMatch(/\.nt-li \.pv \{[^}]*text-overflow: ellipsis; white-space: nowrap/);
  });
});

describe("#/note/{id} (a note without a recording)", () => {
  it("shows the note read-only with ← Notes back to its folder and selection", async () => {
    stub();
    render(<NotePage id="n-inbox" />);
    expect(await screen.findByRole("heading", { name: "Inbox" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Notes" })).toHaveAttribute("href", "#/notes?folder=personal&sel=n-inbox");
  });
});

describe("review fixes (F1)", () => {
  it("a stale ?sel= falls back to the first row; a gone folder goes back to All notes", async () => {
    setWide(true);
    stub();
    const { unmount } = openAt(undefined, "n-deleted-elsewhere");
    expect(await screen.findByRole("complementary", { name: "Preview: Thursday standup" })).toBeInTheDocument();
    expect(rows()[0]).toHaveAttribute("aria-current", "true");
    unmount();
    openAt("no-such-folder");
    await waitFor(() => expect(location.hash).toBe("#/notes"));
  });

  it("one folder form at a time (New folder and Rename share it)", async () => {
    stub();
    openAt("clients");
    await screen.findByText("No notes in Clients");
    fireEvent.click(screen.getByRole("button", { name: "+ New folder" }));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Folders" })).getByRole("button", { name: "Actions for folder Clients" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Rename" }));
    expect(screen.getAllByRole("textbox")).toHaveLength(1);
    expect(screen.getByRole("textbox", { name: "Folder name" })).toHaveValue("Clients");
    fireEvent.click(screen.getByRole("button", { name: "+ Folder" }));
    expect(screen.getAllByRole("textbox")).toHaveLength(1);
    expect(screen.getByRole("textbox", { name: "New folder name" })).toHaveValue("");
  });

  it("Empty Trash says N+ when Trash has more pages; a stale Show more page is dropped", async () => {
    let page2!: (r: Response) => void;
    stub((u) => {
      if (u.pathname !== "/api/notes") return undefined;
      return json({ items: notes.filter((n) => !!n.deleted_at === (u.searchParams.get("trash") === "1")), next_cursor: "c2" });
    });
    const f = globalThis.fetch as unknown as Mock<typeof fetch>;
    const inner = f.getMockImplementation()!;
    f.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).includes("cursor=") ? new Promise<Response>((r) => (page2 = r)) : inner(input, init));
    openAt("trash");
    await screen.findByText("Old draft");
    fireEvent.click(screen.getByRole("button", { name: "Empty Trash…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("1+ notes are deleted for good");
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    emitChange("notes"); // the list is read again before page 2 lands
    await act(async () => new Promise((r) => setTimeout(r, 400)));
    await act(async () => page2(json({ items: [item({ id: "n-stale", title: "Stale page row", deleted_at: notes[4].deleted_at })], next_cursor: null })));
    expect(screen.queryByText("Stale page row")).toBeNull();
  });
});
