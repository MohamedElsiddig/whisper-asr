/**
 * #69 live screen updates (S3–S5). A fake EventSource drives the store exactly like `/api/events`:
 *   - `change` → a 300 ms debounce, one fetch in flight, a hidden tab / inactive panel waits;
 *   - `hello` on a reconnect → only the stale topics; a new boot → every topic;
 *   - the tab's own `origin` skips its refetch; X-Client-Id rides on every /api request;
 *   - a 401 after a drop pauses the stream and the chip says Signed out;
 *   - the 69b chip: Live · Reconnecting… after 3 s · Offline after 30 s, its details and Retry now;
 *   - 69a on the Settings card: a dirty form keeps its draft, names the fields, Reload takes theirs.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, CLIENT_ID, CLIENT_ID_HEADER } from "../api/client";
import { CHANGE_DEBOUNCE_MS, CHANGE_STUCK_MS, DEFER, PanelActive, useChange } from "../api/changes";
import { getState, getVersionsForTests, setStateForTests, start, stopForTests, SAFETY_POLL_MS, WATCHDOG_MS, type Topic } from "../api/store";
import type { Settings } from "../api/types";
import { LiveChip, LIVE_GRACE_MS, LIVE_OFFLINE_MS } from "../components/LiveChip";
import { HealthPill } from "../components/Shell";
import { RetentionCard } from "../components/StorageCards";
import { changedSentence } from "../lib/remoteDraft";
import { setTabHidden } from "./changeFeed";

// ---------------------------------------------------------------- a fake EventSource
type L = (e: MessageEvent) => void;
class FakeES {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static all: FakeES[] = [];
  readyState = 0;
  onopen: ((e: Event) => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  private ls = new Map<string, Set<L>>();
  constructor(public url: string) {
    FakeES.all.push(this);
  }
  addEventListener(t: string, f: L) {
    if (!this.ls.has(t)) this.ls.set(t, new Set());
    this.ls.get(t)!.add(f);
  }
  removeEventListener(t: string, f: L) {
    this.ls.get(t)?.delete(f);
  }
  close() {
    this.readyState = 2;
  }
  open() {
    act(() => {
      this.readyState = 1;
      this.onopen?.(new Event("open"));
    });
  }
  emit(type: string, data: unknown) {
    act(() => {
      this.ls.get(type)?.forEach((f) => f(new MessageEvent(type, { data: JSON.stringify(data) })));
    });
  }
  fail() {
    act(() => {
      this.readyState = 2;
      this.onerror?.(new Event("error"));
    });
  }
}
const es = () => FakeES.all[FakeES.all.length - 1];

const SETTINGS: Settings = {
  audio_retention_days: 7,
  transcript_retention_days: null,
  document_retention_days: 90,
  default_language: "auto",
  filler_filter: true,
  live_default: false,
  live_latency: "balanced",
  quiet_boost: "auto",
  import_enabled: true,
} as unknown as Settings;

function spyLoaders() {
  return {
    health: vi.spyOn(api, "health").mockResolvedValue({ status: "healthy", error: null, worker: { online: true } } as never),
    stats: vi.spyOn(api, "stats").mockResolvedValue({} as never),
    jobs: vi.spyOn(api, "jobs").mockResolvedValue({ items: [], total: 0 } as never),
    settings: vi.spyOn(api, "settings").mockResolvedValue(SETTINGS),
    providers: vi.spyOn(api, "providers").mockResolvedValue([]),
    workers: vi.spyOn(api, "workers").mockResolvedValue({ workers: [], routing: { fallback: "next_ready" } } as never),
    host: vi.spyOn(api, "host").mockResolvedValue(null as never),
    textModel: vi.spyOn(api, "textModel").mockResolvedValue({} as never),
  };
}

function Probe({ topics, fn, enabled, skipOwn }: { topics: Topic | Topic[]; fn: () => unknown; enabled?: boolean; skipOwn?: boolean }) {
  useChange(topics, fn, { enabled, skipOwn });
  return null;
}

let v = 0;
const change = (topic: string, o: { origin?: string | null; boot?: string; v?: number } = {}) =>
  es().emit("change", { topic, v: o.v ?? ++v, boot: o.boot ?? "b1", keys: [], origin: o.origin ?? null });

beforeEach(() => {
  FakeES.all = [];
  v = 100;
  vi.stubGlobal("EventSource", FakeES);
  act(() =>
    setStateForTests({ live: "connecting", liveDownSince: null, liveEverOpen: false, nextRetryAt: null, authRequired: false, settings: null, health: null, healthError: null }),
  );
});
afterEach(() => {
  stopForTests();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/** start() + the first open + its hello. */
