/**
 * #68 S5 (approved 7 Nov: 68a1–68c, 68b3 = A, 68b4 = A): Whisper Turbo · Arabic dialects in System → Models and in the
 * Home Assistant listeners. Every worker, listener, address, download figure and error here is [sample]; every request
 * is a fake.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { DownloadState, Health, HostInfo, Settings, WorkerInfo, WorkerModel, WorkerModelRow, WyListener, WyOverview, WyRecentStt } from "../api/types";
import { HomeAssistantCard } from "../components/HomeAssistant";
import { ModelsSection } from "../components/Models";
import { modelKeyOf } from "../lib/models";
import { languageHintLine, turboArRow, turboArState } from "../lib/turboAr";
import { engineLabel, fallbackTag, listenerStatus, modelShort, stripText } from "../lib/wyoming";

// ---------------------------------------------------------------- [sample] fixtures
const AR_ID = "large-v3-turbo-ar";
const arRow = (o: Partial<WorkerModelRow> = {}): WorkerModelRow => ({
  id: AR_ID, name: "Whisper Turbo · Arabic dialects", present: false, loaded: false, size_bytes: 3.24e9, default: false, downloadable: true,
  engine: "whisper", languages: ["ar"], licence: "apache-2.0", promptable: false, converted: true, convertible: false, ...o,
});
const whisperRows = (): WorkerModelRow[] => [
  { id: "large-v3-turbo", name: "large-v3-turbo", present: true, loaded: false, size_bytes: 1.621e9, default: true, engine: "whisper" },
  { id: "large-v3", name: "large-v3", present: true, loaded: false, size_bytes: 3.09e9, default: false, engine: "whisper" },
  { id: "parakeet-tdt-0.6b-v2", name: "parakeet-tdt-0.6b-v2", present: true, loaded: false, size_bytes: 3.17e9, default: false, engine: "parakeet", languages: ["en"], provider: "auto" },
];
const cuda = (o: Partial<WorkerInfo> = {}, rows: WorkerModelRow[] = [...whisperRows(), arRow()]): WorkerInfo => ({
  id: "w1", name: "gpu-laptop", kind: "openai_compatible", url: "http://host.docker.internal:9000/v1", has_token: false, token_hint: null,
  model: null, is_default: true, enabled: true, builtin: false, status: "ready", device: "cuda", model_line: "cuda · large-v3-turbo",
  latency_ms: 8, last_seen_at: null, models_capable: true, available: true, models: rows, download: null, ...o,
});
const mac = (): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "", latency_ms: 12, last_seen_at: null, models_capable: true,
  models: [{ id: "mlx-community/whisper-large-v3-turbo", name: "whisper-large-v3-turbo", present: true, loaded: false, size_bytes: 1.6e9, default: true }],
});
/** #68 Mac: a native Mac worker that lists the row (the version that downloads + converts it). */
const macAr = (o: Partial<WorkerModelRow> = {}, w: Partial<WorkerInfo> = {}): WorkerInfo => ({ ...mac(), models: [...mac().models!, arRow(o)], download: null, ...w });
const cudaModels = (): WorkerModel[] => [
  { key: "turbo", model_id: "large-v3-turbo", name: "whisper-large-v3-turbo", size_bytes: 1.621e9, installed: true, loaded: false, download: null, live_delay_sec: null },
  { key: "large-v3", model_id: "large-v3", name: "whisper-large-v3", size_bytes: 3.09e9, installed: true, loaded: false, download: null, live_delay_sec: null },
];
const health = (w: Partial<Health["worker"]> = {}): Health =>
  ({ status: "healthy", error: null, limits: { max_upload_mb: 2048 }, decoding: "greedy",
    worker: { online: true, backend: "cuda", model_present: true, model_loaded: false, model_path: "/m", models: cudaModels(), lmstudio: false, models_dir: "/models", download: null, ...w } }) as unknown as Health;
const settings = (): Settings =>
  ({ audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", final_model: "turbo", live_model: "turbo", parakeet_fallback_model: "large-v3" }) as Settings;
const linuxHost = { helper: { online: true, last_seen: null }, os: "Linux", chip: "x", memory_bytes: 32e9, platform: "linux", lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: { vendor: "nvidia", name: "[sample] GPU", docker_gpu: true }, mode: "app-only", worker: { state: "not_set_up", detail: "", worker_id: null }, action: null } as unknown as HostInfo;
const macHost = { ...linuxHost, platform: "darwin" } as HostInfo;
const dl = (o: Partial<DownloadState>): DownloadState => ({ status: "running", bytes: 0, total: 3_235_581_408, error: null, model_id: AR_ID, phase: "downloading", code: null, elapsed_s: null, ...o });

const PRESETS: WyOverview["presets"] = [
  { key: "assist_en", type: "stt", name: "Assist EN", port: 10310, language: "en", engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", voice: null, available: true },
  { key: "assist_ar", type: "stt", name: "Assist AR", port: 10312, language: "ar", engine: "whisper", model: "turbo-ar", voice: null, available: true },
];
const overview = (o: Partial<WyOverview> = {}): WyOverview => ({
  bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [],
  limits: { max_listeners: 8 }, reserved_ports: [1234, 9000, 9001, 10320, 10400], presets: PRESETS, listeners: [], ar_switch: null, ...o,
});
const listener = (o: Partial<WyListener> = {}): WyListener => ({
  id: "l1", type: "stt", name: "Assist AR", enabled: true, port: 10312, language: "ar", engine: "whisper", model: "turbo-ar",
  worker_id: null, fallback_model: null, voice: null, allow: ["192.168.1.60"], allow_any: false, keep_in_history: false,
  vocabulary: true, state: "listening", reason: null, recent: [], engine_state: { ready: true, reason: null, fallback_ready: true }, denied: 0, last_denied: null, ...o,
});
const missing = { ready: false, reason: "not_downloaded" as const, fallback_ready: true };
const rec = (o: Partial<WyRecentStt> = {}): WyRecentStt => ({
  at: new Date().toISOString(), peer: "192.168.1.60", audio_sec: 2.1, language: "ar", engine: "whisper", model: "turbo-ar",
  worker: "gpu-laptop", fallback_from: null, latency_ms: 880, outcome: "ok", chars: 12, heard: "[sample] ولّع النور", gpu: null,
  model_requested: "turbo-ar", fallback_reason: null, language_probability: null, language_hint: null, language_mismatch: false, ...o,
});

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
let calls: { method: string; url: string; body: any }[] = [];
function mockApi(routes: Record<string, (body: any) => Response>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body });
      const h = routes[`${method} ${url.split("?")[0]}`];
      return h ? h(body) : json({ error: "not found", detail: "not found" }, 404);
    }),
  );
}
const voices = () => json({ models: [], sample: { en: "", ar: "" } });
const posts = (path: string) => calls.filter((c) => c.method === "POST" && c.url.split("?")[0] === path);

