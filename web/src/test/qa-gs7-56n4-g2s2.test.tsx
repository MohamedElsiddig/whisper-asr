/**
 * Independent QA (qa-engineer) for GS-7 (#58e), #56n4 and G2-S2 (#55e): the edges the implementers' tests do not
 * cover. Every request is a stubbed fetch or a mocked `api.*` — no network, no provider, no model call.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { DictateInfo, HostInfo, TextModelProbe, TextModelState } from "../api/types";
import { DictationCard } from "../components/DictationCard";
import { GpuSharing } from "../components/GpuSharing";
import { TextModelCard } from "../components/TextModel";
import { macChord, macChordRefusal } from "../lib/dictate";

const json = (b: unknown, status = 200) =>
  new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
type Route = (init?: RequestInit) => Response | Promise<Response>;
function stub(routes: Record<string, Route>) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const hit = routes[`${(init?.method ?? "GET").toUpperCase()} ${String(input)}`];
    return hit ? hit(init) : json({ error: "no stub" }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && (i?.method ?? "GET").toUpperCase() === method);
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// ================================================================ GS-7
const share = (o: Record<string, unknown> = {}) => ({
  policy: "smart", may_unload: [], worker: "auto", margin_mb: 600, min_resident_sec: 10, source: "lmstudio",
  applies: true,
  domain: { worker_id: "w1", worker_name: "This Mac", lm_base_url: "http://host.docker.internal:1234/v1",
    lm_host: "host.docker.internal:1234", shared: true, why: "same machine" },
  memory: { kind: "unified", total_mb: 49152, free_mb: 31744 }, footprints: [], events: [], ...o,
});
const GEMMA = "google/gemma-4-26b-a4b-qat";
const rows = [{ key: GEMMA, display_name: null, type: "llm", size_bytes: 1e10,
  loaded: [{ instance_id: "i1", ours: false, in_flight: 0, claimed: false, loaded_sec: 5 }] }];

describe("QA GS-7", () => {
  it("backend 'no worker is set up' domain (worker_id null) does not claim Whisper runs on another worker", async () => {
    // gpu_share.py domain_for: no worker row → Domain(worker_id=None, shared=False, why="no worker is set up")
    stub({
      "GET /api/gpu-share": () => json(share({ domain: { worker_id: null, worker_name: null,
        lm_base_url: "http://host.docker.internal:1234/v1", lm_host: "host.docker.internal:1234", shared: false,
        why: "no worker is set up" }, memory: { kind: null, total_mb: null, free_mb: null } })),
      "GET /api/gpu-share/lmstudio": () => json([]),
    });
    render(<GpuSharing />);
    await screen.findByRole("group", { name: "GPU sharing" });
    expect(document.querySelector(".p58row")!.textContent).not.toMatch(/another worker/);
  });

  it("a failed Force unload closes the confirm and says why on the row; nothing else changes", async () => {
    const f = stub({
      "GET /api/gpu-share": () => json(share()),
      "GET /api/gpu-share/lmstudio": () => json(rows),
      "POST /api/gpu-share/lmstudio/unload": () => json({ error: "LM Studio at host:1234 did not answer within 30 s." }, 502),
    });
    render(<GpuSharing />);
    fireEvent.click(await screen.findByRole("button", { name: `Force unload ${GEMMA}` }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Force unload" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("did not answer within 30 s");
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(calls(f, "POST", "/api/gpu-share/lmstudio/unload")).toHaveLength(1);
  });

  it("Escape from the Force button inside the dialog also closes it (focus back on the row's Force unload)", async () => {
    stub({ "GET /api/gpu-share": () => json(share()), "GET /api/gpu-share/lmstudio": () => json(rows) });
    render(<GpuSharing />);
    const force = await screen.findByRole("button", { name: `Force unload ${GEMMA}` });
    fireEvent.click(force);
    const confirmBtn = within(screen.getByRole("alertdialog")).getByRole("button", { name: "Force unload" });
    confirmBtn.focus();
    fireEvent.keyDown(confirmBtn, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(force).toHaveFocus();
  });

  it("a refused protected save puts the old choice back", async () => {
    stub({
      "GET /api/gpu-share": () => json(share()),
      "GET /api/gpu-share/lmstudio": () => json(rows),
      "PUT /api/gpu-share": () => json({ error: "protected must be a list of at most 50 exact model keys" }, 422),
    });
    render(<GpuSharing />);
    fireEvent.click(await screen.findByRole("button", { name: /^Protected \(keep loaded\)/ }));
    const box = await screen.findByRole("checkbox", { name: new RegExp(GEMMA) });
    fireEvent.click(box);
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save GPU sharing.");
    await waitFor(() => expect(screen.getByRole("checkbox", { name: new RegExp(GEMMA) })).not.toBeChecked());
  });
});

// ================================================================ #56n4
const NOW = new Date().toISOString();
const QWEN = { id: "qwen2.5-7b-instruct", name: "Qwen", context_tokens: 32768, loaded: true };
const tmState = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: QWEN.id, provider_id: null,
  cloud_allowed: false, cleanup_auto: false, ready: true, reason: null,
  sources: [
    { id: "lmstudio", label: "LM Studio", available: true, reason: null },
    { id: "ollama", label: "Ollama", available: true, reason: null },
    { id: "builtin", label: "Built-in", available: false, reason: "n/a" },
    { id: "cloud", label: "Cloud", available: false, reason: "n/a" },
  ], ...o,
});
const probe = (o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source: "lmstudio", available: true, running: true, models: [QWEN], detail: null, cached: false,
  fetched_at: NOW, source_kind: "local", ...o,
});
const TOKEN = "sk-lm-fake-qa-token";

describe("QA #56n4", () => {
  beforeEach(() => act(() => setStateForTests({ settings: null, providers: [], health: null })));

  it("a saved token is never pre-filled, and a refused save keeps the draft without rendering it as text", async () => {
    const f = stub({
      "GET /api/textmodel": () => json({ ...tmState(), lmstudio_token_set: true }),
      "PUT /api/textmodel": () => json({ error: "The LM Studio token must be one word" }, 422),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe()),
      "GET /api/textmodel/models?source=ollama": () => json(probe({ source: "ollama", running: false, models: [] })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    const input = screen.getByLabelText("LM Studio token") as HTMLInputElement;
    expect(input.value).toBe("");
    fireEvent.change(input, { target: { value: TOKEN } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(await screen.findByText(/Couldn't save the text model/)).toBeInTheDocument();
    expect((screen.getByLabelText("LM Studio token") as HTMLInputElement).value).toBe(TOKEN);
    expect(document.body.textContent).not.toContain(TOKEN);
    // nothing outside the PUT carried it
    for (const [u, i] of f.mock.calls) if (!(String(u) === "/api/textmodel" && i?.method === "PUT")) expect(String(i?.body ?? "")).not.toContain(TOKEN);
  });

  it("no token, no auth: the card is the same as before (no red field, Ready badge)", async () => {
    stub({
      "GET /api/textmodel": () => json(tmState()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe()),
      "GET /api/textmodel/models?source=ollama": () => json(probe({ source: "ollama", running: false, models: [] })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    expect(screen.getByLabelText("LM Studio token")).not.toHaveAttribute("aria-invalid");
    expect(document.querySelector(".p56t-err")).toBeNull();
    expect(screen.getByText("Ready")).toBeInTheDocument();
  });
});

// ================================================================ G2-S2
/** The shape G2-S1's host.py `dictate_state` really publishes on a Mac (permissions incl. `unknown`). */
const realMac = (o: Record<string, unknown> = {}) => ({
  platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", build: "42", running: true,
  autostart: true, launch_at_login: true, toolchain: true,
  shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" }, kde_ok: false, kde_settings: false,
  app_url: "http://127.0.0.1:9000", translate_target: "en", shortcut_mode: "toggle", hold_available: true,
  chords_owned: "app", listener: { state: "off", devices: 0, reason: "the Mac app registers its own shortcuts" },
  permissions: { microphone: "unknown", accessibility: "granted", restart_needed: false }, action: null, ...o,
}) as unknown as DictateInfo;

