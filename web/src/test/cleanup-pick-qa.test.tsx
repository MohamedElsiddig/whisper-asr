/**
 * QA · change 46c (owner, 27 Oct 2026) — the per-run clean-up model picker in the **toolbar**.
 *
 * Written by QA, independently of the implementation's own tests (`cleanup.test.tsx`). It proves the four
 * owner requirements and hunts for the edges the implementation's tests leave open:
 *  1. the pick travels in the start body only — exactly `{source, model}` (+`provider_id` for cloud);
 *  2. nothing writes the global Text model except `Make it my default`, once;
 *  3. cloud asks per run, only the confirmed request carries `confirm_cloud`, declining sends nothing;
 *  4. both toolbar entry points honour the pick, and a run in flight owns the trigger.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setStateForTests } from "../api/store";
import type { CleanedSegment, Cleanup, JobDetail, Segment, Settings, TextModelProbe, TextModelState } from "../api/types";
import { JobCard } from "../components/JobCard";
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

const body = (init?: RequestInit) => JSON.parse(String(init?.body));
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && ((i?.method ?? "GET").toUpperCase() === method));
/** The index of the first matching call in the whole mock, or -1 — used for ordering (PUT before POST). */
const firstIndex = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.findIndex(([u, i]) => String(u) === path && ((i?.method ?? "GET").toUpperCase() === method));

const ORIGINAL: Segment[] = [
  { idx: 0, start: 0, end: 5, text: "Okay so um this is the Q3 planning session for the Qiman Platform." },
  { idx: 1, start: 6, end: 12, text: "Amal Al-Otaibi said the Kimam integration is blocked on the API keys." },
];
const CLEANED: CleanedSegment[] = [
  { idx: 0, start: 0, end: 5, text: "Okay, so, this is the Q3 planning session for the Qiman Platform.", changed: true, changed_words: [{ was: "Okay so um", now: "Okay, so," }] },
  { idx: 1, start: 6, end: 12, text: "Amal Al-Otaibi said the Qiman integration is blocked on the API keys.", changed: true, changed_words: [{ was: "Kimam", now: "Qiman" }] },
];
const CLEANUP: Cleanup = {
  status: "done",
  progress: 1,
  batches: 7,
  batches_done: 7,
  failed_batches: 0,
  lines_changed: 2,
  words_changed: 2,
  provider: "lmstudio",
  model: "qwen2.5-7b-instruct",
  error: null,
  sec: 8.4,
  created_at: new Date().toISOString(),
  lines_edited: 0,
  mode: "original",
};
const DONE = { cleanup: CLEANUP, segments_cleaned: CLEANED };

const OPENAI = { id: "openai", kind: "openai" as const, label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
const ANTHROPIC = { id: "anthropic", kind: "anthropic" as const, label: "Anthropic", base_url: null, model: "claude-3-5-sonnet", has_key: true, key_hint: null, is_default: false, enabled: true, last_test: null };

const SOURCES = [
  { id: "lmstudio" as const, label: "LM Studio", available: true, reason: null },
  { id: "ollama" as const, label: "Ollama", available: true, reason: null },
  { id: "builtin" as const, label: "Built-in", available: true, reason: null },
  { id: "cloud" as const, label: "Cloud", available: true, reason: null },
];
const tmState = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio",
  base_url: "http://host.docker.internal:1234/v1",
  model: "qwen2.5-7b-instruct",
  provider_id: null,
  cloud_allowed: true,
  cleanup_auto: false,
  ready: true,
  reason: null,
  sources: SOURCES,
  ...o,
});
const tmProbe = (source: TextModelProbe["source"], o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source,
  available: true,
  running: false,
  models: [],
  detail: null,
  cached: false,
  fetched_at: new Date().toISOString(),
  source_kind: "local",
  ...o,
});

