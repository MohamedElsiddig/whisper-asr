import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, pollResidency, setStateForTests, stopResidencyPoll } from "../api/store";
import type { Health, TextModelProbe, TextModelSource } from "../api/types";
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
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && ((i?.method ?? "GET").toUpperCase() === method));
const NOW = new Date().toISOString();
const GiB = 1024 ** 3;

const sources = (builtin = true) => [
  { id: "lmstudio", label: "LM Studio", available: true, reason: null },
  { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: builtin, reason: builtin ? null : "Not available here." },
  { id: "cloud", label: "Cloud", available: false, reason: "No cloud provider with an API key is saved (System → Providers)." },
];

const probe = (src: TextModelSource, o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source: src,
  available: true,
  running: false,
  models: [],
  detail: null,
  cached: false,
  fetched_at: NOW,
  source_kind: "local",
  ...o,
});

const localProbes = () => ({
  "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
  "GET /api/textmodel/models?source=ollama": () => json(probe("ollama")),
});

/** One model row as the worker publishes it (the card normalises, it never recomputes). */
const model = (o: Record<string, unknown> = {}) => ({
  key: "3b",
  id: "text-qwen2.5-3b-q4",
  label: "qwen2.5-3b-instruct",
  quant: "Q4_K_M",
  size_bytes: 2 * GiB,
  disk_mb: 2048,
  peak_mb: 3212,
  need_mb: 4608,
  kv_mb: 1152,
  min_total_mb: 6144,
  installed: true,
  download: { status: "idle", bytes: 0, total: 0, error: null },
  ...o,
});

const model7b = (o: Record<string, unknown> = {}) => ({
  key: "7b",
  id: "text-qwen2.5-7b-q4",
  label: "qwen2.5-7b-instruct",
  quant: "Q4_K_M",
  size_bytes: 5 * GiB,
  peak_mb: 7230,
  need_mb: 8500,
  kv_mb: 2304,
  min_total_mb: 16384,
  installed: false,
  download: { status: "idle", bytes: 0, total: 0, error: null },
  ...o,
});

const CONTEXT = [
  { n_ctx: 8192, kv_mb: 576, total_mb: 2623, default: false, active: false },
  { n_ctx: 16384, kv_mb: 1152, total_mb: 3212, default: true, active: true },
  { n_ctx: 32768, kv_mb: 2304, total_mb: 4291, default: false, active: false },
];

const builtinRaw = (o: Record<string, unknown> = {}) => ({
  available: true,
  band: "swap",
  reason: null,
  mem_kind: "vram",
  gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU",
  total_mb: 8192,
  free_mb: 6000,
  need_mb: 4608,
  whisper_mb: 1536,
  whisper_worst_mb: 1600,
  headroom_mb: 500,
  runtime: {
    name: "llama.cpp",
    installed: true,
    error: null,
    n_ctx: 16384,
    n_ctx_options: [8192, 16384, 32768],
    max_input_chars: 31744,
    safe_batch_chars: 15104,
  },
  n_ctx: 16384,
  n_ctx_saved: 16384,
  context_options: CONTEXT,
  models: [model(), model7b()],
  model: "3b",
  loaded: null,
  evicted_whisper: false,
  unload_whisper: true,
  unload_default: true,
  risk: false,
  error: null,
  ...o,
});

/** The whole `GET /api/textmodel` answer for a Built-in card. */
const card = (b: Record<string, unknown> = builtinRaw(), o: Record<string, unknown> = {}) => ({
  source: "builtin",
  base_url: null,
  model: "",
  provider_id: null,
  cloud_allowed: false,
  cleanup_auto: false,
  ready: true,
  reason: null,
  sources: sources(),
  builtin: b,
  ...o,
});

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ settings: null, providers: [], health: null }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setStateForTests({ settings: null, providers: [], health: null }));
});

const pill = (name: string) => screen.getByText(name, { selector: ".pill" });
const tick = () => screen.getByRole("checkbox", { name: "Unload Whisper while cleaning up" });

/**
 * QA (26 Oct 2026): turning the tick off renders the confirm synchronously (`confirmOff`), so the dialog is
 * a commit, not a request — but under an artificially starved CPU a single `getByRole` pass over this card
 * can outlast Testing Library's 1 s default, and these two dialog assertions flaked in 2 of 7 full runs.
 * Only the wait is longer: what is asserted (the dialog, its exact sentence, that Cancel stored nothing) is
 * unchanged. `Use anyway` is found through the same dialog, so it gets the same budget.
 */
const CONFIRM_WAIT = { timeout: 3000 };

/**
 * Wait for the card to stop updating before touching it. The ready state arrives from a promise (outside
 * `act`), so the panel's own effects — including the one that closes an open confirm — can still be queued
 * when the test's next click fires. A starved run showed the tick back on and no dialog 3 s after both the
 * click and the longer wait, which no timeout can repair: the click has to land on a settled control.
 * One macrotask turn lets React's queued passive effects run, and `act` then flushes anything they queued.
 */