function mountDict(seq: DictateInfo[], platform = "darwin") {
  act(() => setStateForTests({ host: ({ platform } as unknown) as HostInfo }));
  let i = 0;
  vi.spyOn(api, "dictate").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
  vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
  vi.spyOn(api, "textModel").mockResolvedValue(tmState());
  render(<DictationCard />);
  return { post };
}
const dd = (label: string) =>
  [...document.querySelectorAll(".dict .kv dt")].find((d) => d.textContent === label)?.nextElementSibling as HTMLElement | undefined;

describe("QA G2-S2 against G2-S1's real shape", () => {
  it("renders `unknown` permissions as Unknown and never invents Input Monitoring for a chord", async () => {
    mountDict([realMac()]);
    await flush();
    const p = dd("Permissions")!;
    expect(p).toHaveTextContent("MicrophoneUnknown");
    expect(p).toHaveTextContent("AccessibilityAllowed");
    expect(p).toHaveTextContent("Input MonitoringNot needed");
    expect(dd("Launch at login")).toBeTruthy();
    expect(within(dd("Dictate")!).getByText("⌃⌥D")).toBeInTheDocument();
  });

  it("an install in progress shows the helper's own Mac labels verbatim", async () => {
    mountDict([realMac({ installed: false, running: false, permissions: null, action: { id: "a1", action: "dictate_enable", status: "running", error: null, steps: [
      { key: "toolchain", label: "Command Line Tools", status: "done" },
      { key: "build", label: "Build", status: "running" },
      { key: "app", label: "Whisper Dictate app", status: "pending" },
      { key: "autostart", label: "Launch at login", status: "pending" },
      { key: "permission", label: "Permissions", status: "pending" },
    ] } })]);
    await flush();
    const text = document.querySelector(".dsteps")!.textContent!;
    for (const l of ["Command Line Tools", "Build", "Whisper Dictate app", "Launch at login", "Permissions"]) expect(text).toContain(l);
  });

  it("single keys Fn / RightAlt read Fn 🌐 / Right ⌥ (single-keys.json)", async () => {
    mountDict([realMac({ shortcuts: { dictate: "Fn", translate: "RightAlt" } })]);
    await flush();
    expect(within(dd("Dictate")!).getByText("Fn 🌐")).toBeInTheDocument();
    expect(within(dd("Translate → English")!).getByText("Right ⌥")).toBeInTheDocument();
  });

  it("Linux card unchanged: Autostart, KDE copy, no Mac rows", async () => {
    mountDict([{ ...realMac({ platform: "linux", chords_owned: "kde", permissions: null,
      shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" } }) }], "linux");
    await flush();
    expect(dd("Autostart")).toBeTruthy();
    expect(dd("Permissions")).toBeUndefined();
    expect(dd("Shortcut mode")).toBeUndefined();
    expect(dd("Launch at login")).toBeUndefined();
    expect(within(dd("Dictate")!).getByText("Meta+Alt+D")).toBeInTheDocument();
  });
});

describe("QA G2-S2: recorder rules vs the Mac app (Chord.swift) and G2-S1 (host.mac_chord_refusal)", () => {
  // Chord.swift hotKeyRefusal: `if Chord.isSoloKey(key) { return nil }` before the ⇧ / ⌘ rules; host.py the same.
  it("⇧F5 and ⌘F5 are allowed by the app and by G2-S1 — the card must not refuse them", () => {
    expect(macChordRefusal("Shift+F5")).toBeNull();
    expect(macChordRefusal("Meta+F5")).toBeNull();
    expect(macChordRefusal("Meta+Shift+Print")).toBeNull();
  });

  // Chord.parse: KeyCodes has F1–F20 only; host.mac_chord_refusal: "isn't on a Mac keyboard — pick F1–F20."
  it("F21–F24 are refused by the app and by G2-S1 — the card must refuse them before sending", () => {
    expect(macChordRefusal("F21")).not.toBeNull();
    expect(macChordRefusal("Ctrl+Alt+F24")).not.toBeNull();
  });

  it("still matches on the shared cases", () => {
    expect(macChordRefusal("Alt+D")).not.toBeNull();
    expect(macChordRefusal("Alt+Shift+D")).not.toBeNull();
    expect(macChordRefusal("Alt+F5")).not.toBeNull();
    expect(macChordRefusal("Shift+D")).not.toBeNull();
    expect(macChordRefusal("Meta+V")).toBe("⌘V is how Whisper Dictate pastes — pick another.");
    expect(macChordRefusal("Meta+Shift+K")).not.toBeNull();
    expect(macChordRefusal("Ctrl+Alt+D")).toBeNull();
    expect(macChordRefusal("Meta+Alt+D")).toBeNull();
    expect(macChordRefusal("F13")).toBeNull();
  });

  it("the recorder refuses F21 on the row and sends nothing", async () => {
    const { post } = mountDict([realMac()]);
    await flush();
    fireEvent.click(within(dd("Dictate")!).getByRole("button", { name: "Change" }));
    const box = screen.getByRole("button", { name: /Recording the Dictate shortcut/ });
    fireEvent.keyDown(box, { key: "F21" });
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();
    expect(post).not.toHaveBeenCalled();
  });

  it("macChord keeps the modifiers of a hand-edited lower-case chord (never drops them)", () => {
    expect(macChord("ctrl+alt+d")).toBe("⌃⌥D");
  });
});
