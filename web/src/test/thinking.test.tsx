/** A64: the Thinking rows on the Text model card. Every request is a stubbed fetch. */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { TextModelProbe, TextModelSource, TextModelState } from "../api/types";
import { TextModelCard } from "../components/TextModel";
import { normaliseThinking } from "../lib/textmodel";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
type Route = (init?: RequestInit) => Response | Promise<Response>;
function stub(routes: Record<string, Route>) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const hit = routes[`${(init?.method ?? "GET").toUpperCase()} ${String(input)}`];
    return hit ? hit(init) : json({});
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const QWEN = { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B Instruct", context_tokens: 32768, loaded: true };
const AUTO = { cleanup: "auto", translate: "auto", edit: "auto", assistant: "auto", summaries: "auto", documents: "auto" } as const;
const state = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: QWEN.id, provider_id: null, cloud_allowed: false, cleanup_auto: false,
  ready: true, reason: null, thinking: { ...AUTO }, thinking_support: "unknown",
  sources: [
    { id: "lmstudio", label: "LM Studio", available: true, reason: null },
    { id: "ollama", label: "Ollama", available: true, reason: null },
    { id: "builtin", label: "Built-in", available: false, reason: "Not available here." },
    { id: "cloud", label: "Cloud", available: false, reason: "No cloud provider." },
  ],
  ...o,
});
const probe = (src: TextModelSource): TextModelProbe => ({ source: src, available: true, running: true, models: src === "lmstudio" ? [QWEN] : [], detail: null, cached: false, fetched_at: new Date().toISOString(), source_kind: "local" });
const routes = (st: TextModelState, extra: Record<string, Route> = {}) => ({
  "GET /api/textmodel": () => json(st),
  "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
  "GET /api/textmodel/models?source=ollama": () => json(probe("ollama")),
  ...extra,
});

beforeEach(() => act(() => setStateForTests({ settings: null, providers: [], health: null })));
afterEach(() => vi.unstubAllGlobals());

describe("normaliseThinking", () => {
  it("fills every task, a missing or unknown value reading as auto", () => {
    expect(normaliseThinking(undefined)).toEqual(AUTO);
    expect(normaliseThinking({ cleanup: "high", edit: "weird", nope: "off" })).toEqual({ ...AUTO, cleanup: "high" });
  });
});

describe("Thinking rows (A64)", () => {
  it("six rows, one select each, the saved level shown, Auto by default", async () => {
    stub(routes(state({ thinking: { ...AUTO, translate: "medium" } })));
    render(<TextModelCard />);
    const group = await screen.findByRole("group", { name: "Thinking" });
    const ids = within(group).getAllByRole("combobox").map((s) => s.id.replace("tm-think-", ""));
    expect(ids).toEqual(["cleanup", "translate", "edit", "assistant", "summaries", "documents"]);
    expect(screen.getByLabelText("Translate")).toHaveValue("medium");
    expect(screen.getByLabelText("Clean up")).toHaveValue("auto");
    expect([...(screen.getByLabelText("Clean up") as HTMLSelectElement).options].map((o) => o.text)).toEqual(["Auto", "No thinking", "Low", "Medium", "High"]);
  });

  it("changing one sends a partial PUT with only that task", async () => {
    const f = stub(routes(state(), { "PUT /api/textmodel": () => json(state({ thinking: { ...AUTO, edit: "high" } })) }));
    render(<TextModelCard />);
    await screen.findByRole("group", { name: "Thinking" });
    fireEvent.change(screen.getByLabelText("Edit by voice"), { target: { value: "high" } });
    await waitFor(() => expect(screen.getByLabelText("Edit by voice")).toHaveValue("high"));
    const put = f.mock.calls.find(([, i]) => (i?.method ?? "").toUpperCase() === "PUT");
    expect(JSON.parse(String(put![1]!.body))).toEqual({ thinking: { edit: "high" } });
  });

  it("a failed save puts the old level back and says so", async () => {
    stub(routes(state(), { "PUT /api/textmodel": () => json({ error: "no", detail: "no" }, 422) }));
    render(<TextModelCard />);
    await screen.findByRole("group", { name: "Thinking" });
    fireEvent.change(screen.getByLabelText("Documents"), { target: { value: "low" } });
    expect(await screen.findByText(/Couldn't save the text model/)).toBeInTheDocument();
    expect(screen.getByLabelText("Documents")).toHaveValue("auto");
  });

  it("notes: unknown support says it is tried once; refused says it is ignored", async () => {
    stub(routes(state()));
    const { unmount } = render(<TextModelCard />);
    expect(await screen.findByText(/if this one doesn't, the app tries once and stops asking/)).toBeInTheDocument();
    unmount();
    stub(routes(state({ thinking_support: "no" })));
    render(<TextModelCard />);
    expect(await screen.findByText(/the server refused it/)).toBeInTheDocument();
  });

  it("an older backend (no thinking) still shows Auto everywhere", async () => {
    const st = state();
    delete (st as { thinking?: unknown }).thinking;
    delete (st as { thinking_support?: unknown }).thinking_support;
    stub(routes(st));
    render(<TextModelCard />);
    await screen.findByRole("group", { name: "Thinking" });
    expect((screen.getByLabelText("Clean up") as HTMLSelectElement).value).toBe("auto");
  });
});
