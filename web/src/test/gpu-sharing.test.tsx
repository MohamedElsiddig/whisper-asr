/**
 * GS-7 (design #58e): the GPU sharing block on the Wording card's LM Studio panel. Every request is a stubbed
 * fetch — the shared base's own API only (`/api/gpu-share*`), never a model call, never a provider.
 */
import { emitChange } from "./changeFeed";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GpuSharing } from "../components/GpuSharing";
import { FILTER_AT } from "../components/ProtectPicker";
import { setStateForTests } from "../api/store";
import type { HostInfo } from "../api/types";
import {
  AUTO_OPTION,
  IDLE_RULE_LINE,
  OURS_LINE,
  PROTECT_WAIT,
  NONE_WORKER_OPTION,
  clock,
  eventLine,
  freeLine,
  gb,
  normaliseLm,
  normaliseShare,
  protectSummary,
  smallCard,
  taskLabel,
  workerChoices,
  workerOption,
  workerStateLine,
} from "../lib/gpuShare";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
type Route = (init?: RequestInit) => Response | Promise<Response>;

function stub(routes: Record<string, Route>) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const key = `${(init?.method ?? "GET").toUpperCase()} ${String(input)}`;
    const hit = routes[key];
    if (hit) return hit(init);
    return json({ error: `no stub for ${key}` }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const body = (init?: RequestInit) => JSON.parse(String(init?.body));
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && (i?.method ?? "GET").toUpperCase() === method);

const SHARED = { worker_id: "w1", worker_name: "This Mac", lm_base_url: "http://host.docker.internal:1234/v1", lm_host: "host.docker.internal:1234", shared: true, why: "same machine" };
/** BUG-12: the backend's own choices — detected same-machine only for the worker on LM Studio's machine. */
const W_OPTS = [
  { id: "w1", name: "This Mac", default: true, same_machine: true },
  { id: "w2", name: "gpu-laptop", default: false, same_machine: false },
];
const state = (o: Record<string, unknown> = {}) => ({
  policy: "smart",
  may_unload: [],
  rule: "idle",
  protected: [],
  worker_options: W_OPTS,
  worker: "auto",
  margin_mb: 600,
  min_resident_sec: 10,
  source: "lmstudio",
  applies: true,
  domain: SHARED,
  memory: { kind: "unified", total_mb: 49152, free_mb: 31744 },
  footprints: [],
  events: [],
  ...o,
});
const GEMMA = "google/gemma-4-26b-a4b-qat";
const lmRows = (o: { in_flight?: number; claimed?: boolean; ours?: boolean } = {}) => [
  { key: GEMMA, display_name: "Gemma 4 26B", type: "llm", size_bytes: 15.6 * 1024 ** 3, loaded: [{ instance_id: "inst-1", ours: !!o.ours, in_flight: o.in_flight ?? 0, claimed: !!o.claimed, loaded_sec: 30 }] },
  { key: "qwen3.5-2b", display_name: null, type: "llm", size_bytes: 1.4 * 1024 ** 3, loaded: [] },
  { key: "text-embedding-nomic", display_name: null, type: "embedding", size_bytes: 1e8, loaded: [] },
];
const routes = (s: Record<string, unknown> = {}, lm: unknown = lmRows()): Record<string, Route> => ({
  "GET /api/gpu-share": () => json(state(s)),
  "GET /api/gpu-share/lmstudio": () => json(lm),
});
const group = () => screen.findByRole("group", { name: "GPU sharing" });
/** Owner (1 Nov): the Protected list lives in a dropdown — open it and return its group of checkboxes. */
const protButton = () => screen.findByRole("button", { name: /^Protected \(keep loaded\)/ });
async function openProt() {
  fireEvent.click(await protButton());
  return screen.findByRole("group", { name: "Protected (keep loaded)" });
}

afterEach(() => {
  vi.unstubAllGlobals();
  setStateForTests({ host: null });
});

