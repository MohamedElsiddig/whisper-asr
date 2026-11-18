import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, WorkerInfo } from "../api/types";
import { Layout } from "../components/Shell";
import { StatusChip } from "../components/StatusChip";
import { Switch } from "../components/Switch";
import { SectionLayout, TileReportProvider, useTileReport, type TileReport } from "../components/SystemLayout";
import { SkeletonRows, SysEmpty, SysError } from "../components/SysStates";
import { RecorderProvider } from "../lib/RecorderContext";
import { useRoute } from "../lib/router";
import { useSystemCrumb } from "../lib/systemSections";
import { SystemPage } from "../pages/System";

/** #71-1b layout d + #71-2 crumb. Sample data only; nothing reaches a backend (fetch answers an empty list). */
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const go = (hash: string) => window.history.replaceState(null, "", hash);
const panel = () => screen.getByRole("tabpanel");
const tile = (name: RegExp) => within(panel()).getByRole("button", { name });
const tiles = () => within(panel()).getByRole("navigation", { name: "Sections on this tab" });
const tileNames = () => [...panel().querySelectorAll(".sysd-t .sysd-tn")].map((t) => t.textContent);
const openSections = () => [...panel().querySelectorAll(".sysd-sec:not([hidden])")].map((s) => s.id);
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const };

const HEALTH = {
  status: "healthy",
  error: null,
  worker: { online: true, model_loaded: false, device: "Apple M5 Max", runtime: "metal · mlx", model: "whisper-large-v3-turbo", total_mem_bytes: 0, setup: "ready", model_present: true },
  app: { uptime_sec: 60, version: "0.1.0" },
  queue: { waiting: 0, running: 0 },
  limits: { max_upload_mb: 2048 },
} as unknown as Health;
const host = (platform: HostInfo["platform"]): HostInfo => ({
  helper: { online: true, last_seen: null }, os: platform === "darwin" ? "macOS 27.2" : "Linux", chip: "Apple M5 Max", memory_bytes: 36 * 1024 ** 3, platform,
  lmstudio: { found: true, path: null }, models: [], existing_env: null, gpu: null, mode: "full",
  worker: { state: "ready", detail: null, worker_id: "wk_mac" }, action: null,
});
const worker = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null, model: null,
  is_default: true, enabled: true, builtin: true, status: "ready", device: null, model_line: null, latency_ms: 1, last_seen_at: null, ...o,
});

function Crumb() {
  return <output data-testid="crumb">{useSystemCrumb() ?? "none"}</output>;
}

/** `/api/host` answers a host the helper hasn't named yet (#71: no host API at all hides the This machine tile). */
const stubFetch = (h: HostInfo = host("unknown")) =>
  vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => (String(u).startsWith("/api/host") ? json(h) : json([]))));

beforeEach(() => {
  localStorage.clear();
  go("#/");
  stubFetch();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading", health: null, settings: null, providers: null }));
});

