/**
 * P3.8 · S6 (change 39): edit a transcript line in place.
 *
 * The design is `design/whisper-ui/mockups/p38-editing.md` §2 (owner answers: Full text = A, saved bar in
 * the row, no editing during Live). The patch answers `{previous, segment}` — Undo re-saves `previous`.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { JobDetail, Segment } from "../api/types";
import { JobCard } from "../components/JobCard";
import { LineEditor } from "../components/LineEdit";
import { liveBlocksEditing } from "../lib/liveSession";
import * as clip from "../lib/clipboard";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

type Route = (init?: RequestInit) => Response | Promise<Response>;

function stub(routes: Record<string, Route> = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const hit = routes[`${method} ${url}`];
    if (hit) return hit(init);
    return json({});
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const body = (init?: RequestInit) => JSON.parse(String(init?.body));
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && ((i?.method ?? "GET").toUpperCase() === method));

const EN = "the request from nawaf al harbi about the budget";
const AR = "نواف الحربي قال إن الفريق يحتاج موافقة قبل يوم الخميس.";
const ORIGINAL: Segment[] = [
  { idx: 0, start: 4, end: 9, text: EN },
  { idx: 1, start: 10, end: 16, text: AR },
];

const base = {
  id: "j1",
  filename: "meeting.m4a",
  status: "done",
  audio_sec: 120,
  language: "en",
  language_req: "auto",
  language_source: "detected",
  audio_available: false,
  segment_count: 2,
  created_at: new Date().toISOString(),
  finished_at: new Date().toISOString(),
  processing_sec: 5,
  speed_x: 20,
  channels: 1,
  segments: ORIGINAL,
  documents: { status: "none", error: null, files: [] },
  cleanup: null,
} as unknown as JobDetail;

const pencil = (n = 0) => screen.getAllByRole("button", { name: "Edit this line" })[n];

/** A PATCH answer as the backend sends it: the old text plus the stored segment. */
const patchOk = (text: string, previous: string, idx = 0): Route => () =>
  json({ previous, segment: { ...ORIGINAL[idx], text } });

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ providers: [], settings: null }));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  act(() => setStateForTests({ providers: [], settings: null }));
});

