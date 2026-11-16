import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, HistoryBusyError } from "../api/client";
import { setStateForTests } from "../api/store";
import { HISTORY_POLL_MS, HistoryBlock } from "../components/HistoryBlock";
import type { HistoryClearStart, HistoryClearStatus, HistorySummary, Job } from "../api/types";

const SUMMARY: HistorySummary = {
  jobs: 1284,
  recordings: 1284,
  transcripts: 412,
  documents: 96,
  bytes: 3435973837, // 3.2 GB
};

const IDLE: HistoryClearStatus = {
  state: "idle", done: 0, total: 0,
  per_kind: { recordings: 0, transcripts: 0, documents: 0 },
  bytes_freed: 0, error: null, started_at: null, finished_at: null,
};

/**
 * The backend's units: `done`/`total` are the sum across recordings + transcripts + documents (the bar),
 * while `per_kind.recordings` is the real recording count. The numbers below therefore differ on purpose.
 */
const status = (o: Partial<HistoryClearStatus> = {}): HistoryClearStatus => ({
  state: "running", done: 648, total: 1792, // 540 + 92 + 16
  per_kind: { recordings: 540, transcripts: 92, documents: 16 },
  bytes_freed: 0, error: null, started_at: null, finished_at: null,
  ...o,
});

const DONE = status({
  state: "done", done: 1792, total: 1792,
  per_kind: { recordings: 1284, transcripts: 412, documents: 96 },
  bytes_freed: 3435973837,
});

const job = (id: string, status: Job["status"]): Job =>
  ({ id, filename: `${id}.webm`, status, created_at: new Date().toISOString() }) as unknown as Job;

/**
 * Mounts the block with a queued status sequence. The first GET on mount is the component's own
 * "is a clear already running?" check, so `seq[0]` is normally IDLE.
 */
function mount(opts: {
  seq?: HistoryClearStatus[];
  summary?: HistorySummary;
  /** The POST — 202 by default; tests hand in a 409 to check the jobs-running state. */
  post?: () => Promise<HistoryClearStart>;
} = {}) {
  const seq = opts.seq ?? [IDLE];
  const summary = opts.summary ?? SUMMARY;
  vi.spyOn(api, "historySummary").mockResolvedValue(summary);
  let i = 0;
  const poll = vi.spyOn(api, "historyClear").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "clearHistory").mockImplementation(opts.post ?? (async () => ({ started: true, summary })));
  // Called once a clear finishes (the queue/History read the shared list).
  const jobs = vi.spyOn(api, "jobs").mockResolvedValue({ items: [], next_cursor: null });
  const view = render(<HistoryBlock />);
  return { poll, post, jobs, ...view };
}

const flush = async (n = 4) => {
  for (let i = 0; i < n; i++) await act(async () => { await Promise.resolve(); });
};

