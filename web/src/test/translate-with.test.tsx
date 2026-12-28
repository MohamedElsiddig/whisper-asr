/** 13 Dec: the Text model card's translation rows (the Whisper engine select was retired with Large-v3, 28 Dec). Every request is a stubbed fetch. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { TextModelProbe, TextModelSource, TextModelState } from "../api/types";
import { TextModelCard } from "../components/TextModel";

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
const state = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: QWEN.id, provider_id: null, cloud_allowed: false, cleanup_auto: false,
  ready: true, reason: null,
  sources: [
    { id: "lmstudio", label: "LM Studio", available: true, reason: null },
    { id: "ollama", label: "Ollama", available: true, reason: null },
    { id: "builtin", label: "Built-in", available: false, reason: "Not available here." },
    { id: "cloud", label: "Cloud", available: true, reason: null },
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

describe("Translate with", () => {
  it("defaults to the same as the Text model, no model picker, no engine select", async () => {
    stub(routes(state()));
    render(<TextModelCard />);
    expect(await screen.findByLabelText("Text model for translation")).toHaveValue("same");
    expect(screen.queryByLabelText("Translate with")).toBeNull();
    expect(screen.queryByRole("button", { name: /^Translation model/ })).toBeNull();
  });

  it("its own source reveals the model picker with that source's models", async () => {
    stub(routes(state({ translate_source: "lmstudio", translate_model: QWEN.id })));
    render(<TextModelCard />);
    expect(await screen.findByLabelText("Text model for translation")).toHaveValue("lmstudio");
    expect(await screen.findByRole("button", { name: `Translation model: ${QWEN.id}` })).toBeInTheDocument();
  });

  it("Cloud is offered only when cloud clean-up is allowed", async () => {
    stub(routes(state()));
    const { unmount } = render(<TextModelCard />);
    await screen.findByLabelText("Text model for translation");
    expect(screen.queryByRole("option", { name: "Cloud" })).toBeNull();
    unmount();
    stub(routes(state({ cloud_allowed: true })));
    render(<TextModelCard />);
    await screen.findByLabelText("Text model for translation");
    expect(screen.getByRole("option", { name: "Cloud" })).toBeInTheDocument();
  });

  it("saves the two fields", async () => {
    const f = stub(routes(state(), { "PUT /api/textmodel": (i) => json(state(JSON.parse(String(i!.body)))) }));
    render(<TextModelCard />);
    await screen.findByLabelText("Text model for translation");
    fireEvent.change(screen.getByLabelText("Text model for translation"), { target: { value: "lmstudio" } });
    fireEvent.click(await screen.findByRole("button", { name: "Translation model" }));
    fireEvent.click(await screen.findByRole("option", { name: /qwen2\.5-7b-instruct/ }));
    await screen.findByRole("button", { name: `Translation model: ${QWEN.id}` });
    const puts = f.mock.calls.filter(([, i]) => (i?.method ?? "").toUpperCase() === "PUT").map(([, i]) => JSON.parse(String(i!.body)));
    expect(puts).toEqual([{ translate_source: "lmstudio", translate_model: "" }, { translate_model: QWEN.id }]);
  });
});
