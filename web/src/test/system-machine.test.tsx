/**
 * #71 batch A (S3 · S6 · S8): Machines & models (71-3 one worker truth, 71-4 App line, 71-5 one Workers tile with the
 * default row's Details ▾, Models and Voices cards), the Workers grid (71-6) and Connections tiles. Sample data only;
 * nothing reaches a backend (fetch is stubbed, provider keys are never used).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { DictateInfo, Health, HostInfo, IdleKindState, Job, ProxyState, VoiceModelRow, WorkerIdle, WorkerInfo, WyOverview } from "../api/types";
import { DictationCard } from "../components/DictationCard";
import { TileReportProvider, useTileReports } from "../components/SystemLayout";
import { IDLE_OPTIONS } from "../lib/idle";
import { SystemPage } from "../pages/System";

const GiB = 1024 ** 3;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const go = (hash: string) => window.history.replaceState(null, "", hash);
const panel = () => screen.getByRole("tabpanel");
const tile = (name: RegExp) => within(panel()).getByRole("button", { name });
const tileNames = () => [...panel().querySelectorAll(".sysd-t .sysd-tn")].map((t) => t.textContent);
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const };

const macHost = (w: Partial<HostInfo["worker"]> = {}, o: Partial<HostInfo> = {}): HostInfo => ({
  helper: { online: true, last_seen: null }, os: "macOS 27.2", chip: "Apple M5 Max", memory_bytes: 36 * GiB, platform: "darwin",
  lmstudio: { found: true, path: null }, models: [], existing_env: null, gpu: null, mode: "full",
  worker: { state: "ready", detail: null, worker_id: "wk_mac", ...w }, action: null, ...o,
});
/** A Linux laptop (system-tabs' fixture): app-only, the GPU worker is the default (P7). */
const linuxHost = {
  platform: "linux", os: "Linux", chip: "AMD Ryzen 9", memory_bytes: 32e9,
  helper: { online: true, last_seen: null }, lmstudio: { found: false, path: null }, models: [], existing_env: null,
  gpu: { vendor: "nvidia", name: "RTX 4070", docker_gpu: true }, mode: "app-only",
  worker: { state: "not_set_up", detail: "app-only mode", worker_id: null }, action: null,
} as unknown as HostInfo;

const worker = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://host.docker.internal:9001", has_token: true, token_hint: "••••08e3", model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo · MLX fp16",
  latency_ms: 7, last_seen_at: null, ...o,
});
const gpuWorker = (o: Partial<WorkerInfo> = {}) =>
  worker({ id: "gpu", name: "GPU worker (this machine)", kind: "openai_compatible", builtin: false, models_capable: true, device: "cuda", model_line: "cuda · large-v3-turbo", url: "http://127.0.0.1:9000/v1", ...o });
/** Linux: the builtin Mac row the API still lists, not offered there (bug12). */
const macOnLinux = worker({ is_default: false, status: "offline", available: false, reason: "not_this_platform" } as Partial<WorkerInfo>);
const groq = worker({ id: "wk_groq", name: "Groq", kind: "cloud", builtin: false, is_default: false, url: "https://api.groq.com/openai/v1", model: "whisper-large-v3-turbo", cloud: { provider: "groq", last_test_at: null } } as unknown as Partial<WorkerInfo>);

const macHealth = (w: Partial<Health["worker"]> = {}, o: Partial<Health> = {}): Health =>
  ({
    status: "healthy", error: null,
    worker: {
      online: true, busy: false, model_loaded: false, loaded_model: null, device: "Apple M5 Max", runtime: "metal · mlx", backend: "mlx", dtype: "fp16",
      model: "whisper-large-v3-turbo", model_id: "mlx-community/whisper-large-v3-turbo", model_path: "/Users/you/.lmstudio/models/whisper-large-v3-turbo",
      model_present: true, setup: "ready", mem_kind: "unified", active_mem_bytes: 0, peak_mem_bytes: 0, total_mem_bytes: 36 * GiB, uptime_sec: 3000, lmstudio: true, ...w,
    },
    app: { uptime_sec: 6100, version: "0.1.0" }, queue: { waiting: 0, running: 0 }, limits: { max_upload_mb: 5120 }, decoding: "greedy decode · anti-loop on",
    ...o,
  }) as unknown as Health;
