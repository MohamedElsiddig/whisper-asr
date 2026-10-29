import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { TextModelProbe, TextModelSource } from "../api/types";
import { TextModelCard } from "../components/TextModel";
import { BAD_REPO, FILE_URL } from "../lib/addModel";

/**
 * #49 B2 (approved 2026-10-26): the custom-model UI — the quiet `Add model…` entry, the four-step dialog,
 * and the seven row states of the spec's §4. Sample data only; the shapes are the app's live contract.
 */

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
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
const CUSTOM_KEY = "custom-qwen3-5-4b-q4-k-m-ab12cd34";
const CUSTOM_ID = "custom-qwen3-5-4b-q4-k-m-ab12cd34";
const REPO = "unsloth/Qwen3.5-4B-GGUF";
const REVISION = "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567";

const sources = () => [
  { id: "lmstudio", label: "LM Studio", available: true, reason: null },
  { id: "ollama", label: "Ollama", available: true, reason: null },
  { id: "builtin", label: "Built-in", available: true, reason: null },
  { id: "cloud", label: "Cloud", available: false, reason: null },
];

const probe = (src: TextModelSource): TextModelProbe => ({
  source: src,
  available: true,
  running: false,
  models: [],
  detail: null,
  cached: false,
  fetched_at: NOW,
  source_kind: "local",
});

const localProbes = () => ({
  "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
  "GET /api/textmodel/models?source=ollama": () => json(probe("ollama")),
});

/** The registry row the card already had (unchanged by #49). */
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

/** A custom row exactly as the app publishes it (the app sets `unverified_on_card` for every custom row). */
const customRow = (o: Record<string, unknown> = {}) => ({
  key: CUSTOM_KEY,
  id: CUSTOM_ID,
  label: "Qwen3.5-4B-Q4_K_M",
  quant: "Q4_K_M",
  size_bytes: 2.6 * GiB,
  disk_mb: 2662,
  peak_mb: 3790,
  min_total_mb: 2662,
  custom: true,
  group: "custom",
  repo: REPO,
  revision: REVISION,
  licence: "apache-2.0",
  licence_name: "Apache-2.0",
  licence_url: "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF",
  arch: "qwen35",
  context_length: 262144,
  blocked_reason: null,
  vram_estimated: true,
  vram_unknown: false,
  installed: true,
  allowed: true,
  unverified_on_card: true,
  download: { status: "idle", bytes: 0, total: 0, error: null },
  ...o,
});

const CUSTOM_BLOCK = {
  supported: true,
  used_mb: 1331,
  total_mb: 24576,
  models: 1,
  max_models: 5,
  max_file_mb: 12288,
  free_disk_mb: 90000,
  supported_architectures: ["qwen2", "qwen35"],
  warning: null,
};

const CONTEXT = [
  { n_ctx: 8192, kv_mb: 576, total_mb: 2623, default: false, active: false },
  { n_ctx: 16384, kv_mb: 1152, total_mb: 3212, default: true, active: true },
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
  runtime: { name: "llama.cpp", installed: true, error: null, n_ctx: 16384, n_ctx_options: [8192, 16384], max_input_chars: 31744, safe_batch_chars: 15104 },
  n_ctx: 16384,
  n_ctx_saved: 16384,
  context_options: CONTEXT,
  models: [model()],
  custom: CUSTOM_BLOCK,
  model: "3b",
  loaded: null,
  evicted_whisper: false,
  unload_whisper: true,
  unload_default: true,
  risk: false,
  error: null,
  ...o,
});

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

/* ------------------------------------------------------------------ the inspect answer ------------------ */

const inspectFile = (o: Record<string, unknown> = {}) => ({
  name: "Qwen3.5-4B-Q4_K_M.gguf",
  size: 2.6 * GiB,
  size_mb: 2662,
  quant: "Q4_K_M",
  arch: "qwen35",
  context: 262144,
  single: true,
  sha256: "a".repeat(64),
  header_read: true,
  id: CUSTOM_ID,
  installed: false,
  blocked_code: null,
  blocked_reason: null,
  ...o,
});

