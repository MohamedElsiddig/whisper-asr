import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Provider } from "../api/types";
import { ProvidersCard } from "../components/ProvidersCard";

afterEach(() => vi.restoreAllMocks());
const prov = (o: Partial<Provider>): Provider => ({
  id: "x", kind: "openai", label: "OpenAI", base_url: null, model: "", has_key: false, key_hint: null, is_default: false, enabled: true, last_test: null, ...o,
});
const M = (id: string) => ({ id, display_name: id, context_tokens: null, recommended: false });
const rowOf = (name: string) => screen.getByText(name, { selector: ".pname b" }).closest("li")!;

describe("provider rows with no keys (real backend: GET /api/providers → [])", () => {
  it("renders a picker on every row: Claude opens a built-in list and the pick persists, OpenAI is locked", async () => {
    act(() => setStateForTests({ providers: [] }));
    const created = prov({ id: "prv_new_claude", kind: "anthropic", label: "Claude", model: "claude-sonnet-5-5" });
    const add = vi.spyOn(api, "addProvider").mockResolvedValue(created);
    const list = vi.spyOn(api, "providerModels").mockResolvedValue({ models: [M("claude-opus-5-5"), M("claude-sonnet-5-5")], fetched_at: new Date().toISOString(), source: "builtin" });
    render(<ProvidersCard />);
    expect(document.querySelectorAll(".pmodel input[type=text]")).toHaveLength(0); // never a plain input
    expect(within(rowOf("OpenAI")).getByRole("button", { name: "OpenAI model" })).toBeDisabled();
    expect(within(rowOf("OpenAI")).getByText("add a key to load models")).toBeInTheDocument();
    expect(list).not.toHaveBeenCalled(); // owner fix: no list requests on load
    fireEvent.click(within(rowOf("Claude")).getByRole("button", { name: /Claude model/ }));
    await waitFor(() => expect(list).toHaveBeenCalledWith("new:anthropic", false));
    expect(list).not.toHaveBeenCalledWith("new:openai", expect.anything());
    expect(await screen.findByText(/built-in list · add a key to refresh/)).toBeInTheDocument();
    expect(add).not.toHaveBeenCalled(); // opening creates nothing
    fireEvent.click(screen.getByRole("option", { name: /claude-sonnet-5-5/ }));
    await waitFor(() => expect(add).toHaveBeenCalledWith({ kind: "anthropic", model: "claude-sonnet-5-5" }));
  });
});

describe("keys → models", () => {
  it("save key → refresh=1 → the key's list shows", async () => {
    const openai = prov({ id: "prv_oa1" });
    act(() => setStateForTests({ providers: [openai] }));
    vi.spyOn(api, "updateProvider").mockResolvedValue({ ...openai, has_key: true, key_hint: "••••9f2c" });
    const models = vi.spyOn(api, "providerModels").mockResolvedValue({ models: [M("gpt-5"), M("gpt-5-mini")], fetched_at: new Date().toISOString(), source: "live" });
    render(<ProvidersCard />);
    const row = rowOf("OpenAI");
    fireEvent.click(within(row).getByRole("button", { name: "Add key" }));
    fireEvent.change(within(row).getByLabelText("OpenAI API key"), { target: { value: "sk-test-9f2c-0123456789" } });
    fireEvent.click(within(row).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(models).toHaveBeenCalledWith("prv_oa1", true));
  });
  it("shows the refreshed list in the picker after a key save", async () => {
    const keyed = prov({ id: "prv_oa2", has_key: true, key_hint: "••••9f2c" });
    act(() => setStateForTests({ providers: [keyed] }));
    vi.spyOn(api, "providerModels").mockResolvedValue({ models: [M("gpt-5"), M("gpt-5-mini")], fetched_at: new Date().toISOString(), source: "live" });
    render(<ProvidersCard />);
    fireEvent.click(await within(rowOf("OpenAI")).findByRole("button", { name: /OpenAI model/ }));
    expect(await screen.findByRole("option", { name: /gpt-5-mini/ })).toBeInTheDocument();
    expect(screen.getByText(/2 models available to this key · refreshed/)).toBeInTheDocument();
  });
  it("a rejected key shows in the picker and the Test result", async () => {
    const openai = prov({ id: "prv_oa3" });
    act(() => setStateForTests({ providers: [openai] }));
    vi.spyOn(api, "updateProvider").mockResolvedValue({ ...openai, has_key: true, key_hint: "••••dead" });
    vi.spyOn(api, "providerModels").mockRejectedValue(new ApiError(409, "key rejected by the provider (401)"));
    render(<ProvidersCard />);
    const row = rowOf("OpenAI");
    fireEvent.click(within(row).getByRole("button", { name: "Add key" }));
    fireEvent.change(within(row).getByLabelText("OpenAI API key"), { target: { value: "sk-dead-0123456789abcdef" } });
    fireEvent.click(within(row).getByRole("button", { name: "Save" }));
    expect(await within(row).findByText("✗ key rejected")).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: /OpenAI model/ }));
    expect(await screen.findByText(/key rejected — check the key/)).toBeInTheDocument();
  });
  it("keeps a choice the key no longer offers and flags it", async () => {
    const go = prov({ id: "prv_go1", kind: "opencode_go", label: "OpenCode Go", model: "glm-5.1", has_key: true, key_hint: "••••lite", base_url: "https://opencode.ai/zen/go/v1" });
    act(() => setStateForTests({ providers: [go] }));
    vi.spyOn(api, "providerModels").mockResolvedValue({ models: [M("kimi-k2.6")], fetched_at: new Date().toISOString(), source: "live" });
    render(<ProvidersCard />);
    fireEvent.click(within(rowOf("OpenCode Go")).getByRole("button", { name: /OpenCode Go model/ }));
    expect(await screen.findByText(/isn't available to this key. Pick another model below./)).toBeInTheDocument();
    expect(within(rowOf("OpenCode Go")).getByText("· not available to this key")).toBeInTheDocument();
  });
});

