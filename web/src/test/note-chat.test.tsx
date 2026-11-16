/**
 * P9 F4 — chat about a note (79-16a) and across the notes (79-16b): saved threads reopened, new chat on the first Send,
 * answering + poll, "I couldn't find that", part-qualified cites, workspace cites to the note, folder scope, refusals,
 * cloud line, no text model, delete. Every text is [sample].
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Chat, ChatMessage, NoteFolder, NoteListItem, NotePart } from "../api/types";
import { NoteChat } from "../components/NoteChat";
import { NoteSummary } from "../components/NoteSummary";
import { hrefFor } from "../lib/router";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const err = (status: number, code: string) => json({ error: code, code, detail: code }, status);
const part = (id: string, n: number): NotePart => ({ id, n, filename: `${id}.m4a`, created_at: "2026-11-11T09:00:00Z", audio_sec: 600, status: "done", progress: 1, audio_available: true, speakers: null });
const item = (o: Partial<NoteListItem> & { id: string; title: string }): NoteListItem => ({
  folder_id: "meetings", pinned: false, origin: "job", preview: "", created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z",
  lang: "en", jobs: [], total_sec: null, summary: "none", recording_deleted_at: null, part_deleted_at: null, deleted_at: null, ...o,
});
const NOTE = item({ id: "n1", title: "Thursday standup", jobs: [part("j1", 1), part("j2", 2)] });
const meta = { model: "sample-7b-instruct", engine: "local" as const, cloud: false, provider: null, created_at: "2026-11-11T14:00:00Z", flags: [] };
const user = (id: string, text: string): ChatMessage => ({ id, role: "user", text, status: "done", citations: [], error: null, ...meta, model: null, engine: null });
const ai = (id: string, text: string, o: Partial<ChatMessage> = {}): ChatMessage => ({ id, role: "assistant", text, status: "done", citations: [], error: null, ...meta, ...o });
const chat = (id: string, title: string, messages: ChatMessage[], o: Partial<Chat> = {}): Chat => ({
  id, note_id: "n1", folder_id: null, title, updated_at: "2026-11-11T14:12:00Z", message_count: messages.length, messages, ...o,
});
const TM = { source: "lmstudio", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, ready: true, reason: null, sources: [] };

type Handler = (url: string, method: string, body: unknown) => Response | undefined;
function stub(h: Handler, tm: unknown = TM) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = String(input), m = init?.method ?? "GET";
    return h(u, m, init?.body ? JSON.parse(String(init.body)) : null) ?? (u === "/api/textmodel" ? json(tm) : json({ error: "no stub", code: "x" }, 404));
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const calls = (f: ReturnType<typeof stub>, url: string, method: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === url && (i?.method ?? "GET") === method).map(([, i]) => (i?.body ? JSON.parse(String(i.body)) : null));
const ask = (text: string) => {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
};

afterEach(() => vi.unstubAllGlobals());

describe("79-16a chat about this note", () => {
  it("opens the newest saved chat; Chats ▾ lists the threads (title, time, messages) and reopens another", async () => {
    const c1 = chat("c1", "Retention numbers", [user("u1", "[sample] How long is audio kept?"), ai("a1", "[sample] Seven days.")]);
    const c2 = chat("c2", "Rollout timeline", [user("u2", "[sample] Who owns the timeline?"), ai("a2", "[sample] Sara [1].", { citations: [{ n: 1, kind: "notes", note_id: "n1", job_id: null, t: null, quote: "[sample] Sara owns it" }] })]);
    stub((u, m) => {
      if (u === "/api/notes/chats?note_id=n1" && m === "GET") return json([c2, c1]);
      if (u === "/api/notes/chats/c2") return json(c2);
      if (u === "/api/notes/chats/c1") return json(c1);
    });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    expect(screen.getByRole("heading", { name: "Chat about this note" })).toBeInTheDocument();
    expect(await screen.findByText("[sample] Who owns the timeline?")).toBeInTheDocument();
    expect(screen.getByText("Answers come only from this note · the chat is saved with it")).toBeInTheDocument();
    // the cite: superscript in the text, "Your notes" + the quote below
    expect(document.querySelector(".nch-msg.ai sup")?.textContent).toBe("1");
    expect(screen.getByText("Your notes")).toBeInTheDocument();
    expect(screen.getByText("“[sample] Sara owns it”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Chats · 2/ }));
    const menu = screen.getByRole("menu", { name: "Saved chats" });
    expect(within(menu).getByRole("menuitem", { name: /Rollout timeline.*2 messages/ })).toHaveAttribute("aria-current", "true");
    fireEvent.click(within(menu).getByRole("menuitem", { name: /Retention numbers/ }));
    expect(await screen.findByText("[sample] Seven days.")).toBeInTheDocument();
    expect(screen.queryByText("[sample] Who owns the timeline?")).toBeNull();
  });

  it("no chats yet: the hint; Send makes the chat, asks, shows Answering…, polls, then the answer with a part-qualified cite", async () => {
    let c: Chat | null = null;
    let reads = 0;
    const f = stub((u, m, b) => {
      if (u === "/api/notes/chats?note_id=n1" && m === "GET") return json(c ? [c] : []);
      if (u === "/api/notes/chats" && m === "POST") return json((c = chat("c9", "New chat", [])), 201);
      if (u === "/api/notes/chats/c9/messages" && m === "POST") {
        c = chat("c9", "Who checks the scripts?", [user("u1", (b as { text: string }).text), ai("a1", "", { status: "running" })]);
        return json(c, 202);
      }
      if (u === "/api/notes/chats/c9" && m === "GET") {
        reads++;
        return json(chat("c9", "Who checks the scripts?", [c!.messages[0], ai("a1", "[sample] Omar asked for the list [1].", {
          citations: [{ n: 1, kind: "transcript", note_id: "n1", job_id: "j2", t: 15, quote: "[sample] I still need the list" }],
        })]));
      }
    });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    expect(await screen.findByText(/Try “What did we decide\?”/)).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: "Ask about this note" })).toHaveAttribute("placeholder", "Ask about this note…");
    ask("[sample] Who checks the scripts?");
    expect(await screen.findByText("Answering…")).toBeInTheDocument();
    expect(calls(f, "/api/notes/chats", "POST")).toEqual([{ note_id: "n1" }]);
    expect(calls(f, "/api/notes/chats/c9/messages", "POST")).toEqual([{ text: "[sample] Who checks the scripts?" }]);
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // one answer at a time
    // the 1 s poll (real timers: a loaded full run raced fake ones)
    expect(await screen.findByText(/Omar asked for the list/, undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(reads).toBeGreaterThan(0);
    const cite = screen.getByRole("link", { name: "Play part 2 from 00:15" });
    expect(cite).toHaveAttribute("href", hrefFor.job("j2", 15));
    expect(screen.getByRole("textbox")).toHaveAttribute("placeholder", "Ask a follow-up…");
    expect(screen.getByRole("textbox")).toHaveValue("");
  });

  it("a follow-up answer says it follows on; \"I couldn't find that\" is italic with no cites", async () => {
    const c = chat("c1", "Budget", [
      user("u1", "[sample] Who owns it?"), ai("a1", "[sample] Sara [1].", { citations: [{ n: 1, kind: "summary", note_id: "n1", job_id: null, t: null, quote: "" }] }),
      user("u2", "[sample] Did anyone mention the budget?"), ai("a2", "I couldn't find that in this note."),
    ]);
    stub((u) => (u.startsWith("/api/notes/chats?") ? json([c]) : u === "/api/notes/chats/c1" ? json(c) : undefined));
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    const none = await screen.findByText("I couldn't find that in this note.");
    expect(none.closest(".nch-msg")).toHaveClass("none");
    expect(none.closest(".nch-msg")!.querySelector(".nch-cites")).toBeNull();
    expect(screen.getByText("AI summary")).toBeInTheDocument();
    expect(screen.getByText(/follows on from the question above/)).toBeInTheDocument();
  });

  it.each([
    ["model_error", "The text model failed or could not be reached."],
    ["model_load_error", "The text model couldn't be loaded — LM Studio may not have enough memory for it. Pick a smaller model or free memory, then try again."],
  ])("a failed answer (%s) shows the server's sentence once", async (code, detail) => {
    const c = chat("c1", "x", [user("u1", "[sample] q"), ai("a1", "", { status: "failed", error: { code, detail } })]);
    stub((u) => (u.startsWith("/api/notes/chats?") ? json([c]) : u === "/api/notes/chats/c1" ? json(c) : undefined));
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    expect(await screen.findByText(detail)).toBeInTheDocument();
  });

  it.each([
    [409, "no_text_model", "No text model yet — set one up in System → Text model.", true],
    [409, "cloud_off", /sending text to the cloud is off/, true],
    [429, "busy", "Two note AI runs are already going — try again in a moment.", false],
    [422, "too_long", "A question is up to 500 characters.", false],
  ] as const)("refused %s %s: the reason, the question kept", async (status, code, text, link) => {
    stub((u, m) => {
      if (u === "/api/notes/chats?note_id=n1") return json([]);
      if (u === "/api/notes/chats" && m === "POST") return json(chat("c1", "New chat", []), 201);
      if (u === "/api/notes/chats/c1/messages") return err(status, code);
    });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    await screen.findByText(/Try “What did we decide\?”/);
    ask("[sample] kept");
    const strip = await screen.findByRole("alert");
    expect(within(strip).getByText(text)).toBeInTheDocument();
    expect(!!within(strip).queryByRole("link", { name: "Open System → Text model" })).toBe(link);
    expect(screen.getByRole("textbox")).toHaveValue("[sample] kept");
  });

  it("no text model (the server's ready/reason): its reason, the link, Send off", async () => {
    stub((u) => (u.startsWith("/api/notes/chats?") ? json([]) : undefined), { ...TM, ready: false, reason: "[sample] LM Studio isn't answering." });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    expect(await screen.findByText("[sample] LM Studio isn't answering.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open System → Text model" })).toHaveAttribute("href", hrefFor.systemSection("text-model"));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "x" } });
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  });

  it("a Cloud text model shows the privacy line; an answer from the cloud says so", async () => {
    const c = chat("c1", "x", [user("u1", "q"), ai("a1", "[sample] a [1]", { cloud: true, provider: "OpenAI", engine: "cloud", citations: [{ n: 1, kind: "notes", note_id: "n1", job_id: null, t: null, quote: "q" }] })]);
    stub((u) => (u.startsWith("/api/notes/chats?") ? json([c]) : u === "/api/notes/chats/c1" ? json(c) : undefined), { ...TM, source: "cloud", cloud_allowed: true });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    expect(await screen.findByText("Cloud text model: your notes and transcripts leave this machine for each answer.")).toBeInTheDocument();
    expect(await screen.findByText("cloud · OpenAI")).toBeInTheDocument();
  });

  it("Delete this chat… asks, then DELETEs and starts a new chat", async () => {
    const c = chat("c1", "Rollout timeline", [user("u1", "[sample] q")]);
    const f = stub((u, m) => {
      if (u.startsWith("/api/notes/chats?")) return json([c]);
      if (u === "/api/notes/chats/c1" && m === "GET") return json(c);
      if (u === "/api/notes/chats/c1" && m === "DELETE") return new Response(null, { status: 204 });
    });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    await screen.findByText("[sample] q");
    fireEvent.click(screen.getByRole("button", { name: /Chats · 1/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Delete this chat/ }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Delete “Rollout timeline”?");
    fireEvent.click(within(dlg).getByRole("button", { name: "Delete chat" }));
    await waitFor(() => expect(calls(f, "/api/notes/chats/c1", "DELETE")).toHaveLength(1));
    expect(screen.queryByText("[sample] q")).toBeNull();
    expect(screen.queryByRole("button", { name: /Chats ·/ })).toBeNull();
  });

  it("a failed poll keeps the thread and tries again", async () => {
    let n = 0;
    const running = chat("c1", "x", [user("u1", "[sample] q"), ai("a1", "", { status: "running" })]);
    stub((u) => {
      if (u.startsWith("/api/notes/chats?")) return json([running]);
      if (u === "/api/notes/chats/c1") {
        n++;
        if (n === 1) return json(running); // the first open
        if (n === 2) return err(500, "boom"); // the first poll fails
        return json(chat("c1", "x", [user("u1", "[sample] q"), ai("a1", "[sample] Answer after a retry.")]));
      }
    });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    expect(await screen.findByText("Answering…")).toBeInTheDocument();
    expect(await screen.findByText("[sample] Answer after a retry.", undefined, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.queryByText(/Couldn't load the chats/)).toBeNull();
  });

  it("a refused first question deletes the chat it just made", async () => {
    const f = stub((u, m) => {
      if (u === "/api/notes/chats?note_id=n1") return json([]);
      if (u === "/api/notes/chats" && m === "POST") return json(chat("c7", "New chat", []), 201);
      if (u === "/api/notes/chats/c7/messages") return err(429, "busy");
      if (u === "/api/notes/chats/c7" && m === "DELETE") return new Response(null, { status: 204 });
    });
    render(<NoteChat noteId="n1" notes={[NOTE]} />);
    await screen.findByText(/Try “What did we decide\?”/);
    ask("[sample] q");
    await waitFor(() => expect(calls(f, "/api/notes/chats/c7", "DELETE")).toHaveLength(1));
    expect(screen.getByRole("textbox")).toHaveValue("[sample] q");
    expect(screen.getByRole("alert")).toHaveTextContent("Two note AI runs are already going");
  });

  it("a note in Trash: the thread reads, no composer, no New chat", async () => {
    stub((u) => (u.startsWith("/api/notes/chats?") ? json([]) : undefined));
    render(<NoteChat noteId="n1" notes={[NOTE]} ro />);
    expect(await screen.findByText("This note is in Trash — restore it to ask about it.")).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: "+ New chat" })).toBeNull();
  });
});

describe("79-16b chat with your notes", () => {
  const folders: NoteFolder[] = [
    { id: "personal", name: "Personal", system: "personal", position: 0, count: 3 },
    { id: "meetings", name: "Meetings", system: "meetings", position: 1, count: 5 },
  ];
  const AR = item({ id: "n-ar", title: "اجتماع المتابعة", lang: "ar", jobs: [part("j9", 1)] });

  it("folder scope: lists every workspace chat (all=1), makes the chat in the folder, cites the note title + time", async () => {
    let c: Chat | null = null;
    const f = stub((u, m) => {
      if (u === "/api/notes/chats?all=1") return json([]);
      if (u === "/api/notes/chats" && m === "POST") return json((c = chat("w1", "New chat", [], { note_id: null, folder_id: "meetings" })), 201);
      if (u === "/api/notes/chats/w1/messages") {
        c = { ...c!, messages: [user("u1", "q"), ai("a1", "[sample] Moved to 24 Nov [1].", { citations: [{ n: 1, kind: "transcript", note_id: "n-ar", job_id: "j9", t: 192, quote: "[sample] تأجيل الإطلاق" }] })] };
        return json(c, 202);
      }
    });
    render(<NoteChat folder="meetings" notes={[AR]} folders={folders} />);
    expect(screen.getByRole("heading", { name: "Chat with your notes" })).toBeInTheDocument();
    const sel = screen.getByRole("combobox", { name: "Chat scope" });
    expect(sel).toHaveValue("meetings");
    expect(within(sel).getByRole("option", { name: "All notes · 8" })).toBeInTheDocument();
    await screen.findByText(/Try “What did we decide\?”/);
    expect(screen.getByRole("textbox")).toHaveAttribute("placeholder", "Ask your notes…");
    ask("q");
    const title = await screen.findByRole("link", { name: "اجتماع المتابعة" });
    expect(calls(f, "/api/notes/chats", "POST")).toEqual([{ folder_id: "meetings" }]);
    expect(title).toHaveAttribute("href", hrefFor.note(AR));
    expect(title).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("link", { name: "Play from 03:12" })).toHaveAttribute("href", hrefFor.job("j9", 192));
  });

  it("All notes sends {}; a cite to a note outside the list still opens it", async () => {
    const f = stub((u, m) => {
      if (u === "/api/notes/chats?all=1") return json([]);
      if (u === "/api/notes/chats" && m === "POST") return json(chat("w2", "New chat", [], { note_id: null }), 201);
      if (u === "/api/notes/chats/w2/messages") return json(chat("w2", "q", [user("u1", "q"), ai("a1", "[sample] a [1]", { citations: [{ n: 1, kind: "notes", note_id: "n-far", job_id: null, t: null, quote: "x" }] })], { note_id: null }), 202);
    });
    render(<NoteChat notes={[]} folders={folders} />);
    await screen.findByText(/Try “What did we decide\?”/);
    ask("q");
    expect(await screen.findByRole("link", { name: "Open the note" })).toHaveAttribute("href", hrefFor.noteTab("n-far", "notes"));
    expect(calls(f, "/api/notes/chats", "POST")).toEqual([{}]);
  });
});

describe("F3 follow-up: No text model shows the server's reason", () => {
  it("uses tm.reason in the paragraph when set", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? err(404, "no_summary") : undefined), { ...TM, ready: false, reason: "[sample] Pick a model first." });
    render(<NoteSummary note={{ ...NOTE, body: "", marks: [], summary_detail: null, email: null, versions: 0 }} />);
    expect(await screen.findByRole("heading", { name: "No text model" })).toBeInTheDocument();
    expect(screen.getByText("[sample] Pick a model first.")).toBeInTheDocument();
  });
});
