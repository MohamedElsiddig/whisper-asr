import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type {
  Cleanup,
  CleanupCopy,
  CleanedSegment,
  JobDetail,
  Provider,
  Segment,
  Settings,
  TextModelProbe,
  TextModelState,
} from "../api/types";
import { CleanupPanel } from "../pages/CleanupPage";
import { defaultPatch } from "../components/TextModelPick";
import { normaliseBuiltin } from "../lib/vram";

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
const body = (init?: RequestInit) => (init?.body ? JSON.parse(String(init.body)) : undefined);
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && ((i?.method ?? "GET").toUpperCase() === method));

// Three lines; the copy fixes the names on the first two, so "Only differences" is 2.
const SEGMENTS: Segment[] = [
  { idx: 0, start: 0, end: 5, text: "Okay so um this is the Q3 planning session for the Kimam Platform." },
  { idx: 1, start: 6, end: 12, text: "Amal said the Kimam integration is blocked on the API keys." },
  { idx: 2, start: 13, end: 18, text: "We ship the beta before the twenty ninth." },
];
const CLEANED: CleanedSegment[] = [
  { idx: 0, start: 0, end: 5, text: "Okay, so, this is the Q3 planning session for the Qimam Platform.", changed: true, changed_words: [{ was: "Kimam", now: "Qimam" }] },
  { idx: 1, start: 6, end: 12, text: "Amal Al-Otaibi said the Qimam integration is blocked on the API keys.", changed: true, changed_words: [{ was: "Amal", now: "Amal Al-Otaibi" }] },
  { idx: 2, start: 13, end: 18, text: "We ship the beta before the twenty ninth.", changed: false, changed_words: [] },
];
const COPY: CleanupCopy = {
  run_id: "r3",
  source: "builtin",
  provider_id: null,
  model: "qwen3.5-2b",
  model_label: "Qwen3.5-2B",
  at: "2026-10-26T09:42:00",
  sec: 2.4,
  lines_changed: 2,
  words_changed: 2,
};
const CLEANUP: Cleanup = {
  status: "done",
  progress: 1,
  batches: 7,
  batches_done: 7,
  failed_batches: 0,
  lines_changed: 2,
  words_changed: 2,
  provider: "builtin",
  model: "qwen3.5-2b",
  error: null,
  sec: 2.4,
  created_at: "2026-10-26T09:42:00",
  mode: "original",
  lines_edited: 0,
  copy: COPY,
};
const RUNS = [
  { id: "r3", status: "done", source: "builtin", model: "qwen3.5-2b", model_label: "Qwen3.5-2B", started_at: "2026-10-26T09:42:00", finished_at: "2026-10-26T09:42:03", batches: 7, failed_batches: 0, lines_changed: 2, error: null },
  { id: "r2", status: "done", source: "lmstudio", model: "qwen2.5-7b", model_label: "qwen2.5-7b", started_at: "2026-10-25T21:10:00", finished_at: "2026-10-25T21:10:09", batches: 7, failed_batches: 0, lines_changed: 5, error: null },
  { id: "r1", status: "done", source: "builtin", model: "qwen2.5-3b", model_label: "Qwen2.5-3B", started_at: "2026-10-24T18:03:00", finished_at: "2026-10-24T18:03:02", batches: 7, failed_batches: 0, lines_changed: 4, error: null },
];

const base = {
  id: "j1",
  filename: "planning sync.m4a",
  status: "done",
  audio_sec: 72,
  audio_available: true,
  language: "en",
  language_req: "auto",
  language_source: "detected",
  segment_count: 3,
  created_at: "2026-10-26T09:40:00",
  finished_at: "2026-10-26T09:41:00",
  processing_sec: 6,
  speed_x: 12,
  channels: 1,
  model: "large-v3",
  documents: { status: "none", error: null, files: [] },
};
const job = (o: object = {}) => ({ ...base, segments: SEGMENTS, ...o }) as unknown as JobDetail;

const SETTINGS = {
  text_model_source: "builtin",
  text_model_name: "qwen3.5-2b",
  text_model_provider_id: null,
  text_model_cloud_allowed: true,
  cleanup_auto: false,
} as unknown as Settings;

const OPENAI: Provider = {
  id: "openai",
  kind: "openai",
  label: "OpenAI",
  base_url: null,
  model: "gpt-4o-mini",
  has_key: true,
  key_hint: "sk-…",
  is_default: true,
  enabled: true,
  last_test: null,
};

const tmState = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "builtin",
  base_url: null,
  model: "qwen3.5-2b",
  provider_id: null,
  cloud_allowed: true,
  cleanup_auto: false,
  ready: true,
  reason: null,
  sources: [
    { id: "lmstudio", label: "LM Studio", available: false, reason: "not running" },
    { id: "ollama", label: "Ollama", available: false, reason: "not running" },
    { id: "builtin", label: "Built-in", available: true, reason: null },
    { id: "cloud", label: "Cloud", available: true, reason: null },
  ],
  ...o,
} as TextModelState);
const probe = (source: TextModelProbe["source"], o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source,
  available: false,
  running: false,
  models: [],
  detail: null,
  cached: false,
  fetched_at: "2026-10-26T09:42:00",
  source_kind: "local",
  ...o,
});