const settle = async () => {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
};

describe("change 44: Built-in panel", () => {
  it("swap card: This card row, verdict, model facts and the tick on by default", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    expect(await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU")).toBeInTheDocument();
    expect(screen.getByText("This card")).toBeInTheDocument();
    expect(screen.getByText("8.0 GB VRAM · fits if Whisper is unloaded")).toBeInTheDocument();
    expect(pill("Ready")).toBeInTheDocument();
    expect(screen.getByLabelText("Model")).toHaveValue("3b");
    expect(screen.getByText("2.0 GB on disk · 3.1 GB when loaded · llama.cpp")).toBeInTheDocument();
    expect(screen.getByText("Downloaded · not loaded")).toBeInTheDocument();
    expect(tick()).toBeChecked();
    expect(
      screen.getByText("Whisper gives back 1.5 GB while the clean-up runs; the next transcription reloads it (about 4 s)."),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine."),
    ).toBeInTheDocument();
    // the seg dot turns eligible, and Built-in needs no /models probe of its own
    expect(within(screen.getByRole("group", { name: "Text model source" })).getByRole("button", { name: "Built-in, detected" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("room card: both models fit, the tick is off and disabled with the reason", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ band: "room", total_mb: 12288, unload_whisper: false, unload_default: false }))),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("12.0 GB VRAM · both models fit")).toBeInTheDocument();
    expect(tick()).not.toBeChecked();
    expect(tick()).toBeDisabled();
    expect(screen.getByText("Not needed — this card holds both models.")).toBeInTheDocument();
  });

  it("7B is listed but disabled, with the backend's reason on the card (not only a tooltip)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              band: "room",
              total_mb: 12288,
              unload_whisper: false,
              // The app/worker disables the row and sends the sentence; the card never recomputes it (W5).
              models: [model(), model7b({ disabled_reason: "7B needs 16 GB VRAM — this card has 12.0 GB." })],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    const seven = await screen.findByRole("option", { name: "qwen2.5-7b-instruct" });
    expect(seven).toBeDisabled();
    expect(screen.getByText("7B needs 16 GB VRAM — this card has 12.0 GB.")).toBeInTheDocument();
  });

  it("a 7B row the backend allowed stays selectable even when the card looks too tight (W5)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              total_mb: 8192,
              // min_total_mb (16384) is far above total_mb, and there is no disabled_reason: the browser
              // renders the backend's decision and must not disable the row on its own arithmetic.
              models: [model(), model7b({ allowed: true })],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    expect(screen.getByRole("option", { name: "qwen2.5-7b-instruct" })).not.toBeDisabled();
    expect(screen.queryByText(/needs 16 GB/)).toBeNull();
  });

  it("Mac: the same bands on unified memory, and MLX as the runtime", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              band: "room",
              mem_kind: "unified",
              gpu_name: "Apple M4 Pro",
              total_mb: 24576,
              unload_whisper: false,
              unload_default: false,
              runtime: { ...builtinRaw().runtime, name: "mlx-lm", n_ctx: 16384 },
              models: [model({ installed: true }), model7b()],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Apple M4 Pro")).toBeInTheDocument();
    expect(screen.getByText("24.0 GB unified memory · both models fit")).toBeInTheDocument();
    expect(screen.getByText("2.0 GB on disk · 3.1 GB when loaded · MLX")).toBeInTheDocument();
    // 24 GB holds 7B: the option is selectable
    expect(screen.getByRole("option", { name: "qwen2.5-7b-instruct" })).not.toBeDisabled();
  });

  it("4 GB card: Not available on this card, the real figures and a way out — no dead model row", async () => {
    stub({
      ...localProbes(),
      // The worker publishes the same verdict as its reason; the note must not repeat it, it adds the figures.
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              band: "off",
              available: false,
              total_mb: 4096,
              gpu_name: "NVIDIA GeForce GTX 1650",
              models: [],
              reason: "4.0 GB VRAM · too small for the clean-up model",
            }),
            { ready: false },
          ),
        ),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("4.0 GB VRAM · too small for the clean-up model")).toBeInTheDocument();
    expect(pill("Not available")).toBeInTheDocument();
    expect(screen.getByText("Not available on this card")).toBeInTheDocument();
    expect(screen.getByText("The clean-up model needs 4.5 GB of VRAM; this card has 4.0 GB.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use LM Studio" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use Ollama" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Model")).toBeNull();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeInTheDocument();
  });

  it("worker reports no memory: — and the way out, never an invented figure", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(card(builtinRaw({ band: "unknown", available: false, mem_kind: null, gpu_name: null, total_mb: null, models: [] }), { ready: false })),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("—")).toBeInTheDocument();
    expect(screen.getByText("The GPU worker does not report its memory.")).toBeInTheDocument();
    expect(screen.getByText("This GPU worker does not report its memory, so the clean-up model can't be sized.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use Ollama" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Model")).toBeNull();
  });

  it("an unavailable Built-in says the backend's reason, not a cause the card guessed (S2)", async () => {
    const reason = "The worker is not answering, so Built-in has nothing to run on.";
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              band: "unknown",
              available: false,
              reason,
              mem_kind: null,
              gpu_name: null,
              total_mb: null,
              models: [],
            }),
            { ready: false },
          ),
        ),
    });
    render(<TextModelCard />);
    expect(await screen.findByText(reason)).toBeInTheDocument();
    // The generic sentence claims a cause the backend never stated: it must not replace the real one.
    expect(
      screen.queryByText("This GPU worker does not report its memory, so the clean-up model can't be sized."),
    ).toBeNull();
    expect(screen.getByRole("button", { name: "Use LM Studio" })).toBeInTheDocument();
  });

  it("no reason from the backend: the cause-free sentence is all the card may say (S2)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(builtinRaw({ band: "unknown", available: false, reason: null, mem_kind: null, gpu_name: null, total_mb: null, models: [] }), {
            ready: false,
          }),
        ),
    });
    render(<TextModelCard />);
    expect(
      await screen.findByText("This GPU worker does not report its memory, so the clean-up model can't be sized."),
    ).toBeInTheDocument();
  });

  it("a runtime that is not installed is the owner's sentence, the raw Python only in the tooltip (S1)", async () => {
    const raw = "ModuleNotFoundError: No module named 'llama_cpp'";
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(card(builtinRaw({ runtime: { ...builtinRaw().runtime, installed: false, error: raw } }))),
    });
    render(<TextModelCard />);
    const line = await screen.findByText("The worker's clean-up runtime isn't installed — rebuild the worker image.");
    expect(line).toHaveAttribute("title", raw);
    // the traceback is not the owner-facing line, and the card still shows the model row it can act on
    expect(screen.queryByText(raw)).toBeNull();
    expect(screen.getByLabelText("Model")).toBeInTheDocument();
  });

  it("any other runtime failure is shown exactly as the worker sent it (S1)", async () => {
    const raw = "llama.cpp exited with code 3 (CUDA error: an illegal memory access was encountered)";
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(card(builtinRaw({ runtime: { ...builtinRaw().runtime, installed: false, error: raw } }))),
    });
    render(<TextModelCard />);
    expect(await screen.findByText(raw)).toBeInTheDocument();
  });

  it("an older backend without the block falls back to Not available here, with links", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json({ ...card(), builtin: undefined }) });
    render(<TextModelCard />);
    expect(await screen.findByText("This GPU worker does not report its memory, so the clean-up model can't be sized.")).toBeInTheDocument();
    expect(pill("Not available here")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use LM Studio" })).toBeInTheDocument();
  });

  it("not downloaded → Download calls the route; the answer shows progress with the app's own line", async () => {
    const downloading = builtinRaw({
      unload_whisper: true,
      models: [
        model({
          installed: false,
          download: { status: "running", bytes: Math.round(0.42 * 2 * GiB), total: 2 * GiB, error: null },
        }),
        model7b(),
      ],
    });
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ models: [model({ installed: false }), model7b()] }))),
      // A route may answer with the `builtin` block alone: the card merges it and keeps its source.
      "POST /api/textmodel/builtin/download": () => json({ builtin: downloading }),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not downloaded")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    await waitFor(() => expect(calls(f, "POST", "/api/textmodel/builtin/download")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/textmodel/builtin/download")[0][1])).toEqual({ model: "3b" });
    expect(await screen.findByText("Downloading 42%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Built-in model download" })).toHaveAttribute("aria-valuenow", "42");
    expect(screen.getByText("42% · 0.8 / 2.0 GB")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    // the block-only answer did not replace the card state: still the Built-in panel, no re-read
    expect(within(screen.getByRole("group", { name: "Text model source" })).getByRole("button", { name: "Built-in, not running" })).toHaveAttribute("aria-pressed", "true");
    expect(f.mock.calls.filter(([u]) => String(u) === "/api/textmodel")).toHaveLength(1);
    // Test stays disabled until the model is installed
    expect(screen.getByRole("button", { name: "Test" })).toBeDisabled();
  });

  it("Cancel stops the download, says so, and offers Download again", async () => {
    const downloading = builtinRaw({
      models: [
        model({
          installed: false,
          download: { status: "running", bytes: Math.round(0.42 * 2 * GiB), total: 2 * GiB, error: null },
        }),
      ],
    });
    const cancelled = builtinRaw({
      models: [
        model({
          installed: false,
          download: { status: "cancelled", bytes: 100_000_000, total: 2 * GiB, error: null },
        }),
      ],
    });
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(downloading)),
      "POST /api/textmodel/builtin/download/cancel": () => json({ builtin: cancelled }),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(calls(f, "POST", "/api/textmodel/builtin/download/cancel")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/textmodel/builtin/download/cancel")[0][1])).toEqual({});
    expect(await screen.findByText("Download cancelled.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry download" })).toBeNull();
  });

  it("a worker with no download route (the Mac) never offers Download: the row keeps its state and one note says why", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              band: "room",
              mem_kind: "unified",
              gpu_name: "Apple M5 Max",
              unload_whisper: false,
              unload_default: false,
              download_supported: false,
              models: [model({ id: "mlx-community/Qwen2.5-3B-Instruct-4bit", installed: false })],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    await screen.findByText("Apple M5 Max");
    // no route → no action that could only 404, neither now nor after a failure
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Retry download" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
    // the row's normal state word, and the cause-free one-liner (the backend sent no reason)
    expect(screen.getByText("Not downloaded", { selector: ".tmst" })).toBeInTheDocument();
    expect(screen.getByText("Downloading isn't available on this worker.")).toBeInTheDocument();
    // nothing was asked of a route that does not exist
    expect(calls(f, "POST", "/api/textmodel/builtin/download")).toHaveLength(0);
  });

  it("with the model already on disk, the no-route worker shows Loaded / Downloaded · not loaded and no note", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              band: "room",
              mem_kind: "unified",
              download_supported: false,
              unload_whisper: false,
              unload_default: false,
              models: [model({ id: "mlx-community/Qwen2.5-3B-Instruct-4bit", installed: true })],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    await screen.findByText("Downloaded · not loaded", { selector: ".tmst" });
    expect(screen.queryByText("Downloading isn't available on this worker.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
  });

  it("the no-route note uses the backend's own sentence when it sends one", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              download_supported: false,
              download_reason: "This worker can't download the built-in model — copy it into its models folder.",
              models: [model({ installed: false })],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    expect(
      await screen.findByText("This worker can't download the built-in model — copy it into its models folder."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Downloading isn't available on this worker.")).toBeNull();
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
  });

  it("header Refresh re-reads the card state and never probes the built-in", async () => {
    let n = 0;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        ++n === 1
          ? json(card(builtinRaw({ models: [model({ installed: false }), model7b()] })))
          : json(card()),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not downloaded")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByText("Downloaded · not loaded")).toBeInTheDocument();
    expect(f.mock.calls.filter(([u]) => String(u) === "/api/textmodel")).toHaveLength(2);
    expect(f.mock.calls.some(([u]) => String(u).includes("source=builtin"))).toBe(false);
    expect(screen.queryByRole("button", { name: "Download" })).toBeNull();
  });

  it("a failed download shows the reason and Retry download restarts it", async () => {
    const failed = builtinRaw({
      models: [
        model({
          installed: false,
          download: { status: "failed", bytes: 200_000_000, total: 2 * GiB, error: "the file didn't match its checksum" },
        }),
      ],
    });
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(failed)),
      "POST /api/textmodel/builtin/download": () => json(card(failed)),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Download failed — the file didn't match its checksum.")).toBeInTheDocument();
    expect(pill("Download failed")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry download" }));
    await waitFor(() => expect(calls(f, "POST", "/api/textmodel/builtin/download")).toHaveLength(1));
  });

  it("turning the tick off on a swap card asks first; nothing is stored until Use anyway", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "PUT /api/textmodel": () => json(card(builtinRaw({ unload_whisper: false, risk: true }))),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await settle();
    fireEvent.click(tick());
    expect(await screen.findByRole("alertdialog", {}, CONFIRM_WAIT)).toHaveTextContent(
      'Cleaning up needs Whisper\'s 1.5 GB. With this off, a clean-up can fail with "Not enough VRAM".',
    );
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(tick()).toBeChecked();
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);

    fireEvent.click(tick());
    fireEvent.click(await screen.findByRole("button", { name: "Use anyway" }, CONFIRM_WAIT));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ unload_whisper: false });
    // accepted: the amber line stays until it is turned back on
    expect(await screen.findByText('Whisper will not be unloaded. A clean-up may fail with "Not enough VRAM".')).toBeInTheDocument();
    expect(screen.getByText("Whisper stays loaded — 1.5 GB of this card's 8.0 GB.")).toBeInTheDocument();
    expect(tick()).not.toBeChecked();
  });

  /**
   * The race behind the 2-of-7 flakes (QA 26 Oct 2026). The old effect closed the question unconditionally on
   * every run, so a run that flushed *after* the owner's click reverted `confirmOff` — the tick jumped back on
   * and the dialog either blinked away or never appeared, no matter how long the test waited. That window
   * opens whenever a card answer commits at its own time (the first GET, a poll, a save) and is worst on a
   * starved CPU. A poll that does not move the band, model or switch state must leave an open confirm exactly
   * where it is (its sentence's figures refresh in place, which is still the same question).
   *
   * The click is made in the task the card's first answer lands in, before React has flushed the panel's
   * own passive effects — the same window a starved CPU widens to seconds on the real card. Waiting for a
   * settled card first would hide the bug: a flushed effect can no longer undo anything.
   */
  it("a poll that answers with the same band/model/switch state never closes the open confirm", async () => {
    let gets = 0;
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => {
        gets += 1;
        return json(card());
      },
    });
    render(<TextModelCard />);
    // Not `findBy*`: those flush effects. This is the tick as the owner can already see it, with the panel's
    // first effect still queued behind the click.
    await new Promise((resolve) => setTimeout(resolve, 0));
    fireEvent.click(tick());
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Cleaning up needs Whisper's 1.5 GB.");
    expect(tick()).not.toBeChecked();

    // The same poll (Refresh re-reads the card): identical band, model and switch state, new object.
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(gets).toBe(2));
    await settle();
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Cleaning up needs Whisper's 1.5 GB.");
    expect(tick()).not.toBeChecked();
  });

  it("a poll that really moves the switch state closes the confirm instead of asking about stale values", async () => {
    let gets = 0;
    stub({
      ...localProbes(),
      // Another tab turned the switch off: the question is about a state that no longer exists.
      "GET /api/textmodel": () => {
        gets += 1;
        return json(gets === 1 ? card() : card(builtinRaw({ unload_whisper: false, risk: true })));
      },
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await settle();
    fireEvent.click(tick());
    expect(await screen.findByRole("alertdialog", {}, CONFIRM_WAIT)).toHaveTextContent("Cleaning up needs Whisper's 1.5 GB.");
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(gets).toBe(2));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(tick()).not.toBeChecked();
  });

  it("Turn it back on stores the enabler again", async () => {
    const off = builtinRaw({ unload_whisper: false, risk: true });
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(off)),
      "PUT /api/textmodel": () => json(card(builtinRaw({ unload_whisper: true, risk: false }))),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Turn it back on" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ unload_whisper: true });
    expect(await screen.findByText(/Whisper gives back 1.5 GB/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn it back on" })).toBeNull();
  });

  it("Whisper not resident: the swap line says so with the worker's worst case, never a dash (W4)", async () => {
    stub({
      ...localProbes(),
      // The live worker between jobs: no resident figure, but it knows Whisper's worst case.
      "GET /api/textmodel": () => json(card(builtinRaw({ whisper_mb: null, whisper_worst_mb: 2944 }))),
    });
    render(<TextModelCard />);
    expect(
      await screen.findByText("Whisper is not loaded right now; it gives back up to 2.9 GB while the clean-up runs."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/— GB/)).toBeNull();
  });

  it("Whisper not resident and the tick off: the keep line names the worst case, not a dash (W4)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(card(builtinRaw({ whisper_mb: null, whisper_worst_mb: 2944, unload_whisper: false, risk: true }))),
    });
    render(<TextModelCard />);
    expect(
      await screen.findByText("Whisper is not loaded right now; it will hold up to 2.9 GB of this card's 8.0 GB when it runs."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/— GB/)).toBeNull();
  });

  it("Whisper not resident: the confirm asks with the worst case, and the red block does too (W4)", async () => {
    const short = builtinRaw({ whisper_mb: null, whisper_worst_mb: 2944, error: "not_enough_vram", unload_whisper: true });
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(short)) });
    render(<TextModelCard />);
    expect(await screen.findByText("Whisper can hold up to 2.9 GB of this card's 8.0 GB.")).toBeInTheDocument();
    await settle();
    fireEvent.click(tick());
    expect(await screen.findByRole("alertdialog", {}, CONFIRM_WAIT)).toHaveTextContent(
      'Whisper keeps up to 2.9 GB of this card while it is loaded. With this off, a clean-up can fail with "Not enough VRAM".',
    );
    expect(screen.queryByText(/— GB/)).toBeNull();
  });

  it("a download whose size the worker does not know shows an indeterminate bar, not 0 % (S7)", async () => {
    const running = builtinRaw({
      models: [
        model({ installed: false, download: { status: "running", bytes: Math.round(0.8 * GiB), total: null, error: null } }),
        model7b(),
      ],
    });
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(running)) });
    render(<TextModelCard />);
    const bar = await screen.findByRole("progressbar", { name: "Built-in model download" });
    expect(bar).not.toHaveAttribute("aria-valuenow");
    expect(bar).toHaveAttribute("aria-valuetext", "Size unknown");
    expect(screen.getByText("0.8 GB downloaded")).toBeInTheDocument();
    expect(pill("Downloading…")).toBeInTheDocument();
  });

  it("a 401 on Download raises the sign-in banner and keeps the panel's own error line (S8)", async () => {
    act(() => setStateForTests({ authRequired: false }));
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ models: [model({ installed: false }), model7b()] }))),
      "POST /api/textmodel/builtin/download": () => json({ error: "authentication required" }, 401),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Download" }));
    await waitFor(() => expect(calls(f, "POST", "/api/textmodel/builtin/download")).toHaveLength(1));
    // Through the shared client, so the app's own banner knows too — not only this card's line.
    await waitFor(() => expect(getState().authRequired).toBe(true));
    expect(await screen.findByText("authentication required")).toBeInTheDocument();
  });

  it("the Context selector shows the measured cost per option and saves the choice (16K default)", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "PUT /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              n_ctx: 32768,
              context_options: CONTEXT.map((o) => ({ ...o, active: o.n_ctx === 32768 })),
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    const ctx = await screen.findByLabelText("Context");
    expect(ctx).toHaveValue("16384");
    expect(within(ctx).getByRole("option", { name: "8K · +0.6 GB" })).toBeInTheDocument();
    expect(within(ctx).getByRole("option", { name: "16K · +1.1 GB" })).toBeInTheDocument();
    expect(within(ctx).getByRole("option", { name: "32K · +2.3 GB" })).toBeInTheDocument();
    // 27 Oct 2026: the line names what the model runs/loads at, then what changing it does — saved is never in
    // the same clause. Nothing is resident in this fixture, so the honest word is "Loads at" (review W1).
    expect(screen.getByText("Loads at 16K. Changing the context reloads the model.")).toBeInTheDocument();
    fireEvent.change(ctx, { target: { value: "32768" } });
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ builtin_n_ctx: 32768 });
  });

  it("a saved context the worker has not applied shows what runs, and says it is pending (W2)", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              n_ctx: 16384,
              n_ctx_saved: 32768,
              context_pending: true,
              context_options: CONTEXT.map((o) => ({ ...o, active: o.n_ctx === 16384 })),
            }),
          ),
        ),
      "PUT /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              n_ctx: 16384,
              n_ctx_saved: 32768,
              context_pending: true,
              context_options: CONTEXT.map((o) => ({ ...o, active: o.n_ctx === 16384 })),
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    const ctx = await screen.findByLabelText("Context");
    // The control shows the context the worker runs, never the saved choice as if it were running.
    expect(ctx).toHaveValue("16384");
    const note = "Loads at 16K. 32K is saved and applies when the model next loads.";
    expect(screen.getByText(note)).toBeInTheDocument();
    expect(ctx).toHaveAccessibleDescription(note);
    // the saved preference is a separate sentence, and nothing claims to be running
    expect(screen.queryByText(/Running/)).toBeNull();
    expect(screen.queryByText("Changing the context reloads the model.")).toBeNull();
    // Picking the saved value again re-sends it: that is how a refused push is retried.
    fireEvent.change(ctx, { target: { value: "32768" } });
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ builtin_n_ctx: 32768 });
  });

  it("an applied context keeps the plain reload note, with no pending wording (W2)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              n_ctx: 32768,
              n_ctx_saved: 32768,
              context_pending: false,
              context_options: CONTEXT.map((o) => ({ ...o, active: o.n_ctx === 32768 })),
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    const ctx = await screen.findByLabelText("Context");
    expect(ctx).toHaveValue("32768");
    expect(screen.getByText("Loads at 32K. Changing the context reloads the model.")).toBeInTheDocument();
    expect(screen.queryByText(/is saved and applies when the model next loads/)).toBeNull();
    expect(screen.queryByText(/Running/)).toBeNull();
  });

  it("a VRAM-short card shows the red block, names Whisper's figure, and turns the tick on", async () => {
    const short = builtinRaw({ error: "not_enough_vram", unload_whisper: false, risk: true });
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(short)),
      "PUT /api/textmodel": () => json(card(builtinRaw({ unload_whisper: true, risk: false }))),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Not enough VRAM to load the clean-up model.")).toBeInTheDocument();
    expect(pill("Not enough VRAM")).toBeInTheDocument();
    expect(screen.getByText("Whisper holds 1.5 GB of this card's 8.0 GB.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Turn on Unload Whisper" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ unload_whisper: true });
    expect(await screen.findByText(/Whisper gives back 1.5 GB/)).toBeInTheDocument();
  });

  it("a 507 from Test is the card's own red block, not only the footer", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/test": () =>
        json({ ok: false, source: "builtin", model: "3b", sec: 0, error: "Not enough VRAM to load the clean-up model." }),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(await screen.findByText("Not enough VRAM to load the clean-up model.")).toBeInTheDocument();
    expect(pill("Not enough VRAM")).toBeInTheDocument();
  });

  it("Test sends {source:'builtin'} and reports the backend's seconds", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/test": () => json({ ok: true, source: "builtin", model: "3b", sec: 1.2, error: null }),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Test" }));
    expect(await screen.findByText("✓ Works · 1.2 s")).toBeInTheDocument();
    expect(body(calls(f, "POST", "/api/textmodel/test")[0][1])).toEqual({ source: "builtin" });
  });

  it("a busy GPU disables Test and says why", async () => {
    act(() =>
      setStateForTests({ health: { worker: { busy: true }, queue: { running: 0 } } as unknown as Health }),
    );
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    expect(await screen.findByRole("button", { name: "Test" })).toBeDisabled();
    expect(screen.getByText("The GPU is transcribing right now — clean up when the job finishes.")).toBeInTheDocument();
  });

  it("a refused save shows the backend's sentence in the card, not a generic banner", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ band: "room", total_mb: 12288, unload_whisper: false }))),
      "PUT /api/textmodel": () => json({ error: "7B needs 16 GB VRAM — this card has 12.0 GB." }, 409),
    });
    render(<TextModelCard />);
    fireEvent.change(await screen.findByLabelText("Context"), { target: { value: "32768" } });
    expect(await screen.findByText("7B needs 16 GB VRAM — this card has 12.0 GB.")).toBeInTheDocument();
    expect(screen.queryByText(/Couldn't save the text model/)).toBeNull();
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1);
  });

  it("opening the Built-in tab loads nothing beyond the card state: no probe, no download, no Test", async () => {
    const f = stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    const urls = f.mock.calls.map(([u]) => String(u));
    expect(urls.filter((u) => u === "/api/textmodel")).toHaveLength(1);
    expect(urls.some((u) => u.includes("source=builtin"))).toBe(false);
    expect(urls.some((u) => u.includes("/builtin/"))).toBe(false);
    expect(urls.some((u) => u.includes("/test"))).toBe(false);
  });
});

