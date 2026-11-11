import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import { KeyStatus } from "../components/KeyStatus";
import { ProvidersCard } from "../components/ProvidersCard";
import { keyFormat, KEY_DEBOUNCE_MS, useKeyCheck, type LiveAnswer } from "../lib/keys";

const GOOD = "sk-ant-api03-0123456789abcdefghij";

describe("keyFormat (A65, stage A: instant, offline)", () => {
  it.each([
    ["anthropic", "", "empty"],
    ["anthropic", GOOD, "ok"],
    ["anthropic", "sk-ant-short", "bad"],                              // under 16 characters
    ["anthropic", "sk-ant-0123456789 abcdef", "bad"],                  // a space inside
    ["anthropic", "sk-ant-0123456789\nabcdef", "bad"],                 // a line break inside
    ["anthropic", "Bearer sk-ant-0123456789abcdef", "bad"],
    ["anthropic", "https://api.anthropic.com/v1", "bad"],
    ["anthropic", "sk-0123456789abcdefghij", "warn"],                  // an OpenAI-shaped key in the Claude field
    ["openai", "sk-ant-0123456789abcdefghij", "warn"],                 // a Claude key in the OpenAI field
    ["openai", "gsk_0123456789abcdefghij", "warn"],
    ["openai", "sk-proj-0123456789abcdefghij", "ok"],
    ["groq", "gsk_0123456789abcdefghij", "ok"],
    ["groq", "sk-0123456789abcdefghijkl", "warn"],
    ["opencode_go", "anything-long-enough-1234", "ok"],                // no prefix rule: formats change
    ["openai_compatible", "lm-studio-0123456789", "ok"],
    ["token", "sk-lm-short", "ok"],                                    // the LM Studio token: whitespace + address rules only
    ["token", "two words", "bad"],
    ["token", "http://x", "bad"],
  ] as const)("%s %j → %s", (kind, value, state) => {
    expect(keyFormat(kind, value).state).toBe(state);
  });

  it("a trailing newline from a paste is harmless", () => {
    expect(keyFormat("anthropic", `${GOOD}\n`).state).toBe("ok");
  });
  it("offers the key without the Bearer prefix", () => {
    expect(keyFormat("openai", "Bearer sk-0123456789abcdef").stripped).toBe("sk-0123456789abcdef");
  });
});

function Probe({ value, run, noCheck, kind = "openai" }: { value: string; run: ((s: AbortSignal) => Promise<LiveAnswer>) | null; noCheck?: string; kind?: "openai" | "opencode_go" }) {
  const { fmt, live } = useKeyCheck({ kind, value, noCheck, run });
  return <KeyStatus id="s" fmt={fmt} live={live} />;
}