const inspectRaw = (o: Record<string, unknown> = {}) => ({
  source: "hf",
  repo: REPO,
  repo_url: `https://huggingface.co/${REPO}`,
  revision: REVISION,
  revision_short: "7f3c1a2",
  requested_revision: "main",
  licence: { id: "apache-2.0", name: "Apache-2.0", url: "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF", named: true },
  files: [
    inspectFile(),
    inspectFile({ name: "Qwen3.5-4B-Q5_K_M.gguf", quant: "Q5_K_M", size: 3.1 * GiB, size_mb: 3174 }),
    inspectFile({ name: "Qwen3.5-9B-BF16.gguf", quant: "BF16", size: 17.9 * GiB, size_mb: 18330, blocked_code: "cap_file", blocked_reason: "Too big for one file — the limit is 12 GB." }),
  ],
  disk: { used_mb: 1331, total_mb: 24576, models: 1, max_models: 5, max_file_mb: 12288, free_disk_mb: 90000 },
  warnings: [],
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

const addEntry = () => screen.getByRole("button", { name: "Add model…" });

/** Open the dialog and answer step 1 (the only source is preselected). */
function openDialog() {
  fireEvent.click(addEntry());
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
}

async function typeRepo(value: string) {
  fireEvent.change(screen.getByLabelText("Repository"), { target: { value } });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
}

describe("#49 B2: the quiet entry on the Model row (49g)", () => {
  it("sits at the end of the facts line with the budget, and adds a Custom group after the built-ins", async () => {
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ models: [model(), customRow()] }))),
    });
    render(<TextModelCard />);
    await screen.findByText("2.0 GB on disk · 3.1 GB when loaded · llama.cpp");
    expect(addEntry()).toBeInTheDocument();
    expect(screen.getByText("· 1.3 GB of 24 GB used")).toBeInTheDocument();
    // The facts line is the entry's own line (`.cm-facts`), not a separate card button.
    expect(addEntry().closest(".cm-facts")).not.toBeNull();
    const group = screen.getByRole("group", { name: "Custom" });
    const option = within(group).getByRole("option", { name: "Qwen3.5-4B-Q4_K_M" });
    expect(option).toHaveValue(CUSTOM_KEY);
    // The built-in rows are untouched, and the saved choice is still the built-in one.
    expect(screen.getByRole("option", { name: "qwen2.5-3b-instruct" })).toHaveValue("3b");
    expect(screen.getByLabelText("Model")).toHaveValue("3b");
    expect(f).toBeDefined();
  });

  it("is hidden entirely when this worker cannot take a custom model", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ custom: { ...CUSTOM_BLOCK, supported: false, total_mb: 0 } }))),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    expect(screen.queryByRole("button", { name: "Add model…" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Custom" })).toBeNull();
  });

  it("keeps the entry when the band is off (Q5 = A: the file downloads, it just cannot run here)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ band: "off", reason: "needs 4.5 GB of VRAM; this card has 4.0 GB.", total_mb: 4096 }))),
    });
    render(<TextModelCard />);
    await screen.findByText("Not available on this card");
    expect(addEntry()).toBeInTheDocument();
  });

  it("says why an add started no progress line (`builtin.custom.warning`)", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () =>
        json(card(builtinRaw({ models: [model(), customRow({ installed: false })], custom: { ...CUSTOM_BLOCK, warning: "Wait for the download to finish." } }))),
    });
    render(<TextModelCard />);
    expect(await screen.findByText("Wait for the download to finish.")).toBeInTheDocument();
  });
});