function connected(versions: Record<string, number> = {}, boot = "b1") {
  start();
  es().open();
  es().emit("hello", { boot, versions });
}

describe("S3: X-Client-Id", () => {
  it("is a valid id and rides on every /api request", async () => {
    expect(CLIENT_ID).toMatch(/^[A-Za-z0-9._-]{1,64}$/);
    const f = vi.fn(async () => new Response(JSON.stringify(SETTINGS), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", f);
    await api.settings();
    await api.saveSettings({ filler_filter: false } as never);
    for (const call of f.mock.calls as unknown as [string, RequestInit][]) {
      expect(new Headers(call[1].headers).get(CLIENT_ID_HEADER)).toBe(CLIENT_ID);
    }
    // A JSON write keeps its own Content-Type next to the id.
    expect(new Headers((f.mock.calls[1] as unknown as [string, RequestInit])[1].headers).get("Content-Type")).toBe("application/json");
  });
});

describe("S3: useChange — debounce, one fetch at a time, hidden tab, inactive panel", () => {
  it("a burst of 5 change events is one fetch, 300 ms after the last", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const fn = vi.fn();
    render(<Probe topics="wyoming" fn={fn} />);
    connected();
    for (let i = 0; i < 5; i++) {
      if (i) await act(async () => { await vi.advanceTimersByTimeAsync(50); });
      change("wyoming");
    }
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS - 1); });
    expect(fn).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it("one fetch in flight: events during it queue exactly one more", async () => {
    vi.useFakeTimers();
    spyLoaders();
    let release!: () => void;
    const fn = vi.fn(() => new Promise<void>((r) => (release = r)));
    render(<Probe topics="vocabulary" fn={fn} />);
    connected();
    change("vocabulary");
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(1);
    change("vocabulary");
    change("vocabulary");
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(fn).toHaveBeenCalledTimes(1);
    await act(async () => { release(); await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(2);
  });

  it("a hidden tab marks itself stale and refetches once when it is visible again", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const fn = vi.fn();
    render(<Probe topics="prompts" fn={fn} />);
    connected();
    const restore = setTabHidden(true);
    change("prompts");
    change("prompts");
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(fn).not.toHaveBeenCalled();
    restore();
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it("a hidden System panel waits; opening it reads once", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const fn = vi.fn();
    const ui = (on: boolean) => (
      <PanelActive.Provider value={on}>
        <Probe topics="gpu_share" fn={fn} />
      </PanelActive.Provider>
    );
    const { rerender } = render(ui(false));
    connected();
    change("gpu_share");
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    expect(fn).not.toHaveBeenCalled();
    rerender(ui(true));
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it("other topics and a version that is not higher are ignored", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const fn = vi.fn();
    render(<Probe topics="wyoming" fn={fn} />);
    connected({ wyoming: 5 });
    change("voices");
    change("wyoming", { v: 5 });
    change("wyoming", { v: 4 });
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(fn).not.toHaveBeenCalled();
    change("wyoming", { v: 6 });
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(1);
    expect(getVersionsForTests().versions.wyoming).toBe(6);
  });
});

describe("S3: own origin, store-level topics, resync", () => {
  it("W2: an own event (origin = this tab's X-Client-Id) skips only the writing card; other cards and the store still read", async () => {
    vi.useFakeTimers();
    const s = spyLoaders();
    const writer = vi.fn();
    const other = vi.fn();
    render(
      <>
        <Probe topics="textmodel" fn={writer} skipOwn />
        <Probe topics="textmodel" fn={other} />
      </>,
    );
    connected();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const pill = s.textModel.mock.calls.length;
    change("textmodel", { origin: CLIENT_ID });
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(writer).not.toHaveBeenCalled();
    expect(other).toHaveBeenCalledTimes(1);
    expect(s.textModel.mock.calls.length).toBe(pill + 1); // the top bar's clean-up pill follows too
    change("textmodel", { origin: "c-other-tab" });
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(writer).toHaveBeenCalledTimes(1);
    expect(other).toHaveBeenCalledTimes(2);
  });

  it("store topics: settings → settings, workers/models → workers (forced), providers → providers", async () => {
    vi.useFakeTimers();
    const s = spyLoaders();
    connected();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const n = { settings: s.settings.mock.calls.length, workers: s.workers.mock.calls.length, providers: s.providers.mock.calls.length };
    change("settings");
    change("workers");
    change("models");
    change("providers");
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(s.settings.mock.calls.length).toBe(n.settings + 1);
    expect(s.workers.mock.calls.length).toBe(n.workers + 2); // forced: the 8 s throttle never swallows an event
    expect(s.providers.mock.calls.length).toBe(n.providers + 1);
  });

  it("a reconnect re-reads health, jobs, settings, providers, workers and host (resync)", async () => {
    vi.useFakeTimers();
    const s = spyLoaders();
    connected();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const before = Object.fromEntries(Object.entries(s).map(([k, m]) => [k, m.mock.calls.length]));
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    es().open();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    for (const k of ["health", "jobs", "settings", "providers", "workers", "host"] as const) expect(s[k].mock.calls.length).toBeGreaterThan(before[k]);
  });
});

describe("S3: hello on a reconnect", () => {
  it("fires only the topics whose version moved; a new boot fires every topic", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const w = vi.fn();
    const vo = vi.fn();
    const st = vi.fn();
    render(
      <>
        <Probe topics="wyoming" fn={w} />
        <Probe topics="voices" fn={vo} />
        <Probe topics="settings" fn={st} />
      </>,
    );
    connected({ wyoming: 2, voices: 3, settings: 1 });
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(FakeES.all).toHaveLength(2);
    es().open();
    es().emit("hello", { boot: "b1", versions: { wyoming: 3, voices: 3, settings: 1 } });
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(w).toHaveBeenCalledTimes(1);
    expect(vo).not.toHaveBeenCalled();
    expect(st).not.toHaveBeenCalled();
    // The app restarted: every topic is unknown again.
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    es().open();
    es().emit("hello", { boot: "b2", versions: {} });
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(w).toHaveBeenCalledTimes(2);
    expect(vo).toHaveBeenCalledTimes(1);
    expect(st).toHaveBeenCalledTimes(1);
    expect(getVersionsForTests().boot).toBe("b2");
  });

  it("the first hello only records the versions (the page has just read everything)", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const w = vi.fn();
    render(<Probe topics="wyoming" fn={w} />);
    connected({ wyoming: 9 });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(w).not.toHaveBeenCalled();
    expect(getVersionsForTests()).toEqual({ boot: "b1", versions: { wyoming: 9 } });
  });
});

describe("S3: reconnect, safety poll, 401", () => {
  it("a tab coming back visible while not live reconnects at once and resets the backoff", async () => {
    vi.useFakeTimers();
    spyLoaders();
    connected();
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); }); // retry 1
    es().fail(); // backoff now 2 s
    expect(FakeES.all).toHaveLength(2);
    const restore = setTabHidden(true);
    restore(); // visibilitychange → visible
    expect(FakeES.all).toHaveLength(3); // at once, not after 2 s
    expect(getState().nextRetryAt).toBeNull();
  });

  it("while the stream is down the cards get one safety refetch a minute (never while live)", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const fn = vi.fn();
    render(<Probe topics="textmodel" fn={fn} />);
    connected();
    for (let t = 0; t < SAFETY_POLL_MS + 10_000; t += 10_000) {
      es().emit("health", { status: "healthy", error: null, worker: { online: true } }); // a live stream ticks
      await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    }
    expect(fn).not.toHaveBeenCalled();
    vi.stubGlobal("EventSource", class extends FakeES { constructor(u: string) { super(u); setTimeout(() => this.fail(), 0); } });
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(SAFETY_POLL_MS + CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(1);
  });

  it("a 401 after the stream drops pauses it and the chip says Signed out", async () => {
    vi.useFakeTimers();
    const unauth = () => new Response(JSON.stringify({ error: "authentication required" }), { status: 401, headers: { "Content-Type": "application/json" } });
    let locked = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => (locked ? unauth() : new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } }))),
    );
    render(<LiveChip />);
    connected();
    expect(screen.getByRole("button", { name: /Connection: Live/ })).toBeInTheDocument();
    // A password was set on another device: `auth`, then the app closes every stream.
    locked = true;
    change("auth");
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(getState().authRequired).toBe(true);
    expect(screen.getByRole("button", { name: /Connection: Signed out/ })).toBeInTheDocument();
    const n = FakeES.all.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(120_000); });
    expect(FakeES.all.length).toBe(n); // paused: no reconnect loop against a 401
  });
});