describe("#71 d · landing and tiles", () => {
  it("#/system lands on Machines & models · This machine, marked aria-current, only that section shown", () => {
    go("#/system");
    render(<><SystemPage /><Crumb /></>);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    expect(tile(/^This machine/)).toHaveAttribute("aria-current", "true");
    expect(within(tiles()).getAllByRole("button").filter((b) => b.getAttribute("aria-current") === "true")).toHaveLength(1);
    expect(openSections()).toEqual(["sysd-this-machine"]);
    expect(window.location.hash).toBe("#/system");
    expect(screen.getByTestId("crumb")).toHaveTextContent("Machines & models · This machine");
  });

  it("Dictation has a tile only on macOS and Linux", () => {
    render(<SystemPage />);
    // #71-5: This machine · Dictation · Workers · Models · Voices (Voices shows while it loads)
    expect(tileNames()).toEqual(["This machine", "Assistant", "Workers", "Models", "Voices"]);
    act(() => setStateForTests({ host: host("darwin"), hostStatus: "ok" }));
    expect(tileNames()).toEqual(["This machine", "Dictation", "Assistant", "Workers", "Models", "Voices"]);
    act(() => setStateForTests({ host: host("linux"), hostStatus: "ok" }));
    expect(tileNames()).toEqual(["This machine", "Dictation", "Assistant", "Workers", "Models", "Voices"]);
  });

  it("tile lists per tab", () => {
    render(<SystemPage />);
    const names = (tab: string) => {
      fireEvent.click(screen.getByRole("tab", { name: new RegExp(`^${tab}`) }));
      return tileNames();
    };
    expect(names("Dictionary")).toEqual(["Dictionary"]);
    expect(names("Text & documents")).toEqual(["Text model", "Tone per app", "Cloud AI", "Prompts"]);
    expect(names("Storage & access")).toEqual(["Retention", "Transcription defaults", "Notes", "Access password", "API keys"]);
    expect(names("Connections")).toEqual(["Home Assistant", "LM Studio proxy", "Connectors", "Calendars"]);
  });

  it("a tile click shows only that section, rewrites the URL and the crumb", () => {
    render(<><SystemPage /><Crumb /></>);
    fireEvent.click(tile(/^Workers/));
    expect(tile(/^Workers/)).toHaveAttribute("aria-current", "true");
    expect(tile(/^This machine/)).not.toHaveAttribute("aria-current");
    expect(openSections()).toEqual(["sysd-workers"]);
    expect(window.location.hash).toBe("#/system?tab=machine&sec=workers");
    expect(screen.getByTestId("crumb")).toHaveTextContent("Machines & models · Workers");
    // every section stays mounted: This machine is hidden, not removed
    expect(document.querySelector("#sysd-this-machine .hmcard")).not.toBeNull();
  });

  it("a tile click scrolls to the top only when the detail pane's top is off-screen", () => {
    render(<div className="main"><SystemPage /></div>);
    const main = document.querySelector<HTMLElement>(".main")!;
    const pane = document.querySelector<HTMLElement>("#stpanel-machine .sysd-main")!;
    const at = (top: number) => vi.spyOn(pane, "getBoundingClientRect").mockReturnValue({ top } as DOMRect);
    at(120);
    main.scrollTop = 300;
    fireEvent.click(tile(/^Workers/));
    expect(main.scrollTop).toBe(300);
    at(-400);
    fireEvent.click(tile(/^Models/));
    expect(main.scrollTop).toBe(0);
  });

  it("a tab click scrolls to the top and opens that tab's first section — nothing is remembered", () => {
    render(<div className="main"><SystemPage /></div>);
    const main = document.querySelector<HTMLElement>(".main")!;
    fireEvent.click(tile(/^Workers/));
    main.scrollTop = 500;
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    expect(main.scrollTop).toBe(0);
    expect(openSections()).toEqual(["sysd-retention"]);
    expect(window.location.hash).toBe("#/system?tab=storage");
    fireEvent.click(tile(/^API keys/));
    main.scrollTop = 500;
    fireEvent.click(screen.getByRole("tab", { name: /^Machines & models/ }));
    expect(main.scrollTop).toBe(0);
    expect(openSections()).toEqual(["sysd-this-machine"]);
    expect(window.location.hash).toBe("#/system");
    // clicking the open tab again also goes back to its first section
    fireEvent.click(tile(/^Models/));
    fireEvent.click(screen.getByRole("tab", { name: /^Machines & models/ }));
    expect(openSections()).toEqual(["sysd-this-machine"]);
    expect(localStorage.length).toBe(0);
  });

  it("follows a hashchange while mounted (section alone, alias, bare link)", async () => {
    render(<><SystemPage /><Crumb /></>);
    await act(async () => {
      window.location.hash = "#/system?sec=api-keys";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-storage"));
    expect(openSections()).toEqual(["sysd-api-keys"]);
    expect(window.location.hash).toBe("#/system?tab=storage&sec=api-keys");
    expect(screen.getByTestId("crumb")).toHaveTextContent("Storage & access · API keys");
    await act(async () => {
      window.location.hash = "#/system?tab=models";
    });
    await waitFor(() => expect(openSections()).toEqual(["sysd-models"]));
    expect(window.location.hash).toBe("#/system?tab=machine&sec=models");
    await act(async () => {
      window.location.hash = "#/system";
    });
    await waitFor(() => expect(openSections()).toEqual(["sysd-this-machine"]));
    expect(window.location.hash).toBe("#/system");
  });

  it("deep links: ?tab=storage&sec=api-keys, ?sec=models, an unknown sec, a sec from another tab", () => {
    const open = (hash: string) => {
      go(hash);
      const r = render(<SystemPage />);
      const out = [panel().id, openSections(), window.location.hash];
      r.unmount();
      return out;
    };
    expect(open("#/system?tab=storage&sec=api-keys")).toEqual(["stpanel-storage", ["sysd-api-keys"], "#/system?tab=storage&sec=api-keys"]);
    expect(open("#/system?sec=models")).toEqual(["stpanel-machine", ["sysd-models"], "#/system?tab=machine&sec=models"]);
    expect(open("#/system?tab=storage&sec=nope")).toEqual(["stpanel-storage", ["sysd-retention"], "#/system?tab=storage"]);
    expect(open("#/system?tab=text&sec=workers")).toEqual(["stpanel-text", ["sysd-text-model"], "#/system?tab=text"]);
    // a section that isn't on this machine (Dictation, unknown platform) opens the tab's first one
    act(() => setStateForTests({ host: host("unknown"), hostStatus: "ok" }));
    expect(open("#/system?tab=machine&sec=dictation")).toEqual(["stpanel-machine", ["sysd-this-machine"], "#/system"]);
  });

  it("?tab=dictation waits for the host: no fallback and no URL rewrite while the platform is unknown", async () => {
    // the host answers a Mac only when the test says so
    let answer: (h: HostInfo) => void = () => {};
    vi.stubGlobal("fetch", vi.fn((u: RequestInfo | URL) => (String(u).startsWith("/api/host") ? new Promise<Response>((ok) => { answer = (h) => ok(json(h)); }) : Promise.resolve(json([])))));
    const seen: string[] = [];
    const replace = history.replaceState.bind(history);
    vi.spyOn(history, "replaceState").mockImplementation((st, t, url) => {
      seen.push(String(url));
      replace(st, t, url);
    });
    go("#/system?tab=dictation");
    seen.length = 0;
    render(<SystemPage />);
    expect(panel().id).toBe("stpanel-machine");
    expect(openSections()).toEqual(["sysd-dictation"]);
    expect(window.location.hash).toBe("#/system?tab=machine&sec=dictation");
    await act(async () => answer(host("darwin")));
    await waitFor(() => expect(tileNames()).toContain("Dictation"));
    expect(openSections()).toEqual(["sysd-dictation"]);
    expect(tile(/^Dictation/)).toHaveAttribute("aria-current", "true");
    // the URL never pointed anywhere else on the way
    expect(seen.every((u) => u === "#/system?tab=machine&sec=dictation")).toBe(true);
  });

  it("a half-typed draft survives a tile switch and a tab switch", () => {
    act(() => setStateForTests({ settings: SETTINGS }));
    go("#/system?tab=storage");
    render(<SystemPage />);
    fireEvent.change(screen.getByLabelText("Audio"), { target: { value: "12" } });
    fireEvent.click(tile(/^API keys/));
    fireEvent.click(screen.getByRole("tab", { name: "Connections" }));
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    expect(openSections()).toEqual(["sysd-retention"]);
    expect(screen.getByLabelText("Audio")).toHaveValue(12);
  });

  it("the LM Studio proxy card has its own section (portalled from the Home Assistant card)", async () => {
    go("#/system?tab=connections");
    render(<SystemPage />);
    await waitFor(() => expect(document.querySelector("#sysd-lm-proxy > #ha-proxy")).not.toBeNull());
    expect(document.querySelector("#sysd-home-assistant #ha-proxy")).toBeNull();
    fireEvent.click(tile(/^LM Studio proxy/));
    expect(openSections()).toEqual(["sysd-lm-proxy"]);
    expect(window.location.hash).toBe("#/system?tab=connections&sec=lm-proxy");
  });

  it("tiles show the state word and key value the page already knows", () => {
    act(() => setStateForTests({ health: HEALTH, host: host("darwin"), hostStatus: "ok", workers: [worker()], settings: SETTINGS, providers: [] }));
    render(<SystemPage />);
    expect(tile(/^This machine/)).toHaveTextContent(/Ready/);
    expect(tile(/^This machine/)).toHaveTextContent("macOS 27.2 · Apple M5 Max · 36 GB");
    expect(tile(/^Workers/).querySelector(".schip.ok")).toHaveTextContent("Ready");
    expect(tile(/^Workers/)).toHaveTextContent("1 worker · default This Mac");
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    expect(tile(/^Cloud AI/).querySelector(".schip.off")).toHaveTextContent("No keys");
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    expect(tile(/^Retention/)).toHaveTextContent("audio 7 d · transcripts never");
  });

  it("a tile shows a skeleton while its data loads and 'Couldn't load' when it failed", () => {
    act(() => setStateForTests({ workers: null, workersError: "boom" }));
    render(<SystemPage />);
    expect(tile(/^Workers/).querySelector(".schip.bad")).toHaveTextContent("Couldn't load");
    act(() => setStateForTests({ workersError: null }));
    expect(tile(/^Workers/).querySelector(".sysd-sk")).not.toBeNull();
  });
});

describe("#71 tile reports", () => {
  function Card({ id, report }: { id: "retention" | "api-keys"; report: TileReport | null }) {
    useTileReport(id, report);
    return <section className="card"><h2>{id}</h2></section>;
  }
  it("a section's report overrides the page's summary, null falls back, 'hidden' hides the tile", () => {
    const view = (report: TileReport | null) => (
      <TileReportProvider>
        <SectionLayout
          tab="storage"
          value="retention"
          onSelect={() => {}}
          sections={[
            { id: "retention", content: <Card id="retention" report={null} />, summary: { value: "page summary" } },
            { id: "api-keys", content: <Card id="api-keys" report={report} />, summary: { tone: "off", word: "No keys" } },
          ]}
        />
      </TileReportProvider>
    );
    const r = render(view({ tone: "ok", word: "2 active", value: "/v1 key required" }));
    const keys = () => screen.queryByRole("button", { name: /^API keys/ });
    expect(screen.getByRole("button", { name: /^Retention/ })).toHaveTextContent("page summary");
    expect(keys()!.querySelector(".schip.ok")).toHaveTextContent("2 active");
    expect(keys()).toHaveTextContent("/v1 key required");
    r.rerender(view(null));
    expect(keys()!.querySelector(".schip.off")).toHaveTextContent("No keys");
    r.rerender(view("hidden"));
    expect(keys()).toBeNull();
    // the hidden section's content stays mounted (it can report again)
    expect(screen.getByRole("heading", { name: "api-keys", hidden: true })).toBeInTheDocument();
  });
  it("is a no-op without a provider", () => {
    render(<Card id="retention" report={{ word: "x" }} />);
    expect(screen.getByRole("heading", { name: "retention" })).toBeInTheDocument();
  });
});

describe("#71-2 crumb in the top bar", () => {
  function App() {
    const route = useRoute();
    return (
      <RecorderProvider>
        <Layout page={route.page} theme="light" onToggleTheme={() => {}}>
          {route.page === "system" ? <SystemPage tab={route.tab} /> : <main className="page" id={`p-${route.page}`} />}
        </Layout>
      </RecorderProvider>
    );
  }
  const crumb = () => document.querySelector(".top .crumb")!;
  it("System / <tab> · <section>; History keeps its own crumb", async () => {
    act(() => setStateForTests({ health: HEALTH }));
    go("#/system");
    render(<App />);
    expect(crumb()).toHaveTextContent("/ Machines & models · This machine");
    fireEvent.click(tile(/^Workers/));
    expect(crumb()).toHaveTextContent("/ Machines & models · Workers");
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    expect(crumb()).toHaveTextContent("/ Storage & access · Retention");
    await act(async () => {
      window.location.hash = "#/history";
    });
    await waitFor(() => expect(crumb()).toHaveTextContent("/ all recordings"));
    expect(crumb().textContent).toBe("/ all recordings");
  });
});

describe("#71 primitives", () => {
  it("StatusChip: one word, one tone class, optional sub line", () => {
    const { container } = render(<><StatusChip tone="off" word="Off" /><StatusChip tone="ok" word="Ready" sub="model loaded" head /></>);
    expect(container.querySelector(".schip.off")).toHaveTextContent("Off");
    expect(container.querySelector(".schip.ok.hd")).toHaveTextContent("Ready");
    expect(container.querySelector(".schipw .schip-sub")).toHaveTextContent("model loaded");
    expect(container.querySelector(".st")).toBeNull();
  });
  it("Switch: role=switch, aria-checked, named by its label, the On/Off word is decorative", () => {
    const onChange = vi.fn();
    const r = render(<Switch checked={false} onChange={onChange} label="Link import" />);
    const sw = screen.getByRole("switch", { name: "Link import" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(sw).toHaveClass("lswitch");
    expect(sw).toHaveTextContent("Off");
    fireEvent.click(sw);
    expect(onChange).toHaveBeenCalledWith(true);
    r.rerender(<Switch checked onChange={onChange}>Launch at login</Switch>);
    const on = screen.getByRole("switch", { name: "Launch at login" });
    expect(on).toHaveAttribute("aria-checked", "true");
    expect(on).toHaveClass("on");
  });
  it("SysEmpty / SysError / SkeletonRows", () => {
    const retry = vi.fn();
    render(
      <>
        <SysEmpty title="No keys yet" action={<button type="button">Create key</button>}>Give each app its own key.</SysEmpty>
        <SysError onRetry={retry}>Couldn't load the workers.</SysError>
        <SkeletonRows rows={4} label="Loading workers…" />
      </>,
    );
    expect(screen.getByRole("heading", { name: "No keys yet" }).closest(".sempty")).toHaveTextContent("Give each app its own key.");
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't load the workers.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
    const sk = screen.getByText("Loading workers…").closest(".sysskel")!;
    expect(sk).toHaveAttribute("aria-busy", "true");
    expect(sk.querySelectorAll(".skrow")).toHaveLength(4);
  });
});
