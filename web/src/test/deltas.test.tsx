import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, uploadErrorMessage } from "../api/client";
import { getState, replaceSegments, setStateForTests } from "../api/store";
import type { DocPrompt, JobDetail } from "../api/types";
import { docLabel, DocumentsPanel } from "../components/ExportBar";
import { PromptsCard } from "../components/PromptsCard";
import { healthView } from "../lib/health";

afterEach(() => vi.restoreAllMocks());

describe("backend deltas", () => {
  it("replaces segments with the full list from SSE", () => {
    const d = { id: "j", segments: [{ idx: 0, start: 0, end: 1, text: "a" }], segment_count: 1 } as unknown as JobDetail;
    act(() => setStateForTests({ details: { j: d } }));
    const full = [0, 1, 2].map((i) => ({ idx: i, start: i, end: i + 1, text: `s${i}` }));
    act(() => replaceSegments("j", full, { chunks_done: 2, chunks_total: 4 }));
    expect(getState().details.j.segments).toHaveLength(3);
    expect(getState().details.j.chunks_done).toBe(2);
    act(() => replaceSegments("j", full.slice(0, 2)));
    expect(getState().details.j.segments).toHaveLength(2);
  });
  it("shows distinct health errors", () => {
    const w = { worker: { model_loaded: false, model_path: "/m" } } as any;
    expect(healthView({ ...w, status: "worker_offline", error: "worker_auth" }, null).label).toBe("Worker auth failed");
    expect(healthView({ ...w, status: "degraded", error: "model_not_found" }, null)).toMatchObject({ label: "Model missing", tone: "warn" });
    expect(healthView({ ...w, status: "worker_offline", error: "worker_offline" }, null).hint).toBe("run: make up");
  });
  it("explains upload errors", () => {
    expect(uploadErrorMessage(507, { error: "insufficient_storage" })).toMatch(/disk space/);
    expect(uploadErrorMessage(415, { error: "not decodable: no audio stream" })).toMatch(/can't be decoded.*no audio stream/);
    expect(uploadErrorMessage(500, { error: "boom" })).toBe("boom");
  });
  it("labels document A by meeting type and shows the provider", () => {
    expect(docLabel("srs", "notes")).toBe("Meeting notes");
    expect(docLabel("srs", "mixed")).toBe("Meeting notes + requirements");
    expect(docLabel("srs", null)).toBe("System requirements");
    const job = { documents: { status: "done", error: null, provider_label: "Claude", model: "claude-opus-5-5", doc_type: "notes",
      files: [{ kind: "srs", format: "html", name: "a.html", url: "/x", host_path: "/Users/me/Downloads/whisper-asr/conv/a.html" }] } } as unknown as JobDetail;
    render(<DocumentsPanel job={job} localError={null} />);
    expect(screen.getByText(/via Claude · claude-opus-5-5/)).toBeInTheDocument();
    expect(screen.getByText("Meeting notes")).toBeInTheDocument();
    const path = screen.getByText("~/Downloads/whisper-asr/conv/");
    expect(path).toHaveAttribute("title", "/Users/me/Downloads/whisper-asr/conv/");
  });
});

describe("PromptsCard", () => {
  const p = (kind: "srs" | "translation", is_default: boolean): DocPrompt => ({ kind, text: `${kind} text`, is_default, updated_at: null, locked_suffix: "LOCKED" });
  it("enables Save only after an edit, shows modified, and confirms reset", async () => {
    vi.spyOn(api, "prompts").mockResolvedValue([p("srs", false), p("translation", true)]);
    const save = vi.spyOn(api, "savePrompt").mockResolvedValue({ ...p("srs", false), text: "new" });
    const reset = vi.spyOn(api, "resetPrompt").mockResolvedValue(p("srs", true));
    render(<PromptsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Requirements / Meeting notes" }));
    expect(await screen.findByRole("tab", { name: "Requirements / Meeting notes" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("modified")).toBeInTheDocument();
    expect(screen.getByText("Always appended (locked): output format + template")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "✓ Saved" })).toBeDisabled(); // change 17: clean state
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "new" } });
    const saveBtn = screen.getByRole("button", { name: "Save" });
    expect(saveBtn).toBeEnabled();
    expect(saveBtn).toHaveClass("primary");
    fireEvent.click(saveBtn);
    await waitFor(() => expect(save).toHaveBeenCalledWith("srs", "new"));
    fireEvent.click(screen.getByRole("button", { name: "Reset to default" }));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(reset).toHaveBeenCalledWith("srs"));
    fireEvent.click(screen.getByRole("tab", { name: "Translation" }));
    expect(screen.getByText("default")).toBeInTheDocument();
  });
});

describe("queued card", () => {
  it("says the worker is offline instead of 'starts after the current job'", async () => {
    const { JobCard } = await import("../components/JobCard");
    const job = { id: "q1", filename: "a.m4a", status: "queued", queue_position: 1, audio_sec: 10, language_req: "auto", language: null,
      created_at: new Date().toISOString(), segments: [], documents: { status: "none", error: null, files: [] }, chunks_done: 0, chunks_total: null, progress: 0 } as unknown as JobDetail;
    const w = { worker: { model_loaded: false, model_path: "/m" } } as any;
    act(() => setStateForTests({ health: { ...w, status: "worker_offline", error: "worker_offline" }, jobs: [] }));
    const { unmount } = render(<JobCard job={job} onNew={() => {}} />);
    expect(screen.getByText(/Worker offline \(run: make up\) · this job waits in the queue/)).toBeInTheDocument();
    unmount();
    act(() => setStateForTests({ health: { ...w, status: "healthy", error: null } }));
    render(<JobCard job={job} onNew={() => {}} />);
    expect(screen.getByText(/starts after the current job/)).toBeInTheDocument();
  });
});
