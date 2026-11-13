import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { HostInfo, WorkerInfo } from "../api/types";
import { hrefFor, parseHash, SYSTEM_TABS } from "../lib/router";
import { parseSystemUrl } from "../lib/systemSections";
import { SystemPage } from "../pages/System";

const worker = (o: Partial<WorkerInfo> = {}): WorkerInfo => ({
  id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: null,
  model: null, is_default: true, enabled: true, builtin: true, status: "ready", device: null, model_line: null,
  latency_ms: 1, last_seen_at: null, ...o,
});

/** A Linux laptop: the builtin MLX worker does not exist there (the helper is online, so no setup banner). */
const linuxHost = {
  platform: "linux", os: "Linux", chip: "AMD Ryzen 9", memory_bytes: 32e9,
  helper: { online: true, last_seen: null }, lmstudio: { found: false, path: null }, models: [], existing_env: null,
  gpu: { vendor: "nvidia", name: "RTX 4070", docker_gpu: true }, mode: "app-only",
  worker: { state: "not_set_up", detail: "app-only mode", worker_id: null }, action: null,
} as unknown as HostInfo;

/** Set the hash without firing hashchange (jsdom navigation is asynchronous). */
const go = (hash: string) => window.history.replaceState(null, "", hash);
const selected = () => screen.getByRole("tab", { selected: true });
const panel = () => screen.getByRole("tabpanel"); // hidden panels are not exposed

beforeEach(() => {
  localStorage.clear();
  go("#/");
  // The cards load their own data on mount; nothing here should reach a real backend. `/api/host` answers a host the
  // helper hasn't named yet (#71: an app without the host API hides the This machine tile and lands on Workers).
  const res = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
  const unknownHost = { ...linuxHost, platform: "unknown", os: null, gpu: null, mode: "full" };
  vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => (String(u).startsWith("/api/host") ? res(unknownHost) : res([]))));
});

afterEach(() => {
  vi.unstubAllGlobals();
  // "loading" is the store's own initial state: "absent" would hide the This machine card from later tests.
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading" }));
});

describe("router ?tab= (#56m option A: five tabs; #71: the retired ids are section aliases)", () => {
  it("parses the tab ids, maps workers/docs/models to their tab + section, ignores unknown values", () => {
    expect(parseHash("#/system?tab=machine").tab).toBe("machine");
    expect(parseHash("#/system?tab=workers")).toMatchObject({ page: "system", tab: "machine", sec: "workers" });
    expect(parseHash("#/system?tab=docs")).toMatchObject({ page: "system", jobId: null, tab: "text", sec: "documents" });
    expect(parseHash("#/system?tab=models")).toMatchObject({ page: "system", tab: "machine", sec: "models" });
    expect(parseHash("#/system?tab=storage&sec=api-keys")).toMatchObject({ tab: "storage", sec: "api-keys" });
    expect(parseHash("#/system?tab=storage").tab).toBe("storage");
    expect(parseHash("#/system?tab=dictionary").tab).toBe("dictionary");
    expect(parseHash("#/system?tab=text").tab).toBe("text");
    expect(parseHash("#/system?tab=connections").tab).toBe("connections");
    expect(parseHash("#/system?tab=nope").tab).toBeUndefined();
    expect(parseHash("#/system?tab=").tab).toBeUndefined();
    expect(parseHash("#/system").tab).toBeUndefined();
    expect(parseHash("#/system?providers")).toMatchObject({ tab: "text", sec: "documents" });
  });

  it("builds one deep link per tab and keeps the bare page link", () => {
    expect(hrefFor.system).toBe("#/system");
    expect(hrefFor.systemTab("workers")).toBe("#/system?tab=workers");
    expect(SYSTEM_TABS.map((t) => hrefFor.systemTab(t))).toEqual([
      "#/system?tab=machine",
      "#/system?tab=dictionary",
      "#/system?tab=text",
      "#/system?tab=storage",
      "#/system?tab=connections",
    ]);
  });
});

