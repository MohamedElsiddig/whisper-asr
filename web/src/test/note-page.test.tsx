/**
 * P9 F2 — the note page (79-2 A approved 11 Nov; Q2 `#/note/{id}` approved 13 Nov): the note bar and the tabs on a
 * recording, "Not in Notes yet · Add to notes" (79-10), an older server without `Job.note`, the no-recording page,
 * "Recording deleted", a note in Trash, rename / pin / move, and the History link. Every title and text is [sample].
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { Health, Job, JobDetail, Note, Settings } from "../api/types";
import { RecorderProvider } from "../lib/RecorderContext";
import { hrefFor, parseHash, useRoute } from "../lib/router";
import { HistoryPage } from "../pages/History";
import { JobPage } from "../pages/Job";
import { TopBar } from "../components/Shell";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
import { NotePage } from "../pages/Notes";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const HEALTH = { worker: { online: true, device: "cuda", runtime: "faster-whisper", model: "large-v3", loaded_model: "large-v3", model_loaded: true }, app: { uptime_sec: 1 }, queue: { waiting: 0 }, limits: { max_upload_mb: 5000 } } as unknown as Health;
const SETTINGS = { final_model: "large-v3" } as unknown as Settings;
const FOLDERS = [
  { id: "personal", name: "Personal", system: "personal", position: 0, count: 1 },
  { id: "meetings", name: "Meetings", system: "meetings", position: 1, count: 1 },
  { id: "videos", name: "Videos", system: "videos", position: 2, count: 0 },
];
const job = (o: Partial<JobDetail> = {}): JobDetail => ({
  id: "j1", filename: "standup-thursday.m4a", source: "record", status: "done", audio_sec: 1084, language: "en", language_req: "auto", language_source: "detected",
  audio_available: false, segment_count: 1, created_at: "2026-11-11T09:00:00Z", finished_at: "2026-11-11T09:20:00Z", processing_sec: 60, speed_x: 18, channels: 1,
  model: "large-v3", progress: 1, segments: [{ idx: 0, start: 0, end: 3, text: "[sample] Let's start." }], documents: { status: "none", error: null, files: [] },
  note: { id: "n1", title: "Thursday standup", part: 1, parts: 1, in_trash: false }, ...o,
}) as JobDetail;
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Thursday standup", folder_id: "meetings", pinned: true, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-11T09:00:00Z", updated_at: "2026-11-11T10:00:00Z", jobs: [], total_sec: null, summary: "none",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "[sample] Sara owns the timeline.", marks: [],
  summary_detail: null, email: null, versions: 0, ...o,
});

let theNote: Note;
type Handler = (url: string, init?: RequestInit) => Response | undefined;
function stub(h: Handler = () => undefined) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = String(input), m = init?.method ?? "GET";
    const hit = h(u, init);
    if (hit) return hit;
    if (u === "/api/notes/folders") return json(FOLDERS);
    if (u === "/api/notes/n1" && m === "GET") return json(theNote);
    if (u === "/api/notes/n1" && m === "PATCH") return json((theNote = { ...theNote, ...JSON.parse(String(init!.body)), updated_at: "2026-11-11T10:30:00Z" }));
    if (u.includes("/cleanup")) return json({ runs: [], runs_total: 0 });
    if (u.includes("/summary")) return json({ error: "no summary", code: "no_summary", detail: "no summary" }, 404);
    return json({});
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const sent = (f: ReturnType<typeof stub>, url: string, method: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === url && (i?.method ?? "GET") === method).map(([, i]) => JSON.parse(String(i!.body)));

function Hub() {
  const r = useRoute();
  return r.page === "note" ? <NotePage id={r.noteId!} tab={r.jobTab} /> : <JobPage jobId="j1" tab={r.jobTab ?? "transcript"} at={r.t} fromNotes={r.fromNotes} />;
}
const mount = (hash: string, j: JobDetail = job()) => {
  act(() => setStateForTests({ details: { j1: j }, jobs: [], jobsLoaded: true, health: HEALTH, settings: SETTINGS, stats: null }));
  window.history.replaceState(null, "", hash);
  return render(<RecorderProvider><Hub /></RecorderProvider>);
};
const tabNames = () => within(screen.getByRole("tablist")).getAllByRole("tab").map((t) => t.textContent);

beforeEach(() => {
  localStorage.clear();
  theNote = note();
});
afterEach(() => vi.unstubAllGlobals());

describe("a recording with a note (79-2 A)", () => {
  it("the note bar sits on the job card; tabs Transcript · Your notes · AI Summary · Compare · Clean up; ?tab=notes opens the editor", async () => {
    stub();
    mount("#/job/j1?tab=notes");
    expect(await screen.findByRole("heading", { name: "Thursday standup" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to Notes" })).toHaveAttribute("href", "#/notes?folder=meetings&sel=n1");
    expect(screen.getByRole("combobox", { name: "Folder" })).toHaveValue("meetings");
    expect(screen.getByRole("button", { name: "Pin note" })).toHaveAttribute("aria-pressed", "true");
    expect(document.querySelector(".jh .fn")).toHaveTextContent("standup-thursday.m4a"); // the job header stays
    expect(tabNames()).toEqual(["Transcript", "Your notes", "AI Summary", "Compare models", "Clean up"]);
    expect(within(screen.getByRole("tablist")).getByRole("tab", { name: "Your notes" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("textbox", { name: "Your notes" })).toHaveTextContent("Sara owns the timeline.");
    // Notes links a recording's note on this tab (and says it came from Notes); History links ?tab=notes without it
    expect(hrefFor.note({ id: "n1", jobs: [{ id: "j1" }] })).toBe("#/job/j1?tab=notes&from=notes");
    expect(parseHash("#/job/j1?tab=notes&from=notes")).toMatchObject({ jobTab: "notes", fromNotes: true });
    expect(parseHash("#/job/j1?tab=notes").fromNotes).toBeUndefined();
  });

  it("from Notes: lights Notes, crumb Notes / <folder> / <title>, tab clicks keep it, and the last tab is where the next note opens", async () => {
    stub();
    act(() => setStateForTests({ details: { j1: job() }, jobs: [], jobsLoaded: true, health: HEALTH, settings: SETTINGS, stats: null }));
    window.history.replaceState(null, "", "#/job/j1?tab=notes&from=notes");
    render(<RecorderProvider><TopBar page="note" theme="light" onToggleTheme={() => {}} /><Hub /></RecorderProvider>);
    await waitFor(() => expect(document.querySelector(".top .crumb")).toHaveTextContent("/ Meetings / Thursday standup"));
    expect(document.querySelector(".top h1")).toHaveTextContent("Notes");
    fireEvent.click(within(screen.getByRole("tablist")).getByRole("tab", { name: "AI Summary" }));
    await waitFor(() => expect(location.hash).toBe("#/job/j1?tab=summary&from=notes"));
    expect(hrefFor.note({ id: "n1", jobs: [{ id: "j1" }] })).toBe("#/job/j1?tab=summary&from=notes");
    expect(hrefFor.note({ id: "n2", jobs: [] })).toBe("#/note/n2?tab=summary");
  });

  it("from History (no from=notes): a tab click is not remembered for Notes", async () => {
    stub();
    mount("#/job/j1?tab=notes");
    fireEvent.click(await screen.findByRole("tab", { name: "AI Summary" }));
    await waitFor(() => expect(location.hash).toBe("#/job/j1?tab=summary"));
    expect(hrefFor.note({ id: "n1", jobs: [{ id: "j1" }] })).toBe("#/job/j1?tab=notes&from=notes");
  });

  it("phone: the pin hides (it stays in the ⋯ menu); the title takes its own line", () => {
    const phone = css.slice(css.indexOf("/* P9 F2"), css.indexOf("/* ===================== TOUCH TARGETS"));
    expect(phone).toMatch(/@media \(max-width: 700px\) \{[^]*\.nb-pin \{ display: none; \}/);
    expect(phone).toMatch(/\.nb-t, \.nb-ti \{ flex: 1 1 100%; order: 3/);
  });

  it("the English editor hint is an LTR isolate, so an Arabic note doesn't move its period to the left", () => {
    expect(css).toMatch(/\.ne-body\[data-empty\]::before \{[^}]*direction: ltr; unicode-bidi: isolate;/);
  });

  it("rename (Enter), pin and move each PATCH the note; the bar shows the answer", async () => {
    const f = stub();
    mount("#/job/j1?tab=notes");
    fireEvent.click(await screen.findByRole("button", { name: "Thursday standup" }));
    const input = screen.getByRole("textbox", { name: "Note title" });
    fireEvent.change(input, { target: { value: "Standup — 13 Nov" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByRole("heading", { name: "Standup — 13 Nov" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pin note" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Pin note" })).toHaveAttribute("aria-pressed", "false"));
    await waitFor(() => expect(within(screen.getByRole("combobox", { name: "Folder" })).getAllByRole("option")).toHaveLength(3));
    fireEvent.change(screen.getByRole("combobox", { name: "Folder" }), { target: { value: "personal" } });
    await waitFor(() => expect(screen.getByRole("link", { name: "Back to Notes" })).toHaveAttribute("href", "#/notes?folder=personal&sel=n1"));
    expect(sent(f, "/api/notes/n1", "PATCH")).toEqual([{ title: "Standup — 13 Nov" }, { pinned: false }, { folder_id: "personal" }]);
  });

  it("a note in Trash: the read-only strip with Restore; the editor can't be typed in", async () => {
    theNote = note({ deleted_at: new Date(Date.now() - 2 * 86_400_000).toISOString() });
    const f = stub((u, i) => (u === "/api/notes/n1/restore" && i?.method === "POST" ? json((theNote = note())) : undefined));
    mount("#/job/j1?tab=notes", job({ note: { id: "n1", title: "Thursday standup", part: 1, parts: 1, in_trash: true } }));
    const strip = await screen.findByText(/In Trash — read-only\./);
    expect(strip.parentElement).toHaveTextContent("Deleted for good in 28 days.");
    expect(screen.getByRole("textbox", { name: "Your notes" })).toHaveAttribute("contenteditable", "false");
    expect(screen.getByRole("combobox", { name: "Folder" })).toBeDisabled();
    fireEvent.click(within(strip.closest(".spstrip") as HTMLElement).getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Your notes" })).toHaveAttribute("contenteditable", "true"));
    expect(f.mock.calls.some(([u]) => String(u) === "/api/notes/n1/restore")).toBe(true);
  });
});

describe("a recording without a note (79-10)", () => {
  it("Your notes says Not in Notes yet; Add to notes [Meetings ▾] makes the note in the picked folder", async () => {
    let added = false;
    const f = stub((u, i) => {
      if (u === "/api/notes" && i?.method === "POST") return (added = true), json(note(), 201);
      if (u === "/api/jobs/j1") return json(job(added ? {} : { note: null }));
      return undefined;
    });
    mount("#/job/j1?tab=notes", job({ note: null }));
    expect(screen.getByRole("heading", { name: "Not in Notes yet" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pin note" })).toBeNull();
    const pick = await screen.findByRole("combobox", { name: "Add to folder" });
    expect(pick).toHaveValue("meetings");
    fireEvent.change(pick, { target: { value: "videos" } });
    fireEvent.click(screen.getByRole("button", { name: "+ Add to notes" }));
    await waitFor(() => expect(sent(f, "/api/notes", "POST")).toEqual([{ job_id: "j1", folder_id: "videos" }]));
    expect(await screen.findByRole("textbox", { name: "Your notes" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Thursday standup" })).toBeInTheDocument();
  });

  it("an older server (no Job.note) has no Your notes tab and no bar", () => {
    stub();
    const j = job();
    delete (j as Partial<JobDetail>).note;
    mount("#/job/j1", j);
    expect(tabNames()).toEqual(["Transcript", "AI Summary", "Compare models", "Clean up"]);
    expect(screen.queryByRole("link", { name: "Back to Notes" })).toBeNull();
  });
});

describe("#/note/{id} — a note without a recording (Q2)", () => {
  it("no job header; tabs Your notes · AI Summary; the KPI cards stay", async () => {
    stub();
    const { container } = mount("#/note/n1");
    expect(await screen.findByRole("heading", { name: "Thursday standup" })).toBeInTheDocument();
    expect(container.querySelector(".kpis")).not.toBeNull();
    expect(container.querySelector(".jh")).toBeNull();
    expect(tabNames()).toEqual(["Your notes", "AI Summary"]);
    expect(screen.getByRole("textbox", { name: "Your notes" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "AI Summary" }));
    await waitFor(() => expect(location.hash).toBe("#/note/n1?tab=summary"));
    expect(await screen.findByText("No summary yet")).toBeInTheDocument();
  });

  it("recording deleted: the header line says the note, summary and questions are kept", async () => {
    theNote = note({ recording_deleted_at: "2026-11-04T10:00:00Z" });
    stub();
    mount("#/note/n1");
    expect(await screen.findByText("Recording deleted 4 Nov — your notes, the AI summary and questions are kept.")).toBeInTheDocument();
    expect(tabNames()).toEqual(["Your notes", "AI Summary"]);
  });

  it("an Arabic note's title is right-to-left", async () => {
    theNote = note({ title: "ملاحظات المشروع", lang: "ar" });
    stub();
    mount("#/note/n1");
    expect(await screen.findByRole("heading", { name: "ملاحظات المشروع" })).toHaveAttribute("dir", "rtl");
  });
});

describe("History ↔ Notes (79-10)", () => {
  it("a row with a note links to it under the file name (Your notes tab); a row without one has no link", async () => {
    const jobs: Job[] = [
      { ...job(), id: "j1" } as Job,
      { ...job({ note: null }), id: "j2", filename: "api-call.wav" } as Job,
    ];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const u = String(input);
      if (u.startsWith("/api/jobs")) return json({ items: jobs, next_cursor: null });
      if (u === "/api/people") return json([]);
      return json({ hits: [], total: 0, recordings: 0, next_cursor: null });
    }));
    window.history.replaceState(null, "", "#/history");
    render(<HistoryPage />);
    const link = await screen.findByRole("link", { name: "Note · Thursday standup" });
    expect(link).toHaveAttribute("href", "#/job/j1?tab=notes");
    expect(screen.getAllByRole("link", { name: /^Note · / })).toHaveLength(1);
  });
});
