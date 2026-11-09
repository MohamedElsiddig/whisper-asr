import { describe, expect, it } from "vitest";
import type { Health, HostInfo, Job, Settings, WorkerInfo } from "../api/types";
import { hostLine, rowState, workerState } from "../lib/health";

/** Sample data only. #71-3: one worker truth for the Workers tile, This machine and the default row. */
const health = (w: Partial<Health["worker"]> = {}, o: Partial<Health> = {}): Health =>
  ({
    status: "healthy",
    error: null,
    worker: {
      online: true, backend: "mlx", model_loaded: true, device: "Apple M5 Max", runtime: "metal · mlx", model: "whisper-large-v3-turbo",
      model_path: "/Users/you/models", dtype: "fp16", active_mem_bytes: 2e9, peak_mem_bytes: 3e9, total_mem_bytes: 36 * 1024 ** 3,
      mem_kind: "unified", idle_unload_min: 5, last_used_at: null, uptime_sec: 60, setup: "ready", model_present: true, ...w,
    },
    app: { uptime_sec: 60, version: "0.1.0" },
    queue: { waiting: 0, running: 0 },
    limits: { max_upload_mb: 2048 },
    decoding: "greedy",
    ...o,
  }) as Health;

const cudaHealth = (w: Partial<Health["worker"]> = {}, o: Partial<Health> = {}) =>
  health({ backend: "cuda", device: "cuda", runtime: "cuda", mem_kind: "vram", gpu_name: "RTX 4070", total_mem_bytes: 8 * 1024 ** 3, ...w }, o);

const mac = (o: Partial<HostInfo> = {}, worker: Partial<HostInfo["worker"]> = {}): HostInfo => ({
  helper: { online: true, last_seen: null }, os: "macOS 27.2", chip: "Apple M5 Max", memory_bytes: 36 * 1024 ** 3, platform: "darwin",
  lmstudio: { found: true, path: null }, models: [], existing_env: null, gpu: null, mode: "full",
  worker: { state: "ready", detail: null, worker_id: "wk_mac", ...worker }, action: null, ...o,
});
const linux = (o: Partial<HostInfo> = {}, worker: Partial<HostInfo["worker"]> = {}): HostInfo => ({
  helper: { online: true, last_seen: null }, os: "Linux", chip: "AMD Ryzen 9", memory_bytes: 32e9, platform: "linux",
  lmstudio: { found: false, path: null }, models: [], existing_env: null, gpu: { vendor: "nvidia", name: "RTX 4070", docker_gpu: true }, mode: "app-only",
  worker: { state: "ready", detail: null, worker_id: "gpu", ...worker }, action: null, ...o,
});
const wk = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: null, model_line: null, latency_ms: 1, last_seen_at: null, ...o,
});
const gpu = (o: Partial<WorkerInfo> = {}) => wk({ id: "gpu", name: "GPU worker", kind: "openai_compatible", builtin: false, models_capable: true, ...o });
const macBuiltinOnLinux = wk({ is_default: false, available: false, reason: "not_this_platform" });
const job = (o: Partial<Job>) => ({ id: "j1", status: "running", filename: "standup.m4a", worker_id: null, ...o }) as Job;