describe("System tab precedence (#71: parseSystemUrl)", () => {
  it("explicit ?tab= opens that tab; a retired id opens its section", () => {
    expect(parseSystemUrl("#/system?tab=connections")).toEqual({ tab: "connections", sec: "home-assistant" });
    expect(parseSystemUrl("#/system?tab=workers")).toEqual({ tab: "machine", sec: "workers" });
    expect(parseSystemUrl("#/system?tab=docs")).toEqual({ tab: "text", sec: "documents" });
    expect(parseSystemUrl("#/system?tab=machine")).toEqual({ tab: "machine", sec: "this-machine" });
  });

  it("legacy ?providers opens Text & documents at Documents", () => {
    expect(parseSystemUrl("#/system?providers")).toEqual({ tab: "text", sec: "documents" });
    expect(parseSystemUrl("#/system?providers&tab=storage")).toEqual({ tab: "storage", sec: "retention" });
  });

  it("bare #/system (the nav link) always opens the first tab — a stale system.tab is ignored", () => {
    localStorage.setItem("system.tab", "storage");
    expect(parseSystemUrl("#/system")).toEqual({ tab: "machine", sec: "this-machine" });
  });

  it("an unknown explicit id falls back to the first tab", () => {
    expect(parseSystemUrl("#/system?tab=bogus")).toEqual({ tab: "machine", sec: "this-machine" });
  });
});