const cudaHealth = (w: Partial<Health["worker"]> = {}): Health =>
  macHealth({
    device: "cuda", runtime: "cuda", backend: "cuda", dtype: "float16", mem_kind: "vram", gpu_name: "NVIDIA GeForce RTX 4070 Laptop GPU",
    total_mem_bytes: 8 * GiB, active_mem_bytes: 2 * GiB, model_path: "/models/large-v3-turbo", models_dir: "/models", lmstudio: undefined, model: "large-v3-turbo", ...w,
  } as Partial<Health["worker"]>);
/** What an offline worker sends (app health.py): no device, no memory, no uptime. */
const OFFLINE = { online: false, device: "", total_mem_bytes: 0, active_mem_bytes: 0, uptime_sec: 0, gpu_name: undefined } as Partial<Health["worker"]>;

const VOICE: VoiceModelRow = {
  id: "paradee-8m-v1.2", engine: "paradee", label: "Paradee", languages: ["en"], runs_on: "cpu", host: "app", size_bytes: 8463946, vram_mb: 0,
  licence: "Apache-2.0", licence_url: null, repo: "x/Paradee", revision: "ed2934d", voices: [{ name: "af_heart", label: "American English — female", languages: ["en"], default: true }],
  state: "present", reason: null, download: null, used_by: [], engine_state: { ready: true, reason: null },
} as unknown as VoiceModelRow;

type Routes = Record<string, (url: string) => Response>;
/** `/api/host` answers the store's host; `/api/tts/models` one voice; anything else an empty list unless routed. */
function stubFetch(host: HostInfo, routes: Routes = {}) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (u: RequestInfo | URL, init?: RequestInit) => {
      const url = String(u);
      const method = (init?.method ?? "GET").toUpperCase();
      for (const [k, h] of Object.entries(routes)) if (`${method} ${url}`.startsWith(k)) return h(url);
      if (url === "/api/host") return json(host);
      if (url.startsWith("/api/dictate")) return json({ error: "not found" }, 404);
      if (url.startsWith("/api/tts/models")) return json({ models: [VOICE], sample: { en: "", ar: "" } });
      return json([]);
    }),
  );
}

function show(o: { host: HostInfo; health: Health | null; workers: WorkerInfo[]; jobs?: Job[] }) {
  stubFetch(o.host);
  act(() =>
    setStateForTests({ host: o.host, hostStatus: "ok", health: o.health, workers: o.workers, jobs: o.jobs ?? [], settings: SETTINGS, providers: [], routing: { fallback: "next_ready" } }),
  );
}

const defaultRow = () => [...document.querySelectorAll<HTMLElement>("#workers .wlist > li")].find((li) => li.querySelector(".wrow input[name=defwk]:checked"))!;
const rowOf = (name: string) => [...document.querySelectorAll<HTMLElement>("#workers .wlist > li")].find((li) => li.querySelector(".wname b")?.textContent === name)!;
const dts = (dl: Element) => [...dl.querySelectorAll(":scope > dt")].map((d) => d.textContent);
const ddOf = (root: Element, label: string) => [...root.querySelectorAll("dt")].find((d) => d.textContent === label)!.nextElementSibling as HTMLElement;

beforeEach(() => {
  localStorage.clear();
  go("#/system");
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading", health: null, settings: null, providers: null, jobs: [], workersError: null }));
});