describe("useKeyCheck (A65, stage B: debounced, once per value)", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  const V = "sk-0123456789abcdefghij";

  it("asks once after 800 ms, shows checking, then the answer", async () => {
    let release!: (a: LiveAnswer) => void;
    const run = vi.fn(() => new Promise<LiveAnswer>((r) => (release = r)));
    render(<Probe value={V} run={run} />);
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS - 1));
    expect(run).not.toHaveBeenCalled();
    await act(() => vi.advanceTimersByTimeAsync(2));
    expect(run).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("status")).toHaveTextContent("checking…");
    await act(async () => release({ tone: "ok", text: "Key works · 3 models" }));
    expect(screen.getByRole("status")).toHaveTextContent("Key works · 3 models");
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("a value still being edited is never asked; the stale request is aborted", async () => {
    const signals: AbortSignal[] = [];
    const run = vi.fn((s: AbortSignal) => { signals.push(s); return new Promise<LiveAnswer>(() => {}); });
    const { rerender } = render(<Probe value={V} run={run} />);
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(run).toHaveBeenCalledTimes(1);
    rerender(<Probe value={V + "x"} run={run} />);
    expect(signals[0].aborted).toBe(true);
    await act(() => vi.advanceTimersByTimeAsync(400));
    rerender(<Probe value={V + "xy"} run={run} />);
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(run).toHaveBeenCalledTimes(1);                              // the last edit has not rested yet
    await act(() => vi.advanceTimersByTimeAsync(400));
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("the same value again shows its remembered answer without a request", async () => {
    const run = vi.fn(async () => ({ tone: "ok", text: "Key works" }) as LiveAnswer);
    const { rerender } = render(<Probe value={V} run={run} />);
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    rerender(<Probe value={V + "1"} run={run} />);
    rerender(<Probe value={V} run={run} />);
    expect(screen.getByRole("status")).toHaveTextContent("Key works");
    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("makes no request for a bad format and shows the red line at once", async () => {
    const run = vi.fn(async () => ({ tone: "ok", text: "x" }) as LiveAnswer);
    render(<Probe value="two words here and more" run={run} />);
    expect(screen.getByRole("status")).toHaveTextContent("A key has no spaces or line breaks.");
    await act(() => vi.advanceTimersByTimeAsync(3000));
    expect(run).not.toHaveBeenCalled();
  });

  it("a provider with no free check says so and makes no request", async () => {
    render(<Probe kind="opencode_go" value="oc-0123456789abcdefghij" run={null} noCheck="format looks right · checked when you press Test" />);
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(screen.getByRole("status")).toHaveTextContent("format looks right · checked when you press Test");
  });

  it("a failed check says it couldn't check and is not remembered", async () => {
    const run = vi.fn().mockRejectedValueOnce(new Error("boom")).mockResolvedValueOnce({ tone: "ok", text: "Key works" });
    const { rerender } = render(<Probe value={V} run={run} />);
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(screen.getByRole("status")).toHaveTextContent("couldn't check right now");
    expect(screen.getByRole("status")).not.toHaveTextContent("boom");
    rerender(<Probe value={V + "1"} run={run} />);
    rerender(<Probe value={V} run={run} />);
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(run).toHaveBeenCalledTimes(2);
  });
});

describe("the Providers card (A65)", () => {
  beforeEach(() => {
    act(() => setStateForTests({ providers: [] }));
  });
  afterEach(() => vi.restoreAllMocks());

  it("Claude: typing a key checks it once, free; Save stays off for a bad format", async () => {
    vi.useFakeTimers();
    const check = vi.spyOn(api, "checkProviderKey").mockResolvedValue({ ok: true });
    render(<ProvidersCard />);
    fireEvent.click(screen.getAllByRole("button", { name: "Add key" })[0]);
    const input = screen.getByLabelText("Claude API key") as HTMLInputElement;
    fireEvent.change(input, { target: { value: "bad key" } });
    expect(screen.getByText(/A key has no spaces or line breaks/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(input, { target: { value: GOOD } });
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(check).toHaveBeenCalledTimes(1);
    expect(check).toHaveBeenCalledWith({ kind: "anthropic", api_key: GOOD, provider_id: null, base_url: null }, expect.any(AbortSignal));
    expect(screen.getByText("Key works")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    vi.useRealTimers();
  });

  it("OpenCode: no request, the format line says it is checked on Test", async () => {
    vi.useFakeTimers();
    const check = vi.spyOn(api, "checkProviderKey").mockResolvedValue({ ok: true });
    render(<ProvidersCard />);
    const buttons = screen.getAllByRole("button", { name: "Add key" });
    fireEvent.click(buttons[2]);                                             // OpenCode Zen
    fireEvent.change(screen.getByLabelText("OpenCode Zen API key"), { target: { value: "oc-0123456789abcdefghij" } });
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(check).not.toHaveBeenCalled();
    expect(screen.getByText("format looks right · checked when you press Test")).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("a rejected key reads Key rejected", async () => {
    vi.useFakeTimers();
    vi.spyOn(api, "checkProviderKey").mockResolvedValue({ ok: false, code: "key_rejected", message: "key rejected — check the key" });
    render(<ProvidersCard />);
    fireEvent.click(screen.getAllByRole("button", { name: "Add key" })[1]);   // OpenAI
    fireEvent.change(screen.getByLabelText("OpenAI API key"), { target: { value: "sk-proj-0123456789abcdefghij" } });
    await act(() => vi.advanceTimersByTimeAsync(KEY_DEBOUNCE_MS + 1));
    expect(screen.getByText("Key rejected")).toBeInTheDocument();
    vi.useRealTimers();
  });
});