const GiB = 1024 ** 3;
const BUILTIN_RAW = {
  available: true,
  band: "room",
  models: [{ key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", installed: true, size_bytes: 2 * GiB }],
  model: "3b",
  loaded: null,
};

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
};
const job = (o: object = {}) => ({ ...base, ...o }) as unknown as JobDetail;

const SAVED = {
  text_model_source: "lmstudio",
  text_model_name: "qwen2.5-7b-instruct",
  text_model_provider_id: null,
  text_model_cloud_allowed: true,
} as unknown as Settings;

/** The routes every test needs: the picker's state + its two local probes, and a successful start. */
const routes = (over: Record<string, Route> = {}) => ({
  "GET /api/textmodel": () => json({ ...tmState(), builtin: BUILTIN_RAW }),
  "GET /api/textmodel/models?source=lmstudio": () =>
    json(tmProbe("lmstudio", { running: true, models: [
      { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B", context_tokens: 32768, loaded: true },
      { id: "qwen3-4b", name: "Qwen3 4B", context_tokens: 16384, loaded: false },
    ] })),
  "GET /api/textmodel/models?source=ollama": () =>
    json(tmProbe("ollama", { running: true, models: [{ id: "llama3.2:3b", name: "Llama 3.2 3B", context_tokens: 8192, loaded: null }] })),
  "POST /api/jobs/j1/cleanup": () => json(job({ cleanup: { ...CLEANUP, status: "running", progress: 0.3, batches_done: 2 } })),
  ...over,
});

const PHONE = "Text model for the clean-up";
const trigger = () => screen.getByRole("button", { name: new RegExp(PHONE) });
const openPicker = () => fireEvent.click(trigger());
const choice = async (re: RegExp) => fireEvent.click(await screen.findByRole("option", { name: re }));
const cleanupPosts = (f: ReturnType<typeof stub>) => calls(f, "POST", "/api/jobs/j1/cleanup");
const puts = (f: ReturnType<typeof stub>) => calls(f, "PUT", "/api/textmodel");

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ providers: [], settings: null, builtinText: null }));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  act(() => setStateForTests({ providers: [], settings: null, builtinText: null }));
});