const linux = (o: { workers?: WorkerInfo[]; health?: Partial<Health["worker"]> } = {}) =>
  act(() => setStateForTests({ host: linuxHost, hostStatus: "ok", workers: o.workers ?? [cuda()], health: health(o.health), settings: settings() }));

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  act(() => setStateForTests({ host: null, hostStatus: "absent", workers: null, health: null }));
});

// ---------------------------------------------------------------- lib
describe("#68 lib", () => {
  it("only a model-managing worker that lists the row offers it (#68 Mac: a native one too)", () => {
    expect(turboArRow(cuda())?.id).toBe(AR_ID);
    expect(turboArRow(macAr())?.id).toBe(AR_ID);
    expect(turboArRow(cuda({}, whisperRows()))).toBeNull();
    expect(turboArRow(mac())).toBeNull();
    expect(turboArRow(cuda({ models_capable: false }))).toBeNull();
    expect(turboArRow(null)).toBeNull();
  });

  it("maps download + row to every 68a2 state", () => {
    const r = arRow();
    expect(turboArState(r, null)).toEqual({ kind: "absent", again: false });
    expect(turboArState(r, dl({ status: "cancelled", phase: null }))).toEqual({ kind: "absent", again: true });
    expect(turboArState(r, dl({ bytes: 1.33e9 }))).toMatchObject({ kind: "downloading", pct: 41 });
    expect(turboArState(r, dl({ phase: "verifying" }))).toEqual({ kind: "verifying" });
    expect(turboArState(r, dl({ phase: "converting", elapsed_s: 24 }))).toEqual({ kind: "converting", elapsed: 24 });
    expect(turboArState(arRow({ present: true, loaded: true }), null)).toEqual({ kind: "ready", loaded: true });
    expect(turboArState(r, dl({ status: "done", phase: null }))).toEqual({ kind: "ready", loaded: false });
    expect(turboArState(r, dl({ status: "failed", code: "download_failed", error: "connection reset" }))).toEqual({ kind: "download_failed", error: "connection reset" });
    expect(turboArState(arRow({ convertible: true }), dl({ status: "failed", phase: "converting", code: "conversion_failed", error: "conversion failed: OOM" }))).toEqual({ kind: "conversion_failed", error: "conversion failed: OOM" });
    expect(turboArState(r, dl({ status: "failed", phase: "verifying", code: "checksum_mismatch", error: "sha256 mismatch" }))).toMatchObject({ kind: "checksum_mismatch" });
    // W2: a failed conversion with nothing kept (convertible false) can only be downloaded again
    expect(turboArState(arRow({ convertible: false }), dl({ status: "failed", phase: "converting", code: "conversion_failed", error: "conversion failed: OOM" }))).toEqual({ kind: "download_failed", error: "conversion failed: OOM", lost: true });
    // cancelled while converting keeps the download: Retry conversion, no red box
    expect(turboArState(arRow({ convertible: true }), dl({ status: "cancelled", phase: null }))).toEqual({ kind: "convertible" });
  });

  it("names, the fallback tag, the status and the 68c line", () => {
    expect(modelKeyOf(AR_ID)).toBe("turbo-ar"); // #68 jobs: its own key, never Turbo
    expect(modelKeyOf("large-v3-turbo")).toBe("turbo");
    expect(engineLabel(listener())).toBe("Whisper Turbo · Arabic dialects");
    expect(modelShort("turbo-ar")).toBe("Turbo · Arabic dialects");
    expect(modelShort(AR_ID)).toBe("Turbo · Arabic dialects");
    expect(fallbackTag(rec({ model: "large-v3", fallback_reason: "not_downloaded" }))).toBe("fallback · not downloaded");
    expect(listenerStatus(listener({ engine_state: missing }))).toEqual({ tone: "ok", icon: "dot", text: "Listening", strip: { tone: "amber", kind: "not_downloaded" } });
    expect(listenerStatus(listener({ engine_state: { ready: false, reason: "not_downloaded", fallback_ready: false } })).text).toBe("Engine missing");
    expect(listenerStatus(listener({ engine_state: { ready: false, reason: "offline", fallback_ready: false } })).text).toBe("Listening · worker offline");
    expect(stripText(listener({ engine_state: missing }), "not_downloaded", { workerName: "gpu-laptop", bind: "127.0.0.1" })).toEqual({
      b: "Whisper Turbo · Arabic dialects isn't downloaded yet,", rest: " so Large-v3 answers Assist AR. 3.2 GB download, 1.6 GB on disk.",
    });
    expect(languageHintLine(rec({ language_hint: "en", language_mismatch: true }), "ar")).toBe("Home Assistant asked for English · answered in Arabic");
    expect(languageHintLine(rec({ language_hint: "ar", language_mismatch: false }), "ar")).toBeNull();
    expect(languageHintLine(rec({ language_hint: null, language_mismatch: false }), "ar")).toBeNull();
  });
});