describe("#71-5 · Machines & models tiles", () => {
  it("the tile set is exactly This machine · Dictation · Workers · Models · Voices, and there is no Worker card", async () => {
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    render(<SystemPage />);
    expect(tileNames()).toEqual(["This machine", "Dictation", "Assistant", "Workers", "Models", "Voices"]);
    await waitFor(() => expect(tile(/^Voices/)).toHaveTextContent("1 installed"));
    expect(tile(/^Voices/)).toHaveTextContent("Paradee");
    expect(tileNames()).toEqual(["This machine", "Dictation", "Assistant", "Workers", "Models", "Voices"]);
    // no Worker card, no Containers card, no Worker tile
    expect(document.querySelector("#h-worker")).toBeNull();
    expect(screen.queryByRole("heading", { name: "Worker", hidden: true })).toBeNull();
    expect(screen.queryByRole("heading", { name: "Containers", hidden: true })).toBeNull();
    expect(screen.getByRole("heading", { name: "Models", hidden: true })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Voices · text-to-speech", hidden: true })).toBeInTheDocument();
  });

  it("71-4: This machine ends with the App line; Mac/Linux hint as its tooltip", () => {
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    render(<SystemPage />);
    const app = document.querySelector(".hmcard .hmapp") as HTMLElement;
    expect(app).toHaveTextContent(/^App0\.1\.0Running/);
    expect(app).toHaveTextContent("up 1 h 41 m · web UI + API on :");
    expect(app).toHaveTextContent("· history in the whisper-data volume");
    expect(within(app).getByText(/history in the/)).toHaveAttribute("title", expect.stringContaining("outside Docker so it can use the Metal GPU"));
  });

  it("the This machine tile is hidden when the backend has no host API", async () => {
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    act(() => setStateForTests({ host: null, hostStatus: "absent" }));
    vi.spyOn(api, "host").mockRejectedValue(new ApiError(404, "nope"));
    render(<SystemPage />);
    await waitFor(() => expect(tileNames()).not.toContain("This machine"));
    // #75-3 A: the Assistant tile is on every host, right after Dictation
    expect(tileNames().slice(0, 2)).toEqual(["Assistant", "Workers"]);
  });

  it("Models: amber None installed; Voices: Couldn't load on an error, hidden without the TTS API", async () => {
    show({ host: macHost(), health: macHealth({ model_present: false }), workers: [worker()] });
    act(() => setStateForTests({ health: macHealth({ model_present: false }) }));
    stubFetch(macHost(), { "GET /api/tts/models": () => json({ error: "boom", detail: "boom" }, 500) });
    const r = render(<SystemPage />);
    await waitFor(() => expect(tile(/^Voices/).querySelector(".schip.bad")).toHaveTextContent("Couldn't load"));
    fireEvent.click(tile(/^Voices/));
    expect(within(document.getElementById("sysd-voices")!).getByRole("alert")).toHaveTextContent("Couldn't load the voice models");
    r.unmount();
    stubFetch(macHost(), { "GET /api/tts/models": () => json({ error: "not found" }, 404) });
    render(<SystemPage />);
    await waitFor(() => expect(tileNames()).not.toContain("Voices"));
  });

  it("Models footnotes: one line + How this works ▾ (collapsed by default)", () => {
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    render(<SystemPage />);
    const card = document.getElementById("models")!;
    expect(within(card).getByText("Managed by LM Studio · cloud models are set on their worker row.")).toBeInTheDocument();
    const how = within(card).getByRole("button", { name: /How this works/, hidden: true });
    expect(how).toHaveAttribute("aria-expanded", "false");
    expect(document.getElementById(how.getAttribute("aria-controls")!)).toHaveAttribute("hidden");
    fireEvent.click(how);
    expect(how).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(how.getAttribute("aria-controls")!)).not.toHaveAttribute("hidden");
  });
});