describe("#49 B2: the four-step dialog", () => {
  it("step 1 lists both sources, ModelScope disabled and explained", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    fireEvent.click(addEntry());
    const dlg = screen.getByRole("dialog");
    expect(dlg).toHaveClass("cm-dlg");
    expect(dlg).toHaveAttribute("aria-modal", "true");
    expect(screen.getByRole("heading", { name: "Add a model" })).toBeInTheDocument();
    expect(screen.getByText("Step 1 of 4 · Source")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Where does the model come from?" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Hugging Face/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /ModelScope/ })).toBeDisabled();
    expect(screen.getByText("Coming soon")).toBeInTheDocument();
  });

  it("a pasted .gguf file link gets the id sentence and no request leaves the dialog", async () => {
    const f = stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    expect(screen.getByText("Step 2 of 4 · Repository")).toBeInTheDocument();
    await typeRepo("https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf");
    const err = await screen.findByRole("alert");
    expect(err).toHaveTextContent(FILE_URL);
    expect(screen.getByLabelText("Repository")).toHaveAttribute("aria-invalid", "true");
    expect(calls(f, "POST", "/api/textmodel/custom/inspect")).toHaveLength(0);
  });

  it("a malformed owner/name gets the worker's id sentence, in the field", async () => {
    const f = stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo("unsloth");
    expect(await screen.findByRole("alert")).toHaveTextContent(BAD_REPO);
    expect(calls(f, "POST", "/api/textmodel/custom/inspect")).toHaveLength(0);
  });

  it("step 2 resolves the repository, step 3 disables the blocked file with the worker's sentence", async () => {
    let sent: unknown = null;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": (init) => {
        sent = body(init);
        return json(inspectRaw());
      },
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(REPO);
    expect(await screen.findByText("Which file?")).toBeInTheDocument();
    expect(sent).toEqual({ source: "hf", repo: REPO });
    expect(calls(f, "POST", "/api/textmodel/custom/inspect")).toHaveLength(1);
    expect(screen.getByText("3 GGUF files · sizes from Hugging Face")).toBeInTheDocument();
    // Two usable rows share the header facts; the blocked third one shows its reason instead.
    expect(screen.getAllByText("qwen35 · 256K trained context")).toHaveLength(2);
    const blocked = screen.getByRole("radio", { name: /Qwen3.5-9B-BF16/ });
    expect(blocked).toBeDisabled();
    expect(screen.getByText("Too big for one file — the limit is 12 GB.")).toBeInTheDocument();
    // The first usable row is preselected, so Continue is available.
    expect(screen.getByRole("radio", { name: /Qwen3.5-4B-Q4_K_M/ })).toBeChecked();
    expect(screen.getByRole("button", { name: "Continue" })).not.toBeDisabled();
  });

  it("step 3 refuses to continue when every file is blocked", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () =>
        json(
          inspectRaw({
            files: [
              inspectFile({
                name: "Qwen3.5-4B-Q4_K_M-00001-of-00002.gguf",
                blocked_code: "split",
                blocked_reason: "Split (multi-part) GGUFs aren't supported yet — pick a single-file quant.",
              }),
            ],
          }),
        ),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(REPO);
    await screen.findByText("Which file?");
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
  });

  /* 29 Oct 2026, live: `LiquidAI/LFM3-1.7B-GGUF` — the worker's vendored llama.cpp has no `lfm3` at all, so every
     row is refused with the same reason and the dialog used to be seven dead rows with no way forward. */
  const LFM3 = "LiquidAI/LFM3-1.7B-GGUF";
  const lfm3File = (name: string) =>
    inspectFile({
      name,
      arch: "lfm3",
      quant: name.includes("Q8") ? "Q8_0" : name.includes("Q5") ? "Q5_K_M" : "Q4_K_M",
      size: 1.1 * GiB,
      size_mb: 1126,
      blocked_code: "arch",
      blocked_reason: "This worker's llama.cpp does not support lfm3 — update the worker.",
    });
  const lfm3Inspect = () =>
    json(
      inspectRaw({
        repo: LFM3,
        repo_url: `https://huggingface.co/${LFM3}`,
        files: [
          lfm3File("LFM3-1.7B-Q4_K_M.gguf"),
          lfm3File("LFM3-1.7B-Q5_K_M.gguf"),
          lfm3File("LFM3-1.7B-Q8_0.gguf"),
          lfm3File("LFM3-1.7B-Q4_0.gguf"),
          lfm3File("LFM3-1.7B-Q6_K.gguf"),
          lfm3File("LFM3-1.7B-F16.gguf"),
          lfm3File("LFM3-1.7B-BF16.gguf"),
        ],
      }),
    );

  it("an unsupported architecture says so once above the rows and offers a repository this worker can load", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": lfm3Inspect,
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(LFM3);
    await screen.findByText("Which file?");

    // One sentence, above the list — not seven rows of the same refusal and nothing else.
    expect(
      screen.getByText(
        "This worker's llama.cpp can't load any file in this repository (lfm3). It supports Qwen, Llama, Gemma, Phi, Mistral and the other families it was built with.",
      ),
    ).toBeInTheDocument();
    // The rows stay: each one is where the worker's own reason belongs.
    const radios = screen.getAllByRole("radio");
    expect(radios).toHaveLength(7);
    for (const r of radios) expect(r).toBeDisabled();
    expect(screen.getAllByText("This worker's llama.cpp does not support lfm3 — update the worker.")).toHaveLength(7);
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();

    // The quiet way out: back to step 2 with a repository this worker reads already in the field, nothing fetched.
    fireEvent.click(screen.getByRole("button", { name: "Try Qwen2.5 0.5B" }));
    expect(screen.getByText("Step 2 of 4 · Repository")).toBeInTheDocument();
    expect(screen.getByLabelText("Repository")).toHaveValue("Qwen/Qwen2.5-0.5B-Instruct-GGUF");
    expect(screen.getByRole("button", { name: "Continue" })).not.toBeDisabled();
    expect(screen.queryByText(/can't load any file in this repository/)).toBeNull(); // the note went with step 3
  });

  it("the note is not drawn when even one row can be added, nor for a refusal that is not about the architecture", async () => {
    let files = [lfm3File("LFM3-1.7B-Q4_K_M.gguf"), inspectFile({ name: "Readable-Q4_K_M.gguf" })];
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw({ repo: LFM3, files })),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(LFM3);
    await screen.findByText("Which file?");
    expect(screen.queryByText(/can't load any file in this repository/)).toBeNull();
    expect(screen.getByRole("button", { name: "Continue" })).not.toBeDisabled();

    // Back to step 2 with a repository whose only file is too big: its own way out is another quant, so no note.
    files = [inspectFile({ blocked_code: "cap_file", blocked_reason: "Too big for one file — the limit is 12 GB." })];
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await typeRepo(REPO);
    await screen.findByText("Which file?");
    expect(screen.queryByText(/can't load any file in this repository/)).toBeNull();
    expect(screen.getByText("Too big for one file — the limit is 12 GB.")).toBeInTheDocument();
  });

  it("step 4: licence, card, disk, the pinned commit and the required tick", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(REPO);
    await screen.findByText("Which file?");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByText("Step 4 of 4 · Licence and this card")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Licence and this card" })).toBeInTheDocument();
    expect(screen.getByText(/Licensed Apache-2.0/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "View licence ↗" })).toHaveAttribute("href", "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF");
    // The card's own row says the same thing; the dialog's line is the one inside the dialog.
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByText("8.0 GB VRAM · fits if Whisper is unloaded")).toBeInTheDocument();
    expect(screen.getByText("2.6 GB on disk · needs a first load to size")).toBeInTheDocument();
    expect(screen.getByText("3.9 GB of 24 GB used after this model")).toBeInTheDocument();
    expect(
      screen.getByText("Pinned to commit 7f3c1a2 — a later repo update won't change this model."),
    ).toBeInTheDocument();

    const tick = screen.getByRole("checkbox", { name: "I'll use this model under its licence." });
    const add = screen.getByRole("button", { name: "Add model" });
    expect(tick).not.toBeChecked();
    expect(add).toBeDisabled();
    fireEvent.click(tick);
    expect(add).not.toBeDisabled();
  });

  it("a repository with no named licence blocks the tick and the primary, in words", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw({ licence: { id: null, name: null, url: null, named: false } })),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(REPO);
    await screen.findByText("Which file?");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(
      screen.getByText("Hugging Face doesn't name a licence for this repository, so the model can't be added."),
    ).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "I'll use this model under its licence." })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Add model" })).toBeDisabled();
  });

  it("D2: the header chevron and the footer `Back` are distinct — exactly one control named `Back`", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();

    // Step 2: the footer carries `Back`, the header chevron names what it does — one `Back`, one chevron.
    const step2 = screen.getAllByRole("button", { name: "Back" });
    expect(step2).toHaveLength(1);
    expect(step2[0].closest(".lf")).not.toBeNull();
    const chevron = screen.getByRole("button", { name: "Back to the previous step" });
    expect(chevron.closest(".lh")).not.toBeNull();

    // The chevron is a real control and goes back one step (to step 1, where there is no `Back` at all).
    fireEvent.click(chevron);
    expect(screen.getByText("Step 1 of 4 · Source")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Back" })).toBeNull();

    // Walk to step 3: still exactly one `Back`, and it is the footer's.
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    await typeRepo(REPO);
    await screen.findByText("Which file?");
    const backs = screen.getAllByRole("button", { name: "Back" });
    expect(backs).toHaveLength(1);
    expect(backs[0]).toHaveClass("btn", "ghost");
    expect(backs[0].closest(".lf")).not.toBeNull();
    expect(screen.getByRole("button", { name: "Back to the previous step" })).toBeInTheDocument();
  });

  it("the worker's own refusal is shown verbatim, beside the field", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () =>
        json({ error: "Hugging Face has no public unsloth/Nope — it may not exist, be private, or need signing in, which this worker doesn't do.", detail: "x", code: "no_repo" }, 404),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo("unsloth/Nope");
    expect(
      await screen.findByText(
        "Hugging Face has no public unsloth/Nope — it may not exist, be private, or need signing in, which this worker doesn't do.",
      ),
    ).toBeInTheDocument();
    // A 404 leaves the field itself alone: the id was well-formed.
    expect(screen.getByLabelText("Repository")).not.toHaveAttribute("aria-invalid");
  });

  it("an unreachable Hub offers Retry", async () => {
    let attempts = 0;
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => {
        attempts += 1;
        return json({ error: "Hugging Face didn't answer — check this machine's connection.", code: "unreachable" }, 502);
      },
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(REPO);
    expect(await screen.findByText("Hugging Face didn't answer — check this machine's connection.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(attempts).toBe(2));
  });

  it("Add model posts the pinned commit and the tick, then names the download without selecting it", async () => {
    let sent: unknown = null;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
      "POST /api/textmodel/custom/model": (init) => {
        sent = body(init);
        return json(card(builtinRaw({ models: [model(), customRow()] })), 202);
      },
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo(REPO);
    await screen.findByText("Which file?");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "I'll use this model under its licence." }));
    fireEvent.click(screen.getByRole("button", { name: "Add model" }));

    // 49f: the resolved commit travels, never `main`; 49c: the tick is a real boolean.
    expect(sent).toEqual({ source: "hf", repo: REPO, file: "Qwen3.5-4B-Q4_K_M.gguf", revision: REVISION, licence_ack: true });
    expect(await screen.findByText("Added — Qwen3.5-4B-Q4_K_M is ready to use.")).toBeInTheDocument();
    // 49/Q3: adding is not switching — nothing wrote `builtin_model`.
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
    expect(screen.getByLabelText("Model")).toHaveValue("3b");
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("#49 B2: the seven row states (§4)", () => {
  const savedCustom = (o: Record<string, unknown> = {}, extra: Record<string, unknown> = {}) =>
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ models: [customRow(o)], model: CUSTOM_KEY, ...extra }))),
    });

  it("installed, idle: the Custom chip, the estimated facts and Remove from disk", async () => {
    savedCustom();
    render(<TextModelCard />);
    expect(await screen.findByText("2.6 GB on disk · 3.7 GB when loaded (estimated) · llama.cpp · Apache-2.0")).toBeInTheDocument();
    expect(screen.getByText("Custom")).toHaveClass("cm-tag");
    expect(screen.getByText("Downloaded · not loaded")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from disk" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from list" })).toBeNull();
    // A custom row is never measured on this card: the shipped #47c sentence says so.
    expect(screen.getByText("Not tested on this card yet — it may be slow or fail.")).toBeInTheDocument();
  });

  it("D1: the row keeps its licence when the Hub sends the id only (no display name)", async () => {
    savedCustom({ licence: "apache-2.0", licence_name: null });
    render(<TextModelCard />);
    expect(
      await screen.findByText("2.6 GB on disk · 3.7 GB when loaded (estimated) · llama.cpp · apache-2.0"),
    ).toBeInTheDocument();
  });

  it("loaded: Unload, Remove from disk greyed, and `In memory — unload it to remove it.`", async () => {
    savedCustom({}, { loaded: CUSTOM_ID });
    render(<TextModelCard />);
    expect(await screen.findByRole("button", { name: "Unload" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from disk" })).toBeDisabled();
    expect(screen.getByText("In memory — unload it to remove it.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from list" })).toBeNull();
  });

  it("failed: Retry download, the checksum sentence and Remove from list", async () => {
    savedCustom({ installed: false, download: { status: "failed", bytes: 0, total: 0, error: "the file didn't match its checksum" } });
    render(<TextModelCard />);
    expect(await screen.findByText("Download failed — the file didn't match its checksum.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry download" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from list" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from disk" })).toBeNull();
  });

  it("in the list, not on disk: Download, `not on disk yet`, and Remove from list", async () => {
    savedCustom({ installed: false, disk_mb: null });
    render(<TextModelCard />);
    expect(await screen.findByText("2.6 GB · not on disk yet · Apache-2.0")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from list" })).toBeInTheDocument();
  });

  it("cancelled: the shipped sentence and Download again", async () => {
    savedCustom({ installed: false, download: { status: "cancelled", bytes: 0, total: 0, error: null } });
    render(<TextModelCard />);
    expect(await screen.findByText("Download cancelled.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
  });

  it("downloading: the progress line and Cancel, with no Remove from list", async () => {
    savedCustom({
      installed: false,
      download: { status: "downloading", bytes: 1.1 * GiB, total: 2.6 * GiB, error: null },
    });
    render(<TextModelCard />);
    expect(await screen.findByText("42% · 1.1 / 2.6 GB")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove from list" })).toBeNull();
  });

  it("blocked by this card: the worker's reason on the row", async () => {
    savedCustom({ blocked_reason: "This worker's llama.cpp does not support qwen38 — update the worker." });
    render(<TextModelCard />);
    expect(
      await screen.findByText("This worker's llama.cpp does not support qwen38 — update the worker."),
    ).toBeInTheDocument();
  });

  it("Remove from list deletes the entry (not the file) and says so", async () => {
    let deleted: string | null = null;
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ models: [customRow({ installed: false, disk_mb: null })], model: CUSTOM_KEY }))),
      [`DELETE /api/textmodel/custom/model?model=${CUSTOM_KEY}`]: () => {
        deleted = CUSTOM_KEY;
        return json(card(builtinRaw({ models: [], model: "3b" })));
      },
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove from list" }));
    await waitFor(() => expect(deleted).toBe(CUSTOM_KEY));
    expect(await screen.findByText("Removed — Qwen3.5-4B-Q4_K_M.")).toBeInTheDocument();
    expect(calls(f, "DELETE", `/api/textmodel/custom/model?model=${CUSTOM_KEY}`)).toHaveLength(1);
  });

  it("Remove from list refuses with the worker's sentence (409 on_disk) and keeps the row", async () => {
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card(builtinRaw({ models: [customRow({ installed: false, disk_mb: null })], model: CUSTOM_KEY }))),
      [`DELETE /api/textmodel/custom/model?model=${CUSTOM_KEY}`]: () =>
        json({ error: "Remove it from disk first.", detail: "Remove it from disk first.", code: "on_disk" }, 409),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Remove from list" }));
    expect(await screen.findByText("Remove it from disk first.")).toBeInTheDocument();
    expect(screen.queryByText(/^Removed — /)).toBeNull();
    expect(screen.getByRole("button", { name: "Remove from list" })).toBeInTheDocument();
  });
});