describe("#71 workerState — Mac", () => {
  const W = [wk()];
  it("nothing yet → a skeleton, never a word", () => {
    expect(workerState(null, mac(), W)).toMatchObject({ loading: true, word: "Checking…" });
  });
  it("a running host action outranks the state it fixes", () => {
    expect(workerState(health({ setup: "missing" }), mac({ action: { id: "a", action: "setup", status: "running" } }, { state: "not_set_up" }), W).word).toBe("Setting up…");
    expect(workerState(health(), mac({ action: { id: "a", action: "start", status: "queued" } }), W)).toMatchObject({ tone: "busy", word: "Starting…" });
    expect(workerState(health(), mac({ action: { id: "a", action: "uninstall", status: "running" } }), W).word).toBe("Removing…");
    expect(workerState(health(), mac({ action: { id: "a", action: "stop", status: "running" } }), W).word).toBe("Stopping…");
    expect(workerState(health(), mac({}, { state: "setting_up" }), W).word).toBe("Setting up…");
  });
  it("app-only → Off with the app-only line (machine noun, never hard-coded)", () => {
    expect(workerState(health({ online: false }), mac({ mode: "app-only" }, { state: "not_set_up" }), W)).toEqual({ tone: "off", word: "Off", sub: "App-only mode · this Mac isn't transcribing" });
  });
  it("1 · Not set up (health setup missing, worker_not_setup, or the host says missing)", () => {
    expect(workerState(health({ setup: "missing" }), mac(), W)).toMatchObject({ tone: "warn", word: "Not set up", fix: "Set up this Mac" });
    expect(workerState(health({}, { error: "worker_not_setup" }), mac(), W).word).toBe("Not set up");
    expect(workerState(health(), mac({}, { state: "not_set_up" }), W).word).toBe("Not set up");
    // no host helper answer: the noun stays neutral
    expect(workerState(health({ setup: "missing" }), null, W).fix).toBe("Set up this machine");
  });
  it("2 · Auth failed, helper offline, Offline", () => {
    expect(workerState(health({}, { error: "worker_auth" }), mac(), W)).toMatchObject({ tone: "bad", word: "Auth failed" });
    expect(workerState(health({ online: false }), mac({ helper: { online: false, last_seen: null } }), W)).toMatchObject({ tone: "bad", word: "Offline", sub: "Host helper offline", fix: "run: make up" });
    expect(workerState(health({ online: false }, { status: "worker_offline" }), mac(), W)).toMatchObject({ tone: "bad", word: "Offline", fix: "run: make up" });
    expect(workerState(health(), mac({}, { state: "stopped" }), W).word).toBe("Offline");
    expect(workerState(health(), mac({}, { state: "error" }), W).word).toBe("Offline");
    // the helper being offline does not hide a worker that answers
    expect(workerState(health(), mac({ helper: { online: false, last_seen: null } }), W).word).toBe("Ready");
  });
  it("3 · Busy: a download, or a running job named under the chip", () => {
    const dl = { status: "running", bytes: 400, total: 1000, model_id: null } as unknown as Health["worker"]["download"];
    expect(workerState(health({ download: dl }), mac(), W)).toMatchObject({ tone: "busy", word: "Downloading 40 %" });
    expect(workerState(health({ busy: true }), mac(), W, [job({})])).toEqual({ tone: "busy", word: "Busy", sub: "standup.m4a" });
    expect(workerState(health(), mac(), [wk({ status: "busy" })], [])).toMatchObject({ word: "Busy", sub: null });
  });
  it("4 · Model missing", () => {
    expect(workerState(health({ model_present: false }), mac(), W)).toMatchObject({ tone: "warn", word: "Model missing" });
  });
  it("5 · Ready, loaded or unloaded", () => {
    expect(workerState(health(), mac(), W)).toEqual({ tone: "ok", word: "Ready", sub: "model loaded" });
    expect(workerState(health({ model_loaded: false }), mac(), W).sub).toBe("model unloaded · loads on the next job");
  });
});