describe("#69 live updates: providers", () => {
  it("a providers change re-reads the list: a key saved on another device shows", async () => {
    const openai = prov({ id: "prv_oa9" });
    act(() => setStateForTests({ providers: [openai] }));
    const get = vi.spyOn(api, "providers").mockResolvedValue([{ ...openai, has_key: true, key_hint: "••••9f2c" }]);
    render(<ProvidersCard />);
    expect(within(rowOf("OpenAI")).getByText("no key")).toBeInTheDocument();
    emitChange("providers");
    expect(await within(rowOf("OpenAI")).findByText("••••9f2c")).toBeInTheDocument();
    expect(get).toHaveBeenCalled();
  });

  it("69a editor: a key you are typing is kept when the key changes elsewhere; Reload drops it", async () => {
    const keyed = prov({ id: "prv_oa8", has_key: true, key_hint: "••••1111" });
    act(() => setStateForTests({ providers: [keyed] }));
    render(<ProvidersCard />);
    fireEvent.click(within(rowOf("OpenAI")).getByRole("button", { name: "Edit" }));
    fireEvent.change(within(rowOf("OpenAI")).getByLabelText("OpenAI API key"), { target: { value: "sk-mine-0123456789abcdef" } });
    act(() => setStateForTests({ providers: [{ ...keyed, key_hint: "••••2222" }] }));
    expect(await within(rowOf("OpenAI")).findByText(/API key has a new value\. Save keeps your API key; Reload shows theirs\./)).toBeInTheDocument();
    expect(within(rowOf("OpenAI")).getByLabelText("OpenAI API key")).toHaveValue("sk-mine-0123456789abcdef");
    fireEvent.click(within(rowOf("OpenAI")).getByRole("button", { name: /^Reload OpenAI/ }));
    await waitFor(() => expect(within(rowOf("OpenAI")).getByLabelText("OpenAI API key")).toHaveValue(""));
    expect(within(rowOf("OpenAI")).getByText("Reloaded · new values shown")).toBeInTheDocument();
  });

  it("69a editor: removed elsewhere — Save off, Close", async () => {
    const keyed = prov({ id: "prv_oa7", has_key: true, key_hint: "••••1111" });
    act(() => setStateForTests({ providers: [keyed] }));
    render(<ProvidersCard />);
    fireEvent.click(within(rowOf("OpenAI")).getByRole("button", { name: "Edit" }));
    fireEvent.change(within(rowOf("OpenAI")).getByLabelText("OpenAI API key"), { target: { value: "sk-mine-0123456789abcdef" } });
    act(() => setStateForTests({ providers: [] }));
    expect(await within(rowOf("OpenAI")).findByText(/OpenAI was removed, so its key can't be saved\./)).toBeInTheDocument();
    expect(within(rowOf("OpenAI")).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(within(rowOf("OpenAI")).getByRole("button", { name: "Close the form" }));
    await waitFor(() => expect(within(rowOf("OpenAI")).queryByLabelText("OpenAI API key")).toBeNull());
  });
});
