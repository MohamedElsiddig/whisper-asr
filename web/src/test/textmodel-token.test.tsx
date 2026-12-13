/**
 * #56n4: the optional LM Studio token on the Wording card. Write-only (never pre-filled, a fixed mask when saved),
 * LM Studio only, and a 401 turns the field and the badge red. Every request is a stubbed fetch.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { TextModelProbe, TextModelSource, TextModelState } from "../api/types";
import { TextModelCard } from "../components/TextModel";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
type Route = (init?: RequestInit) => Response | Promise<Response>;
function stub(routes: Record<string, Route>) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const hit = routes[`${(init?.method ?? "GET").toUpperCase()} ${String(input)}`];
    return hit ? hit(init) : json({});
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const body = (init?: RequestInit) => JSON.parse(String(init?.body));
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && (i?.method ?? "GET").toUpperCase() === method);

const NOW = new Date().toISOString();
const QWEN = { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B Instruct", context_tokens: 32768, loaded: true };
const state = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio",
  base_url: "http://host.docker.internal:1234/v1",
  model: QWEN.id,
  provider_id: null,
  cloud_allowed: false,
  cleanup_auto: false,
  ready: true,
  reason: null,
  sources: [
    { id: "lmstudio", label: "LM Studio", available: true, reason: null },
    { id: "ollama", label: "Ollama", available: true, reason: null },
    { id: "builtin", label: "Built-in", available: false, reason: "Not available here." },
    { id: "cloud", label: "Cloud", available: false, reason: "No cloud provider." },
  ],
  ...o,
});
const probe = (src: TextModelSource, o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source: src,
  available: true,
  running: true,
  models: src === "lmstudio" ? [QWEN] : [],
  detail: null,
  cached: false,
  fetched_at: NOW,
  source_kind: "local",
  ...o,
});
const REFUSED = "LM Studio refused the token — check it in LM Studio → Developer → Server Settings.";
const HINT = "Optional · only needed if LM Studio requires authentication.";
const TOKEN = "sk-lm-fake-token";
const field = () => screen.getByLabelText("LM Studio token") as HTMLInputElement;

beforeEach(() => act(() => setStateForTests({ settings: null, providers: [], health: null })));
afterEach(() => vi.unstubAllGlobals());

describe("#56n4: LM Studio token", () => {
  it("not set: an empty masked field, Save disabled until typed, no Clear, the hint", async () => {
    stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    expect(field()).toHaveAttribute("type", "password");
    expect(field()).toHaveValue("");
    expect(field()).toHaveAttribute("placeholder", "Not set");
    expect(field()).toHaveAccessibleDescription(HINT);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Clear" })).toBeNull();
    fireEvent.change(field(), { target: { value: "x" } });
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    // it sits between Base URL and Model
    const dts = [...document.querySelector(".kv.tm")!.querySelectorAll("dt")].map((d) => d.textContent);
    expect(dts).toEqual(["Base URL", "LM Studio token", "Model"]);
  });

  it("Save sends the token once, never shows it back, and re-asks LM Studio", async () => {
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "PUT /api/textmodel": () => json({ ...state(), lmstudio_token_set: true }),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
      "GET /api/textmodel/models?source=lmstudio&refresh=1": () => json(probe("lmstudio")),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    fireEvent.change(field(), { target: { value: TOKEN } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ lmstudio_token: TOKEN });
    await waitFor(() => expect(field()).toHaveValue(""));
    expect(field()).toHaveAttribute("placeholder", "••••••••••••");
    expect(screen.getByRole("button", { name: "Clear" })).toBeInTheDocument();
    await waitFor(() => expect(calls(f, "GET", "/api/textmodel/models?source=lmstudio&refresh=1")).toHaveLength(1));
    expect(document.body.textContent).not.toContain(TOKEN);
  });

  it("Clear sends an empty token", async () => {
    const f = stub({
      "GET /api/textmodel": () => json({ ...state(), lmstudio_token_set: true }),
      "PUT /api/textmodel": () => json({ ...state(), lmstudio_token_set: false }),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Clear" }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ lmstudio_token: "" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Clear" })).toBeNull());
    expect(field()).toHaveAttribute("placeholder", "Not set");
  });

  it("401 with a saved token: the field is red with the sentence, and the badge says so in red", async () => {
    stub({
      "GET /api/textmodel": () => json({ ...state(), lmstudio_token_set: true }),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio", { models: [], auth: "refused", detail: REFUSED })),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent(REFUSED);
    expect(field()).toHaveAttribute("aria-invalid", "true");
    expect(field().closest(".field")).toHaveClass("bad");
    const pill = screen.getByText("Token refused");
    expect(pill).toHaveClass("pill", "bad");
    // the "check the Base URL" note would be wrong here: the address is fine, the token is not
    expect(screen.queryByText(/No models found at/)).toBeNull();
  });

  it("401 with no token saved: asks for one, badge red", async () => {
    stub({
      "GET /api/textmodel": () => json(state()),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio", { models: [], auth: "required" })),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("LM Studio requires a token — paste it here.");
    expect(screen.getByText("Needs a token")).toHaveClass("bad");
  });

  it("Ollama shows no token row", async () => {
    stub({
      "GET /api/textmodel": () => json(state({ source: "ollama", base_url: "http://host.docker.internal:11434/v1", model: "" })),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama")),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    expect(screen.queryByLabelText("LM Studio token")).toBeNull();
  });
});

describe("#56n4 review fixes", () => {
  it("W3: a token saved for another host is not sent here, and the card says so", async () => {
    stub({
      "GET /api/textmodel": () => json({ ...state({ base_url: "http://192.168.1.50:1234/v1" }), lmstudio_token_set: true, lmstudio_token_host: "host.docker.internal:1234", lmstudio_token_applies: false }),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    expect(field()).toHaveAccessibleDescription(
      "A token is saved for host.docker.internal:1234 — it isn't sent to this Base URL. Save it again to use it here. " + HINT,
    );
  });

  it("S2: a saved token is announced, the field is a new-password field, and a refused save is an inline error", async () => {
    stub({
      "GET /api/textmodel": () => json({ ...state(), lmstudio_token_set: true, lmstudio_token_host: "host.docker.internal:1234", lmstudio_token_applies: true }),
      "PUT /api/textmodel": () => json({ error: "The LM Studio token must be one word of letters, digits and symbols (no spaces), at most 512 characters." }, 422),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    expect(field()).toHaveAttribute("autocomplete", "new-password");
    expect(field()).toHaveAccessibleDescription(`A token is saved. ${HINT}`);
    // A65: a token with a space is stopped on the page (Save off, the red line says why) before the server is asked
    fireEvent.change(field(), { target: { value: "two words" } });
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(screen.getByText("A key has no spaces or line breaks.")).toBeInTheDocument();
    fireEvent.change(field(), { target: { value: "serverrefuses" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    const err = await screen.findByRole("alert");
    expect(err).toHaveTextContent("Couldn't save the text model. The LM Studio token must be one word");
    expect(field()).toHaveAttribute("aria-invalid", "true");
    expect(field()).toHaveValue("serverrefuses");
    // typing again clears the error
    fireEvent.change(field(), { target: { value: "oneword" } });
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("A65: the token is checked as you type", () => {
  it("one free local check 800 ms after typing, the answer on the line, Save untouched", async () => {
    const f = stub({
      "GET /api/textmodel": () => json(state()),
      "POST /api/textmodel/lmstudio-token/check": () => json({ ok: true, code: "accepted", message: "LM Studio accepted this token." }),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    fireEvent.change(field(), { target: { value: TOKEN } });
    expect(calls(f, "POST", "/api/textmodel/lmstudio-token/check")).toHaveLength(0);
    expect(await screen.findByText("LM Studio accepted this token", {}, { timeout: 3000 })).toBeInTheDocument();
    const posts = calls(f, "POST", "/api/textmodel/lmstudio-token/check");
    expect(posts).toHaveLength(1);
    expect(body(posts[0][1])).toEqual({ token: TOKEN });
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("a refused token reads red", async () => {
    stub({
      "GET /api/textmodel": () => json(state()),
      "POST /api/textmodel/lmstudio-token/check": () => json({ ok: false, code: "refused", message: "LM Studio refused this token." }),
      "GET /api/textmodel/models?source=lmstudio": () => json(probe("lmstudio")),
      "GET /api/textmodel/models?source=ollama": () => json(probe("ollama", { running: false })),
    });
    render(<TextModelCard />);
    await screen.findByText("Running");
    fireEvent.change(field(), { target: { value: TOKEN } });
    expect(await screen.findByText("LM Studio refused this token", {}, { timeout: 3000 })).toBeInTheDocument();
  });
});