describe("#71 workerState — Linux (CUDA worker)", () => {
  const W = [macBuiltinOnLinux, gpu()];
  it("not set up without a ready default → the GPU-worker fix", () => {
    expect(workerState(cudaHealth({ online: false }), linux({}, { state: "not_set_up", worker_id: null }), [macBuiltinOnLinux, gpu({ status: "offline" })])).toMatchObject({
      tone: "warn", word: "Not set up", fix: "Set up this machine as a GPU worker",
    });
  });
  it("not_set_up on the host but a ready default GPU worker → Ready (app-only is normal on Linux)", () => {
    expect(workerState(cudaHealth(), linux({}, { state: "not_set_up", worker_id: null }), W)).toMatchObject({ tone: "ok", word: "Ready" });
  });
  it("the Mac's health setup flag never applies on Linux", () => {
    expect(workerState(cudaHealth({ setup: "missing" }), linux(), W).word).toBe("Ready");
  });
  it("offline / host error → Offline with the GPU hint", () => {
    expect(workerState(cudaHealth({ online: false }), linux(), [macBuiltinOnLinux, gpu({ status: "offline" })])).toMatchObject({ tone: "bad", word: "Offline", fix: "start the GPU worker" });
    expect(workerState(cudaHealth(), linux({}, { state: "error" }), W).word).toBe("Offline");
    expect(workerState(cudaHealth(), linux(), [macBuiltinOnLinux, gpu({ status: "offline" })]).word).toBe("Offline");
  });
  it("busy with the running file", () => {
    expect(workerState(cudaHealth(), linux(), [macBuiltinOnLinux, gpu({ status: "busy" })], [job({ worker_id: "gpu", filename: "call.wav" })])).toEqual({ tone: "busy", word: "Busy", sub: "call.wav" });
  });
  it("model missing: the configured model is not on the worker (missingModel), or the row says so", () => {
    const models = [
      { key: "turbo", model_id: "turbo", size_bytes: 1, installed: true },
      { key: "large-v3", model_id: "large-v3", size_bytes: 1, installed: false },
    ] as Health["worker"]["models"];
    const settings = { final_model: "large-v3", live_model: "turbo" } as Settings;
    expect(workerState(cudaHealth({ models }), linux(), W, [], settings)).toMatchObject({ tone: "warn", word: "Model missing" });
    expect(workerState(cudaHealth({ models }), linux(), W, [], { ...settings, final_model: "turbo" } as Settings).word).toBe("Ready");
    expect(workerState(cudaHealth(), linux(), [macBuiltinOnLinux, gpu({ status: "model_missing" })]).word).toBe("Model missing");
  });
});

describe("#71 workerState — Mac with a remote OpenAI-compatible default (another machine's GPU worker)", () => {
  // This Mac's own worker is still listed but not the default; health describes the remote default.
  const remote = (o: Partial<WorkerInfo> = {}) =>
    wk({ id: "r", name: "gpu-laptop", kind: "openai_compatible", builtin: false, url: "http://192.168.1.50:9000/v1", models_capable: true, ...o });
  const W = (o: Partial<WorkerInfo> = {}) => [wk({ is_default: false }), remote(o)];
  const remoteHealth = (w: Partial<Health["worker"]> = {}, o: Partial<Health> = {}) => cudaHealth({ setup: undefined, ...w }, o);

  it("ready → Ready, whatever this Mac's own worker is doing", () => {
    expect(workerState(remoteHealth(), mac(), W())).toEqual({ tone: "ok", word: "Ready", sub: "model loaded" });
    // the Mac's MLX worker stopped, broken, never set up, or the helper down: none of it is the default's state
    expect(workerState(remoteHealth(), mac({}, { state: "stopped" }), W()).word).toBe("Ready");
    expect(workerState(remoteHealth(), mac({}, { state: "error" }), W()).word).toBe("Ready");
    expect(workerState(remoteHealth(), mac({}, { state: "not_set_up", worker_id: null }), W()).word).toBe("Ready");
    expect(workerState(remoteHealth(), mac({ helper: { online: false, last_seen: null } }), W()).word).toBe("Ready");
    // a setup running on this Mac is the Mac's business, not the remote default's
    expect(workerState(remoteHealth(), mac({ action: { id: "a", action: "setup", status: "running" } }), W()).word).toBe("Ready");
  });
  it("offline → Offline (bad), never Off, and no local make up fix", () => {
    const off = workerState(remoteHealth({ online: false }, { status: "worker_offline", error: "worker_offline" }), mac({ helper: { online: false, last_seen: null } }), W({ status: "offline" }));
    expect(off).toMatchObject({ tone: "bad", word: "Offline" });
    expect(off.fix ?? null).toBeNull();
    expect(off.sub ?? null).toBeNull();
    expect(workerState(remoteHealth(), mac(), W({ status: "offline" }))).toMatchObject({ tone: "bad", word: "Offline", fix: null });
  });
  it("auth failed and busy use the row's own status", () => {
    expect(workerState(remoteHealth(), mac(), W({ status: "auth_failed" }))).toMatchObject({ tone: "bad", word: "Auth failed" });
    expect(workerState(remoteHealth(), mac(), W({ status: "busy" }), [job({ worker_id: "r", filename: "call.wav" })])).toEqual({ tone: "busy", word: "Busy", sub: "call.wav" });
  });
});

