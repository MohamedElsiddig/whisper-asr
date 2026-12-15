/**
 * P8.1 item 6 (#77, owner-approved 11 Nov): the console parts of Whisper Dictate against a remote server —
 * 77-1 the pairing code card, 77-2 paired key rows, 77-3 the remote Dictation card, 77-4 the device on entries,
 * 77-5 the HTTPS row. Every request is a fake: no backend, no real key, code, address or fingerprint ([sample]).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { PanelActive } from "../api/changes";
import { setStateForTests } from "../api/store";
import type { ApiKey, ApiKeysState, DictateInfo, DictatePairing, Dictation, DictationList, HostInfo, Settings, TextModelState, TlsInfo } from "../api/types";
import { ApiKeysCard } from "../components/ApiKeys";
import { DictationCard } from "../components/DictationCard";
import { AccessPasswordCard } from "../components/StorageCards";
import * as clip from "../lib/clipboard";
import { stepsOf } from "../lib/dictations";
import { clientVersion, countdown, deviceOf, hostOf, isRemoteDictate, pairedAppWord, pairRefusal, refusalUrls, spellCode } from "../lib/remoteServer";
import { DictationPage } from "../pages/Dictation";
import { emitChange } from "./changeFeed";
import { dict } from "./dictationFixtures";

const CODE = "KXPT-7M3Q"; // [sample]
const FP = "AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B"; // [sample]
const URL_ = "https://gpu-laptop.local:8443"; // [sample]
const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString();

const key = (o: Partial<ApiKey> = {}): ApiKey => ({
  id: "k1", name: "Home Assistant", prefix: "wak_h7q2m4xp", scopes: ["v1"], created_at: ago(600), last_used_at: ago(3),
  revoked_at: null, legacy: false, uses_24h: 41, uses_7d: 312, ...o,
});
const studio = key({ id: "k3", name: "Whisper Dictate — Studio Mac", prefix: "wak_k3x9p2ra", uses_24h: 18, uses_7d: 18, paired: { device: "Studio Mac", client: "mac/0.2.0" } });
const listing = (keys: ApiKey[] = [key()], o: Partial<ApiKeysState> = {}): ApiKeysState => ({
  keys,
  require: { v1: { on: true, source: "setting" }, mcp: { on: false, source: "default" } },
  scopes: ["v1", "mcp", "lm_proxy"],
  limits: { max_keys: 20, max_name: 64 },
  ...o,
});
const pairing = (o: Partial<DictatePairing> = {}): DictatePairing => ({
  id: "pr1", code: CODE, expires_at: new Date(Date.now() + 600_000).toISOString(), expires_in_s: 600, app_url: URL_, plain_http: false,
  tls: { spki_sha256: "sha256/[sample]", short: FP }, note: null, ...o,
});
const status = (s: "waiting" | "paired" | "expired" | "cancelled", device: { name: string; key_id: string } | null = null) => ({
  id: "pr1", status: s, expires_at: new Date(Date.now() + 600_000).toISOString(), device,
});

type Handler = (body: any, url: string) => Response | Promise<Response>;
const json = (b: unknown, code = 200) => new Response(JSON.stringify(b), { status: code, headers: { "Content-Type": "application/json" } });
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
const count = (method: string, url: string) => calls.filter((c) => c.method === method && c.url === url).length;
const flush = async (n = 8) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const card = () => screen.getByRole("region", { name: "API keys" });
const live = () => document.querySelector(".akp-live") as HTMLElement;
const pairBtn = () => within(card()).getByRole("button", { name: "Pair Whisper Dictate" });
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto", access_password_set: true } as Settings;

beforeEach(() => {
  act(() => setStateForTests({ settings: SETTINGS }));
  vi.spyOn(clip, "copyText").mockResolvedValue(true);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

describe("lib/remoteServer", () => {
  it("countdown, spelled code, hosts, versions, device words", () => {
    expect(countdown(600)).toBe("10:00");
    expect(countdown(581)).toBe("9:41");
    expect(countdown(9.2)).toBe("0:10");
    expect(countdown(-4)).toBe("0:00");
    expect(spellCode(CODE)).toBe("K X P T, 7 M 3 Q");
    expect(hostOf(URL_)).toBe("gpu-laptop.local");
    expect(hostOf("not a url")).toBeNull();
    // W2: remote only when the app publishes a `remote` object — never guessed from the address
    expect(isRemoteDictate({ remote: { reachable: true, auth: "key" } })).toBe(true);
    expect(isRemoteDictate({ remote: { reachable: null, auth: null } })).toBe(true);
    for (const local of [{}, { remote: null }, { remote: undefined }, null, undefined]) expect(isRemoteDictate(local)).toBe(false);
    expect(clientVersion("mac/0.2.0")).toBe("0.2.0");
    expect(clientVersion("linux")).toBeNull();
    expect(pairedAppWord({ device: "Studio Mac", client: "mac/0.2.0" })).toBe("Whisper Dictate 0.2.0");
    expect(pairedAppWord({ device: "x", client: "" })).toBe("Whisper Dictate");
    expect(deviceOf("Whisper Dictate — Studio Mac")).toEqual({ short: "Studio Mac", full: "Whisper Dictate — Studio Mac", paired: true });
    expect(deviceOf("Hermes")).toEqual({ short: "Hermes", full: "Hermes", paired: false });
    expect(deviceOf(null)).toBeNull();
    expect(deviceOf("  ")).toBeNull();
  });

  it("pairing refusals: 409 too_many_keys = full, any other 409 = loopback (with the addresses it names)", () => {
    const e = (s: number, body: unknown) => new ApiError(s, "x", "x", body);
    expect(pairRefusal(e(409, { code: "too_many_keys" }))).toBe("full");
    expect(pairRefusal(e(409, { detail: { code: "too_many_keys" } }))).toBe("full");
    expect(pairRefusal(e(409, { code: "loopback" }))).toBe("loopback");
    expect(pairRefusal(e(500, null))).toBe("other");
    expect(refusalUrls(e(409, { urls: ["http://192.168.1.50:9000", "javascript:alert(1)", URL_] }))).toEqual(["http://192.168.1.50:9000", URL_]);
  });
});

describe("#77-1 A: Pair Whisper Dictate", () => {
  function start(o: { post?: Handler; get?: Handler; keys?: ApiKeysState[] } = {}) {
    let n = 0;
    const lists = o.keys ?? [listing()];
    mockApi({
      "GET /api/keys": () => json(lists[Math.min(n++, lists.length - 1)]),
      "POST /api/dictate/pairings": o.post ?? (() => json(pairing(), 201)),
      "GET /api/dictate/pairings/pr1": o.get ?? (() => json(status("waiting"))),
      "DELETE /api/dictate/pairings/pr1": () => new Response(null, { status: 204 }),
    });
  }

  it("the button sits before Create key; waiting shows the code, address, fingerprint and a polite status", async () => {
    start();
    render(<ApiKeysCard />);
    await flush();
    const head = card().querySelector(".ch .end")!;
    expect([...head.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["Pair Whisper Dictate", "iPhone share", "Create key"]);
    expect(pairBtn()).toHaveAttribute("aria-expanded", "false");
    expect(pairBtn().querySelector("use")).toHaveAttribute("href", "#i-device");
    fireEvent.click(pairBtn());
    await flush();
    expect(calls.find((c) => c.method === "POST")).toEqual({ method: "POST", url: "/api/dictate/pairings", body: {} });
    expect(pairBtn()).toHaveAttribute("aria-expanded", "true");
    const panel = screen.getByRole("group", { name: "Pair Whisper Dictate on another computer" });
    // the code: shown, and spelled for a screen reader
    expect(within(panel).getByText(CODE)).toBeInTheDocument();
    expect(within(panel).getByRole("img", { name: "Pairing code K X P T, 7 M 3 Q" })).toBeInTheDocument();
    expect(panel).toHaveTextContent("On the other computer: Whisper Dictate → Settings → Server → Pair with a code. Works once, for 10 minutes.");
    expect(within(panel).getByText(URL_)).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: "Copy the server address" }));
    await flush();
    expect(clip.copyText).toHaveBeenCalledWith(URL_);
    expect(within(panel).getByRole("img", { name: "Certificate fingerprint A B 1 2, C D 3 4, E F 5 6, 7 8 9 0, 1 A 2 B, 3 C 4 D, 5 E 6 F, 7 A 8 B" })).toBeInTheDocument();
    expect(panel).toHaveTextContent("the device shows the same — compare before you trust it");
    expect(panel).toHaveTextContent("Waiting for the device…");
    // S2: one persistent polite region at the panel root (outside the box), its words follow the state
    expect(live()).toHaveAttribute("aria-live", "polite");
    expect(live()).toHaveTextContent("Pairing code ready. Waiting for the other computer.");
    expect(panel).not.toContainElement(live());
    expect(within(panel).queryByRole("status")).toBeNull();
    expect(live()).not.toHaveTextContent(CODE);
    // the countdown is not announced: no live region around it
    const left = within(panel).getByText("Expires in 10:00");
    expect(left.closest("[aria-live]")).toBeNull();
    expect(left.closest("[role=status]")).toBeNull();
    // one panel at a time: Create key closes the code card (and cancels the code)
    fireEvent.click(within(card()).getByRole("button", { name: "Create key" }));
    await flush();
    expect(screen.queryByRole("group", { name: "Pair Whisper Dictate on another computer" })).toBeNull();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(1);
  });

  it("counts down every second, polls every second, and expires at 0:00 with New code", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    start();
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByText("Expires in 10:00")).toBeInTheDocument();
    for (let i = 0; i < 19; i++) {
      await act(async () => { vi.advanceTimersByTime(1000); });
      await flush(4);
    }
    expect(screen.getByText("Expires in 9:41")).toBeInTheDocument();
    expect(count("GET", "/api/dictate/pairings/pr1")).toBeGreaterThanOrEqual(15);
    await act(async () => { vi.advanceTimersByTime(600_000); });
    await flush();
    const liveEl = live();
    const box = screen.getByRole("group", { name: "The code expired" });
    expect(box).toHaveTextContent("Codes work for 10 minutes and only once. Nothing was paired.");
    // the same live region (not a new one) says it
    expect(live()).toBe(liveEl);
    expect(liveEl).toHaveTextContent("The pairing code expired. Nothing was paired.");
    const polls = count("GET", "/api/dictate/pairings/pr1");
    await act(async () => { vi.advanceTimersByTime(5_000); });
    expect(count("GET", "/api/dictate/pairings/pr1")).toBe(polls); // polling stopped
    fireEvent.click(screen.getByRole("button", { name: "New code" }));
    await flush();
    expect(count("POST", "/api/dictate/pairings")).toBe(2);
    expect(screen.getByText("Waiting for the device…")).toBeInTheDocument();
    // S1: focus lands on the new code's box, not on <body>
    await act(async () => { vi.advanceTimersByTime(1); });
    expect(document.activeElement).toBe(screen.getByRole("group", { name: "Pair Whisper Dictate on another computer" }));
  });

  it("paired: the green box names the device, the key list is read again and the new key shows", async () => {
    let paired = false;
    start({
      get: () => json(paired ? status("paired", { name: "Studio Mac", key_id: "k3" }) : status("waiting")),
      keys: [listing(), listing([studio, key()])],
    });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    paired = true;
    // #69: the api_keys topic asks before the next 1 s poll
    emitChange("api_keys");
    await waitFor(() => expect(screen.getByText("Paired with Studio Mac")).toBeInTheDocument());
    await waitFor(() => expect(count("GET", "/api/keys")).toBeGreaterThanOrEqual(2));
    const box = screen.getByText("Paired with Studio Mac").closest(".akp")!;
    expect(box).toHaveAttribute("role", "group");
    expect(live()).toHaveTextContent("Paired with Studio Mac. Its key was added.");
    await waitFor(() => expect(box).toHaveTextContent("Key “Whisper Dictate — Studio Mac” was added below. That device can dictate to this machine now; revoke the key to stop it."));
    expect(screen.getByRole("listitem", { name: "Whisper Dictate — Studio Mac" })).toBeInTheDocument();
    fireEvent.click(within(box as HTMLElement).getByRole("button", { name: "Done" }));
    expect(screen.queryByText("Paired with Studio Mac")).toBeNull();
    // a paired code is spent: nothing to cancel
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(0);
  });

  it("plain http: the certificate row is amber words (not colour only), no fingerprint", async () => {
    start({ post: () => json(pairing({ app_url: "http://192.168.1.50:9000", plain_http: true, tls: null }), 201) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    const panel = screen.getByRole("group", { name: "Pair Whisper Dictate on another computer" });
    expect(within(panel).getByText("http://192.168.1.50:9000")).toBeInTheDocument();
    const amber = panel.querySelector(".akp-amber")!;
    expect(amber).toHaveTextContent("None — plain http. The key travels unencrypted on this network. Run make tls for HTTPS.");
    expect(amber.querySelector("use")).toHaveAttribute("href", "#i-alert");
    expect(within(panel).queryByRole("img", { name: /Certificate fingerprint/ })).toBeNull();
  });

  it("cancelled elsewhere: grey box, Pairing cancelled, New code", async () => {
    start({ get: () => json(status("cancelled")) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    await waitFor(() => expect(screen.getByText("Pairing cancelled")).toBeInTheDocument(), { timeout: 3000 });
    expect(screen.getByText("The code no longer works. Nothing was paired.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New code" })).toBeInTheDocument();
  });

  it("expired on the server (and a 404 = gone): New code", async () => {
    start({ get: () => json({ error: "not found", detail: "not found" }, 404) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    await waitFor(() => expect(screen.getByText("The code expired")).toBeInTheDocument(), { timeout: 3000 });
  });

  it("409 loopback: open the page by its network address (the addresses the answer names)", async () => {
    start({ post: () => json({ error: "loopback", detail: "loopback", code: "loopback", urls: ["http://192.168.1.50:9000", URL_] }, 409) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    const box = screen.getByRole("alert");
    expect(box).toHaveTextContent("Open this page by its network address first");
    expect(box).toHaveTextContent("so the other computer couldn't use the address. Open it as http://192.168.1.50:9000 or https://gpu-laptop.local:8443, then pair.");
    fireEvent.click(within(box).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("alert")).toBeNull();
    await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
    expect(document.activeElement).toBe(pairBtn());
  });

  it("409 loopback without addresses: a generic hint", async () => {
    start({ post: () => json({ error: "loopback", detail: "loopback" }, 409) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("Open it by this machine's network address (its IP or name, as the other computer reaches it), then pair.");
  });

  it("409 too_many_keys: no room; and the button is disabled when the list is already full", async () => {
    start({ post: () => json({ error: "too many", detail: "too many", code: "too_many_keys" }, 409) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByRole("alert")).toHaveTextContent("No room for another key");
    expect(screen.getByRole("alert")).toHaveTextContent("You have 20 keys, the most allowed. Delete revoked keys, then pair again.");
  });

  it("full list: Pair Whisper Dictate is disabled", async () => {
    const many = Array.from({ length: 20 }, (_, i) => key({ id: `k${i}`, name: `App ${i}`, prefix: `wak_${i}` }));
    start({ keys: [listing(many)] });
    render(<ApiKeysCard />);
    await flush();
    expect(pairBtn()).toBeDisabled();
  });

  it("Cancel, unmount and leaving the tab each send DELETE (idempotent)", async () => {
    start();
    const view = render(<PanelActive.Provider value={true}><ApiKeysCard /></PanelActive.Provider>);
    await flush();
    // Cancel
    fireEvent.click(pairBtn());
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(1);
    expect(screen.queryByText(CODE)).toBeNull();
    // leaving the Storage & access tab
    fireEvent.click(pairBtn());
    await flush();
    view.rerender(<PanelActive.Provider value={false}><ApiKeysCard /></PanelActive.Provider>);
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(2);
    expect(screen.queryByText(CODE)).toBeNull();
    // unmount
    view.rerender(<PanelActive.Provider value={true}><ApiKeysCard /></PanelActive.Provider>);
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByText(CODE)).toBeInTheDocument();
    view.unmount();
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(3);
  });

  it("the code is never written to localStorage, sessionStorage or the address", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    start();
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByText(CODE)).toBeInTheDocument();
    for (const [, v] of setItem.mock.calls) expect(String(v)).not.toContain(CODE);
    for (const st of [localStorage, sessionStorage]) for (let i = 0; i < st.length; i++) expect(st.getItem(st.key(i)!)).not.toContain(CODE);
    expect(window.location.href).not.toContain(CODE);
  });

  /** A response the test answers later. */
  function deferred() {
    let resolve!: (r: Response) => void;
    const promise = new Promise<Response>((r) => (resolve = r));
    return { promise, resolve };
  }

  it("W3: Cancel while the POST is in flight DELETEs the id that arrives later", async () => {
    const post = deferred();
    start({ post: () => post.promise });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByText("Making a code…")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(0);
    post.resolve(json(pairing(), 201));
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(1);
    expect(screen.queryByText(CODE)).toBeNull();
  });

  it("W3: unmount while the POST is in flight DELETEs the id that arrives later", async () => {
    const post = deferred();
    start({ post: () => post.promise });
    const view = render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    view.unmount();
    post.resolve(json(pairing(), 201));
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(1);
  });

  it("W3/W1: pagehide DELETEs the code; back from the bfcache it says Pairing cancelled + New code", async () => {
    start();
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(screen.getByText(CODE)).toBeInTheDocument();
    act(() => { window.dispatchEvent(new Event("pagehide")); });
    await flush();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(1);
    // a pageshow that is not a bfcache restore changes nothing
    act(() => { window.dispatchEvent(new Event("pageshow")); });
    expect(screen.getByText(CODE)).toBeInTheDocument();
    const show = new Event("pageshow");
    Object.defineProperty(show, "persisted", { value: true });
    act(() => { window.dispatchEvent(show); });
    await flush();
    expect(screen.getByRole("group", { name: "Pairing cancelled" })).toHaveTextContent("The code no longer works. Nothing was paired.");
    expect(screen.queryByText(CODE)).toBeNull();
    expect(live()).toHaveTextContent("Pairing cancelled. Nothing was paired.");
    fireEvent.click(screen.getByRole("button", { name: "New code" }));
    await flush();
    expect(count("POST", "/api/dictate/pairings")).toBe(2);
    expect(screen.getByText(CODE)).toBeInTheDocument();
    // a second DELETE was never sent for the dead id
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(1);
  });

  it("W3: the api_keys event and the 1 s poll never overlap (one GET in flight)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    let first: ReturnType<typeof deferred> | null = null;
    start({
      get: () => {
        if (!first) {
          first = deferred();
          return first.promise;
        }
        return json(status("waiting"));
      },
    });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    await act(async () => { vi.advanceTimersByTime(1000); }); // the poll asks, and hangs
    await flush(4);
    expect(count("GET", "/api/dictate/pairings/pr1")).toBe(1);
    emitChange("api_keys");
    await act(async () => { vi.advanceTimersByTime(400); }); // past the 300 ms debounce
    await flush(4);
    await act(async () => { vi.advanceTimersByTime(1000); }); // and the next tick
    await flush(4);
    expect(count("GET", "/api/dictate/pairings/pr1")).toBe(1);
    first!.resolve(json(status("waiting")));
    await flush(4);
    await act(async () => { vi.advanceTimersByTime(1000); });
    await flush(4);
    expect(count("GET", "/api/dictate/pairings/pr1")).toBe(2);
  });

  it("W3: a 500 from the poll is passing — it keeps waiting and polling", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    start({ get: () => json({ error: "boom", detail: "boom" }, 500) });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    for (let i = 0; i < 3; i++) {
      await act(async () => { vi.advanceTimersByTime(1000); });
      await flush(4);
    }
    expect(count("GET", "/api/dictate/pairings/pr1")).toBe(3);
    expect(screen.getByText("Waiting for the device…")).toBeInTheDocument();
    expect(screen.queryByText("The code expired")).toBeNull();
    expect(count("DELETE", "/api/dictate/pairings/pr1")).toBe(0);
  });

  it("W3: paired by the poll alone, the key list is read again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    start({ get: () => json(status("paired", { name: "Studio Mac", key_id: "k3" })), keys: [listing(), listing([studio, key()])] });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    expect(count("GET", "/api/keys")).toBe(1);
    await act(async () => { vi.advanceTimersByTime(1000); });
    await flush();
    expect(screen.getByText("Paired with Studio Mac")).toBeInTheDocument();
    expect(count("GET", "/api/keys")).toBe(2);
    expect(screen.getByRole("listitem", { name: "Whisper Dictate — Studio Mac" })).toBeInTheDocument();
  });

  it("S3: closing when the list is full moves focus to the card heading (both buttons disabled)", async () => {
    const many = Array.from({ length: 19 }, (_, i) => key({ id: `f${i}`, name: `App ${i}`, prefix: `wak_${i}` }));
    start({ get: () => json(status("paired", { name: "Studio Mac", key_id: "k3" })), keys: [listing(many), listing([studio, ...many])] });
    render(<ApiKeysCard />);
    await flush();
    fireEvent.click(pairBtn());
    await flush();
    await waitFor(() => expect(screen.getByText("Paired with Studio Mac")).toBeInTheDocument(), { timeout: 3000 });
    await waitFor(() => expect(pairBtn()).toBeDisabled());
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
    expect(document.activeElement).toBe(within(card()).getByRole("heading", { name: "API keys" }));
  });
});

