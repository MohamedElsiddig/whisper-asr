import { describe, expect, it } from "vitest";
import {
  CONTEXT_RELOAD_NOTE,
  DOWNLOAD_UNAVAILABLE,
  RUNTIME_MISSING,
  UNAVAILABLE_GENERIC,
  contextNote,
  downloadLine,
  downloadPercent,
  downloadUnavailableNote,
  isResident,
  migrationLine,
  modelDisabledReason,
  modelFacts,
  modelStatusWord,
  normaliseBuiltin,
  runningContext,
  runtimeErrorText,
  sizeFact,
  unavailableReason,
  whisperLine,
  whisperShare,
} from "../lib/vram";

/**
 * Review W4 / W5 / S7 on the #44 Built-in block: these are the pure rules the panel renders, so they are
 * tested without a DOM. `normaliseBuiltin` is the same function the card uses, so the shapes here are the
 * contract's own (`GET /api/textmodel` → `builtin`).
 */

const rawModel = (o: Record<string, unknown> = {}) => ({
  id: "text-qwen2.5-3b-q4",
  key: "3b",
  label: "qwen2.5-3b-instruct",
  min_total_mb: 6144,
  download: { status: "idle", bytes: 0, total: 0, error: null },
  ...o,
});

const raw = (o: Record<string, unknown> = {}) => ({
  available: true,
  band: "swap",
  mem_kind: "vram",
  gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU",
  total_mb: 8192,
  need_mb: 4608,
  whisper_mb: 1536,
  whisper_worst_mb: 2944,
  models: [rawModel()],
  model: "3b",
  unload_whisper: true,
  ...o,
});

const state = (o: Record<string, unknown> = {}) => normaliseBuiltin(raw(o))!;

describe("W4: Whisper's share in the swap copy", () => {
  it("resident: the approved sentences, unchanged, with the measured figure", () => {
    const b = state();
    expect(whisperShare(b)).toEqual({ mb: 1536, gb: "1.5", resident: true });
    expect(whisperLine(b, "unload")).toBe(
      "Whisper gives back 1.5 GB while the clean-up runs; the next transcription reloads it (about 4 s).",
    );
    expect(whisperLine(b, "keep")).toBe("Whisper stays loaded — 1.5 GB of this card's 8.0 GB.");
    expect(whisperLine(b, "confirm")).toBe(
      'Cleaning up needs Whisper\'s 1.5 GB. With this off, a clean-up can fail with "Not enough VRAM".',
    );
    expect(whisperLine(b, "holds")).toBe("Whisper holds 1.5 GB of this card's 8.0 GB.");
  });

  it("not resident (whisper_mb null): the worker's worst case, said as “up to”, never a dash", () => {
    const b = state({ whisper_mb: null });
    expect(whisperShare(b)).toEqual({ mb: 2944, gb: "2.9", resident: false });
    expect(whisperLine(b, "unload")).toBe(
      "Whisper is not loaded right now; it gives back up to 2.9 GB while the clean-up runs.",
    );
    expect(whisperLine(b, "keep")).toBe(
      "Whisper is not loaded right now; it will hold up to 2.9 GB of this card's 8.0 GB when it runs.",
    );
    expect(whisperLine(b, "confirm")).toBe(
      'Whisper keeps up to 2.9 GB of this card while it is loaded. With this off, a clean-up can fail with "Not enough VRAM".',
    );
    expect(whisperLine(b, "holds")).toBe("Whisper can hold up to 2.9 GB of this card's 8.0 GB.");
    for (const line of [whisperLine(b, "unload"), whisperLine(b, "keep"), whisperLine(b, "confirm"), whisperLine(b, "holds")]) {
      expect(line).not.toContain("—");
      expect(line).not.toContain("— GB");
      expect(line).not.toMatch(/\bundefined\b|\bnull\b|NaN/);
    }
  });

  it("no figure at all: a sentence that needs no number, still no dash", () => {
    const b = state({ whisper_mb: null, whisper_worst_mb: null });
    expect(whisperShare(b)).toBeNull();
    expect(whisperLine(b, "unload")).toBe(
      "Whisper is unloaded while the clean-up runs; the next transcription reloads it (about 4 s).",
    );
    expect(whisperLine(b, "keep")).toBe("Whisper stays loaded during the clean-up.");
    expect(whisperLine(b, "confirm")).toBe('With this off, a clean-up can fail with "Not enough VRAM".');
    // Nothing to say beside the red block: the component omits the line rather than printing a dash.
    expect(whisperLine(b, "holds")).toBe("");
  });

  it("a card with no recorded total still keeps the sentence whole", () => {
    const b = state({ total_mb: null, whisper_mb: null });
    expect(whisperLine(b, "keep")).toBe("Whisper is not loaded right now; it will hold up to 2.9 GB when it runs.");
  });
});

