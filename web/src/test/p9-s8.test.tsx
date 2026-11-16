/**
 * P9 S8 — #82 resume a recording into the same note (all nine approved 13 Nov): 82-1 Record more, 82-2 the Transcribe
 * target chip + the note_id retry-without fallback (upload, record, link), 82-3 A the Parts row, 82-4 part refs, 82-5 the
 * part menu + remove confirm + edge states, 82-6 counts, 82-7 speakers per part, 82-8 the consent line, 82-9 marks per
 * part. Every title, name and time is [sample]; every request is a spy.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
// startUpload is a spy for the Transcribe card; the fallback tests use the real one (`real`), same module state.
vi.mock("../lib/upload", async (orig) => ({ ...(await orig<typeof import("../lib/upload")>()), startUpload: vi.fn(async () => null) }));
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Consent, Health, Job, JobDetail, JobSpeaker, Note, NotePart, Settings } from "../api/types";
import { LinkDialog } from "../components/LinkDialog";
import { NewTranscription } from "../components/NewTranscription";
import { RecorderProvider } from "../lib/RecorderContext";
import { hrefFor, parseHash, useRoute } from "../lib/router";
import * as upload from "../lib/upload";
const real = await vi.importActual<typeof import("../lib/upload")>("../lib/upload");
import { HistoryPage } from "../pages/History";
import { JobPage } from "../pages/Job";
import { NotesPage } from "../pages/Notes";

const json = (body: unknown, status = 200) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const flush = async () => {
  for (let i = 0; i < 5; i++) await act(async () => { await Promise.resolve(); });
};
const HEALTH = { worker: { online: true, device: "cuda", runtime: "faster-whisper", model: "large-v3", loaded_model: "large-v3", model_loaded: true }, app: { uptime_sec: 1 }, queue: { waiting: 0 }, limits: { max_upload_mb: 5000 } } as unknown as Health;
const SETTINGS = { final_model: "large-v3", audio_retention_days: 7 } as unknown as Settings;
const FOLDERS = [{ id: "meetings", name: "Meetings", system: "meetings", position: 1, count: 1 }];
const part = (n: number, o: Partial<NotePart> = {}): NotePart => ({
  id: `j${n}`, n, filename: n === 1 ? "standup-thursday.m4a" : "Recording 11 Nov 09-30.webm", created_at: n === 1 ? "2026-11-11T04:15:00" : "2026-11-11T09:30:00",
  audio_sec: n === 1 ? 1084 : 372, status: "done", progress: 1, audio_available: true, speakers: 3, ...o,
});
const note = (o: Partial<Note> = {}): Note => ({
  id: "n1", title: "Thursday standup", folder_id: "meetings", pinned: false, origin: "job", preview: "", lang: "en",
  created_at: "2026-11-11T04:15:00Z", updated_at: "2026-11-11T10:00:00Z", jobs: [part(1), part(2)], total_sec: 1456, summary: "none",
  recording_deleted_at: null, part_deleted_at: null, deleted_at: null, body: "[sample] Agenda", marks: [], summary_detail: null, email: null, versions: 0, ...o,
});
const job = (o: Partial<JobDetail> = {}): JobDetail => ({
  id: "j1", filename: "standup-thursday.m4a", source: "record", status: "done", audio_sec: 1084, language: "en", language_req: "auto", language_source: "detected",
  audio_available: false, segment_count: 1, created_at: "2026-11-11T04:15:00Z", finished_at: "2026-11-11T04:35:00Z", processing_sec: 60, speed_x: 18, channels: 1,
  model: "large-v3", progress: 1, segments: [{ idx: 0, start: 0, end: 3, text: "[sample] Let's start." }], documents: { status: "none", error: null, files: [] },
  note: { id: "n1", title: "Thursday standup", part: 1, parts: 2, in_trash: false }, ...o,
}) as JobDetail;

let theNote: Note;
type Handler = (url: string, init?: RequestInit) => Response | undefined;
function stub(h: Handler = () => undefined) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const u = String(input), m = init?.method ?? "GET";
    const hit = h(u, init);
    if (hit) return hit;
    if (u === "/api/notes/folders") return json(FOLDERS);
    if (u === "/api/notes/n1" && m === "GET") return json(theNote);
    if (u.includes("/cleanup")) return json({ runs: [], runs_total: 0 });
    if (u.includes("/summary")) return json({ error: "no summary", code: "no_summary", detail: "no summary" }, 404);
    if (u === "/api/consent") return json({ acknowledged_at: "2026-11-11T10:00:00Z", version: 1, text: { en: "", ar: "" } } satisfies Consent);
    return json({});
  });
  vi.stubGlobal("fetch", f);
  return f;
}
function Hub() {
  const r = useRoute();
  return <JobPage jobId={r.jobId ?? "j1"} tab={r.jobTab ?? "transcript"} at={r.t} fromNotes={r.fromNotes} />;
}
const mountJob = (hash: string, j: JobDetail = job()) => {
  act(() => setStateForTests({ details: { [j.id]: j }, jobs: [], jobsLoaded: true, health: HEALTH, settings: SETTINGS, stats: null }));
  window.history.replaceState(null, "", hash);
  return render(<RecorderProvider confirmFn={() => true}><Hub /></RecorderProvider>);
};
const partsRow = () => screen.findByRole("group", { name: "Parts of this note" });

beforeEach(() => {
  theNote = note();
  localStorage.clear();
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  real.setNoteGoneJob(null);
});

describe("82-1 Record more", () => {
  it("sits left of Share and in ⋯, and opens Transcribe set to this note", async () => {
    stub();
    mountJob("#/job/j1?tab=notes", job({ note: { id: "n1", title: "Thursday standup", part: 1, parts: 1, in_trash: false } }));
    theNote = note({ jobs: [part(1)] });
    const rec = await screen.findByRole("link", { name: "Record more" });
    expect(rec).toHaveAttribute("href", "#/transcribe?note=n1");
    expect(rec.nextElementSibling).toHaveTextContent("Share");
    fireEvent.click(screen.getByRole("button", { name: "More note actions" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Record more" }));
    expect(window.location.hash).toBe("#/transcribe?note=n1");
  });

  it("a note in Trash has no Record more", async () => {
    theNote = note({ deleted_at: "2026-11-12T10:00:00Z" });
    stub();
    mountJob("#/job/j1?tab=notes", job({ note: { id: "n1", title: "Thursday standup", part: 1, parts: 2, in_trash: true } }));
    await screen.findByText(/In Trash — read-only\./);
    expect(screen.queryByRole("link", { name: "Record more" })).toBeNull();
  });

  it("the route: #/transcribe?note=<id> is Transcribe with the target", () => {
    expect(parseHash(hrefFor.transcribeInto("n 1"))).toMatchObject({ page: "transcribe", noteId: "n 1" });
    expect(parseHash("#/")).not.toHaveProperty("noteId");
  });
});

describe("82-2 + 82-8 the Transcribe target", () => {
  const mountNew = () => {
    act(() => setStateForTests({ settings: SETTINGS, health: HEALTH, jobs: [], jobsLoaded: true, workers: null, details: {} }));
    return render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
  };
  const started = vi.mocked(upload.startUpload);
  beforeEach(() => started.mockClear());

  it("names the note and the part; the upload carries note_id; a failed upload keeps the target; 82-8 line while set", async () => {
    stub();
    window.history.replaceState(null, "", "#/transcribe?note=n1");
    mountNew();
    const chip = (await screen.findByText(/Goes into note/)).closest(".ntgt") as HTMLElement;
    expect(chip).toHaveAttribute("role", "status");
    expect(chip).toHaveTextContent("Goes into note Thursday standup as part 3the next recording, upload or link only");
    expect(screen.getByText("Recording others again? Tell everyone, including anyone who joined since.")).toBeInTheDocument();
    const file = new File(["x"], "day2.m4a", { type: "audio/mp4" });
    fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files: [file] } });
    expect(started).toHaveBeenCalledTimes(1);
    expect(started.mock.calls[0][2]).toMatchObject({ noteId: "n1", source: "upload" });
    await flush(); // startUpload answered null (refused / cancelled): no job, so the target stays
    expect(window.location.hash).toBe("#/transcribe?note=n1");
    expect(screen.getByText(/Goes into note/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Don't add to this note" }));
    await waitFor(() => expect(screen.queryByText(/Goes into note/)).toBeNull());
    expect(screen.getByText("Recording others? Tell them and get their OK.")).toBeInTheDocument();
    fireEvent.change(document.querySelector('input[type="file"]')!, { target: { files: [file] } });
    expect(started.mock.calls[1][2]).toMatchObject({ noteId: null });
  });

  it("a denied microphone keeps the target (the recording never started)", async () => {
    stub();
    vi.stubGlobal("MediaRecorder", class {});
    const gum = vi.fn(async () => { throw Object.assign(new Error("denied"), { name: "NotAllowedError" }); });
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: gum, enumerateDevices: async () => [], addEventListener() {}, removeEventListener() {} } });
    window.history.replaceState(null, "", "#/transcribe?note=n1");
    mountNew();
    await screen.findByText(/Goes into note/);
    fireEvent.click(screen.getByRole("button", { name: "Record" }));
    await waitFor(() => expect(gum).toHaveBeenCalled());
    await flush();
    expect(window.location.hash).toBe("#/transcribe?note=n1");
    expect(screen.getByText(/Goes into note/)).toBeInTheDocument();
  });

  it("Don't add clears it in place (Back doesn't bring it back) without sending anything", async () => {
    stub();
    window.history.replaceState(null, "", "#/transcribe?note=n1");
    const len = history.length;
    mountNew();
    fireEvent.click(await screen.findByRole("button", { name: "Don't add to this note" }));
    await waitFor(() => expect(screen.queryByText(/Goes into note/)).toBeNull());
    expect(window.location.hash).toBe("#/");
    expect(history.length).toBe(len); // replaced, not pushed
    expect(started).not.toHaveBeenCalled();
  });

  it("a note in Trash or gone is no target", async () => {
    theNote = note({ deleted_at: "2026-11-12T10:00:00Z" });
    stub();
    window.history.replaceState(null, "", "#/transcribe?note=n1");
    mountNew();
    await flush();
    expect(screen.queryByText(/Goes into note/)).toBeNull();
  });

  it("an Arabic note's title is right to left inside the chip", async () => {
    theNote = note({ title: "اجتماع الخميس", lang: "ar" });
    stub();
    window.history.replaceState(null, "", "#/transcribe?note=n1");
    mountNew();
    const t = await screen.findByText("اجتماع الخميس");
    expect(t).toHaveAttribute("dir", "rtl");
  });
});

/** A fake XHR for uploadJob: answers each send from `answers` in order and keeps the FormData. */
function fakeXhr(answers: [number, unknown][]) {
  const sent: FormData[] = [];
  class X {
    status = 0; responseText = ""; upload = { onprogress: null }; onload: (() => void) | null = null; onerror = null; onabort = null;
    open() {}
    setRequestHeader() {}
    abort() {}
    send(fd: FormData) {
      sent.push(fd);
      const [s, b] = answers[sent.length - 1];
      this.status = s;
      this.responseText = JSON.stringify(b);
      queueMicrotask(() => this.onload?.());
    }
  }
  vi.stubGlobal("XMLHttpRequest", X);
  return sent;
}

