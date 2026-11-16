/**
 * P9 F5 — 79-6 A follow-up email dialog + 79-7 Share → export dialog (approved 11 Nov). Every text is [sample].
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Note, NoteEmail, NotePart, NoteSummary as Summary } from "../api/types";
import { EmailDialog, mailLinks, parseTo } from "../components/EmailDialog";
import { NoteBar } from "../components/NoteBar";
import { NoteSummary } from "../components/NoteSummary";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const err = (status: number, code: string) => json({ error: code, code, detail: code }, status);
const part = (id: string, n: number): NotePart => ({
  id, n, filename: `${id}.m4a`, created_at: "2026-11-11T09:36:00", audio_sec: 1080, status: "done", progress: 1, audio_available: true, speakers: null,
});
const summary = { lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 0, parts: 1, audio_sec: 1080 }, progress: null, error: null,
  model: "sample-7b", engine: "local", cloud: false, provider: null, created_at: "2026-11-11T14:06:00", flags: [], purpose: "[sample] p", subjects: [], outcomes: [],
  next_steps: [], discussion: [] } as Summary;
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Thursday standup", folder_id: "meetings", pinned: false, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z", jobs: [part("j1", 1)], total_sec: 1080, summary: "done",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "[sample] notes", marks: [],
  summary_detail: summary, email: null, versions: 0, ...o,
});
const mail = (o: Partial<NoteEmail> = {}): NoteEmail => ({
  status: "done", subject: "[sample] Recap", body: "[sample] Hi all,\nthe recap.", tone: "formal", mailto: null, gmail_url: null,
  model: "sample-7b", engine: "local", cloud: false, provider: null, created_at: "2026-11-11T14:10:00", flags: [], ...o,
});

type Handler = (url: string, method: string, body: unknown) => Response | undefined;
function stub(h: Handler) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = String(input), m = init?.method ?? "GET";
    return h(u, m, init?.body ? JSON.parse(String(init.body)) : null) ?? (u === "/api/notes/folders" ? json([]) : json({}));
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const calls = (f: ReturnType<typeof stub>, url: string, method: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === url && (i?.method ?? "GET") === method).map(([, i]) => (i?.body ? JSON.parse(String(i.body)) : null));
const btn = (name: string | RegExp) => screen.getByRole("button", { name });

let clip: string[];
beforeEach(() => {
  clip = [];
  Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
  Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t: string) => void clip.push(t) }, configurable: true });
});
afterEach(() => (vi.unstubAllGlobals(), vi.useRealTimers(), vi.restoreAllMocks()));

describe("recipients (contract: ≤ 20, ≤ 254 chars, one plain address)", () => {
  it("accepts a list split by commas, semicolons or spaces", () => {
    expect(parseTo("sara@example.com, omar@example.org;lina@mail.example.net")).toEqual({ to: ["sara@example.com", "omar@example.org", "lina@mail.example.net"], error: null });
    expect(parseTo("  ")).toEqual({ to: [], error: null });
  });
  it.each(["a@b.c?bcc=x", "<a@b.c>", "a@b", "a@b.c&cc=x", "a@b.c#x", "a@@b.c", `${"a".repeat(250)}@b.cd`])("refuses %s", (a) => {
    expect(parseTo(a).error).toMatch(/isn't one plain email address/);
  });
  it("a CR/LF can't smuggle a header: the pieces are checked one by one", () => {
    expect(parseTo("a@b.c\r\nbcc: x@y.z").error).toMatch(/“bcc:”/);
  });
  it("refuses more than 20", () => {
    expect(parseTo(Array.from({ length: 21 }, (_, i) => `p${i}@example.com`).join(",")).error).toBe("Up to 20 addresses.");
    expect(parseTo(Array.from({ length: 20 }, (_, i) => `p${i}@example.com`).join(",")).error).toBeNull();
  });
});

describe("mail links (every part percent-encoded, fixed Gmail host, ≤ 1 800)", () => {
  it("encodes to, subject and body", () => {
    const l = mailLinks(["sara+x@example.com"], "Q&A? yes=1", "line 1\nline 2 & more")!;
    expect(l.mailto).toBe("mailto:sara%2Bx%40example.com?subject=Q%26A%3F%20yes%3D1&body=line%201%0Aline%202%20%26%20more");
    expect(l.gmail).toBe("https://mail.google.com/mail/?view=cm&fs=1&to=sara%2Bx%40example.com&su=Q%26A%3F%20yes%3D1&body=line%201%0Aline%202%20%26%20more");
    expect(new URL(l.gmail).host).toBe("mail.google.com");
    expect([...new URL(l.gmail).searchParams.keys()]).toEqual(["view", "fs", "to", "su", "body"]);
  });
  it("is null over 1 800 characters (Copy only)", () => {
    expect(mailLinks([], "s", "x".repeat(1700))).not.toBeNull();
    expect(mailLinks([], "s", "x".repeat(1800))).toBeNull();
  });
});

describe("follow-up email dialog (79-6 A)", () => {
  it("opens from the summary header, writes a formal draft with no To, polls, then fills subject + body; To stays empty", async () => {
    let e: NoteEmail = mail({ status: "running", subject: "", body: "" });
    const f = stub((u, m) => {
      if (u === "/api/notes/n1/summary?lang=auto") return json(summary);
      if (u === "/api/notes/n1/email" && m === "POST") return json(e, 202);
      if (u === "/api/notes/n1") return json(note({ email: e }));
    });
    render(<NoteSummary note={note()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Follow-up email/ }));
    expect(screen.getByRole("dialog", { name: "Follow-up email" })).toBeInTheDocument();
    await screen.findByText("Writing the draft…");
    expect(calls(f, "/api/notes/n1/email", "POST")).toEqual([{ tone: "formal" }]);
    e = mail();
    await waitFor(() => expect(screen.getByLabelText("Email body")).toHaveValue("[sample] Hi all,\nthe recap."), { timeout: 3000 });
    expect(screen.getByLabelText("Subject")).toHaveValue("[sample] Recap");
    expect(screen.getByLabelText("To")).toHaveValue("");
    expect(screen.getByText(/Nothing is sent by this app/)).toBeInTheDocument();
  });

  it("an existing draft is shown without a new run; Copy copies subject + body; Gmail opens the fixed host, the mail app its mailto", async () => {
    const f = stub(() => undefined);
    const clicked: HTMLAnchorElement[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { clicked.push(this); });
    render(<EmailDialog note={note({ email: mail() })} onClose={() => {}} />);
    expect(calls(f, "/api/notes/n1/email", "POST")).toEqual([]);
    fireEvent.click(btn("Copy"));
    await waitFor(() => expect(clip).toEqual(["Subject: [sample] Recap\n\n[sample] Hi all,\nthe recap."]));
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "sara@example.com" } });
    fireEvent.click(btn("Open in Gmail ↗"));
    expect(clicked[0].href).toMatch(/^https:\/\/mail\.google\.com\/mail\/\?view=cm&fs=1&to=sara%40example\.com&su=/);
    expect([clicked[0].target, clicked[0].rel]).toEqual(["_blank", "noopener"]);
    // the mail app: the same encoded mailto, followed in this tab (no reload, no window.open)
    fireEvent.click(btn("Open in mail app"));
    expect(clicked[1].href).toBe("mailto:sara%40example.com?subject=%5Bsample%5D%20Recap&body=%5Bsample%5D%20Hi%20all%2C%0Athe%20recap.");
    expect(clicked[1].target).toBe("");
  });

  it("a bad recipient (a@b.c?bcc=x) is refused on screen: no request, mail links and Rewrite disabled, Copy still works", async () => {
    const f = stub(() => undefined);
    render(<EmailDialog note={note({ email: mail() })} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "a@b.c?bcc=x" } });
    expect(screen.getByRole("alert")).toHaveTextContent("“a@b.c?bcc=x” isn't one plain email address.");
    expect(screen.getByLabelText("To")).toHaveAttribute("aria-invalid", "true");
    for (const n of ["Open in mail app", "Open in Gmail ↗", "Rewrite"]) expect(btn(n)).toBeDisabled();
    expect(btn("Casual")).toBeDisabled();
    expect(btn("Copy")).toBeEnabled();
    expect(calls(f, "/api/notes/n1/email", "POST")).toEqual([]);
  });

  it("Rewrite sends the tone and the typed recipients; Casual rewrites in that tone", async () => {
    const f = stub((u, m) => (u === "/api/notes/n1/email" && m === "POST" ? json(mail({ tone: "casual", body: "[sample] Hey" }), 202) : undefined));
    render(<EmailDialog note={note({ email: mail() })} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "sara@example.com; omar@example.org" } });
    fireEvent.click(btn("Rewrite"));
    await waitFor(() => expect(calls(f, "/api/notes/n1/email", "POST")).toEqual([{ tone: "formal", to: ["sara@example.com", "omar@example.org"] }]));
    fireEvent.click(btn("Casual"));
    await waitFor(() => expect(calls(f, "/api/notes/n1/email", "POST")[1]).toEqual({ tone: "casual", to: ["sara@example.com", "omar@example.org"] }));
    await waitFor(() => expect(screen.getByLabelText("Email body")).toHaveValue("[sample] Hey"));
    expect(btn("Casual")).toHaveAttribute("aria-pressed", "true");
  });

  it("the owner's edits are saved (PATCH) on blur and on close", async () => {
    const f = stub((u, m, b) => (u === "/api/notes/n1/email" && m === "PATCH" ? json(mail(b as Partial<NoteEmail>)) : undefined));
    const onClose = vi.fn();
    render(<EmailDialog note={note({ email: mail() })} onClose={onClose} />);
    const body = screen.getByLabelText("Email body");
    fireEvent.change(body, { target: { value: "[sample] edited" } });
    fireEvent.blur(body);
    await waitFor(() => expect(calls(f, "/api/notes/n1/email", "PATCH")).toEqual([{ subject: "[sample] Recap", body: "[sample] edited" }]));
    fireEvent.change(screen.getByLabelText("Subject"), { target: { value: "[sample] New" } });
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalled();
    await waitFor(() => expect(calls(f, "/api/notes/n1/email", "PATCH")[1]).toEqual({ subject: "[sample] New", body: "[sample] edited" }));
  });

  it("too long for a mail link: mail app and Gmail disabled with the Copy hint", () => {
    stub(() => undefined);
    render(<EmailDialog note={note({ email: mail({ body: "x".repeat(2000) }) })} onClose={() => {}} />);
    expect(screen.getByText(/Too long for a mail link/)).toBeInTheDocument();
    expect(btn("Open in mail app")).toBeDisabled();
    expect(btn("Open in Gmail ↗")).toBeDisabled();
    expect(btn("Copy")).toBeEnabled();
  });

  it.each([
    ["cloud_off", 409, /sending text to the cloud is off/, "Open System → Text model"],
    ["no_text_model", 409, /No text model yet/, "Open System → Text model"],
    ["busy", 429, /Two note AI runs/, "Try again"],
    ["bad_recipient", 422, /isn't a plain email address/, "Try again"],
  ])("refusal %s names what to do", async (code, status, text, action) => {
    stub((u, m) => (u === "/api/notes/n1/email" && m === "POST" ? err(status, code) : undefined));
    render(<EmailDialog note={note()} onClose={() => {}} />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.getByRole(action.startsWith("Open") ? "link" : "button", { name: action })).toBeInTheDocument();
  });

  it("a failed draft offers Try again", async () => {
    stub(() => undefined);
    render(<EmailDialog note={note({ email: mail({ status: "failed", subject: "", body: "" }) })} onClose={() => {}} />);
    expect(screen.getByText("The draft couldn't be written.")).toBeInTheDocument();
    expect(btn("Copy")).toBeDisabled();
  });

  it("a note in Trash has no Follow-up email button", async () => {
    stub((u) => (u === "/api/notes/n1/summary?lang=auto" ? json(summary) : undefined));
    render(<NoteSummary note={note({ deleted_at: "2026-11-12T00:00:00Z" })} />);
    await screen.findByText("[sample] p");
    expect(screen.queryByRole("button", { name: /Follow-up email/ })).toBeNull();
  });
});

describe("Share → export dialog (79-7)", () => {
  let clicked: string[];
  beforeEach(() => {
    clicked = [];
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { clicked.push(this.download); });
  });
  const file = (name: string) => new Response("%PDF", { headers: { "Content-Disposition": `attachment; filename="x"; filename*=UTF-8''${encodeURIComponent(name)}` } });

  it("Share in the note bar opens the dialog; parts + format go in the body; the file downloads with the server's name", async () => {
    const f = stub((u) => (u === "/api/notes/n1/export" ? file("Thursday-standup-2026-11-11.pdf") : undefined));
    render(<NoteBar note={note()} onNote={() => {}} />);
    fireEvent.click(btn("Share"));
    expect(screen.getByRole("dialog", { name: "Share · export this note" })).toBeInTheDocument();
    expect(screen.getByLabelText(/Audio/)).toBeDisabled();
    fireEvent.click(btn("Export PDF"));
    expect((await screen.findByText("Thursday-standup-2026-11-11.pdf")).tagName).toBe("BDI");   // an Arabic title can't pull the date across
    expect(calls(f, "/api/notes/n1/export", "POST")).toEqual([{ format: "pdf", parts: ["notes", "summary", "transcript", "timestamps"] }]);
    expect(clicked).toEqual(["Thursday-standup-2026-11-11.pdf"]);
  });

  it("Markdown, transcript off (timestamps go with it), keep a copy → save_copy + the copy path", async () => {
    const f = stub((u) => (u === "/api/notes/n1/export" ? file("Thursday-standup.md") : undefined));
    render(<NoteBar note={note()} onNote={() => {}} />);
    fireEvent.click(btn("Share"));
    fireEvent.click(btn("Markdown"));
    fireEvent.click(screen.getByLabelText(/^Transcript/));
    expect(screen.getByLabelText("with timestamps")).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/Also keep a copy/));
    fireEvent.click(btn("Export Markdown"));
    await screen.findByText(/copy saved to/);
    expect(calls(f, "/api/notes/n1/export", "POST")).toEqual([{ format: "md", parts: ["notes", "summary"], save_copy: true }]);
  });

  it("nothing picked: Export is disabled (never sends an empty parts → 422 no_part)", () => {
    stub(() => undefined);
    render(<NoteBar note={note({ summary_detail: null, jobs: [], total_sec: null })} onNote={() => {}} />);
    fireEvent.click(btn("Share"));
    expect(screen.getByLabelText(/AI summary/)).toBeDisabled();
    expect(screen.getByLabelText(/^Transcript/)).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/Your notes/));
    expect(btn("Export PDF")).toBeDisabled();
  });

  it("PDF failed: the strip says HTML and Markdown still work; Try again retries", async () => {
    let n = 0;
    const f = stub((u) => (u === "/api/notes/n1/export" ? (++n === 1 ? err(502, "pdf_failed") : file("ملاحظات-2026-11-11.pdf")) : undefined));
    render(<NoteBar note={note()} onNote={() => {}} />);
    fireEvent.click(btn("Share"));
    fireEvent.click(btn("Export PDF"));
    expect(await screen.findByText(/HTML and Markdown still work/)).toBeInTheDocument();
    await act(async () => fireEvent.click(btn("Try again")));
    expect(await screen.findByText("ملاحظات-2026-11-11.pdf")).toBeInTheDocument();
    expect(calls(f, "/api/notes/n1/export", "POST")).toHaveLength(2);
  });

  it("too_long (413) names the 25 MB cap", async () => {
    stub((u) => (u === "/api/notes/n1/export" ? err(413, "too_long") : undefined));
    render(<NoteBar note={note()} onNote={() => {}} />);
    fireEvent.click(btn("Share"));
    fireEvent.click(btn("Export PDF"));
    expect(await screen.findByText(/over 25 MB/)).toBeInTheDocument();
  });

  it("a note in Trash has no Share", () => {
    stub(() => undefined);
    render(<NoteBar note={note({ deleted_at: "2026-11-12T00:00:00Z" })} onNote={() => {}} />);
    expect(screen.queryByRole("button", { name: "Share" })).toBeNull();
  });
});

describe("review fixes", () => {
  it("a subject's CR/LF never reach the links", () => {
    const l = mailLinks([], "a\r\nBcc: x@y.z", "b")!;
    expect(l.mailto).toBe("mailto:?subject=a%20Bcc%3A%20x%40y.z&body=b");
    expect(l.gmail).not.toMatch(/%0[AD]/);
  });

  it("Rewrite saves the owner's edit first; a refused tone change keeps the draft's tone", async () => {
    const f = stub((u, m, b) => {
      if (u === "/api/notes/n1/email" && m === "PATCH") return json(mail(b as Partial<NoteEmail>));
      if (u === "/api/notes/n1/email" && m === "POST") return err(429, "busy");
    });
    render(<EmailDialog note={note({ email: mail() })} onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Email body"), { target: { value: "[sample] mine" } });
    fireEvent.click(btn("Casual"));
    await screen.findByText(/Two note AI runs/);
    const order = f.mock.calls.filter(([u]) => String(u) === "/api/notes/n1/email").map(([, i]) => i?.method);
    expect(order).toEqual(["PATCH", "POST"]);
    expect(btn("Formal")).toHaveAttribute("aria-pressed", "true");
  });

  it("a Cloud text model shows the summary's cloud line while the draft is written", async () => {
    stub((u, m) => {
      if (u === "/api/textmodel") return json({ source: "cloud", model: "x", provider_id: "p", cloud_allowed: true, ready: true, reason: null, sources: [] });
      if (u === "/api/notes/n1/email" && m === "POST") return json(mail({ status: "running", subject: "", body: "" }), 202);
    });
    render(<EmailDialog note={note()} onClose={() => {}} />);
    expect(await screen.findByText(/Cloud text model: the transcript text leaves this machine/)).toBeInTheDocument();
  });

  it("export: a malformed filename* falls back to the ASCII name; a failed summary is not offered", async () => {
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    stub((u) => (u === "/api/notes/n1/export" ? new Response("x", { headers: { "Content-Disposition": `attachment; filename="note-2026-11-11.pdf"; filename*=UTF-8''%E0%A4%A` } }) : undefined));
    render(<NoteBar note={note({ summary_detail: { ...summary, status: "failed" } })} onNote={() => {}} />);
    fireEvent.click(btn("Share"));
    expect(screen.getByLabelText(/AI summary/)).toBeDisabled();
    expect(screen.getByText(/the last run failed/)).toBeInTheDocument();
    expect(screen.queryByText(/Links that others can open/)).toBeNull();
    fireEvent.click(btn("Export PDF"));
    expect(await screen.findByText("note-2026-11-11.pdf")).toBeInTheDocument();
  });
});
