/**
 * #84 (approved 16 Nov) Draft from what I said: 84-1 the strip above an empty Your notes (each state), 84-2 the drafted
 * badge + Undo (full draft and to-dos appended), EN + AR. `fetch` is stubbed; every text is [sample].
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Note, NoteDraft, NotePart } from "../api/types";
import { NoteEditor } from "../components/NoteEditor";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const part: NotePart = { id: "j1", n: 1, filename: "standup.ogg", created_at: "2026-11-11T09:00:00Z", audio_sec: 600, status: "done", progress: 1, audio_available: true, speakers: 3 };
const draft = (o: Partial<NoteDraft> = {}): NoteDraft => ({
  status: "done", error: null, counts: { notes: 2, todos: 3 }, progress: null, finished_at: "2026-11-11T10:00:00Z",
  model: "qwen3-8b", engine: "local", cloud: false, provider: null, created_at: "2026-11-11T09:59:00Z", flags: [], ...o,
});
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Thursday standup", folder_id: "meetings", pinned: false, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z", jobs: [part], total_sec: 600, summary: "none",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "", marks: [],
  summary_detail: null, email: null, versions: 0, ai_draft: false, draft: null, owner_voice: "found", ...o,
});
type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;
function stub(h: Handler) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => h(String(input), init));
  vi.stubGlobal("fetch", f);
  return f;
}
const TM = { source: "local", model: "qwen3-8b", ready: true };
const calls = (f: ReturnType<typeof stub>, m: string) => f.mock.calls.filter(([, i]) => i?.method === m).map(([u, i]) => [String(u), i?.body ? JSON.parse(String(i.body)) : null]);
const flush = () => act(async () => { for (let i = 0; i < 4; i++) await Promise.resolve(); });
const box = () => screen.getByRole("textbox", { name: "Your notes" });
/** The page holds the note, as Notes.tsx / Job.tsx do. */
function Page({ start }: { start: Note }) {
  const [n, setN] = useState(start);
  return <NoteEditor note={n} onNote={setN} />;
}

afterEach(() => vi.unstubAllGlobals());