describe("W5: the browser renders the backend's disable decision", () => {
  it("passes the backend's sentence through untouched", () => {
    const b = state({
      total_mb: 12288,
      models: [rawModel(), rawModel({ id: "text-qwen2.5-7b-q4", key: "7b", label: "qwen2.5-7b-instruct", min_total_mb: 16384, disabled_reason: "7B needs 16 GB VRAM — this card has 12.0 GB." })],
    });
    expect(modelDisabledReason(b.models[0])).toBeNull();
    expect(modelDisabledReason(b.models[1])).toBe("7B needs 16 GB VRAM — this card has 12.0 GB.");
  });

  it("a row the backend allowed is never disabled client-side, however tight the numbers look", () => {
    const b = state({
      total_mb: 8192,
      models: [rawModel({ allowed: true, min_total_mb: 16384 })],
    });
    expect(modelDisabledReason(b.models[0])).toBeNull();
  });

  it("a row with no `allowed` and tight numbers is still not disabled locally", () => {
    const b = state({ total_mb: 8192, models: [rawModel({ min_total_mb: 16384 })] });
    expect(b.models[0].allowed).toBeNull();
    expect(modelDisabledReason(b.models[0])).toBeNull();
  });

  it("a row the backend marked disabled without a sentence gets the neutral one", () => {
    const b = state({ total_mb: 8192, models: [rawModel({ allowed: false, min_total_mb: 16384 })] });
    expect(b.models[0].disabledReason).toBeNull();
    expect(modelDisabledReason(b.models[0])).toBe("Not available on this card");
  });
});

describe("S7: an unknown download size is unknown, not zero", () => {
  const withDownload = (download: Record<string, unknown>) =>
    state({ models: [rawModel({ download })] }).models[0].download;

  it("keeps total null through normalisation", () => {
    const d = withDownload({ status: "running", bytes: 858_993_459, total: null, error: null });
    expect(d.total).toBeNull();
    expect(d.bytes).toBe(858_993_459);
  });

  it("renders an indeterminate bar and a downloaded-so-far line", () => {
    const d = withDownload({ status: "running", bytes: Math.round(0.8 * 1024 ** 3), total: null });
    expect(downloadPercent(d)).toBeNull();
    expect(downloadLine(d)).toBe("0.8 GB downloaded");
  });

  it("still shows the percentage and the pair when the worker knows the total", () => {
    const d = withDownload({ status: "running", bytes: Math.round(0.42 * 2 * 1024 ** 3), total: 2 * 1024 ** 3 });
    expect(downloadPercent(d)).toBe(42);
    expect(downloadLine(d)).toBe("42% · 0.8 / 2.0 GB");
  });
});

const CONTEXT = [
  { n_ctx: 8192, kv_mb: 576, total_mb: 2623, default: false, active: false },
  { n_ctx: 16384, kv_mb: 1152, total_mb: 3212, default: true, active: true },
  { n_ctx: 32768, kv_mb: 2304, total_mb: 4291, default: false, active: false },
];

describe("W2: a saved context the worker has not applied", () => {
  it("reads context_pending and keeps the running value apart from the saved one", () => {
    const b = state({
      n_ctx: 16384,
      n_ctx_saved: 32768,
      context_pending: true,
      context_options: CONTEXT,
      loaded: "text-qwen2.5-3b-q4",
    });
    expect(b.contextPending).toBe(true);
    expect(runningContext(b)).toBe(16384);
    // 27 Oct 2026: saved is never folded into the "Running" clause — it is a preference for the next load.
    expect(contextNote(b)).toBe("Running 16K. 32K is saved and applies when the model next loads.");
  });

  it("nothing resident: the same figure is what the model loads at, never 'Running' (review W1)", () => {
    const b = state({ n_ctx: 16384, n_ctx_saved: 32768, context_pending: true, context_options: CONTEXT });
    expect(b.loaded).toBeNull();
    expect(runningContext(b)).toBe(16384);
    expect(contextNote(b)).toBe("Loads at 16K. 32K is saved and applies when the model next loads.");
    expect(contextNote(b)).not.toMatch(/Running/);
  });

  it("an applied choice keeps the approved reload note", () => {
    const b = state({
      n_ctx: 32768,
      n_ctx_saved: 32768,
      context_pending: false,
      context_options: CONTEXT.map((o) => ({ ...o, active: o.n_ctx === 32768 })),
      loaded: "text-qwen2.5-3b-q4",
    });
    expect(runningContext(b)).toBe(32768);
    // Even when nothing is pending the line says what runs now, then what changing it does.
    expect(contextNote(b)).toBe(`Running 32K. ${CONTEXT_RELOAD_NOTE}`);
  });

  it("an applied choice with nothing resident says it loads at that window", () => {
    const b = state({
      n_ctx: 32768,
      n_ctx_saved: 32768,
      context_pending: false,
      context_options: CONTEXT.map((o) => ({ ...o, active: o.n_ctx === 32768 })),
    });
    expect(contextNote(b)).toBe(`Loads at 32K. ${CONTEXT_RELOAD_NOTE}`);
  });

  it("a pending choice with no running figure (worker away) still says it is pending, and invents no running value", () => {
    const b = state({
      n_ctx: null,
      runtime: { name: "llama.cpp", installed: false, error: null, n_ctx: null, n_ctx_options: [] },
      n_ctx_saved: 32768,
      context_pending: true,
      context_options: [],
    });
    expect(runningContext(b)).toBeNull();
    expect(contextNote(b)).toBe("32K is saved and applies when the model next loads.");
  });
});