/**
 * 26 Oct 2026: the Built-in row could be Loaded with no way to release it, and installed with no way to delete
 * it. Unload keeps the files (nothing to confirm); Remove from disk asks first and says what it frees.
 */
describe("26 Oct: Unload and Remove from disk for the built-in model", () => {
  it("Loaded offers Unload, which releases the GGUF and leaves the files alone", async () => {
    let loaded: string | null = "text-qwen2.5-3b-q4";
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ loaded }))),
      "POST /api/textmodel/builtin/unload": () => {
        loaded = null;
        return json(card(builtinRaw({ loaded: null })));
      },
    });
    render(<TextModelCard />);
    await screen.findByText("Loaded", { selector: ".tmst" });
    fireEvent.click(screen.getByRole("button", { name: "Unload" }));
    await waitFor(() => expect(calls(f, "POST", "/api/textmodel/builtin/unload")).toHaveLength(1));
    expect(await screen.findByText("Unloaded — qwen2.5-3b-instruct.")).toBeInTheDocument();
    expect(await screen.findByText("Downloaded · not loaded", { selector: ".tmst" })).toBeInTheDocument();
    // Unload is reversible: no delete route is touched.
    expect(calls(f, "DELETE", "/api/textmodel/builtin/model")).toHaveLength(0);
  });

  it("installed offers Remove from disk, asks with the exact copy, then deletes that key", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw())),
      "DELETE /api/textmodel/builtin/model?model=3b": () =>
        json(card(builtinRaw({ models: [model({ installed: false }), model7b()] }))),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove from disk" }));
    const dlg = screen.getByRole("alertdialog", { name: "Remove qwen2.5-3b-instruct from disk" });
    expect(dlg).toHaveTextContent("Frees 2.0 GB. Your settings and the choice stay.");
    expect(calls(f, "DELETE", "/api/textmodel/builtin/model?model=3b")).toHaveLength(0);
    fireEvent.click(within(dlg).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls(f, "DELETE", "/api/textmodel/builtin/model?model=3b")).toHaveLength(1));
    expect(await screen.findByText("Removed — 2.0 GB freed.")).toBeInTheDocument();
    // The row flips to the Download state (the choice stays saved).
    expect(await screen.findByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk" })).toBeNull();
  });

  it("a refused Remove keeps the confirm closed and shows the worker's own sentence", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw())),
      "DELETE /api/textmodel/builtin/model?model=3b": () =>
        json({ error: "The GPU is transcribing — models can't be removed until the job finishes." }, 409),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove from disk" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Remove" }));
    expect(
      await screen.findByText("The GPU is transcribing — models can't be removed until the job finishes."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Remove from disk" })).toBeInTheDocument();
  });

  it("while a built-in download runs, Remove from disk waits and says why", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(
          card(
            builtinRaw({
              models: [model(), model7b({ download: { status: "running", bytes: 1, total: 2, error: null } })],
            }),
          ),
        ),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Wait for the download to finish.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk" })).toBeNull();
    // The installed model is still there and still not loaded — the state word stays honest.
    expect(screen.getByText("Downloaded · not loaded", { selector: ".tmst" })).toBeInTheDocument();
  });

  /**
   * 26 Oct 2026 (owner: no refresh): this card keeps its own copy of `/api/textmodel`. A transcription evicts the
   * clean-up model on the worker, so "Loaded" was wrong until the tab was reopened — the residency beat re-reads it.
   */
  it("a model the worker swapped out shows as downloaded-but-not-loaded without reopening the tab", async () => {
    let loaded: string | null = "text-qwen2.5-3b-q4";
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(builtinRaw({ loaded }))) });
    render(<TextModelCard />);
    await screen.findByText("Loaded", { selector: ".tmst" });

    // A transcription started elsewhere: the worker evicted the clean-up model for Whisper.
    loaded = null;
    act(() => pollResidency(2000));

    expect(await screen.findByText("Downloaded · not loaded", { selector: ".tmst" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unload" })).toBeNull();
    expect(screen.getByRole("button", { name: "Remove from disk" })).toBeInTheDocument();
    stopResidencyPoll();
  });
});

