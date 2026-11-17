/**
 * P9 F2 — the Your notes editor (79-3 A approved 11 Nov): Markdown round-trip, autosave 1 s after typing with
 * `base_updated_at`, 409 `edited_elsewhere` (Show theirs / Keep mine), couldn't save + retry every 5 s, versions +
 * Restore, a note in Trash is read-only, Arabic RTL. `fetch` is stubbed; every text is [sample].
 */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Note } from "../api/types";
import { draft, htmlToMd, mdToHtml, NoteEditor } from "../components/NoteEditor";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Thursday standup", folder_id: "meetings", pinned: false, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z", jobs: [], total_sec: null, summary: "none",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "## Agenda\n\n- rollout", marks: [],
  summary_detail: null, email: null, versions: 2, ...o,
});

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;
function stub(h: Handler) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => h(String(input), init));
  vi.stubGlobal("fetch", f);
  return f;
}
const patches = (f: ReturnType<typeof stub>) => f.mock.calls.filter(([u, i]) => String(u) === "/api/notes/n1" && i?.method === "PATCH").map(([, i]) => JSON.parse(String(i!.body)));
const box = () => screen.getByRole("textbox", { name: "Your notes" });
/** Types by replacing the editor's content, as the browser would after an edit. */
const type = (md: string) => {
  box().innerHTML = mdToHtml(md);
  fireEvent.input(box());
};
const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  localStorage.clear();
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("Markdown subset (stored as Markdown, edited as rich text)", () => {
  it("round-trips heading, bold, italic, code, link, list, numbered list and checklist", () => {
    const md = "## Agenda\n\n- one\n- two\n\n- [ ] ask Omar\n- [x] share numbers\n\n1. first\n2. second\n\nSome **bold**, *italic*, `code` and a [link](https://example.com/a?b=1&c=2).\nSecond line";
    const d = document.createElement("div");
    d.innerHTML = mdToHtml(md);
    expect(d.querySelector("h3")).toHaveTextContent("Agenda");
    expect(d.querySelectorAll("ul.ck input[type=checkbox]")).toHaveLength(2);
    expect(d.querySelector("a")).toHaveAttribute("href", "https://example.com/a?b=1&c=2");
    expect(htmlToMd(d)).toBe(md);
  });

  it("escapes everything; only http(s) / mailto become links, any other stays as its literal text", () => {
    const md = '<img src=x onerror="alert(1)"> [bad](javascript:alert(1)) [ok](mailto:a@b.c)';
    const d = document.createElement("div");
    d.innerHTML = mdToHtml(md);
    expect(d.querySelector("img")).toBeNull();
    expect(d.querySelectorAll("a")).toHaveLength(1);
    expect(d.querySelector("a")).toHaveAttribute("href", "mailto:a@b.c");
    expect(d.textContent).toContain('<img src=x onerror="alert(1)"> [bad](javascript:alert(1))');
    expect(htmlToMd(d)).toBe(md);
  });

  it("a URL with brackets round-trips (stored percent-encoded)", () => {
    // the bare `)` ends a Markdown link, so the editor writes it encoded; that form is stable
    const d = document.createElement("div");
    d.innerHTML = '<p><a href="https://en.wikipedia.org/wiki/Raft_(algorithm)">Raft</a></p>';
    const md = htmlToMd(d);
    expect(md).toBe("[Raft](https://en.wikipedia.org/wiki/Raft_%28algorithm%29)");
    const d2 = document.createElement("div");
    d2.innerHTML = mdToHtml(md);
    expect(d2.querySelector("a")).toHaveAttribute("href", "https://en.wikipedia.org/wiki/Raft_%28algorithm%29");
    expect(htmlToMd(d2)).toBe(md);
  });

  it("checkboxes are named and disabled when read-only", () => {
    const d = document.createElement("div");
    d.innerHTML = mdToHtml("- [ ] a", true);
    expect(d.querySelector("input")).toBeDisabled();
    expect(d.querySelector("input")).toHaveAttribute("aria-label", "Done");
  });

  it("reads what the browser's own editing makes (div lines, strong/em, a ticked box)", () => {
    const d = document.createElement("div");
    d.innerHTML = '<div>first <strong>b</strong> <em>i</em></div><div><br></div><ul class="ck"><li><input type="checkbox">x</li></ul>';
    (d.querySelector("input") as HTMLInputElement).checked = true;
    expect(htmlToMd(d)).toBe("first **b** *i*\n\n- [x] x");
  });
});

