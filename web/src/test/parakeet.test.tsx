/**
 * P11 S4 — the console screens for Parakeet v2 (designs #57a–k, approved 2026-10-29; owner answers Q2 A, Q3 A, 1 Nov).
 * Every model / job value here is [sample]; no real recording or worker is used.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, Job, JobDetail, Settings, Variant, WorkerInfo, WorkerModel, WorkerModelRow } from "../api/types";
import { LiveModelSeg, ModelSelect, ModelsSection, parakeetLiveHint, runsOnText } from "../components/Models";
import { ModelNotes } from "../components/JobCard";
import { NewTranscription } from "../components/NewTranscription";
import { RecorderProvider } from "../lib/RecorderContext";
import {
  compareChoices,
  defaultCompare,
  fallbackFrom,
  fallbackNote,
  fallbackOf,
  jobModelLabel,
  liveModelFor,
  modelKeyOf,
  parakeetHome,
  workerModels,
} from "../lib/models";
import { MODEL_OPTIONS, modelFallbackOf, modelLabelOf, parseHistoryFilters, passesLocalFilters } from "../lib/history";
import { ComparePanel } from "../pages/Compare";
import { ApiDocsPage } from "../pages/ApiDocs";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
  act(() => setStateForTests({ host: null, hostStatus: "absent", workers: null }));
});

// ---------------------------------------------------------------- [sample] fixtures
const cudaModels = (lv3: Partial<WorkerModel> = {}): WorkerModel[] => [
  { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: false, download: null, live_delay_sec: null },
  { key: "large-v3", model_id: "large-v3", name: "whisper-large-v3", size_bytes: 3.09e9, installed: true, loaded: false, download: null, live_delay_sec: null, ...lv3 },
];
const health = (w: Partial<Health["worker"]> = {}): Health =>
  ({ status: "healthy", error: null, limits: { max_upload_mb: 2048 }, decoding: "greedy",
    worker: { online: true, backend: "cuda", model_present: true, model_loaded: false, model_path: "/m", model_id: "large-v3-turbo", models: cudaModels(), lmstudio: false, models_dir: "/models", ...w } }) as unknown as Health;
const settings = (o: Partial<Settings> = {}): Settings =>
  ({ audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", final_model: "turbo", live_model: "turbo", parakeet_fallback_model: "large-v3", ...o }) as Settings;
const pkRow = (o: Partial<WorkerModelRow> = {}): WorkerModelRow => ({
  id: "parakeet-tdt-0.6b-v2", name: "parakeet-tdt-0.6b-v2", present: true, loaded: false, size_bytes: 3.17e9, default: false, downloadable: true,
  disk_mb: 3027, can_remove: true, remove_reason: null, remove_blocked_reason: null, engine: "parakeet", languages: ["en"], licence: "cc-by-4.0",
  provider: "auto", cpu_max_audio_s: 30, ...o,
});
const whisperRows = (): WorkerModelRow[] => [
  { id: "large-v3-turbo", name: "large-v3-turbo", present: true, loaded: false, size_bytes: 1.621e9, default: true, engine: "whisper" },
  { id: "large-v3", name: "large-v3", present: true, loaded: false, size_bytes: 3.09e9, default: false, engine: "whisper" },
];
const cuda = (o: Partial<WorkerInfo> = {}, rows: WorkerModelRow[] = [...whisperRows(), pkRow()]): WorkerInfo => ({
  id: "wk_cuda", name: "gpu-laptop", kind: "openai_compatible", url: "http://host.docker.internal:9000/v1", has_token: false, token_hint: null,
  model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "cuda · large-v3-turbo",
  latency_ms: 8, last_seen_at: null, models_capable: true, available: true, models: rows, ...o,
});
const mac = (): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "", latency_ms: 12, last_seen_at: null, models_capable: true,
});
const linuxHost = { helper: { online: true, last_seen: null }, os: "Linux", chip: "x", memory_bytes: 32e9, platform: "linux", lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: { vendor: "nvidia", name: "[sample] GPU", docker_gpu: true }, mode: "app-only", worker: { state: "not_set_up", detail: "", worker_id: null }, action: null } as unknown as HostInfo;

const linux = (o: { workers?: WorkerInfo[]; settings?: Partial<Settings>; health?: Partial<Health["worker"]> } = {}) =>
  act(() => setStateForTests({ host: linuxHost, hostStatus: "ok", workers: o.workers ?? [cuda()], health: health(o.health), settings: settings(o.settings) }));

const job = (o: Partial<JobDetail> = {}): JobDetail =>
  ({ id: "j1", filename: "[sample] call.m4a", status: "done", audio_sec: 60, speed_x: 38, processing_sec: 41, model: "large-v3", language: "en", language_source: "detected",
    audio_available: true, segments: [{ idx: 0, start: 0, end: 3, text: "[sample] one" }], model_requested: null, fallback_reason: null, model_parts: null, vocab_skipped: null, ...o }) as JobDetail;

// ---------------------------------------------------------------- lib
describe("P11 model list (57a / 57h)", () => {
  it("knows the Parakeet key and its aliases", () => {
    expect(modelKeyOf("parakeet-v2")).toBe("parakeet-v2");
    expect(modelKeyOf("parakeet-tdt-0.6b-v2")).toBe("parakeet-v2");
    expect(modelKeyOf("istupakov/parakeet-tdt-0.6b-v2-onnx")).toBe("parakeet-v2");
    expect(modelKeyOf("large-v3-turbo")).toBe("turbo");
  });
  it("adds Parakeet from the model worker's own row, with its provider", () => {
    const v = workerModels(health(), [cuda()]);
    expect(v.map((m) => [m.key, m.installed, m.offered])).toEqual([["turbo", true, true], ["large-v3", true, true], ["parakeet-v2", true, true]]);
    expect(v[2]).toMatchObject({ model_id: "parakeet-tdt-0.6b-v2", provider: "auto", cpu_max_audio_s: 30 });
  });
  it("keeps the two Whisper rows on the Mac and without a workers list", () => {
    expect(workerModels(health()).map((m) => m.key)).toEqual(["turbo", "large-v3"]);
    expect(workerModels(health(), [mac()]).map((m) => m.key)).toEqual(["turbo", "large-v3"]);
    expect(parakeetHome(mac())).toBe("none");
  });
  it("a CUDA worker that doesn't list Parakeet gets a row that is not offered (update the worker)", () => {
    const w = cuda({}, whisperRows());
    expect(parakeetHome(w)).toBe("missing");
    const pk = workerModels(health(), [w]).find((m) => m.key === "parakeet-v2")!;
    expect(pk.offered).toBe(false);
    expect(pk.installed).toBe(false);
  });
  it("a Parakeet download in health shows on the Parakeet row", () => {
    const d = { status: "running" as const, bytes: 1e9, total: 3.17e9, error: null, model_id: "parakeet-tdt-0.6b-v2" };
    const pk = workerModels(health({ download: d }), [cuda({}, [...whisperRows(), pkRow({ present: false })])]).find((m) => m.key === "parakeet-v2")!;
    expect(pk.downloading).toBe(true);
    expect(pk.pct).toBe(32);
  });
  it("Runs on is words only (owner Q3: no CPU/GPU switch)", () => {
    expect(runsOnText("auto")).toBe("Commands on the processor · recordings on the graphics card");
    expect(runsOnText(null)).toBeNull();
  });
});

describe("P11 job notes (57b, 57g, owner Q2)", () => {
  it("a language fallback", () => {
    expect(fallbackNote(job({ model_requested: "parakeet-v2", fallback_reason: "not_english", language: "ar", model: "large-v3", model_parts: [{ model: "large-v3", audio_sec: 60, chunks: 1 }] })))
      .toEqual({ asked: "Asked for Parakeet v2", why: "Arabic detected", ran: "transcribed with Large-v3" });
    expect(fallbackNote(job({ model_requested: "parakeet-v2", fallback_reason: "not_english", language: "ar", language_source: "chosen", model: "turbo" }))!.why).toBe("Arabic chosen");
  });
  it("a mixed job: 2 of 3 parts English · the rest transcribed with Large-v3", () => {
    const j = job({ model_requested: "parakeet-v2", fallback_reason: "not_english", model: "parakeet-v2",
      model_parts: [{ model: "parakeet-v2", audio_sec: 1800, chunks: 2 }, { model: "large-v3", audio_sec: 900, chunks: 1 }] });
    const n = fallbackNote(j)!;
    expect(`${n.asked} · ${n.why} · ${n.ran}`).toBe("Asked for Parakeet v2 · 2 of 3 parts English · the rest transcribed with Large-v3");
    expect(jobModelLabel(j)).toBe("Parakeet v2 + Large-v3");
    expect(fallbackFrom(j)).toBeNull();
  });
  it("no strip for a plain job or a Parakeet job that ran on Parakeet", () => {
    expect(fallbackNote(job())).toBeNull();
    expect(fallbackNote(job({ model_requested: "parakeet-v2", model: "parakeet-v2" }))).toBeNull();
  });
  it("renders the neutral strip and the Dictionary line", () => {
    render(<ModelNotes job={job({ model_requested: "parakeet-v2", fallback_reason: "unavailable", model: "large-v3", vocab_skipped: "parakeet_no_prompt" })} />);
    const notes = screen.getAllByRole("note");
    expect(notes[0]).toHaveTextContent("Asked for Parakeet v2 · Parakeet v2 isn't available on this worker · transcribed with Large-v3");
    expect(notes[1]).toHaveTextContent("Dictionary not used — Parakeet v2 can't take a word list.");
  });
});

describe("#93 Cohere job notes", () => {
  it("cohere_no_prompt: the Dictionary line", () => {
    render(<ModelNotes job={job({ vocab_skipped: "cohere_no_prompt" })} />);
    expect(screen.getByRole("note")).toHaveTextContent("Dictionary not used — Cohere Transcribe 2 can't take a word list.");
  });
  it("model_note as-is, hidden when the timings note already says it", () => {
    const { rerender } = render(<ModelNotes job={job({ model_note: "Too short for Cohere Transcribe 2 — transcribed with Turbo" })} />);
    expect(screen.getByRole("note")).toHaveTextContent("Too short for Cohere Transcribe 2 — transcribed with Turbo");
    rerender(<ModelNotes job={job({ model_note: "[sample] timings", timestamps_approximate: true })} />);
    expect(screen.queryByRole("note")).toBeNull();
  });
});

describe("P11 History (57i)", () => {
  const j = (o: Partial<Job>) => ({ ...job(), ...o }) as Job;
  it("Model column + fallback line", () => {
    const fb = j({ model: "large-v3", model_requested: "parakeet-v2", fallback_reason: "not_english", model_parts: [{ model: "large-v3", audio_sec: 60, chunks: 1 }] });
    expect(modelLabelOf(fb)).toBe("Large-v3");
    expect(modelFallbackOf(fb)).toBe("fallback from Parakeet v2");
    expect(modelLabelOf(j({ model: "parakeet-v2" }))).toBe("Parakeet v2");
  });
  it("filters: Parakeet v2 finds mixed jobs too, Fell back to Whisper is local, both survive the URL", () => {
    const pk = j({ model: "parakeet-v2" });
    const mixed = j({ model: "large-v3", model_requested: "parakeet-v2", fallback_reason: "not_english", model_parts: [{ model: "parakeet-v2", audio_sec: 30, chunks: 1 }, { model: "large-v3", audio_sec: 60, chunks: 2 }] });
    const plain = j({ model: "turbo" });
    expect([pk, mixed, plain].map((x) => passesLocalFilters(x, { model: "parakeet-v2", source: "" }))).toEqual([true, true, false]);
    expect([pk, mixed, plain].map((x) => passesLocalFilters(x, { model: "fallback", source: "" }))).toEqual([false, true, false]);
    expect(passesLocalFilters(mixed, { model: "large-v3", source: "" })).toBe(true);
    expect(MODEL_OPTIONS.map((o) => o.label)).toContain("Fell back to Whisper");
    expect(parseHistoryFilters("model=fallback").model).toBe("fallback");
    expect(parseHistoryFilters("model=parakeet-v2").model).toBe("parakeet-v2");
  });
});

describe("P11 Compare + Live rules (57e, 57f)", () => {
  it("Parakeet is greyed on a non-English recording, picked on an English one", () => {
    const ms = workerModels(health(), [cuda()]);
    const ar = compareChoices("large-v3", ms, { language: "ar" });
    expect(ar).toEqual([{ key: "turbo", why: null }, { key: "parakeet-v2", why: "English only — this recording is Arabic" }]);
    expect(defaultCompare("large-v3", ar)).toBe("turbo");
    const en = compareChoices("large-v3", ms, { language: "en" });
    expect(defaultCompare("large-v3", en)).toBe("parakeet-v2");
    expect(compareChoices("large-v3", ms, { language: null })[1].why).toBe("English only — this recording's language isn't known");
  });
  it("Live runs Parakeet only with English", () => {
    expect(liveModelFor("parakeet-v2", "en")).toBe("parakeet-v2");
    expect(liveModelFor("parakeet-v2", "auto")).toBe("turbo");
    expect(liveModelFor("parakeet-v2", "ar")).toBe("turbo");
    expect(liveModelFor("large-v3", "ar")).toBe("large-v3");
    const ms = workerModels(health(), [cuda()]);
    expect(parakeetLiveHint(ms, "auto", "turbo")).toBe("Parakeet v2: set the language to English to use it live");
  });
});

// ---------------------------------------------------------------- screens
describe("System → Models (57a, 57d, 57h)", () => {
  it("the Parakeet row: English only chip, licence, a read-only Runs on line and no CPU/GPU switch", () => {
    linux();
    render(<ModelsSection />);
    const row = screen.getByText("Parakeet v2", { selector: ".mnm" }).closest(".mrow") as HTMLElement;
    expect(within(row).getByText("English only")).toBeInTheDocument();
    expect(within(row).getByText("NVIDIA Parakeet TDT 0.6B v2 · CC-BY-4.0")).toBeInTheDocument();
    expect(within(row).getByText("Commands on the processor · recordings on the graphics card")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /^(CPU|GPU)$/ })).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /Run it on the CPU/ })).not.toBeInTheDocument();
    expect(within(row).getByText("installed")).toBeInTheDocument();
  });
  it("QA S1: the Runs on line follows the worker's Parakeet provider, not the host platform", () => {
    act(() => setStateForTests({ host: { ...linuxHost, platform: "darwin" } as HostInfo, hostStatus: "ok", workers: [cuda()], health: health(), settings: settings() }));
    render(<ModelsSection />);
    const row = screen.getByText("Parakeet v2", { selector: ".mnm" }).closest(".mrow") as HTMLElement;
    expect(within(row).getByText("Commands on the processor · recordings on the graphics card")).toBeInTheDocument();
  });
  it("a worker without Parakeet: Not available on <worker> — update the worker, no Download", () => {
    linux({ workers: [cuda({}, whisperRows())] });
    render(<ModelsSection />);
    const row = screen.getByText("Parakeet v2", { selector: ".mnm" }).closest(".mrow") as HTMLElement;
    expect(within(row).getByText("Not available on gpu-laptop — update the worker")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /Download/ })).not.toBeInTheDocument();
    // a model the worker can't run is not a default either
    expect(screen.queryByRole("radio", { name: /Parakeet v2/ })).not.toBeInTheDocument();
  });
  it("not downloaded: Download goes to the worker with Parakeet's own id", async () => {
    linux({ workers: [cuda({}, [...whisperRows(), pkRow({ present: false })])] });
    const dl = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const row = screen.getByText("Parakeet v2", { selector: ".mnm" }).closest(".mrow") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: /Download/ }));
    await waitFor(() => expect(dl).toHaveBeenCalledWith("wk_cuda", "parakeet-tdt-0.6b-v2"));
    expect(screen.getAllByRole("radio", { name: /Parakeet v2/ })[0]).toBeDisabled();
  });
  it("radios gain Parakeet v2 (English); as Final it shows the fallback picker, which saves parakeet_fallback_model", async () => {
    linux({ settings: { final_model: "parakeet-v2" } });
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue(settings({ final_model: "parakeet-v2", parakeet_fallback_model: "turbo" }));
    render(<ModelsSection />);
    const finals = screen.getByRole("group", { name: "Final transcripts:" });
    expect(within(finals).getByRole("radio", { name: /^Parakeet v2\s*\(English\)$/ })).toBeChecked();
    expect(within(screen.getByRole("group", { name: "Live:" })).getByRole("radio", { name: /^Parakeet v2\s*\(English\)$/ })).not.toBeChecked();
    const fb = within(finals).getByRole("combobox", { name: "Other languages use" });
    expect(fb).toHaveDisplayValue("Large-v3");
    fireEvent.change(fb, { target: { value: "turbo" } });
    await waitFor(() => expect(save).toHaveBeenCalledWith({ parakeet_fallback_model: "turbo" }));
    expect(screen.getByText(/Parakeet v2 is English only: Arabic, and anything Auto doesn't hear as English/)).toBeInTheDocument();
  });
  it("the fallback picker offers Cohere on a worker that has it, and saves parakeet_fallback_model: cohere", async () => {
    const coRow: WorkerModelRow = { id: "cohere-transcribe-2", name: "cohere-transcribe-2", present: true, loaded: false, size_bytes: 2.3e9, default: false, downloadable: true };
    linux({ workers: [cuda({}, [...whisperRows(), pkRow(), coRow])], settings: { final_model: "parakeet-v2" } });
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue(settings({ final_model: "parakeet-v2", parakeet_fallback_model: "cohere" }));
    render(<ModelsSection />);
    const fb = screen.getByRole("combobox", { name: "Other languages use" });
    expect(within(fb).getByRole("option", { name: "Cohere Transcribe 2 (best for Arabic)" })).toBeEnabled();
    fireEvent.change(fb, { target: { value: "cohere" } });
    await waitFor(() => expect(save).toHaveBeenCalledWith({ parakeet_fallback_model: "cohere" }));
  });
  it("no Cohere in the fallback picker when the worker doesn't offer it; fallbackOf keeps cohere", () => {
    linux({ settings: { final_model: "parakeet-v2" } });
    render(<ModelsSection />);
    const fb = screen.getByRole("combobox", { name: "Other languages use" });
    expect(within(fb).queryByRole("option", { name: /Cohere/ })).not.toBeInTheDocument();
    expect(fallbackOf(settings({ parakeet_fallback_model: "cohere" }))).toBe("cohere");
  });
});

describe("Transcribe → Options (57c, 57g, 57f)", () => {
  const open = () => {
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
  };
  it("the Model select is grouped, Parakeet labelled English only", () => {
    linux();
    render(<ModelSelect value="" onChange={() => {}} />);
    const sel = screen.getByRole("combobox", { name: "Model" });
    const groups = sel.querySelectorAll("optgroup");
    expect([...groups].map((g) => g.label)).toEqual(["Any language", "English only"]);
    expect(within(sel).getByRole("option", { name: "Parakeet v2 (English only)" })).not.toBeDisabled();
  });
  it("not downloaded: greyed with the reason", () => {
    linux({ workers: [cuda({}, [...whisperRows(), pkRow({ present: false })])] });
    render(<ModelSelect value="" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Parakeet v2 (English only) · not downloaded" })).toBeDisabled();
  });
  it("Auto: the routing note and the summary; Arabic: its own note; English: the names field is read-only", () => {
    linux({ settings: { final_model: "parakeet-v2" } });
    open();
    expect(screen.getByRole("note")).toHaveTextContent("Auto: English → Parakeet v2 · anything else → Large-v3. Change");
    expect(screen.getByRole("link", { name: "Change" })).toHaveAttribute("href", "#/system?tab=models");
    expect(document.querySelector(".sum")).toHaveTextContent("Default · Parakeet v2, else Large-v3");
    fireEvent.click(screen.getByRole("button", { name: "Arabic" }));
    expect(screen.getByRole("note")).toHaveTextContent("Arabic uses Large-v3 — Parakeet v2 is English only.");
    expect(document.querySelector(".sum")).toHaveTextContent("Default · Large-v3");
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    const names = screen.getByPlaceholderText("Names & terms — Parakeet v2 doesn't use them");
    expect(names).toHaveAttribute("readonly");
    expect(screen.getByRole("note")).toHaveTextContent("Dictionary not used — Parakeet v2 can't take a word list. Pick a Whisper model if names matter.");
  });
  it("a Whisper model shows no Parakeet note", () => {
    linux();
    open();
    expect(screen.queryByRole("note")).not.toBeInTheDocument();
  });
  it("Live: Parakeet disabled with Auto, enabled with English", () => {
    localStorage.setItem("liveOn", "on");
    linux();
    const { rerender } = render(<RecorderProvider confirmFn={() => true}><LiveModelSeg language="auto" /></RecorderProvider>);
    expect(screen.getByRole("button", { name: "Parakeet v2" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Parakeet v2" })).toHaveAttribute("title", "Set the language to English to use Parakeet v2 live");
    rerender(<RecorderProvider confirmFn={() => true}><LiveModelSeg language="en" /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Parakeet v2" }));
    expect(screen.getByRole("button", { name: "Parakeet v2" })).toHaveAttribute("aria-pressed", "true");
    expect(localStorage.getItem("liveModel")).toBe("parakeet-v2");
    // leaving English puts Live on Turbo (the stored choice is kept for the next English take)
    rerender(<RecorderProvider confirmFn={() => true}><LiveModelSeg language="ar" /></RecorderProvider>);
    expect(screen.getByRole("button", { name: "Turbo" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("Compare tab (57e)", () => {
  const variant = (o: Partial<Variant> = {}): Variant => ({ model: "turbo", status: "done", progress: 1, eta_sec: null, processing_sec: 10, speed_x: 40, error: null, segments: [], ...o });
  it("English job: Compare with Parakeet v2 by default", async () => {
    linux();
    act(() => setStateForTests({ details: { j1: job() } }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    render(<ComparePanel jobId="j1" />);
    expect(await screen.findByRole("button", { name: "Run Parakeet v2" })).toBeInTheDocument();
    const pick = screen.getByRole("combobox", { name: "Compare with" });
    expect(pick).toHaveDisplayValue("Parakeet v2");
    fireEvent.change(pick, { target: { value: "turbo" } });
    expect(screen.getByRole("button", { name: "Run Turbo" })).toBeInTheDocument();
  });
  it("Arabic job: Parakeet greyed with the reason, Turbo picked", async () => {
    linux();
    act(() => setStateForTests({ details: { j1: job({ language: "ar" }) } }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    const start = vi.spyOn(api, "startVariant").mockResolvedValue(variant({ status: "queued", segments: undefined }));
    render(<ComparePanel jobId="j1" />);
    fireEvent.click(await screen.findByRole("button", { name: "Run Turbo" }));
    expect(screen.getByRole("option", { name: "Parakeet v2 · English only — this recording is Arabic" })).toBeDisabled();
    await waitFor(() => expect(start).toHaveBeenCalledWith("j1", "turbo"));
  });
});

describe("API page (57k)", () => {
  it("lists Parakeet's id with its limits", () => {
    linux();
    render(<ApiDocsPage />);
    expect(screen.getAllByText("parakeet-tdt-0.6b-v2").length).toBeGreaterThan(0);
    expect(screen.getByText(/English only · no prompt/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- P11 S1b: Parakeet on the Mac (native MLX worker)
describe("P11 S1b: a native Mac worker that lists parakeet-tdt-0.6b-v2 offers Parakeet v2", () => {
  // [sample] the Mac app's /api/health: the app lists only the Whisper keys; the Parakeet row comes from /api/workers.
  const macModels = (): WorkerModel[] => [
    { key: "turbo", model_id: "mlx-community/whisper-large-v3-turbo", name: "large-v3-turbo", size_bytes: 1.614e9, installed: true, loaded: false, download: null, live_delay_sec: null },
    { key: "large-v3", model_id: "mlx-community/whisper-large-v3-mlx", name: "large-v3", size_bytes: 3.08e9, installed: true, loaded: false, download: null, live_delay_sec: null },
  ];
  const macHealth = () => health({ backend: "mlx", model_id: "mlx-community/whisper-large-v3-turbo", models: macModels(), lmstudio: true });
  const macRows = (pk = true): WorkerModelRow[] => [
    { id: "mlx-community/whisper-large-v3-turbo", name: "large-v3-turbo", present: true, loaded: false, size_bytes: 1.614e9, default: true, engine: "whisper" },
    { id: "mlx-community/whisper-large-v3-mlx", name: "large-v3", present: true, loaded: false, size_bytes: 3.08e9, default: false, engine: "whisper" },
    ...(pk ? [pkRow({ repo_id: "mlx-community/parakeet-tdt-0.6b-v2", provider: "mlx", cpu_max_audio_s: undefined, downloadable: false, disk_mb: undefined, can_remove: undefined } as Partial<WorkerModelRow>)] : []),
  ];
  const macWorker = (pk = true): WorkerInfo => ({ ...mac(), models: macRows(pk) });
  const darwin = (o: { pk?: boolean; settings?: Partial<Settings> } = {}) =>
    act(() => setStateForTests({ host: { ...linuxHost, platform: "darwin" } as HostInfo, hostStatus: "ok", workers: [macWorker(o.pk ?? true)], health: macHealth(), settings: settings(o.settings) }));

  it("lib: listed when the row is there; hidden (never 'update the worker') without the add-on", () => {
    expect(parakeetHome(macWorker())).toBe("listed");
    expect(parakeetHome(macWorker(false))).toBe("none");
    const v = workerModels(macHealth(), [macWorker()]);
    expect(v.map((m) => [m.key, m.installed, m.offered])).toEqual([["turbo", true, true], ["large-v3", true, true], ["parakeet-v2", true, true]]);
    expect(workerModels(macHealth(), [macWorker(false)]).map((m) => m.key)).toEqual(["turbo", "large-v3"]);
  });
  it("System → Models: the Parakeet v2 row is installed, with no Runs on line, no Download and no Remove", () => {
    darwin();
    render(<ModelsSection />);
    const row = screen.getByText("Parakeet v2", { selector: ".mnm" }).closest(".mrow") as HTMLElement;
    expect(within(row).getByText("installed")).toBeInTheDocument();
    expect(within(row).getByText("English only")).toBeInTheDocument();
    expect(within(row).queryByText(/Runs on/)).not.toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /Download|Remove/ })).not.toBeInTheDocument();
    expect(within(row).queryByText(/update the worker/)).not.toBeInTheDocument();
  });
  it("the Final transcripts radio offers Parakeet v2 and, picked, shows the fallback picker", () => {
    darwin({ settings: { final_model: "parakeet-v2" } });
    render(<ModelsSection />);
    const finals = screen.getByRole("group", { name: "Final transcripts:" });
    expect(within(finals).getByRole("radio", { name: /^Parakeet v2\s*\(English\)$/ })).toBeChecked();
    expect(within(finals).getByRole("combobox", { name: "Other languages use" })).toHaveDisplayValue("Large-v3");
  });
  it("Transcribe's Model select offers Parakeet v2 (English only)", () => {
    darwin();
    render(<ModelSelect value="" onChange={() => {}} />);
    expect(screen.getByRole("option", { name: "Parakeet v2 (English only)" })).not.toBeDisabled();
  });
  it("without the add-on the Mac keeps the two Whisper rows and no Parakeet radio", () => {
    darwin({ pk: false });
    render(<ModelsSection />);
    expect(screen.queryByText("Parakeet v2", { selector: ".mnm" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Parakeet v2/ })).not.toBeInTheDocument();
  });
});