/**
 * 27 Oct 2026, the owner's iPad: the Wording card read **Not downloaded** directly above **2.0 GB on disk**.
 * `size_bytes` is the download's expected size and is published for a model that is not on the card, so the
 * facts line has to ask `installed` before it says "on disk"; the status word has to ask both fields.
 */
describe("Built-in row: status and size say the same true thing", () => {
  const row = (o: Record<string, unknown> = {}) => state({ models: [rawModel(o)] }).models[0]!;

  it("not installed: the size is a download, never 'on disk'", () => {
    const m = row({ installed: false, size_bytes: 2104932768, disk_mb: null });
    expect(sizeFact(m)).toBe("2.0 GB download");
    expect(modelStatusWord(m, null)).toBe("Not downloaded");
    expect(modelFacts(m, state({ models: [rawModel({ installed: false, size_bytes: 2104932768 })] }))).not.toContain("on disk");
  });

  it("installed but not loaded: 'Downloaded · not loaded' and the real folder size", () => {
    const m = row({ installed: true, size_bytes: 2104932768, disk_mb: 2048 });
    expect(sizeFact(m)).toBe("2.0 GB on disk");
    expect(modelStatusWord(m, null)).toBe("Downloaded · not loaded");
  });

  it("installed and held by the runtime: Loaded, matched by id or by key", () => {
    const m = row({ installed: true, disk_mb: 2048 });
    expect(modelStatusWord(m, "text-qwen2.5-3b-q4")).toBe("Loaded");
    expect(modelStatusWord(m, "3b")).toBe("Loaded");
  });

  it("another model's id does not make this row Loaded", () => {
    const m = row({ installed: true, disk_mb: 2048 });
    expect(modelStatusWord(m, "text-qwen2.5-7b-q4")).toBe("Downloaded · not loaded");
    // Review W2: residency is per row, and the pill/action read the same helper.
    expect(isResident(m, "text-qwen2.5-7b-q4")).toBe(false);
    expect(isResident(m, "text-qwen2.5-3b-q4")).toBe(true);
    expect(isResident(m, "3b")).toBe(true);
    expect(isResident(m, null)).toBe(false);
  });

  it("an older worker with no disk_mb falls back to size_bytes for the on-disk figure", () => {
    const m = row({ installed: true, size_bytes: 2104932768, disk_mb: null });
    expect(sizeFact(m)).toBe("2.0 GB on disk");
  });

  it("no size at all: the facts line leaves the figure out instead of inventing one", () => {
    const m = row({ installed: false, size_bytes: null, disk_mb: null });
    expect(sizeFact(m)).toBe("");
  });
});

describe("S1: a Python traceback is not the owner's sentence", () => {
  const MISSING = "ModuleNotFoundError: No module named 'llama_cpp'";

  it("a missing module becomes the rebuild sentence, with the raw text kept for the tooltip", () => {
    const r = runtimeErrorText(MISSING)!;
    expect(r.message).toBe(RUNTIME_MISSING);
    expect(r.message).toBe("The worker's clean-up runtime isn't installed — rebuild the worker image.");
    expect(r.raw).toBe(MISSING);
    expect(r.technical).toBe(true);
  });

  it("an ImportError is the same build problem", () => {
    expect(runtimeErrorText("ImportError: cannot import name 'llama_cpp' from partially initialized module")!.message).toBe(
      RUNTIME_MISSING,
    );
  });

  it("every other failure is shown exactly as the worker sent it", () => {
    const raw = "llama.cpp exited with code 3 (CUDA error: an illegal memory access was encountered)";
    const r = runtimeErrorText(raw)!;
    expect(r.message).toBe(raw);
    expect(r.raw).toBe(raw);
    expect(r.technical).toBe(false);
  });

  it("no error is no line", () => {
    expect(runtimeErrorText(null)).toBeNull();
    expect(runtimeErrorText("   ")).toBeNull();
  });
});