// ---------------------------------------------------------------- 68a · System → Models
const arRowEl = () => screen.getByText("whisper-large-v3-turbo-ar").closest(".mrow") as HTMLElement;

describe("68a1/68a2 · the Models row", () => {
  beforeEach(() => mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener()] })) }));

  it("a Mac and a worker that doesn't list it show nothing about it", () => {
    act(() => setStateForTests({ host: macHost, hostStatus: "ok", workers: [mac()], health: health({ backend: "mlx" }), settings: settings() }));
    const { unmount } = render(<ModelsSection />);
    expect(screen.queryByText("whisper-large-v3-turbo-ar")).toBeNull();
    expect(screen.queryByText(/Arabic dialects/)).toBeNull();
    unmount();
    linux({ workers: [cuda({}, whisperRows())] });
    render(<ModelsSection />);
    expect(screen.queryByText("whisper-large-v3-turbo-ar")).toBeNull();
    expect(screen.queryByText(/Arabic dialects/)).toBeNull();
  });

  it("not downloaded: placed after Large-v3, Arabic only, About line, not in the radios, the note; Download sends its id", async () => {
    linux();
    const start = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const rows = [...document.querySelectorAll(".mlist > .mrow code")].map((c) => c.textContent);
    expect(rows).toEqual(["whisper-large-v3-turbo", "whisper-large-v3", "whisper-large-v3-turbo-ar", "parakeet-tdt-0.6b-v2"]);
    const row = arRowEl();
    expect(within(row).getByText("Turbo · Arabic dialects")).toBeInTheDocument();
    expect(within(row).getByText("Arabic only")).toBeInTheDocument();
    expect(within(row).getByText("1.6 GB")).toBeInTheDocument();
    expect(within(row).getByText("3.2 GB download · 1.6 GB on disk")).toBeInTheDocument();
    expect(within(row).getByText(/13 Arabic dialects incl\. Sudanese · no word list · oddadmix · Apache-2\.0/)).toBeInTheDocument();
    expect(within(row).getByText("not downloaded")).toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: /Arabic dialects/ })).toBeNull();
    expect(screen.getByText("Turbo · Arabic dialects is Arabic only: pick it per transcription (Model) or for Home Assistant's Arabic listeners — it isn't offered for Final or Live.")).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("w1", AR_ID));
  });

  it("downloading (1 of 2): progress, Cancel, the step line; the other rows can't start a download", async () => {
    linux({ workers: [cuda({ download: dl({ bytes: 1.33e9 }) })] });
    const cancel = vi.spyOn(api, "cancelDownload").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText(/^1 of 2 · 41% · 1\.3 \/ 3\.2 GB/)).toBeInTheDocument();
    expect(within(row).getByRole("progressbar", { name: "Turbo · Arabic dialects download" })).toHaveAttribute("aria-valuenow", "41");
    expect(within(row).getByText(/Step 2 converts it on this machine's processor/)).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith("w1"));
  });

  it("the health tick's download wins for the default worker (fresher than the worker row)", () => {
    linux({ health: { download: dl({ phase: "converting", elapsed_s: 24 }) } });
    render(<ModelsSection />);
    expect(within(arRowEl()).getByText("2 of 2 · converting · a minute or so · 0:24")).toBeInTheDocument();
  });

  it("converting (2 of 2): elapsed, a striped bar with no percentage, Cancel keeps the download", () => {
    linux({ workers: [cuda({ download: dl({ phase: "converting", elapsed_s: 67 }) })] });
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText("2 of 2 · converting · a minute or so · 1:07")).toBeInTheDocument();
    const bar = within(row).getByRole("progressbar", { name: "Turbo · Arabic dialects conversion" });
    expect(bar).toHaveAttribute("aria-valuetext", "converting, a minute or so");
    expect(bar).not.toHaveAttribute("aria-valuenow");
    expect(bar).toHaveClass("p68-ind");
    expect(within(row).getByText(/Cancel keeps the download, so converting again takes a minute or so\./)).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Cancel" })).toBeEnabled();
    // one download at a time: the Whisper rows have nothing to start, but Parakeet's Remove stays; no Download is enabled
    screen.queryAllByRole("button", { name: /Download/ }).forEach((b) => expect(b).toBeDisabled());
  });

  it("verifying: checking the download, Cancel", () => {
    linux({ workers: [cuda({ download: dl({ phase: "verifying", bytes: 3.2e9 }) })] });
    render(<ModelsSection />);
    expect(within(arRowEl()).getByText("1 of 2 · checking the download")).toBeInTheDocument();
  });

  it("ready: installed, the Assist AR tag from the listeners, Remove from disk (confirm)", async () => {
    linux({ workers: [cuda({}, [...whisperRows(), arRow({ present: true, size_bytes: 1.62e9, disk_mb: 1543, can_remove: true })])] });
    const rm = vi.spyOn(api, "removeWorkerModel").mockResolvedValue({ freed_mb: 1543 } as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText("installed")).toBeInTheDocument();
    expect(await within(row).findByText("Assist AR")).toHaveClass("tag");
    fireEvent.click(within(row).getByRole("button", { name: "Remove from disk — Turbo · Arabic dialects" }));
    const dlg = within(row).getByRole("alertdialog");
    expect(dlg.textContent).toMatch(/Assist AR then answers with Large-v3/);
    fireEvent.click(within(dlg).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(rm).toHaveBeenCalledWith("w1", AR_ID));
    expect(await within(row).findByText(/Removed — 1\.6 GB freed\./)).toBeInTheDocument();
  });

  it("S3: the confirm is modal, Escape closes it and focus returns to Remove from disk", async () => {
    linux({ workers: [cuda({}, [...whisperRows(), arRow({ present: true, size_bytes: 1.62e9, disk_mb: 1543, can_remove: true })])] });
    render(<ModelsSection />);
    const row = arRowEl();
    const btn = within(row).getByRole("button", { name: "Remove from disk — Turbo · Arabic dialects" });
    fireEvent.click(btn);
    const dlg = within(row).getByRole("alertdialog");
    expect(dlg).toHaveAttribute("aria-modal", "true");
    fireEvent.keyDown(within(dlg).getByRole("button", { name: "Cancel" }), { key: "Escape" });
    expect(within(row).queryByRole("alertdialog")).toBeNull();
    await waitFor(() => expect(document.activeElement).toBe(within(row).getByRole("button", { name: "Remove from disk — Turbo · Arabic dialects" })));
  });

  it("S3: only the step words are live, never the ticking percentage", () => {
    linux({ workers: [cuda({ download: dl({ bytes: 1.33e9 }) })] });
    render(<ModelsSection />);
    const live = arRowEl().querySelectorAll("[aria-live]");
    expect(live).toHaveLength(1);
    expect(live[0]).toHaveTextContent("Step 1 of 2: downloading");
    expect(live[0].textContent).not.toMatch(/%/);
  });

  it("W2: conversion failed with nothing kept offers Retry download, not Retry conversion", async () => {
    linux({ workers: [cuda({ download: dl({ status: "failed", phase: "converting", code: "conversion_failed", error: "conversion failed: OOM [sample]" }) }, [...whisperRows(), arRow({ convertible: false })])] });
    const start = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).queryByRole("button", { name: "Retry conversion" })).toBeNull();
    expect(within(row).getByRole("alert")).toHaveTextContent("Conversion failed, and the download wasn't kept (OOM [sample]). Retry downloads it again");
    fireEvent.click(within(row).getByRole("button", { name: /Retry download/ }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("w1", AR_ID));
  });

  it("W2: a 409 no_source on Retry conversion says the download is gone, plainly", async () => {
    linux({ workers: [cuda({ download: dl({ status: "cancelled", phase: null }) }, [...whisperRows(), arRow({ convertible: true })])] });
    vi.spyOn(api, "convertDownload").mockRejectedValue(new ApiError(409, "[sample] worker sentence", "[sample] worker sentence", { error: "[sample] worker sentence", code: "no_source" }));
    render(<ModelsSection />);
    fireEvent.click(within(arRowEl()).getByRole("button", { name: "Retry conversion" }));
    expect(await within(arRowEl()).findByRole("alert")).toHaveTextContent("The kept download is gone, so there is nothing to convert. Download it again (3.2 GB).");
  });

  it("in VRAM: the chip and Unload", async () => {
    linux({ workers: [cuda({}, [...whisperRows(), arRow({ present: true, loaded: true })])] });
    const un = vi.spyOn(api, "unloadWorkerModel").mockResolvedValue({ ok: true } as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText("in VRAM")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /Remove from disk/ })).toBeNull();
    fireEvent.click(within(row).getByRole("button", { name: "Unload Turbo · Arabic dialects" }));
    await waitFor(() => expect(un).toHaveBeenCalledWith("w1", AR_ID));
  });

  it("download failed: red not downloaded, the worker's error, Retry download", async () => {
    linux({ workers: [cuda({ download: dl({ status: "failed", code: "download_failed", error: "connection reset [sample]" }) })] });
    const start = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByRole("alert")).toHaveTextContent("Download failed: connection reset [sample]");
    fireEvent.click(within(row).getByRole("button", { name: /Retry download/ }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("w1", AR_ID));
  });

  it("conversion failed: not converted + red box; Retry conversion calls the convert route, never download", async () => {
    linux({ workers: [cuda({ download: dl({ status: "failed", phase: "converting", code: "conversion_failed", error: "conversion failed: out of memory [sample]" }) }, [...whisperRows(), arRow({ convertible: true })])] });
    const conv = vi.spyOn(api, "convertDownload").mockResolvedValue(undefined as never);
    const start = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText("not converted")).toBeInTheDocument();
    expect(within(row).getByRole("alert")).toHaveTextContent("Conversion failed. The converter stopped: out of memory [sample]. The 3.2 GB download is kept, so Retry only converts (a minute or so).");
    fireEvent.click(within(row).getByRole("button", { name: "Retry conversion" }));
    await waitFor(() => expect(conv).toHaveBeenCalledWith("w1", AR_ID));
    expect(start).not.toHaveBeenCalled();
  });

  it("the convert route is POST /api/workers/{id}/download/convert {model_id}", async () => {
    mockApi({ "POST /api/workers/w1/download/convert": () => json({ status: "running" }, 202) });
    await api.convertDownload("w1", AR_ID);
    expect(posts("/api/workers/w1/download/convert")[0].body).toEqual({ model_id: AR_ID });
  });

  it("checksum mismatch: red box, Retry download", async () => {
    linux({ workers: [cuda({ download: dl({ status: "failed", phase: "verifying", code: "checksum_mismatch", error: "sha256 mismatch" }) })] });
    const start = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText("checksum mismatch")).toBeInTheDocument();
    expect(within(row).getByRole("alert")).toHaveTextContent(/doesn't match the pinned file, so it was deleted and nothing was installed/);
    fireEvent.click(within(row).getByRole("button", { name: /Retry download/ }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("w1", AR_ID));
  });

  it("cancelled while converting: Retry conversion without a red box", () => {
    linux({ workers: [cuda({ download: dl({ status: "cancelled", phase: null }) }, [...whisperRows(), arRow({ convertible: true })])] });
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByRole("button", { name: "Retry conversion" })).toBeEnabled();
    expect(within(row).queryByRole("alert")).toBeNull();
    expect(within(row).getByText(/The 3\.2 GB download is kept/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------- 68b · the listener form
const form = () => screen.getByRole("form", { name: /listener/ });
const eng = () => within(form()).getByRole("radiogroup", { name: "Engine" });
const arCard = () => within(eng()).getByRole("radio", { name: /Whisper Turbo · Arabic dialects/ });

describe("68b1/68b2/68b5 · the listener form", () => {
  beforeEach(() => linux());

  it("68b2: an English listener shows the fourth card disabled with its reason; Large-v3 reworded", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    expect(arCard()).toBeDisabled();
    expect(within(eng()).getByText("Arabic only: set the language to Arabic")).toBeInTheDocument();
    expect(within(eng()).getByText("most accurate · any language · GPU")).toBeInTheDocument();
    expect(within(eng()).queryByText(/best for Arabic/)).toBeNull();
  });

  it("68b1: Arabic on a new listener picks it; the Dictionary box is disabled with the reason; it saves turbo-ar + ar", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": voices,
      "POST /api/wyoming/listeners": (b) => json(listener({ ...b, id: "new" }), 201),
    });
    act(() => setStateForTests({ workers: [cuda({}, [...whisperRows(), arRow({ present: true })])] }));
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    fireEvent.change(within(form()).getByPlaceholderText("Assist EN"), { target: { value: "Assist AR" } });
    fireEvent.click(within(form()).getByRole("button", { name: "Arabic" }));
    expect(arCard()).toBeEnabled();
    expect(arCard()).toBeChecked();
    expect(within(eng()).getByText("spoken dialects incl. Sudanese · GPU · no word list")).toBeInTheDocument();
    const voc = within(form()).getByRole("checkbox", { name: /Use Dictionary terms/ });
    expect(voc).toBeDisabled();
    expect(voc).not.toBeChecked();
    expect(within(form()).getByText("Off: Turbo · Arabic dialects doesn't take a word list. Your setting is kept for the other engines.")).toBeInTheDocument();
    expect(within(form()).getByText("Turbo · Arabic dialects swaps in on the worker's GPU the first time (a few seconds).")).toBeInTheDocument();
    expect(within(form()).queryByText(/Nothing downloads by itself/)).toBeNull();
    fireEvent.click(within(form()).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posts("/api/wyoming/listeners").length).toBe(1));
    const body = posts("/api/wyoming/listeners")[0].body;
    expect(body).toMatchObject({ language: "ar", engine: "whisper", model: "turbo-ar" });
    expect(body).not.toHaveProperty("vocabulary");
  });

  it("the Arabic preset opens on it; a preset that says large-v3 (worker can't run it) keeps Large-v3", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview()), "GET /api/tts/models": voices });
    const { unmount } = render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: /Arabic · Whisper Turbo · Arabic dialects/ }));
    expect(arCard()).toBeChecked();
    unmount();
    mockApi({ "GET /api/wyoming": () => json(overview({ presets: [PRESETS[0], { ...PRESETS[1], model: "large-v3" }] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    fireEvent.click(within(form()).getByRole("button", { name: "Arabic" }));
    expect(within(eng()).getByRole("radio", { name: /Whisper Large-v3/ })).toBeChecked();
    expect(arCard()).not.toBeChecked();
  });

  it("platform-dynamic: on a Mac worker there is no fourth card, Large-v3 keeps its words and Arabic picks Large-v3", async () => {
    act(() => setStateForTests({ host: macHost, workers: [mac()] }));
    mockApi({ "GET /api/wyoming": () => json(overview({ platform: "darwin", presets: [PRESETS[0], { ...PRESETS[1], model: "large-v3" }] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    fireEvent.click(within(form()).getByRole("button", { name: "Arabic" }));
    expect(within(eng()).queryByRole("radio", { name: /Arabic dialects/ })).toBeNull();
    expect(within(eng()).getByText("most accurate · best for Arabic · GPU")).toBeInTheDocument();
    expect(within(eng()).getByRole("radio", { name: /Whisper Large-v3/ })).toBeChecked();
    expect(screen.queryByText(/Arabic dialects/)).toBeNull();
  });

  it("68b5: picked but not downloaded: amber card text, the hint + Download in Models, still savable", async () => {
    const row = listener({ engine_state: missing });
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [row] })),
      "GET /api/tts/models": voices,
      "PATCH /api/wyoming/listeners/l1": (b) => json({ ...row, ...b }),
    });
    const hashBefore = window.location.hash;
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist AR" }));
    expect(arCard()).toBeChecked();
    const d = within(eng()).getByText("not downloaded · Large-v3 answers until it is");
    expect(d).toHaveClass("amb");
    const hint = within(form()).getByRole("note");
    expect(hint).toHaveTextContent("Nothing downloads by itself. You can save now; Large-v3 answers until Turbo · Arabic dialects is downloaded (3.2 GB, then a minute or so to convert).");
    const voc = within(form()).getByRole("checkbox", { name: /Use Dictionary terms/ });
    expect(voc).toBeDisabled();
    expect(voc).toBeChecked();
    expect(within(form()).getByText("Only while Large-v3 answers. Turbo · Arabic dialects doesn't take a word list.")).toBeInTheDocument();
    expect(within(form()).getByText("Large-v3 answers here until the download finishes.")).toBeInTheDocument();
    // a PATCH never sends vocabulary (the stored value is untouched)
    fireEvent.change(within(form()).getByDisplayValue("Assist AR"), { target: { value: "Assist AR 2" } });
    fireEvent.click(within(form()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ name: "Assist AR 2" });
    // Download in Models opens System → Workers & models
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist AR" }));
    fireEvent.click(within(form()).getByRole("button", { name: "Download in Models" }));
    expect(window.location.hash).toBe("#/system?tab=workers");
    window.location.hash = hashBefore;
  });

  it("an edited dialect listener set to English moves to Turbo, sending model and language together", async () => {
    const row = listener({ name: "Assist AR", vocabulary: false });
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [row] })),
      "GET /api/tts/models": voices,
      "PATCH /api/wyoming/listeners/l1": (b) => json({ ...row, ...b }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist AR" }));
    fireEvent.click(within(form()).getByRole("button", { name: "English" }));
    expect(arCard()).toBeDisabled();
    expect(within(eng()).getByRole("radio", { name: /^Whisper Turbo\s*fast/ })).toBeChecked();
    fireEvent.click(within(form()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toMatchObject({ language: "en", model: "turbo" });
  });

  it("picking the card on an existing Arabic Large-v3 listener sends model turbo-ar with language ar, never vocabulary", async () => {
    const row = listener({ model: "large-v3", engine_state: null });
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [row] })),
      "GET /api/tts/models": voices,
      "PATCH /api/wyoming/listeners/l1": (b) => json({ ...row, ...b }),
    });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist AR" }));
    fireEvent.click(arCard());
    fireEvent.click(within(form()).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ model: "turbo-ar", language: "ar" });
  });
});