/** Walk the dialog to step 4 with the standard inspect answer (its first file is preselected). */
async function walkToLicence() {
  openDialog();
  await typeRepo(REPO);
  await screen.findByText("Which file?");
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
  expect(screen.getByText("Step 4 of 4 · Licence and this card")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "I'll use this model under its licence." }));
}

describe("#49 B2 review W1/W4: the added row is never the saved one", () => {
  it("W1: a failed download of an added model says why and offers Retry download + Remove from list", async () => {
    const failedRow = customRow({
      installed: false,
      disk_mb: null,
      download: { status: "failed", bytes: 0, total: 0, error: "the file didn't match its checksum" },
    });
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
      "POST /api/textmodel/custom/model": () => json(card(builtinRaw({ models: [model(), failedRow] })), 202),
      "POST /api/textmodel/builtin/download": () => json(card(builtinRaw({ models: [model(), failedRow] }))),
      [`DELETE /api/textmodel/custom/model?model=${CUSTOM_KEY}`]: () => json(card()),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await walkToLicence();
    fireEvent.click(screen.getByRole("button", { name: "Add model" }));

    // The failure is the worker's own text, and the row is named (the saved row is the built-in 3b).
    expect(await screen.findByText("Download failed — the file didn't match its checksum.")).toBeInTheDocument();
    expect(screen.queryByText(/is ready to use/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Retry download" }));
    await waitFor(() => expect(calls(f, "POST", "/api/textmodel/builtin/download")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/textmodel/builtin/download")[0][1])).toEqual({ model: CUSTOM_KEY });

    fireEvent.click(screen.getByRole("button", { name: "Remove from list" }));
    await waitFor(() => expect(calls(f, "DELETE", `/api/textmodel/custom/model?model=${CUSTOM_KEY}`)).toHaveLength(1));
  });

  it("W1: a cancelled download of an added model is named too, with Download and Remove from list", async () => {
    const cancelled = customRow({
      installed: false,
      disk_mb: null,
      download: { status: "cancelled", bytes: 0, total: 0, error: null },
    });
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
      "POST /api/textmodel/custom/model": () => json(card(builtinRaw({ models: [model(), cancelled] })), 202),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await walkToLicence();
    fireEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(await screen.findByText("Download cancelled.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove from list" })).toBeInTheDocument();
    expect(screen.queryByText(/is ready to use/)).toBeNull();
  });

  it("W4: `Added — …` survives a refresh whose payload no longer lists the row", async () => {
    let stale = false;
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(stale ? card(builtinRaw({ models: [model()] })) : card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
      "POST /api/textmodel/custom/model": () => {
        stale = true;
        return json(card(builtinRaw({ models: [model(), customRow()] })), 202);
      },
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await walkToLicence();
    fireEvent.click(screen.getByRole("button", { name: "Add model" }));
    expect(await screen.findByText("Added — Qwen3.5-4B-Q4_K_M is ready to use.")).toBeInTheDocument();

    // The header's Refresh now answers without the row: a stale payload must not erase the confirmation.
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => expect(screen.queryByRole("group", { name: "Custom" })).toBeNull());
    expect(screen.getByText("Added — Qwen3.5-4B-Q4_K_M is ready to use.")).toBeInTheDocument();
  });

  it("a double click on Add model posts once", async () => {
    let posts = 0;
    let release: (() => void) | null = null;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
      "POST /api/textmodel/custom/model": async () => {
        posts += 1;
        await held;
        return json(card(builtinRaw({ models: [model(), customRow()] })), 202);
      },
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await walkToLicence();
    const add = screen.getByRole("button", { name: "Add model" });
    fireEvent.click(add);
    fireEvent.click(add);
    await waitFor(() => expect(posts).toBe(1));
    release!();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(posts).toBe(1);
  });

  it("step 4 keeps the worker's refusal verbatim and stays on step 4 (409 cap_bytes)", async () => {
    const refusal = "Custom models are using 24 GB of 24 GB — remove one to add another.";
    const f = stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw()),
      "POST /api/textmodel/custom/model": () => json({ error: refusal, detail: refusal, code: "cap_bytes" }, 409),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    await walkToLicence();
    fireEvent.click(screen.getByRole("button", { name: "Add model" }));

    expect(await screen.findByText(refusal)).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByText("Step 4 of 4 · Licence and this card")).toBeInTheDocument();
    // The way out is still open: the tick is on and the primary is offered again.
    expect(screen.getByRole("button", { name: "Add model" })).not.toBeDisabled();
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });
});

describe("#49 B2: phone structure (390 px)", () => {
  it("the dialog scrolls its body instead of pushing the footer out (§10-1)", () => {
    // The shipped `.li-dlg .lb` has `overflow: auto` but no `min-height: 0`, so step 3's list pushed the
    // footer past the sheet. The fix is one `.cm-*` rule; jsdom cannot measure, so the invariant is pinned.
    expect(css).toContain(".cm-dlg .lb { min-height: 0; }");
    // The sheet keeps the app's 92vh / full-width phone rules (change 36) and never exceeds the viewport.
    expect(css).toContain("max-height: 92vh");
    expect(css).toContain("max-width: calc(100vw - 32px)");
  });

  it("the header keeps `Add a model` whole and shrinks the step chip instead", async () => {
    // The defect a 390 px capture caught: the phone rule ellipsised the **title** ("Add a …") while the
    // secondary chip kept its full width. The title is the dialog's name (`aria-labelledby`), so it never
    // gives way; the chip is the half that shrinks, and shows `Step N of 4` there.
    expect(css).toMatch(/\.cm-dlg \.lh h3 \{ flex: 0 0 auto; min-width: auto; overflow: visible; text-overflow: clip; white-space: nowrap; \}/);
    expect(css).toMatch(/\.cm-dlg \.lh \.cm-step \{ min-width: 0; overflow: hidden; text-overflow: ellipsis;/);
    expect(css).toMatch(/\.cm-dlg \.lh \.cm-step-full \{ display: none; \}/);
    expect(css).toMatch(/\.cm-dlg \.lh \.cm-step-short \{ display: inline; \}/);
    expect(css).toMatch(/\.cm-dlg \.lh \{ flex-wrap: wrap; height: auto; min-height: 56px; \}/);
    // The two header buttons are real 44 px targets on a phone, and the back icon stays on the gutter.
    expect(css).toMatch(/\.cm-dlg \.lh \.iconbtn \{ width: 44px; height: 44px; \}/);
    expect(css).toMatch(/\.cm-dlg \.lh \.cm-backbtn \{ margin-left: -14px; \}/);
    // No `min-width: 0` / ellipsis rule is left on the title (the old defect).
    expect(css).not.toMatch(/\.cm-dlg \.lh h3 \{[^}]*text-overflow: ellipsis/);

    stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    // Both texts are in the header: the full one is the accessible name at every width, the short one is
    // what a phone renders (jsdom applies no media queries, so both are asserted here).
    expect(screen.getByText("Step 2 of 4 · Repository")).toHaveClass("cm-step-full");
    expect(screen.getByText("Step 2 of 4")).toHaveClass("cm-step-short");
    expect(screen.getByRole("dialog")).toHaveAccessibleName("Add a model");
    expect(screen.getByRole("heading", { name: "Add a model" })).toBeInTheDocument();
  });

  it("step 3 with 9 files keeps the body the only scroller and the footer outside it", async () => {
    const files = Array.from({ length: 9 }, (_, i) =>
      inspectFile({
        name: `Qwen2.5-0.5B-Instruct-${["Q2_K", "Q3_K_S", "Q3_K_M", "Q4_0", "Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "FP16"][i]}.gguf`,
        quant: ["Q2_K", "Q3_K_S", "Q3_K_M", "Q4_0", "Q4_K_M", "Q5_K_M", "Q6_K", "Q8_0", "FP16"][i],
      }),
    );
    stub({
      ...localProbes(),
      "GET /api/textmodel": () => json(card()),
      "POST /api/textmodel/custom/inspect": () => json(inspectRaw({ repo: "Qwen/Qwen2.5-0.5B-Instruct-GGUF", files })),
    });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    openDialog();
    await typeRepo("Qwen/Qwen2.5-0.5B-Instruct-GGUF");
    expect(await screen.findByText("9 GGUF files · sizes from Hugging Face")).toBeInTheDocument();
    // Step 3 has only file radios (step 1's are unmounted), so this is the nine rows.
    expect(within(screen.getByRole("dialog")).getAllByRole("radio")).toHaveLength(9);
    // The list itself does not scroll: the body does (`.cm-files` has no height/overflow), so the footer
    // stays exactly where flex placed it — outside the `.lb` and `flex: none`.
    expect(css).not.toMatch(/\.cm-files \{[^}]*overflow/);
    expect(css).not.toMatch(/\.cm-files \{[^}]*max-height/);
    expect(css).toMatch(/\.li-dlg \{[^}]*display: flex;[^}]*flex-direction: column;/);
    expect(css).toMatch(/\.li-dlg \.lb \{[^}]*overflow: auto;/);
    expect(css).toMatch(/\.li-dlg \.lf \{[^}]*flex: none;/);
    const dlg = screen.getByRole("dialog");
    expect(dlg.querySelector(".lf")).not.toBeNull();
    expect(dlg.querySelector(".lb .cm-files")).not.toBeNull();
  });

  it("the entry and the file rows stack on a phone, with 44 and 40 px targets", () => {
    expect(css).toMatch(/\.cm-add \{ min-height: 44px;/);
    expect(css).toMatch(/\.cm-file \.qs \{ flex-basis: 100%; \}/);
    expect(css).toMatch(/\.cm-dlg \.lf \.btn \{ height: 40px;/);
    // Long repository and file names wrap instead of widening the sheet.
    expect(css).toMatch(/\.cm-sub \{[^}]*overflow-wrap: anywhere/);
    expect(css).toMatch(/\.cm-file \.nm b \{[^}]*overflow-wrap: anywhere/);
  });

  it("the dialog renders inside the shipped modal shell (no new frame)", async () => {
    stub({ ...localProbes(), "GET /api/textmodel": () => json(card()) });
    render(<TextModelCard />);
    await screen.findByText("NVIDIA GeForce RTX 4070 Laptop GPU");
    fireEvent.click(addEntry());
    const dlg = screen.getByRole("dialog");
    expect(dlg).toHaveClass("li-dlg");
    expect(dlg.querySelector(".lb")).not.toBeNull();
    expect(dlg.querySelector(".lf")).not.toBeNull();
    expect(dlg.querySelector(".cm-step")).not.toBeNull();
    // Esc closes and focus returns to the link that opened it.
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(addEntry()));
  });
});