describe("System page sections (#56m option A, five tabs)", () => {
  it("renders the five approved tabs, one exposed panel, one Tab stop and the section headings", () => {
    act(() =>
      setStateForTests({
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const },
      }),
    );
    render(<SystemPage />);
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual([
      "Machines & models",
      "Dictionary",
      "Text & documents",
      "Storage & access",
      "Connections",
    ]);
    expect(SYSTEM_TABS).toEqual(["machine", "dictionary", "text", "storage", "connections"]);
    expect(selected()).toHaveTextContent("Machines & models");
    expect(selected()).toHaveAttribute("tabindex", "0");
    expect(screen.getAllByRole("tab").filter((t) => t.getAttribute("tabindex") === "0")).toHaveLength(1);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    expect(panel()).toHaveAccessibleName("Machines & models");
    // #71 d: Machines & models = tiles This machine + Workers & models groups; every card stays mounted
    const m = document.getElementById("stpanel-machine")!;
    expect(m.querySelectorAll(".syssec")).toHaveLength(0);
    expect([...m.querySelectorAll(".sysd-g")].map((h) => h.textContent)).toEqual(["This machine", "Workers & models"]);
    expect([...m.querySelectorAll(".sysd-t .sysd-tn")].map((t) => t.textContent)).toEqual(["This machine", "Assistant", "Workers", "Models", "Voices"]);
    expect(m).toContainElement(document.querySelector(".hmcard"));
    // #71-4: no Containers card (one App line in This machine); #71-5: no Worker card
    expect(document.querySelector("#h-cont")).toBeNull();
    expect(document.querySelector(".hmcard .hmapp")).toHaveTextContent(/^App/);
    expect(document.querySelector("#workers")!.closest(".sysd-sec")).toHaveAttribute("id", "sysd-workers");
    expect(document.querySelector("#h-worker")).toBeNull();
    expect(document.querySelector("#models")!.closest(".sysd-sec")).toHaveAttribute("id", "sysd-models");
    expect(document.querySelector("#voices")!.closest(".sysd-sec")).toHaveAttribute("id", "sysd-voices");
    expect(document.getElementById("sysd-workers")).toHaveAttribute("hidden");
    expect(document.getElementById("sysd-this-machine")).not.toHaveAttribute("hidden");
    // Text & documents = Wording (Text model) + Documents (Documents, Prompts)
    const t = document.getElementById("stpanel-text")!;
    expect([...t.querySelectorAll(".sysd-g")].map((h) => h.textContent)).toEqual(["Wording", "Cloud", "Documents"]);
    expect(document.querySelector("#providers")!.closest(".sysd-sec")).toHaveAttribute("id", "sysd-documents");
    expect(document.querySelector("#prompts")!.closest(".sysd-sec")).toHaveAttribute("id", "sysd-prompts");
    expect(document.querySelector("#stpanel-text #sysd-text-model #h-tmodel")).not.toBeNull();
    // #71-9: the Clean up card is the Text model's footer line now
    expect(document.querySelector("#h-clean")).toBeNull();
    // #71-8: Storage & access = Retention · Transcription defaults · Access password · API keys, one card each
    expect(document.querySelector("#stpanel-storage #sysd-retention #h-set")).not.toBeNull();
    expect(document.querySelector("#stpanel-storage #sysd-transcription #h-trans")).not.toBeNull();
    expect(document.querySelector("#stpanel-storage #sysd-access .access #h-access")).not.toBeNull();
    expect(document.querySelector("#stpanel-dictionary #h-voc")).not.toBeNull();
    expect(document.querySelector("#stpanel-text #h-voc")).toBeNull();
    // single-group tabs have no group label
    expect(document.querySelector("#stpanel-dictionary .sysd-g")).toBeNull();
    expect(document.querySelector("#stpanel-connections .sysd-g")).toBeNull();
    expect(document.querySelector("#stpanel-storage .sysd-g")).toBeNull();
    expect(screen.getAllByRole("tab").map((x) => x.getAttribute("aria-controls"))).toEqual([
      "stpanel-machine",
      "stpanel-dictionary",
      "stpanel-text",
      "stpanel-storage",
      "stpanel-connections",
    ]);
  });

  it("clicking a tab shows its panel and rewrites the URL without re-rendering through the router", () => {
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(window.location.hash).toBe("#/system?tab=text");
    expect(localStorage.getItem("system.tab")).toBeNull();
    expect(document.getElementById("stpanel-storage")).toHaveAttribute("hidden");
    fireEvent.click(screen.getByRole("tab", { name: "Connections" }));
    expect(panel()).toHaveAttribute("id", "stpanel-connections");
    expect(window.location.hash).toBe("#/system?tab=connections");
    fireEvent.click(screen.getByRole("tab", { name: /^Machines & models/ }));
    expect(window.location.hash).toBe("#/system");
  });

  it("a plain visit opens the first tab — a stale system.tab is ignored, and tab clicks are not remembered", () => {
    localStorage.setItem("system.tab", "docs");
    const first = render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    first.unmount();
    go("#/system");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
  });

  it("opens Text & documents from the legacy ?providers link and normalises the URL", () => {
    go("#/system?providers");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(window.location.hash).toBe("#/system?tab=text&sec=documents");
    expect(document.getElementById("sysd-documents")).not.toHaveAttribute("hidden");
  });

  it("?tab=workers opens Machines & models on its Workers section (no scroll jump any more)", () => {
    go(hrefFor.systemTab("workers"));
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    expect(window.location.hash).toBe("#/system?tab=machine&sec=workers");
    expect(screen.getByRole("button", { name: /^Workers/ })).toHaveAttribute("aria-current", "true");
    expect(document.getElementById("sysd-workers")).not.toHaveAttribute("hidden");
  });

  it("?tab=docs opens the Documents section inside Text & documents", () => {
    go("#/system?tab=docs");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(window.location.hash).toBe("#/system?tab=text&sec=documents");
    expect(document.getElementById("sysd-documents")).not.toHaveAttribute("hidden");
    expect(document.getElementById("sysd-text-model")).toHaveAttribute("hidden");
  });

  it("opens Dictionary and Connections from their deep links", () => {
    go(hrefFor.systemTab("dictionary"));
    const r = render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-dictionary");
    expect(panel()).toHaveAccessibleName("Dictionary");
    expect(window.location.hash).toBe("#/system?tab=dictionary");
    r.unmount();
    go("#/system?tab=connections");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-connections");
    expect(selected()).toHaveTextContent("Connections");
  });

  it("keeps #/system?tab=text on Text & documents, so old bookmarks still reach the text model", () => {
    go("#/system?tab=text");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(selected()).toHaveTextContent("Text & documents");
    expect(window.location.hash).toBe("#/system?tab=text");
  });

  it("follows a Dictionary deep link while the page is already open", async () => {
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    await act(async () => {
      window.location.hash = "#/system?tab=dictionary";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-dictionary"));
  });

  it("follows a legacy link while the page is already open", async () => {
    render(<SystemPage />);
    await act(async () => {
      window.location.hash = "#/system?providers";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-text"));
    expect(window.location.hash).toBe("#/system?tab=text&sec=documents");
    await act(async () => {
      window.location.hash = "#/system?tab=workers";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-machine"));
    expect(window.location.hash).toBe("#/system?tab=machine&sec=workers");
  });

  it("the sidebar's bare #/system link, followed from another tab, goes back to the first tab", async () => {
    go("#/system?tab=storage");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-storage");
    await act(async () => {
      window.location.hash = "#/system";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-machine"));
    expect(window.location.hash).toBe("#/system");
  });

  it("every tab click returns the page scroller to the top — the open tab included", () => {
    render(
      <div className="main">
        <SystemPage />
      </div>,
    );
    const main = document.querySelector<HTMLElement>(".main")!;
    main.scrollTop = 640;
    document.documentElement.scrollTop = 300;
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    expect(main.scrollTop).toBe(0);
    expect(document.documentElement.scrollTop).toBe(0);
    main.scrollTop = 640;
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    expect(main.scrollTop).toBe(0);
  });

  it("keeps a half-edited retention form when you leave the Storage tab and come back", () => {
    act(() =>
      setStateForTests({
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const },
      }),
    );
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    const audio = screen.getByLabelText("Audio");
    fireEvent.change(audio, { target: { value: "9" } });
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    expect(screen.queryByRole("tabpanel", { name: "Storage & access" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    expect(screen.getByLabelText("Audio")).toBe(audio);
    expect(screen.getByLabelText("Audio")).toHaveValue(9);
  });

  it("#71: keeps the half-edited retention form across a tile switch inside Storage & access", () => {
    act(() =>
      setStateForTests({
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const },
      }),
    );
    go("#/system?tab=storage");
    render(<SystemPage />);
    const audio = screen.getByLabelText("Audio");
    fireEvent.change(audio, { target: { value: "9" } });
    fireEvent.click(screen.getByRole("button", { name: /^API keys/ }));
    expect(document.getElementById("sysd-retention")).toHaveAttribute("hidden");
    expect(window.location.hash).toBe("#/system?tab=storage&sec=api-keys");
    fireEvent.click(screen.getByRole("button", { name: /^Retention/ }));
    expect(screen.getByLabelText("Audio")).toBe(audio);
    expect(screen.getByLabelText("Audio")).toHaveValue(9);
  });

  it("falls back to the first tab for an unknown ?tab= and rewrites the URL", () => {
    go("#/system?tab=bogus");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    expect(window.location.hash).toBe("#/system");
  });

  it("moves selection and focus with ←/→ (wrapping) and Home/End", () => {
    render(<SystemPage />);
    screen.getByRole("tab", { name: /^Machines & models/ }).focus();
    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    expect(selected()).toHaveTextContent("Dictionary");
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" }); // wraps to the last tab
    expect(selected()).toHaveTextContent("Connections");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Connections" }));
    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    expect(selected()).toHaveTextContent("Machines & models");
    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(panel()).toHaveAttribute("id", "stpanel-connections");
  });

  it("shows the worker-row count on the Machines & models chip", () => {
    act(() => setStateForTests({ workers: [worker()] }));
    render(<SystemPage />);
    const tab = screen.getByRole("tab", { name: "Machines & models, 1" });
    expect(within(tab).getByText("1")).toHaveClass("stcnt");
  });

  it("renders no chip when there are no worker rows", () => {
    act(() => setStateForTests({ workers: [] }));
    render(<SystemPage />);
    expect(screen.getByRole("tab", { name: "Machines & models" }).querySelector(".stcnt")).toBeNull();
  });

  it("counts exactly the rows the Workers card lists (the Mac-only builtin row is hidden on Linux)", () => {
    act(() =>
      setStateForTests({
        workers: [worker(), worker({ id: "wk_cuda", name: "RTX 4070", builtin: false, is_default: true })],
        host: linuxHost,
        hostStatus: "ok",
      }),
    );
    render(<SystemPage />);
    expect(screen.getByRole("tab", { name: "Machines & models, 1" })).toBeInTheDocument();
    const list = document.getElementById("workers") as HTMLElement;
    expect(within(list).getByText("RTX 4070")).toBeInTheDocument();
    expect(within(list).queryByText("This Mac")).toBeNull();
  });
});