describe("#77-2 paired key rows", () => {
  it("device glyph, the Paired chip, the app version, no Rotate; Revoke names the device", async () => {
    mockApi({ "GET /api/keys": () => json(listing([studio, key()])) });
    render(<ApiKeysCard />);
    await flush();
    const row = screen.getByRole("listitem", { name: "Whisper Dictate — Studio Mac" });
    expect(row.querySelector(".ak-dev use")).toHaveAttribute("href", "#i-device");
    const chip = within(row).getByText("Paired");
    expect(chip).toHaveAttribute("title", "Made by pairing: the device received the key, nobody saw it");
    // the chip is not a scope
    expect(within(row).getByLabelText("Opens")).not.toContainElement(chip);
    expect(row).toHaveTextContent("Last used 3 min ago · 18 today / 18 this week · Whisper Dictate 0.2.0");
    expect(within(row).queryByRole("button", { name: /Rotate/ })).toBeNull();
    expect(within(row).getByRole("button", { name: "Edit Whisper Dictate — Studio Mac" })).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Revoke Whisper Dictate — Studio Mac" }));
    expect(within(row).getByRole("alertdialog")).toHaveTextContent(
      "Revoke 'Whisper Dictate — Studio Mac'? That device stops dictating to this machine at once; pair it again to undo.",
    );
    // an ordinary key keeps Rotate, its own Revoke words and no chip
    const ha = screen.getByRole("listitem", { name: "Home Assistant" });
    expect(within(ha).getByRole("button", { name: "Rotate Home Assistant" })).toBeInTheDocument();
    expect(within(ha).queryByText("Paired")).toBeNull();
    expect(ha.querySelector(".ak-dev")).toBeNull();
    expect(ha).not.toHaveTextContent("Whisper Dictate");
  });

  it("a revoked paired key keeps the chip but no version on its line", async () => {
    mockApi({ "GET /api/keys": () => json(listing([{ ...studio, revoked_at: "2026-11-02T10:05:00Z" }])) });
    render(<ApiKeysCard />);
    await flush();
    const row = screen.getByRole("listitem", { name: "Whisper Dictate — Studio Mac (revoked)" });
    expect(within(row).getByText("Paired")).toBeInTheDocument();
    expect(row).not.toHaveTextContent("Whisper Dictate 0.2.0");
  });
});