describe("84-1 Draft from what I said (empty note)", () => {
  it("found: who you are, the model line and the button; a click posts the draft and shows it running", async () => {
    const f = stub((u, i) => (u === "/api/notes/n1/draft" && i?.method === "POST" ? json(draft({ status: "running", counts: null, finished_at: null, progress: { step: "Drafting", done: 0, total: 2 } }), 202) : json(TM)));
    render(<Page start={note()} />);
    await flush();
    expect(screen.getByText("Your voice is in this recording")).toBeInTheDocument();
    expect(screen.getByText("qwen3-8b · local")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Draft from what I said" }));
    await flush();
    expect(calls(f, "POST")).toEqual([["/api/notes/n1/draft", null]]);
    expect(screen.getByText("Drafting from what you said…").parentElement).toHaveTextContent("part 1 of 2 · you can leave this page. Typing here stops the draft.");
    expect(screen.queryByRole("button", { name: "Draft from what I said" })).toBeNull();
  });

  it("a cloud text model says your lines leave this machine", async () => {
    stub(() => json({ ...TM, source: "cloud", model: "deepseek-v4.1-flash" }));
    render(<Page start={note()} />);
    await flush();
    expect(screen.getByText("deepseek-v4.1-flash · cloud: your lines leave this machine")).toBeInTheDocument();
  });

  it("a refused click (429 busy) is the red strip with Try again", async () => {
    stub((u) => (u.endsWith("/draft") ? json({ error: "busy", code: "busy", detail: "busy" }, 429) : json(TM)));
    render(<Page start={note()} />);
    fireEvent.click(screen.getByRole("button", { name: "Draft from what I said" }));
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't draft — Two note AI runs are already going — try again in a moment.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("a failed run shows its error line", () => {
    stub(() => json(TM));
    render(<Page start={note({ draft: draft({ status: "failed", counts: null, finished_at: null, error: { code: "bad_draft", detail: "[sample] the answer repeated the transcript" } }) })} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't draft — [sample] the answer repeated the transcript");
  });

  it("not found: each reason says its fix and offers its action", () => {
    stub(() => json(TM));
    const { rerender } = render(<NoteEditor note={note({ owner_voice: "no_me" })} onNote={() => {}} />);
    expect(screen.getByText("Your voice isn't marked yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Speakers" })).toHaveAttribute("href", "#/job/j1?tab=speakers");
    rerender(<NoteEditor note={note({ owner_voice: "not_matched" })} onNote={() => {}} />);
    expect(screen.getByText("No speaker here matched your voice")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Speakers" })).toBeInTheDocument();
    rerender(<NoteEditor note={note({ owner_voice: "not_diarized", jobs: [{ ...part, speakers: null }] })} onNote={() => {}} />);
    expect(screen.getByText("Speakers aren't found in this recording")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Find speakers" })).toBeInTheDocument();
    // no audio to find speakers in: the fix line stays, the button goes
    rerender(<NoteEditor note={note({ owner_voice: "not_diarized", jobs: [{ ...part, speakers: null, audio_available: false }] })} onNote={() => {}} />);
    expect(screen.queryByRole("button", { name: "Find speakers" })).toBeNull();
  });

  it("Find speakers runs them on the part and opens its Speakers tab", async () => {
    const f = stub((u) => (u.endsWith("/speakers/run") ? json({ id: "j1" }) : json(TM)));
    render(<Page start={note({ owner_voice: "not_diarized", jobs: [{ ...part, speakers: null }] })} />);
    fireEvent.click(screen.getByRole("button", { name: "Find speakers" }));
    await flush();
    expect(calls(f, "POST")).toEqual([["/api/jobs/j1/speakers/run", {}]]);
    expect(location.hash).toBe("#/job/j1?tab=speakers");
  });

  it("hidden: too little speech (owner default), a written note, a note without a recording, Trash", () => {
    stub(() => json(TM));
    const { rerender } = render(<NoteEditor note={note({ owner_voice: "too_little" })} onNote={() => {}} />);
    const none = () => expect(document.querySelector(".ne-ai")).toBeNull();
    none();
    rerender(<NoteEditor key="b" note={note({ body: "[sample] mine" })} onNote={() => {}} />);
    none();
    rerender(<NoteEditor key="c" note={note({ jobs: [] })} onNote={() => {}} />);
    none();
    rerender(<NoteEditor key="d" note={note({ deleted_at: "2026-11-12T10:00:00Z" })} onNote={() => {}} />);
    none();
  });

  it("typing hides the strip", () => {
    stub(() => json(TM));
    render(<Page start={note()} />);
    box().innerHTML = "<p>mine</p>";
    fireEvent.input(box());
    expect(screen.queryByRole("button", { name: "Draft from what I said" })).toBeNull();
  });
});

describe("84-2 drafted note", () => {
  const BODY = "## What I said\n\n- [sample] the API stays [12:04]\n\n## My to-dos\n\n- [ ] [sample] send the schedule [12:05]";

  it("full draft: the badge; Undo empties the note on its base and brings the strip back, focus in the editor", async () => {
    const f = stub((_u, i) => (i?.method === "PATCH" ? json(note({ body: "", updated_at: "2026-11-11T10:02:00Z", draft: draft() })) : json(TM)));
    render(<Page start={note({ body: BODY, ai_draft: true, draft: draft() })} />);
    expect(screen.getByText("Drafted from what you said").parentElement).toHaveTextContent("Drafted from what you said · not used by the AI summary until you edit it");
    expect(box().querySelectorAll("ul.ck input[type=checkbox]")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await flush();
    expect(calls(f, "PATCH")).toEqual([["/api/notes/n1", { body: "", base_updated_at: "2026-11-11T10:00:00Z" }]]);
    expect(screen.queryByText("Drafted from what you said")).toBeNull();
    expect(screen.getByRole("button", { name: "Draft from what I said" })).toBeInTheDocument();
    expect(box()).toHaveFocus();
  });

  it("an Arabic draft is right-to-left; the badge stays English", () => {
    stub(() => json(TM));
    render(<Page start={note({ lang: "ar", body: "## ما قلته\n\n- [sample] نص\n\n## مهامي\n\n- [ ] [sample] مهمة", ai_draft: true, draft: draft() })} />);
    expect(box()).toHaveAttribute("dir", "rtl");
    expect(box().querySelector("h3")).toHaveTextContent("ما قلته");
    expect(screen.getByText("Drafted from what you said")).toBeInTheDocument();
  });

  it("typing hides the badge (the first edit is the owner's)", () => {
    stub(() => json(TM));
    render(<Page start={note({ body: BODY, ai_draft: true, draft: draft() })} />);
    box().innerHTML = "<p>mine</p>";
    fireEvent.input(box());
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });

  it("append: '3 to-dos added at the end'; Undo restores the version before the ai_todos one (emoji body)", async () => {
    const mine = "[sample] my own text";
    const appended = `${mine}\n\n## My to-dos\n\n- [ ] [sample] a\n- [ ] [sample] b\n- [ ] [sample] c 🎉`;
    const cp = (s: string) => [...s].length; // the server's SQL length() counts code points: the 🎉 is 1, not 2
    expect(cp(appended)).toBeLessThan(appended.length); // so "chars < body.length" would have picked n 4 itself
    const f = stub((u, i) => {
      if (u === "/api/notes/n1/versions") return json([
        { n: 4, title: "t", chars: cp(appended), created_at: "2026-11-11T10:00:00Z", label: "ai_todos" },
        { n: 3, title: "t", chars: cp(mine), created_at: "2026-11-11T09:58:00Z", label: null },
        { n: 2, title: "t", chars: 4, created_at: "2026-11-11T09:50:00Z", label: null },
      ]);
      if (u === "/api/notes/n1/versions/3/restore" && i?.method === "POST") return json(note({ body: mine, updated_at: "2026-11-11T10:03:00Z", draft: draft() }));
      return json(TM);
    });
    render(<Page start={note({ body: appended, draft: draft() })} />);
    expect(screen.getByText("3 to-dos added at the end").parentElement).toHaveTextContent("3 to-dos added at the end from what you said · qwen3-8b");
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await flush();
    expect(calls(f, "POST")).toEqual([["/api/notes/n1/versions/3/restore", { base_updated_at: "2026-11-11T10:00:00Z" }]]);
    expect(box()).toHaveTextContent(mine);
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull(); // updated_at moved past finished_at
  });

  it("append: no ai_todos version left → Undo says so and restores nothing", async () => {
    const f = stub((u) => (u === "/api/notes/n1/versions" ? json([{ n: 3, title: "t", chars: 4, created_at: "2026-11-11T09:58:00Z", label: null }]) : json(TM)));
    render(<Page start={note({ body: "[sample] x\n\n## My to-dos\n\n- [ ] [sample] a", draft: draft() })} />);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await flush();
    expect(calls(f, "POST")).toEqual([]);
    expect(screen.getByText(/isn't in Versions any more/)).toBeInTheDocument();
  });

  it("append badge goes once the note was edited after the draft", () => {
    stub(() => json(TM));
    render(<Page start={note({ body: "[sample] x", updated_at: "2026-11-11T11:00:00Z", draft: draft() })} />);
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();
  });
});