const doneRoutes = (over: Record<string, Route> = {}) => ({
  "GET /api/jobs/j1": () => json(job({ segments_cleaned: CLEANED, cleanup: CLEANUP })),
  "GET /api/jobs/j1/cleanup": () => json({ runs: RUNS, runs_total: 3 }),
  ...over,
});

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ settings: SETTINGS, providers: [], details: {} }));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  act(() => setStateForTests({ settings: null, providers: null, details: {} }));
});

describe("change 46a: the route and the pair", () => {
  it("no clean-up: the start block and the primary, and nothing else on mount but the two reads", async () => {
    const f = stub({ "GET /api/jobs/j1": () => json(job({ segments_cleaned: null, cleanup: null })) });
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByRole("button", { name: /Clean up transcript/ })).toBeInTheDocument();
    expect(screen.getByText(/It never rewrites the meaning, and the original transcript stays exactly as it is/)).toBeInTheDocument();
    // no strip, no grid, no model probe, no write
    expect(document.querySelector(".cstrip")).toBeNull();
    expect(document.querySelector(".cgrid")).toBeNull();
    // the job, then the Built-in's own block (W4: its label is not in Settings); never a probe, never a write
    expect(f.mock.calls.map(([u, i]) => `${(i?.method ?? "GET").toUpperCase()} ${String(u)}`)).toEqual([
      "GET /api/jobs/j1",
      "GET /api/textmodel",
    ]);
  });

  it("done: the header names both sides and every row holds the pair", async () => {
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText(/Cleaned by Built-in · Qwen3.5-2B/)).toBeInTheDocument();
    const head = document.querySelector(".crow.hd")!;
    expect(head.textContent).toContain("Time");
    expect(head.textContent).toContain("Original");
    expect(head.textContent).toContain("large-v3");
    expect(head.textContent).toContain("Cleaned");
    expect(head.textContent).toContain("Qwen3.5-2B");

    const rows = document.querySelectorAll(".cgrid .crow:not(.hd)");
    expect(rows).toHaveLength(3);
    // paired by idx: row 1 holds the original and the cleaned line of the same segment
    expect(rows[1].textContent).toContain("Amal said the Kimam integration");
    expect(rows[1].textContent).toContain("Amal Al-Otaibi said the Qimam integration");
    // the word diff: del on the original side, ins on the cleaned side
    expect(rows[1].querySelectorAll("del.dw.a").length).toBeGreaterThan(0);
    expect(rows[1].querySelectorAll("ins.dw.b").length).toBeGreaterThan(0);
    // the strip's counts come from the pair
    expect(document.querySelector(".cstrip")!.textContent).toContain("2 of 3 lines changed");
    expect(document.querySelector(".cstrip")!.textContent).toContain("3 runs on this transcript");
  });

  it("Only differences hides the unchanged rows and the choice survives a reload (A7)", async () => {
    stub(doneRoutes());
    const { unmount } = render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: "Only differences (2)" }));
    expect(document.querySelectorAll(".cgrid .crow:not(.hd)")).toHaveLength(2);
    expect(localStorage.getItem("cleanupOnlyDiff")).toBe("1");
    unmount();
    render(<CleanupPanel jobId="j1" />);
    const again = await screen.findByRole("button", { name: "Only differences (2)" });
    expect(again).toHaveAttribute("aria-pressed", "true");
  });

  it("clicking a row highlights both cells and seeks to that line", async () => {
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    const rows = document.querySelectorAll<HTMLElement>(".cgrid .crow:not(.hd)");
    fireEvent.click(rows[1]);
    expect(rows[1].className).toContain("on");
    expect(rows[1].querySelectorAll('[role="cell"]')).toHaveLength(3);
    expect(within(rows[1]).getByRole("button", { name: "Play from 00:06" })).toBeInTheDocument();
  });

  it("per-side Copy and Download take the side you pick", async () => {
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    expect(screen.getByRole("button", { name: "Copy the original text" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy the cleaned text" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Download the original as .txt" })).toHaveAttribute("href", "/api/jobs/j1/export.txt?cleaned=0");
    expect(screen.getByRole("link", { name: "Download the cleaned text as .txt" })).toHaveAttribute("href", "/api/jobs/j1/export.txt?cleaned=1");
  });

  it("the ⋯ menu deletes the copy after a confirm, and the page falls back to the start block", async () => {
    let deleted = false;
    const f = stub({
      "GET /api/jobs/j1": () => json(deleted ? job({ segments_cleaned: null, cleanup: null }) : job({ segments_cleaned: CLEANED, cleanup: CLEANUP })),
      "GET /api/jobs/j1/cleanup": () => json({ runs: RUNS, runs_total: 3 }),
      "DELETE /api/jobs/j1/cleanup": () => {
        deleted = true;
        return new Response(null, { status: 204 });
      },
    });
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Delete the cleaned copy/ }));
    expect(await screen.findByText("Delete the cleaned copy?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls(f, "DELETE", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(await screen.findByRole("button", { name: /Clean up transcript/ })).toBeInTheDocument();
    expect(document.querySelector(".cstrip")).toBeNull();
    expect(screen.queryByRole("button", { name: "Clean-up options" })).toBeNull();
  });

  it("the run log lists the runs, names the total, and closes on Escape", async () => {
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(await screen.findByRole("button", { name: "3 runs on this transcript" }));
    const log = await screen.findByRole("dialog", { name: "Clean-up runs on this transcript" });
    expect(within(log).getByText("Runs on this transcript")).toBeInTheDocument();
    expect(within(log).getByText("kept · 2 lines")).toBeInTheDocument();
    expect(within(log).getAllByRole("row")).toHaveLength(3);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Clean-up runs on this transcript" })).toBeNull();
  });
});

