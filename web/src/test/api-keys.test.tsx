/**
 * API keys per client (System → Storage & access → API keys), lib/apiKeys, the LM Studio proxy card's link and the
 * API page line. Every request is a fake `fetch`: no backend, no real key. [sample] keys and names only.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, AuthRequiredError, CLIENT_ID } from "../api/client";
import { CHANGE_DEBOUNCE_MS } from "../api/changes";
import { setStateForTests } from "../api/store";
import type { ApiKey, ApiKeysState, ProxyState } from "../api/types";
import { ApiKeysCard, NO_PASSWORD_LINE, requireHint } from "../components/ApiKeys";
import { SectionLayout, TileReportProvider } from "../components/SystemLayout";
import { LmProxyCard } from "../components/LmProxy";
import { ApiDocsPage } from "../pages/ApiDocs";
import * as clip from "../lib/clipboard";
import { keyErrorText, legacyChip, usageLine } from "../lib/apiKeys";
import { emitChange } from "./changeFeed";

const NEW_KEY = "wak_zz99yy88_QWERTYuiopASDFGhjklZXCVBnm1234567890abcd"; // [sample]
const ROT_KEY = "wak_ab12cd34_rotatedROTATEDrotatedROTATEDrotated123456"; // [sample]
const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString();

const key = (o: Partial<ApiKey> = {}): ApiKey => ({
  id: "k1",
  name: "Hermes",
  prefix: "wak_ab12cd34",
  scopes: ["v1"],
  created_at: ago(60 * 24),
  last_used_at: ago(3),
  revoked_at: null,
  legacy: false,
  uses_24h: 41,
  uses_7d: 212,
  ...o,
});
const envKey = key({ id: "kenv", name: "Legacy API_KEY (.env)", prefix: "legacy-env", legacy: true, last_used_at: null, uses_24h: 0, uses_7d: 0, created_at: ago(60 * 48) });
const proxyKey = key({ id: "kprx", name: "LM Studio proxy (original key)", prefix: "legacy-lmproxy", scopes: ["lm_proxy"], legacy: true, created_at: ago(60 * 72) });
const mcpKey = key({ id: "k2", name: "Claude Code", prefix: "wak_mc00mc00", scopes: ["mcp", "lm_proxy"], last_used_at: null, uses_24h: 0, uses_7d: 0, created_at: ago(60) });
const revoked = key({ id: "k3", name: "Old laptop", prefix: "wak_old00old", revoked_at: "2026-11-02T10:05:00Z", created_at: ago(60 * 24 * 30) });

const listing = (o: Partial<ApiKeysState> = {}): ApiKeysState => ({
  keys: [key(), mcpKey, envKey, proxyKey, revoked],
  require: { v1: { on: false, source: "default" }, mcp: { on: false, source: "default" } },
  scopes: ["v1", "mcp", "lm_proxy"],
  limits: { max_keys: 50, max_name: 64 },
  ...o,
});

type Handler = (body: any, url: string) => Response | Promise<Response>;
const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { "Content-Type": "application/json" } });
const apiErr = (status: number, code: string, msg = code) => json({ error: msg, detail: msg, code }, status);
let calls: { method: string; url: string; body: any }[] = [];
function mockApi(routes: Record<string, Handler>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ method, url, body });
      const h = routes[`${method} ${url}`];
      if (!h) return json({ error: "not found", detail: "not found" }, 404);
      return h(body, url);
    }),
  );
}
const writes = () => calls.filter((c) => c.method !== "GET");
const gets = () => calls.filter((c) => c.method === "GET" && c.url === "/api/keys").length;
const row = (name: string) => screen.getByRole("listitem", { name: new RegExp(`^${name.replace(/[()]/g, "\\$&")}`) });
const card = () => screen.getByRole("region", { name: "API keys" });

beforeEach(() => {
  act(() => setStateForTests({ settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", access_password_set: false } }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

describe("lib/apiKeys", () => {
  it("usage line, legacy chips and the require hint", () => {
    const now = Date.parse("2026-11-09T12:00:00Z");
    expect(usageLine({ last_used_at: "2026-11-09T11:57:00Z", uses_24h: 41, uses_7d: 212 }, now)).toBe("Last used 3 min ago · 41 today / 212 this week");
    expect(usageLine({ last_used_at: null, uses_24h: 0, uses_7d: 0 }, now)).toBe("Never used");
    expect(legacyChip(envKey)).toBe("From .env");
    expect(legacyChip(proxyKey)).toBe("Original proxy key");
    expect(legacyChip(key())).toBeNull();
    const off = { on: false, source: "default" } as const;
    expect(requireHint({ on: true, source: "setting" }, off, false)).toBe("The access password always still works, and this computer (loopback) is trusted.");
    expect(requireHint(off, { on: true, source: "setting" }, true)).toBe("The access password always still works, and this computer (loopback) is trusted.");
    // Contract: env-only requirement and no password → loopback needs the key too.
    expect(requireHint({ on: true, source: "env" }, off, false)).toMatch(/this computer needs one too/);
    expect(requireHint({ on: true, source: "env" }, off, true)).toMatch(/loopback\) is trusted/);
    expect(requireHint(off, off, false)).toMatch(/without a key/);
  });

  it("error codes in plain words (never the raw code or the input)", () => {
    const e = (status: number, code: string) => new ApiError(status, code, code, { error: code, detail: code, code });
    expect(keyErrorText(e(409, "too_many_keys"))).toBe("You have the most keys allowed (50, revoked ones included). Delete revoked keys to make room.");
    expect(keyErrorText(e(409, "legacy_key"))).toMatch(/^This key came from before API keys, so it can't be rotated, re-scoped or deleted/);
    expect(keyErrorText(e(409, "revoked"))).toBe("A revoked key can't be rotated. Create a new key instead.");
    expect(keyErrorText(e(409, "not_revoked"))).toBe("Revoke the key before deleting it.");
    expect(keyErrorText(e(404, "not_found"))).toBe("This key no longer exists — it was deleted elsewhere.");
    expect(keyErrorText(e(422, "bad_name"))).toBe("Give the key a name of up to 64 characters.");
    expect(keyErrorText(e(422, "bad_scopes"))).toBe("Pick at least one place the key opens.");
    expect(keyErrorText(new ApiError(403, "cross-origin request refused", "cross-origin request refused", { detail: "cross-origin request refused" }))).toMatch(/refused a change from another site/);
    expect(keyErrorText(new ApiError(404, "Not Found", "Not Found", { detail: "Not Found" }))).toBe("API keys need a newer app. Update the app (make up) to use them.");
    expect(keyErrorText(new ApiError(500, "boom"))).toBe("The app hit an error. Try again in a moment.");
    expect(keyErrorText(new AuthRequiredError("401"))).toMatch(/Sign in again/);
    expect(keyErrorText(new TypeError("Failed to fetch"))).toMatch(/Couldn't reach the app/);
  });
});

describe("API keys card", () => {
  it("renders the list: name, prefix, scope chips, usage, revoked and legacy rows", async () => {
    mockApi({ "GET /api/keys": () => json(listing()) });
    render(<ApiKeysCard />);
    expect(screen.getByText("Loading API keys…")).toBeInTheDocument();
    const r = await screen.findByRole("listitem", { name: "Hermes" });
    expect(within(r).getByText("wak_ab12cd34…")).toBeInTheDocument();
    expect(within(r).getByText("Transcription API")).toBeInTheDocument();
    expect(within(r).getByText("Last used 3 min ago · 41 today / 212 this week")).toBeInTheDocument();
    expect(within(r).getByRole("button", { name: "Rotate Hermes" })).toBeInTheDocument();
    expect(within(r).getByRole("button", { name: "Revoke Hermes" })).toBeInTheDocument();

    // Scope chips: MCP and LM Studio proxy
    const m = row("Claude Code");
    expect(within(m).getByText("MCP")).toBeInTheDocument();
    expect(within(m).getByText("LM Studio proxy")).toBeInTheDocument();
    expect(within(m).getByText("Never used")).toBeInTheDocument();

    // Revoked: greyed with its date, Delete only
    const o = row("Old laptop");
    expect(o).toHaveClass("revoked");
    expect(within(o).getByText(/^Revoked 2 Nov/)).toBeInTheDocument();
    expect(within(o).getByRole("button", { name: "Delete Old laptop" })).toBeInTheDocument();
    expect(within(o).queryByRole("button", { name: /Rotate|Revoke/ })).toBeNull();

    // Legacy chips; the legacy prefix is never shown as a key
    expect(within(row("Legacy API_KEY (.env)")).getByText("From .env")).toBeInTheDocument();
    expect(within(row("LM Studio proxy (original key)")).getByText("Original proxy key")).toBeInTheDocument();
    expect(screen.queryByText(/legacy-env/)).toBeNull();
    // Active first, revoked last; actions top right (header)
    const names = screen.getAllByRole("listitem").map((li) => li.getAttribute("aria-label"));
    expect(names[names.length - 1]).toBe("Old laptop (revoked)");
    expect(card().querySelector(".ch .end")!).toContainElement(screen.getByRole("button", { name: "Create key" }));
    expect(screen.getByText("4 active")).toBeInTheDocument();
  });

  it("no console password: the plain line that keys only protect the API with one (owner, 9 Nov); gone once set", async () => {
    mockApi({ "GET /api/keys": () => json(listing({ require: { v1: { on: true, source: "setting" }, mcp: { on: false, source: "default" } } })) });
    const { unmount } = render(<ApiKeysCard />);
    const line = await screen.findByText(NO_PASSWORD_LINE);
    expect(line).toBeVisible();
    expect(line).toHaveTextContent("Keys only protect the API when a console password is set — without one, anyone on your network can open this page and manage keys.");
    // the switches' own hint stays beside it
    expect(screen.getByText("The access password always still works, and this computer (loopback) is trusted.")).toBeInTheDocument();
    unmount();
    act(() => setStateForTests({ settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", access_password_set: true } }));
    render(<ApiKeysCard />);
    expect(await screen.findByText("The access password always still works, and this computer (loopback) is trusted.")).toBeInTheDocument();
    expect(screen.queryByText(NO_PASSWORD_LINE)).toBeNull();
  });

  it("empty list: the one empty pattern says what keys are for, with Create key (#71-11, copy unchanged)", async () => {
    mockApi({ "GET /api/keys": () => json(listing({ keys: [] })) });
    render(<ApiKeysCard />);
    const empty = (await screen.findByRole("heading", { name: "No keys yet" })).closest(".sempty") as HTMLElement;
    expect(empty).not.toBeNull();
    expect(within(empty).getByText("Create one for each app that calls this machine (Home Assistant, a script, an MCP client).")).toBeInTheDocument();
    fireEvent.click(within(empty).getByRole("button", { name: "Create key" }));
    expect(screen.getByRole("form", { name: "New key" })).toBeInTheDocument();
    // the form replaces the empty state
    expect(screen.queryByRole("heading", { name: "No keys yet" })).toBeNull();
  });

  it("loading is a fixed-height skeleton; a failed load is the red strip with Try again", async () => {
    let fail = true;
    mockApi({ "GET /api/keys": () => (fail ? json({ detail: "boom" }, 500) : json(listing())) });
    render(<ApiKeysCard />);
    expect(screen.getByText("Loading API keys…").closest(".sysskel")).toHaveAttribute("aria-busy", "true");
    const strip = await screen.findByRole("alert");
    expect(strip).toHaveClass("serr");
    expect(strip).toHaveTextContent("The app hit an error. Try again in a moment.");
    fail = false;
    fireEvent.click(within(strip).getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("listitem", { name: "Hermes" })).toBeInTheDocument();
  });

  it("the two Require switches sit in one row", async () => {
    mockApi({ "GET /api/keys": () => json(listing()) });
    render(<ApiKeysCard />);
    await screen.findByRole("listitem", { name: "Hermes" });
    const row = document.querySelector("#api-keys .ak-req")!;
    expect(within(row as HTMLElement).getAllByRole("switch")).toHaveLength(2);
  });

  it("tile: N active / No keys, /v1 key required or not; Couldn't load on error", async () => {
    const T = ({ children }: { children: React.ReactNode }) => (
      <TileReportProvider>
        <SectionLayout tab="storage" value="api-keys" onSelect={() => {}} sections={[{ id: "api-keys", content: children }]} />
      </TileReportProvider>
    );
    const tile = () => document.querySelector(".sysd-t") as HTMLElement;
    let body: () => Response = () => json(listing({ require: { v1: { on: true, source: "setting" }, mcp: { on: false, source: "default" } } }));
    mockApi({ "GET /api/keys": () => body() });
    const { unmount } = render(<T><ApiKeysCard /></T>);
    await waitFor(() => expect(tile()).toHaveTextContent("4 active"));
    expect(tile()).toHaveTextContent("/v1 key required");
    unmount();
    body = () => json(listing({ keys: [] }));
    const r2 = render(<T><ApiKeysCard /></T>);
    await waitFor(() => expect(within(tile()).getByText("No keys")).toHaveClass("schip", "off"));
    expect(tile()).toHaveTextContent("/v1 key not required");
    r2.unmount();
    body = () => json({ detail: "boom" }, 500);
    render(<T><ApiKeysCard /></T>);
    await waitFor(() => expect(within(tile()).getByText("Couldn't load")).toHaveClass("schip", "bad"));
  });

  it("a body that isn't the keys list (an older app) says so instead of crashing", async () => {
    mockApi({ "GET /api/keys": () => json({ status: "ok" }) });
    render(<ApiKeysCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("API keys need a newer app. Update the app (make up) to use them.");
  });

  it("load error shows plain words and Try again", async () => {
    let fail = true;
    mockApi({ "GET /api/keys": () => (fail ? json({ detail: "Not Found" }, 404) : json(listing())) });
    render(<ApiKeysCard />);
    expect(await screen.findByRole("alert")).toHaveTextContent("API keys need a newer app. Update the app (make up) to use them.");
    fail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("listitem", { name: "Hermes" })).toBeInTheDocument();
  });

  it("create: inline form (v1 by default), validation, the key shown once, Copy announces Copied", async () => {
    const copy = vi.spyOn(clip, "copyText").mockResolvedValue(true);
    mockApi({
      "GET /api/keys": () => json(listing()),
      "POST /api/keys": (b) => json({ key: NEW_KEY, item: key({ id: "k9", name: b.name, prefix: "wak_zz99yy88", scopes: b.scopes, last_used_at: null, uses_24h: 0, uses_7d: 0, created_at: new Date().toISOString() }) }, 201),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Create key" }));
    const form = screen.getByRole("form", { name: "New key" });
    expect(within(form).getByRole("checkbox", { name: /^Transcription API/ })).toBeChecked();
    expect(within(form).getByRole("checkbox", { name: /^MCP/ })).not.toBeChecked();
    expect(within(form).getByRole("checkbox", { name: /^LM Studio proxy/ })).not.toBeChecked();
    // Actions at the top of the form, not flush to the bottom
    expect(form.querySelector(".ak-formh")!).toContainElement(within(form).getByRole("button", { name: "Create" }));

    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Give the key a name, such as the app that will use it.");
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "  Home Assistant  " } });
    fireEvent.click(within(form).getByRole("checkbox", { name: /^Transcription API/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Pick at least one place the key opens.");
    expect(writes()).toEqual([]);

    fireEvent.click(within(form).getByRole("checkbox", { name: /^LM Studio proxy/ }));
    fireEvent.click(within(form).getByRole("checkbox", { name: /^Transcription API/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    const box = await screen.findByRole("group", { name: "Key for “Home Assistant”" });
    expect(writes()).toEqual([{ method: "POST", url: "/api/keys", body: { name: "Home Assistant", scopes: ["v1", "lm_proxy"] } }]);
    expect(screen.queryByRole("form", { name: "New key" })).toBeNull();
    expect(within(box).getByText(NEW_KEY)).toBeInTheDocument();
    expect(within(box).getByText(NEW_KEY).tagName).toBe("CODE");
    expect(within(box).getByText("Shown once. Store it in the client now.")).toBeInTheDocument();
    await waitFor(() => expect(box).toHaveFocus());
    // The new row is listed (prefix only)
    expect(within(row("Home Assistant")).getByText("wak_zz99yy88…")).toBeInTheDocument();

    fireEvent.click(within(box).getByRole("button", { name: "Copy" }));
    await waitFor(() => expect(copy).toHaveBeenCalledWith(NEW_KEY));
    expect(await within(box).findByRole("button", { name: /Copied/ })).toBeInTheDocument();
    expect(within(box).getByText("Copied to clipboard")).toBeInTheDocument();

    // Never persisted; Done hides it for good
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("wak_zz99");
    fireEvent.click(within(box).getByRole("button", { name: "Done" }));
    expect(screen.queryByText(NEW_KEY)).toBeNull();
  });

  it("create refused: too many keys / bad name in plain words; the draft stays", async () => {
    let n = 0;
    mockApi({
      "GET /api/keys": () => json(listing()),
      "POST /api/keys": () => (++n === 1 ? apiErr(409, "too_many_keys", "at most 50 keys; delete revoked ones to make room") : apiErr(422, "bad_name")),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Create key" }));
    const form = screen.getByRole("form", { name: "New key" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Script" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("You have the most keys allowed (50, revoked ones included). Delete revoked keys to make room.");
    expect(within(form).getByLabelText("Name")).toHaveValue("Script");
    fireEvent.click(within(form).getByRole("button", { name: "Create" }));
    expect(await within(form).findByText("Give the key a name of up to 64 characters.")).toBeInTheDocument();
  });

  it("at the limit, Create key is off with the reason", async () => {
    const many = Array.from({ length: 50 }, (_, i) => key({ id: `k${i}`, name: `App ${i}` }));
    mockApi({ "GET /api/keys": () => json(listing({ keys: many })) });
    render(<ApiKeysCard />);
    expect(await screen.findByText("You have 50 keys, the most allowed. Delete revoked keys to make room.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Create key" })).toBeDisabled();
  });

  it("rotate asks first, then shows the new key once", async () => {
    mockApi({
      "GET /api/keys": () => json(listing()),
      "POST /api/keys/k1/rotate": () => json({ key: ROT_KEY, item: key({ last_used_at: null, uses_24h: 0, uses_7d: 0 }) }),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Rotate Hermes" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Rotate 'Hermes'? The old key stops working at once");
    fireEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Rotate Hermes" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Rotate" }));
    const box = await screen.findByRole("group", { name: "New key for “Hermes”" });
    expect(within(box).getByText(ROT_KEY)).toBeInTheDocument();
    expect(within(box).getByText(/The old key has stopped working/)).toBeInTheDocument();
    expect(writes()).toEqual([{ method: "POST", url: "/api/keys/k1/rotate", body: undefined }]);
    expect(within(row("Hermes")).getByText("Never used")).toBeInTheDocument();
  });

  it("revoke confirm: exact words; Cancel writes nothing; Revoke greys the row and offers Delete", async () => {
    mockApi({
      "GET /api/keys": () => json(listing()),
      "DELETE /api/keys/k1": () => json(key({ revoked_at: "2026-11-09T09:30:00Z" })),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Revoke Hermes" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Revoke 'Hermes'? Apps using it get 401 at once.");
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus();
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(writes()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Revoke Hermes" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(row("Hermes")).toHaveClass("revoked"));
    expect(writes()).toEqual([{ method: "DELETE", url: "/api/keys/k1", body: undefined }]);
    expect(within(row("Hermes")).getByText(/^Revoked 9 Nov/)).toBeInTheDocument();
    expect(within(row("Hermes")).getByRole("button", { name: "Delete Hermes" })).toBeInTheDocument();
  });

  it("purge: Delete asks, then removes the revoked row (?purge=1)", async () => {
    mockApi({
      "GET /api/keys": () => json(listing()),
      "DELETE /api/keys/k3?purge=1": () => json({ id: "k3", deleted: true }),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Old laptop" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Delete 'Old laptop' for good?");
    fireEvent.click(within(dlg).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(screen.queryByRole("listitem", { name: /Old laptop/ })).toBeNull());
    expect(writes()).toEqual([{ method: "DELETE", url: "/api/keys/k3?purge=1", body: undefined }]);
  });

  it("a refused write says why on its row", async () => {
    mockApi({
      "GET /api/keys": () => json(listing()),
      "DELETE /api/keys/k3?purge=1": () => apiErr(409, "not_revoked", "revoke the key before deleting it"),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete Old laptop" }));
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete" }));
    expect(await within(row("Old laptop")).findByRole("alert")).toHaveTextContent("Revoke the key before deleting it.");
  });

  it("legacy rows: no Rotate, no Delete once revoked, scopes locked in Edit (name still editable)", async () => {
    const revokedEnv = { ...envKey, revoked_at: "2026-11-05T08:00:00Z" };
    mockApi({
      "GET /api/keys": () => json(listing({ keys: [key(), revokedEnv, proxyKey] })),
      "PATCH /api/keys/kprx": (b) => json({ ...proxyKey, name: b.name }),
    });
    render(<ApiKeysCard />);
    const p = await screen.findByRole("listitem", { name: "LM Studio proxy (original key)" });
    expect(within(p).queryByRole("button", { name: /^Rotate/ })).toBeNull();
    expect(within(p).getByRole("button", { name: /^Revoke/ })).toBeInTheDocument();
    expect(within(p).getByText(/it can't be rotated. Create a new key, then revoke this one/)).toBeInTheDocument();
    const e = row("Legacy API_KEY (.env)");
    expect(within(e).queryByRole("button", { name: /^Delete/ })).toBeNull();
    expect(within(e).getByText("Stays listed: an original key can't be deleted.")).toBeInTheDocument();

    fireEvent.click(within(p).getByRole("button", { name: /^Edit/ }));
    const form = within(p).getByRole("form", { name: "Edit key" });
    for (const cb of within(form).getAllByRole("checkbox")) expect(cb).toBeDisabled();
    expect(within(form).getByRole("checkbox", { name: /^LM Studio proxy/ })).toBeChecked();
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Home Assistant (old)" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/keys/kprx", body: { name: "Home Assistant (old)" } }]));
    expect(await screen.findByRole("listitem", { name: "Home Assistant (old)" })).toBeInTheDocument();
  });

  it("edit re-scopes a normal key", async () => {
    mockApi({
      "GET /api/keys": () => json(listing()),
      "PATCH /api/keys/k1": (b) => json(key({ scopes: b.scopes })),
    });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Hermes" }));
    const form = within(row("Hermes")).getByRole("form", { name: "Edit key" });
    expect(within(form).getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.click(within(form).getByRole("checkbox", { name: /^MCP/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(writes()).toEqual([{ method: "PATCH", url: "/api/keys/k1", body: { scopes: ["v1", "mcp"] } }]));
    await waitFor(() => expect(within(row("Hermes")).getByText("MCP")).toBeInTheDocument());
  });

  it("switches: PUT /api/keys/require; the env source hint; the password/loopback hint; a missing key warns", async () => {
    let state = listing({ require: { v1: { on: true, source: "env" }, mcp: { on: false, source: "default" } } });
    mockApi({
      "GET /api/keys": () => json(state),
      "PUT /api/keys/require": (b) => {
        state = listing({
          require: {
            v1: "v1" in b ? { on: b.v1, source: "setting" } : state.require.v1,
            mcp: "mcp" in b ? { on: b.mcp, source: "setting" } : state.require.mcp,
          },
        });
        return json(state);
      },
    });
    render(<ApiKeysCard />);
    const v1 = await screen.findByRole("switch", { name: "Require a key on the transcription API (/v1)" });
    const mcp = screen.getByRole("switch", { name: "Require a key for MCP" });
    expect(v1).toHaveAttribute("aria-checked", "true");
    expect(mcp).toHaveAttribute("aria-checked", "false");
    expect(v1).toHaveAccessibleDescription("On because API_KEY is set in .env; turning it off here overrides it.");
    // env only + no password: loopback is not trusted yet (contract)
    expect(screen.getByText(/While only API_KEY in \.env asks for a key, this computer needs one too/)).toBeInTheDocument();

    fireEvent.click(v1);
    await waitFor(() => expect(v1).toHaveAttribute("aria-checked", "false"));
    expect(writes()).toEqual([{ method: "PUT", url: "/api/keys/require", body: { v1: false } }]);
    expect(screen.queryByText(/On because API_KEY is set in .env/)).toBeNull();
    expect(screen.getByText("Both off: apps that can reach this machine use /v1 and MCP without a key.")).toBeInTheDocument();

    fireEvent.click(mcp);
    await waitFor(() => expect(mcp).toHaveAttribute("aria-checked", "true"));
    expect(writes()[1]).toEqual({ method: "PUT", url: "/api/keys/require", body: { mcp: true } });
    expect(screen.getByText("The access password always still works, and this computer (loopback) is trusted.")).toBeInTheDocument();
    // "Claude Code" holds an MCP key, so no warning
    expect(screen.queryByText(/No active key opens MCP yet/)).toBeNull();
  });

  it("a switch on with no active key for it warns", async () => {
    mockApi({ "GET /api/keys": () => json(listing({ keys: [key()], require: { v1: { on: false, source: "default" }, mcp: { on: true, source: "setting" } } })) });
    render(<ApiKeysCard />);
    const mcp = await screen.findByRole("switch", { name: "Require a key for MCP" });
    expect(mcp).toHaveAccessibleDescription("No active key opens MCP yet: create one, or apps need the access password.");
  });

  it("a refused switch says why", async () => {
    mockApi({ "GET /api/keys": () => json(listing()), "PUT /api/keys/require": () => json({ detail: "cross-origin request refused" }, 403) });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("switch", { name: "Require a key for MCP" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/refused a change from another site/);
    expect(screen.getByRole("switch", { name: "Require a key for MCP" })).toHaveAttribute("aria-checked", "false");
  });

  it("#69: refetches on the api_keys topic, but not on its own writes", async () => {
    let state = listing();
    mockApi({ "GET /api/keys": () => json(state) });
    render(<ApiKeysCard />);
    await screen.findByRole("listitem", { name: "Hermes" });
    expect(gets()).toBe(1);
    state = listing({ keys: [key({ uses_24h: 42, uses_7d: 213, last_used_at: ago(0) }), mcpKey] });
    emitChange("api_keys");
    await waitFor(() => expect(gets()).toBe(2), { timeout: CHANGE_DEBOUNCE_MS + 1000 });
    expect(await screen.findByText("Last used just now · 42 today / 213 this week")).toBeInTheDocument();
    expect(screen.queryByRole("listitem", { name: /Old laptop/ })).toBeNull();
    // Our own write's echo is skipped (the card already applied the answer)
    emitChange("api_keys", CLIENT_ID);
    await new Promise((r) => setTimeout(r, CHANGE_DEBOUNCE_MS + 100));
    expect(gets()).toBe(2);
  });

  it("#69a: an open Edit keeps your draft when the key changes elsewhere, and says so", async () => {
    let state = listing();
    mockApi({ "GET /api/keys": () => json(state) });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit Hermes" }));
    const form = within(row("Hermes")).getByRole("form", { name: "Edit key" });
    fireEvent.change(within(form).getByLabelText("Name"), { target: { value: "Hermes agent" } });
    state = listing({ keys: [key({ name: "Hermes (laptop)" }), mcpKey, envKey, proxyKey, revoked] });
    emitChange("api_keys");
    expect(await within(form).findByText(/Changed elsewhere/, {}, { timeout: CHANGE_DEBOUNCE_MS + 1000 })).toBeInTheDocument();
    expect(within(form).getByLabelText("Name")).toHaveValue("Hermes agent");
    expect(form).toHaveTextContent("Name has a new value. Save keeps your Name; Reload shows theirs.");
    fireEvent.click(within(form).getByRole("button", { name: /^Reload this key/ }));
    expect(within(form).getByLabelText("Name")).toHaveValue("Hermes (laptop)");
  });

  it("the create draft survives a refresh from elsewhere", async () => {
    mockApi({ "GET /api/keys": () => json(listing()) });
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Create key" }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Draft name" } });
    emitChange("api_keys");
    await waitFor(() => expect(gets()).toBe(2), { timeout: CHANGE_DEBOUNCE_MS + 1000 });
    expect(screen.getByLabelText("Name")).toHaveValue("Draft name");
  });
});

describe("#95 iPhone share", () => {
  const UPL = "wak_up00up00_UPLOADsampleUPLOADsampleUPLOADsample12345"; // [sample]
  const phoneKey = key({ id: "k7", name: "iPhone share", prefix: "wak_up00up00", scopes: ["upload"] });
  const ADDR = "http://192.168.1.50:9000"; // [sample]
  const at = (origin: string) => {
    const u = new URL(origin);
    vi.stubGlobal("location", { origin, hostname: u.hostname, protocol: u.protocol });
  };

  it("Copy setup code makes the next free upload-only key and copies <address>|<key>; Copy again; Done drops it", async () => {
    const copy = vi.spyOn(clip, "copyText").mockResolvedValue(true);
    mockApi({
      "GET /api/keys": () => json(listing({ keys: [key(), phoneKey] })),
      "POST /api/keys": (b) => json({ key: UPL, item: key({ id: "k8", name: b.name, prefix: "wak_up11up11", scopes: b.scopes, created_at: new Date().toISOString() }) }, 201),
    });
    at(ADDR);
    render(<ApiKeysCard />);
    const btn = await screen.findByRole("button", { name: "iPhone share" });
    // Header order: Pair · iPhone share · Create key
    expect([...card().querySelectorAll(".ch .end button")].map((b) => b.textContent)).toEqual(["Pair Whisper Dictate", "iPhone share", "Create key"]);
    fireEvent.click(btn);
    const panel = screen.getByRole("group", { name: "Send from iPhone" });
    await waitFor(() => expect(panel).toHaveFocus());
    expect(within(panel).getByText("No certificate — plain http")).toBeInTheDocument();
    const copyBtn = within(panel).getByRole("button", { name: "Copy setup code" });
    copyBtn.focus();
    fireEvent.click(copyBtn);
    const code = await within(panel).findByLabelText("Setup code");
    // Focus stays on the same button, now "Copy again"
    expect(within(panel).getByRole("button", { name: "Copy again" })).toHaveFocus();
    expect(writes()).toEqual([{ method: "POST", url: "/api/keys", body: { name: "iPhone share 2", scopes: ["upload"] } }]);
    expect(code).toHaveTextContent(`${ADDR}|${UPL}`);
    expect(copy).toHaveBeenCalledWith(`${ADDR}|${UPL}`);
    expect(within(panel).getByText("Copied. Shown once — the shortcut keeps it.")).toBeInTheDocument();
    expect(within(panel).getByRole("status")).toHaveTextContent("Setup code copied");
    // Not shown in the shared shown-once box, and never persisted
    expect(screen.queryByRole("group", { name: /^Key for/ })).toBeNull();
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("wak_up00");
    fireEvent.click(within(panel).getByRole("button", { name: "Copy again" }));
    await waitFor(() => expect(copy).toHaveBeenCalledTimes(2));
    expect(writes()).toHaveLength(1);
    fireEvent.click(within(panel).getByRole("button", { name: "Done" }));
    expect(screen.queryByText(new RegExp(UPL))).toBeNull();
    await waitFor(() => expect(screen.getByRole("button", { name: "iPhone share" })).toHaveFocus());
  });

  it("opened by localhost: refused before any key is made", async () => {
    mockApi({ "GET /api/keys": () => json(listing()) });
    at("http://localhost:9000");
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "iPhone share" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Open this page by its network address first");
    expect(writes()).toEqual([]);
  });

  it("on https the amber plain-http line is left out and the steps start at 1", async () => {
    mockApi({ "GET /api/keys": () => json(listing()) });
    at("https://app.local");
    render(<ApiKeysCard />);
    fireEvent.click(await screen.findByRole("button", { name: "iPhone share" }));
    const panel = screen.getByRole("group", { name: "Send from iPhone" });
    expect(within(panel).queryByText("No certificate — plain http")).toBeNull();
    expect([...panel.querySelectorAll(".akq-n")].map((n) => n.textContent)).toEqual(["1", "2", "3"]);
  });

  it("an upload key row: phone glyph, Upload only chip, Edit + Revoke, no Rotate; revoke confirm words; Edit has no scopes", async () => {
    mockApi({ "GET /api/keys": () => json(listing({ keys: [phoneKey] })) });
    render(<ApiKeysCard />);
    const r = await waitFor(() => row("iPhone share"));
    expect(within(r).getByText("Upload only")).toHaveClass("ak-scope");
    expect(r.querySelector(".ak-dev use")!.getAttribute("href")).toBe("#i-phone");
    expect(within(r).queryByRole("button", { name: "Rotate iPhone share" })).toBeNull();
    fireEvent.click(within(r).getByRole("button", { name: "Revoke iPhone share" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("Revoke 'iPhone share'? The shortcut stops sending at once; set it up again to undo.");
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(r).getByRole("button", { name: "Edit iPhone share" }));
    const form = screen.getByRole("form", { name: "Edit key" });
    expect(within(form).queryByRole("checkbox")).toBeNull();
    expect(writes()).toEqual([]);
  });
});

describe("LM Studio proxy card → API keys link", () => {
  it("links to System → Storage & access → API keys next to its key; Rotate key still there", async () => {
    const st = {
      enabled: true, state: "listening", reason: null, port: 10320, bind: "192.168.1.50", published: true, url_hint: "http://192.168.1.50:10320/v1",
      upstream: { base_url: "host.docker.internal:1234", token_set: true, token_applies: true }, allow_mcp: false, allow_load: false,
      model_mode: "passthrough", model: null, allow: ["192.168.1.60"], allow_any: false, key: { set: true, hint: "3f9a", created_at: "2026-10-30T14:02:00" },
      routes: { always: [], switch_load: [], blocked: [] },
      limits: { max_concurrent: 4, max_body_mb: 8, first_byte_sec: 120, idle_sec: 60, max_sec: 600, write_stall_sec: 30, body_sec: 30 },
      counters: { requests: 0, denied: 0, unauthorized: 0, blocked: 0, busy: 0, mcp_removed: 0, upstream_errors: 0 }, warnings: [], recent: [],
    } as unknown as ProxyState;
    mockApi({ "GET /api/lm-proxy": () => json(st) });
    render(<LmProxyCard />);
    const link = await screen.findByRole("link", { name: "Manage proxy keys in System → Storage & access → API keys" });
    expect(link).toHaveAttribute("href", "#/system?tab=storage&sec=api-keys"); // #71: straight to the API keys section
    expect(screen.getByRole("button", { name: "Rotate key" })).toBeInTheDocument();
  });
});

describe("API page", () => {
  it("says how to send a key", () => {
    render(<ApiDocsPage />);
    const line = screen.getByText((_, el) => el?.tagName === "P" && /^Send Authorization: Bearer wak_… when a key is required/.test(el.textContent ?? ""));
    expect(within(line).getByText("Authorization: Bearer wak_…").tagName).toBe("CODE");
  });
});