// ---------------------------------------------------------------------------------------------------------
// 1. the pick is per run: it travels in the start body only
// ---------------------------------------------------------------------------------------------------------
describe("QA 46c · the pick travels in the start body only", () => {
  it("cloud: exactly {source, model, provider_id} + confirm_cloud, and the second provider is the one picked", async () => {
    act(() => setStateForTests({ settings: SAVED, providers: [OPENAI, ANTHROPIC] }));
    const f = stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    await choice(/Anthropic/);
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    // the consent names the picked provider, not the saved local one
    expect(await screen.findByText(/to Anthropic · claude-3-5-sonnet\?/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    expect(body(cleanupPosts(f)[0][1])).toEqual({
      source: "cloud",
      model: "claude-3-5-sonnet",
      provider_id: "anthropic",
      confirm_cloud: true,
    });
    expect(puts(f)).toHaveLength(0);
  });

  it("a stale cloud provider_id is never sent for a local pick", async () => {
    // the owner switched the saved source to LM Studio but the settings still carry the old cloud provider
    act(() =>
      setStateForTests({
        settings: { ...SAVED, text_model_source: "lmstudio", text_model_provider_id: "openai" } as unknown as Settings,
      }),
    );
    const f = stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    await choice(/qwen3-4b/);
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    const sent = body(cleanupPosts(f)[0][1]) as Record<string, unknown>;
    expect(sent).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    expect(sent).not.toHaveProperty("provider_id");
  });

  it("with no saved Text model at all the run still starts and sends no override", async () => {
    act(() => setStateForTests({ settings: null, builtinText: null }));
    const f = stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    expect(trigger()).toBeEnabled();
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    expect(body(cleanupPosts(f)[0][1])).toEqual({});
  });

  it("each of the four sources sends exactly its own fields, one run at a time", async () => {
    // saved = LM Studio/qwen2.5-7b-instruct; each pick below is an override, so each body must be minimal
    for (const [label, re, expected] of [
      ["LM Studio", /qwen3-4b/, { source: "lmstudio", model: "qwen3-4b" }],
      ["Ollama", /llama3\.2:3b/, { source: "ollama", model: "llama3.2:3b" }],
      ["Built-in", /qwen2\.5-3b-instruct/, { source: "builtin", model: "3b" }],
    ] as const) {
      act(() => setStateForTests({ settings: SAVED, builtinText: normaliseBuiltin(BUILTIN_RAW) }));
      const f = stub(routes());
      const view = render(<JobCard job={job()} onNew={() => {}} />);
      openPicker();
      await choice(re);
      fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
      await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
      expect(body(cleanupPosts(f)[0][1]), `${label} body`).toEqual(expected);
      expect(puts(f), `${label} wrote the default`).toHaveLength(0);
      view.unmount();
    }
  });
});

// ---------------------------------------------------------------------------------------------------------
// 2. the only write of the global Text model is `Make it my default`
// ---------------------------------------------------------------------------------------------------------
describe("QA 46c · nothing writes the global Text model except Make it my default", () => {
  it("ticking it and then closing without a choice writes nothing", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    const tick = await screen.findByRole("checkbox", { name: "Make it my default" });
    expect(tick).not.toBeChecked();
    fireEvent.click(tick);
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Search models" }), { key: "Escape" });
    await act(async () => {
      await Promise.resolve();
    });
    expect(puts(f)).toHaveLength(0);
    expect(getState().settings?.text_model_name).toBe("qwen2.5-7b-instruct");
    // and the next open starts unticked again (a fresh session, A7)
    openPicker();
    expect(await screen.findByRole("checkbox", { name: "Make it my default" })).not.toBeChecked();
  });

  it("ticked: one PUT, before the run, and the run then needs no override", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(
      routes({
        "PUT /api/textmodel": () => json(tmState({ source: "lmstudio", model: "qwen3-4b" })),
        "GET /api/settings": () => json({ ...SAVED, text_model_name: "qwen3-4b" }),
      }),
    );
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Make it my default" }));
    await choice(/qwen3-4b/);
    await waitFor(() => expect(puts(f)).toHaveLength(1));
    expect(body(puts(f)[0][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    expect(cleanupPosts(f)).toHaveLength(0);
    await waitFor(() => expect(getState().settings?.text_model_name).toBe("qwen3-4b"));
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    expect(body(cleanupPosts(f)[0][1])).toEqual({});
    // still exactly one write, and it happened before the POST
    expect(puts(f)).toHaveLength(1);
    expect(firstIndex(f, "PUT", "/api/textmodel")).toBeLessThan(firstIndex(f, "POST", "/api/jobs/j1/cleanup"));
  });

  it("Built-in + ticked: saves the card key as builtin_model (never the shared model id) and re-reads the block", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(routes({ "PUT /api/textmodel": () => json({ ...tmState({ source: "builtin" }), builtin: BUILTIN_RAW }) }));
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Make it my default" }));
    await choice(/qwen2\.5-3b-instruct/);
    await waitFor(() => expect(puts(f)).toHaveLength(1));
    const sent = body(puts(f)[0][1]) as Record<string, unknown>;
    expect(sent).toEqual({ source: "builtin", builtin_model: "3b" });
    expect(sent).not.toHaveProperty("model");
    // a forced re-read of the Built-in block, so the next saved pick is the new one
    const putAt = firstIndex(f, "PUT", "/api/textmodel");
    const afterPut = f.mock.calls.slice(putAt + 1).filter(([u, i]) => String(u) === "/api/textmodel" && (i?.method ?? "GET") === "GET");
    await waitFor(() => expect(afterPut.length).toBeGreaterThanOrEqual(1));
  });

  it("a failed default write says so, and the run still uses the pick as an override", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(routes({ "PUT /api/textmodel": () => json({ detail: "the app could not save that" }, 500) }));
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Make it my default" }));
    await choice(/qwen3-4b/);
    expect(await screen.findByText(/Couldn't save that as your default/)).toBeInTheDocument();
    expect(getState().settings?.text_model_name).toBe("qwen2.5-7b-instruct");
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    expect(body(cleanupPosts(f)[0][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
  });
});

// ---------------------------------------------------------------------------------------------------------
// 3. cloud consent
// ---------------------------------------------------------------------------------------------------------
describe("QA 46c · cloud consent", () => {
  it("declining asks nothing of the server: no POST, no PUT, and the pick stays on the trigger", async () => {
    act(() => setStateForTests({ settings: SAVED, providers: [OPENAI] }));
    const f = stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    await choice(/OpenAI/);
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    expect(await screen.findByText(/to OpenAI · gpt-4o-mini\?/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(cleanupPosts(f)).toHaveLength(0);
    expect(puts(f)).toHaveLength(0);
    expect(screen.queryByText(/to OpenAI · gpt-4o-mini\?/)).toBeNull();
    expect(trigger()).toHaveAccessibleName(/Text model for the clean-up: gpt-4o-mini, Cloud/);
  });

  it("a 409 asking to confirm still recovers: the consent appears, and the retry carries confirm_cloud", async () => {
    // The stale-screen case: this page loaded when the saved source was local, the backend now says cloud.
    act(() => setStateForTests({ settings: SAVED, providers: [OPENAI] }));
    let n = 0;
    const f = stub(
      routes({
        "POST /api/jobs/j1/cleanup": () => {
          n += 1;
          if (n === 1) return json({ detail: "Confirm sending the transcript to the cloud provider first." }, 409);
          return json(job({ cleanup: { ...CLEANUP, status: "running" }, segments_cleaned: null }));
        },
      }),
    );
    render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    // the consent step appears from the 409, not from the local source check
    expect(await screen.findByRole("button", { name: "Send and clean up" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(2));
    // nothing is overridden (the saved pick is the page's local one) — only the consent rides the retry
    expect(body(cleanupPosts(f)[1][1])).toEqual({ confirm_cloud: true });
    expect(puts(f)).toHaveLength(0);
  });

  it("a saved cloud source with a local pick runs with no consent; unchanged it asks and sends no override", async () => {
    act(() =>
      setStateForTests({
        settings: { ...SAVED, text_model_source: "cloud", text_model_name: "gpt-4o-mini", text_model_provider_id: "openai" } as unknown as Settings,
        providers: [OPENAI],
      }),
    );
    const f = stub(routes({ "POST /api/jobs/j1/cleanup": () => json(job(DONE)) }));
    render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    expect(await screen.findByText(/to OpenAI · gpt-4o-mini\?/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    expect(body(cleanupPosts(f)[0][1])).toEqual({ confirm_cloud: true });
    expect(puts(f)).toHaveLength(0);

    // (b) the owner picks a local model on a cloud-saved setup: no consent step at all
    openPicker();
    await choice(/qwen3-4b/);
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Clean up again/ }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(2));
    expect(screen.queryByText(/to OpenAI/)).toBeNull();
    expect(body(cleanupPosts(f)[1][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
  });
});

// ---------------------------------------------------------------------------------------------------------
// 4. both entry points + the run in flight
// ---------------------------------------------------------------------------------------------------------
describe("QA 46c · both toolbar entry points and the run in flight", () => {
  it("⋯ → Clean up again exists with the picker beside it, and the copy's Original/Cleaned switch still works", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(routes());
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    const text = within(screen.getByRole("group", { name: "Text" }));
    expect(text.getByRole("group", { name: "Which text" })).toBeInTheDocument();
    expect(text.getByRole("button", { name: /Text model for the clean-up/ })).toBeInTheDocument();
    expect(text.getByRole("button", { name: "Clean-up options" })).toBeInTheDocument();

    // the switch still PATCHes the stored mode (regression, change 38 / D9)
    fireEvent.click(text.getByRole("button", { name: "Cleaned" }));
    await waitFor(() => expect(calls(f, "PATCH", "/api/jobs/j1")).toHaveLength(1));
    expect(body(calls(f, "PATCH", "/api/jobs/j1")[0][1])).toEqual({ cleanup_mode: "cleaned" });

    // and the picker is still there, on the same group, after the flip
    expect(within(screen.getByRole("group", { name: "Text" })).getByRole("button", { name: /Text model for the clean-up/ })).toBeInTheDocument();
  });

  it("a run in flight disables the trigger, which opens nothing, and names that run's model", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(
      routes({
        "POST /api/jobs/j1/cleanup": () =>
          json(job({ cleanup: { ...CLEANUP, status: "running", progress: 0.2, batches_done: 2, provider: "builtin", model: "3b" } })),
      }),
    );
    act(() => setStateForTests({ settings: SAVED, builtinText: normaliseBuiltin(BUILTIN_RAW) }));
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    await choice(/qwen2\.5-3b-instruct/);
    fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
    await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
    const t = await screen.findByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ });
    expect(t).toBeDisabled();
    fireEvent.click(t);
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
    expect(screen.getByRole("button", { name: /Cleaning up/ })).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------------------------------------
// The three defects QA found on 2026-10-27 — FIXED the same day. They are kept as regression guards: each one
// would have caught the defect, so none of them may be allowed to fail again.
// ---------------------------------------------------------------------------------------------------------
describe("QA 46c · the three defects (fixed) stay fixed", () => {
  it(
    "a saved Built-in is the current row, and one Enter keeps Built-in instead of switching to LM Studio (D1)",
    async () => {
      // settings say Built-in; the trigger correctly prints the Built-in's row label
      act(() =>
        setStateForTests({
          settings: { ...SAVED, text_model_source: "builtin" } as unknown as Settings,
          builtinText: normaliseBuiltin(BUILTIN_RAW),
        }),
      );
      const f = stub(routes());
      render(<JobCard job={job()} onNew={() => {}} />);
      openPicker();
      const opts = await screen.findAllByRole("option");
      // the current model must be the one marked as selected
      expect(opts.filter((o) => o.getAttribute("aria-selected") === "true")).toHaveLength(1);
      // and Enter must not pick a different source
      fireEvent.keyDown(screen.getByRole("combobox", { name: "Search models" }), { key: "Enter" });
      expect(trigger()).toHaveAccessibleName(/Built-in/);
      fireEvent.click(screen.getByRole("button", { name: "Clean up transcript" }));
      await waitFor(() => expect(cleanupPosts(f)).toHaveLength(1));
      expect(body(cleanupPosts(f)[0][1])).not.toHaveProperty("model", "qwen2.5-7b-instruct");
    },
  );

  it("with no saved Text model the trigger reads a neutral `Text model · choose…` (D2)", () => {
    act(() => setStateForTests({ settings: null, builtinText: null }));
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    // nothing is configured, so the control must not claim LM Studio
    expect(trigger()).toHaveAccessibleName(/none, Text model/);
    expect(trigger()).toHaveTextContent("Text model·choose…");
  });

  it("Escape closes from the footer, not only from the search field (D3)", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    const tick = await screen.findByRole("checkbox", { name: "Make it my default" });
    fireEvent.click(tick);
    fireEvent.keyDown(tick, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
  });

  it("Escape from the Refresh button closes too, and focus goes back to the trigger", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    const refresh = await screen.findByRole("button", { name: /Refresh/ });
    fireEvent.keyDown(refresh, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
    expect(document.activeElement).toBe(trigger());
  });

  it("Tab stays inside the popover, and an outside click gives focus back to the trigger (D3)", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    openPicker();
    const dialog = await screen.findByRole("dialog", { name: "Text model for this clean-up" });
    const refresh = within(dialog).getByRole("button", { name: /Refresh/ });
    const closeBtn = within(dialog).getByRole("button", { name: "Close" });
    refresh.focus();
    // the last stop wraps to the first instead of escaping into the toolbar
    fireEvent.keyDown(refresh, { key: "Tab" });
    expect(document.activeElement).toBe(closeBtn);
    // Shift+Tab from the first stop wraps to the last
    fireEvent.keyDown(closeBtn, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(refresh);
    // a click elsewhere closes and hands focus back
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("dialog", { name: "Text model for this clean-up" })).toBeNull();
    expect(document.activeElement).toBe(trigger());
  });
});
