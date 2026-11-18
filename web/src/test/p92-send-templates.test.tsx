/**
 * #92 (approved 17 Nov): 92-2 Send dialog + Sent log, 92-3 template chips + the Notes tile Templates row.
 * `fetch` is stubbed; every name, repo and URL is [sample] — never a real token or webhook.
 */
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setSettings } from "../api/store";
import type { Connector, Note, NotePart, NoteSend, NoteSummary, Settings } from "../api/types";
import { NoteEditor } from "../components/NoteEditor";
import { SendDialog } from "../components/SendDialog";
import { NotesCard } from "../components/StorageCards";
import { BUILTIN_TEMPLATES } from "../lib/noteTemplates";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;
function stub(h: Handler) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => h(String(input), init));
  vi.stubGlobal("fetch", f);
  return f;
}
const posts = (f: ReturnType<typeof stub>, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && (i?.method === "POST" || i?.method === "PATCH" || i?.method === "PUT")).map(([, i]) => JSON.parse(String(i!.body)));
const flush = () => act(async () => { for (let i = 0; i < 6; i++) await Promise.resolve(); });

const part: NotePart = { id: "j1", n: 1, filename: "sync.ogg", created_at: "2026-11-16T09:00:00Z", audio_sec: 3000, status: "done", progress: 1, audio_available: true, speakers: 3 };
const summary = {
  lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 0, parts: 1, audio_sec: 3000 }, progress: null, error: null,
  purpose: "Ship on the 24th.", subjects: [], outcomes: [], discussion: [],
  next_steps: [{ text: "update the changelog", owner: "Brent", t: 860, job_id: "j1" }, { text: "move the worker", owner: null, t: null, job_id: null }],
  model: "m", engine: "local", cloud: false, provider: null, created_at: "2026-11-16T10:00:00Z", flags: [],
} as NoteSummary;
const BODY = "## My to-dos\n- [ ] Send Brent the numbers [14:20]\n- [ ] Record a voice sample [31:40]\n- [x] Done already\n- [ ] Book the GPU box";
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Q4 launch sync", folder_id: "meetings", pinned: false, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-16T09:00:00Z", updated_at: "2026-11-16T10:00:00Z", jobs: [part], total_sec: 3000, summary: "done",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: BODY, marks: [],
  summary_detail: summary, email: null, versions: 1, ai_draft: false, draft: null, owner_voice: undefined, ...o,
});
const con = (o: Partial<Connector>): Connector => ({ id: "c1", kind: "slack_webhook", label: "Team updates", config: {}, has_secret: true, secret_hint: "••••abcd", enabled: true, last_test: null, ...o });
const SLACK = con({});
const GH = con({ id: "c2", kind: "github", label: "Work repos", config: { repos: ["acme/console", "acme/worker"] } });
const OFF = con({ id: "c3", kind: "linear", label: "ENG", enabled: false });

function open(cs: Connector[], send: Handler = () => json({ status: "sent", urls: [], failed: [] }), n = note()) {
  const onSent = vi.fn();
  const onClose = vi.fn();
  const f = stub((u, i) => (u === "/api/connectors" ? json(cs) : u === "/api/notes/n1/send" ? send(u, i) : json({})));
  render(<SendDialog note={n} onClose={onClose} onSent={onSent} />);
  return { f, onSent, onClose };
}

afterEach(() => vi.unstubAllGlobals());

