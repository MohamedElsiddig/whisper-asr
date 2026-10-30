/**
 * GS-7 (design #58e): the GPU sharing block on the Wording card's LM Studio panel. Every request is a stubbed
 * fetch — the shared base's own API only (`/api/gpu-share*`), never a model call, never a provider.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { GpuSharing } from "../components/GpuSharing";
import { clock, eventLine, freeLine, gb, normaliseLm, normaliseShare, smallCard, taskLabel } from "../lib/gpuShare";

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
const state = (o: Record<string, unknown> = {}) => ({
  policy: "smart",
  may_unload: [],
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

afterEach(() => vi.unstubAllGlobals());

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
    expect(screen.queryByLabelText("Models we may unload")).toBeNull();
    expect(screen.queryByText("Loaded in LM Studio now")).toBeNull();
    expect(document.querySelector(".p58gh")).toBeNull();
  });

  it("Change offers Automatic, each worker and None, and saves the pick", async () => {
    const f = stub({
      ...routes(),
      "GET /api/workers": () => json({ workers: [{ id: "w1", name: "This Mac" }, { id: "w2", name: "gpu-laptop" }], routing: {} }),
      "PUT /api/gpu-share": (init) => json(state({ worker: body(init).worker })),
    });
    render(<GpuSharing />);
    await group();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    const sel = await screen.findByLabelText("Share memory with");
    await waitFor(() => expect(within(sel).getByRole("option", { name: "gpu-laptop" })).toBeInTheDocument());
    expect(within(sel).getAllByRole("option").map((o) => o.getAttribute("value"))).toEqual(["auto", "w1", "w2", "none"]);
    fireEvent.change(sel, { target: { value: "w2" } });
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ worker: "w2" });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByLabelText("Share memory with")).toBeNull();
    expect(screen.getByRole("button", { name: "Change" })).toHaveFocus();
  });
});

describe("GS-7: models we may unload", () => {
  it("defaults to None, lists LM Studio's chat models, and saves one key (or none)", async () => {
    const f = stub({ ...routes(), "PUT /api/gpu-share": (init) => json(state({ may_unload: body(init).may_unload })) });
    render(<GpuSharing />);
    await group();
    const sel = await screen.findByLabelText("Models we may unload");
    expect(sel).toHaveValue("");
    await waitFor(() => expect(within(sel).getAllByRole("option")).toHaveLength(3));
    expect(within(sel).getAllByRole("option").map((o) => o.textContent)).toEqual(["None — only models this app loaded", GEMMA, "qwen3.5-2b"]);
    fireEvent.change(sel, { target: { value: "qwen3.5-2b" } });
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ may_unload: ["qwen3.5-2b"] });
    fireEvent.change(sel, { target: { value: "" } });
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(2));
    expect(body(calls(f, "PUT", "/api/gpu-share")[1][1])).toEqual({ may_unload: [] });
  });

  it("a list set elsewhere (two keys) is shown, not overwritten", async () => {
    stub(routes({ may_unload: ["a", "b"] }));
    render(<GpuSharing />);
    await group();
    const sel = screen.getByLabelText("Models we may unload");
    expect(sel).toHaveValue("__many");
    expect(within(sel).getByRole("option", { name: "2 models: a, b" })).toBeDisabled();
  });

  it("an LM Studio older than 0.4.0 hides the dropdown and the loaded list", async () => {
    stub({ "GET /api/gpu-share": () => json(state()), "GET /api/gpu-share/lmstudio": () => json({ error: "too old", code: "lmstudio_too_old" }, 409) });
    render(<GpuSharing />);
    await group();
    await waitFor(() => expect(screen.queryByLabelText("Models we may unload")).toBeNull());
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

  it("S3: replacing a several-key list asks first; Cancel keeps it, Replace saves one key", async () => {
    const f = stub({ ...routes({ may_unload: ["a", "b"] }), "PUT /api/gpu-share": (init) => json(state({ may_unload: body(init).may_unload })) });
    render(<GpuSharing />);
    await group();
    const sel = await screen.findByLabelText("Models we may unload");
    await waitFor(() => expect(within(sel).getByRole("option", { name: "qwen3.5-2b" })).toBeInTheDocument());
    fireEvent.change(sel, { target: { value: "qwen3.5-2b" } });
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Replace the 2 models on the list? Only qwen3.5-2b may then be unloaded.");
    fireEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
    expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(0);
    fireEvent.change(sel, { target: { value: "qwen3.5-2b" } });
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Replace" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/gpu-share")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/gpu-share")[0][1])).toEqual({ may_unload: ["qwen3.5-2b"] });
  });

  it("QA 5: no worker set up (worker_id null) says so", async () => {
    stub(routes({ domain: { ...SHARED, worker_id: null, worker_name: null, shared: false, why: "no worker is set up" } }));
    render(<GpuSharing />);
    await group();
    expect(screen.getByText(/No worker is set up — nothing to share\./)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/another worker/);
  });
});