describe("#71 rowState", () => {
  it("the other rows use the same capitalised words", () => {
    expect(rowState(wk({ status: "ready" }))).toEqual({ tone: "ok", word: "Ready" });
    expect(rowState(wk({ status: "offline" }))).toEqual({ tone: "bad", word: "Offline" });
    expect(rowState(wk({ status: "auth_failed" })).word).toBe("Auth failed");
    expect(rowState(wk({ status: "model_missing" })).tone).toBe("warn");
    expect(rowState(wk({ status: "not_set_up" })).word).toBe("Not set up");
    expect(rowState(wk({ id: "r", status: "busy" }), [job({ worker_id: "r", filename: "a.mp3" })])).toEqual({ tone: "busy", word: "Busy", sub: "a.mp3" });
  });
  it("cloud rows keep their own vocabulary, capitalised", () => {
    const cloud = (o: Partial<WorkerInfo>) => wk({ kind: "cloud", builtin: false, cloud: { last_test_at: null } as WorkerInfo["cloud"], ...o });
    expect(rowState(cloud({ cloud: { last_test_at: 1 } as WorkerInfo["cloud"] })).word).toBe("Ready");
    expect(rowState(cloud({})).word).toBe("Untested");
    expect(rowState(cloud({ status: "auth_failed" }))).toEqual({ tone: "bad", word: "Key rejected" });
    expect(rowState(cloud({ has_token: false })).word).toBe("No key");
    expect(rowState(cloud({ status: "rate_limited" })).word).toBe("Rate limited");
    expect(rowState(cloud({ status: "offline" })).word).toBe("Unreachable");
  });
});

describe("#71 hostLine (the offline 'this Mac · · 0 GB unified' bug)", () => {
  it("Mac: noun capitalised, device, unified memory", () => {
    expect(hostLine(health().worker, mac(), "darwin", wk())).toBe("This Mac · Apple M5 Max · 36 GB unified");
  });
  it("Mac offline: device '' and 0 bytes are dropped, the host's chip stands in", () => {
    const line = hostLine(health({ online: false, device: "", total_mem_bytes: 0 }).worker, mac(), "darwin", wk());
    expect(line).toBe("This Mac · Apple M5 Max");
    expect(line).not.toMatch(/· ·|0 GB/);
    expect(hostLine(health({ device: "", total_mem_bytes: 0 }).worker, null, "darwin", wk())).toBe("This Mac");
  });
  it("Linux: the GPU name and VRAM; offline never prints empty parts", () => {
    expect(hostLine(cudaHealth().worker, linux(), "linux", gpu())).toBe("This machine · RTX 4070 · 8 GB VRAM");
    const off = hostLine(cudaHealth({ online: false, device: "", gpu_name: null, total_mem_bytes: 0 }).worker, linux(), "linux", gpu());
    expect(off).toBe("This machine · RTX 4070");
    expect(off).not.toMatch(/· ·|0 GB|this Mac\b/i);
  });
  it("a default worker on another machine is named instead", () => {
    const remote = wk({ id: "r", name: "gpu-laptop", kind: "openai_compatible", builtin: false });
    expect(hostLine(cudaHealth({ gpu_name: null, device: "cuda" }).worker, mac(), "darwin", remote)).toBe("gpu-laptop · cuda · 8 GB VRAM");
  });
});