describe("92-2 Send dialog", () => {
  it("Slack: the request's message is exactly the previewed text, edits included; off connectors are disabled", async () => {
    const { f, onSent } = open([SLACK, GH, OFF]);
    await flush();
    expect(screen.getByRole("combobox", { name: "To" })).toHaveFocus();
    expect(screen.getByRole("option", { name: "ENG · off" })).toBeDisabled();
    const ta = screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement;
    expect(ta.value).toBe("*Q4 launch sync* · 16 Nov\nShip on the 24th.\n\n*Next steps*\n• Brent — update the changelog\n• move the worker");
    expect(screen.getByText(/leaves this machine for Slack \(Team updates\)/)).toBeInTheDocument();
    fireEvent.change(ta, { target: { value: ta.value + "\n[sample] edited" } });
    expect(screen.getByText(`${ta.value.length} / 4 000 · what you see is exactly what's sent`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send to Slack" }));
    await flush();
    const [b] = posts(f, "/api/notes/n1/send");
    expect(b).toMatchObject({ connector_id: "c1", target: "", message: ta.value, what: "summary", items: 2 });
    expect(b.client_send_id).toMatch(/^[a-z0-9]{8,64}$/);
    expect(screen.getByText(/Posted to Team updates/)).toBeInTheDocument();
    expect(screen.getByText(/a Slack webhook gives no link/)).toBeInTheDocument();
    expect(ta).toBeDisabled(); // locked after done
    expect(screen.getByRole("button", { name: "Done" })).toBeInTheDocument();
    expect(onSent).toHaveBeenCalled();
  });

  it("Slack: My to-dos sends the open to-dos with their refs and counts them", async () => {
    const { f } = open([SLACK]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "My to-dos · 3" }));
    const ta = screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement;
    expect(ta.value).toBe("*Q4 launch sync* · 16 Nov\n\n*My to-dos*\n• Send Brent the numbers [14:20]\n• Record a voice sample [31:40]\n• Book the GPU box");
    fireEvent.click(screen.getByRole("button", { name: "Send to Slack" }));
    await flush();
    expect(posts(f, "/api/notes/n1/send")[0]).toMatchObject({ message: ta.value, what: "todos", items: 3 });
  });

  it("issues: unticking changes the count and the button; 0 ticked disables it; body = item + ref + note title", async () => {
    const { f } = open([GH], () => json({ status: "sent", urls: ["https://github.example/acme/console/issues/1", "https://github.example/acme/console/issues/2"], failed: [] }));
    await flush();
    expect(screen.getByRole("combobox", { name: "Repo" })).toHaveValue("acme/console");
    expect(screen.getByRole("button", { name: "Create 3 issues" })).toBeEnabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Create issue 2" }));
    expect(screen.getByRole("button", { name: "Create 2 issues" })).toBeEnabled();
    expect(screen.getByText(/These 2 issues leave this machine for GitHub \(acme\/console\)/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "Issue 1 title" }), { target: { value: "Numbers to Brent" } });
    fireEvent.click(screen.getByRole("button", { name: "Create 2 issues" }));
    await flush();
    expect(posts(f, "/api/notes/n1/send")[0]).toMatchObject({
      connector_id: "c2", target: "acme/console", what: "todos",
      issues: [
        { title: "Numbers to Brent", body: "Send Brent the numbers [14:20]\n\nFrom the note “Q4 launch sync”" },
        { title: "Book the GPU box", body: "Book the GPU box\n\nFrom the note “Q4 launch sync”" },
      ],
    });
    expect(posts(f, "/api/notes/n1/send")[0].items).toBeUndefined();
    for (const n of [1, 3]) fireEvent.click(screen.getByRole("checkbox", { name: `Create issue ${n}` }));
    expect(screen.getByRole("checkbox", { name: "Create issue 1" })).toBeDisabled(); // locked after done
  });

  it("issues with nothing ticked can't be created", async () => {
    open([GH]);
    await flush();
    for (const n of [1, 2, 3]) fireEvent.click(screen.getByRole("checkbox", { name: `Create issue ${n}` }));
    expect(screen.getByRole("button", { name: "Create 0 issues" })).toBeDisabled();
  });

  it("partial: links what was made, Try the 1 left re-sends only the failed item with a new client_send_id", async () => {
    let n = 0;
    const { f } = open([GH], () =>
      ++n === 1
        ? json({ status: "partial", urls: ["https://github.example/acme/console/issues/142", "https://github.example/acme/console/issues/143"], failed: [{ index: 2, code: "secret_rejected" }] })
        : json({ status: "sent", urls: ["https://github.example/acme/console/issues/144"], failed: [] }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Create 3 issues" }));
    await flush();
    const strip = screen.getByText("2 of 3 created").closest(".spstrip") as HTMLElement;
    expect(within(strip).getByRole("link", { name: "#142 ↗" })).toHaveAttribute("href", "https://github.example/acme/console/issues/142");
    expect(strip).toHaveTextContent("“Book the GPU box” failed: GitHub refused the token");
    fireEvent.click(screen.getByRole("button", { name: "Try the 1 left" }));
    await flush();
    const [a, b] = posts(f, "/api/notes/n1/send");
    expect(b.issues).toEqual([a.issues[2]]);
    expect(b.client_send_id).not.toBe(a.client_send_id);
    expect(screen.getByText("3 issues created in acme/console")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "#144 Book the GPU box ↗" })).toBeInTheDocument();
  });

  it("failed: red alert, nothing posted, Try again reuses the id; Open Connectors", async () => {
    const { f } = open([SLACK], () => json({ error: "send_failed", code: "send_failed", detail: "x", service_status: 404 }, 502));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Send to Slack" }));
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't send — Slack answered 404: this webhook was removed. Nothing was posted.");
    expect(screen.getByRole("link", { name: "Open Connectors" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await flush();
    const [a, b] = posts(f, "/api/notes/n1/send");
    expect(b.client_send_id).toBe(a.client_send_id);
  });

  it("while sending, Esc, the backdrop and X don't close (the result would be lost); after, they do", async () => {
    let done!: (r: Response) => void;
    const { onClose } = open([SLACK], () => new Promise<Response>((r) => (done = r)));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Send to Slack" }));
    await flush();
    const x = screen.getByRole("button", { name: "Close" });
    expect(x).toBeDisabled();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.mouseDown(document.querySelector(".li-back")!);
    fireEvent.click(x);
    expect(onClose).not.toHaveBeenCalled();
    done(json({ status: "sent", urls: [], failed: [] }));
    await flush();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("limits: items is capped at 100; a blank title or more than 20 ticked issues disables Create", async () => {
    const many = Array.from({ length: 101 }, (_, i) => `- [ ] task ${i}`).join("\n");
    const { f } = open([SLACK, GH], undefined, note({ body: many, summary_detail: null }));
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Send to Slack" }));
    await flush();
    expect(posts(f, "/api/notes/n1/send")[0].items).toBe(100);
    cleanup();
    open([GH], undefined, note({ body: many.split("\n").slice(0, 21).join("\n") }));
    await flush();
    expect(screen.getByRole("button", { name: "Create 21 issues" })).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox", { name: "Create issue 21" }));
    expect(screen.getByRole("button", { name: "Create 20 issues" })).toBeEnabled();
    fireEvent.change(screen.getByRole("textbox", { name: "Issue 1 title" }), { target: { value: "  " } });
    expect(screen.getByRole("button", { name: "Create 20 issues" })).toBeDisabled();
  });

  it("Linear with no team is disabled in To, and not the default", async () => {
    open([con({ id: "c4", kind: "linear", label: "ENG" }), SLACK]);
    await flush();
    expect(screen.getByRole("option", { name: "ENG · pick a team in Connectors" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "To" })).toHaveValue("c1");
  });

  it("Arabic note: the prefilled Slack labels are Arabic", async () => {
    open([SLACK], undefined, note({ lang: "ar" }));
    await flush();
    expect((screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement).value).toContain("*الخطوات التالية*");
    fireEvent.click(screen.getByRole("button", { name: "My to-dos · 3" }));
    expect((screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement).value).toContain("*مهامي*");
  });

  it("no connector: the empty state and Open Connectors, no footer", async () => {
    open([]);
    await flush();
    expect(screen.getByText("No connectors yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Connectors" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });
});

describe("92-2 Sent log", () => {
  const s = (o: Partial<NoteSend>): NoteSend => ({ connector_label: "Team updates", connector_kind: "slack_webhook", target: "", kind: "message", what: "summary", count: 3, failed: 0, status: "sent", urls: [], at: new Date().toISOString(), ...o });
  it("one line per send: service · name, what + count, links for issues, ⚠ on partial; hidden when empty", () => {
    stub(() => json({}));
    const sends = [
      s({}),
      s({ connector_label: "Work repos", connector_kind: "github", target: "acme/console", kind: "issues", what: "todos", count: 2, urls: ["https://github.example/acme/console/issues/142", "https://github.example/acme/console/issues/143"] }),
      s({ connector_label: "ENG", connector_kind: "linear", kind: "issues", what: "next_steps", count: 2, failed: 1, status: "partial", urls: ["https://linear.example/acme/issue/ENG-88/x"] }),
    ];
    const { rerender } = render(<NoteEditor note={note({ sends })} onNote={() => {}} />);
    const lines = within(screen.getByRole("region", { name: "Sent from this note" })).getAllByRole("listitem");
    expect(lines[0]).toHaveTextContent(/^Slack · Team updatessummary \+ 3 next steps · today \d\d:\d\d$/);
    expect(lines[1]).toHaveTextContent(/^GitHub · acme\/console2 issues · today \d\d:\d\d#142 ↗#143 ↗$/);
    expect(lines[2]).toHaveTextContent(/^Linear · ENG1 of 2 issues · 1 failed · today \d\d:\d\dENG-88 ↗$/);
    expect(lines[2]).toHaveClass("amb");
    rerender(<NoteEditor note={note({ sends: [] })} onNote={() => {}} />);
    expect(screen.queryByRole("region", { name: "Sent from this note" })).toBeNull();
  });
});

describe("92-3 template chips", () => {
  const withTemplates = (t = BUILTIN_TEMPLATES) => setSettings({ note_templates: t } as Settings);
  function Page({ start }: { start: Note }) {
    const [n, setN] = useState(start);
    return <NoteEditor note={n} onNote={setN} />;
  }
  it("shown only on an empty note, never in Trash or while a #84 draft runs; the label follows the #84 strip", () => {
    withTemplates();
    stub(() => json({ source: "local", model: "m", ready: true }));
    const { rerender } = render(<NoteEditor note={note({ body: "" })} onNote={() => {}} />);
    expect(screen.getByRole("group", { name: "Start from a template" })).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^(1:1|Standup|Interview|Meeting)$/ })).toHaveLength(4);
    expect(screen.getByRole("link", { name: "Edit templates" })).toHaveAttribute("href", expect.stringContaining("sec=notes"));
    rerender(<NoteEditor note={note({ body: "", owner_voice: "found" })} onNote={() => {}} />);
    expect(screen.getByRole("group", { name: "Or start from a template" })).toBeInTheDocument();
    rerender(<NoteEditor note={note({ body: "", owner_voice: "found", draft: { status: "running" } as Note["draft"] })} onNote={() => {}} />);
    expect(screen.queryByRole("group", { name: /start from a template/i })).toBeNull();
    rerender(<NoteEditor note={note()} onNote={() => {}} />);
    expect(screen.queryByRole("group", { name: /start from a template/i })).toBeNull();
    rerender(<NoteEditor note={note({ body: "", deleted_at: "2026-11-16T11:00:00Z" })} onNote={() => {}} />);
    expect(screen.queryByRole("group", { name: /start from a template/i })).toBeNull();
  });

  it("EN: one PATCH with the template, then the added strip; Undo patches back to ''", async () => {
    withTemplates();
    const f = stub((_u, i) => json(note({ body: JSON.parse(String(i?.body ?? "{}")).body ?? "", updated_at: new Date().toISOString() })));
    render(<Page start={note({ body: "" })} />);
    fireEvent.click(screen.getByRole("button", { name: "Meeting" }));
    await flush();
    expect(posts(f, "/api/notes/n1")).toEqual([{ body: BUILTIN_TEMPLATES[3].body, base_updated_at: "2026-11-16T10:00:00Z" }]);
    expect(screen.getByText("Meeting template added")).toBeInTheDocument();
    expect(screen.queryByText(/Arabic headings/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await flush();
    expect(posts(f, "/api/notes/n1")[1]).toMatchObject({ body: "" });
    expect(screen.queryByText("Meeting template added")).toBeNull();
  });

  it("AR: an untouched built-in gets its Arabic headings; an edited one keeps the owner's text", async () => {
    const edited = { ...BUILTIN_TEMPLATES[1], body: "## [sample] mine\n" };
    withTemplates([BUILTIN_TEMPLATES[0], edited]);
    const f = stub((_u, i) => json(note({ lang: "ar", body: JSON.parse(String(i?.body ?? "{}")).body ?? "", updated_at: new Date().toISOString() })));
    const { unmount } = render(<Page start={note({ body: "", lang: "ar" })} />);
    fireEvent.click(screen.getByRole("button", { name: "1:1" }));
    await flush();
    expect(posts(f, "/api/notes/n1")[0].body).toBe("## المستجدات\n\n## العوائق\n\n## مهامي\n- [ ] ");
    expect(screen.getByText("1:1 template added").parentElement).toHaveTextContent("1:1 template added · Arabic headings, as the note is in Arabic");
    unmount();
    const g = stub((_u, i) => json(note({ lang: "ar", body: JSON.parse(String(i?.body ?? "{}")).body ?? "" })));
    render(<Page start={note({ body: "", lang: "ar" })} />);
    fireEvent.click(screen.getByRole("button", { name: "Standup" }));
    await flush();
    expect(posts(g, "/api/notes/n1")[0].body).toBe("## [sample] mine\n");
  });
});

describe("92-3 Templates row (Settings → Notes)", () => {
  const base = { notes_auto_create: true, notes_auto_draft: true, note_templates: BUILTIN_TEMPLATES } as Settings;
  it("lists the built-ins; edit + Save PUTs the whole list; limits are field errors; Reset restores the built-in", async () => {
    setSettings(base);
    const f = stub((u, i) => (u === "/api/settings" && i?.method === "PUT" ? json({ ...base, ...JSON.parse(String(i.body)) }) : u.includes("folders") ? json([]) : json({ status: "idle" })));
    render(<NotesCard />);
    expect(screen.getAllByText("Built-in")).toHaveLength(4);
    expect(screen.getByText("Yesterday · Today · Blockers")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Edit Standup" }));
    const name = screen.getByRole("textbox", { name: "Template name" });
    fireEvent.change(name, { target: { value: "x".repeat(61) } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent("A name is 1 to 60 characters.");
    fireEvent.change(name, { target: { value: "Daily" } });
    fireEvent.change(screen.getByRole("textbox", { name: "Daily template (Markdown)" }), { target: { value: "y".repeat(5001) } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Up to 5 000 characters — this one has 5001.");
    fireEvent.click(screen.getByRole("button", { name: "Reset to built-in" }));
    expect(name).toHaveValue("Standup");
    fireEvent.change(name, { target: { value: "Daily" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await flush();
    const [b] = posts(f, "/api/settings");
    expect(b.note_templates).toHaveLength(4);
    expect(b.note_templates[1]).toEqual({ id: "standup", name: "Daily", body: BUILTIN_TEMPLATES[1].body });
  });

  it("+ New template adds an own one (Delete, no Built-in) and refuses a 21st", async () => {
    const own = { id: "t-own", name: "[sample] Retro", body: "## Went well\n" };
    setSettings({ ...base, note_templates: [...BUILTIN_TEMPLATES, own] });
    const f = stub((u, i) => (u === "/api/settings" && i?.method === "PUT" ? json({ ...base, ...JSON.parse(String(i.body)) }) : u.includes("folders") ? json([]) : json({ status: "idle" })));
    render(<NotesCard />);
    fireEvent.click(screen.getByRole("button", { name: "Edit [sample] Retro" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await flush();
    expect(posts(f, "/api/settings")[0].note_templates).toEqual(BUILTIN_TEMPLATES);
    act(() => setSettings({ ...base, note_templates: Array.from({ length: 20 }, (_, i) => ({ id: `t${i}`, name: `T${i}`, body: "" })) }));
    fireEvent.click(screen.getByRole("button", { name: "New template" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Up to 20 templates — delete one first.");
  });
});
