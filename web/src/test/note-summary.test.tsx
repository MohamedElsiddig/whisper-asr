/**
 * P9 F3 — the AI Summary panel (79-4 approved 11 Nov; #82-4 part refs + out-of-date reasons; Q1 both languages kept;
 * Q5 Write summary on a recording without a note makes the note first). Every text is [sample].
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, JobDetail, Note, NotePart, NoteSummary as Summary, Settings } from "../api/types";
import { NoteSummary } from "../components/NoteSummary";
import { RecorderProvider } from "../lib/RecorderContext";
import { hrefFor } from "../lib/router";
import { JobPage } from "../pages/Job";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const part = (id: string, n: number, o: Partial<NotePart> = {}): NotePart => ({
  id, n, filename: `${id}.m4a`, created_at: "2026-11-11T09:36:00", audio_sec: 600, status: "done", progress: 1, audio_available: true, speakers: null, ...o,
});
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Thursday standup", folder_id: "meetings", pinned: false, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z", jobs: [part("j1", 1)], total_sec: 600, summary: "done",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "[sample]", marks: [],
  summary_detail: null, email: null, versions: 0, ...o,
});
const done = (o: Partial<Summary> = {}): Summary => ({
  lang: "auto", status: "done", stale: false, stale_reasons: [], inputs: { notes: true, marks: 2, parts: 1, audio_sec: 1080 },
  progress: null, error: null, model: "sample-7b-instruct", engine: "local", cloud: false, provider: null, created_at: "2026-11-11T14:06:00", flags: [],
  purpose: "[sample] Agree the rollout order.", subjects: ["[sample] Deployment timeline", "[sample] Audio retention"],
  outcomes: ["[sample] The API stays compatible"], discussion: [{ text: "[sample] The worker is stable", t: 27, job_id: "j1" }],
  next_steps: [{ text: "[sample] Share the timeline", owner: "Sara", t: 3, job_id: "j1" }, { text: "[sample] Send the numbers", owner: null, t: null, job_id: null }],
  ...o,
});
const NO_SUMMARY = () => json({ error: "no summary", code: "no_summary", detail: "no summary" }, 404);
const TM = { source: "lmstudio", model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, ready: true, reason: null, sources: [] };

type Handler = (url: string, method: string, body: unknown) => Response | undefined;
function stub(h: Handler) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = String(input), m = init?.method ?? "GET";
    return h(u, m, init?.body ? JSON.parse(String(init.body)) : null) ?? (u === "/api/textmodel" ? json(TM) : json({}));
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const calls = (f: ReturnType<typeof stub>, url: string, method: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === url && (i?.method ?? "GET") === method).map(([, i]) => (i?.body ? JSON.parse(String(i.body)) : null));
const err = (status: number, code: string) => json({ error: code, code, detail: code }, status);

let clip: string[];
beforeEach(() => {
  clip = [];
  Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
  Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t: string) => void clip.push(t) }, configurable: true });
});
afterEach(() => vi.unstubAllGlobals());

describe("not written · writing · cancel", () => {
  it("No summary yet names the model; Write summary POSTs lang auto, shows part 2 of 4, Cancel DELETEs that language", async () => {
    let s: Summary | null = null;
    const f = stub((u, m) => {
      if (u === "/api/notes/n1/summary?lang=auto" && m === "GET") return s ? json(s) : NO_SUMMARY();
      if (u === "/api/notes/n1/summary" && m === "POST") return json((s = done({ status: "running", progress: { step: "Reading", done: 1, total: 4 } })), 202);
      if (u === "/api/notes/n1/summary?lang=auto" && m === "DELETE") return (s = null), new Response(null, { status: 204 });
    });
    render(<NoteSummary note={note()} />);
    expect(await screen.findByRole("heading", { name: "No summary yet" })).toBeInTheDocument();
    expect(await screen.findByText("sample-7b-instruct · local")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Write summary/ }));
    expect(await screen.findByText("Writing summary · part 2 of 4")).toBeInTheDocument();
    expect(calls(f, "/api/notes/n1/summary", "POST")).toEqual([{ lang: "auto" }]);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1");
    expect(screen.getByText("You can leave this page.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("heading", { name: "No summary yet" })).toBeInTheDocument();
    expect(calls(f, "/api/notes/n1/summary?lang=auto", "DELETE")).toHaveLength(1);
  });

  it("polls every second while running, then shows the summary", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let n = 0;
    stub((u, m) => (u === "/api/notes/n1/summary?lang=auto" && m === "GET" ? json(++n < 2 ? done({ status: "running", progress: { step: "Merging", done: 1, total: 2 } }) : done()) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByText("Writing summary · part 2 of 2")).toBeInTheDocument();
    await act(async () => void vi.advanceTimersByTime(1100));
    expect(await screen.findByText("[sample] Agree the rollout order.")).toBeInTheDocument();
    vi.useRealTimers();
  });
});

describe("done", () => {
  it("meta, five sections in order, owner chip, time links that open the player, Copy per section and Copy ▾, the footer", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done()) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByText("sample-7b-instruct · local · 11 Nov 14:06 · from your notes, 2 marks and the 18 min transcript")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 4 }).map((h) => h.firstChild?.textContent)).toEqual(["Purpose", "Key subjects", "Major outcomes / decisions", "Immediate next steps", "Discussion"]);
    const steps = screen.getByRole("region", { name: "Immediate next steps" });
    expect(within(steps).getByText("Sara")).toHaveClass("nt-chip", "who");
    // one part: plain MM:SS, the link opens the recording at that second; no t → no link
    expect(within(steps).getByRole("link", { name: "Play from 00:03" })).toHaveAttribute("href", hrefFor.job("j1", 3));
    expect(within(steps).getAllByRole("link")).toHaveLength(1);
    fireEvent.click(within(steps).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(clip).toEqual(["- [ ] Sara: [sample] Share the timeline [00:03]\n- [ ] [sample] Send the numbers"]));
    fireEvent.click(screen.getByRole("button", { name: /^Copy$/, expanded: false }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Copy as Markdown" }));
    await waitFor(() => expect(clip[1]).toMatch(/^## Purpose\n\n\[sample\] Agree the rollout order\.\n\n## Key subjects\n\n- /));
    expect(screen.getByText("AI summary — check it against the transcript.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Regenerate/ })).toBeEnabled();
  });

  it("flags show as chips in the footer", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ flags: ["numbers_unchecked", "owner_dropped"] })) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByText("numbers not checked")).toHaveClass("nt-chip", "amb");
    expect(screen.getByText("an owner removed — not named in the recording")).toBeInTheDocument();
  });

  it("a note with parts: P1 00:09 / P2 00:15 links, a removed part is a grey chip, the meta counts parts", async () => {
    const s = done({
      inputs: { notes: true, marks: 3, parts: 2, audio_sec: 1440 },
      outcomes: [], next_steps: [{ text: "[sample] Confirm the units", owner: "You", t: 40, job_id: "gone" }],
      discussion: [{ text: "[sample] a", t: 9, job_id: "j1" }, { text: "[sample] b", t: 15, job_id: "j2" }],
    });
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(s) : undefined));
    render(<NoteSummary note={note({ jobs: [part("j1", 1), part("j2", 2)] })} />);
    expect(await screen.findByRole("link", { name: "Play part 1 from 00:09" })).toHaveAttribute("href", hrefFor.job("j1", 9));
    expect(screen.getByRole("link", { name: "Play part 2 from 00:15" })).toHaveAttribute("href", hrefFor.job("j2", 15));
    expect(within(screen.getByRole("region", { name: "Immediate next steps" })).getByText("part removed")).not.toHaveAttribute("href");
    expect(screen.getByText(/from your notes, 3 marks and 2 parts \(24 min\)/)).toBeInTheDocument();
  });

  it("cloud: the meta chip names the provider", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ cloud: true, engine: "cloud", provider: "OpenAI", model: "gpt-5-mini" })) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByText("cloud · OpenAI")).toBeInTheDocument();
    expect(screen.getByText(/^gpt-5-mini · 11 Nov 14:06/)).toBeInTheDocument();
  });
});

describe("out of date · failed", () => {
  it("out of date says why (part added) and Regenerate is the owner's choice", async () => {
    const f = stub((u, m) => {
      if (u.startsWith("/api/notes/n1/summary?") && m === "GET") return json(done({ stale: true, stale_reasons: ["part_added"] }));
      if (u === "/api/notes/n1/summary" && m === "POST") return json(done({ status: "running" }), 202);
    });
    render(<NoteSummary note={note({ jobs: [part("j1", 1), part("j2", 2)] })} />);
    const strip = await screen.findByRole("status");
    expect(strip).toHaveTextContent("Out of date — Part 2 was added at 09:36 — this summary covers part 1 only.");
    expect(calls(f, "/api/notes/n1/summary", "POST")).toHaveLength(0); // never by itself
    fireEvent.click(within(strip).getByRole("button", { name: /Regenerate/ }));
    await waitFor(() => expect(calls(f, "/api/notes/n1/summary", "POST")).toEqual([{ lang: "auto" }]));
  });

  it("out of date because the notes changed", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ stale: true, stale_reasons: ["notes", "part_removed"] })) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Out of date — your notes changed since this summary (14:06); a part was removed from this note — the summary still mentions it.",
    );
  });

  it("a failed run keeps the previous summary under a red strip with Try again", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ status: "failed", error: { code: "bad_structure", detail: "The model did not answer in the expected structure." } })) : undefined));
    render(<NoteSummary note={note()} />);
    const strip = await screen.findByRole("alert");
    expect(strip).toHaveTextContent("The model did not answer in the expected structure. The previous summary below is kept.");
    expect(within(strip).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByText("[sample] Agree the rollout order.")).toBeInTheDocument();
  });

  it("a model failure reads the server's sentence once (no doubled prefix or period)", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ status: "failed", error: { code: "model_error", detail: "The text model failed or could not be reached." } })) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/^The text model failed or could not be reached\. The previous summary below is kept\.Try again$/);
  });
});

describe("refusals", () => {
  it("no text model before the first run (the server says it can't run): the empty state links System → Text model", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? NO_SUMMARY() : u === "/api/textmodel" ? json({ ...TM, model: "", ready: false, reason: "No model chosen" }) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByRole("heading", { name: "No text model" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open System → Text model" })).toHaveAttribute("href", hrefFor.systemSection("text-model"));
  });

  it("409 no_text_model on Write shows the same state", async () => {
    stub((u, m) => (u.startsWith("/api/notes/n1/summary") ? (m === "POST" ? err(409, "no_text_model") : NO_SUMMARY()) : undefined));
    render(<NoteSummary note={note()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Write summary/ }));
    expect(await screen.findByRole("heading", { name: "No text model" })).toBeInTheDocument();
  });

  it("Regenerate refused with no_text_model keeps the summary and shows the strip with the Text model link", async () => {
    stub((u, m) => (u.startsWith("/api/notes/n1/summary") ? (m === "POST" ? err(409, "no_text_model") : json(done())) : undefined));
    render(<NoteSummary note={note()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Regenerate/ }));
    const a = await screen.findByRole("alert");
    expect(a).toHaveTextContent("No text model yet");
    expect(within(a).getByRole("link", { name: "Open System → Text model" })).toHaveAttribute("href", hrefFor.systemSection("text-model"));
    expect(screen.getByText("[sample] Agree the rollout order.")).toBeInTheDocument();
  });

  it("Cancel answered 409 (it already finished) just shows what is there, no error", async () => {
    let s: Summary = done({ status: "running" });
    stub((u, m) => {
      if (u === "/api/notes/n1/summary?lang=auto" && m === "DELETE") return (s = done()), err(409, "not_running");
      if (u.startsWith("/api/notes/n1/summary")) return json(s);
    });
    render(<NoteSummary note={note()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("[sample] Agree the rollout order.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a refusal is hidden after switching language", async () => {
    stub((u, m) => (u.startsWith("/api/notes/n1/summary") ? (m === "POST" ? err(429, "busy") : NO_SUMMARY()) : undefined));
    render(<NoteSummary note={note({ lang: "ar" })} />);
    fireEvent.click(await screen.findByRole("button", { name: /Write summary/ }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(await screen.findByRole("button", { name: "Write summary in English" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("409 cloud_off links the Text model; 429 busy offers Try again", async () => {
    let code = "cloud_off";
    stub((u, m) => (u.startsWith("/api/notes/n1/summary") ? (m === "POST" ? err(code === "busy" ? 429 : 409, code) : NO_SUMMARY()) : undefined));
    render(<NoteSummary note={note()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Write summary/ }));
    const a = await screen.findByRole("alert");
    expect(a).toHaveTextContent("sending text to the cloud is off");
    expect(within(a).getByRole("link", { name: "Open System → Text model" })).toBeInTheDocument();
    code = "busy";
    fireEvent.click(screen.getByRole("button", { name: /Write summary/ }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Two note AI runs are already going — try again in a moment."));
    expect(within(screen.getByRole("alert")).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("a Cloud text model (model field empty, ready) keeps Write enabled and says the transcript leaves this machine", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? NO_SUMMARY() : u === "/api/textmodel" ? json({ ...TM, source: "cloud", model: "", cloud_allowed: true }) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByText(/Cloud text model: the transcript text leaves this machine\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Write summary/ })).toBeEnabled();
  });

  it("a Cloud text model with cloud not allowed says so before the first run", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? NO_SUMMARY() : u === "/api/textmodel" ? json({ ...TM, source: "cloud", model: "gpt-5-mini", cloud_allowed: false }) : undefined));
    render(<NoteSummary note={note()} />);
    expect(await screen.findByText(/sending text to the cloud is off — turn it on in System → Text model\./)).toBeInTheDocument();
  });

  it("a note in Trash is read-only: no Write, Regenerate or Cancel", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ stale: true, stale_reasons: ["notes"] })) : undefined));
    render(<NoteSummary note={note({ deleted_at: "2026-11-12T10:00:00Z" })} />);
    expect(await screen.findByText("[sample] Agree the rollout order.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Regenerate/ })).toBeNull();
  });
});

describe("Arabic + the language switch (Q1)", () => {
  it("RTL with Arabic headings; English is its own row (404 → write it), and back to Arabic without a new run", async () => {
    const f = stub((u, m) => {
      if (u === "/api/notes/n1/summary?lang=auto") return json(done({ purpose: "[sample] اجتماع أسبوعي" }));
      if (u === "/api/notes/n1/summary?lang=en" && m === "GET") return NO_SUMMARY();
    });
    const { container } = render(<NoteSummary note={note({ lang: "ar" })} />);
    expect(await screen.findByText("[sample] اجتماع أسبوعي")).toBeInTheDocument();
    expect(container.querySelector(".nsum")).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("heading", { name: /ملخّص بالذكاء الاصطناعي/ })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "الغرض" })).toBeInTheDocument();
    const sw = screen.getByRole("group", { name: "Summary language" });
    expect(within(sw).getByRole("button", { name: "العربية" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(sw).getByRole("button", { name: "English" }));
    expect(await screen.findByRole("button", { name: "Write summary in English" })).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("group", { name: "Summary language" })).getByRole("button", { name: "العربية" }));
    expect(await screen.findByText("[sample] اجتماع أسبوعي")).toBeInTheDocument();
    expect(calls(f, "/api/notes/n1/summary", "POST")).toHaveLength(0);
  });

  it("Copy ▾ → Download PDF exports the summary in the language shown; a failure shows inline with Try again", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done()) : undefined));
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const exp = vi.spyOn(api, "exportNote")
      .mockRejectedValueOnce(new ApiError(422, "pdf", null, { code: "pdf_failed" }))
      .mockResolvedValue({ blob: new Blob(["%PDF"]), filename: "Standup-summary.pdf" });
    render(<NoteSummary note={note({ lang: "ar" })} />);
    fireEvent.click(within(await screen.findByRole("group", { name: "Summary language" })).getByRole("button", { name: "English" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Copy$/, expanded: false }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Download PDF" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't make the PDF");
    expect(exp).toHaveBeenCalledWith("n1", { format: "pdf", parts: ["summary"], summary_lang: "en" });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("alert")).toBeNull();
    exp.mockRestore();
    click.mockRestore();
  });

  it("Download PDF is disabled while the summary is not ready (failed run, previous one kept)", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done({ status: "failed", error: { code: "bad_summary", detail: "" } })) : undefined));
    render(<NoteSummary note={note()} />);
    fireEvent.click(await screen.findByRole("button", { name: /^Copy$/, expanded: false }));
    expect(await screen.findByRole("menuitem", { name: "Download PDF" })).toBeDisabled();
  });

  it("an English note has no switch", async () => {
    stub((u) => (u.startsWith("/api/notes/n1/summary") ? json(done()) : undefined));
    render(<NoteSummary note={note()} />);
    await screen.findByText("[sample] Agree the rollout order.");
    expect(screen.queryByRole("group", { name: "Summary language" })).toBeNull();
  });
});

describe("Q5: a recording without a note", () => {
  it("Write summary first makes the note (POST /api/notes {job_id}), then writes its summary", async () => {
    const j = {
      id: "j1", filename: "standup.m4a", source: "record", status: "done", audio_sec: 600, language: "en", language_req: "auto", language_source: "detected",
      audio_available: false, segment_count: 1, created_at: "2026-11-11T09:00:00Z", finished_at: "2026-11-11T09:20:00Z", processing_sec: 60, speed_x: 18, channels: 1,
      model: "large-v3", progress: 1, segments: [{ idx: 0, start: 0, end: 3, text: "[sample]" }], documents: { status: "none", error: null, files: [] }, note: null,
    } as unknown as JobDetail;
    act(() => setStateForTests({ details: { j1: j }, jobs: [], jobsLoaded: true, health: { worker: { online: true }, app: {}, queue: {}, limits: {} } as unknown as Health, settings: {} as Settings, stats: null }));
    const f = stub((u, m) => {
      if (u === "/api/notes" && m === "POST") return json(note({ id: "n9" }), 201);
      if (u === "/api/jobs/j1") return json({ ...j, note: { id: "n9", title: "standup", part: 1, parts: 1, in_trash: false } });
      if (u === "/api/notes/n9") return json(note({ id: "n9" }));
      if (u === "/api/notes/n9/summary" && m === "POST") return json(done({ status: "running" }), 202);
      if (u.startsWith("/api/notes/n9/summary")) return json(done({ status: "running" }));
      if (u.startsWith("/api/notes/folders")) return json([]);
      if (u.includes("/cleanup")) return json({ runs: [], runs_total: 0 });
    });
    render(<RecorderProvider><JobPage jobId="j1" tab="summary" at={null} /></RecorderProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Write summary/ }));
    await waitFor(() => expect(calls(f, "/api/notes/n9/summary", "POST")).toEqual([{ lang: "auto" }]));
    expect(calls(f, "/api/notes", "POST")).toEqual([{ job_id: "j1" }]);
    expect(await screen.findByText(/Writing summary/)).toBeInTheDocument();
  });

  it("create → write refused (409 cloud_off): the note exists, the panel keeps the message", async () => {
    const j = {
      id: "j1", filename: "standup.m4a", source: "record", status: "done", audio_sec: 600, language: "en", language_req: "auto", language_source: "detected",
      audio_available: false, segment_count: 1, created_at: "2026-11-11T09:00:00Z", finished_at: "2026-11-11T09:20:00Z", processing_sec: 60, speed_x: 18, channels: 1,
      model: "large-v3", progress: 1, segments: [{ idx: 0, start: 0, end: 3, text: "[sample]" }], documents: { status: "none", error: null, files: [] }, note: null,
    } as unknown as JobDetail;
    act(() => setStateForTests({ details: { j1: j }, jobs: [], jobsLoaded: true, health: { worker: { online: true }, app: {}, queue: {}, limits: {} } as unknown as Health, settings: {} as Settings, stats: null }));
    stub((u, m) => {
      if (u === "/api/notes" && m === "POST") return json(note({ id: "n9" }), 201);
      if (u === "/api/jobs/j1") return json({ ...j, note: { id: "n9", title: "standup", part: 1, parts: 1, in_trash: false } });
      if (u === "/api/notes/n9") return json(note({ id: "n9" }));
      if (u === "/api/notes/n9/summary" && m === "POST") return err(409, "cloud_off");
      if (u.startsWith("/api/notes/n9/summary")) return NO_SUMMARY();
      if (u.startsWith("/api/notes/folders")) return json([]);
      if (u.includes("/cleanup")) return json({ runs: [], runs_total: 0 });
    });
    render(<RecorderProvider><JobPage jobId="j1" tab="summary" at={null} /></RecorderProvider>);
    fireEvent.click(await screen.findByRole("button", { name: /Write summary/ }));
    // the note bar arrives (the note was made) and the refusal is still on screen
    expect(await screen.findByRole("link", { name: "Back to Notes" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("sending text to the cloud is off"));
  });
});
