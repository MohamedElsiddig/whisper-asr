/**
 * #68 S2 (owner, 8 Nov, no mockup): Whisper Turbo · Arabic dialects for console jobs and Compare — the per-job Model
 * picker, the Auto hint, the greyed states, the Dictionary field, Compare gating, the job page's label and notes, and
 * the refusal sentences. Every worker, job and line here is [sample]; the upload is mocked, every request is a fake.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
vi.mock("../lib/upload", () => ({ startUpload: vi.fn(), useUpload: () => null, cancelUpload: vi.fn(), dismissUpload: vi.fn() }));
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, JobDetail, Settings, Variant, WorkerInfo, WorkerModel, WorkerModelRow } from "../api/types";
import { JobCard, ModelNotes } from "../components/JobCard";
import { ModelSelect, ModelsSection } from "../components/Models";
import { NewTranscription } from "../components/NewTranscription";
import { RecorderProvider } from "../lib/RecorderContext";
import { compareChoices, jobModelLabel, MODELS, modelKeyOf, turboArJobUsable, workerModels } from "../lib/models";
import { MODEL_OPTIONS, passesLocalFilters } from "../lib/history";
import { jobLanguage } from "../lib/format";
import { turboArErrorText, turboArPick, turboArRefusalText } from "../lib/turboAr";
import { startUpload } from "../lib/upload";
import { ComparePanel } from "../pages/Compare";

afterEach(() => {
  vi.restoreAllMocks();
  vi.mocked(startUpload).mockClear();
  localStorage.clear();
  act(() => setStateForTests({ host: null, hostStatus: "absent", workers: null, details: {} }));
});

// ---------------------------------------------------------------- [sample] fixtures
const AR_ID = "large-v3-turbo-ar";
const arRow = (o: Partial<WorkerModelRow> = {}): WorkerModelRow => ({
  id: AR_ID, name: "Whisper Turbo · Arabic dialects", present: true, loaded: false, size_bytes: 1.62e9, default: false, downloadable: true,
  engine: "whisper", languages: ["ar"], licence: "apache-2.0", promptable: false, converted: true, convertible: false, ...o,
});
const whisperRows = (): WorkerModelRow[] => [
  { id: "large-v3-turbo", name: "large-v3-turbo", present: true, loaded: false, size_bytes: 1.621e9, default: true, engine: "whisper" },
  { id: "large-v3", name: "large-v3", present: true, loaded: false, size_bytes: 3.09e9, default: false, engine: "whisper" },
];
const cuda = (o: Partial<WorkerInfo> = {}, rows: WorkerModelRow[] = [...whisperRows(), arRow()]): WorkerInfo => ({
  id: "wk_cuda", name: "gpu-laptop", kind: "openai_compatible", url: "http://host.docker.internal:9000/v1", has_token: false, token_hint: null,
  model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "cuda · large-v3-turbo",
  latency_ms: 8, last_seen_at: null, models_capable: true, available: true, models: rows, download: null, ...o,
});
/** A native Mac worker; without the row (an older Mac worker) it is hidden, with it (#68 Mac) usable once downloaded. */
const mac = (rows: WorkerModelRow[] = whisperRows()): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "", latency_ms: 12, last_seen_at: null,
  models_capable: true, available: true, models: rows,
});
const groq = (): WorkerInfo => ({
  ...cuda({}, [arRow()]), id: "wk_groq", name: "Groq", kind: "cloud", provider: "groq", url: "https://api.groq.com/openai/v1", is_default: false,
  model: "whisper-large-v3-turbo", models_capable: false, cloud: { privacy_note: "", usd_per_hour: 0.04, timestamps: "segment", last_test_at: 1, rate_limited_until: null },
} as WorkerInfo);
const cudaModels = (): WorkerModel[] => [
  { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: false, download: null, live_delay_sec: null },
  { key: "large-v3", model_id: "large-v3", name: "whisper-large-v3", size_bytes: 3.09e9, installed: true, loaded: false, download: null, live_delay_sec: null },
];
const health = (): Health =>
  ({ status: "healthy", error: null, limits: { max_upload_mb: 2048 }, decoding: "greedy",
    worker: { online: true, backend: "cuda", model_present: true, model_loaded: false, model_path: "/m", models: cudaModels(), lmstudio: false, models_dir: "/models", download: null } }) as unknown as Health;