describe("GS-7: the policy", () => {
  it("shows the saved policy, the three hints (the chosen one highlighted) and the footer", async () => {
    stub(routes({ policy: "always" }));
    render(<GpuSharing />);
    const g = await group();
    expect(within(g).getByRole("button", { name: "Always swap" })).toHaveAttribute("aria-pressed", "true");
    expect(within(g).getByRole("button", { name: "Smart" })).toHaveAttribute("aria-pressed", "false");
    const items = document.querySelectorAll(".p58gh li");
    expect([...items].map((li) => li.querySelector("b")!.textContent)).toEqual(["Smart", "Always swap", "Off"]);
    expect(document.querySelector(".p58gh li.on b")!.textContent).toBe("Always swap");
    expect(screen.getByText(/Frees Whisper only when the text model doesn't fit next to it/)).toBeInTheDocument();
    expect(screen.getByText(/^One setting for clean-ups, dictation and Home Assistant\./)).toBeInTheDocument();
  });

  it("a pick is saved with PUT /api/gpu-share and shown at once", async () => {
    const f = stub({ ...routes(), "PUT /api/gpu-share": (init) => json(state({ policy: body(init).policy })) });
    render(<GpuSharing />);
    const g = await group();
    fireEvent.click(within(g).getByRole("button", { name: "Off" }));
    expect(within(g).getByRole("button", { name: "Off" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ policy: "off" });
    // pressing the chosen one again writes nothing
    await waitFor(() => expect(within(g).getByRole("button", { name: "Off" })).not.toBeDisabled());
    fireEvent.click(within(g).getByRole("button", { name: "Off" }));
    expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1);
  });

  it("a refused save puts the old policy back and says so", async () => {
    stub({ ...routes(), "PUT /api/gpu-share": () => json({ error: "policy must be one of off, smart, always" }, 422) });
    render(<GpuSharing />);
    const g = await group();
    fireEvent.click(within(g).getByRole("button", { name: "Always swap" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't save GPU sharing. policy must be one of off, smart, always");
    expect(within(g).getByRole("button", { name: "Smart" })).toHaveAttribute("aria-pressed", "true");
  });

  it("the read failing shows Retry, and Retry reads again", async () => {
    let n = 0;
    stub({
      "GET /api/gpu-share": () => (++n === 1 ? json({ error: "boom" }, 500) : json(state())),
      "GET /api/gpu-share/lmstudio": () => json([]),
    });
    render(<GpuSharing />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't read GPU sharing. boom");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await group()).toBeInTheDocument();
  });
});

describe("GS-7: the memory domain", () => {
  it("same machine: who shares, and the free memory", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const row = screen.getByText(/Shares memory with LM Studio on/).closest(".p58row")!;
    expect(row).toHaveTextContent("Shares memory with LM Studio on this machine · 31 of 48 GB free");
    expect(within(row as HTMLElement).getByRole("button", { name: "Change" })).toBeInTheDocument();
  });

  it("unknown memory: Smart frees only Whisper", async () => {
    stub(routes({ memory: { kind: null, total_mb: null, free_mb: null } }));
    render(<GpuSharing />);
    await group();
    expect(screen.getByText(/Shares memory with LM Studio on/).closest(".p58row")).toHaveTextContent(
      "Shares memory with LM Studio on this machine · free memory unknown — Smart frees only Whisper.",
    );
  });

  it("different machines: the seg keeps its words but is disabled, and the body is hidden", async () => {
    stub(routes({ domain: { ...SHARED, worker_name: "gpu-laptop", lm_host: "host.docker.internal:1234", shared: false, why: "LM Studio is on another machine — nothing to share" } }));
    render(<GpuSharing />);
    const g = await group();
    for (const n of ["Off", "Smart", "Always swap"]) expect(within(g).getByRole("button", { name: n })).toBeDisabled();
    expect(screen.getByText(/different machines, nothing to share/).closest("span")).toHaveTextContent(
      "Whisper runs on gpu-laptop and LM Studio on host.docker.internal:1234 — different machines, nothing to share.",
    );
    expect(screen.queryByRole("group", { name: "Unloading other models" })).toBeNull();
    expect(screen.queryByText("Loaded in LM Studio now")).toBeNull();
    expect(document.querySelector(".p58gh")).toBeNull();
  });

  it("Change offers Automatic, the backend's worker_options and None, and saves the pick", async () => {
    const f = stub({
      ...routes(),
      "PUT /api/gpu-share": (init) => json(state({ worker: body(init).worker })),
    });
    render(<GpuSharing />);
    await group();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    const sel = await screen.findByLabelText("Share memory with");
    expect(within(sel).getAllByRole("option").map((o) => o.getAttribute("value"))).toEqual(["auto", "w1", "w2", "none"]);
    // BUG-12: "(same machine)" only where the backend detected it; the list comes with the state, no /api/workers read
    expect(within(sel).getByRole("option", { name: "This Mac (same machine)" })).toBeInTheDocument();
    expect(within(sel).getByRole("option", { name: "gpu-laptop" })).toBeInTheDocument();
    expect(calls(f, "GET", "/api/workers")).toHaveLength(0);
    fireEvent.change(sel, { target: { value: "w2" } });
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ worker: "w2" });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Share memory with")).toBeNull();
    expect(screen.getByRole("button", { name: "Change" })).toHaveFocus();
  });
});

describe("BUG-12: Share memory with on Linux", () => {
  const LINUX_OPTS = [{ id: "cuda", name: "GPU worker (this machine)", default: true, same_machine: true }];

  it("never lists This Mac nor an offline worker, and never doubles the same-machine words", async () => {
    stub(routes({ worker_options: LINUX_OPTS }));
    render(<GpuSharing />);
    await group();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    const sel = await screen.findByLabelText("Share memory with");
    const texts = within(sel).getAllByRole("option").map((o) => o.textContent);
    expect(texts).toEqual(["Automatic (detect same machine)", "GPU worker (this machine)", "None (never unload Whisper)"]);
    expect(sel.textContent).not.toMatch(/This Mac/);
    expect(sel.textContent).not.toMatch(/\(same machine\).*\(same machine\)/);
  });

  it("a saved worker that is no longer offered is shown as not available, never as a choice", async () => {
    stub(routes({ worker_options: LINUX_OPTS, worker: "builtin-mac", domain: { ...SHARED, worker_id: "cuda", worker_name: "GPU worker (this machine)" } }));
    render(<GpuSharing />);
    await group();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    const sel = (await screen.findByLabelText("Share memory with")) as HTMLSelectElement;
    const stale = within(sel).getByRole("option", { name: /\(not available\)$/ });
    expect(stale).toBeDisabled();
    expect(stale).not.toHaveTextContent("(same machine)");
    expect(sel.value).toBe("builtin-mac");
  });

  it("an older backend without worker_options: /api/workers, minus unavailable and offline rows", async () => {
    const f = stub({
      ...routes({ worker_options: undefined }),
      "GET /api/workers": () => json({
        workers: [
          { id: "w1", name: "This Mac", builtin: true, enabled: true, status: "offline", available: false, reason: "not_this_platform" },
          { id: "w2", name: "Studio PC", enabled: true, status: "offline" },
          { id: "w3", name: "GPU worker", enabled: true, status: "ready", is_default: true },
        ],
        routing: {},
      }),
    });
    render(<GpuSharing />);
    await group();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    const sel = await screen.findByLabelText("Share memory with");
    await waitFor(() => expect(within(sel).getAllByRole("option").map((o) => o.textContent)).toEqual(["Automatic (detect same machine)", "GPU worker", "None (never unload Whisper)"]));
    expect(calls(f, "GET", "/api/workers")).toHaveLength(1);
  });

  it("the How this works panel names this machine on Linux, never This Mac", async () => {
    act(() => setStateForTests({ host: { platform: "linux" } as HostInfo }));
    stub(routes({ worker_options: LINUX_OPTS }));
    render(<GpuSharing />);
    await group();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    fireEvent.click(await screen.findByRole("button", { name: "How Share memory with works" }));
    const how = screen.getByRole("region", { name: "How this works" });
    expect(how).toHaveTextContent("Same machine — Whisper on This machine, LM Studio on This machine");
    expect(how).toHaveTextContent("Another machine — Whisper on another computer, LM Studio on This machine");
    expect(how.textContent).not.toMatch(/Mac/);
  });

  it("workerChoices keeps only enabled, answering workers that apply here", () => {
    expect(workerChoices([
      { id: "a", name: "A", enabled: true, status: "ready", available: false },
      { id: "b", name: "B", enabled: false, status: "ready" },
      { id: "c", name: "C", enabled: true, status: "offline" },
      { id: "d", name: "D", enabled: true, status: "busy", is_default: true },
    ])).toEqual([{ id: "d", name: "D", default: true, same_machine: false }]);
  });
});

describe("Bug batch Q5: the idle rule and Protected (keep loaded)", () => {
  const putState = (init?: RequestInit) => json(state(body(init)));

  it("idle: one plain sentence, LM Studio's chat models as checkboxes in the dropdown, and a tick saves `protected`", async () => {
    const f = stub({ ...routes(), "PUT /api/gpu-share": putState });
    render(<GpuSharing />);
    await group();
    const g = screen.getByRole("group", { name: "Unloading other models" });
    expect(g).toHaveTextContent(IDLE_RULE_LINE);
    expect(screen.queryByLabelText("Models we may unload")).toBeNull();
    const prot = await openProt();
    const boxes = await within(prot).findAllByRole("checkbox");
    expect(boxes.map((b) => b.closest("label")!.querySelector(".mono")!.textContent)).toEqual([GEMMA, "qwen3.5-2b"]);
    expect(boxes.every((b) => !(b as HTMLInputElement).checked)).toBe(true);
    fireEvent.click(within(prot).getByRole("checkbox", { name: /qwen3\.5-2b/ }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ protected: ["qwen3.5-2b"] });
    await waitFor(() => expect(within(prot).getByRole("checkbox", { name: /qwen3\.5-2b/ })).toBeChecked());
    fireEvent.click(within(prot).getByRole("checkbox", { name: /qwen3\.5-2b/ }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(2));
    expect(body(calls(f, "PUT", "/api/gpu-share")[1][1])).toEqual({ protected: [] });
  });

  it("the hint says a protected model is never unloaded, and only unprotected idle models (ours too) can be freed", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const prot = await openProt();
    const hint = document.getElementById(prot.getAttribute("aria-describedby")!)!;
    expect(hint).toHaveTextContent(PROTECT_WAIT);
    expect(hint).toHaveTextContent(OURS_LINE);
    expect(PROTECT_WAIT).toBe("A protected model is never unloaded for room — a big recording may wait.");
    expect(OURS_LINE).toBe("Unprotected idle models, including ones this app loaded, can be freed.");
    expect(hint).not.toHaveTextContent(/always freed|still freed/);
    expect(IDLE_RULE_LINE).toBe("Any idle model may be unloaded, except the ones you protect.");
  });

  it("a model this app loaded says so (not that it is freed); a saved key LM Studio no longer lists stays, ticked", async () => {
    stub(routes({ protected: ["old/model"] }, lmRows({ ours: true })));
    render(<GpuSharing />);
    await group();
    const prot = await openProt();
    await waitFor(() => expect(within(prot).getAllByRole("checkbox")).toHaveLength(3));
    expect(within(prot).getByRole("checkbox", { name: new RegExp(GEMMA) }).closest("label")).toHaveTextContent("loaded by this app");
    expect(within(prot).getByRole("checkbox", { name: new RegExp(GEMMA) }).closest("label")).not.toHaveTextContent("freed");
    const old = within(prot).getByRole("checkbox", { name: /old\/model/ });
    expect(old).toBeChecked();
    expect(old.closest("label")).toHaveTextContent("not in LM Studio now");
  });

  it("at 50 protected models the unticked boxes are disabled", async () => {
    const fifty = Array.from({ length: 50 }, (_, i) => `m${i}`);
    stub(routes({ protected: fifty }));
    render(<GpuSharing />);
    await group();
    const prot = await openProt();
    await waitFor(() => expect(within(prot).getByRole("checkbox", { name: new RegExp(GEMMA) })).toBeDisabled());
    expect(within(prot).getByRole("checkbox", { name: /^m0/ })).toBeEnabled();
    expect(screen.getByRole("dialog")).toHaveTextContent("50 of 50 — the most you can protect. Untick one to pick another.");
    expect(screen.getByRole("button", { name: /^Protected \(keep loaded\)/ })).toHaveTextContent("50 models protected");
  });

  it("the closed dropdown sums up the choice: None protected · the one key · N models protected", async () => {
    expect(protectSummary([])).toEqual({ text: "None protected", mono: false });
    expect(protectSummary(["qwen3.8-4b"])).toEqual({ text: "qwen3.8-4b", mono: true });
    expect(protectSummary(["a", "b", "c"])).toEqual({ text: "3 models protected", mono: false });
    stub(routes({ protected: ["qwen3.5-2b"] }));
    render(<GpuSharing />);
    await group();
    const btn = await protButton();
    expect(btn).toHaveAccessibleName("Protected (keep loaded) qwen3.5-2b");
    expect(btn).toHaveAttribute("aria-haspopup", "dialog");
    expect(btn).toHaveAttribute("aria-expanded", "false");
    // closed: no checkbox on the page at all
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
  });

  it("opens a panel (focus on the first box), Escape closes it and focus returns to the button", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const btn = await protButton();
    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const prot = await screen.findByRole("group", { name: "Protected (keep loaded)" });
    // portalled: outside the card, so no row or card layer can draw over it
    expect(prot.closest(".pmenu-host")!.parentElement).toBe(document.body);
    await waitFor(() => expect(within(prot).getAllByRole("checkbox")[0]).toHaveFocus());
    expect(within(prot).queryByRole("searchbox")).toBeNull();
    fireEvent.keyDown(within(prot).getAllByRole("checkbox")[0], { key: "Escape" });
    expect(screen.queryByRole("group", { name: "Protected (keep loaded)" })).toBeNull();
    expect(btn).toHaveFocus();
    expect(btn).toHaveAttribute("aria-expanded", "false");
  });

  it("an outside click closes the panel and puts focus back on the button", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const btn = await protButton();
    fireEvent.click(btn);
    const prot = await screen.findByRole("group", { name: "Protected (keep loaded)" });
    await waitFor(() => expect(within(prot).getAllByRole("checkbox")[0]).toHaveFocus());
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("group", { name: "Protected (keep loaded)" })).toBeNull();
    expect(btn).toHaveFocus();
  });

  it("Tab past the last box closes the panel from the button", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const btn = await protButton();
    fireEvent.click(btn);
    const prot = await screen.findByRole("group", { name: "Protected (keep loaded)" });
    const boxes = within(prot).getAllByRole("checkbox");
    boxes[boxes.length - 1].focus();
    fireEvent.keyDown(boxes[boxes.length - 1], { key: "Tab" });
    expect(screen.queryByRole("group", { name: "Protected (keep loaded)" })).toBeNull();
    expect(btn).toHaveFocus();
  });

  it(`more than ${FILTER_AT} models: a filter box (focused) narrows the list, and a miss says so`, async () => {
    const many = Array.from({ length: 9 }, (_, i) => ({ key: `vendor/model-${i}`, display_name: null, type: "llm", size_bytes: 1, loaded: [] }));
    const f = stub({ ...routes({}, [...many, { key: "qwen3.8-4b", display_name: null, type: "llm", size_bytes: 1, loaded: [] }]), "PUT /api/gpu-share": (i) => json(state(body(i))) });
    render(<GpuSharing />);
    await group();
    fireEvent.click(await protButton());
    const box = await screen.findByRole("searchbox", { name: "Filter models" });
    await waitFor(() => expect(box).toHaveFocus());
    const prot = screen.getByRole("group", { name: "Protected (keep loaded)" });
    expect(within(prot).getAllByRole("checkbox")).toHaveLength(10);
    fireEvent.change(box, { target: { value: "QWEN" } });
    expect(within(prot).getAllByRole("checkbox")).toHaveLength(1);
    fireEvent.click(within(prot).getByRole("checkbox", { name: /qwen3\.8-4b/ }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ protected: ["qwen3.8-4b"] });
    await waitFor(() => expect(screen.getByRole("button", { name: /^Protected \(keep loaded\)/ })).toHaveAccessibleName("Protected (keep loaded) qwen3.8-4b"));
    fireEvent.change(box, { target: { value: "nothing-like-this" } });
    expect(within(prot).queryAllByRole("checkbox")).toHaveLength(0);
    expect(prot).toHaveTextContent("No model matches “nothing-like-this”.");
  });

  it("a tick while a save is in flight keeps focus but waits (no second PUT)", async () => {
    let release: (r: Response) => void = () => {};
    const f = stub({ ...routes(), "PUT /api/gpu-share": () => new Promise<Response>((r) => (release = r)) });
    render(<GpuSharing />);
    await group();
    const prot = await openProt();
    const q = within(prot).getByRole("checkbox", { name: /qwen3\.5-2b/ });
    fireEvent.click(q);
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    const g = within(prot).getByRole("checkbox", { name: new RegExp(GEMMA) });
    expect(g).toBeEnabled();
    expect(g).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(g);
    expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1);
    await act(async () => release(json(state({ protected: ["qwen3.5-2b"] }))));
    await waitFor(() => expect(g).not.toHaveAttribute("aria-disabled"));
  });

  it("review S4: the footer says Saving… while a tick is being saved", async () => {
    let release: (r: Response) => void = () => {};
    stub({ ...routes(), "PUT /api/gpu-share": () => new Promise<Response>((r) => (release = r)) });
    render(<GpuSharing />);
    await group();
    const prot = await openProt();
    fireEvent.click(within(prot).getByRole("checkbox", { name: /qwen3\.5-2b/ }));
    await waitFor(() => expect(screen.getByRole("dialog")).toHaveTextContent("Saving…"));
    await act(async () => release(json(state({ protected: ["qwen3.5-2b"] }))));
    await waitFor(() => expect(screen.getByRole("dialog")).toHaveTextContent("1 of 50 protected"));
  });

  it("review S3: on a touch screen the first box gets focus, not the filter (no on-screen keyboard)", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q === "(pointer: coarse)", media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }));
    const many = Array.from({ length: 9 }, (_, i) => ({ key: `vendor/model-${i}`, display_name: null, type: "llm", size_bytes: 1, loaded: [] }));
    stub(routes({}, many));
    render(<GpuSharing />);
    await group();
    const prot = await openProt();
    expect(screen.getByRole("searchbox", { name: "Filter models" })).toBeInTheDocument();
    await waitFor(() => expect(within(prot).getAllByRole("checkbox")[0]).toHaveFocus());
  });

  it("review W2: the panel is placed again when its height changes (an upward panel stays on the button)", async () => {
    const seen: { el: Element; cb: () => void }[] = [];
    vi.stubGlobal(
      "ResizeObserver",
      class {
        cb: () => void;
        constructor(cb: () => void) {
          this.cb = cb;
        }
        observe(el: Element) {
          seen.push({ el, cb: this.cb });
        }
        disconnect() {}
        unobserve() {}
      },
    );
    stub(routes());
    render(<GpuSharing />);
    await group();
    const btn = await protButton();
    // the button near the bottom of a 768 px window: the panel has to open upwards
    vi.spyOn(btn, "getBoundingClientRect").mockReturnValue({ top: 700, bottom: 730, left: 20, right: 300, width: 280, height: 30, x: 20, y: 700, toJSON() {} } as DOMRect);
    fireEvent.click(btn);
    await screen.findByRole("group", { name: "Protected (keep loaded)" });
    const host = document.querySelector<HTMLElement>(".pmenu-host")!;
    const obs = seen.find((o) => o.el === host)!;
    expect(obs).toBeTruthy();
    let h = 300;
    Object.defineProperty(host, "offsetHeight", { configurable: true, get: () => h });
    act(() => obs.cb());
    expect(host.style.top).toBe(`${700 - 6 - 300}px`);
    h = 120; // a filter shrank it
    act(() => obs.cb());
    expect(host.style.top).toBe(`${700 - 6 - 120}px`);
  });

  it("allow_list: the saved list is read-only, and Switch to the idle rule saves `rule: idle`", async () => {
    const f = stub({ ...routes({ rule: "allow_list", may_unload: ["a", "b"] }), "PUT /api/gpu-share": putState });
    render(<GpuSharing />);
    await group();
    const g = screen.getByRole("group", { name: "Unloading other models" });
    expect(g).toHaveTextContent("Older rule: only these models may be unloaded: a, b (and the ones this app loaded).");
    expect(g).not.toHaveTextContent(IDLE_RULE_LINE);
    expect(within(g).queryByRole("combobox")).toBeNull();
    fireEvent.click(within(g).getByRole("button", { name: "Switch to the idle rule" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ rule: "idle" });
    await waitFor(() => expect(g).toHaveTextContent(IDLE_RULE_LINE));
  });

  it("an LM Studio older than 0.4.0 hides the rule and the loaded list", async () => {
    stub({ "GET /api/gpu-share": () => json(state()), "GET /api/gpu-share/lmstudio": () => json({ error: "too old", code: "lmstudio_too_old" }, 409) });
    render(<GpuSharing />);
    await group();
    await waitFor(() => expect(screen.queryByRole("group", { name: "Unloading other models" })).toBeNull());
    expect(screen.queryByText("Loaded in LM Studio now")).toBeNull();
  });
});

