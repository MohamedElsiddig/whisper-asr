/**
 * P9 F4 — 79-9 notes search (grouped per note, kind labels, the match marked, paging, meaning mode) + the snippet
 * sanitiser (only `<mark>` becomes an element) + 79-16b's Chat entry on the Notes page (pane ≥ 1600, side sheet
 * narrower). Every text is [sample].
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { NoteFolder, NoteListItem, NoteSearchGroup } from "../api/types";
import { hrefFor } from "../lib/router";
import { markedSnippet } from "../lib/search";
import { NotesPage } from "../pages/Notes";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const item = (o: Partial<NoteListItem> & { id: string; title: string }): NoteListItem => ({
  folder_id: "meetings", pinned: false, origin: "job", preview: "", created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z",
  lang: "en", jobs: [], total_sec: null, summary: "none", recording_deleted_at: null, part_deleted_at: null, deleted_at: null, ...o,
});
const part = (id: string, n: number) => ({ id, n, filename: `${id}.m4a`, created_at: "2026-11-11T09:00:00Z", audio_sec: 600, status: "done" as const, progress: 1, audio_available: true, speakers: null });
const folders: NoteFolder[] = [
  { id: "personal", name: "Personal", system: "personal", position: 0, count: 1 },
  { id: "meetings", name: "Meetings", system: "meetings", position: 1, count: 2 },
];
const STAND = item({ id: "n-stand", title: "Thursday standup", jobs: [part("j1", 1), part("j2", 2)], total_sec: 1200 });
const OFF = item({ id: "n-off", title: "Board offsite", jobs: [part("j3", 1)], total_sec: 600 });
const notes = [STAND, OFF, item({ id: "n-p", title: "Errands", folder_id: "personal" })];
const GROUPS: NoteSearchGroup[] = [
  { note: STAND, hits: [
    { kind: "body", snippet: "Sara owns the rollout <mark>timeline</mark> &amp; dates", job_id: null, t: null },
    { kind: "transcript", snippet: "First item is the deployment <mark>timeline</mark>", job_id: "j2", t: 15 },
    { kind: "summary", snippet: "Share the rollout <mark>timeline</mark>", job_id: null, t: null },
  ] },
  { note: OFF, hits: [{ kind: "title", snippet: "Board offsite", job_id: null, t: null }] },
];

type Handler = (url: URL, method: string, body: Record<string, unknown> | null) => Response | undefined;
function stub(h: Handler = () => undefined) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://x"), m = init?.method ?? "GET";
    const hit = h(url, m, init?.body ? JSON.parse(String(init.body)) : null);
    if (hit) return hit;
    const p = url.pathname;
    if (p === "/api/notes/folders") return json(folders);
    if (p === "/api/notes") return json({ items: url.searchParams.get("trash") ? [] : notes, next_cursor: null });
    if (p === "/api/notes/chats") return json([]);
    if (p === "/api/textmodel") return json({ source: "lmstudio", model: "m", ready: true, reason: null, cloud_allowed: false });
    const one = p.match(/^\/api\/notes\/([^/]+)$/);
    if (one) return json({ ...notes.find((n) => n.id === one[1]), body: "", marks: [], summary_detail: null, email: null, versions: 0 });
    return json({ error: "no stub", code: "x" }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const searches = (f: ReturnType<typeof stub>) =>
  f.mock.calls.filter(([u]) => new URL(String(u), "http://x").pathname === "/api/notes/search").map(([, i]) => JSON.parse(String(i!.body)));
const setWide = (on: boolean) =>
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: on && q === "(min-width: 1600px)", media: q, addEventListener() {}, removeEventListener() {} }));
const type = (q: string) => fireEvent.change(screen.getByRole("searchbox", { name: "Search notes and what was said" }), { target: { value: q } });

beforeEach(() => {
  setWide(false);
  window.history.replaceState(null, "", "#/notes");
});
afterEach(() => vi.unstubAllGlobals());

describe("snippet sanitiser (defence in depth: only <mark> becomes an element)", () => {
  const show = (s: string) => {
    const { container } = render(<p>{markedSnippet(s).map((x, i) => (x.mark ? <mark key={i}>{x.text}</mark> : <span key={i}>{x.text}</span>))}</p>);
    return container;
  };
  it("keeps <mark>, decodes the escaped text", () => {
    const c = show("a &lt;b&gt; &amp; <mark>timeline</mark> &quot;x&quot;");
    expect(c.querySelectorAll("mark")).toHaveLength(1);
    expect(c.querySelector("mark")!.textContent).toBe("timeline");
    expect(c.textContent).toBe('a <b> & timeline "x"');
  });
  it("script, img, attributes and a mark with attributes never become elements (inert text)", () => {
    const c = show('<script>alert(1)</script><img src=x onerror="alert(2)"><mark class="x" onclick="y">z</mark><b>b</b>');
    expect(c.querySelector("script, img, b, [onerror], [onclick], .x")).toBeNull();
    expect(c.querySelectorAll("mark")).toHaveLength(0);
    expect(c.querySelectorAll("p *").length).toBe(c.querySelectorAll("p > span").length); // only the text spans
    expect(c.textContent).toContain("<script>alert(1)</script>");
  });
  it("an unclosed <mark> marks to the end; a stray </mark> is dropped", () => {
    const c = show("x</mark> y <mark>z");
    expect(c.querySelector("mark")!.textContent).toBe("z");
    expect(c.textContent).toBe("x y z");
  });
});

describe("79-9 search", () => {
  it("debounced words search: grouped per note, kind labels, part time link, the match marked; Clear restores the list", async () => {
    const f = stub((u) => (u.pathname === "/api/notes/search" ? json({ items: GROUPS, next_cursor: null }) : undefined));
    render(<NotesPage />);
    await screen.findByText("Errands");
    expect(screen.getByRole("switch", { name: "Search by meaning" })).not.toBeChecked();
    expect(screen.getByText("Meaning search covers the recordings; your text is searched by words")).toBeInTheDocument();
    type("timeline");
    expect(await screen.findByText("· 4 matches for “timeline”, newest first")).toBeInTheDocument();
    expect(searches(f)).toEqual([{ q: "timeline", mode: "words" }]);
    const list = document.querySelector(".nt-list") as HTMLElement;
    const rows = [...list.querySelectorAll(".nt-li")] as HTMLElement[];
    expect(rows).toHaveLength(2);
    expect([...rows[0].querySelectorAll(".hit .k")].map((x) => x.textContent)).toEqual(["Your notes", "Transcript", "Summary"]);
    expect(within(rows[1]).getByText("Title")).toBeInTheDocument();
    expect(rows[0].querySelectorAll("mark")).toHaveLength(3);
    expect(rows[0].textContent).toContain("Sara owns the rollout timeline & dates");
    expect(within(rows[0]).getByRole("link", { name: "Play part 2 from 00:15" })).toHaveAttribute("href", hrefFor.job("j2", 15));
    expect(within(rows[0]).getByRole("link", { name: "Thursday standup" })).toHaveAttribute("href", hrefFor.note(STAND));
    expect(screen.queryByText("Errands")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(await screen.findByText("Errands")).toBeInTheDocument();
  });

  it("in a folder: searches that folder; meaning mode sends mode meaning; index_off explains", async () => {
    const f = stub((u, _m, b) => {
      if (u.pathname !== "/api/notes/search") return;
      return b?.mode === "meaning" ? json({ error: "off", code: "index_off", detail: "off" }, 409) : json({ items: [], next_cursor: null });
    });
    window.history.replaceState(null, "", hrefFor.notesAt("meetings"));
    render(<NotesPage folder="meetings" />);
    await screen.findByText("Thursday standup");
    type("zzz");
    expect(await screen.findByRole("heading", { name: "No matches for “zzz”" })).toBeInTheDocument();
    expect(searches(f)[0]).toEqual({ q: "zzz", mode: "words", folder: "meetings" });
    fireEvent.click(screen.getByRole("switch", { name: "Search by meaning" }));
    expect(await screen.findByText(/needs the meaning index, which is off/)).toBeInTheDocument();
    expect(searches(f).at(-1)).toEqual({ q: "zzz", mode: "meaning", folder: "meetings" });
  });

  it("Show more sends the opaque cursor and appends", async () => {
    const f = stub((u, _m, b) => {
      if (u.pathname !== "/api/notes/search") return;
      return b?.cursor === "opaque-2" ? json({ items: [GROUPS[1]], next_cursor: null }) : json({ items: [GROUPS[0]], next_cursor: "opaque-2" });
    });
    render(<NotesPage />);
    await screen.findByText("Errands");
    type("timeline");
    expect(await screen.findByText("1 note+")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("link", { name: "Board offsite" })).toBeInTheDocument();
    expect(searches(f).at(-1)).toEqual({ q: "timeline", mode: "words", cursor: "opaque-2" });
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });

  it("Show more: one page at a time, a note already listed is not repeated, a failed page keeps the list", async () => {
    let fail = true;
    let pages = 0;
    stub((u, _m, b) => {
      if (u.pathname !== "/api/notes/search") return;
      if (!b?.cursor) return json({ items: [GROUPS[0]], next_cursor: "c2" });
      pages++;
      if (fail) return json({ error: "boom", code: "x", detail: "boom" }, 500);
      return json({ items: [GROUPS[0], GROUPS[1]], next_cursor: null });
    });
    render(<NotesPage />);
    await screen.findByText("Errands");
    type("timeline");
    const more = await screen.findByRole("button", { name: "Show more" });
    fireEvent.click(more);
    fireEvent.click(more); // the second click while the first is in flight is ignored
    expect(await screen.findByText(/Couldn't load more/)).toBeInTheDocument();
    expect(pages).toBe(1);
    expect(screen.getByRole("link", { name: "Thursday standup" })).toBeInTheDocument(); // kept
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("link", { name: "Board offsite" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Thursday standup" })).toHaveLength(1);
    expect(screen.queryByText(/Couldn't load more/)).toBeNull();
  });

  it("a query of only one-letter words is not sent", async () => {
    const f = stub();
    render(<NotesPage />);
    await screen.findByText("Errands");
    type("a");
    await new Promise((t) => setTimeout(t, 400));
    expect(searches(f)).toEqual([]);
    expect(screen.getByText("Errands")).toBeInTheDocument();
  });

  it("Trash: no search box", async () => {
    stub();
    window.history.replaceState(null, "", hrefFor.notesAt("trash"));
    render(<NotesPage folder="trash" />);
    await screen.findByRole("heading", { name: "Trash is empty" });
    expect(screen.queryByRole("searchbox")).toBeNull();
  });
});

describe("79-16b Chat on the Notes page", () => {
  it("narrower than 1600 px: a side sheet dialog; Escape closes it", async () => {
    stub();
    render(<NotesPage />);
    await screen.findByText("Errands");
    const btn = screen.getByRole("button", { name: "Chat" });
    btn.focus();
    fireEvent.click(btn);
    const dlg = screen.getByRole("dialog", { name: "Chat with your notes" });
    expect(within(dlg).getByRole("combobox", { name: "Chat scope" })).toBeInTheDocument();
    expect(within(dlg).queryByRole("heading", { level: 3 })).toBeNull(); // the sheet carries the title
    expect(within(dlg).getByRole("textbox")).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(btn).toHaveFocus(); // focus goes back to the opener
  });

  it("Esc in the saved-chats menu closes only the menu, not the sheet", async () => {
    const c = { id: "w1", note_id: null, folder_id: null, title: "[sample] Launch", updated_at: "2026-11-11T10:00:00Z", message_count: 0, messages: [] };
    stub((u) => (u.pathname === "/api/notes/chats" ? json([c]) : u.pathname === "/api/notes/chats/w1" ? json(c) : undefined));
    render(<NotesPage />);
    await screen.findByText("Errands");
    fireEvent.click(screen.getByRole("button", { name: "Chat" }));
    const dlg = screen.getByRole("dialog", { name: "Chat with your notes" });
    fireEvent.click(await within(dlg).findByRole("button", { name: /Chats · 1/ }));
    const menu = await screen.findByRole("menu", { name: "Saved chats" });
    fireEvent.keyDown(menu, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    expect(screen.getByRole("dialog", { name: "Chat with your notes" })).toBeInTheDocument();
  });

  it("≥ 1600 px: the right pane switches Preview | Chat", async () => {
    setWide(true);
    stub();
    render(<NotesPage />);
    await screen.findByRole("complementary", { name: "Preview: Thursday standup" });
    fireEvent.click(screen.getByRole("button", { name: "Chat" }));
    const pane = screen.getByRole("complementary", { name: "Chat with your notes" });
    expect(within(pane).getByRole("button", { name: "Chat" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.change(await within(pane).findByRole("textbox"), { target: { value: "[sample] kept" } });
    fireEvent.click(within(pane).getByRole("button", { name: "Preview" }));
    const prev = await screen.findByRole("complementary", { name: "Preview: Thursday standup" });
    fireEvent.click(within(prev).getByRole("button", { name: "Chat" }));
    expect(screen.getByRole("textbox", { name: "Ask your notes" })).toHaveValue("[sample] kept"); // the typed question survives
  });
});