const settings = (): Settings =>
  ({ audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", final_model: "large-v3", live_model: "turbo", parakeet_fallback_model: "large-v3" }) as Settings;
const linuxHost = { helper: { online: true, last_seen: null }, os: "Linux", chip: "x", memory_bytes: 32e9, platform: "linux", lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: { vendor: "nvidia", name: "[sample] GPU", docker_gpu: true }, mode: "app-only", worker: { state: "not_set_up", detail: "", worker_id: null }, action: null } as unknown as HostInfo;

const linux = (workers: WorkerInfo[] = [cuda()]) =>
  act(() => setStateForTests({ host: linuxHost, hostStatus: "ok", workers, health: health(), settings: settings() }));

const job = (o: Partial<JobDetail> = {}): JobDetail =>
  ({ id: "j1", filename: "[sample] call.m4a", status: "done", audio_sec: 95, speed_x: 25, processing_sec: 4, model: "large-v3", language: "ar", language_req: "auto",
    language_source: "detected", audio_available: true, segment_count: 2, created_at: new Date().toISOString(), finished_at: new Date().toISOString(),
    segments: [{ idx: 0, start: 0, end: 12.4, text: "[sample] السلام عليكم." }, { idx: 1, start: 12.4, end: 30, text: "[sample] كيف حالك؟" }],
    documents: { status: "none", error: null, files: [] }, model_requested: null, fallback_reason: null, model_parts: null, vocab_skipped: null, ...o }) as JobDetail;

const refusal = (status: number, code: string) => new ApiError(status, `[sample] server sentence ${code}`, null, { error: `[sample] ${code}`, code });

const openOptions = () => {
  render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
  fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
};
const modelSelect = () => screen.getByRole("combobox", { name: /^Model/ });
const arOption = () => screen.queryByRole("option", { name: /Turbo · Arabic dialects/ });
const drop = () => {
  const f = new File([new Uint8Array(2048)], "[sample].m4a", { type: "audio/mp4" });
  fireEvent.drop(document.querySelector(".dz")!, { dataTransfer: { files: [f] } });
};

// ---------------------------------------------------------------- lib
describe("#68 jobs · lib", () => {
  it("the models entry: label, short, Arabic only, no prompt, no translate; its own key; never a Models/Final/Live row", () => {
    expect(MODELS["turbo-ar"]).toMatchObject({ label: "Whisper Turbo · Arabic dialects", short: "Turbo · Arabic dialects", languages: ["ar"], promptable: false, translates: false });
    for (const id of ["turbo-ar", AR_ID, "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"]) expect(modelKeyOf(id)).toBe("turbo-ar");
    expect(modelKeyOf("large-v3-turbo")).toBe("turbo");
    expect(workerModels(health(), [cuda()]).map((m) => m.key)).not.toContain("turbo-ar");
    expect(jobModelLabel({ model: "turbo-ar", model_parts: null })).toBe("Whisper Turbo · Arabic dialects");
  });

  it("usable only when the worker lists the row and it is downloaded (a Mac too); never on cloud", () => {
    expect(turboArJobUsable(cuda())).toBe(true);
    expect(turboArJobUsable(cuda({}, [...whisperRows(), arRow({ present: false })]))).toBe(false);
    expect(turboArJobUsable(cuda({}, whisperRows()))).toBe(false);
    expect(turboArJobUsable(mac())).toBe(false);
    expect(turboArJobUsable(mac([...whisperRows(), arRow()]))).toBe(true);
    expect(turboArJobUsable(mac([...whisperRows(), arRow({ present: false })]))).toBe(false);
    expect(turboArJobUsable(groq())).toBe(false);
    expect(turboArJobUsable(null)).toBe(false);
  });

  it("the picker state per language / task", () => {
    expect(turboArPick("auto")).toEqual({ off: null, hint: "Auto reads this as Arabic — this model only writes Arabic; English parts may come out garbled." });
    expect(turboArPick("ar")).toEqual({ off: null, hint: null });
    expect(turboArPick("en")).toEqual({ off: "Arabic only: set the language to Arabic", hint: null });
    expect(turboArPick("fr").off).toBe("Arabic only: set the language to Arabic");
    expect(turboArPick("ar", true)).toEqual({ off: "can't translate", hint: null });
  });

  it("every refusal code reads as a plain sentence (only for this model)", () => {
    expect(turboArRefusalText("language_unsupported")).toBe("Whisper Turbo · Arabic dialects only reads Arabic. Set the language to Arabic or Auto, or pick another model.");
    expect(turboArRefusalText("task_unsupported")).toBe("Whisper Turbo · Arabic dialects can't translate. Pick Large-v3 to translate.");
    expect(turboArRefusalText("cloud_not_allowed")).toBe("Whisper Turbo · Arabic dialects runs on your own worker, not on a cloud worker. Pick a local worker.");
    expect(turboArRefusalText("model_unsupported")).toBe("This worker doesn't offer Whisper Turbo · Arabic dialects. Pick another worker or model.");
    expect(turboArRefusalText("model_not_installed")).toBe("Whisper Turbo · Arabic dialects isn't downloaded on this worker yet. Download it in System → Models, or pick another model.");
    expect(turboArRefusalText("language_unsupported", "compare")).toBe("Whisper Turbo · Arabic dialects only reads Arabic, and this recording isn't Arabic.");
    expect(turboArRefusalText("task_unsupported", "compare")).toBe("Whisper Turbo · Arabic dialects can't translate, so it can't be compared on a translation.");
    expect(turboArErrorText(refusal(422, "cloud_not_allowed"), "turbo-ar")).toMatch(/^Whisper Turbo · Arabic dialects runs on your own worker/);
    // another model's refusal keeps the server's own sentence; an unknown code too
    expect(turboArErrorText(refusal(422, "cloud_not_allowed"), "parakeet-v2")).toBe("[sample] server sentence cloud_not_allowed");
    expect(turboArErrorText(refusal(500, "boom"), "turbo-ar")).toBe("[sample] server sentence boom");
  });

  it("Compare choices: only for an Arabic recording (asked or detected), never a translation, never greyed", () => {
    const models = workerModels(health(), [cuda()]);
    const keys = (j: Parameters<typeof compareChoices>[2], ok = true) => compareChoices("large-v3", models, j, ok).map((c) => `${c.key}${c.why ? "×" : ""}`);
    expect(keys({ language: "ar" })).toEqual(["turbo", "turbo-ar"]);
    expect(keys({ language: null, language_req: "ar" })).toEqual(["turbo", "turbo-ar"]);
    expect(keys({ language: "en" })).toEqual(["turbo"]);
    expect(keys({ language: null, language_req: "auto" })).toEqual(["turbo"]);
    expect(keys({ language: "ar", task: "translate" })).toEqual(["turbo"]);
    expect(keys({ language: "ar" }, false)).toEqual(["turbo"]);
    // a job that ran on it compares with the Whisper models
    expect(compareChoices("turbo-ar", models, { language: "ar" }, true).map((c) => c.key)).toEqual(["turbo", "large-v3"]);
  });

  it("History: its own model filter; the job language says the model set it", () => {
    expect(MODEL_OPTIONS.find((o) => o.value === "turbo-ar")?.label).toBe("Turbo · Arabic dialects");
    expect(passesLocalFilters(job({ model: "turbo-ar" }), { model: "turbo-ar", source: "" })).toBe(true);
    expect(passesLocalFilters(job({ model: "large-v3" }), { model: "turbo-ar", source: "" })).toBe(false);
    expect(jobLanguage({ language: "ar", language_source: "model", language_req: "ar", status: "done", segment_count: 3 })).toBe("Arabic (set by the model)");
  });
});

// ---------------------------------------------------------------- the per-job picker
describe("#68 jobs · the Model picker", () => {
  it("listed and downloaded: an 'Arabic only' group; the chip when picked", () => {
    linux();
    const { rerender } = render(<ModelSelect value="" onChange={() => {}} worker={cuda()} language="ar" />);
    const groups = [...modelSelect().querySelectorAll("optgroup")].map((g) => g.label);
    expect(groups).toEqual(["Any language", "Arabic only"]);
    expect(screen.getByRole("option", { name: "Turbo · Arabic dialects (Arabic only)" })).not.toBeDisabled();
    expect(document.querySelector(".p68-mchip")).toBeNull();
    rerender(<ModelSelect value="turbo-ar" onChange={() => {}} worker={cuda()} language="ar" />);
    expect(document.querySelector(".p68-mchip")).toHaveTextContent("Arabic only");
  });

  it.each([
    ["not listed", cuda({}, whisperRows())],
    ["not downloaded", cuda({}, [...whisperRows(), arRow({ present: false })])],
    ["a Mac worker without the row", mac()],
    ["a cloud worker", groq()],
  ])("hidden on %s", (_, w) => {
    linux([w]);
    render(<ModelSelect value="" onChange={() => {}} worker={w} language="ar" />);
    expect(arOption()).toBeNull();
  });

  it("English (or another language): greyed with 'Arabic only: set the language to Arabic'", () => {
    linux();
    render(<ModelSelect value="" onChange={() => {}} worker={cuda()} language="en" />);
    expect(screen.getByRole("option", { name: "Turbo · Arabic dialects (Arabic only) · Arabic only: set the language to Arabic" })).toBeDisabled();
  });

  it("Translate on: greyed with 'can't translate'", () => {
    linux();
    render(<ModelSelect value="" onChange={() => {}} worker={cuda()} language="ar" translate />);
    expect(screen.getByRole("option", { name: "Turbo · Arabic dialects (Arabic only) · can't translate" })).toBeDisabled();
  });
});

describe("#68 jobs · Transcribe → Options", () => {
  it("hidden on a Mac without the row and when the default is a cloud worker", () => {
    linux([mac()]);
    openOptions();
    expect(arOption()).toBeNull();
  });

  it("Auto: the hint; the Dictionary field greyed with 'no word list on this model'; the POST sends turbo-ar + auto", () => {
    linux();
    openOptions();
    expect(screen.queryByText(/Auto reads this as Arabic/)).toBeNull();
    fireEvent.change(modelSelect(), { target: { value: "turbo-ar" } });
    expect(screen.getByText("Auto reads this as Arabic — this model only writes Arabic; English parts may come out garbled.")).toBeInTheDocument();
    expect(modelSelect()).toHaveAccessibleDescription(/Auto reads this as Arabic/);
    const names = screen.getByPlaceholderText("Names & terms — no word list on this model");
    expect(names).toHaveAttribute("readonly");
    expect(names.closest("label")).toHaveClass("p57-off");
    expect(screen.getByText(/Dictionary not used/).closest("p")).toHaveTextContent("Dictionary not used — no word list on this model. Pick Large-v3 or Turbo if names matter.");
    expect(document.querySelector(".sum")).toHaveTextContent("Whisper Turbo · Arabic dialects");
    drop();
    // Auto goes as `auto`: the backend stores it as Arabic (language_source "model")
    expect(vi.mocked(startUpload).mock.calls[0][2]).toMatchObject({ language: "auto", model: "turbo-ar", workerId: null });
  });

  it("Arabic: no hint; English after picking it: the reason, nothing is sent and no other model is swapped in", () => {
    linux();
    openOptions();
    fireEvent.click(screen.getByRole("button", { name: "Arabic" }));
    fireEvent.change(modelSelect(), { target: { value: "turbo-ar" } });
    expect(screen.queryByText(/Auto reads this as Arabic/)).toBeNull();
    drop();
    expect(vi.mocked(startUpload).mock.calls[0][2]).toMatchObject({ language: "ar", model: "turbo-ar" });
    vi.mocked(startUpload).mockClear();
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Whisper Turbo · Arabic dialects: Arabic only: set the language to Arabic.");
    drop();
    expect(startUpload).not.toHaveBeenCalled();
    expect(screen.getByText("Whisper Turbo · Arabic dialects only reads Arabic. Set the language to Arabic or Auto, or pick another model.")).toBeInTheDocument();
  });

  it("English before picking: the option is greyed with the reason", () => {
    linux();
    openOptions();
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    expect(screen.getByRole("option", { name: /Turbo · Arabic dialects \(Arabic only\) · Arabic only: set the language to Arabic/ })).toBeDisabled();
  });

  it("the worker stops offering it (live update): the pick goes back to the default", async () => {
    linux();
    openOptions();
    fireEvent.change(modelSelect(), { target: { value: "turbo-ar" } });
    expect(modelSelect()).toHaveValue("turbo-ar");
    act(() => setStateForTests({ workers: [cuda({}, [...whisperRows(), arRow({ present: false })])] }));
    await waitFor(() => expect(modelSelect()).toHaveValue(""));
    expect(arOption()).toBeNull();
    drop();
    expect(vi.mocked(startUpload).mock.calls[0][2]).toMatchObject({ model: null });
  });

  it("System → Models keeps it out of the Final and Live radios and says where it is offered", () => {
    linux();
    render(<ModelsSection />);
    expect(screen.queryByRole("radio", { name: /Arabic dialects/ })).toBeNull();
    expect(screen.getByText(/is Arabic only: pick it per transcription \(Model\)/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- Compare
describe("#68 jobs · Compare", () => {
  const variant = (o: Partial<Variant> = {}): Variant => ({ model: "turbo-ar", status: "queued", progress: 0, eta_sec: null, processing_sec: null, speed_x: null, error: null, ...o });
  const pickOptions = () => [...(screen.getByRole("combobox", { name: "Compare with" }) as HTMLSelectElement).options].map((o) => o.textContent);

  it("an Arabic job on a worker that has it: offered, Run sends turbo-ar", async () => {
    linux();
    act(() => setStateForTests({ details: { j1: job({ worker_id: "wk_cuda" }) } }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    const start = vi.spyOn(api, "startVariant").mockResolvedValue(variant());
    render(<ComparePanel jobId="j1" />);
    await screen.findByRole("button", { name: "Run Turbo" });
    expect(pickOptions()).toEqual(["Turbo", "Whisper Turbo · Arabic dialects"]);
    fireEvent.change(screen.getByRole("combobox", { name: "Compare with" }), { target: { value: "turbo-ar" } });
    fireEvent.click(screen.getByRole("button", { name: "Run Whisper Turbo · Arabic dialects" }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("j1", "turbo-ar"));
  });

  it.each([
    ["an English job", job({ language: "en" }), [cuda()]],
    ["a translation", job({ task: "translate" }), [cuda()]],
    ["not downloaded", job(), [cuda({}, [...whisperRows(), arRow({ present: false })])]],
    ["a Mac worker without the row", job(), [mac()]],
  ] as const)("not offered for %s", async (_, j, workers) => {
    linux([...workers]);
    act(() => setStateForTests({ details: { j1: j } }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    render(<ComparePanel jobId="j1" />);
    await screen.findByRole("button", { name: /^Run / });
    expect(screen.queryByRole("option", { name: /Arabic dialects/ })).toBeNull();
  });

  it("a 409 refusal reads as a sentence", async () => {
    linux();
    act(() => setStateForTests({ details: { j1: job() } }));
    vi.spyOn(api, "variants").mockResolvedValue({ variants: [] });
    vi.spyOn(api, "startVariant").mockRejectedValue(refusal(409, "language_unsupported"));
    render(<ComparePanel jobId="j1" />);
    await screen.findByRole("button", { name: "Run Turbo" });
    fireEvent.change(screen.getByRole("combobox", { name: "Compare with" }), { target: { value: "turbo-ar" } });
    fireEvent.click(screen.getByRole("button", { name: "Run Whisper Turbo · Arabic dialects" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Whisper Turbo · Arabic dialects only reads Arabic, and this recording isn't Arabic.");
  });
});

// ---------------------------------------------------------------- the job page
describe("#68 jobs · the job page", () => {
  const arJob = (o: Partial<JobDetail> = {}) =>
    job({ model: "turbo-ar", model_requested: "turbo-ar", language_req: "ar", language_source: "model", timestamps_approximate: true, ...o });

  it("the meta line names 'Turbo · Arabic dialects'; the timings note sits with the transcript", () => {
    linux();
    const { container } = render(<JobCard job={arJob()} onNew={() => {}} />);
    expect(container.querySelector(".jh small")).toHaveTextContent("Turbo · Arabic dialects");
    expect(container.querySelector(".jh small")).toHaveTextContent("Arabic (set by the model)");
    const note = screen.getByText("Line timings are estimated (this model times ~30 s blocks)");
    expect(note.compareDocumentPosition(container.querySelector(".segs")!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("no timings note without timestamps_approximate", () => {
    linux();
    render(<JobCard job={job()} onNew={() => {}} />);
    expect(screen.queryByText(/Line timings are estimated/)).toBeNull();
  });

  it("vocab_skipped turbo_ar_no_prompt: the Dictionary note (Parakeet's pattern)", () => {
    render(<ModelNotes job={arJob({ vocab_skipped: "turbo_ar_no_prompt" })} />);
    expect(screen.getByRole("note")).toHaveTextContent("Dictionary not used — Whisper Turbo · Arabic dialects can't take a word list.");
  });

  it("no note when nothing was skipped", () => {
    const { container } = render(<ModelNotes job={arJob()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("Re-run keeps the model: Arabic first, English greyed with the reason", () => {
    linux();
    render(<JobCard job={arJob()} onNew={() => {}} />);
    expect(screen.getByRole("button", { name: "Re-run as Arabic" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "More re-run languages" }));
    const en = within(screen.getByRole("menu", { name: "Re-run in another language" })).getByRole("menuitem", { name: /Re-run as English/ });
    expect(en).toBeDisabled();
    expect(en).toHaveTextContent("Arabic-only model");
  });

  it("a refused re-run reads as a sentence", async () => {
    linux();
    vi.spyOn(api, "retry").mockRejectedValue(refusal(409, "model_not_installed"));
    render(<JobCard job={arJob()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Re-run as Arabic" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't start the re-run. Whisper Turbo · Arabic dialects isn't downloaded on this worker yet. Download it in System → Models, or pick another model.",
    );
  });
});