/**
 * 27 Oct 2026 — the owner's iPad, System → Wording: **Not downloaded** sat directly above **2.0 GB on disk**
 * (the worker's `models/text/` is empty, so `size_bytes` was the download's expected size, not a file), and the
 * Context line read "Running 16K now — 32K saved", which reads as if 32K were in force. The payload below is the
 * live answer (only the derived parts changed), so these assertions are the owner's screen.
 */
describe("27 Oct: the Wording card tells the truth about a model that is not on the card", () => {
  const LIVE = () =>
    builtinRaw({
      band: "swap",
      n_ctx: 16384,
      n_ctx_saved: 32768,
      context_pending: true,
      models: [model({ installed: false, size_bytes: 2104932768, disk_mb: null, peak_mb: 3212 })],
      loaded: null,
    });

  it("Not downloaded, 2.0 GB download, and no 'on disk' anywhere", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(LIVE())) });
    render(<TextModelCard />);
    // The header pill is the state; the Model row's only action is Download, because there is nothing to act on.
    expect(await screen.findByText("Not downloaded", { selector: ".pill" })).toBeInTheDocument();
    expect(screen.getByText(/^2\.0 GB download · 3\.1 GB when loaded · llama\.cpp$/)).toBeInTheDocument();
    expect(screen.queryByText(/on disk/)).toBeNull();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk" })).toBeNull();
  });

  it("the Context row separates what runs from what is saved, and says why", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(LIVE())) });
    render(<TextModelCard />);
    // Review W1: nothing is resident on the worker, so the figure is what it *loads* at, not what runs.
    expect(
      await screen.findByText("Loads at 16K. 32K is saved and applies when the model next loads."),
    ).toBeInTheDocument();
    // the select shows what is running, not the unapplied preference
    expect(screen.getByLabelText("Context")).toHaveValue("16384");
  });

  it("once it is installed and loaded, the same row switches to Loaded and 'on disk'", async () => {
    const installed = builtinRaw({
      loaded: "text-qwen2.5-3b-q4",
      n_ctx: 16384,
      n_ctx_saved: 16384,
      context_pending: false,
      models: [model({ installed: true, size_bytes: 2104932768, disk_mb: 2048 })],
    });
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(installed)) });
    render(<TextModelCard />);
    expect(await screen.findByText("Loaded", { selector: ".tmst" })).toBeInTheDocument();
    expect(screen.getByText("2.0 GB on disk · 3.1 GB when loaded · llama.cpp")).toBeInTheDocument();
    expect(screen.getByText("Running 16K. Changing the context reloads the model.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unload" })).toBeInTheDocument();
  });
});