describe("69b: the live chip", () => {
  it("Connecting… before the first open, Live when open", async () => {
    vi.useFakeTimers();
    spyLoaders();
    render(<LiveChip />);
    start();
    expect(screen.getByRole("button", { name: /Connection: Connecting…/ })).toBeInTheDocument();
    es().open();
    expect(screen.getByRole("button", { name: /Connection: Live/ })).toHaveAttribute("data-s", "live");
  });

  it("a drop: Live for the 3 s grace, then Reconnecting…, then Offline after ~30 s; Healthy turns grey · last known", async () => {
    vi.useFakeTimers();
    spyLoaders();
    act(() => setStateForTests({ health: { status: "healthy", error: null, worker: { online: true, model_present: true } } as never }));
    render(
      <>
        <LiveChip />
        <HealthPill />
      </>,
    );
    connected();
    const chip = () => screen.getByRole("button", { name: /^Connection:/ });
    const pill = () => document.querySelector(".pill")!;
    vi.stubGlobal("EventSource", class extends FakeES { constructor(u: string) { super(u); setTimeout(() => this.fail(), 0); } });
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(LIVE_GRACE_MS - 100); });
    expect(chip()).toHaveAttribute("data-s", "live");
    expect(pill()).not.toHaveClass("stale");
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(chip()).toHaveAttribute("data-s", "rec");
    expect(chip()).toHaveTextContent("Reconnecting…");
    expect(document.querySelector(".livew > .sr[role=status]")).toHaveTextContent("Reconnecting…");
    expect(pill()).toHaveClass("stale");
    expect(pill()).toHaveTextContent("· last known");
    await act(async () => { await vi.advanceTimersByTimeAsync(LIVE_OFFLINE_MS - LIVE_GRACE_MS); });
    expect(chip()).toHaveAttribute("data-s", "off");
    expect(document.querySelector(".livew > .sr[role=status]")).toHaveTextContent("Offline");
  });

  it("the details: a dialog with Retry now (a new connection at once); Esc closes it and focus returns to the chip", async () => {
    vi.useFakeTimers();
    spyLoaders();
    render(<LiveChip />);
    connected();
    es().fail();
    await act(async () => { await vi.advanceTimersByTimeAsync(LIVE_GRACE_MS + 10); });
    const chip = screen.getByRole("button", { name: /Connection: Reconnecting…/ });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(chip);
    expect(chip).toHaveAttribute("aria-expanded", "true");
    const dlg = screen.getByRole("dialog", { name: "Connection" });
    expect(dlg).toHaveTextContent(/Lost the connection to the app at \d\d:\d\d/);
    const n = FakeES.all.length;
    fireEvent.click(within(dlg).getByRole("button", { name: "Retry now" }));
    expect(FakeES.all.length).toBe(n + 1);
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(chip);
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(chip).toHaveFocus();
  });

  it("Signed out: the details offer Reload; Live: no action", () => {
    act(() => setStateForTests({ authRequired: true, live: "down" }));
    render(<LiveChip />);
    fireEvent.click(screen.getByRole("button", { name: /Connection: Signed out/ }));
    expect(within(screen.getByRole("dialog")).getByRole("button", { name: "Reload" })).toBeInTheDocument();
    expect(screen.getByRole("dialog")).toHaveTextContent("A password was set or changed on another device");
  });
});