beforeEach(() => {
  act(() => setStateForTests({ jobs: [], jobsLoaded: true }));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("clear all history (change 43)", () => {
  it("idle: History subheading, the description, and the danger-ghost action at the row's right", async () => {
    const { poll } = mount();
    await flush();
    expect(screen.getByText("History")).toHaveClass("subh");
    expect(screen.getByText("Clear all history")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Deletes every recording, transcript and document, and clears both search indexes. Kept: notes (unless you tick them), workers, settings, vocabulary, providers.",
      ),
    ).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Clear history…" });
    expect(btn).toHaveClass("btn", "sm", "ghost", "danger");
    expect(btn).toBeEnabled();
    expect(btn.closest(".histrow")).not.toBeNull();
    expect(poll).toHaveBeenCalled();
  });

  it("confirm: the app's alertdialog opens, Cancel closes it without an API call and returns focus", async () => {
    const { post } = mount();
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent(
      "Delete all recordings, transcripts and documents? This can't be undone.",
    );
    expect(dlg).toHaveTextContent(
      "Search and the meaning index are cleared too. Notes, workers, settings, vocabulary and providers stay.",
    );
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(cancel).toHaveFocus(); // Cancel, not Delete everything
    fireEvent.click(cancel);
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Clear history…" })).toHaveFocus();
  });

  it("deleting: polls once a second and the percentage/counts move across two polls", async () => {
    vi.useFakeTimers();
    const { poll } = mount({
      seq: [IDLE, status(), status({ done: 1080, per_kind: { recordings: 900, transcripts: 150, documents: 30 } })],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await flush();

    const btn = screen.getByRole("button", { name: "Clear history…" });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Deleting…")).toBeInTheDocument();
    // 648 of 1,792 items: the bar counts every kind…
    expect(screen.getByText("36%")).toBeInTheDocument();
    // …but the line's recording numbers are the per-kind ones, never done/total
    expect(
      screen.getByText("540 of 1,284 recordings · 92 transcripts · 16 documents · 3.2 GB in total"),
    ).toBeInTheDocument();
    expect(screen.queryByText(/648 of/)).toBeNull();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "648");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuemax", "1792");

    const calls = poll.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(HISTORY_POLL_MS); });
    await flush();
    expect(poll.mock.calls.length).toBe(calls + 1);
    expect(screen.getByText("60%")).toBeInTheDocument();
    expect(
      screen.getByText("900 of 1,284 recordings · 150 transcripts · 30 documents · 3.2 GB in total"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1080");
  });

  it("done: the exact green line, and the action is usable again", async () => {
    mount({ seq: [IDLE, DONE] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    const line = await screen.findByText(
      "Deleted 1,284 recordings, 412 transcripts and 96 documents — 3.2 GB freed.",
    );
    expect(line).toHaveClass("msg", "ok");
    expect(line.closest(".fbar") as HTMLElement).toHaveAttribute("role", "status");
    expect(screen.getByRole("button", { name: "Clear history…" })).toBeEnabled();
    expect(screen.queryByText("Deleting…")).toBeNull();
  });

  it("does not poll before the POST has answered 202", async () => {
    let resolvePost!: (v: HistoryClearStart) => void;
    const { poll, post } = mount();
    post.mockImplementation(() => new Promise<HistoryClearStart>((r) => { resolvePost = r; }));
    await flush();
    const before = poll.mock.calls.length; // the mount's own "is a clear running?" read

    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await flush();
    // still waiting for the 202: a GET here could be answered by the previous run
    expect(poll.mock.calls.length).toBe(before);
    expect(screen.getByText("Deleting…")).toBeInTheDocument();

    act(() => resolvePost({ started: true, summary: SUMMARY }));
    await flush();
    expect(poll.mock.calls.length).toBe(before + 1);
  });

  it("a second clear ignores the previous run's finished state and reports its own result", async () => {
    vi.useFakeTimers();
    const OLD = status({
      state: "done", done: 1792, total: 1792,
      per_kind: { recordings: 1284, transcripts: 412, documents: 96 },
      bytes_freed: 3435973837,
      started_at: "2026-01-01T00:00:00Z", finished_at: "2026-01-01T00:01:00Z",
    });
    const NEW_RUNNING = status({
      done: 2, total: 4, per_kind: { recordings: 2, transcripts: 0, documents: 0 },
      started_at: "2026-01-02T00:00:00Z", finished_at: null,
    });
    const NEW_DONE = status({
      state: "done", done: 4, total: 4,
      per_kind: { recordings: 3, transcripts: 1, documents: 0 },
      bytes_freed: 2147483648,
      started_at: "2026-01-02T00:00:00Z", finished_at: "2026-01-02T00:00:03Z",
    });
    // GETs: mount, first clear's result, then the stale old result, the new run, the new result
    const { poll } = mount({ seq: [IDLE, OLD, OLD, NEW_RUNNING, NEW_DONE] });
    await flush();

    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await flush();
    const OLD_LINE = "Deleted 1,284 recordings, 412 transcripts and 96 documents — 3.2 GB freed.";
    expect(screen.getByText(OLD_LINE)).toBeInTheDocument();

    // second clear: its first poll still answers with the first run's finished state
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await flush();
    expect(screen.getByText("Deleting…")).toBeInTheDocument();
    expect(screen.queryByText(OLD_LINE)).toBeNull();

    await act(async () => { vi.advanceTimersByTime(HISTORY_POLL_MS); });
    await flush();
    expect(screen.getByText("50%")).toBeInTheDocument(); // this run's own progress

    await act(async () => { vi.advanceTimersByTime(HISTORY_POLL_MS); });
    await flush();
    expect(screen.getByText("Deleted 3 recordings, 1 transcript and 0 documents — 2.0 GB freed.")).toBeInTheDocument();
    expect(screen.queryByText(OLD_LINE)).toBeNull();
    expect(poll.mock.calls.length).toBeGreaterThanOrEqual(5);
  });

  it("409 without a job count says why and leaves the button retryable", async () => {
    const { container } = mount({
      post: () => Promise.reject(new HistoryBusyError("another clear is already running", null)),
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(
      await screen.findByText("Couldn't clear history — another clear is already running"),
    ).toBeInTheDocument();
    expect(container.querySelector(".fbar")).toBeNull();
    expect(screen.queryByText("Deleting…")).toBeNull();
    const btn = screen.getByRole("button", { name: "Clear history…" });
    expect(btn).toBeEnabled();
    fireEvent.click(btn);
    expect(screen.getByRole("alertdialog")).toBeInTheDocument(); // a retry is possible
  });

  it("409: names the running jobs and keeps the button off", async () => {
    mount({ post: () => Promise.reject(new HistoryBusyError("2 jobs are running", 2)) });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    expect(
      await screen.findByText("2 jobs are running. Clear history is off until they finish."),
    ).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Clear history…" });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-describedby", "hist-busy");
    expect(screen.queryByText("Deleting…")).toBeNull();
  });

  it("partial failure: a red line with what stopped it, the counts so far, and never a green line", async () => {
    const { container } = mount({ seq: [
      IDLE,
      status({
        state: "failed", done: 1140, total: 1792,
        per_kind: { recordings: 812, transcripts: 300, documents: 28 },
        bytes_freed: 2147483648,
        error: "the documents folder is read-only",
      }),
    ] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));

    // 812 is per_kind.recordings, not `done` (1,140 items across the three kinds)
    const red = await screen.findByText(
      "Stopped at 812 recordings — the documents folder is read-only. Try again after fixing it.",
    );
    expect(screen.queryByText(/1,140 recordings/)).toBeNull();
    expect(red).toHaveClass("perr");
    expect(red).toHaveAttribute("role", "alert");
    expect(screen.getByText("Deleted so far")).toBeInTheDocument();
    // the count beside "Deleted so far" is the bar's unit (all items, 812 + 300 + 28 = 1,140)
    expect(screen.getByText("1,140")).toBeInTheDocument();
    expect(screen.getByText("812 of 1,284 recordings · 300 transcripts · 28 documents deleted so far")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1140");
    expect(container.querySelector(".fbar")).toBeNull();
    expect(screen.queryByText(/^Deleted 1,284 recordings/)).toBeNull();
  });

  it("a second clear after success starts from a clean state", async () => {
    mount({ seq: [IDLE, DONE, status({ done: 10, per_kind: { recordings: 10, transcripts: 2, documents: 0 } })] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await screen.findByText("Deleted 1,284 recordings, 412 transcripts and 96 documents — 3.2 GB freed.");

    fireEvent.click(screen.getByRole("button", { name: "Clear history…" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete everything" }));
    await screen.findByText("Deleting…");
    expect(screen.queryByText(/^Deleted 1,284 recordings/)).toBeNull();
    // the new run's own first poll (done 10 / total 1,792 items = 1%)
    expect(await screen.findByText("1%")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Clear history…" })).toBeDisabled();
  });

  it("disabled while jobs run, from the app's own job list", async () => {
    act(() => setStateForTests({ jobs: [job("j1", "running"), job("j2", "queued")], jobsLoaded: true }));
    mount();
    await flush();
    const btn = screen.getByRole("button", { name: "Clear history…" });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-disabled", "true");
    expect(btn).toHaveClass("ghost", "danger"); // the `.btn.ghost.danger:disabled` rule applies to it
    expect(screen.getByText("2 jobs are running. Clear history is off until they finish.")).toBeInTheDocument();
    fireEvent.click(btn);
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });
});
