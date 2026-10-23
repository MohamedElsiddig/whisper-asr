import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setStateForTests } from "../api/store";
import type { Settings, TextModelProbe, TextModelSource, TextModelState } from "../api/types";
import { TextModelCard } from "../components/TextModel";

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
const NOW = new Date().toISOString();

const QWEN = { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B Instruct", context_tokens: 32768, loaded: true };
const QWEN_3B = { id: "qwen2.5-3b-instruct", name: "Qwen2.5 3B Instruct", context_tokens: 32768, loaded: false };

const sources = (o: Partial<Record<TextModelSource, boolean>> = {}): TextModelState["sources"] => [
  { id: "lmstudio", label: "LM Studio", available: true, reason: null },
  { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: o.builtin ?? false, reason: o.builtin ? null : "Built-in runs on the Mac." },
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

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ settings: null, providers: [] }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setStateForTests({ settings: null, providers: [] }));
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
    expect(screen.getByText("Loading the text model…")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("group", { name: "Text model source" })).toBeNull();
  });

  it("LM Studio detected: Ready, the base URL, Running, the model and the footnote", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(state()) });
    render(<TextModelCard />);
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(await screen.findByText("Running")).toBeInTheDocument();
    expect(screen.getByLabelText("Base URL")).toHaveValue("http://host.docker.internal:1234/v1");
    expect(screen.getByRole("button", { name: "LM Studio model: qwen2.5-7b-instruct" })).toBeInTheDocument();
    expect(screen.getByText("32k context · loaded")).toBeInTheDocument();
    expect(screen.getByText("Clean up sends the transcript lines to this model. Nothing else leaves this machine.")).toBeInTheDocument();
    // the dots are spelled out for a screen reader, never colour alone
    expect(within(seg()).getByRole("button", { name: "LM Studio, detected" })).toHaveAttribute("aria-pressed", "true");
    expect(within(seg()).getByRole("button", { name: "Ollama, not running" })).toBeInTheDocument();
    expect(within(seg()).getByRole("button", { name: "Built-in, not available on this machine" })).toBeInTheDocument();
    expect(within(seg()).getByRole("button", { name: "Cloud, not running" })).toBeInTheDocument();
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
    expect(screen.getByText("Load an instruct model in LM Studio, then Refresh.")).toBeInTheDocument();
    expect(screen.getByText("No model to test yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
  });

  it("nothing detected: Not set up, the start hint, no Test", async () => {
    stub({
      ...localProbes({ running: false, models: [], detail: "No answer from host.docker.internal:1234 — is the local server on?" }, { running: false }),
      "GET /api/textmodel": () => json(state({ model: "" })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not set up")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Nothing is running on this machine")).toBeInTheDocument());
    expect(screen.getByText(/Start LM Studio or Ollama/)).toBeInTheDocument();
    expect(screen.getByText("No text model found.")).toBeInTheDocument();
    expect(screen.getByText("Not running")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
  });

  it("Built-in on Linux: Not available here, the VRAM reason, and a way out", async () => {
    const f = stub({
      ...localProbes({ running: false }, { running: true }),
      "GET /api/textmodel": () => json(state({ source: "builtin", model: "", ready: false, sources: sources({ builtin: false }) })),
      "GET /api/textmodel/models?source=builtin": () => json(probe("builtin", { available: false, running: false, detail: "Built-in runs on the Mac." })),
      "PUT /api/textmodel": () => json(state({ source: "ollama" })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not available here")).toBeInTheDocument();
    expect(screen.getByText("Built-in runs on the Mac")).toBeInTheDocument();
    expect(screen.getByText(/Whisper already uses its VRAM/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use Ollama" }));
    await waitFor(() =>
      expect(body(f.mock.calls.find(([u, i]) => String(u) === "/api/textmodel" && (i?.method ?? "") === "PUT")![1])).toEqual({ source: "ollama" }),
    );
  });

  it("Built-in on the Mac: installed, its own footnote, Test enabled", async () => {
    stub({
      ...localProbes({ running: false }, { running: false }),
      "GET /api/textmodel": () => json(state({ source: "builtin", model: "", sources: sources({ builtin: true }) })),
      "GET /api/textmodel/models?source=builtin": () =>
        json(probe("builtin", { running: true, models: [{ id: "mlx-community/Qwen2.5-3B-Instruct-4bit", name: "Qwen2.5 3B", context_tokens: null, loaded: false }], info: { installed: true, model: "mlx-community/Qwen2.5-3B-Instruct-4bit", size_bytes: 2.1 * 1024 ** 3, runtime: "metal · mlx-lm", idle_unload_min: 5 } })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("mlx-community/Qwen2.5-3B-Instruct-4bit")).toBeInTheDocument();
    expect(screen.getByText("installed · 2.1 GB · MLX")).toBeInTheDocument();
    expect(screen.getByText("this Mac · loaded when needed")).toBeInTheDocument();
    expect(screen.getByText("Loaded when a clean-up starts and unloaded after 5 minutes idle, so it doesn't hold memory.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Test" })).toBeInTheDocument();
  });

  it("Built-in not downloaded: Not downloaded, and no dead Download button", async () => {
    stub({
      ...localProbes({ running: false }, { running: false }),
      "GET /api/textmodel": () => json(state({ source: "builtin", model: "", sources: sources({ builtin: true }) })),
      "GET /api/textmodel/models?source=builtin": () =>
        json(probe("builtin", { available: true, running: false, models: [], info: { installed: false, model: "mlx-community/Qwen2.5-3B-Instruct-4bit", path: "/Users/x/models/qwen" } })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not downloaded")).toBeInTheDocument();
    expect(screen.getByText("Not downloaded yet")).toBeInTheDocument();
    expect(screen.getByText(/not on this Mac yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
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
      "POST /api/textmodel/test": () => json({ ok: true, source: "cloud", model: "gpt-4o-mini", sec: 1.9, error: null }),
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
  });

  it("a cloud Test the backend refuses without consent asks again, then runs", async () => {
    let call = 0;
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(state({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
      "POST /api/textmodel/test": () => {
        call += 1;
        return call === 1
          ? json({ error: "Confirm sending the transcript to the cloud provider first." }, 409)
          : json({ ok: true, source: "cloud", model: "gpt-4o-mini", sec: 1.2, error: null });
      },
    });
    act(() =>
      setStateForTests({ providers: [{ id: "openai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null }] }),
    );
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    fireEvent.click(await screen.findByRole("button", { name: "Test anyway" }));
    expect(await screen.findByRole("alertdialog")).toHaveTextContent("Send a test line to OpenAI · gpt-4o-mini?");
    fireEvent.click(screen.getByRole("button", { name: "Test anyway" }));
    expect(await screen.findByText("✓ Works · 1.2 s")).toBeInTheDocument();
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
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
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
