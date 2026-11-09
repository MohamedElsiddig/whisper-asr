import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setStateForTests } from "../api/store";
import type { Health, Settings, TextModelProbe, TextModelSource, TextModelState } from "../api/types";
import { TextModelCard } from "../components/TextModel";
import { SectionLayout, TileReportProvider } from "../components/SystemLayout";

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
const NOW = new Date().toISOString();

const QWEN = { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B Instruct", context_tokens: 32768, loaded: true };
const QWEN_3B = { id: "qwen2.5-3b-instruct", name: "Qwen2.5 3B Instruct", context_tokens: 32768, loaded: false };

const sources = (o: Partial<Record<TextModelSource, boolean>> = {}): TextModelState["sources"] => [
  { id: "lmstudio", label: "LM Studio", available: true, reason: null },
  { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: o.builtin ?? false, reason: o.builtin ? null : "Not available here." },
  { id: "cloud", label: "Cloud", available: o.cloud ?? true, reason: o.cloud === false ? "No cloud provider with an API key is saved (System → Providers)." : null },
];

const state = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio",
  base_url: "http://host.docker.internal:1234/v1",
  model: "qwen2.5-7b-instruct",
  provider_id: null,
  cloud_allowed: false,
  cleanup_auto: false,
  ready: true,
  reason: null,
  sources: sources(),
  ...o,
});

const probe = (src: TextModelSource, o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source: src,
  available: true,
  running: true,
  models: src === "lmstudio" ? [QWEN, QWEN_3B] : [],
  detail: null,
  cached: false,
  fetched_at: NOW,
  source_kind: src === "builtin" ? "worker" : src === "cloud" ? "provider" : "local",
  base_url: src === "lmstudio" || src === "ollama" ? `http://host.docker.internal:${src === "lmstudio" ? 1234 : 11434}/v1` : undefined,
  ...o,
});

/** The probe every card asks for on mount (both local dots), plus the selected source when it is Built-in. */
const localProbes = (lm: Partial<TextModelProbe> = {}, ol: Partial<TextModelProbe> = {}) => ({
  "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio", lm)),
  "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false, models: [], ...ol })),
});

/** #54: the worker row the card reads for "is the worker online" (and its Whisper figure). */
const health = (w: Partial<Health["worker"]> = {}, extra: Partial<Health> = {}): Health =>
  ({
    status: "healthy",
    error: null,
    worker: { online: true, model_loaded: true, model_path: "/m", model_id: "large-v3-turbo", ...w },
    ...extra,
  }) as unknown as Health;

/** `GET /api/textmodel` as the backend answers it: the card's state plus the worker's `builtin` block. */
const card = (o: Partial<TextModelState> = {}, builtin: Record<string, unknown> | null = null) => ({
  ...state(o),
  ...(builtin ? { builtin } : {}),
});
/** Whisper's resident cost on the worker, as the Built-in block reports it (1536 MB → "1.5 GB"). */
const WHISPER_1536 = { whisper_mb: 1536, whisper_worst_mb: 2944 };
const LM_OLD = { supported: false, loaded: null, model: null };
const LM_NEW = { supported: true, loaded: true, model: "qwen2.5-7b-instruct" };
const LM_FOOT =
  "Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the transcript lines go to that machine.";
const LM_FOOT_OLD = "Only the transcript lines go to that machine.";
const LM_FOOT_GENERIC = "Clean up sends the transcript lines to this model. Nothing else leaves this machine.";
/** #54: an unanswered probe — `supported` is reported, but not as `true`. */
const LM_UNKNOWN = { supported: null, loaded: null, model: null };
const OLD_TITLE = "LM Studio 0.4.0 or later is needed";
const OLD_BODY =
  "This LM Studio is older than 0.4.0, so the app can't load or unload the model through its API — clean-ups still work as before. Update LM Studio, or keep the model loaded yourself.";
const UNLOAD_LABEL = "Unload Whisper while cleaning up";
const GPU = "GPU sharing";
/** GS-7: the GPU sharing block's two reads (the shared base's own API; never a model call). */
const gpuState = (o: Record<string, unknown> = {}) => ({
  policy: "smart",
  may_unload: [],
  worker: "auto",
  margin_mb: 600,
  min_resident_sec: 10,
  source: "lmstudio",
  applies: true,
  domain: { worker_id: "w1", worker_name: "This Mac", lm_base_url: "http://host.docker.internal:1234/v1", lm_host: "host.docker.internal:1234", shared: true, why: "same machine" },
  memory: { kind: "unified", total_mb: 49152, free_mb: 31744 },
  footprints: [],
  events: [],
  ...o,
});
const gpuRoutes = (o: Record<string, unknown> = {}) => ({
  "GET /api/gpu-share": () => json(gpuState(o)),
  "GET /api/gpu-share/lmstudio": () => json([]),
});

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ settings: null, providers: [], health: null }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setStateForTests({ settings: null, providers: [], health: null }));
});

const seg = () => screen.getByRole("group", { name: "Text model source" });

