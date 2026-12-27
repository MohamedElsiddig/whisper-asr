import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { JobDetail, Provider } from "../api/types";
import { ExportBar } from "../components/ExportBar";
import { ProvidersCard } from "../components/ProvidersCard";
import { filterModels, ModelPicker } from "../components/ModelPicker";
import { defaultProvider } from "../lib/providers";

const prov = (o: Partial<Provider>): Provider => ({
  id: "p1", kind: "anthropic", label: "Claude", base_url: null, model: "claude-opus-5-5", has_key: true, key_hint: "••••a1b2",
  is_default: true, enabled: true, last_test: null, ...o,
});

afterEach(() => vi.restoreAllMocks());

describe("providers", () => {
  it("picks the keyed default, else the first keyed provider", () => {
    expect(defaultProvider([prov({ id: "a", is_default: true, has_key: false }), prov({ id: "b", is_default: false })])?.id).toBe("b");
    expect(defaultProvider([])).toBeNull();
  });
  it("filters models by id or name", () => {
    const m = [{ id: "glm-5.1", display_name: "GLM 5.1", context_tokens: 1, recommended: false }, { id: "kimi-k2.6", display_name: "Kimi", context_tokens: null, recommended: false }];
    expect(filterModels(m, "GLM").map((x) => x.id)).toEqual(["glm-5.1"]);
    expect(filterModels(m, "")).toHaveLength(2);
  });
});

describe("ModelPicker", () => {
  it("is disabled for OpenAI without a key", () => {
    render(<ModelPicker p={prov({ id: "o", kind: "openai", label: "OpenAI", has_key: false, model: "" })} onCommit={() => {}} />);
    expect(screen.getByRole("button", { name: "OpenAI model" })).toBeDisabled();
    expect(screen.getByText("add a key to load models")).toBeInTheDocument();
  });
  it("loads OpenCode lists without a key, searches, and accepts a custom id", async () => {
    const spy = vi.spyOn(api, "providerModels").mockResolvedValue({
      models: [{ id: "glm-5.1", display_name: "GLM 5.1", context_tokens: 200000, recommended: true }],
      fetched_at: new Date().toISOString(),
      source: "cache",
    });
    const onCommit = vi.fn();
    render(<ModelPicker p={prov({ id: "go", kind: "opencode_go", label: "OpenCode Go", has_key: false, model: "glm-5.1" })} onCommit={onCommit} />);
    expect(spy).not.toHaveBeenCalled(); // owner fix: nothing loads until the picker opens
    expect(screen.getByRole("button", { name: /OpenCode Go model/ })).toHaveTextContent("glm-5.1"); // saved id without the list
    fireEvent.click(screen.getByRole("button", { name: /OpenCode Go model/ }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("go", false));
    const box = screen.getByRole("combobox");
    await screen.findByRole("option", { name: /glm-5.1/ });
    expect(box).toHaveFocus();
    expect(screen.getByRole("option", { name: /glm-5.1/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("200K ctx")).toBeInTheDocument();
    fireEvent.change(box, { target: { value: "my-model" } });
    expect(screen.getByRole("option", { name: /as a custom id/ })).toBeInTheDocument();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onCommit).toHaveBeenCalledWith("my-model");
  });
});

describe("ModelPicker while loading", () => {
  it("does not offer the typed text as a custom id before the list has loaded", async () => {
    let resolve!: (v: unknown) => void;
    vi.spyOn(api, "providerModels").mockReturnValue(new Promise((r) => (resolve = r)) as never);
    const onCommit = vi.fn();
    render(<ModelPicker p={prov({ id: "zen-slow", kind: "opencode_zen", label: "OpenCode Zen", has_key: false, model: "" })} onCommit={onCommit} />);
    fireEvent.click(screen.getByRole("button", { name: /OpenCode Zen model/ }));
    const box = screen.getByRole("combobox");
    fireEvent.change(box, { target: { value: "kimi" } });
    expect(screen.queryByRole("option", { name: /as a custom id/ })).toBeNull();
    fireEvent.keyDown(box, { key: "Enter" });
    expect(onCommit).not.toHaveBeenCalled();
    await act(async () => resolve({ models: [{ id: "kimi-k2.5", display_name: "Kimi", context_tokens: null, recommended: false }], fetched_at: new Date().toISOString(), source: "live" }));
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Enter" });
    expect(onCommit).toHaveBeenCalledWith("kimi-k2.5");
  });
});

describe("ProvidersCard", () => {
  it("unsaved OpenCode rows get the searchable picker (public lists, no key); OpenAI gets the locked picker", async () => {
    const spy = vi.spyOn(api, "providerModels").mockResolvedValue({
      models: [{ id: "glm-5.1", display_name: "GLM 5.1", context_tokens: null, recommended: false }],
      fetched_at: new Date().toISOString(),
      source: "live",
    });
    act(() => setStateForTests({ providers: [] }));
    render(<ProvidersCard />);
    expect(spy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /OpenCode Zen model/ }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("new:opencode_zen", false));
    expect(spy).not.toHaveBeenCalledWith("new:opencode_go", expect.anything());
    expect(screen.queryByRole("textbox", { name: "OpenAI model" })).toBeNull();
    expect(screen.getByRole("button", { name: "OpenAI model" })).toBeDisabled();
  });
});

describe("Generate documents", () => {
  const job = { id: "j1", status: "done", segments: [{ idx: 0, start: 0, end: 1, text: "x" }], documents: { status: "none", error: null, files: [] } } as unknown as JobDetail;
  it("shows the 409 message inline", async () => {
    act(() => setStateForTests({ providers: [] }));
    vi.spyOn(api, "documents").mockRejectedValue(new ApiError(409, "No document provider is configured."));
    render(<ExportBar job={job} view={null} onView={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Generate documents" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No document provider is configured.");
  });
  it("labels the split button with the default provider and sends its id", async () => {
    act(() => setStateForTests({ providers: [prov({}), prov({ id: "p2", label: "OpenCode Zen", kind: "opencode_zen", is_default: false })] }));
    const spy = vi.spyOn(api, "documents").mockResolvedValue({ ...job, documents: { status: "running", error: null, files: [] } });
    render(<ExportBar job={job} view={null} onView={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Generate · Claude" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("j1", "p1", "en"));
    fireEvent.click(screen.getByRole("button", { name: "Choose provider" }));
    expect(screen.getByRole("menuitem", { name: /OpenCode Zen/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Manage providers…" })).toHaveAttribute("href", "#/system?tab=docs");
  });
});