describe("autosave", () => {
  it("saves 1 s after typing stops, with base_updated_at, then shows Saved hh:mm", async () => {
    const f = stub((_u, i) => (i?.method === "PATCH" ? json(note({ body: "## Agenda\n\n- rollout\n- dates", updated_at: "2026-11-11T10:05:00Z" })) : json({})));
    const onNote = vi.fn();
    render(<NoteEditor note={note()} onNote={onNote} />);
    expect(box().querySelector("h3")).toHaveTextContent("Agenda");
    type("## Agenda\n\n- rollout\n- dates");
    expect(screen.getByRole("status")).toHaveTextContent("Saving…");
    act(() => void vi.advanceTimersByTime(900));
    expect(patches(f)).toHaveLength(0);
    type("## Agenda\n\n- rollout\n- dates"); // still typing: the 1 s starts again
    act(() => void vi.advanceTimersByTime(900));
    expect(patches(f)).toHaveLength(0);
    await act(async () => void vi.advanceTimersByTime(100));
    await flush();
    expect(patches(f)).toEqual([{ body: "## Agenda\n\n- rollout\n- dates", base_updated_at: "2026-11-11T10:00:00Z" }]);
    expect(onNote).toHaveBeenCalledWith(expect.objectContaining({ updated_at: "2026-11-11T10:05:00Z" }));
    expect(screen.getByRole("status")).toHaveTextContent(/Saved \d\d:\d\d/);
  });

  it("an edit that changes nothing saves nothing", async () => {
    const f = stub(() => json({}));
    render(<NoteEditor note={note()} onNote={() => {}} />);
    type("## Agenda\n\n- rollout");
    await act(async () => void vi.advanceTimersByTime(2000));
    expect(patches(f)).toHaveLength(0);
  });

  it("changed in another tab: the amber strip; Keep mine saves over theirs, Show theirs loads theirs", async () => {
    const theirs = note({ body: "Their text", updated_at: "2026-11-11T10:07:00Z" });
    let conflict = true;
    const f = stub((_u, i) => {
      if (i?.method !== "PATCH") return json({});
      if (conflict) return json({ error: "edited elsewhere", code: "edited_elsewhere", detail: "edited elsewhere", note: theirs }, 409);
      return json(note({ body: "Mine", updated_at: "2026-11-11T10:08:00Z" }));
    });
    const onNote = vi.fn();
    const { unmount } = render(<NoteEditor note={note()} onNote={onNote} />);
    type("Mine");
    await act(async () => void vi.advanceTimersByTime(1000));
    await flush();
    const strip = screen.getByRole("alert");
    expect(strip).toHaveTextContent("Changed in another tab at");
    expect(strip).toHaveTextContent("Your typing here is not saved yet.");
    expect(box()).toHaveTextContent("Mine");
    conflict = false;
    fireEvent.click(within(strip).getByRole("button", { name: "Keep mine" }));
    await flush();
    expect(patches(f)[1]).toEqual({ body: "Mine", base_updated_at: "2026-11-11T10:07:00Z" });
    expect(screen.queryByRole("alert")).toBeNull();
    unmount();

    conflict = true;
    render(<NoteEditor note={note()} onNote={onNote} />);
    type("Mine again");
    await act(async () => void vi.advanceTimersByTime(1000));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Show theirs" }));
    expect(box()).toHaveTextContent("Their text");
    expect(onNote).toHaveBeenLastCalledWith(theirs);
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("couldn't save: the text stays, the red strip says it retries every 5 s, and it does", async () => {
    let down = true;
    const f = stub((_u, i) => {
      if (i?.method !== "PATCH") return json({});
      if (down) throw new TypeError("Failed to fetch");
      return json(note({ body: "Kept", updated_at: "2026-11-11T10:09:00Z" }));
    });
    render(<NoteEditor note={note()} onNote={() => {}} />);
    type("Kept");
    await act(async () => void vi.advanceTimersByTime(1000));
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save — the app isn't answering. Your text stays in this tab; it retries every 5 s.");
    expect(screen.getByRole("status")).toHaveTextContent("Not saved — retrying");
    expect(box()).toHaveTextContent("Kept");
    down = false;
    await act(async () => void vi.advanceTimersByTime(5000));
    await flush();
    expect(patches(f)).toHaveLength(2);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/Saved/);
  });

  it("switching tab within 1 s saves on the way out; back on the tab the edit is there and the next save is no 409", async () => {
    let server = note();
    const f = stub((_u, i) => {
      if (i?.method !== "PATCH") return json({});
      const b = JSON.parse(String(i.body));
      if (b.base_updated_at !== server.updated_at) return json({ error: "x", code: "edited_elsewhere", detail: "x", note: server }, 409);
      server = { ...server, body: b.body, updated_at: new Date(Date.parse(server.updated_at) + 60_000).toISOString() };
      return json(server);
    });
    // The page holds the note; the tab mounts and unmounts the editor (as Job.tsx / Notes.tsx do).
    function Page() {
      const [n, setN] = useState(note());
      const [on, setOn] = useState(true);
      return <><button onClick={() => setOn((x) => !x)}>tab</button>{on && <NoteEditor note={n} onNote={setN} />}</>;
    }
    render(<Page />);
    type("Mine");
    fireEvent.click(screen.getByRole("button", { name: "tab" })); // AI Summary, before the 1 s
    await flush();
    await flush();
    expect(patches(f)).toEqual([{ body: "Mine", base_updated_at: "2026-11-11T10:00:00Z" }]);
    fireEvent.click(screen.getByRole("button", { name: "tab" })); // back
    expect(box()).toHaveTextContent("Mine");
    type("Mine, then more");
    await act(async () => void vi.advanceTimersByTime(1000));
    await flush();
    expect(patches(f)[1]).toEqual({ body: "Mine, then more", base_updated_at: "2026-11-11T10:01:00.000Z" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("never loses typing: a leave-save that gets a 409 keeps a draft; the next open offers it (Use it saves it)", async () => {
    const theirs = note({ body: "Their text", updated_at: "2026-11-11T10:07:00Z" });
    let conflict = true;
    const f = stub((_u, i) => {
      if (i?.method !== "PATCH") return json({});
      if (conflict) return json({ error: "x", code: "edited_elsewhere", detail: "x", note: theirs }, 409);
      return json(note({ body: JSON.parse(String(i.body)).body, updated_at: "2026-11-11T10:09:00Z" }));
    });
    const onNote = vi.fn();
    const { unmount } = render(<NoteEditor note={note()} onNote={onNote} />);
    type("My words");
    unmount();
    await flush();
    await flush();
    expect(onNote).toHaveBeenLastCalledWith(theirs);
    expect(draft.get("n1")?.body).toBe("My words");
    conflict = false;
    render(<NoteEditor note={theirs} onNote={() => {}} />);
    const strip = screen.getByRole("alert");
    expect(strip).toHaveTextContent(/Your unsaved text from \d\d:\d\d didn't reach the app/);
    expect(box()).toHaveTextContent("Their text");
    fireEvent.click(within(strip).getByRole("button", { name: "Use it" }));
    expect(box()).toHaveTextContent("My words");
    await act(async () => void vi.advanceTimersByTime(1000));
    await flush();
    expect(patches(f).at(-1)).toEqual({ body: "My words", base_updated_at: "2026-11-11T10:07:00Z" });
    expect(draft.get("n1")).toBeNull();
  });

  it("a leave-save with no answer keeps a draft; Discard drops it; a leave-save that lands keeps none", async () => {
    let down = true;
    stub((_u, i) => {
      if (i?.method !== "PATCH") return json({});
      if (down) return Promise.reject(new TypeError("Failed to fetch"));
      return json(note({ body: "Saved fine", updated_at: "2026-11-11T10:09:00Z" }));
    });
    const first = render(<NoteEditor note={note()} onNote={() => {}} />);
    type("Offline words");
    first.unmount();
    await flush();
    await flush();
    expect(draft.get("n1")?.body).toBe("Offline words");
    const second = render(<NoteEditor note={note()} onNote={() => {}} />);
    fireEvent.click(within(screen.getByRole("alert")).getByRole("button", { name: "Discard" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(draft.get("n1")).toBeNull();
    down = false;
    type("Saved fine");
    second.unmount();
    await flush();
    await flush();
    expect(draft.get("n1")).toBeNull();
  });

  it("a save while one is on its way waits for it and sends the new base (never a 409 against itself)", async () => {
    let answer!: (r: Response) => void;
    const f = stub((_u, i) => (i?.method === "PATCH" ? (patches(f).length === 1 ? new Promise<Response>((r) => (answer = r)) : json(note({ body: "two", updated_at: "2026-11-11T10:02:00Z" }))) : json({})));
    render(<NoteEditor note={note()} onNote={() => {}} />);
    type("one");
    await act(async () => void vi.advanceTimersByTime(1000));
    type("two");
    await act(async () => void vi.advanceTimersByTime(1000));
    expect(patches(f)).toHaveLength(1); // the second waits
    await act(async () => answer(json(note({ body: "one", updated_at: "2026-11-11T10:01:00Z" }))));
    await flush();
    await flush();
    expect(patches(f)[1]).toEqual({ body: "two", base_updated_at: "2026-11-11T10:01:00Z" });
  });

  it("typing back to the saved text clears the failed strip", async () => {
    stub((_u, i) => (i?.method === "PATCH" ? Promise.reject(new TypeError("Failed to fetch")) : json({})));
    render(<NoteEditor note={note()} onNote={() => {}} />);
    type("Oops");
    await act(async () => void vi.advanceTimersByTime(1000));
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save");
    type("## Agenda\n\n- rollout");
    await act(async () => void vi.advanceTimersByTime(1000));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(/Saved/);
  });
});

describe("versions, Trash, Arabic", () => {
  it("Versions · N lists the kept versions; one opens read-only; Restore this version brings it back", async () => {
    const restored = note({ body: "Older text", updated_at: "2026-11-11T11:00:00Z", versions: 3 });
    const f = stub((u, i) => {
      if (u === "/api/notes/n1/versions") return json([{ n: 2, title: "t", chars: 10, created_at: "2026-11-10T17:12:00Z" }, { n: 1, title: "t", chars: 4, created_at: "2026-11-10T09:03:00Z" }]);
      if (u === "/api/notes/n1/versions/2" && !i?.method) return json({ n: 2, title: "t", body: "## Older\n\nOlder text", created_at: "2026-11-10T17:12:00Z" });
      if (u === "/api/notes/n1/versions/2/restore" && i?.method === "POST") return json(restored);
      return json({});
    });
    const onNote = vi.fn();
    render(<NoteEditor note={note()} onNote={onNote} />);
    fireEvent.click(screen.getByRole("button", { name: "Versions · 2" }));
    await flush();
    const list = screen.getByRole("complementary", { name: "Versions" });
    expect(list).toHaveTextContent("last 20 kept");
    expect(within(list).getByRole("button", { name: /^Now/ })).toHaveAttribute("aria-current", "true");
    fireEvent.click(within(list).getByRole("button", { name: /10 characters/ }));
    await flush();
    expect(within(list).getByRole("button", { name: /10 characters/ })).toHaveAttribute("aria-current", "true");
    expect(screen.getByText(/Viewing the version from/)).toHaveTextContent("— read-only.");
    expect(screen.getByRole("document", { name: /^Version from/ }).querySelector("h3")).toHaveTextContent("Older");
    // the editor (and any unsaved text) stays, hidden; formatting is off; the old checkboxes can't be ticked
    expect(document.querySelector('[aria-label="Your notes"]')).not.toBeVisible();
    expect(screen.getByRole("button", { name: "Bold" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Restore this version" }));
    await flush();
    await flush();
    expect(screen.queryByText(/Viewing the version from/)).toBeNull();
    expect(f.mock.calls.some(([u, i]) => String(u) === "/api/notes/n1/versions/2/restore" && i?.method === "POST")).toBe(true);
    expect(box()).toHaveTextContent("Older text");
    expect(onNote).toHaveBeenCalledWith(restored);
  });

  it("Restore sends base_updated_at; a 409 edited_elsewhere shows the amber strip and restores nothing", async () => {
    const theirs = note({ body: "Their text", updated_at: "2026-11-11T10:07:00Z" });
    const f = stub((u, i) => {
      if (u === "/api/notes/n1/versions") return json([{ n: 2, title: "t", chars: 10, created_at: "2026-11-10T17:12:00Z" }]);
      if (u === "/api/notes/n1/versions/2" && !i?.method) return json({ n: 2, title: "t", body: "Older text", created_at: "2026-11-10T17:12:00Z" });
      if (u === "/api/notes/n1/versions/2/restore") return json({ error: "x", code: "edited_elsewhere", detail: "x", note: theirs }, 409);
      return json({});
    });
    const onNote = vi.fn();
    render(<NoteEditor note={note()} onNote={onNote} />);
    fireEvent.click(screen.getByRole("button", { name: "Versions · 2" }));
    await flush();
    fireEvent.click(within(screen.getByRole("complementary", { name: "Versions" })).getByRole("button", { name: /10 characters/ }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Restore this version" }));
    await flush();
    await flush();
    const post = f.mock.calls.find(([u]) => String(u) === "/api/notes/n1/versions/2/restore")!;
    expect(JSON.parse(String(post[1]?.body))).toEqual({ base_updated_at: "2026-11-11T10:00:00Z" });
    expect(screen.getByRole("alert")).toHaveTextContent("Changed in another tab at");
    expect(onNote).not.toHaveBeenCalled();
  });

  it("Restore after a save that failed keeps the typing (nothing restored); Escape closes the versions", async () => {
    const f = stub((u, i) => {
      if (u === "/api/notes/n1/versions") return json([{ n: 2, title: "t", chars: 10, created_at: "2026-11-10T17:12:00Z" }]);
      if (u === "/api/notes/n1/versions/2" && !i?.method) return json({ n: 2, title: "t", body: "Older", created_at: "2026-11-10T17:12:00Z" });
      if (i?.method === "PATCH") return Promise.reject(new TypeError("Failed to fetch"));
      return json({});
    });
    render(<NoteEditor note={note({ body: "- [ ] a" })} onNote={() => {}} />);
    type("My unsaved typing");
    fireEvent.click(screen.getByRole("button", { name: "Versions · 2" }));
    await flush();
    fireEvent.click(within(screen.getByRole("complementary", { name: "Versions" })).getByRole("button", { name: /10 characters/ }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Restore this version" }));
    await flush();
    await flush();
    expect(f.mock.calls.some(([u]) => String(u).endsWith("/restore"))).toBe(false);
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save");
    expect(document.querySelector('[aria-label="Your notes"]')).toHaveTextContent("My unsaved typing");
    fireEvent.keyDown(screen.getByRole("complementary", { name: "Versions" }), { key: "Escape" });
    expect(screen.queryByRole("complementary", { name: "Versions" })).toBeNull();
    expect(screen.getByRole("button", { name: "Versions · 2" })).toHaveFocus();
    expect(box()).toBeVisible();
  });

  it("a note in Trash is read-only: no editing, no formatting, no Restore of versions", () => {
    stub(() => json([]));
    render(<NoteEditor note={note({ deleted_at: "2026-11-12T10:00:00Z", body: "- [x] done" })} onNote={() => {}} />);
    expect(box().querySelector("input")).toBeDisabled();
    expect(box()).toHaveAttribute("contenteditable", "false");
    expect(box()).toHaveAttribute("aria-readonly", "true");
    expect(screen.getByRole("button", { name: "Bold" })).toBeDisabled();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("Arabic notes are right-to-left; marks from the recording link to their moment", () => {
    stub(() => json({}));
    render(<NoteEditor note={note({ lang: "ar", body: "[sample] نقاط للمراجعة", marks: [{ job_id: "j1", t: 16, note: "retention" }] })} onNote={() => {}} />);
    expect(box()).toHaveAttribute("dir", "rtl");
    expect(box()).toHaveAttribute("lang", "ar");
    expect(screen.getByRole("link", { name: "Play from 00:16" })).toHaveAttribute("href", "#/job/j1?t=16");
  });

  it("an empty note shows the hint", () => {
    stub(() => json({}));
    render(<NoteEditor note={note({ body: "" })} onNote={() => {}} />);
    expect(box()).toHaveAttribute("data-empty", "true");
    expect(box()).toHaveAttribute("data-ph", "Write your notes — agenda, decisions, to-dos. They feed the AI summary.");
    // text typed and deleted leaves the browser's empty block; it is cleared so the hint sits right after the caret
    box().innerHTML = "<p><br></p>";
    fireEvent.input(box());
    expect(box().innerHTML).toBe("");
    expect(box()).toHaveAttribute("data-empty", "true");
  });
});