describe("change 37: Text model card", () => {
  it("loads the choice only, and probes the two local sources — never the cloud", async () => {
    const f = stub({ ...localProbes(), "GET /api/textmodel": () => json(state()) });
    render(<TextModelCard />);
    await screen.findByText("Ready");
    const urls = f.mock.calls.map(([u]) => String(u));
    expect(urls).toContain("/api/textmodel");
    expect(urls).toContain("/api/textmodel/models?source=lmstudio");
    expect(urls).toContain("/api/textmodel/models?source=ollama");
    expect(urls.some((u) => u.includes("source=cloud"))).toBe(false);
    expect(urls.some((u) => u.includes("/test"))).toBe(false);
  });

  it("shows its own loading state before anything else", () => {
    stub({ "GET /api/textmodel": () => new Promise<Response>(() => {}) });
    render(<TextModelCard />);
    // #71-11: fixed-height skeleton rows, announced busy
    expect(screen.getByText("Loading the text model…").closest(".sysskel")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("group", { name: "Text model source" })).toBeNull();
  });

  it("LM Studio detected: Ready, the base URL, Running, the model and the footnote", async () => {
    stub({ ...localProbes({ residency: LM_NEW }), "GET /api/textmodel": () => json(state()) });
    render(<TextModelCard />);
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toHaveValue("http://host.docker.internal:1234/v1");
    expect(screen.getByRole("button", { name: "LM Studio model: qwen2.5-7b-instruct" })).toBeInTheDocument();
    expect(screen.getByText("32k context · loaded")).toBeInTheDocument();
    expect(screen.getByText(LM_FOOT)).toBeInTheDocument();
    // the dots are spelled out for a screen reader, never colour alone
    expect(within(seg()).getByRole("button", { name: "LM Studio, detected" })).toHaveAttribute("aria-pressed", "true");
    expect(within(seg()).getByRole("button", { name: "Ollama, not running" })).toBeInTheDocument();
    expect(within(seg()).getByRole("button", { name: "Built-in, not available on this machine" })).toBeInTheDocument();
    expect(within(seg()).getByRole("button", { name: "Cloud, not running" })).toBeInTheDocument();
  });

  it("the Base URL is editable for a model on another machine, and Running follows that address", async () => {
    const LAN = "http://192.168.1.50:1234/v1";
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () =>
        json(probe("lmstudio", { running: false, models: [], base_url: LAN, detail: "No answer from 192.168.1.50:1234 — is the local server on?" })),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "PUT /api/textmodel": () => json(state({ base_url: LAN })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(
      screen.getByText("Use the LAN address if the model runs on another machine (e.g. http://192.168.1.50:1234/v1)."),
    ).toBeInTheDocument();
    const input = screen.getByLabelText("Base URL");
    fireEvent.change(input, { target: { value: LAN } });
    fireEvent.blur(input);
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ base_url: LAN });
    // the badge and the model list belong to the address that was saved
    expect(await screen.findByText("Not running")).toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toHaveValue(LAN);
    expect(f.mock.calls.some(([u, i]) => String(u) === "/api/textmodel/models?source=lmstudio&refresh=1" && (i?.method ?? "GET") === "GET")).toBe(true);
  });

  it("switching source sends only the source, so each local machine keeps its own Base URL", async () => {
    const LAN = "http://192.168.1.50:11434/v1";
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "GET /api/textmodel/models?source=ollama&refresh=1": () =>
        json(probe("ollama", { running: true, base_url: LAN, models: [{ id: "llama3.2", name: "llama3.2", context_tokens: null, loaded: false }] })),
      "PUT /api/textmodel": () => json(state({ source: "ollama", base_url: LAN, model: "llama3.2" })),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Ollama, not running" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    // no base_url in the patch: the backend keeps one saved URL per local source
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ source: "ollama" });
    await waitFor(() => expect(screen.getByLabelText("Base URL")).toHaveValue(LAN));
    expect(await screen.findByText("Running")).toBeInTheDocument();
  });

  it("an LM Studio temporary-folder failure gets a friendly lead and keeps the raw error", async () => {
    const raw =
      "No answer from host.docker.internal:1234 — is the local server on? LM Studio could not create /Users/you/.lmstudio/.internal/temp/chat";
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state()),
      "POST /api/textmodel/test": () => json({ ok: false, source: "lmstudio", model: "qwen2.5-7b-instruct", sec: 0.2, error: raw }),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(
      await screen.findByText("✗ LM Studio couldn't create its temporary folder — restart LM Studio, then Test again."),
    ).toBeInTheDocument();
    // the technical detail stays available below, and as the message's title
    expect(screen.getByText(raw)).toHaveClass("tm-tech");
  });

  it("a model-list failure with LM Studio's temp path reads with the friendly lead, not the raw path", async () => {
    const raw =
      "No answer from host.docker.internal:1234 — is the local server on? LM Studio could not create /Users/you/.lmstudio/.internal/temp/models";
    let fail = false;
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () => (fail ? json({ error: raw }, 502) : json(probe("lmstudio"))),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    fail = true;
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      "✗ LM Studio couldn't create its temporary folder — restart LM Studio, then Test again.",
    );
    expect(alert).not.toHaveTextContent(".lmstudio/.internal/temp");
    // Retry asks again
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() =>
      expect(f.mock.calls.filter(([u]) => String(u) === "/api/textmodel/models?source=lmstudio&refresh=1").length).toBe(2),
    );
  });

  it("Test reports the backend's seconds, and a failure shows its own sentence", async () => {
    let call = 0;
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state()),
      "POST /api/textmodel/test": () =>
        ++call === 1
          ? json({ ok: true, source: "lmstudio", model: "qwen2.5-7b-instruct", sec: 0.8, error: null })
          : json({ ok: false, source: "lmstudio", model: "qwen2.5-7b-instruct", sec: 0.2, error: "No answer from host.docker.internal:1234 — is the local server on?" }),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(await screen.findByText("✓ Works · 0.8 s")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("✗ No answer from host.docker.internal:1234 — is the local server on?")).toBeInTheDocument();
    expect(screen.getByText("Test failed")).toBeInTheDocument();
  });

  it("LM Studio running with no model: Needs a model, no Test", async () => {
    stub({ ...localProbes({ models: [] }), "GET /api/textmodel": () => json(state({ model: "" })) });
    render(<TextModelCard />);
    expect(await screen.findByText("Needs a model")).toBeInTheDocument();
    expect(screen.getByText("No model loaded")).toBeInTheDocument();
    expect(document.querySelector(".tmnote")!.textContent).toContain(
      "No models found at http://host.docker.internal:1234/v1 — check the Base URL and press Refresh.",
    );
    expect(screen.getByText("No model to test yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
  });

  it("switching to LM Studio never carries the cloud model over as a custom id", async () => {
    const f = stub({
      "GET /api/textmodel": () => json(state({ source: "cloud", model: "deepseek-v4.1-flash", provider_id: "openai", cloud_allowed: true })),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "PUT /api/textmodel": () => json(state({ source: "lmstudio", model: "" })),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "LM Studio, detected" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    // the target's list is already known and does not contain it → cleared in the same save
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ source: "lmstudio", model: "" });
    expect(await screen.findByRole("button", { name: "LM Studio model" })).toHaveTextContent("choose a model…");
    expect(screen.queryByText(/custom id/)).toBeNull();
    expect(screen.queryByText(/deepseek-v4\.1-flash/)).toBeNull();
  });

  it("a local server that answers with no models keeps the saved model and points at the Base URL", async () => {
    const f = stub({
      ...localProbes({ models: [] }),
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () => json(probe("lmstudio", { models: [] })),
      "PUT /api/textmodel": () => json(state({ model: "" })),
    });
    render(<TextModelCard />);
    // "running, no models" is also what a typo'd Base URL looks like (root answers, /v1/models 404s), so an
    // empty list is never evidence: nothing is cleared, and the note names the address it asked.
    await waitFor(() => expect(document.querySelector(".tmnote")).not.toBeNull());
    expect(document.querySelector(".tmnote")!.textContent).toContain(
      "No models found at http://host.docker.internal:1234/v1 — check the Base URL and press Refresh.",
    );
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Refresh" })).toBeEnabled();
    expect(screen.queryByText(/custom id/)).toBeNull();
  });

  it("a cached probe never clears the saved model; a refreshed one that lists others does", async () => {
    const LAN = "http://192.168.1.50:1234/v1";
    const OTHER = [{ id: "llama3.2", name: "llama3.2", context_tokens: null, loaded: false }];
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio", { cached: true, models: OTHER })),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () => json(probe("lmstudio", { base_url: LAN, models: OTHER })),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "PUT /api/textmodel": (init) =>
        body(init).base_url ? json(state({ base_url: LAN })) : json(state({ base_url: LAN, model: "" })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    // a cached answer may predate the saved choice: it must not delete it
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
    const input = screen.getByLabelText("Base URL");
    fireEvent.change(input, { target: { value: LAN } });
    fireEvent.blur(input);
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(2));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ base_url: LAN });
    expect(body(calls(f, "PUT", "/api/textmodel")[1][1])).toEqual({ model: "" });
  });

  it("editing the Base URL re-probes and drops a model the new address does not list", async () => {
    const LAN = "http://192.168.1.50:1234/v1";
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () =>
        json(probe("lmstudio", { base_url: LAN, models: [{ id: "llama3.2", name: "llama3.2", context_tokens: null, loaded: false }] })),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "PUT /api/textmodel": (init) => (body(init).base_url ? json(state({ base_url: LAN })) : json(state({ base_url: LAN, model: "" }))),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    const input = screen.getByLabelText("Base URL");
    fireEvent.change(input, { target: { value: LAN } });
    fireEvent.blur(input);
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(2));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ base_url: LAN });
    expect(body(calls(f, "PUT", "/api/textmodel")[1][1])).toEqual({ model: "" });
    expect(f.mock.calls.some(([u]) => String(u) === "/api/textmodel/models?source=lmstudio&refresh=1")).toBe(true);
    expect(await screen.findByRole("button", { name: "LM Studio model" })).toHaveTextContent("choose a model…");
  });

  it("two overlapping saves are serialised through one chain, so the newest answer wins", async () => {
    let releaseFirst: (() => void) | null = null;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state()),
      "PUT /api/textmodel": (init) => {
        const b = body(init);
        if (!releaseFirst) {
          // the first pick stays in flight until the test lets it answer — and answers late, after the second
          return new Promise<Response>((res) => {
            releaseFirst = () => res(json(state({ model: b.model })));
          });
        }
        return json(state({ model: b.model }));
      },
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "LM Studio model: qwen2.5-7b-instruct" }));
    fireEvent.click(await screen.findByRole("option", { name: /qwen2\.5-3b-instruct/ }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    // pick again while the first save is unanswered: it queues behind it instead of racing it
    fireEvent.click(screen.getByRole("button", { name: "LM Studio model: qwen2.5-3b-instruct" }));
    fireEvent.click(await screen.findByRole("option", { name: /qwen2\.5-7b-instruct/ }));
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1);
    releaseFirst!();
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(2));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ model: "qwen2.5-3b-instruct" });
    expect(body(calls(f, "PUT", "/api/textmodel")[1][1])).toEqual({ model: "qwen2.5-7b-instruct" });
    // the late answer of the superseded save never puts its model back, and `busy` cleared with the newest
    await waitFor(() => expect(screen.getByRole("button", { name: "LM Studio model: qwen2.5-7b-instruct" })).toBeInTheDocument());
    expect(screen.queryByText(/Couldn't save the text model/)).toBeNull();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeEnabled();
  });

  it("a failed Base URL save keeps the typed draft so the owner can fix it", async () => {
    const LAN = "http://192.168.1.50:1234/v1";
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state()),
      "PUT /api/textmodel": () => json({ error: "base_url must be a URL" }, 422),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    const input = screen.getByLabelText("Base URL");
    fireEvent.change(input, { target: { value: LAN } });
    fireEvent.blur(input);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't save the text model.");
    // the address stays in the field instead of snapping back to the saved one
    expect(screen.getByLabelText("Base URL")).toHaveValue(LAN);
    expect(screen.getByLabelText("Base URL")).toHaveAttribute("aria-invalid", "true");
    // and the probe for the address that is still saved comes back
    expect(screen.getByText("Running")).toBeInTheDocument();
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1);
  });

  it("a second Base URL edit made while the first is saving is queued, not dropped", async () => {
    const FIRST = "http://192.168.1.50:1234/v1";
    const SECOND = "http://192.168.1.60:1234/v1";
    let releaseFirst: (() => void) | null = null;
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () =>
        json(probe("lmstudio", { running: false, models: [], detail: "No answer from 192.168.1.60:1234 — is the local server on?" })),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "PUT /api/textmodel": (init) => {
        const b = body(init);
        if (b.base_url === FIRST && !releaseFirst) {
          return new Promise<Response>((res) => {
            releaseFirst = () => res(json(state({ base_url: FIRST })));
          });
        }
        return json(state({ base_url: b.base_url ?? FIRST }));
      },
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    const input = screen.getByLabelText("Base URL");
    fireEvent.change(input, { target: { value: FIRST } });
    fireEvent.blur(input);
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    // edit again while the first save is unanswered: this edit must not be swallowed
    fireEvent.change(input, { target: { value: SECOND } });
    fireEvent.blur(input);
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1);
    releaseFirst!();
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(2));
    expect(body(calls(f, "PUT", "/api/textmodel")[1][1])).toEqual({ base_url: SECOND });
    await waitFor(() => expect(screen.getByLabelText("Base URL")).toHaveValue(SECOND));
  });

  it("nothing detected: Not set up, the start hint, no Test", async () => {
    stub({
      ...localProbes({ running: false, models: [], detail: "No answer from host.docker.internal:1234 — is the local server on?" }, { running: false }),
      "GET /api/textmodel": () => json(state({ model: "" })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not set up")).toBeInTheDocument();
    // #71-11: the one empty pattern, with the way out
    await waitFor(() => expect(screen.getByRole("heading", { name: "No text model running" })).toBeInTheDocument());
    expect(screen.getByText("Start LM Studio or Ollama, or use the built-in model.")).toBeInTheDocument();
    // no built-in on this machine: no way out offered that leads nowhere
    expect(screen.queryByRole("button", { name: "Use built-in" })).toBeNull();
    expect(screen.getByText("No text model found.")).toBeInTheDocument();
    expect(screen.getByText("Not running")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
  });

  it("#71-9 tile: the header pill's tone and word, and the selected source", async () => {
    stub({
      ...localProbes({ running: false, models: [] }, { running: false }),
      "GET /api/textmodel": () => json(state({ model: "" })),
    });
    render(
      <TileReportProvider>
        <SectionLayout tab="text" value="text-model" onSelect={() => {}} sections={[{ id: "text-model", content: <TextModelCard /> }]} />
      </TileReportProvider>,
    );
    const tile = () => document.querySelector(".sysd-t") as HTMLElement;
    await waitFor(() => expect(tile().querySelector(".schip.off")).toHaveTextContent("Not set up"));
    expect(tile()).toHaveTextContent("LM Studio");
  });

  it("#71-11 nothing running: Use built-in picks the built-in source (only where it exists)", async () => {
    const f = stub({
      ...localProbes({ running: false, models: [] }, { running: false }),
      "GET /api/textmodel": () => json(state({ model: "", sources: sources({ builtin: true }) })),
      "PUT /api/textmodel": () => json(state({ source: "builtin", model: "", sources: sources({ builtin: true }) })),
    });
    render(<TextModelCard />);
    const empty = (await screen.findByRole("heading", { name: "No text model running" })).closest(".sempty") as HTMLElement;
    fireEvent.click(within(empty).getByRole("button", { name: "Use built-in" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ source: "builtin" });
    // the Clean up line sits at the foot of the card (#71-9)
    expect(document.querySelector("#tmcard > .sysline")).toHaveTextContent("Clean up a finished recording from its Clean up tab · the original is kept.");
  });

  it("Built-in without a memory report: Not available here and a way out", async () => {
    const f = stub({
      ...localProbes({ running: false }, { running: true }),
      "GET /api/textmodel": () => json(state({ source: "builtin", model: "", ready: false, sources: sources({ builtin: false }) })),
      "PUT /api/textmodel": () => json(state({ source: "ollama" })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not available here", { selector: ".pill" })).toBeInTheDocument();
    expect(
      screen.getByText("This GPU worker does not report its memory, so the clean-up model can't be sized."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use Ollama" }));
    await waitFor(() =>
      expect(body(f.mock.calls.find(([u, i]) => String(u) === "/api/textmodel" && (i?.method ?? "") === "PUT")![1])).toEqual({ source: "ollama" }),
    );
  });

  it("Built-in on the Mac: the same bands on unified memory, MLX, the approved footnote", async () => {
    const macBuiltin = {
      available: true,
      band: "room",
      mem_kind: "unified",
      gpu_name: "Apple M4 Pro",
      total_mb: 24576,
      need_mb: 4608,
      whisper_mb: 1536,
      runtime: { name: "mlx-lm", installed: true, n_ctx: 16384, n_ctx_options: [16384] },
      n_ctx: 16384,
      context_options: [{ n_ctx: 16384, kv_mb: 600, total_mb: 3276, default: true, active: true }],
      models: [{ key: "3b", id: "3b", label: "qwen2.5-3b-instruct", size_bytes: 2.1 * 1024 ** 3, peak_mb: 3276, installed: true, download: { status: "idle", bytes: 0, total: 0, error: null } }],
      model: "3b",
      loaded: null,
      unload_whisper: false,
      unload_default: false,
    };
    stub({
      ...localProbes({ running: false }, { running: false }),
      "GET /api/textmodel": () => json({ ...state({ source: "builtin", model: "", sources: sources({ builtin: true }) }), builtin: macBuiltin }),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Apple M4 Pro")).toBeInTheDocument();
    expect(screen.getByText("24.0 GB unified memory · both models fit")).toBeInTheDocument();
    expect(screen.getByText("2.1 GB on disk · 3.2 GB when loaded · MLX")).toBeInTheDocument();
    expect(screen.getByText("Not needed — this card holds both models.")).toBeInTheDocument();
    expect(
      screen.getByText("Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Test" })).toBeInTheDocument();
  });

  it("Built-in not downloaded: Not downloaded, and Download sits at the right of the Model row", async () => {
    const swapBuiltin = {
      available: true,
      band: "swap",
      mem_kind: "vram",
      gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU",
      total_mb: 8192,
      need_mb: 4608,
      whisper_mb: 1536,
      runtime: { name: "llama.cpp", installed: true, n_ctx: 16384, n_ctx_options: [16384] },
      n_ctx: 16384,
      context_options: [{ n_ctx: 16384, kv_mb: 600, total_mb: 3276, default: true, active: true }],
      models: [{ key: "3b", id: "3b", label: "qwen2.5-3b-instruct", size_bytes: 2 * 1024 ** 3, peak_mb: 3276, installed: false, download: { status: "idle", bytes: 0, total: 0, error: null } }],
      model: "3b",
      loaded: null,
      unload_whisper: true,
      unload_default: true,
    };
    stub({
      ...localProbes({ running: false }, { running: false }),
      "GET /api/textmodel": () => json({ ...state({ source: "builtin", model: "", sources: sources({ builtin: true }) }), builtin: swapBuiltin }),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not downloaded", { selector: ".pill" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
  });

  it("Cloud off: Off, the warning, disabled provider/model, and no Test", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: false })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Off")).toBeInTheDocument();
    expect(screen.getByText("The transcript text leaves this machine")).toBeInTheDocument();
    expect(screen.getByText("Lines are sent to the provider below. Audio stays here, and the original transcript is kept.")).toBeInTheDocument();
    expect(screen.getByLabelText("Allow cloud clean-up")).not.toBeChecked();
    expect(screen.getByLabelText("Provider")).toBeDisabled();
    expect(screen.getByText("Cloud clean-up is off.")).toBeInTheDocument();
    expect(screen.getByText("Your provider key is used. Nothing is sent until you allow it here and confirm each clean-up.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
  });

  it("Cloud allowed: Ready · cloud, opted-in switch, Test, and the provider row", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
      "POST /api/textmodel/test": (init) => {
        const b = init?.body ? JSON.parse(String(init.body)) : {};
        return b.confirm_cloud
          ? json({ ok: true, source: "cloud", model: "gpt-4o-mini", sec: 1.9, error: null })
          : json({ error: "Confirm sending a test request to the cloud provider first." }, 409);
      },
    });
    act(() =>
      setStateForTests({
        providers: [{ id: "openai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: "sk-…", is_default: true, enabled: true, last_test: { ok: true, at: new Date(Date.now() - 2 * 3600e3).toISOString(), error: null } }],
      }),
    );
    render(<TextModelCard />);
    expect(await screen.findByText("Ready · cloud")).toBeInTheDocument();
    expect(screen.getByLabelText("Allow cloud clean-up")).toBeChecked();
    expect(screen.getByLabelText("Provider")).not.toBeDisabled();
    expect(screen.getByText("key saved · tested 2 h ago")).toBeInTheDocument();
    // a cloud Test sends a line to the provider: ask before it leaves the machine
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("Send a test line to OpenAI · gpt-4o-mini? The text leaves this machine.")).toBeInTheDocument();
    expect(f.mock.calls.some(([u]) => String(u) === "/api/textmodel/test")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Test anyway" }));
    expect(await screen.findByText("✓ Works · 1.9 s")).toBeInTheDocument();
    // the request itself carries the consent, not just the click
    expect(body(calls(f, "POST", "/api/textmodel/test")[0][1])).toEqual({ confirm_cloud: true });
  });

  it("a cloud Test the backend refuses without consent asks again, then runs", async () => {
    let call = 0;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
      "POST /api/textmodel/test": () => {
        call += 1;
        return call === 1
          ? json({ error: "Confirm sending a test request to the cloud provider first." }, 409)
          : json({ ok: true, source: "cloud", model: "gpt-4o-mini", sec: 1.2, error: null });
      },
    });
    act(() =>
      setStateForTests({ providers: [{ id: "openai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null }] }),
    );
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    fireEvent.click(await screen.findByRole("button", { name: "Test anyway" }));
    // The dialog is a commit, not a request, but under a starved CPU one `getByRole` pass over this card can
    // outlast Testing Library's 1 s default — same explicit budget as `CONFIRM_WAIT` in the Built-in tests.
    expect(await screen.findByRole("alertdialog", {}, { timeout: 3000 })).toHaveTextContent(
      "Send a test line to OpenAI · gpt-4o-mini?",
    );
    fireEvent.click(screen.getByRole("button", { name: "Test anyway" }));
    expect(await screen.findByText("✓ Works · 1.2 s")).toBeInTheDocument();
    // every attempt asks with consent (the backend still re-asked on the first one)
    const sent = calls(f, "POST", "/api/textmodel/test");
    expect(sent).toHaveLength(2);
    expect(sent.every(([, init]) => body(init).confirm_cloud === true)).toBe(true);
  });

  it("publishes the saved choice to Settings so the job view knows a cloud source needs a confirm", async () => {
    act(() =>
      setStateForTests({
        settings: { text_model_source: "lmstudio", text_model_name: "qwen2.5-7b-instruct", text_model_cloud_allowed: false } as unknown as Settings,
        providers: [{ id: "openai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null }],
      }),
    );
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state()),
      "PUT /api/textmodel": () => json(state({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: /^Cloud/ }));
    await waitFor(() => expect(getState().settings?.text_model_source).toBe("cloud"));
    expect(getState().settings?.text_model_cloud_allowed).toBe(true);
    expect(getState().settings?.text_model_name).toBe("gpt-4o-mini");
    expect(getState().settings?.text_model_provider_id).toBe("openai");
  });

  it("a failed save says so and offers Retry, putting the old choice back", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state()),
      "PUT /api/textmodel": () => json({ error: "source must be one of lmstudio, ollama, builtin, cloud" }, 422),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Ollama, not running" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't save the text model.");
    expect(within(alert).getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(within(seg()).getByRole("button", { name: "LM Studio, detected" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(f.mock.calls.filter(([u, i]) => String(u) === "/api/textmodel" && (i?.method ?? "") === "PUT")).toHaveLength(2));
  });

  it("a load failure offers Retry and recovers", async () => {
    let first = true;
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => {
        if (first) {
          first = false;
          return json({ error: "boom" }, 500);
        }
        return json(state());
      },
    });
    render(<TextModelCard />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't load the text model.");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Ready")).toBeInTheDocument();
  });

  it("the model picker reuses the provider picker and marks the loaded model", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(state()) });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "LM Studio model: qwen2.5-7b-instruct" }));
    const list = await screen.findByRole("listbox", { name: "LM Studio models" });
    expect(within(list).getByText("Loaded")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Search models…")).toBeInTheDocument();
  });

  it("the cloud model list is fetched only when the picker opens", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
      "GET /api/textmodel/models?source=cloud": () => json(probe("cloud", { models: [{ id: "gpt-4o-mini", name: "GPT-4o mini", context_tokens: 128000, loaded: null }], provider_id: "openai", provider_label: "OpenAI" })),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Cloud model: gpt-4o-mini" }));
    await screen.findByRole("listbox", { name: "Cloud models" });
    expect(f.mock.calls.some(([u]) => String(u) === "/api/textmodel/models?source=cloud")).toBe(true);
  });
});

/**
 * #54: LM Studio 0.4.0 can load and unload a model through its own API, so the card can promise a run-scoped
 * model — and offer the worker's Whisper offload to a model that lives on another machine. An older server
 * (its `/api/v1/*` 404s) is said plainly instead of promising something it cannot do.
 */
describe("#54: LM Studio residency", () => {
  it("0.4.0+: the footer promises the load/unload and GPU sharing replaces the old switch", async () => {
    act(() => setStateForTests({ health: health() }));
    stub({
      ...localProbes({ residency: LM_NEW }),
      ...gpuRoutes(),
      "GET /api/textmodel": () => json(card({ unload_whisper: true }, WHISPER_1536)),
    });
    render(<TextModelCard />);
    expect(await screen.findByText(LM_FOOT)).toBeInTheDocument();
    const g = await screen.findByRole("group", { name: GPU });
    expect(within(g).getByRole("button", { name: "Smart" })).toHaveAttribute("aria-pressed", "true");
    // GS-7: the #54 switch is gone (one setting, one control)
    expect(screen.queryByRole("checkbox", { name: UNLOAD_LABEL })).toBeNull();
    expect(screen.queryByText(OLD_TITLE)).toBeNull();
    expect(screen.queryByText(LM_FOOT_OLD)).toBeNull();
  });

  it("the policy writes /api/gpu-share, never the old textmodel alias", async () => {
    act(() => setStateForTests({ health: health() }));
    const f = stub({
      ...localProbes({ residency: LM_NEW }),
      ...gpuRoutes(),
      "PUT /api/gpu-share": (init) => json(gpuState({ policy: body(init).policy })),
      "GET /api/textmodel": () => json(card({ unload_whisper: true }, WHISPER_1536)),
    });
    render(<TextModelCard />);
    const g = await screen.findByRole("group", { name: GPU });
    fireEvent.click(within(g).getByRole("button", { name: "Always swap" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ policy: "always" });
    await waitFor(() => expect(within(g).getByRole("button", { name: "Always swap" })).toHaveAttribute("aria-pressed", "true"));
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });

  it("an unanswered probe promises nothing: the generic footnote, no load/unload claim", async () => {
    act(() => setStateForTests({ health: health() }));
    // Review S2: `supported: null` is "the backend did not say" — the card cannot promise an unload it has no
    // evidence for, and it is not old either, so neither the #54 line nor the 0.4.0 note appears.
    stub({
      ...localProbes({ residency: LM_UNKNOWN }),
      "GET /api/textmodel": () => json(card({ unload_whisper: true }, WHISPER_1536)),
    });
    render(<TextModelCard />);
    expect(await screen.findByText(LM_FOOT_GENERIC)).toBeInTheDocument();
    expect(screen.queryByText(LM_FOOT)).toBeNull();
    expect(screen.queryByText(OLD_TITLE)).toBeNull();
  });

  it("older than 0.4.0: the note says so, the footer shortens, and the switch is hidden", async () => {
    act(() => setStateForTests({ health: health() }));
    stub({
      ...localProbes({ residency: LM_OLD }),
      "GET /api/textmodel": () => json(card({ unload_whisper: true }, WHISPER_1536)),
    });
    render(<TextModelCard />);
    expect(await screen.findByText(OLD_TITLE)).toBeInTheDocument();
    expect(screen.getByText(OLD_BODY)).toBeInTheDocument();
    expect(screen.getByText(LM_FOOT_OLD)).toBeInTheDocument();
    expect(screen.queryByText(LM_FOOT)).toBeNull();
    expect(screen.queryByRole("group", { name: GPU })).toBeNull();
    // the note is real text directly under the Base URL / Model rows (.tmnote, the shipped shape)
    const note = document.querySelector(".tmnote")!;
    expect(note).toHaveTextContent(OLD_TITLE);
    expect(note).toHaveTextContent(OLD_BODY);
  });

  it("no switch when the server is not running, nor when the worker is offline", async () => {
    act(() => setStateForTests({ health: health() }));
    stub({
      ...localProbes({ residency: LM_NEW, running: false, models: [] }),
      "GET /api/textmodel": () => json(card({ unload_whisper: true }, WHISPER_1536)),
    });
    const first = render(<TextModelCard />);
    expect(await screen.findByText("Not running")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: UNLOAD_LABEL })).toBeNull();
    expect(screen.queryByRole("group", { name: GPU })).toBeNull();
    expect(screen.queryByText(LM_FOOT)).toBeNull();
    first.unmount();

    act(() => setStateForTests({ health: health({ online: false }, { status: "worker_offline" }) }));
    stub({
      ...localProbes({ residency: LM_NEW }),
      "GET /api/textmodel": () => json(card({ unload_whisper: true }, WHISPER_1536)),
    });
    render(<TextModelCard />);
    expect(await screen.findByText(LM_FOOT)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: UNLOAD_LABEL })).toBeNull();
    expect(screen.queryByRole("group", { name: GPU })).toBeNull();
  });

  it("Ollama, Built-in and Cloud keep their own footnote and get no LM Studio note", async () => {
    act(() =>
      setStateForTests({
        health: health(),
        providers: [{ id: "openai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: "sk-…", is_default: true, enabled: true, last_test: null }],
      }),
    );
    stub({
      ...localProbes({}, { running: true, models: [{ id: "llama3.2", name: "llama3.2", context_tokens: null, loaded: false }] }),
      "GET /api/textmodel": () => json(card({ source: "ollama", base_url: "http://host.docker.internal:11434/v1", model: "llama3.2" })),
    });
    const first = render(<TextModelCard />);
    expect(
      await screen.findByText("Clean up sends the transcript lines to this model. Nothing else leaves this machine."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: UNLOAD_LABEL })).toBeNull();
    expect(screen.queryByRole("group", { name: GPU })).toBeNull();
    expect(screen.queryByText(OLD_TITLE)).toBeNull();
    first.unmount();

    const builtinRaw = {
      available: true,
      band: "swap",
      mem_kind: "vram",
      total_mb: 8192,
      whisper_mb: 1536,
      models: [{ key: "3b", id: "3b", label: "qwen2.5-3b-instruct", size_bytes: 2 * 1024 ** 3, peak_mb: 3276, installed: true, download: { status: "idle", bytes: 0, total: 0, error: null } }],
      model: "3b",
      loaded: null,
      unload_whisper: true,
      unload_default: true,
    };
    stub({
      ...localProbes({ running: false }, { running: false }),
      "GET /api/textmodel": () => json({
        ...state({ source: "builtin", model: "", sources: sources({ builtin: true }) }),
        builtin: builtinRaw,
      }),
    });
    const second = render(<TextModelCard />);
    expect(
      await screen.findByText("Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine."),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("checkbox", { name: UNLOAD_LABEL })).toHaveLength(1); // the Built-in's own tick, once
    second.unmount();

    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
    });
    render(<TextModelCard />);
    expect(
      await screen.findByText("Your provider key is used. Nothing is sent until you allow it here and confirm each clean-up."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: UNLOAD_LABEL })).toBeNull();
    expect(screen.queryByRole("group", { name: GPU })).toBeNull();
    expect(screen.queryByText(OLD_TITLE)).toBeNull();
  });
});