describe("#71-3 · one worker truth: the same word on the Workers tile, This machine and the default row", () => {
  const words = () => ({
    tile: tile(/^Workers/).querySelector(".schip")?.textContent,
    machine: document.querySelector(".hmcard .wstate .schip")?.textContent,
    row: defaultRow().querySelector(".wst .schip")?.textContent,
  });
  const cases: [string, () => void, string][] = [
    ["not set up", () => show({ host: macHost({ state: "not_set_up", worker_id: null }), health: macHealth({ setup: "missing" }, { error: "worker_not_setup" }), workers: [worker({ status: "not_set_up" })] }), "Not set up"],
    ["offline", () => show({ host: macHost(), health: macHealth(OFFLINE, { status: "worker_offline", error: "worker_offline" }), workers: [worker({ status: "offline" })] }), "Offline"],
    ["offline with the host helper down too", () => show({ host: macHost({}, { helper: { online: false, last_seen: null } }), health: macHealth(OFFLINE, { status: "worker_offline", error: "worker_offline" }), workers: [worker({ status: "offline" })] }), "Offline"],
    ["busy", () => show({ host: macHost(), health: macHealth({ busy: true, model_loaded: true }), workers: [worker({ status: "busy" })], jobs: [{ id: "j1", status: "running", filename: "call.m4a", worker_id: "wk_mac" } as unknown as Job] }), "Busy"],
    ["ready, model unloaded", () => show({ host: macHost(), health: macHealth({ model_loaded: false }), workers: [worker()] }), "Ready"],
  ];
  for (const [label, setup, word] of cases) {
    it(`${label} → ${word}`, () => {
      setup();
      render(<SystemPage />);
      expect(words()).toEqual({ tile: word, machine: word, row: word });
      expect(tile(/^This machine/).querySelector(".schip")).toHaveTextContent(word);
    });
  }

  it("ready but unloaded: the row says so under the chip; busy names the running file", () => {
    show({ host: macHost(), health: macHealth({ model_loaded: false }), workers: [worker()] });
    const r = render(<SystemPage />);
    // one fact per item, the dots drawn by .dots (a wrapped line never starts or ends on "·")
    const facts = defaultRow().querySelector(".wst small.dots")!;
    expect([...facts.children].map((x) => x.textContent)).toEqual(["model unloaded · loads on the next job", "7 ms"]);
    expect(document.querySelector(".hmcard .wstate")).toHaveTextContent("Ready· This Mac · default");
    r.unmount();
    show({ host: macHost(), health: macHealth({ busy: true }), workers: [worker({ status: "busy" })], jobs: [{ id: "j1", status: "running", filename: "call.m4a", worker_id: "wk_mac" } as unknown as Job] });
    render(<SystemPage />);
    expect(defaultRow().querySelector(".wst small")).toHaveTextContent(/^call\.m4a/);
  });

  it("the top-bar pill is not touched (the Worker line chip is the System .schip, never History's .st)", () => {
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    render(<SystemPage />);
    expect(document.querySelectorAll("#p-system .st")).toHaveLength(0);
  });
});