/**
 * Review W2 (27 Oct 2026): the worker holds **one** clean-up model, and `builtin.loaded` names it. The card shows
 * the saved choice's row, so "Ready · loaded" and an Unload button on a row that says "Downloaded · not loaded"
 * were two different stories about the same screen: both now read this row's own residency.
 */
describe("W2: residency is per row, not 'something is loaded'", () => {
  /** 7B resident, 3B saved (and installed): the row must not claim the 7B's state. */
  const otherResident = () =>
    builtinRaw({
      loaded: "text-qwen2.5-7b-q4",
      model: "3b",
      models: [model({ installed: true, disk_mb: 2048 }), model7b({ installed: true, disk_mb: 4683 })],
    });

  it("another model resident: the pill is Ready (not Ready · loaded) and the row offers Remove, not Unload", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(otherResident())) });
    render(<TextModelCard />);
    expect(await screen.findByText("Downloaded · not loaded", { selector: ".tmst" })).toBeInTheDocument();
    expect(screen.getByText("Ready", { selector: ".pill" })).toBeInTheDocument();
    expect(screen.queryByText("Ready · loaded", { selector: ".pill" })).toBeNull();
    // Remove is safe even while the 7B is held: the worker's 409 is for a model deleting itself.
    expect(screen.getByRole("button", { name: "Remove from disk" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unload" })).toBeNull();
  });

  it("this model resident: the pill and the row agree, and Unload is the action", async () => {
    const resident = builtinRaw({ loaded: "text-qwen2.5-3b-q4", models: [model({ installed: true, disk_mb: 2048 }), model7b()] });
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card(resident)) });
    render(<TextModelCard />);
    expect(await screen.findByText("Loaded", { selector: ".tmst" })).toBeInTheDocument();
    expect(screen.getByText("Ready · loaded", { selector: ".pill" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unload" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk" })).toBeNull();
  });
});