describe("change 46d/46g: stale copies", () => {
  it("edits: one sentence, and the edited line is marked on the original side", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, status: "stale", stale_reason: "edits", lines_edited: 3, edited_idx: [1] } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText("3 lines edited since this clean-up.")).toBeInTheDocument();
    expect(screen.getByText(/The original keeps your edits; this copy is out of date\./)).toBeInTheDocument();
    const edited = document.querySelectorAll(".cgrid .crow.edited");
    expect(edited).toHaveLength(1);
    expect(edited[0].textContent).toContain("Amal said the Kimam integration");
    expect(within(edited[0] as HTMLElement).getByText("edited")).toBeInTheDocument();
  });

  it("hidden lines: its own sentence, no marks", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, status: "stale", stale_reason: "filter", stale_count: 2 } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText("2 hidden lines were shown after this clean-up.")).toBeInTheDocument();
    expect(screen.getByText(/The cleaned text doesn't cover them\./)).toBeInTheDocument();
    expect(document.querySelectorAll(".crow.edited")).toHaveLength(0);
  });

  it("a swapped transcript replaces the grid with the banner (46g)", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(
            job({
              segments_cleaned: CLEANED,
              cleanup: { ...CLEANUP, status: "stale", stale_reason: "transcript", copy: { ...COPY, transcript_model: "large-v3" } },
            }),
          ),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText("The transcript was replaced after this clean-up.")).toBeInTheDocument();
    expect(screen.getByText(/written from the previous transcript \(large-v3\) by Built-in · Qwen3.5-2B/)).toBeInTheDocument();
    expect(document.querySelector(".cgrid")).toBeNull();
    expect(screen.getByRole("button", { name: /Clean up again/ })).toBeInTheDocument();
  });
});

describe("change 46e/46f: watching, stopping and failing", () => {
  const running = (over: object = {}) =>
    job({
      segments_cleaned: CLEANED,
      cleanup: { ...CLEANUP, status: "running", progress: 0.43, batches_done: 3, provider: "lmstudio", model: "qwen2.5-7b", ...over },
    });

  it("running: the progress names the run's model, and Stop keeps the copy", async () => {
    const f = stub(
      doneRoutes({
        "GET /api/jobs/j1": () => json(running()),
        // the run log carries the run in flight, which is where the trigger reads its model from (#46f: the
        // copy's own provider/model are not rewritten by a re-run)
        "GET /api/jobs/j1/cleanup": () =>
          json({
            runs: [
              { ...RUNS[0], id: "r4", status: "running", source: "lmstudio", model: "qwen2.5-7b", model_label: "qwen2.5-7b", finished_at: null, lines_changed: 0 },
              ...RUNS,
            ],
            runs_total: 4,
          }),
        "POST /api/jobs/j1/cleanup/cancel": () => json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, status: "done", copy: COPY } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText(/Cleaning up with LM Studio · qwen2\.5-7b…/)).toBeInTheDocument();
    expect(screen.getByText("3 of 7 batches")).toBeInTheDocument();
    // the previous copy stays on screen while the run is in flight
    expect(screen.getByText(/Cleaned by Built-in · Qwen3\.5-2B/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup/cancel")).toHaveLength(1));
    await waitFor(() => expect(document.querySelector(".cprog")).toBeNull());
    // a stop is not a claim on the copy: it keeps its own attribution
    expect(screen.getByText(/Cleaned by Built-in · Qwen3\.5-2B/)).toBeInTheDocument();
    expect(screen.queryByText(/Cleaning up with/)).toBeNull();
  });

  it("a re-run always confirms first, and Escape cancels back to the primary", async () => {
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: /Clean up again/ }));
    expect(await screen.findByText("The cleaned text is replaced. The original stays.")).toBeInTheDocument();
    // the safe action takes focus (the confirm is not a mouse-only step)
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("The cleaned text is replaced. The original stays.")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: /Clean up again/ }));
  });

  it("a failed re-run names the run that failed AND the model that made the copy below (46f)", async () => {
    const failed = { ...RUNS[0], id: "r4", status: "failed", source: "lmstudio", model: "qwen2.5-7b", model_label: "qwen2.5-7b", error: "Clean up failed — the original transcript is unchanged. The text model stopped answering." };
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(
            job({
              segments_cleaned: CLEANED,
              cleanup: { ...CLEANUP, status: "failed", provider: "lmstudio", model: "qwen2.5-7b", error: failed.error },
            }),
          ),
        "GET /api/jobs/j1/cleanup": () => json({ runs: [failed, ...RUNS], runs_total: 4 }),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText(/Cleaning up with LM Studio · qwen2\.5-7b failed\./)).toBeInTheDocument();
    expect(screen.getByText(/The copy below is still from Built-in · Qwen3\.5-2B\./)).toBeInTheDocument();
    // the copy's own attribution is untouched by the failed run
    expect(document.querySelector(".cstrip")!.textContent).toContain("Cleaned by Built-in · Qwen3.5-2B");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("a stopped first run has no copy: the start block, nothing claims a result", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () => json(job({ segments_cleaned: null, cleanup: { ...CLEANUP, status: "cancelled", copy: null } })),
        "GET /api/jobs/j1/cleanup": () => json({ runs: [{ ...RUNS[0], id: "r1", status: "cancelled", lines_changed: 0 }], runs_total: 1 }),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByRole("button", { name: /Clean up transcript/ })).toBeInTheDocument();
    expect(document.querySelector(".cstrip")).toBeNull();
    expect(document.querySelector(".cprog")).toBeNull();
  });

  it("a first run that failed shows the reason and the two ways forward", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(job({ segments_cleaned: null, cleanup: { ...CLEANUP, status: "failed", copy: null, provider: "builtin", model: "qwen3.5-2b", error: "Clean up failed — the original transcript is unchanged. The text model stopped answering." } })),
        "GET /api/jobs/j1/cleanup": () => json({ runs: [{ ...RUNS[0], id: "r1", status: "failed" }], runs_total: 1 }),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    // 52e2: the job card's tinted strip, lead in bold, actions on the right
    const strip = await screen.findByRole("alert");
    expect(strip).toHaveClass("cunote", "err");
    expect(strip).toHaveTextContent("Cleaning up failed: the text model stopped answering.");
    expect(strip).toHaveTextContent("The original transcript is unchanged");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change model" })).toBeInTheDocument();
    expect(document.querySelector(".cgrid")).toBeNull();
  });
});