// ---------------------------------------------------------------- 68b3 / 68b4 / 68c · the listener table
const row = (name = "Assist AR") => screen.getByText(name, { selector: ".ha-nm b" }).closest("tr") as HTMLElement;
const subOf = (name = "Assist AR") => row(name).nextElementSibling as HTMLElement | null;

describe("#93 · the listener form's Cohere card", () => {
  const coRow: WorkerModelRow = { id: "cohere-transcribe-2", name: "cohere-transcribe-2", present: true, loaded: false, size_bytes: 2.3e9, default: false, downloadable: true };
  it("shown with its hint only when the worker lists it; picking it saves model cohere", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview()),
      "GET /api/tts/models": voices,
      "POST /api/wyoming/listeners": (b) => json(listener({ ...b, id: "new" }), 201),
    });
    linux();
    const { unmount } = render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    expect(within(eng()).queryByRole("radio", { name: /Cohere/ })).toBeNull();
    unmount();
    linux({ workers: [cuda({}, [...whisperRows(), coRow])] });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add listener" }));
    fireEvent.change(within(form()).getByPlaceholderText("Assist EN"), { target: { value: "Assist CO" } });
    const co = within(eng()).getByRole("radio", { name: /Cohere Transcribe 2/ });
    expect(co).toBeChecked();                                  // owner, 13 Dec: a new English listener starts on Cohere
    expect(within(eng()).getByText("recommended · fewest made-up words · about 0.75 s")).toBeInTheDocument();
    fireEvent.click(co);
    expect(co).toBeChecked();
    expect(within(form()).getByText("Cohere Transcribe 2 runs on the worker's GPU.")).toBeInTheDocument();
    expect(within(form()).getByText("Cohere can't take a word list.")).toBeInTheDocument();
    fireEvent.click(within(form()).getByRole("button", { name: "Add listener" }));
    await waitFor(() => expect(posts("/api/wyoming/listeners").length).toBe(1));
    expect(posts("/api/wyoming/listeners")[0].body).toMatchObject({ engine: "whisper", model: "cohere" });
  });
  it("greyed with the reason on an Auto-language listener (the server refuses cohere + auto)", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener({ language: "auto", model: "cohere" })] })), "GET /api/tts/models": voices });
    linux({ workers: [cuda({}, [...whisperRows(), coRow])] });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Assist AR" }));
    expect(within(eng()).getByRole("radio", { name: /Cohere Transcribe 2/ })).toBeDisabled();
    expect(within(eng()).getByText("Needs a language: pick English or Arabic")).toBeInTheDocument();
    fireEvent.click(within(form()).getByRole("button", { name: "English" }));
    expect(within(eng()).getByRole("radio", { name: /Cohere Transcribe 2/ })).not.toBeDisabled();
  });
});