describe("#71-5 · Details ▾ on the default (non-cloud) row", () => {
  it("collapsed by default; toggles aria-expanded; six rows, More details four more; only on the default local row", async () => {
    const remote = worker({ id: "wk_2", name: "Office iMac", builtin: false, is_default: false });
    show({ host: macHost(), health: macHealth(), workers: [worker(), remote, groq] });
    render(<SystemPage />);
    fireEvent.click(tile(/^Workers/));
    const row = defaultRow();
    const btn = within(row).getByRole("button", { name: /^Details/ });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    const region = document.getElementById(btn.getAttribute("aria-controls")!)!;
    expect(region).toHaveAttribute("hidden");
    expect(region.querySelector("dl")).toBeNull();
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    expect(btn).toHaveTextContent("Hide details");
    expect(region).not.toHaveAttribute("hidden");
    expect(row).toContainElement(region);
    const main = region.querySelector(".wdet > dl.kv")!;
    expect(dts(main)).toEqual(["Model", "Memory", "Queue", "Unload when idle", "Uptime", "Host"]);
    const more = within(region).getByRole("button", { name: /More details/ });
    expect(more).toHaveAttribute("aria-expanded", "false");
    const extra = document.getElementById(more.getAttribute("aria-controls")!)!;
    expect(extra).toHaveAttribute("hidden");
    fireEvent.click(more);
    expect(more).toHaveAttribute("aria-expanded", "true");
    expect(extra).not.toHaveAttribute("hidden");
    expect(dts(extra)).toEqual(["Runtime", "Decoding", "Limits", "Model path"]);
    expect(within(extra).getByRole("button", { name: "Copy model path" })).toBeInTheDocument();
    // other rows: no Details
    expect(within(rowOf("Office iMac")).queryByRole("button", { name: /Details/ })).toBeNull();
    expect(within(rowOf("Groq")).queryByRole("button", { name: /Details/ })).toBeNull();
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "false");
  });

  it("W1 (ported): the Mac's details say the Mac's memory in Unload when idle", async () => {
    const K = (o: Partial<IdleKindState> = {}): IdleKindState => ({
      supported: true, reason: null, minutes: 5, default: 5, floor: 0, loaded: false, busy: false, models: [], vram_mb: null, last_used_at: null, idle_for_s: null, unloads_in_s: null, ...o,
    });
    const idle: WorkerIdle = { worker_id: "wk_mac", worker_name: "This Mac", mode: "worker", saved: true, options: IDLE_OPTIONS, read_at: "2026-11-09T10:00:00Z",
      kinds: { whisper: K(), text: K(), tts: K({ minutes: "never", loaded: true, vram_mb: 3300 }) } };
    const get = vi.spyOn(api.workers.idle, "get").mockResolvedValue(idle);
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    stubFetch(macHost());
    render(<SystemPage />);
    fireEvent.click(tile(/^Workers/));
    // the details (and their idle read) load only when opened
    expect(get).not.toHaveBeenCalled();
    fireEvent.click(within(defaultRow()).getByRole("button", { name: /^Details/ }));
    expect(await screen.findByText("· holds about 3.3 GB of memory")).toBeInTheDocument();
    expect(get.mock.calls[0][0]).toBe("wk_mac");
    expect(screen.getByText(/needs space on the Mac's memory/)).toBeInTheDocument();
  });
});

describe("#71 · the Host line (bug: 'this Mac · · 0 GB unified' while offline)", () => {
  const hostDd = () => {
    fireEvent.click(tile(/^Workers/));
    fireEvent.click(within(defaultRow()).getByRole("button", { name: /^Details/ }));
    return ddOf(defaultRow().querySelector(".wdet")!, "Host");
  };
  it("Mac online and offline", () => {
    show({ host: macHost(), health: macHealth(), workers: [worker()] });
    const r = render(<SystemPage />);
    expect(hostDd()).toHaveTextContent(/^This Mac · Apple M5 Max · 36 GB unified$/);
    r.unmount();
    show({ host: macHost(), health: macHealth(OFFLINE, { status: "worker_offline", error: "worker_offline" }), workers: [worker({ status: "offline" })] });
    render(<SystemPage />);
    const dd = hostDd();
    expect(dd.textContent).toBe("This Mac · Apple M5 Max");
    expect(dd.textContent).not.toMatch(/· ·|\b0 GB/);
    expect(ddOf(defaultRow().querySelector(".wdet")!, "Uptime")).toHaveTextContent("—");
    // no fallback model pill and no "idle" for a worker that does not answer
    const model = ddOf(defaultRow().querySelector(".wdet")!, "Model");
    expect(model.textContent).toBe("—");
    expect(model.querySelector(".pill")).toBeNull();
  });
  it("Linux online and offline", () => {
    show({ host: linuxHost, health: cudaHealth(), workers: [macOnLinux, gpuWorker()] });
    const r = render(<SystemPage />);
    expect(hostDd().textContent).toBe("This machine · NVIDIA GeForce RTX 4070 Laptop GPU · 8 GB VRAM");
    r.unmount();
    show({ host: linuxHost, health: cudaHealth({ ...OFFLINE, gpu_name: undefined } as Partial<Health["worker"]>), workers: [macOnLinux, gpuWorker({ status: "offline" })] });
    render(<SystemPage />);
    const dd = hostDd();
    expect(dd.textContent).toBe("This machine · RTX 4070");
    expect(dd.textContent).not.toMatch(/· ·|\b0 GB/);
  });
});

describe("#71 · the Linux laptop (CUDA worker)", () => {
  it("never says 'this Mac'; the builtin row is hidden; Details on the GPU worker row; Host names the GPU and VRAM", async () => {
    show({ host: linuxHost, health: cudaHealth(), workers: [macOnLinux, gpuWorker()] });
    render(<SystemPage />);
    await waitFor(() => expect(tile(/^Voices/)).toHaveTextContent("1 installed"));
    expect(tileNames()).toEqual(["This machine", "Dictation", "Assistant", "Workers", "Models", "Voices"]);
    // one truth on Linux too
    expect(tile(/^Workers/).querySelector(".schip")).toHaveTextContent("Ready");
    expect(document.querySelector(".hmcard .wstate")).toHaveTextContent("Ready· GPU worker (this machine) · default");
    fireEvent.click(tile(/^Workers/));
    expect(rowOf("This Mac")).toBeUndefined();
    const row = rowOf("GPU worker (this machine)");
    fireEvent.click(within(row).getByRole("button", { name: /^Details/ }));
    const det = row.querySelector(".wdet")!;
    expect(ddOf(det, "Host").textContent).toBe("This machine · NVIDIA GeForce RTX 4070 Laptop GPU · 8 GB VRAM");
    expect(ddOf(det, "GPU memory (VRAM)")).toHaveTextContent("2.0 / 8 GB VRAM");
    expect(document.getElementById("p-system")!.textContent).not.toMatch(/\bthis Mac\b/i);
    expect(document.querySelector(".hmcard .hmapp span[title]")).toHaveAttribute("title", expect.stringContaining("worker/cuda"));
  });
});

describe("#71-6 · Workers grid and the ⋯ menu", () => {
  it("the token sits under the URL; only Dashboard + its reason are in ⋯; Test, Edit and Remove stay", () => {
    const remote = worker({ id: "wk_2", name: "Office iMac", builtin: false, is_default: false, kind: "openai_compatible", has_token: false, token_hint: null });
    show({ host: macHost(), health: macHealth(), workers: [worker(), remote] });
    render(<SystemPage />);
    fireEvent.click(tile(/^Workers/));
    const mac = rowOf("This Mac");
    expect(mac.querySelector(".wname .kst")).toHaveTextContent("Token saved ••••08e3");
    expect(mac.querySelector(".wrow > .kst")).toBeNull();
    expect(within(mac).getByRole("button", { name: "Test" })).toBeInTheDocument();
    expect(within(mac).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(within(mac).queryByRole("button", { name: /Dashboard/ })).toBeNull();
    expect(mac.querySelector(".whint")).toBeNull();
    const office = rowOf("Office iMac");
    expect(within(office).getByRole("button", { name: "Remove" })).toBeInTheDocument();
    fireEvent.click(within(mac).getByRole("button", { name: "More actions for This Mac" }));
    const menu = screen.getByRole("menu", { name: "More actions for This Mac" });
    const items = within(menu).getAllByRole("menuitem");
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent("DashboardNot a web server, so it has no dashboard.");
    expect(items[0]).toBeDisabled();
  });

  it("the grid is scoped to the Workers card (provider rows keep theirs) and keeps the phone stack", () => {
    const css = readFileSync(resolve(__dirname, "../styles.css"), "utf8");
    const start = css.indexOf("SYSTEM · #71 batch A");
    const block = css.slice(start, css.indexOf("/* =====================", start)).replace(/\/\*[\s\S]*?\*\//g, "");
    expect(block).toContain("#workers .wrow { grid-template-columns: minmax(220px, 1.4fr) 150px minmax(160px, 1fr) 110px auto; gap: 14px; max-width: 1400px; }");
    // nothing in the block reaches the provider rows
    expect(block).not.toMatch(/\.prow/);
    const selectors = (block.match(/^[^{}\n]+\{/gm) ?? []).map((x) => x.trim()).filter((x) => !x.startsWith("@"));
    expect(selectors.length).toBeGreaterThan(10);
    for (const sel of selectors) expect(sel).toMatch(/^(#workers|#p-system)/);
    // the TOUCH TARGETS block stays last
    expect(css.indexOf("SYSTEM · #71 batch A")).toBeLessThan(css.indexOf("TOUCH TARGETS (29 Oct 2026"));
  });
});

// ---------------------------------------------------------------- Dictation (Mac + Linux)
function DictProbe() {
  const r = useTileReports().dictation;
  return <output data-testid="dict-tile">{r && r !== "hidden" ? `${r.word ?? ""}|${r.value ?? ""}` : "none"}</output>;
}
const dictInfo = (o: Partial<DictateInfo>): DictateInfo =>
  ({
    platform: "linux", helper: { online: true }, installed: true, version: "1.2", running: true, autostart: true,
    shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" }, kde_ok: true, kde_settings: true, app_url: "http://127.0.0.1:9000",
    translate_target: "en", action: null, ...o,
  }) as DictateInfo;
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};

describe("#71 · Dictation: header chip, tile and the autostart switch", () => {
  const cases: [string, "darwin" | "linux", Partial<DictateInfo>, string, string][] = [
    ["Mac", "darwin", { platform: "darwin", shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" }, shortcut_mode: "toggle", hold_available: true, chords_owned: "app", permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "not_needed" } } as Partial<DictateInfo>, "Launch at login", "Dictate ⌃⌥D"],
    ["Linux (single key RightCtrl)", "linux", { shortcuts: { dictate: "RightCtrl", translate: "Meta+Alt+T" } }, "Autostart", "Dictate Right Ctrl"],
  ];
  for (const [label, platform, o, sw, value] of cases) {
    it(`${label}: "${sw}" is a switch, the payload is unchanged, the tile says Ready · ${value}`, async () => {
      act(() => setStateForTests({ host: { platform } as unknown as HostInfo }));
      vi.spyOn(api, "dictate").mockResolvedValue(dictInfo(o));
      const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
      vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
      vi.spyOn(api, "textModel").mockRejectedValue(new Error("none"));
      render(<TileReportProvider><DictationCard /><DictProbe /></TileReportProvider>);
      await flush();
      expect(screen.getByText("Ready", { selector: ".schip.hd" })).toBeInTheDocument();
      expect(screen.getByTestId("dict-tile")).toHaveTextContent(new RegExp(`^Ready\\|${value}$`));
      const s = screen.getByRole("switch", { name: sw });
      expect(s).toHaveAttribute("aria-checked", "true");
      expect(screen.queryByRole("checkbox", { name: sw })).toBeNull();
      fireEvent.click(s);
      await waitFor(() => expect(post).toHaveBeenCalledWith({ action: "set_autostart", autostart: false }));
      expect(screen.getByRole("switch", { name: sw })).toHaveAttribute("aria-checked", "false");
    });
  }
});

// ---------------------------------------------------------------- Connections (S6)
describe("#71 S6 · Connections: Home Assistant and the LM Studio proxy report their own tiles", () => {
  const overview = { bind: "127.0.0.1", ports: { from: 10310, to: 10319 }, published: true, peer_visible: true, platform: "linux", warnings: [], limits: { max_listeners: 8 },
    reserved_ports: [10555], presets: [], engines: {},
    listeners: [{ id: "l1", type: "stt", name: "Assist EN", enabled: true, port: 10310, language: "en", engine: "whisper", model: "turbo", worker_id: null, fallback_model: null, voice: null,
      allow: ["192.168.1.60"], allow_any: false, keep_in_history: false, vocabulary: true, state: "listening", reason: null, recent: [], engine_state: null, denied: 0, last_denied: null }] } as unknown as WyOverview;
  const proxy = (o: Partial<ProxyState> = {}) =>
    ({ enabled: true, state: "listening", reason: null, port: 10555, bind: "127.0.0.1", published: true, url_hint: "http://127.0.0.1:10555/v1",
      upstream: { base_url: "host.docker.internal:1234", token_set: true, token_applies: true }, allow_mcp: false, allow_load: false, model_mode: "passthrough", model: null,
      allow: ["192.168.1.60"], allow_any: false, key: { set: true, hint: "3f9a", created_at: null }, routes: { always: [], switch_load: [], blocked: [] },
      limits: { max_concurrent: 4, max_body_mb: 8, first_byte_sec: 120, idle_sec: 60, max_sec: 600, write_stall_sec: 30, body_sec: 30 },
      counters: { requests: 0, denied: 0, unauthorized: 0, blocked: 0, busy: 0, mcp_removed: 0, upstream_errors: 0 }, warnings: [], recent: [], ...o }) as ProxyState;

  it("the proxy sits in its own section with the Home Assistant card's props, and its tile shows the real port", async () => {
    stubFetch(macHost(), { "GET /api/wyoming": (u) => (u === "/api/wyoming" ? json(overview) : json({ error: "not found" }, 404)), "GET /api/lm-proxy": () => json(proxy()) });
    go("#/system?tab=connections");
    render(<SystemPage />);
    await waitFor(() => expect(tile(/^LM Studio proxy/)).toHaveTextContent("port 10555"));
    expect(tile(/^LM Studio proxy/).querySelector(".schip.ok")).toHaveTextContent("Listening");
    expect(tile(/^LM Studio proxy/)).not.toHaveTextContent("10320");
    await waitFor(() => expect(tile(/^Home Assistant/)).toHaveTextContent("1 listener"));
    expect(tile(/^Home Assistant/).querySelector(".schip.ok")).toHaveTextContent("1 listening");
    const sec = document.getElementById("sysd-lm-proxy")!;
    expect(sec.querySelector("#ha-proxy")).not.toBeNull();
    expect(document.querySelector("#sysd-home-assistant #ha-proxy")).toBeNull();
    // the loaded Home Assistant card hands its props over: no "still loading / couldn't be read" stand-in sentence
    expect(sec).not.toHaveTextContent(/Network access is still loading|couldn't be read/);
    // the API keys link opens the section itself (no scroll hack)
    expect(within(sec).getByRole("link", { name: /Manage proxy keys/, hidden: true })).toHaveAttribute("href", "#/system?tab=storage&sec=api-keys");
  });

  it("proxy off reads Off; a failed read says Couldn't load", async () => {
    stubFetch(macHost(), { "GET /api/lm-proxy": () => json(proxy({ enabled: false, state: "off" })) });
    go("#/system?tab=connections");
    const r = render(<SystemPage />);
    await waitFor(() => expect(tile(/^LM Studio proxy/).querySelector(".schip.off")).toHaveTextContent("Off"));
    expect(tile(/^LM Studio proxy/)).toHaveTextContent("port 10555");
    r.unmount();
    stubFetch(macHost(), { "GET /api/lm-proxy": () => json({ error: "boom", detail: "boom" }, 500) });
    render(<SystemPage />);
    await waitFor(() => expect(tile(/^LM Studio proxy/).querySelector(".schip.bad")).toHaveTextContent("Couldn't load"));
  });
});
