import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { Provider } from "../api/types";
import { SystemPage } from "../pages/System";

afterEach(() => vi.unstubAllGlobals());
const prov = (o: Partial<Provider>): Provider => ({ id: "x", kind: "opencode_go", label: "OpenCode Go", base_url: "https://opencode.ai/zen/go/v1", model: "glm-5.1", has_key: true, key_hint: "••••stub", is_default: true, enabled: true, last_test: null, ...o });

describe("owner fix 2026-10-22: no provider model calls on page load", () => {
  it("rendering the System page makes no /api/providers/{id}/models request", async () => {
    // Keys here are stubs; nothing ever reaches OpenCode from tests.
    const fetchSpy = vi.fn(async () => new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchSpy);
    act(() =>
      setStateForTests({
        providers: [prov({ id: "prv_go" }), prov({ id: "prv_zen", kind: "opencode_zen", label: "OpenCode Zen", model: "kimi-k2.6", is_default: false }), prov({ id: "prv_claude", kind: "anthropic", label: "Claude", model: "claude-opus-5-5", base_url: null, is_default: false })],
        workers: [],
        routing: { fallback: "next_ready" },
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", filler_filter: true },
      }),
    );
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    // #71 d: the providers are the Documents section of that tab
    fireEvent.click(screen.getByRole("button", { name: /^Documents/ }));
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    const urls = fetchSpy.mock.calls.map((c) => String((c as unknown[])[0]));
    expect(urls.filter((u) => /\/api\/providers\/[^/]+\/models/.test(u))).toEqual([]);
    // closed pickers still show the saved model ids
    expect(screen.getByRole("button", { name: /OpenCode Go model/ })).toHaveTextContent("glm-5.1");
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    // #71-8: the behaviour rows are the Transcription defaults section; #71-7: filler is a switch
    fireEvent.click(screen.getByRole("button", { name: /^Transcription defaults/ }));
    expect(screen.getByRole("switch", { name: "Filter Whisper filler lines" })).toHaveAttribute("aria-checked", "true");
  });
});