describe("S2: the unavailable state says the backend's reason", () => {
  it("uses the backend's reason verbatim — an offline worker is not a card with no memory", () => {
    const b = state({ band: "unknown", available: false, reason: "The worker is not answering, so Built-in has nothing to run on." });
    expect(unavailableReason(b)).toBe("The worker is not answering, so Built-in has nothing to run on.");
  });

  it("a reason that names the fix wins even on an `off` card", () => {
    const reason = "This worker cannot run a built-in clean-up model right now (its runtime is not installed).";
    const b = state({ band: "off", available: false, total_mb: 4096, reason });
    expect(unavailableReason(b)).toBe(reason);
  });

  it("the `off` verdict is not repeated: the figures sentence adds what it leaves out", () => {
    const b = state({ band: "off", available: false, total_mb: 4096, reason: "4.0 GB VRAM · too small for the clean-up model" });
    expect(unavailableReason(b)).toBe("The clean-up model needs 4.5 GB of VRAM; this card has 4.0 GB.");
  });

  it("with no reason at all it falls back to the cause-free sentence, never a guessed cause", () => {
    const b = state({ band: "unknown", available: false, total_mb: null, reason: null });
    expect(unavailableReason(b)).toBe(UNAVAILABLE_GENERIC);
  });
});

describe("download_supported: the native worker has no download route", () => {
  it("`false` is read, and the note is the neutral line, never an invented cause", () => {
    const b = state({ download_supported: false });
    expect(b.downloadSupported).toBe(false);
    expect(downloadUnavailableNote(b)).toBe(DOWNLOAD_UNAVAILABLE);
    expect(DOWNLOAD_UNAVAILABLE).toBe("Downloading isn't available on this worker.");
  });

  it("the backend's own reason wins when it sends one", () => {
    const b = state({
      download_supported: false,
      download_reason: "This worker can't download the built-in model — copy it into its models folder.",
    });
    expect(downloadUnavailableNote(b)).toBe(
      "This worker can't download the built-in model — copy it into its models folder.",
    );
  });

  it("a payload without the key keeps Download (absent is not `false`)", () => {
    expect(state().downloadSupported).toBe(true);
    expect(downloadUnavailableNote(state())).toBe(DOWNLOAD_UNAVAILABLE);
  });
});

/**
 * Stage A/W3: the migration sentence is a claim about the **saved** clean-up model. The card renders the
 * Built-in section on its band, so the sentence needs its own gate: with LM Studio, Ollama or the cloud saved,
 * a built-in row downloading in the background says nothing about the clean-ups that actually run.
 */
describe("W3: the migration sentence only describes the saved source", () => {
  const migrating = () =>
    state({
      migrated_from: "3b",
      model: "3.5-2b",
      models: [rawModel({ key: "3.5-2b", label: "qwen3.5-2b-instruct", download: { status: "running", bytes: 1, total: 2, error: null } })],
    });

  it("shows while the saved source is Built-in and its target is downloading", () => {
    const b = migrating();
    expect(migrationLine(b, b.models[0], true)).toBe("Downloading qwen3.5-2b… clean-ups can't run until it is ready.");
  });

  it("says nothing when the saved source is LM Studio, Ollama or the cloud", () => {
    const b = migrating();
    // Each of those three saved sources runs its own clean-ups; none of them may print this sentence.
    expect(migrationLine(b, b.models[0], false)).toBeNull();
  });

  it("is also absent for a built-in card with nothing migrated, an installed target or a failed download", () => {
    const none = state({ models: [rawModel({ download: { status: "running", bytes: 1, total: 2, error: null } })] });
    expect(migrationLine(none, none.models[0], true)).toBeNull();
    const installed = migrating();
    installed.models[0] = { ...installed.models[0], installed: true };
    expect(migrationLine(installed, installed.models[0], true)).toBeNull();
    const failed = migrating();
    failed.models[0] = { ...failed.models[0], download: { ...failed.models[0].download, status: "failed" } };
    expect(migrationLine(failed, failed.models[0], true)).toBeNull();
  });
});