describe("68b3 · the one-time switch note", () => {
  beforeEach(() => linux());
  const sw = { at: "2026-11-07T10:00:00Z", listener_ids: ["l1"], worker_id: "w1", seen: false };

  it("shows under the switched listener; Got it POSTs ar-switch/seen and hides it", async () => {
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [listener()], ar_switch: sw })),
      "GET /api/tts/models": voices,
      "POST /api/wyoming/ar-switch/seen": () => json({ ...sw, seen: true }),
    });
    render(<HomeAssistantCard />);
    await screen.findByText("Assist AR", { selector: ".ha-nm b" });
    expect(within(row()).getByText("Whisper Turbo · Arabic dialects")).toBeInTheDocument();
    const note = within(subOf()!).getByRole("status");
    expect(note).toHaveTextContent("Assist AR now uses Whisper Turbo · Arabic dialects. It keeps the dialect words Large-v3 turned into formal Arabic. To go back, Edit → Whisper Large-v3.");
    expect(note).toHaveClass("p68-info");
    fireEvent.click(within(note).getByRole("button", { name: "Got it" }));
    await waitFor(() => expect(posts("/api/wyoming/ar-switch/seen").length).toBe(1));
    await waitFor(() => expect(screen.queryByText(/now uses Whisper Turbo/)).toBeNull());
  });

  it("a ready listener's Last request doesn't repeat the model (only a fallback names Large-v3)", async () => {
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener({ recent: [rec()] })] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    await screen.findByText("Assist AR", { selector: ".ha-nm b" });
    const cell = row().querySelector('td[data-l="Last request"]') as HTMLElement;
    expect(cell.textContent).toMatch(/880 ms/);
    expect(cell.textContent).not.toMatch(/Arabic dialects|fallback/);
  });

  it("no note when seen, when nothing moved, or with no switch", async () => {
    for (const ar_switch of [{ ...sw, seen: true }, { ...sw, listener_ids: [] }, null]) {
      mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener()], ar_switch })), "GET /api/tts/models": voices });
      const { unmount } = render(<HomeAssistantCard />);
      await screen.findByText("Assist AR", { selector: ".ha-nm b" });
      expect(screen.queryByText(/now uses Whisper Turbo/)).toBeNull();
      unmount();
    }
  });
});