describe("69a: the note's words", () => {
  it("names up to 3 fields, says N settings for 4+, and the overlap sentence", () => {
    expect(changedSentence(["URL"], [])).toBe("URL has a new value. Your edits are kept.");
    expect(changedSentence(["Documents", "Quiet speech"], [])).toBe("Documents and Quiet speech have new values. Your edits are kept.");
    expect(changedSentence(["Audio", "Documents", "Quiet speech"], ["Audio"])).toBe(
      "Audio, Documents and Quiet speech have new values. Save keeps your Audio; Reload shows theirs.",
    );
    expect(changedSentence(["A", "B", "C", "D", "E"], [])).toBe("5 settings have new values. Your edits are kept.");
  });
});

describe("69a: the Retention card (#71-8: its own fields only)", () => {
  const audio = () => screen.getByLabelText("Audio") as HTMLInputElement;
  const docs = () => screen.getByLabelText("Documents") as HTMLInputElement;

  it("a clean form takes a change made elsewhere silently", async () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    vi.spyOn(api.workers.idle, "get").mockRejectedValue(new Error("no"));
    render(<RetentionCard />);
    expect(audio().value).toBe("7");
    act(() => setStateForTests({ settings: { ...SETTINGS, audio_retention_days: 30 } }));
    await waitFor(() => expect(audio().value).toBe("30"));
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
  });

  it("a dirty form keeps its draft and names the fields; Save sends only yours; Reload takes theirs", async () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    vi.spyOn(api.workers.idle, "get").mockRejectedValue(new Error("no"));
    const save = vi.spyOn(api, "saveSettings").mockImplementation(async (p) => ({ ...getState().settings!, ...p }) as Settings);
    vi.spyOn(api, "dryRunSettings").mockResolvedValue({ would_delete: { audio: 0, transcripts: 0, documents: 0 } } as never);
    render(<RetentionCard />);
    fireEvent.change(audio(), { target: { value: "14" } });
    // Another device changes Documents and Quiet speech.
    act(() => setStateForTests({ settings: { ...SETTINGS, document_retention_days: 30, quiet_boost: "off" } as Settings }));
    // Quiet speech belongs to Transcription defaults now: this card names only Documents.
    expect(await screen.findByText(/Documents has a new value\. Your edits are kept\./)).toBeInTheDocument();
    expect(screen.queryByText(/Quiet speech/)).toBeNull();
    expect(audio().value).toBe("14"); // the draft is kept
    expect(docs().value).toBe("90"); // the form still shows the snapshot it started from
    // Overlap: Audio changed elsewhere too.
    act(() => setStateForTests({ settings: { ...SETTINGS, audio_retention_days: 30, document_retention_days: 30, quiet_boost: "off" } as Settings }));
    expect(await screen.findByText(/Save keeps your Audio; Reload shows theirs\./)).toBeInTheDocument();
    expect(screen.getByText("Elsewhere: 30 days")).toBeInTheDocument();
    // Reload: the server's values, your edit dropped, "Reloaded · new values shown".
    fireEvent.click(screen.getByRole("button", { name: /^Reload retention/ }));
    await waitFor(() => expect(audio().value).toBe("30"));
    expect(docs().value).toBe("30");
    expect(screen.getByText("Reloaded · new values shown")).toBeInTheDocument();
    expect(screen.queryByText(/Changed elsewhere/)).toBeNull();
    // Save after an edit sends only the field you changed.
    fireEvent.change(audio(), { target: { value: "45" } });
    // A field of another card changing elsewhere is not this card's news…
    act(() => setStateForTests({ settings: { ...getState().settings!, live_latency: "accurate" } as Settings }));
    expect(screen.queryByText(/Live latency/)).toBeNull();
    // …one of its own is.
    act(() => setStateForTests({ settings: { ...getState().settings!, transcript_retention_days: 365 } as Settings }));
    await screen.findByText(/Transcripts has a new value/);
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ audio_retention_days: 45 }));
  });
});