describe("change 39: edit a line", () => {
  it("opens the field with the line's text, saves with Enter and shows ✓ Line saved with Undo", async () => {
    const next = "the request from Nawaf Al-Harbi about the budget";
    const f = stub({
      "PATCH /api/jobs/j1/segments/0": patchOk(next, EN),
      "GET /api/jobs/j1": () => json(base),
    });
    render(<JobCard job={base} onNew={() => {}} />);

    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    expect(field).toHaveValue(EN);

    fireEvent.change(field, { target: { value: next } });
    fireEvent.keyDown(field, { key: "Enter" });

    await waitFor(() => expect(calls(f, "PATCH", "/api/jobs/j1/segments/0")).toHaveLength(1));
    expect(body(calls(f, "PATCH", "/api/jobs/j1/segments/0")[0][1])).toEqual({ text: next });
    expect(await screen.findByText("✓ Line saved")).toBeInTheDocument();
    expect(screen.getByText(next)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo the edit at 00:04" })).toBeInTheDocument();
  });

  it("drops its saved-text overlay when the segments reload, so a renumbered line shows the server's text", async () => {
    const next = "the request from Nawaf Al-Harbi about the budget";
    stub({ "PATCH /api/jobs/j1/segments/0": patchOk(next, EN), "GET /api/jobs/j1": () => json(base) });
    const { rerender } = render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    fireEvent.change(screen.getByRole("textbox", { name: "Edit line at 00:04" }), { target: { value: next } });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Edit line at 00:04" }), { key: "Enter" });
    expect(await screen.findByText("✓ Line saved")).toBeInTheDocument();
    expect(screen.getByText(next)).toBeInTheDocument();
    const other = "a different line now at index zero";
    rerender(<JobCard job={{ ...base, segments: [{ idx: 0, start: 4, end: 9, text: other }, ORIGINAL[1]] }} onNew={() => {}} />);
    expect(await screen.findByText(other)).toBeInTheDocument();
    expect(screen.queryByText(next)).not.toBeInTheDocument();
  });

  it("cancels with Esc: the draft is discarded and nothing is sent", async () => {
    const f = stub();
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: "half-typed" } });
    fireEvent.keyDown(field, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    expect(screen.getByText(EN)).toBeInTheDocument();
    expect(calls(f, "PATCH", "/api/jobs/j1/segments/0")).toHaveLength(0);
  });

  it("refuses an empty line without calling the API", async () => {
    const f = stub();
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: "   " } });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.keyDown(field, { key: "Enter" });
    expect(await screen.findByRole("alert")).toHaveTextContent("A line can't be empty.");
    expect(calls(f, "PATCH", "/api/jobs/j1/segments/0")).toHaveLength(0);
  });

  it("keeps the draft and surfaces the backend's reason when a 4xx refuses the line (409 = not finished / Live)", async () => {
    stub({ "PATCH /api/jobs/j1/segments/0": () => json({ error: "cannot edit a line", detail: "the job is not finished" }, 409) });
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: "Nawaf Al-Harbi" } });
    fireEvent.keyDown(field, { key: "Enter" });

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save this line. the job is not finished");
    expect(screen.getByRole("textbox", { name: "Edit line at 00:04" })).toHaveValue("Nawaf Al-Harbi");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("keeps the retry sentence for a transient failure (5xx), where the server's reason would not help", async () => {
    stub({ "PATCH /api/jobs/j1/segments/0": () => json({ error: "internal error", detail: "Traceback (most recent call last)" }, 500) });
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: "Nawaf Al-Harbi" } });
    fireEvent.keyDown(field, { key: "Enter" });

    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save this line. Try again.");
  });

  it("Undo re-saves the previous text and takes the line back", async () => {
    const next = "the request from Nawaf Al-Harbi about the budget";
    let n = 0;
    const intro = "the request from nawaf al harbi about the budget";
    const f = stub({
      // first save returns the ASR text as `previous`; the undo saves it back and returns the edited text
      "PATCH /api/jobs/j1/segments/0": () => (++n === 1 ? json({ previous: intro, segment: { ...ORIGINAL[0], text: next } }) : json({ previous: next, segment: { ...ORIGINAL[0], text: intro } })),
      "GET /api/jobs/j1": () => json(base),
    });
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: next } });
    fireEvent.keyDown(field, { key: "Enter" });
    await screen.findByText("✓ Line saved");

    fireEvent.click(screen.getByRole("button", { name: "Undo the edit at 00:04" }));
    await waitFor(() => expect(calls(f, "PATCH", "/api/jobs/j1/segments/0")).toHaveLength(2));
    expect(body(calls(f, "PATCH", "/api/jobs/j1/segments/0")[1][1])).toEqual({ text: intro });
    await waitFor(() => expect(screen.queryByText("✓ Line saved")).toBeNull());
    expect(screen.getByText(intro)).toBeInTheDocument();
  });

  it("uses dir=rtl and the Arabic font for an Arabic line", () => {
    stub();
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(1));
    expect(screen.getByRole("textbox", { name: "Edit line at 00:10" })).toHaveAttribute("dir", "rtl");
  });

  it("Full text answer A: a sentence pencil switches to Timestamps and opens that line there", async () => {
    stub();
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    // one pencil per sentence, the second one belongs to the Arabic line
    const sentence = screen.getAllByRole("button", { name: "Edit this sentence" });
    expect(sentence).toHaveLength(2);
    fireEvent.click(sentence[1]);

    expect(screen.getByRole("button", { name: "Timestamps" })).toHaveAttribute("aria-pressed", "true");
    expect(await screen.findByRole("textbox", { name: "Edit line at 00:10" })).toHaveValue(AR);
  });

  it("offers no pencils on the Cleaned view and says edits apply to the original", async () => {
    const cleaned = ORIGINAL.map((s) => ({ ...s, changed: false, changed_words: [] }));
    const job = {
      ...base,
      cleanup: {
        status: "done", progress: 1, batches: 1, batches_done: 1, failed_batches: 0, lines_changed: 0,
        words_changed: 0, provider: "lmstudio", model: "m", error: null, sec: 1, created_at: "", mode: "original", lines_edited: 0,
      },
      segments_cleaned: cleaned,
    } as unknown as JobDetail;
    stub();
    render(<JobCard job={job} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Cleaned" }));
    expect(await screen.findByText("Editing applies to the original. Cleaned lines follow it.")).toBeInTheDocument();
    expect(screen.queryAllByRole("button", { name: "Edit this line" })).toHaveLength(0);
  });

  it("is read-only while a Live session records", () => {
    // The card asks the same helper: a recording in progress blocks editing, an ended one does not.
    expect(liveBlocksEditing("starting")).toBe(true);
    expect(liveBlocksEditing("live")).toBe(true);
    expect(liveBlocksEditing("paused")).toBe(true);
    expect(liveBlocksEditing("offline")).toBe(true);
    expect(liveBlocksEditing("off")).toBe(false);
    expect(liveBlocksEditing("ended")).toBe(false);
    expect(liveBlocksEditing("error")).toBe(false);
  });

  it("Copy already has a saved line (no wait for the refreshed detail)", async () => {
    const spy = vi.spyOn(clip, "copyText").mockResolvedValue(true);
    const next = "the request from Nawaf Al-Harbi about the budget";
    stub({
      "PATCH /api/jobs/j1/segments/0": patchOk(next, EN),
      "GET /api/jobs/j1": () => json(base),
    });
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(pencil(0));
    const field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: next } });
    fireEvent.keyDown(field, { key: "Enter" });
    await screen.findByText("✓ Line saved");

    fireEvent.click(screen.getByRole("button", { name: /^Copy/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Copy text" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith(`${next}\n${AR}`));
  });

  it("a Full-text pencil for a line outside the first window opens its editor (300 rows)", async () => {
    // Over WINDOW_THRESHOLD: the Timestamps list only mounts a window. The editor row must be brought in,
    // or the field would open on a line that is not on screen (review finding 1).
    const many: Segment[] = Array.from({ length: 300 }, (_, i) => ({
      idx: i,
      start: i * 2,
      end: i * 2 + 1.9,
      text: `line ${i}`,
    }));
    const job = { ...base, segments: many, segment_count: 300 } as unknown as JobDetail;
    stub({ "GET /api/jobs/j1": () => json(job) });
    render(<JobCard job={job} onNew={() => {}} />);

    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    const sentences = screen.getAllByRole("button", { name: "Edit this sentence" });
    expect(sentences.length).toBe(300);
    fireEvent.click(sentences[270]);

    const field = await screen.findByRole("textbox", { name: "Edit line at 09:00" });
    expect(field).toHaveValue("line 270");
    // no other editor was opened, and the Full-text pencils are gone while this draft is open
    expect(screen.getAllByRole("textbox")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Timestamps" })).toHaveAttribute("aria-pressed", "true");
  });

  it("hides the Full-text pencils while a draft is open (a second sentence cannot replace it)", async () => {
    stub();
    render(<JobCard job={base} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Edit this sentence" })[0]);
    // the editor is in Timestamps; Full text has no pencils left to click
    await screen.findByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.click(screen.getByRole("button", { name: "Full text" }));
    expect(screen.queryAllByRole("button", { name: "Edit this sentence" })).toHaveLength(0);
  });

  it("names each saved row's Undo after its line, so two bars never share a name", async () => {
    const next0 = "the request from Nawaf Al-Harbi about the budget";
    const next1 = "نواف الحربي قال إن الفريق يحتاج موافقة قبل يوم الخميس";
    const f = stub({
      "PATCH /api/jobs/j1/segments/0": patchOk(next0, EN, 0),
      "PATCH /api/jobs/j1/segments/1": patchOk(next1, AR, 1),
      "GET /api/jobs/j1": () => json(base),
    });
    render(<JobCard job={base} onNew={() => {}} />);

    fireEvent.click(pencil(0));
    let field = screen.getByRole("textbox", { name: "Edit line at 00:04" });
    fireEvent.change(field, { target: { value: next0 } });
    fireEvent.keyDown(field, { key: "Enter" });
    await screen.findByRole("button", { name: "Undo the edit at 00:04" });
    // the next line: the pencils come back after the save
    fireEvent.click(screen.getAllByRole("button", { name: "Edit this line" })[1]);
    field = screen.getByRole("textbox", { name: "Edit line at 00:10" });
    fireEvent.change(field, { target: { value: next1 } });
    fireEvent.keyDown(field, { key: "Enter" });

    expect(await screen.findByRole("button", { name: "Undo the edit at 00:10" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo the edit at 00:04" })).toBeInTheDocument();
    expect(calls(f, "PATCH", "/api/jobs/j1/segments/1")).toHaveLength(1);
  });

  it("keeps a draft (disabled) when a Live session starts mid-edit", () => {
    render(
      <LineEditor text={EN} draft={EN} start={4} dir="auto" saving={false} paused error={null} onDraft={() => {}} onSave={() => {}} onCancel={() => {}} />,
    );
    expect(screen.getByRole("textbox", { name: "Edit line at 00:04" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("Editing is paused while Live records — the draft is kept.")).toBeInTheDocument();
  });
});