describe("68b4 · not downloaded yet: Large-v3 answers", () => {
  beforeEach(() => linux());

  it("green Listening, the amber engine line and strip; Download starts the worker's download; Last request tagged", async () => {
    const l = listener({
      engine_state: missing,
      recent: [rec({ model: "large-v3", fallback_reason: "not_downloaded" })],
    });
    mockApi({
      "GET /api/wyoming": () => json(overview({ listeners: [l], ar_switch: { at: "x", listener_ids: ["l1"], worker_id: "w1", seen: false } })),
      "GET /api/tts/models": voices,
      "POST /api/workers/w1/download": () => json({ status: "running" }, 202),
      "GET /api/workers": () => json({ workers: [cuda()], routing: {} }),
    });
    render(<HomeAssistantCard />);
    await screen.findByText("Assist AR", { selector: ".ha-nm b" });
    expect(within(row()).getByText("Listening")).toBeInTheDocument();
    expect(within(row()).getByText("Large-v3 answers until it's downloaded")).toHaveClass("p68-amb");
    // the last request names Large-v3 and carries the fallback chip
    expect(within(row()).getByText(/Large-v3/, { selector: "small" })).toBeInTheDocument();
    expect(within(row()).getByText("fallback")).toHaveAttribute("title", "fallback · not downloaded");
    const strip = within(subOf()!).getByRole("status");
    expect(strip).toHaveClass("amber");
    expect(strip).toHaveTextContent("Whisper Turbo · Arabic dialects isn't downloaded yet, so Large-v3 answers Assist AR. 3.2 GB download, 1.6 GB on disk.");
    // the one-time note waits until the download finishes (68b4 replaces it)
    expect(screen.queryByText(/now uses Whisper Turbo/)).toBeNull();
    fireEvent.click(within(strip).getByRole("button", { name: "Download Whisper Turbo · Arabic dialects (3.2 GB)" }));
    await waitFor(() => expect(posts("/api/workers/w1/download")[0]?.body).toEqual({ model_id: AR_ID }));
  });

  it("the strip shows the row's progress while it downloads and converts", async () => {
    linux({ workers: [cuda({ download: dl({ bytes: 1.33e9 }) })] });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener({ engine_state: missing })] })), "GET /api/tts/models": voices });
    const { unmount } = render(<HomeAssistantCard />);
    await screen.findByText("Assist AR", { selector: ".ha-nm b" });
    expect(within(subOf()!).getByRole("status")).toHaveTextContent("Downloading · 1 of 2 · 41%");
    expect(within(subOf()!).queryByRole("button", { name: /Download/ })).toBeNull();
    unmount();
    linux({ workers: [cuda({ download: dl({ phase: "converting", elapsed_s: 24 }) })] });
    render(<HomeAssistantCard />);
    await screen.findByText("Assist AR", { selector: ".ha-nm b" });
    expect(within(subOf()!).getByRole("status")).toHaveTextContent("Converting · 2 of 2 · a minute or so · 0:24");
  });

  it("S4: a stale not_downloaded state on a row that is already ready offers no Download", async () => {
    linux({ workers: [cuda({}, [...whisperRows(), arRow({ present: true })])] });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener({ engine_state: missing })] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    await screen.findByText("Assist AR", { selector: ".ha-nm b" });
    expect(within(subOf()!).queryByRole("button", { name: /Download/ })).toBeNull();
  });

  it("Details → Last requests: the fallback · not downloaded tag", async () => {
    const l = listener({ engine_state: missing, recent: [rec({ model: "large-v3", fallback_reason: "not_downloaded" })] });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [l] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Details for Assist AR" }));
    const t = document.querySelector("table.ha-rq") as HTMLElement;
    expect(within(t).getByText("fallback · not downloaded")).toBeInTheDocument();
    expect(within(t).getByText("Large-v3")).toBeInTheDocument();
  });
});