describe("review fixes: W1 defer, W3 watchdog, S3 gaps", () => {
  it("W1: a refetch that answers DEFER (busy) is retried by itself until it reads — one event, one read", async () => {
    vi.useFakeTimers();
    spyLoaders();
    let busy = true;
    const read = vi.fn();
    render(<Probe topics="lm_proxy" fn={() => (busy ? DEFER : read())} />);
    connected();
    change("lm_proxy");
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS * 5); });
    expect(read).not.toHaveBeenCalled();
    busy = false; // the card's own write settled; no second event arrives
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(read).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    expect(read).toHaveBeenCalledTimes(1);
  });

  it("S3: a refetch stuck for 20 s no longer holds the next one back", async () => {
    vi.useFakeTimers();
    spyLoaders();
    const fn = vi.fn(() => new Promise<void>(() => undefined)); // never settles
    render(<Probe topics="wyoming" fn={fn} />);
    connected();
    change("wyoming");
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(1);
    change("wyoming");
    await act(async () => { await vi.advanceTimersByTimeAsync(10_000); });
    expect(fn).toHaveBeenCalledTimes(1); // still young: queued behind it
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_STUCK_MS); });
    change("wyoming");
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(fn).toHaveBeenCalledTimes(2);
  });

  it("S3: a hidden tab defers the store's own refetches and runs them once when visible", async () => {
    vi.useFakeTimers();
    const s = spyLoaders();
    connected();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const n = s.settings.mock.calls.length;
    const restore = setTabHidden(true);
    change("settings");
    change("settings");
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(s.settings.mock.calls.length).toBe(n);
    restore();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(s.settings.mock.calls.length).toBe(n + 1);
  });

  it("S3: a change from another boot (the hello was missed) refetches every topic, store and cards", async () => {
    vi.useFakeTimers();
    const s = spyLoaders();
    const w = vi.fn();
    const vo = vi.fn();
    render(
      <>
        <Probe topics="wyoming" fn={w} />
        <Probe topics="voices" fn={vo} />
      </>,
    );
    connected({ wyoming: 3 });
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    const n = s.settings.mock.calls.length;
    change("prompts", { boot: "b2", v: 1 });
    await act(async () => { await vi.advanceTimersByTimeAsync(CHANGE_DEBOUNCE_MS); });
    expect(w).toHaveBeenCalledTimes(1);
    expect(vo).toHaveBeenCalledTimes(1);
    expect(s.settings.mock.calls.length).toBe(n + 1);
    expect(getVersionsForTests()).toEqual({ boot: "b2", versions: { prompts: 1 } });
  });

  it("W3: an open stream silent for more than ~35 s is half-open: reconnect and resync (also checked on visibility)", async () => {
    vi.useFakeTimers();
    const s = spyLoaders();
    connected();
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    es().emit("health", { status: "healthy", error: null, worker: { online: true } });
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000); });
    expect(FakeES.all).toHaveLength(1); // an event 30 s ago: still fine
    await act(async () => { await vi.advanceTimersByTimeAsync(WATCHDOG_MS); });
    expect(FakeES.all).toHaveLength(2); // the interval caught it
    const before = s.settings.mock.calls.length;
    es().open();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(s.settings.mock.calls.length).toBeGreaterThan(before); // resync
    // The visibility check catches it at once (a laptop waking from sleep).
    vi.setSystemTime(Date.now() + WATCHDOG_MS + 1000);
    const restore = setTabHidden(true);
    restore();
    expect(FakeES.all).toHaveLength(3);
  });
});

describe("#69 review S7: Retention", () => {
  it("text typed while a save is running is kept when the answer lands", async () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    vi.spyOn(api.workers.idle, "get").mockRejectedValue(new Error("no"));
    let release!: () => void;
    vi.spyOn(api, "saveSettings").mockImplementation((p) => new Promise((r) => (release = () => r({ ...SETTINGS, ...p } as Settings))));
    render(<RetentionCard />);
    const audio = () => screen.getByLabelText("Audio") as HTMLInputElement;
    const docs = () => screen.getByLabelText("Documents") as HTMLInputElement;
    fireEvent.change(audio(), { target: { value: "14" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.change(docs(), { target: { value: "120" } }); // typed during the save
    await act(async () => { release(); });
    await waitFor(() => expect(getState().settings?.audio_retention_days).toBe(14));
    expect(docs().value).toBe("120");
    expect(audio().value).toBe("14");
  });
});