describe("GS-7: loaded in LM Studio now", () => {
  it("names each loaded instance with its size, and Unload asks without force", async () => {
    const f = stub({
      ...routes(),
      "POST /api/gpu-share/lmstudio/unload": () => json({ ok: true, instance_id: "inst-1", model: GEMMA, freed_mb: 16000, sec: 0.4, forced: false }),
    });
    render(<GpuSharing />);
    await group();
    const row = (await screen.findByText(GEMMA, { selector: "b" })).closest(".p58row")!;
    expect(row).toHaveTextContent(`Loaded in LM Studio now${GEMMA} · 15.6 GB`);
    expect(row).not.toHaveTextContent("answering");
    fireEvent.click(within(row as HTMLElement).getByRole("button", { name: `Unload ${GEMMA}` }));
    await waitFor(() => expect(calls(f, "POST", "/api/gpu-share/lmstudio/unload")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/gpu-share/lmstudio/unload")[0][1])).toEqual({ instance_id: "inst-1" });
    // both lists are read again after it
    await waitFor(() => expect(calls(f, "GET", "/api/gpu-share/lmstudio")).toHaveLength(2));
    expect(calls(f, "GET", "/api/gpu-share")).toHaveLength(2);
  });

  it("nothing loaded says so", async () => {
    stub(routes({}, [{ key: "qwen3.5-2b", type: "llm", size_bytes: 1, loaded: [] }]));
    render(<GpuSharing />);
    await group();
    expect(await screen.findByText("Nothing is loaded.")).toBeInTheDocument();
  });

  it("an answering model: Unload is refused with the server's sentence", async () => {
    stub({
      ...routes({}, lmRows({ in_flight: 1, ours: true })),
      "POST /api/gpu-share/lmstudio/unload": () => json({ error: `LM Studio is answering with ${GEMMA} — use Force unload to stop it.`, code: "answering" }, 409),
    });
    render(<GpuSharing />);
    await group();
    const row = (await screen.findByText(GEMMA, { selector: "b" })).closest(".p58row")!;
    expect(row).toHaveTextContent("answering");
    expect(row).toHaveTextContent("loaded by this app");
    fireEvent.click(within(row as HTMLElement).getByRole("button", { name: `Unload ${GEMMA}` }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`LM Studio is answering with ${GEMMA} — use Force unload to stop it.`);
  });

  it("Force unload asks first (Cancel focused), Escape returns focus, and Force sends force + confirm", async () => {
    const f = stub({
      ...routes({}, lmRows({ in_flight: 1 })),
      "POST /api/gpu-share/lmstudio/unload": () => json({ ok: true, instance_id: "inst-1", model: GEMMA, freed_mb: 16000, sec: 0.5, forced: true }),
    });
    render(<GpuSharing />);
    await group();
    const force = await screen.findByRole("button", { name: `Force unload ${GEMMA}` });
    fireEvent.click(force);
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent(`LM Studio is answering with ${GEMMA} — force unload? The reply in progress will stop.`);
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(force).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(force).toHaveFocus();
    expect(calls(f, "POST", "/api/gpu-share/lmstudio/unload")).toHaveLength(0);

    fireEvent.click(force);
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Force unload" }));
    await waitFor(() => expect(calls(f, "POST", "/api/gpu-share/lmstudio/unload")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/gpu-share/lmstudio/unload")[0][1])).toEqual({ instance_id: "inst-1", force: true, confirm: true });
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });

  it("LM Studio not answering: the row says why and offers Retry", async () => {
    let n = 0;
    stub({
      "GET /api/gpu-share": () => json(state()),
      "GET /api/gpu-share/lmstudio": () => (++n === 1 ? json({ error: "No answer from host.docker.internal:1234", code: "lmstudio_unreachable" }, 502) : json(lmRows())),
    });
    render(<GpuSharing />);
    await group();
    expect(await screen.findByText("No answer from host.docker.internal:1234")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText(GEMMA, { selector: "b" })).toBeInTheDocument();
  });
});

describe("GS-7: recent swaps and the 8 GB tip", () => {
  it("shows the last three decisions in the #56i wording", async () => {
    const at = (h: number, m: number) => new Date(2026, 9, 30, h, m).toISOString();
    stub(routes({
      events: [
        { at: at(14, 2), task: "dictation-cleanup", policy: "smart", outcome: "freed", line: "freed Whisper large-v3 · 3.1 GB · 0.6 s" },
        { at: at(13, 58), task: "clean-up", policy: "smart", outcome: "fit", line: null },
        { at: at(13, 40), task: "clean-up", policy: "smart", outcome: "kept:answering", line: "kept: LM Studio was answering" },
        { at: at(13, 0), task: "translate", policy: "smart", outcome: "fit", line: null },
      ],
    }));
    render(<GpuSharing />);
    await group();
    const items = [...document.querySelectorAll(".p58sw li")].map((li) => li.textContent);
    expect(items).toEqual([
      "14:02dictation · freed Whisper large-v3 · 3.1 GB · 0.6 s",
      "13:58clean-up · fit — nothing freed",
      "13:40clean-up · kept: LM Studio was answering",
    ]);
    expect(screen.getByText("Recent GPU swaps")).toBeInTheDocument();
  });

  it("no decisions yet: no list", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    expect(screen.queryByText("Recent GPU swaps")).toBeNull();
  });

  it("the 2B tip only on a small CUDA card", async () => {
    stub(routes({ memory: { kind: "vram", total_mb: 8188, free_mb: 2150 }, domain: { ...SHARED, worker_name: "gpu-laptop", why: "chosen on the card" } }));
    const first = render(<GpuSharing />);
    await group();
    expect(screen.getByText(/Shares memory with LM Studio on/).closest(".p58row")).toHaveTextContent("on gpu-laptop · 2.1 of 8 GB free");
    expect(screen.getByText(/A 2B text model \(e\.g\. qwen3\.5-2b\) fits next to Whisper on this 8 GB card/)).toBeInTheDocument();
    first.unmount();
    stub(routes());
    render(<GpuSharing />);
    await group();
    expect(screen.queryByText(/A 2B text model/)).toBeNull();
  });
});

describe("GS-7: lib", () => {
  it("normalises only the real API", () => {
    expect(normaliseShare({})).toBeNull();
    expect(normaliseShare({ policy: "maybe" })).toBeNull();
    const s = normaliseShare({ policy: "off", may_unload: ["a", 3, ""], events: [{ at: "x" }, { nope: 1 }] })!;
    expect(s.may_unload).toEqual(["a"]);
    expect(s.events).toHaveLength(1);
    expect(s.memory).toEqual({ kind: null, total_mb: null, free_mb: null });
    expect(normaliseLm([{ key: "m", loaded: [{ instance_id: "" }, { instance_id: "i" }] }, { nokey: 1 }])).toEqual([
      { key: "m", display_name: null, type: null, size_bytes: null, loaded: [{ instance_id: "i", ours: false, in_flight: 0, claimed: false, loaded_sec: null }] },
    ]);
    expect(normaliseLm({})).toEqual([]);
    // Bug batch: rule/protected/worker_options; an older backend's rule is derived like the backend's migration
    expect(s.rule).toBe("allow_list");
    expect(s.protected).toEqual([]);
    expect(s.worker_options).toBeNull();
    expect(normaliseShare({ policy: "smart", may_unload: ["*"] })!.rule).toBe("idle");
    expect(normaliseShare({ policy: "smart", may_unload: [] })!.rule).toBe("idle");
    const n = normaliseShare({ policy: "smart", rule: "idle", may_unload: ["a"], protected: ["p", 1], worker_options: [{ id: "w", name: "W", same_machine: true }, { name: "no id" }] })!;
    expect(n.rule).toBe("idle");
    expect(n.protected).toEqual(["p"]);
    expect(n.worker_options).toEqual([{ id: "w", name: "W", default: false, same_machine: true }]);
  });

  it("formats numbers and words", () => {
    expect(gb(49152)).toBe("48");
    expect(gb(2150)).toBe("2.1");
    expect(freeLine({ kind: "vram", total_mb: 8192, free_mb: null })).toBeNull();
    expect(smallCard({ kind: "unified", total_mb: 8192, free_mb: 1 })).toBeNull();
    expect(smallCard({ kind: "vram", total_mb: 12288, free_mb: 1 })).toBeNull();
    expect(smallCard({ kind: "vram", total_mb: 8188, free_mb: 1 })).toBe(8);
    expect(taskLabel("dictation-cleanup")).toBe("dictation");
    expect(taskLabel("manual")).toBe("you");
    expect(eventLine({ at: "", task: "", policy: "smart", outcome: "didnt-fit", line: null })).toBe("didn't fit — ran partly on CPU");
    expect(eventLine({ at: "", task: "", policy: "smart", outcome: "kept:protected", line: null })).toBe("kept: protected in the settings");
    expect(clock("not a date")).toBe("not a date");
  });
});

describe("GS-7 review fixes", () => {
  const two = [
    { key: "a-model", display_name: null, type: "llm", size_bytes: 1e9, loaded: [{ instance_id: "ia", ours: false, in_flight: 0, claimed: false, loaded_sec: 1 }] },
    { key: "b-model", display_name: null, type: "llm", size_bytes: 1e9, loaded: [{ instance_id: "ib", ours: false, in_flight: 0, claimed: false, loaded_sec: 1 }] },
  ];

  it("W4: after an unload, focus moves to the row now in its place, and to the policy group when none is left", async () => {
    let left = two;
    stub({
      "GET /api/gpu-share": () => json(state()),
      "GET /api/gpu-share/lmstudio": () => json(left),
      "POST /api/gpu-share/lmstudio/unload": (init) => {
        left = left.filter((r) => r.loaded[0].instance_id !== body(init).instance_id);
        return json({ ok: true, instance_id: body(init).instance_id, model: "x", freed_mb: 1, sec: 0.1, forced: false });
      },
    });
    render(<GpuSharing />);
    await group();
    fireEvent.click(await screen.findByRole("button", { name: "Unload a-model" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Unload b-model" })).toHaveFocus());
    fireEvent.click(screen.getByRole("button", { name: "Unload b-model" }));
    await waitFor(() => expect(screen.getByRole("group", { name: "GPU sharing" })).toHaveFocus());
  });

  it("W4: a failed unload keeps the row and puts focus on its Force unload", async () => {
    stub({
      "GET /api/gpu-share": () => json(state()),
      "GET /api/gpu-share/lmstudio": () => json(two),
      "POST /api/gpu-share/lmstudio/unload": () => json({ error: "LM Studio did not answer." }, 502),
    });
    render(<GpuSharing />);
    await group();
    fireEvent.click(await screen.findByRole("button", { name: "Unload a-model" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("LM Studio did not answer.");
    await waitFor(() => expect(screen.getByRole("button", { name: "Force unload a-model" })).toHaveFocus());
  });

  it("W5: two rows can be unloading at once, each with its own busy state", async () => {
    const pending: ((r: Response) => void)[] = [];
    stub({
      "GET /api/gpu-share": () => json(state()),
      "GET /api/gpu-share/lmstudio": () => json(two),
      "POST /api/gpu-share/lmstudio/unload": () => new Promise<Response>((res) => pending.push(res)),
    });
    render(<GpuSharing />);
    await group();
    fireEvent.click(await screen.findByRole("button", { name: "Unload a-model" }));
    fireEvent.click(screen.getByRole("button", { name: "Unload b-model" }));
    expect(screen.getByRole("button", { name: "Unload a-model" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Unload b-model" })).toBeDisabled();
    pending[0](json({ ok: true, instance_id: "ia", model: "a", freed_mb: 1, sec: 0.1, forced: false }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Unload a-model" })).toBeEnabled());
    expect(screen.getByRole("button", { name: "Unload b-model" })).toBeDisabled();
  });

  it("QA 5: no worker set up (worker_id null) says so", async () => {
    stub(routes({ domain: { ...SHARED, worker_id: null, worker_name: null, shared: false, why: "no worker is set up" } }));
    render(<GpuSharing />);
    await group();
    expect(screen.getByText(/No worker is set up — nothing to share\./)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/another worker/);
  });
});

// ------------------------------------------------------------------ #63 (approved 2026-10-30): explain "Share memory with"
const WORKERS = { "GET /api/workers": () => json({ workers: [{ id: "w1", name: "This Mac" }, { id: "w2", name: "gpu-laptop" }], routing: {} }) };
const OTHER = { ...SHARED, worker_id: "w2", worker_name: "gpu-laptop", shared: false, why: "LM Studio is on another machine — nothing to share" };

async function openChange(s: Record<string, unknown> = {}) {
  stub({ ...routes(s), ...WORKERS });
  render(<GpuSharing />);
  await group();
  fireEvent.click(screen.getByRole("button", { name: "Change" }));
  const sel = await screen.findByLabelText("Share memory with");
  await waitFor(() => expect(within(sel).getAllByRole("option").length).toBeGreaterThan(2));
  return sel as HTMLSelectElement;
}

describe("#63b: short option labels", () => {
  it.each([
    ["This Mac", true, "This Mac (same machine)"],
    ["gpu-laptop", false, "gpu-laptop"],
    ["exactly-twenty-four-char", true, "exactly-twenty-four-char (same machine)"],
    ["a-very-long-worker-name-on-the-lan", true, "a-very-long-worker-name-… (same machine)"],
    ["  padded  ", true, "padded (same machine)"],
    // BUG-12: a name that already says it is never doubled
    ["GPU worker (this machine)", true, "GPU worker (this machine)"],
    ["Box on the same machine", true, "Box on the same machine"],
  ])("workerOption(%j, %j) → %j", (name, same, want) => {
    expect(workerOption(name, same)).toBe(want);
  });

  it("Automatic and None are short and never the old long sentences", () => {
    expect(AUTO_OPTION).toBe("Automatic (detect same machine)");
    expect(NONE_WORKER_OPTION).toBe("None (never unload Whisper)");
  });

  it("the select offers the short labels, none with an em dash or 'when it's'", async () => {
    const sel = await openChange();
    const texts = within(sel).getAllByRole("option").map((o) => o.textContent ?? "");
    expect(texts).toEqual(["Automatic (detect same machine)", "This Mac (same machine)", "gpu-laptop", "None (never unload Whisper)"]);
    for (const t of texts) {
      expect(t).not.toContain("—");
      expect(t).not.toContain("when it's");
    }
  });
});

describe("#63b: the detected line (workerStateLine)", () => {
  const sh = (worker: string, domain: unknown) => ({ worker, domain: domain as never });
  it.each([
    ["auto + same machine", sh("auto", SHARED), { on: true, lead: "Detected: ", name: "This Mac", tail: " — same machine as LM Studio." }],
    ["auto + another machine", sh("auto", OTHER), { on: false, lead: "Detected: ", name: "gpu-laptop", tail: " — another machine, nothing to free." }],
    ["a worker picked by hand", sh("w2", { ...SHARED, worker_id: "w2", worker_name: "gpu-laptop", why: "chosen on the card" }), { on: true, lead: "You chose ", name: "gpu-laptop", tail: " — treated as same machine as LM Studio." }],
    ["None", sh("none", null), { on: false, lead: "Whisper is never unloaded for LM Studio.", name: null, tail: "" }],
  ])("%s", (_n, share, want) => {
    expect(workerStateLine(share)).toEqual(want);
  });

  it("auto with no worker set up has no line (the domain line already says so)", () => {
    expect(workerStateLine(sh("auto", { ...SHARED, worker_id: null, worker_name: null, shared: false }))).toBeNull();
    expect(workerStateLine(sh("auto", null))).toBeNull();
  });

  it("a picked worker that no longer exists (the server fell back to the default) is not claimed as chosen", () => {
    const line = workerStateLine(sh("w9", OTHER))!;
    expect(line.on).toBe(false);
    expect(line.name).toBe("w9");
    expect(line.lead).not.toContain("You chose");
    expect(line.tail).toContain("isn't set up any more");
  });

  it("a picked worker's name comes from the worker list first, then the domain, then its id", () => {
    expect(workerStateLine(sh("w9", null), { w9: "Studio PC" })!.name).toBe("Studio PC");
    expect(workerStateLine(sh("w9", null))!.name).toBe("w9");
  });

  it.each([
    ["auto + same machine", {}, "Detected: This Mac — same machine as LM Studio.", false],
    ["auto + another machine", { domain: OTHER }, "Detected: gpu-laptop — another machine, nothing to free.", true],
    ["a worker picked by hand", { worker: "w2", domain: { ...SHARED, worker_id: "w2", worker_name: "gpu-laptop", why: "chosen on the card" } }, "You chose gpu-laptop — treated as same machine as LM Studio.", false],
    ["None", { worker: "none", domain: null }, "Whisper is never unloaded for LM Studio.", true],
  ])("renders %s as a status line under the select", async (_n, s, text, grey) => {
    const sel = await openChange(s);
    const line = document.getElementById("gpu-worker-state")!;
    expect(line).toHaveAttribute("role", "status");
    expect(line).toHaveTextContent(text);
    expect(line.querySelector(".p58dot")!.classList.contains("n")).toBe(grey);
    expect(sel).toHaveAttribute("aria-describedby", "gpu-worker-state gpu-worker-hint");
  });
});

describe("#63a: the hint and the How this works panel", () => {
  it("shows one hint under the select and a closed ⓘ panel", async () => {
    await openChange();
    expect(document.getElementById("gpu-worker-hint")).toHaveTextContent(
      "The worker on the same machine as LM Studio. Its Whisper is unloaded for a moment so the text model fits.",
    );
    const i = screen.getByRole("button", { name: "How Share memory with works" });
    expect(i).toHaveAttribute("aria-expanded", "false");
    expect(i).toHaveAttribute("aria-controls", "gpu-worker-how");
    expect(document.getElementById("gpu-worker-how")).not.toBeVisible();
    expect(screen.queryByRole("region", { name: "How this works" })).toBeNull();
  });

  it("ⓘ toggles the panel and aria-expanded", async () => {
    await openChange();
    const i = screen.getByRole("button", { name: "How Share memory with works" });
    fireEvent.click(i);
    expect(i).toHaveAttribute("aria-expanded", "true");
    const how = screen.getByRole("region", { name: "How this works" });
    expect(how).toBeVisible();
    expect(how).toHaveTextContent("Same machine — Whisper on This Mac, LM Studio on This Mac: memory is shared, Whisper can be unloaded.");
    expect(how).toHaveTextContent("Another machine — Whisper on gpu-laptop, LM Studio on This Mac: separate memory, nothing to unload.");
    expect(how).toHaveTextContent(/Automatic takes your default worker .* None never unloads Whisper\./);
    fireEvent.click(i);
    expect(i).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("region", { name: "How this works" })).toBeNull();
  });

  it("× closes it and focus returns to ⓘ", async () => {
    await openChange();
    const i = screen.getByRole("button", { name: "How Share memory with works" });
    fireEvent.click(i);
    const how = screen.getByRole("region", { name: "How this works" });
    const x = within(how).getByRole("button", { name: "Close" });
    x.focus();
    fireEvent.click(x);
    expect(i).toHaveAttribute("aria-expanded", "false");
    expect(i).toHaveFocus();
  });

  it("Esc inside the panel (or on ⓘ) closes it and focus returns to ⓘ", async () => {
    await openChange();
    const i = screen.getByRole("button", { name: "How Share memory with works" });
    fireEvent.click(i);
    const x = within(screen.getByRole("region", { name: "How this works" })).getByRole("button", { name: "Close" });
    x.focus();
    fireEvent.keyDown(x, { key: "Escape" });
    expect(i).toHaveAttribute("aria-expanded", "false");
    expect(i).toHaveFocus();
    fireEvent.click(i);
    fireEvent.keyDown(i, { key: "Escape" });
    expect(i).toHaveAttribute("aria-expanded", "false");
  });

  it("closing the control with Done or Change does not leave the panel open next time", async () => {
    await openChange();
    fireEvent.click(screen.getByRole("button", { name: "How Share memory with works" }));
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    await screen.findByLabelText("Share memory with");
    expect(screen.getByRole("button", { name: "How Share memory with works" })).toHaveAttribute("aria-expanded", "false");
  });

  it("in the DOM the order is select row → state → hint → panel, with Done before them (CSS moves it last on a phone)", async () => {
    await openChange();
    const row = document.getElementById("gpu-worker")!.closest(".p58row")!;
    expect(row.classList.contains("p63row")).toBe(true);
    const kids = [...row.children].map((c) => c.id || c.className);
    expect(kids).toEqual(["p63lab", "gpu-worker", "link", "gpu-worker-state", "gpu-worker-hint", "gpu-worker-how"]);
  });
});

describe("#63c: intro and the protected hint", () => {
  it("the intro sits under the GPU sharing heading", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const intro = document.querySelector(".p63intro")!;
    expect(intro).toHaveTextContent("When a clean-up needs LM Studio, the app can unload Whisper for a moment to make room on the graphics card.");
    expect(intro.previousElementSibling!.classList.contains("p58h")).toBe(true);
  });

  it("the protected hint describes the dropdown (and its list) and sits right under it", async () => {
    stub(routes());
    render(<GpuSharing />);
    await group();
    const btn = await protButton();
    expect(btn).toHaveAttribute("aria-describedby", "gpu-prot-hint");
    expect(btn.closest(".p58prot")!.nextElementSibling).toBe(document.getElementById("gpu-prot-hint"));
    fireEvent.click(btn);
    expect(await screen.findByRole("group", { name: "Protected (keep loaded)" })).toHaveAttribute("aria-describedby", "gpu-prot-hint");
  });

  it("no protected hint when that block is hidden (another machine)", async () => {
    stub(routes({ domain: OTHER }));
    render(<GpuSharing />);
    await group();
    expect(document.getElementById("gpu-prot-hint")).toBeNull();
    expect(document.querySelector(".p63intro")).toBeInTheDocument();
  });
});

describe("#69 live updates", () => {
  it("a gpu_share change re-reads the policy and shows the new one", async () => {
    let policy = "smart";
    stub({ "GET /api/gpu-share": () => json(state({ policy })), "GET /api/gpu-share/lmstudio": () => json(lmRows()) });
    render(<GpuSharing />);
    const g = await group();
    expect(within(g).getByRole("button", { name: "Smart" })).toHaveAttribute("aria-pressed", "true");
    policy = "always";
    emitChange("gpu_share");
    await waitFor(() => expect(within(g).getByRole("button", { name: "Always swap" })).toHaveAttribute("aria-pressed", "true"));
  });
});

describe("#69 review W1", () => {
  it("an event during a save is read once the save settles (no second event)", async () => {
    let policy = "smart";
    let release!: () => void;
    const f = stub({
      "GET /api/gpu-share": () => json(state({ policy })),
      "GET /api/gpu-share/lmstudio": () => json(lmRows()),
      "PUT /api/gpu-share": () => new Promise<Response>((r) => (release = () => r(json(state({ policy: "off" }))))),
    });
    render(<GpuSharing />);
    const g = await group();
    fireEvent.click(within(g).getByRole("button", { name: "Off" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    const n = calls(f, "GET", "/api/gpu-share").length;
    policy = "always"; // changed on another device meanwhile
    emitChange("gpu_share");
    await new Promise((r) => setTimeout(r, 700));
    expect(calls(f, "GET", "/api/gpu-share").length).toBe(n); // held while saving
    release();
    await waitFor(() => expect(calls(f, "GET", "/api/gpu-share").length).toBe(n + 1));
    await waitFor(() => expect(within(g).getByRole("button", { name: "Always swap" })).toHaveAttribute("aria-pressed", "true"));
  });
});