describe("change 46c/46i: the per-run model", () => {
  const tmRoutes = (over: Record<string, Route> = {}) => ({
    ...doneRoutes(),
    "GET /api/textmodel": () => json(tmState()),
    "GET /api/textmodel/models?source=lmstudio": () =>
      json(
        probe("lmstudio", {
          available: true,
          running: true,
          models: [
            { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B", context_tokens: 32768, loaded: true },
            { id: "qwen3-4b", name: "Qwen3 4B", context_tokens: 16384, loaded: false },
          ],
        }),
      ),
    "GET /api/textmodel/models?source=ollama": () => json(probe("ollama")),
    "POST /api/jobs/j1/cleanup": () => json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, status: "running", copy: COPY } })),
    ...over,
  });

  it("the pick goes in the start body only — {source, model} — and never PUTs the setting", async () => {
    const f = stub(tmRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: /Text model for the clean-up/ }));
    fireEvent.click(await screen.findByRole("option", { name: /qwen3-4b/ }));
    // the trigger now names the pick
    expect(screen.getByRole("button", { name: /Text model for the clean-up: qwen3-4b, LM Studio/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Clean up again/ }));
    const confirm = await screen.findByText(/Clean up again with qwen3-4b\?/);
    expect(confirm).toBeInTheDocument();
    const btns = screen.getAllByRole("button", { name: "Clean up again" });
    fireEvent.click(btns[btns.length - 1]);
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });

  it("a saved Built-in is the current row and Enter keeps it (QA D1 — the shared component)", async () => {
    const BUILTIN = {
      available: true,
      band: "room",
      models: [{ key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", installed: true, size_bytes: 2 * 1024 ** 3 }],
      model: "3b",
      loaded: null,
    };
    act(() => setStateForTests({ settings: { ...SETTINGS, text_model_source: "builtin" } as unknown as Settings, builtinText: normaliseBuiltin(BUILTIN) }));
    stub(
      tmRoutes({
        "GET /api/textmodel": () => json({ ...tmState(), builtin: BUILTIN }),
        "GET /api/textmodel/models?source=lmstudio": () =>
          json(probe("lmstudio", { running: true, models: [{ id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B", context_tokens: 32768, loaded: true }] })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    const trigger = await screen.findByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ });
    fireEvent.click(trigger);
    const opts = await screen.findAllByRole("option");
    // the saved Built-in is the one marked current (the row matches on its card key, not its label)
    expect(opts.filter((o) => o.getAttribute("aria-selected") === "true")).toHaveLength(1);
    const selected = opts.find((o) => o.getAttribute("aria-selected") === "true")!;
    expect(selected).toHaveTextContent("qwen2.5-3b-instruct");
    // Enter with the saved pick keeps Built-in rather than silently switching source
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Search models" }), { key: "Enter" });
    expect(screen.getByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ })).toBeInTheDocument();
  });

  it("Make it my default is the only thing that writes the global Text model", async () => {
    const f = stub(tmRoutes({ "PUT /api/textmodel": () => json(tmState({ source: "lmstudio", model: "qwen3-4b" })) }));
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: /Text model for the clean-up/ }));
    fireEvent.click(await screen.findByRole("checkbox", { name: "Make it my default" }));
    fireEvent.click(await screen.findByRole("option", { name: /qwen3-4b/ }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(0);
  });

  it("search filters the groups, Enter picks the active row, and Escape closes back to the trigger", async () => {
    stub(tmRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    const trigger = screen.getByRole("button", { name: /Text model for the clean-up/ });
    fireEvent.click(trigger);
    const search = await screen.findByRole("combobox", { name: "Search models" });
    fireEvent.change(search, { target: { value: "qwen3" } });
    expect(screen.getAllByRole("option")).toHaveLength(1);
    // the LM Studio group is gone with its non-matching row; the matching row keeps its group header
    expect(screen.queryByText("Ollama")).toBeNull();
    expect(screen.getByText("LM Studio")).toBeInTheDocument();
    fireEvent.keyDown(search, { key: "Enter" });
    expect(screen.getByRole("button", { name: /Text model for the clean-up: qwen3-4b, LM Studio/ })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
    // Escape closes and gives focus back to the trigger
    fireEvent.click(trigger);
    const again = await screen.findByRole("combobox", { name: "Search models" });
    fireEvent.keyDown(again, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("the picker shows a source that is not running instead of an empty list", async () => {
    stub(tmRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: /Text model for the clean-up/ }));
    const dialog = await screen.findByRole("dialog", { name: "Text model for this clean-up" });
    expect(within(dialog).getByText(/Start Ollama, then/)).toBeInTheDocument();
    expect(within(dialog).getByText("Make it my default")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Close" })).toBeInTheDocument();
  });

  it("the cloud confirm names the provider and model that would receive the text", async () => {
    act(() =>
      setStateForTests({
        settings: { ...SETTINGS, text_model_source: "cloud", text_model_name: "gpt-4o-mini", text_model_provider_id: "openai" } as unknown as Settings,
        providers: [OPENAI],
      }),
    );
    const f = stub({
      "GET /api/jobs/j1": () => json(job({ segments_cleaned: null, cleanup: null })),
      "POST /api/jobs/j1/cleanup": () => json(job({ segments_cleaned: null, cleanup: { ...CLEANUP, status: "running", copy: null } })),
      "GET /api/jobs/j1/cleanup": () => json({ runs: [], runs_total: 1 }),
    });
    render(<CleanupPanel jobId="j1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Clean up transcript/ }));
    expect(await screen.findByText(/Send 3 lines \([\d,]+ characters\) to OpenAI · gpt-4o-mini\?/)).toBeInTheDocument();
    expect(screen.getByText("The text leaves this machine.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({ confirm_cloud: true });
  });
});

/**
 * Review 27 Oct (before commit): C1 — both pages build the saved pick through **one** shared `savedPick()`, so a
 * stale `text_model_provider_id` kept with a local/built-in source cannot break the row match again. W1 — a cloud
 * pick saved as "First saved provider" (`provider_id: null`) marks the row the backend would actually use. W2 — a
 * run in flight locks the picker, so `Choose a model` must not open it.
 */
describe("review 27 Oct: the saved pick, the default provider, the locked picker", () => {
  const BUILTIN = {
    available: true,
    band: "room",
    models: [{ key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", installed: true, size_bytes: 2 * 1024 ** 3 }],
    model: "3b",
    loaded: null,
  };
  const ANTHROPIC: Provider = {
    id: "anthropic",
    kind: "anthropic",
    label: "Anthropic",
    base_url: null,
    model: "claude-3-5-sonnet",
    has_key: true,
    key_hint: "sk-ant-…",
    is_default: false,
    enabled: true,
    last_test: null,
  };
  /** The pair page's own reads (job + runs) plus the picker's state and its two local probes. */
  const routes = (over: Record<string, Route> = {}) => ({
    ...doneRoutes(),
    "GET /api/textmodel": () => json({ ...tmState(), builtin: BUILTIN }),
    "GET /api/textmodel/models?source=lmstudio": () =>
      json(probe("lmstudio", { running: true, models: [{ id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B", context_tokens: 32768, loaded: true }] })),
    "GET /api/textmodel/models?source=ollama": () => json(probe("ollama")),
    ...over,
  });
  const selected = async () => (await screen.findAllByRole("option")).filter((o) => o.getAttribute("aria-selected") === "true");
  const enter = () => fireEvent.keyDown(screen.getByRole("combobox", { name: "Search models" }), { key: "Enter" });

  it("C1: a stale cloud provider_id with a saved Built-in still marks the Built-in row, and Enter keeps it", async () => {
    act(() =>
      setStateForTests({
        settings: { ...SETTINGS, text_model_source: "builtin", text_model_provider_id: "openai" } as unknown as Settings,
        builtinText: normaliseBuiltin(BUILTIN),
      }),
    );
    stub(routes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(await screen.findByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ }));
    const rows = await selected();
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("qwen2.5-3b-instruct");
    enter();
    // the pick is unchanged: still Built-in, never the first LM Studio model
    expect(screen.getByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ })).toBeInTheDocument();
  });

  it("C1: a stale cloud provider_id with a saved LM Studio model still marks that model, and Enter keeps it", async () => {
    act(() =>
      setStateForTests({
        settings: { ...SETTINGS, text_model_source: "lmstudio", text_model_name: "qwen2.5-7b-instruct", text_model_provider_id: "openai" } as unknown as Settings,
      }),
    );
    stub(routes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(await screen.findByRole("button", { name: /Text model for the clean-up: qwen2\.5-7b-instruct, LM Studio/ }));
    const rows = await selected();
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("qwen2.5-7b-instruct");
    enter();
    expect(screen.getByRole("button", { name: /Text model for the clean-up: qwen2\.5-7b-instruct, LM Studio/ })).toBeInTheDocument();
  });

  it("W1: a cloud pick with no provider_id marks the is_default provider — the one the backend would use", async () => {
    // Anthropic is first in the list; OpenAI is the default, so the ✓ must be OpenAI's row.
    act(() =>
      setStateForTests({
        settings: { ...SETTINGS, text_model_source: "cloud", text_model_name: "gpt-4o-mini", text_model_provider_id: null } as unknown as Settings,
        providers: [ANTHROPIC, OPENAI],
      }),
    );
    stub(routes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(await screen.findByRole("button", { name: /Text model for the clean-up: gpt-4o-mini, Cloud/ }));
    const rows = await selected();
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("OpenAI");
    expect(rows[0]).not.toHaveTextContent("Anthropic");
    enter();
    // Enter keeps the provider the backend would have used (no silent switch to the first in the list)
    expect(screen.getByRole("button", { name: /Text model for the clean-up: gpt-4o-mini, Cloud/ })).toBeInTheDocument();
  });

  it("W2: while a run owns the trigger, `Choose a model` does not open the locked picker", async () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(
            job({
              segments_cleaned: CLEANED,
              cleanup: { ...CLEANUP, status: "running", copy: { ...COPY, ready: false, reason: "qwen2.5-3b-instruct isn't on this machine any more." } },
            }),
          ),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    const choose = await screen.findByRole("button", { name: "Choose a model" });
    expect(screen.getByRole("button", { name: /Text model for the clean-up/ })).toBeDisabled();
    fireEvent.click(choose);
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
  });
});

describe("change 46c: Make it my default writes the right key", () => {
  it("the Built-in saves its card key as builtin_model (the shared `model` id is not its model)", () => {
    expect(defaultPatch({ source: "builtin", model: "3b" })).toEqual({ source: "builtin", builtin_model: "3b" });
  });
  it("a local source saves {source, model}; the cloud also names the provider", () => {
    expect(defaultPatch({ source: "lmstudio", model: "qwen3-4b" })).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    expect(defaultPatch({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai" })).toEqual({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai" });
  });
});

describe("change 46h: phone", () => {
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
  const phone = css.slice(css.indexOf("@media (max-width: 700px) {\n  /* 46h"));
  it("stacks the pair in the shared one-column rows", () => {
    // Compare's phone rule already turns a row into one column and shows each cell's own label.
    expect(css).toContain(".crow, .crow.hd { grid-template-columns: minmax(0, 1fr); }");
    expect(css).toContain(".crow .clab { display: inline-flex; margin-bottom: 4px; }");
    // the pair never scrolls sideways inside the card
    expect(phone).toContain(".cpair .crows { max-height: none; overflow: visible; }");
  });

  it("uses 40 px side actions and 44 px confirms (A6)", () => {
    expect(phone).toContain(".cpair .sideacts .btn { height: 40px;");
    expect(phone).toContain(".cpair .ctool .seg.sm button { flex: 1; height: 40px; }");
    expect(phone).toContain(".cpair .cunote .btn { height: 44px;");
    expect(phone).toContain(".cpair .cswap .acts .btn { flex: 1 1 auto; height: 44px; }");
  });
});

// ---------------------------------------------------------------------------------------------
// Post-QA fixes on the approved #46 build (W2/W4/W5 + S1). Each test is written to fail on the
// pre-fix behaviour: the hard-coded "isn't on this machine any more." lead, the Built-in labelled
// with `text_model_name`, the run-log copy with no rows, and "1 lines".
// ---------------------------------------------------------------------------------------------

const BUILTIN_BLOCK = {
  available: true,
  band: "room",
  reason: null,
  model: "3b",
  loaded: "text-qwen2.5-3b-q4",
  models: [
    { key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", installed: true, default: true, download: { status: "done", bytes: 0, total: null, error: null } },
    { key: "7b", id: "text-qwen2.5-7b-q4", label: "qwen2.5-7b-instruct", installed: true, download: { status: "idle", bytes: 0, total: null, error: null } },
  ],
};

describe("post-QA W2: the not-ready note states the cause the backend read", () => {
  it("uses copy.reason as the whole sentence, never the drawn 'isn't on this machine any more.'", async () => {
    const reason = "The worker isn't answering, so the built-in model can't be checked.";
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, copy: { ...COPY, ready: false, reason } } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    const note = await screen.findByRole("alert");
    expect(note.textContent).toContain(reason);
    // the cause is not "gone from this machine": that sentence would be a claim the backend never made
    expect(note.textContent).not.toContain("isn't on this machine any more");
    expect(note.textContent).not.toContain("The copy below was made with it");
    expect(within(note).getByRole("button", { name: "Choose a model" })).toBeInTheDocument();
  });

  it("keeps the drawn pair when the backend reports ready:false without a reason", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, copy: { ...COPY, ready: false, reason: null } } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    const note = await screen.findByRole("alert");
    expect(note.textContent).toContain("Qwen3.5-2B isn't on this machine any more.");
    expect(note.textContent).toContain("The copy below was made with it. Pick another model, or download it in System → Text model.");
  });
});

describe("post-QA W4: the Built-in is named by its own row, not by text_model_name", () => {
  // The live defect: `text_model_name` still held the last LM Studio model ("qwen2.5-7b-instruct").
  const staleName = { ...SETTINGS, text_model_source: "builtin", text_model_name: "qwen2.5-7b-instruct" } as unknown as Settings;
  const tm = () => json({ source: "builtin", model: "3b", builtin: BUILTIN_BLOCK, sources: [] });

  it("the header pill names the builtin row and never the local model", async () => {
    act(() => setStateForTests({ settings: staleName, providers: [], details: {} }));
    stub({ "GET /api/textmodel": tm, "GET /api/jobs/j1": () => json(job({ segments_cleaned: CLEANED, cleanup: CLEANUP })), "GET /api/jobs/j1/cleanup": () => json({ runs: RUNS, runs_total: 3 }) });
    render(<CleanupPanel jobId="j1" />);
    const pill = await screen.findByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ });
    expect(pill.textContent).toContain("Built-in");
    // the model slot is the row label; the card key "3b" is never what the page calls the model
    expect(pill.querySelector(".nm")!.textContent).toBe("qwen2.5-3b-instruct");
    expect(pill.textContent).not.toContain("qwen2.5-7b-instruct");
  });

  it("the no-copy sentence and the re-clean confirm name the same row", async () => {
    act(() => setStateForTests({ settings: staleName, providers: [], details: {} }));
    stub({ "GET /api/textmodel": tm, "GET /api/jobs/j1": () => json(job({ segments_cleaned: null, cleanup: null })) });
    render(<CleanupPanel jobId="j1" />);
    // no copy yet: "Built-in · qwen2.5-3b-instruct is selected"
    expect(await screen.findByText("Built-in · qwen2.5-3b-instruct")).toBeInTheDocument();
    expect(screen.queryByText(/qwen2\.5-7b-instruct/)).toBeNull();
  });

  it("the re-clean confirm names it too", async () => {
    act(() => setStateForTests({ settings: staleName, providers: [], details: {} }));
    stub({ "GET /api/textmodel": tm, ...doneRoutes() });
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: /Clean up again/ }));
    expect(await screen.findByText("Clean up again with qwen2.5-3b-instruct?")).toBeInTheDocument();
  });

  it("the progress line of a first Built-in run names the row, not the card key", async () => {
    act(() => setStateForTests({ settings: staleName, providers: [], details: {} }));
    stub({
      "GET /api/textmodel": tm,
      "GET /api/jobs/j1": () => json(job({ segments_cleaned: null, cleanup: null })),
      "POST /api/jobs/j1/cleanup": () =>
        json(job({ segments_cleaned: null, cleanup: { ...CLEANUP, status: "running", progress: 0.2, batches_done: 1, provider: "builtin", model: null, error: null, copy: null } })),
      "GET /api/jobs/j1/cleanup": () => json({ runs: [], runs_total: 1 }),
    });
    render(<CleanupPanel jobId="j1" />);
    fireEvent.click(await screen.findByRole("button", { name: /Clean up transcript/ }));
    // no override is sent: the saved Built-in row is the one that runs
    await waitFor(() => expect(document.querySelector(".cprog")).not.toBeNull());
    expect(document.querySelector(".cprog")!.textContent).toContain("Cleaning up with qwen2.5-3b-instruct…");
    expect(document.querySelector(".cprog")!.textContent).not.toContain("3b…");
  });
});

describe("post-QA W5 + S1: the run log is not copied before it is read", () => {
  it("Copy the run log is disabled while the read is in flight and enabled once it lands", async () => {
    let release!: (r: Response) => void;
    const pending = new Promise<Response>((res) => {
      release = res;
    });
    stub({ "GET /api/jobs/j1": () => json(job({ segments_cleaned: CLEANED, cleanup: CLEANUP })), "GET /api/jobs/j1/cleanup": () => pending });
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    expect(await screen.findByRole("menuitem", { name: /Copy the run log/ })).toBeDisabled();
    await act(async () => release(json({ runs: RUNS, runs_total: 3 })));
    await waitFor(() => expect(screen.getByRole("menuitem", { name: /Copy the run log/ })).toBeEnabled());
  });

  it("stays disabled when the run-log read failed", async () => {
    stub({
      "GET /api/jobs/j1": () => json(job({ segments_cleaned: CLEANED, cleanup: CLEANUP })),
      "GET /api/jobs/j1/cleanup": () => json({ error: "boom" }, 500),
    });
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    const item = await screen.findByRole("menuitem", { name: /Copy the run log/ });
    // let the rejected read settle, then re-assert: a header with no rows is never copied
    await act(async () => {
      await new Promise((r) => setTimeout(r, 10));
    });
    expect(item).toBeDisabled();
    expect(screen.queryByRole("button", { name: /runs? on this transcript/ })).toBeNull();
  });

  it("says 1 line edited, not 1 lines", async () => {
    stub(
      doneRoutes({
        "GET /api/jobs/j1": () =>
          json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, status: "stale", stale_reason: "edits", lines_edited: 1, edited_idx: [1] } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText("1 line edited since this clean-up.")).toBeInTheDocument();
    expect(screen.queryByText(/1 lines edited/)).toBeNull();
  });
});

/**
 * Stage A1: the per-run model pick's risk on the pair page — the same payload fields as the job page, the same
 * verbatim sentence, printed under the Model control it belongs to (never a page-wide toast).
 */
describe("stage A1: the per-run model's warning (pair page)", () => {
  const RISK = "qwen3.5-9b needs at least 12 GB VRAM — this card has 8.0 GB.";
  const risky = (o: Partial<Cleanup> = {}) => ({
    "GET /api/jobs/j1": () => json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, risk: true, warning: RISK, ...o } })),
  });

  it("prints the worker's own sentence verbatim, under the Model control", async () => {
    stub(doneRoutes(risky()));
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText(RISK)).toBeInTheDocument();
    const row = document.querySelector(".paneltools") as HTMLElement;
    const line = document.querySelector(".crisk-line")!;
    expect(line.textContent).toBe(RISK);
    // W5: the line belongs to the Model row but sits **outside** it — `.paneltools` is a 10 px-gap flex row,
    // so an always-mounted (empty) live region inside it cost a gap on every pair page. It is the row's next
    // sibling instead, which also keeps the warning directly beneath the Model row in reading order.
    expect(row.contains(line)).toBe(false);
    expect(row.nextElementSibling!.contains(line)).toBe(true);
    const picker = within(row).getByRole("button", { name: /Text model for the clean-up/ });
    expect(picker.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const region = document.querySelector(".crisk") as HTMLElement;
    expect(region).toHaveAttribute("role", "status");
    expect(region).toHaveTextContent(RISK);
  });

  it("keeps the empty live region mounted, outside the Model row, and taking no room (W5)", async () => {
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    const row = document.querySelector(".paneltools") as HTMLElement;
    const region = document.querySelector(".crisk") as HTMLElement;
    // mounted before any run fills it, so the announcement is heard when it does
    expect(region).toHaveAttribute("role", "status");
    expect(region.textContent).toBe("");
    expect(row.contains(region)).toBe(false);
    expect(row.nextElementSibling).toBe(region);
    // the row itself is unchanged: the Model control, the primary and the ⋯ menu are all still in it
    expect(within(row).getByRole("button", { name: /Text model for the clean-up/ })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /Clean up again/ })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Clean-up options" })).toBeInTheDocument();
  });

  it("shows nothing without risk — `risk: false` with a warning, or a payload with neither field", async () => {
    stub(doneRoutes(risky({ risk: false })));
    const first = render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    expect(document.querySelector(".crisk-line")).toBeNull();
    expect(screen.queryByText(RISK)).toBeNull();
    first.unmount();
    // an older payload that has not shipped the two fields at all
    stub(doneRoutes());
    render(<CleanupPanel jobId="j1" />);
    await screen.findByText(/Cleaned by/);
    expect(document.querySelector(".crisk-line")).toBeNull();
  });

  it("goes away when a fresh, safe run's payload arrives", async () => {
    stub(
      doneRoutes({
        ...risky(),
        "POST /api/jobs/j1/cleanup": () => json(job({ segments_cleaned: CLEANED, cleanup: { ...CLEANUP, risk: false, warning: null, copy: COPY } })),
      }),
    );
    render(<CleanupPanel jobId="j1" />);
    expect(await screen.findByText(RISK)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Clean up again/ }));
    const btns = await screen.findAllByRole("button", { name: "Clean up again" });
    fireEvent.click(btns[btns.length - 1]);
    await waitFor(() => expect(screen.queryByText(RISK)).toBeNull());
    expect(document.querySelector(".crisk-line")).toBeNull();
  });
});