describe("#77-3 B: the Dictation card when this Mac's app sends elsewhere", () => {
  const info = (o: Partial<DictateInfo> = {}): DictateInfo =>
    ({
      platform: "darwin", helper: { online: true }, installed: true, version: "0.2.0", running: true, autostart: true,
      shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T" }, kde_ok: false, kde_settings: false, app_url: URL_, translate_target: "en",
      shortcut_mode: "hold", hold_available: true, chords_owned: "app",
      permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "not_needed" },
      cleanup: { mode: "on", style: "light", timeout_sec: 15 }, action: null, remote: { reachable: true, auth: "key" }, ...o,
    }) as DictateInfo;
  function mount(i: DictateInfo) {
    act(() => setStateForTests({ host: ({ platform: "darwin" } as unknown) as HostInfo }));
    vi.spyOn(api, "dictate").mockResolvedValue(i);
    vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
    vi.spyOn(api, "textModel").mockResolvedValue({ source: "lmstudio", ready: true } as TextModelState);
    return render(<DictationCard />);
  }

  it("connected: one row says where it sends, Open <host> ↗; Uninstall, footer and header actions stay", async () => {
    mount(info());
    await flush();
    const row = document.querySelector(".dremote") as HTMLElement;
    expect(row).toHaveTextContent("Sends to gpu-laptop.local");
    expect(within(row).getByText("Connected · paired")).toHaveClass("schip", "ok");
    expect(row).toHaveTextContent(
      "This Mac's Whisper Dictate uses https://gpu-laptop.local:8443. Its shortcuts are in the app's own Settings; its clean-up, history and preview are on gpu-laptop.local.",
    );
    const open = within(row).getByRole("link", { name: /Open gpu-laptop.local/ });
    expect(open).toHaveAttribute("href", URL_);
    expect(open).toHaveAttribute("target", "_blank");
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    // the local rows are gone (their settings live in the app / on the server)
    expect(document.querySelectorAll(".dict .kv:not(.dict-rm) dt")).toHaveLength(0);
    expect(screen.queryByText("Shortcut mode")).toBeNull();
    expect(screen.getByText("Uninstall")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove dictation…" })).toBeInTheDocument();
    expect(document.querySelector(".dfoot")).toHaveTextContent("Whisper Dictate 0.2.0 · running · gpu-laptop.local:8443");
    expect(screen.getByText("Ready")).toHaveClass("schip", "ok", "hd");
    expect(screen.getByRole("button", { name: "Open app" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeInTheDocument();
  });

  it("unreachable: Can't reach it (amber word), takes kept for Retry, header Can't reach server", async () => {
    mount(info({ remote: { reachable: false, auth: "key" } }));
    await flush();
    const row = document.querySelector(".dremote") as HTMLElement;
    expect(within(row).getByText("Can't reach it")).toHaveClass("schip", "warn");
    expect(row).toHaveTextContent("Takes made while it is away are kept on this Mac for Retry.");
    expect(screen.getByText("Can't reach server")).toHaveClass("schip", "warn", "hd");
  });

  it("unknown reachability: no chip; no `remote` key (an older app) keeps today's rows", async () => {
    const v = mount(info({ remote: { reachable: null, auth: null } }));
    await flush();
    const row = document.querySelector(".dremote") as HTMLElement;
    expect(row.querySelector(".schip")).toBeNull();
    v.unmount();
    vi.restoreAllMocks();
    mount(info({ app_url: "http://localhost:9000", remote: null }));
    await flush();
    expect(document.querySelector(".dremote")).toBeNull();
    expect(screen.getByText("Shortcut mode")).toBeInTheDocument();
  });

  it("W2: a LAN / Mac.local app_url without `remote` is this machine (no host guessing)", async () => {
    for (const app_url of ["http://192.168.1.50:9000", "http://studio-mac.local:9000", URL_]) {
      const { remote: _drop, ...older } = info({ app_url });
      const v = mount(older as DictateInfo);
      await flush();
      expect(document.querySelector(".dremote")).toBeNull();
      expect(screen.getByText("Shortcut mode")).toBeInTheDocument();
      v.unmount();
      vi.restoreAllMocks();
    }
  });
});

describe("#77-4 A: the device on Dictation entries", () => {
  const SET = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", dictation_history: true } as Settings;
  const fromKey = dict({ id: "dk1", mins: 3, device: "Whisper Dictate — Studio Mac", app: { id: "com.apple.mail", name: "Mail" }, text: { spoken: "Hi Sara, thanks for the notes." } });
  const local = dict({ id: "dk2", mins: 9, device: null, app: { id: "com.apple.Notes", name: "Notes" }, text: { spoken: "Groceries: oat milk." } });
  const linux = dict({ id: "dk3", mins: 12, client: "linux", app: null, text: { spoken: "docker compose logs" } });

  it("a key-made take names its device (tooltip = the key's name); password / loopback takes keep Mac / Linux", async () => {
    window.history.replaceState(null, "", "#/dictation");
    vi.spyOn(api, "dictations").mockResolvedValue({ items: [fromKey, local, linux], next_cursor: null, keep_history: true } as DictationList);
    vi.spyOn(api, "dictate").mockRejectedValue(new Error("none"));
    act(() => setStateForTests({ host: { platform: "darwin" } as never, settings: SET, workers: null, health: null, live: "open" }));
    render(<DictationPage />);
    await waitFor(() => expect(screen.getByText("Hi Sara, thanks for the notes.")).toBeInTheDocument());
    const rowOf = (t: string) => screen.getByText(t).closest("li.dk-it") as HTMLElement;
    const meta = (t: string) => rowOf(t).querySelector(".dk-meta") as HTMLElement;
    const dev = meta("Hi Sara, thanks for the notes.").querySelector(".dk-dev")!;
    expect(dev).toHaveTextContent("Studio Mac");
    expect(dev).toHaveAttribute("title", "Whisper Dictate — Studio Mac");
    expect(dev.querySelector("use")).toHaveAttribute("href", "#i-device");
    // "Mac" alone is replaced by the device: no meta child reads just "Mac" / "Linux"
    const kids = [...meta("Hi Sara, thanks for the notes.").children].map((c) => c.textContent?.trim());
    expect(kids).toContain("Studio Mac");
    expect(kids).not.toContain("Mac");
    expect([...meta("Groceries: oat milk.").children].map((c) => c.textContent)).toContain("Mac");
    expect(meta("Groceries: oat milk.").querySelector(".dk-dev")).toBeNull();
    expect([...meta("docker compose logs").children].map((c) => c.textContent)).toContain("Linux");
    // the opened entry's Steps say which key sent it
    const sara = rowOf("Hi Sara, thanks for the notes.");
    fireEvent.click(sara.querySelector("button.dk-txt")!);
    const steps = await waitFor(() => {
      const s = sara.querySelector(".dk-steps.long") as HTMLElement;
      expect(s).toBeTruthy();
      return s;
    });
    expect(steps).toHaveTextContent("Sent byWhisper Dictate — Studio Mac (paired key)");
  });

  it("Steps line: only in the long list; an ordinary key says API key", () => {
    expect(stepsOf(fromKey).some((s) => s.key === "device")).toBe(false);
    expect(stepsOf(fromKey, true).at(-1)).toEqual({ key: "device", tone: "ok", word: "Sent by", detail: "Whisper Dictate — Studio Mac (paired key)" });
    expect(stepsOf(dict({ id: "x", device: "Hermes" }), true).at(-1)?.detail).toBe("Hermes (API key)");
    expect(stepsOf(local as Dictation, true).some((s) => s.key === "device")).toBe(false);
  });
});

describe("#77-5 the HTTPS row on the Access password card", () => {
  const TLS: TlsInfo = { url: URL_, spki_sha256: "sha256/[sample]", short: FP, names: ["gpu-laptop.local", "192.168.1.50"], not_after: "2028-11-10T00:00:00Z" };
  const httpsDd = () => {
    const dt = [...document.querySelectorAll(".sysaccess dt")].find((d) => d.textContent === "HTTPS");
    return dt?.nextElementSibling as HTMLElement | undefined;
  };

  it("on: address, fingerprint (spelled), Copy fingerprint and the make tls line naming paired devices", async () => {
    vi.spyOn(api, "tls").mockResolvedValue({ tls: TLS });
    render(<AccessPasswordCard />);
    await waitFor(() => expect(httpsDd()).toBeTruthy());
    const dd = httpsDd()!;
    expect(within(dd).getByText("On")).toHaveClass("schip", "ok");
    expect(within(dd).getByText(URL_)).toBeInTheDocument();
    expect(within(dd).getByRole("img", { name: /^Certificate fingerprint A B 1 2, C D 3 4/ })).toBeInTheDocument();
    expect(dd.querySelector(".https-fp")).toHaveAttribute("title", "Issued to gpu-laptop.local · 192.168.1.50");
    expect(dd).toHaveTextContent("Paired devices check this fingerprint. make tls FORCE=1 keeps it; ROTATE_KEY=1 changes it and every paired device must approve it again.");
    expect(dd).not.toHaveTextContent(/Macs?\b/);
    fireEvent.click(within(dd).getByRole("button", { name: "Copy fingerprint" }));
    await flush();
    expect(clip.copyText).toHaveBeenCalledWith(FP);
    expect(within(dd).getByRole("button", { name: /Copied/ })).toBeInTheDocument();
  });

  it("off: make tls never ran", async () => {
    vi.spyOn(api, "tls").mockResolvedValue({ tls: null });
    render(<AccessPasswordCard />);
    await waitFor(() => expect(httpsDd()).toBeTruthy());
    expect(within(httpsDd()!).getByText("Off")).toHaveClass("schip", "off");
    expect(httpsDd()).toHaveTextContent("plain http on the network — run make tls on this machine to add HTTPS for paired devices and phones.");
    expect(within(httpsDd()!).queryByRole("button")).toBeNull();
  });

  it("an older app (404): no HTTPS row", async () => {
    vi.spyOn(api, "tls").mockRejectedValue(new ApiError(404, "Not Found"));
    render(<AccessPasswordCard />);
    await flush();
    expect(httpsDd()).toBeUndefined();
    expect(screen.getByText("Network password")).toBeInTheDocument();
  });
});