describe("82-2 the note_id retry-without fallback", () => {
  it("upload/record: 404 note_not_found → sent again without note_id; the job's page says so", async () => {
    stub();
    const sent = fakeXhr([[404, { error: "note not found", code: "note_not_found", detail: "note not found" }], [201, job({ id: "j9", note: null })]]);
    window.history.replaceState(null, "", "#/transcribe?note=n1");
    const replaced = vi.spyOn(history, "replaceState");
    const j = await real.startUpload(new Blob(["x"]), "a.m4a", { language: "auto", prompt: "", source: "record", noteId: "n1" });
    expect(j?.id).toBe("j9");
    expect(sent.map((f) => f.get("note_id"))).toEqual(["n1", null]);
    // the target is dropped from the Transcribe entry only once the job exists, then the job page opens
    expect(replaced).toHaveBeenCalledWith(null, "", "#/");
    expect(window.location.hash).toBe("#/job/j9");
    act(() => setStateForTests({ details: { j9: job({ id: "j9", note: null, status: "queued" }) }, health: HEALTH, settings: SETTINGS }));
    render(<RecorderProvider><JobPage jobId="j9" tab="transcript" at={null} /></RecorderProvider>);
    expect(screen.getByText("The note was deleted — this recording got its own note.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText(/The note was deleted/)).toBeNull();
  });

  it("409 note_in_trash falls back too; any other error is not retried", async () => {
    let sent = fakeXhr([[409, { code: "note_in_trash" }], [201, job({ id: "j8" })]]);
    expect((await real.startUpload(new Blob(["x"]), "a.m4a", { language: "auto", prompt: "", source: "upload", noteId: "n1" }))?.id).toBe("j8");
    expect(sent).toHaveLength(2);
    sent = fakeXhr([[507, { error: "insufficient_storage" }]]);
    expect(await real.startUpload(new Blob(["x"]), "a.m4a", { language: "auto", prompt: "", source: "upload", noteId: "n1" })).toBeNull();
    expect(sent).toHaveLength(1);
  });

  it("a link: from-url with note_id, 404 → again without it", async () => {
    const bodies: Record<string, unknown>[] = [];
    stub((u, i) => {
      if (u === "/api/link/resolve") return json({ site: "YouTube", title: "[sample] talk", duration_sec: 60, bytes_approx: 1000, audio: true });
      if (u === "/api/jobs/from-url") {
        bodies.push(JSON.parse(String(i!.body)));
        return bodies.length === 1 ? json({ error: "note not found", code: "note_not_found", detail: "note not found" }, 404) : json(job({ id: "j7" }), 201);
      }
      if (u.startsWith("/api/link")) return json({ version: "yt-dlp 2026.10.10" });
      return undefined;
    });
    act(() => setStateForTests({ settings: SETTINGS, health: HEALTH, jobs: [], details: {} }));
    render(<LinkDialog language="auto" prompt="" workerId={null} model={null} noteId="n1" onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Link to the audio"), { target: { value: "https://www.youtube.com/watch?v=sample" } });
    await screen.findByText("[sample] talk");
    fireEvent.click(screen.getByRole("button", { name: "Transcribe" }));
    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[0]).toMatchObject({ note_id: "n1" });
    expect(bodies[1]).not.toHaveProperty("note_id");
    await waitFor(() => expect(window.location.hash).toBe("#/job/j7"));
  });

  it("the client keeps the code of a refused note_id on a link request", async () => {
    stub(() => json({ error: "in trash", code: "note_in_trash", detail: "in trash" }, 409));
    const e = await api.fromUrl({ url: "https://x.test/a.mp3", note_id: "n1" }).catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(real.noteGone(e)).toBe(true);
  });
});

describe("82-3 A the Parts row + 82-5 edges", () => {
  it("2 parts: label, total, the open part is aria-current; a click keeps the tab", async () => {
    stub();
    mountJob("#/job/j1?tab=notes&from=notes");
    const row = await partsRow();
    expect(row).toHaveTextContent(/^Parts2 · 24:16/);
    const p1 = within(row).getByRole("link", { name: /^Part 1, 11 Nov 04:15, 18:04/ });
    const p2 = within(row).getByRole("link", { name: /^Part 2, 11 Nov 09:30, 06:12/ });
    expect(p1).toHaveAttribute("aria-current", "page");
    expect(p2).not.toHaveAttribute("aria-current");
    expect(p2).toHaveAttribute("href", "#/job/j2?tab=notes&from=notes");
    p1.focus();
    fireEvent.keyDown(p1, { key: "ArrowRight" });
    expect(p2).toHaveFocus();
    fireEvent.keyDown(p2, { key: "ArrowRight" });
    expect(p1).toHaveFocus();
  });

  it("one part: no row (today's page)", async () => {
    theNote = note({ jobs: [part(1)], total_sec: 1084 });
    stub();
    mountJob("#/job/j1?tab=notes");
    await screen.findByRole("link", { name: "Record more" });
    expect(screen.queryByRole("group", { name: "Parts of this note" })).toBeNull();
  });

  it("states in words: transcribing %, audio deleted", async () => {
    theNote = note({ jobs: [part(1, { audio_available: false }), part(2), part(3, { status: "running", progress: 0.4, audio_sec: 252 })] });
    stub();
    mountJob("#/job/j1?tab=transcript");
    const row = await partsRow();
    expect(within(row).getByText("Transcribing 40%")).toBeInTheDocument();
    expect(within(row).getByRole("link", { name: /^Part 3, .*, transcribing 40%$/ })).toBeInTheDocument();
    expect(within(row).getByText("audio deleted")).toBeInTheDocument();
  });

  it("a part's recording was deleted: the rest renumber, the row says so with one part left", async () => {
    theNote = note({ jobs: [part(1, { id: "j1" })], total_sec: 372, part_deleted_at: "2026-11-12T10:00:00Z" });
    stub();
    mountJob("#/job/j1?tab=notes");
    const row = await partsRow();
    expect(row).toHaveTextContent("· a part was deleted 12 Nov (its recording was deleted in History)");
  });

  it("⋯ menu: Open part · Show in History · Remove from this note… · Delete recording…", async () => {
    stub();
    mountJob("#/job/j1?tab=notes");
    fireEvent.click(within(await partsRow()).getByRole("button", { name: "Part 2 actions" }));
    const menu = screen.getByRole("menu", { name: "Part 2 actions" });
    expect(within(menu).getAllByRole("menuitem").map((b) => b.textContent)).toEqual(["Open part 2", "Show in History", "Remove from this note…", "Delete recording…"]);
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Show in History" }));
    expect(window.location.hash).toBe(hrefFor.filtered({ q: "Recording 11 Nov 09-30.webm" }));
  });

  it("Remove from this note: the confirm wording; Remove calls DELETE and the open part moves to the remaining one", async () => {
    const f = stub((u, i) => (u === "/api/notes/n1/jobs/j1" && i?.method === "DELETE" ? json((theNote = note({ jobs: [part(1, { id: "j2" })] }))) : undefined));
    mountJob("#/job/j1?tab=notes");
    fireEvent.click(within(await partsRow()).getByRole("button", { name: "Part 1 actions" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from this note…" }));
    const dlg = screen.getByRole("alertdialog", { name: "Remove part 1 from this note?" });
    expect(dlg).toHaveTextContent("The recording standup-thursday.m4a stays in History, without a note. Your notes stay here; the AI summary is marked out of date.");
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus(); // Enter never removes
    fireEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(f.mock.calls.some(([, i]) => i?.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Part 1 actions" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Remove from this note…" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove from note" }));
    await waitFor(() => expect(window.location.hash).toBe("#/job/j2?tab=notes"));
  });

  it("Delete recording… uses the History confirm, then deletes the job", async () => {
    const confirm = vi.fn(() => true);
    vi.stubGlobal("confirm", confirm);
    const f = stub();
    mountJob("#/job/j1?tab=notes");
    fireEvent.click(within(await partsRow()).getByRole("button", { name: "Part 2 actions" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete recording…" }));
    expect(confirm).toHaveBeenCalledWith("Delete Recording 11 Nov 09-30.webm? This removes its audio, transcript and documents.");
    await waitFor(() => expect(f.mock.calls.some(([u, i]) => String(u) === "/api/jobs/j2" && i?.method === "DELETE")).toBe(true));
  });

  it("phone: the row scrolls sideways (no wrap), the label hides, 44 px targets", () => {
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toMatch(/\.np \{[^}]*overflow-x: auto;/);
    expect(css).toMatch(/@media \(max-width: 700px\) \{\n  \.np-lab, \.np-pb \.dt \{ display: none; \}\n  \.np-p \{ height: 44px; \}/);
  });
});

describe("82-7 speakers per part · 82-9 marks per part", () => {
  const spk = (o: Partial<JobSpeaker>): JobSpeaker => ({ key: "s", lane: "mono", ordinal: 1, name: "Speaker 1", label: null, person: null, match: null, match_score: null, talk_sec: 10, segments: 2, can_enrol: true, enrol_block: null, remembered: false, suggestion: null, ...o });
  it("part 2: one line names who came from a remembered voice and who is new", async () => {
    stub();
    const list = [spk({ key: "a", name: "Sara", person: { id: "p", name: "Sara", is_me: false }, match: "auto" }), spk({ key: "b", ordinal: 3, name: "Speaker 3" })];
    mountJob("#/job/j2?tab=transcript", job({ id: "j2", note: { id: "n1", title: "Thursday standup", part: 2, parts: 2, in_trash: false }, speakers_list: list }));
    expect(await screen.findByRole("note")).toHaveTextContent("Speakers are found in each part on its own. Sara was named from a remembered voice; Speaker 3 is new in this part — name it here.");
  });

  it("part 1 has no such line", async () => {
    stub();
    mountJob("#/job/j1?tab=transcript", job({ speakers_list: [spk({})] }));
    await partsRow();
    expect(screen.queryByText(/Speakers are found in each part/)).toBeNull();
  });

  it("Your notes groups the marks per part with P-labels", async () => {
    theNote = note({ marks: [{ job_id: "j1", t: 16, note: "retention" }, { job_id: "j2", t: 11, note: "400 units by Friday" }] });
    stub();
    mountJob("#/job/j1?tab=notes");
    expect(await screen.findByText("Marks from the recordings")).toBeInTheDocument();
    expect(screen.getByText(/^Part 1 · 11 Nov/)).toBeInTheDocument();
    expect(screen.getByText(/^Part 2 · 11 Nov/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Play part 2 from 00:11" })).toHaveTextContent("P2 00:11");
  });
});

describe("82-6 counts", () => {
  it("the Notes list row: 24:16 · 2 parts", async () => {
    stub((u) => (u.startsWith("/api/notes?") || u === "/api/notes" ? json({ items: [note()], next_cursor: null }) : u.startsWith("/api/notes/chats") ? json([]) : undefined));
    window.history.replaceState(null, "", "#/notes");
    act(() => setStateForTests({ settings: SETTINGS, health: HEALTH }));
    render(<NotesPage />);
    expect(await screen.findByText("24:16 · 2 parts")).toBeInTheDocument();
  });

  it("History: Note · Thursday standup · part 1 of 2", async () => {
    const jobs = [{ ...job(), id: "j1" } as Job];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const u = String(input);
      if (u.startsWith("/api/jobs")) return json({ items: jobs, next_cursor: null });
      if (u === "/api/people") return json([]);
      return json({ hits: [], total: 0, recordings: 0, next_cursor: null });
    }));
    window.history.replaceState(null, "", "#/history");
    render(<HistoryPage />);
    expect(await screen.findByRole("link", { name: "Note · Thursday standup · part 1 of 2" })).toHaveAttribute("href", "#/job/j1?tab=notes");
  });
});