describe("68c · Home Assistant's language hint", () => {
  beforeEach(() => linux());

  it("a neutral line under Answered only when the hint differs", async () => {
    const l = listener({
      recent: [
        rec({ language_hint: "en", language_mismatch: true }),
        rec({ language_hint: "ar", language_mismatch: false }),
        rec({ language_hint: null, language_mismatch: false }),
      ],
    });
    mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [l] })), "GET /api/tts/models": voices });
    render(<HomeAssistantCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Details for Assist AR" }));
    const t = document.querySelector("table.ha-rq") as HTMLElement;
    const lines = within(t).getAllByText("Home Assistant asked for English · answered in Arabic");
    expect(lines).toHaveLength(1);
    expect(lines[0]).toHaveClass("p68-ask");
    expect(lines[0].closest("td")?.textContent).toMatch(/^Answered/);
    expect(within(t).getAllByText("Turbo · Arabic dialects")).toHaveLength(3);
  });
});

// ---------------------------------------------------------------- #68 Mac (owner, 19 Nov)
describe("#68 Mac · the native worker", () => {
  beforeEach(() => mockApi({ "GET /api/wyoming": () => json(overview({ listeners: [listener()] })) }));
  const onMac = (w: WorkerInfo) => act(() => setStateForTests({ host: macHost, hostStatus: "ok", workers: [w], health: health({ backend: "mlx" }), settings: settings() }));

  it("with the row: the Models row and Download on this Mac", async () => {
    onMac(macAr());
    const start = vi.spyOn(api, "downloadModel").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    fireEvent.click(within(arRowEl()).getByRole("button", { name: /^Download$/ }));
    await waitFor(() => expect(start).toHaveBeenCalledWith("wk_mac", AR_ID));
  });

  it("downloading and converting say 'this Mac', not the processor / graphics memory", () => {
    onMac(macAr({}, { download: dl({ bytes: 1.33e9 }) }));
    const { unmount } = render(<ModelsSection />);
    expect(within(arRowEl()).getByText(/Step 2 converts it on this Mac \(a minute or so\)/)).toBeInTheDocument();
    unmount();
    onMac(macAr({}, { download: dl({ phase: "converting", elapsed_s: 24 }) }));
    render(<ModelsSection />);
    const row = arRowEl();
    expect(within(row).getByText("2 of 2 · converting · a minute or so · 0:24")).toBeInTheDocument();
    expect(within(row).getByText(/^Converting on this Mac\. /)).toBeInTheDocument();
    expect(row.textContent).not.toMatch(/graphics memory|processor/);
  });

  it("cancelled while converting: Retry conversion calls the convert route on the Mac", async () => {
    onMac(macAr({ convertible: true }, { download: dl({ status: "cancelled", phase: null }) }));
    const conv = vi.spyOn(api, "convertDownload").mockResolvedValue(undefined as never);
    render(<ModelsSection />);
    fireEvent.click(within(arRowEl()).getByRole("button", { name: "Retry conversion" }));
    await waitFor(() => expect(conv).toHaveBeenCalledWith("wk_mac", AR_ID));
  });

  it("ready: installed, no Unload / Remove from disk / in VRAM (same as the Mac's other rows)", () => {
    for (const loaded of [false, true]) {
      onMac(macAr({ present: true, loaded, can_remove: true }));
      const { unmount } = render(<ModelsSection />);
      const row = arRowEl();
      expect(within(row).getByText("installed")).toBeInTheDocument();
      expect(within(row).queryByRole("button", { name: /Unload|Remove from disk/ })).toBeNull();
      expect(within(row).queryByText("in VRAM")).toBeNull();
      unmount();
    }
  });

  it("without the row (an older Mac worker): addon_missing asks for the worker update, not an add-on", () => {
    const l = listener({ engine_state: { ready: false, reason: "addon_missing", fallback_ready: true } });
    expect(listenerStatus(l).strip?.kind).toBe("engine");
    expect(stripText(l, "engine", { workerName: "This Mac", bind: "127.0.0.1", workerNative: true }).b).toBe(
      "Whisper Turbo · Arabic dialects isn't on This Mac yet — update this Mac's worker to get it.",
    );
    expect(stripText(l, "engine", { workerName: "gpu-laptop", bind: "127.0.0.1" }).b).toBe("Whisper Turbo · Arabic dialects isn't available on gpu-laptop — update the worker.");
  });
});