describe("#69 live updates: the Text model card", () => {
  const OTHER = "http://192.168.1.70:1234/v1";
  it("69a: a Base URL being typed is kept when it changes elsewhere (the blur does not save over it); Reload shows theirs", async () => {
    let saved = state();
    const f = stub({ ...localProbes(), "GET /api/textmodel": () => json(saved) });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    const input = screen.getByLabelText("Base URL");
    input.focus();
    fireEvent.change(input, { target: { value: "http://192.168.1.50:1234/v1" } });
    saved = state({ base_url: OTHER });
    emitChange("textmodel");
    expect(await screen.findByText(/Base URL has a new value\. Save keeps your Base URL; Reload shows theirs\./)).toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toHaveValue("http://192.168.1.50:1234/v1");
    fireEvent.blur(screen.getByLabelText("Base URL"));
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: /^Reload the Base URL/ }));
    await waitFor(() => expect(screen.getByLabelText("Base URL")).toHaveValue(OTHER));
    expect(screen.getByText("Reloaded · new values shown")).toBeInTheDocument();
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });

  it("a clean card shows a model picked elsewhere", async () => {
    let saved = state();
    const f = stub({ ...localProbes(), "GET /api/textmodel": () => json(saved) });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    const before = calls(f, "GET", "/api/textmodel").length;
    saved = state({ base_url: OTHER });
    emitChange("textmodel");
    await waitFor(() => expect(screen.getByLabelText("Base URL")).toHaveValue(OTHER));
    // The card's own read, plus the store's (the top bar's resident-model pill reads the same route).
    expect(calls(f, "GET", "/api/textmodel").length).toBe(before + 2);
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
  });
});

describe("#69 review W1: the Text model card", () => {
  it("an event during a save is read once the save settles (no second event)", async () => {
    let saved = state();
    let release!: () => void;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(saved),
      "PUT /api/textmodel": (init) => new Promise<Response>((r) => (release = () => r(json(state({ base_url: body(init).base_url }))))),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Running")).toBeInTheDocument();
    const input = screen.getByLabelText("Base URL");
    fireEvent.change(input, { target: { value: "http://192.168.1.50:1234/v1" } });
    fireEvent.blur(input);
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    const n = calls(f, "GET", "/api/textmodel").length;
    saved = state({ base_url: "http://192.168.1.50:1234/v1", model: "qwen2.5-3b-instruct" });
    emitChange("textmodel");
    await new Promise((r) => setTimeout(r, 700));
    release();
    // The card's own deferred read lands after the save (the store's pill read happens at once).
    await waitFor(() => expect(calls(f, "GET", "/api/textmodel").length).toBe(n + 2));
  });
});
