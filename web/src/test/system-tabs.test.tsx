import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { HostInfo, WorkerInfo } from "../api/types";
import { hrefFor, parseHash, SYSTEM_TABS } from "../lib/router";
import { resolveSystemTab, SystemPage } from "../pages/System";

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
  // The cards load their own data on mount; nothing here should reach a real backend.
  vi.stubGlobal("fetch", vi.fn(async () => new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } })));
});

afterEach(() => {
  vi.unstubAllGlobals();
  // "loading" is the store's own initial state: "absent" would hide the This machine card from later tests.
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading" }));
});

describe("router ?tab=", () => {
  it("parses the known section ids and ignores unknown or missing values", () => {
    expect(parseHash("#/system?tab=workers").tab).toBe("workers");
    expect(parseHash("#/system?tab=docs")).toMatchObject({ page: "system", jobId: null, tab: "docs" });
    expect(parseHash("#/system?tab=storage").tab).toBe("storage");
    expect(parseHash("#/system?tab=dictionary").tab).toBe("dictionary");
    expect(parseHash("#/system?tab=text").tab).toBe("text");
    expect(parseHash("#/system?tab=machine").tab).toBe("machine");
    expect(parseHash("#/system?tab=nope").tab).toBeUndefined();
    expect(parseHash("#/system?tab=").tab).toBeUndefined();
    expect(parseHash("#/system").tab).toBeUndefined();
    // the legacy providers link stays a bare System route; the page maps it to Documents
    expect(parseHash("#/system?providers").tab).toBeUndefined();
  });

  it("builds one deep link per section and keeps the bare page link", () => {
    expect(hrefFor.system).toBe("#/system");
    expect(hrefFor.systemTab("workers")).toBe("#/system?tab=workers");
    // change 51: Dictionary sits before Wording, which keeps the id "text"
    expect(SYSTEM_TABS.map((t) => hrefFor.systemTab(t))).toEqual([
      "#/system?tab=machine",
      "#/system?tab=workers",
      "#/system?tab=docs",
      "#/system?tab=storage",
      "#/system?tab=dictionary",
      "#/system?tab=text",
    ]);
  });
});

describe("System tab precedence", () => {
  it("explicit ?tab= opens that section", () => {
    expect(resolveSystemTab(undefined, "#/system?tab=workers")).toBe("workers");
  });

  it("legacy ?providers opens Documents", () => {
    expect(resolveSystemTab(undefined, "#/system?providers")).toBe("docs");
    expect(resolveSystemTab(undefined, "#/system?providers&tab=storage")).toBe("storage");
  });

  it("bare #/system (the nav link) always opens This machine — a stale system.tab is ignored", () => {
    localStorage.setItem("system.tab", "storage");
    expect(resolveSystemTab(undefined, "#/system")).toBe("machine");
  });

  it("an unknown explicit id falls back to This machine", () => {
    expect(resolveSystemTab(undefined, "#/system?tab=bogus")).toBe("machine");
  });

  it("defaults to the first tab with nothing stored", () => {
    expect(resolveSystemTab(undefined, "#/system")).toBe("machine");
  });
});

describe("System page sections (change 32a, six tabs since change 51)", () => {
  it("renders the six approved tabs, one exposed panel and one Tab stop", () => {
    act(() =>
      setStateForTests({
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const },
      }),
    );
    render(<SystemPage />);
    expect(screen.getAllByRole("tab").map((t) => t.textContent)).toEqual([
      "This machine",
      "Workers & models",
      "Documents",
      "Storage & access",
      "Dictionary",
      "Wording",
    ]);
    expect(SYSTEM_TABS).toEqual(["machine", "workers", "docs", "storage", "dictionary", "text"]);
    expect(selected()).toHaveTextContent("This machine");
    expect(selected()).toHaveAttribute("tabindex", "0");
    expect(screen.getAllByRole("tab").filter((t) => t.getAttribute("tabindex") === "0")).toHaveLength(1);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    expect(panel()).toHaveAccessibleName("This machine");
    // the card groups landed on the approved panels
    expect(document.getElementById("stpanel-machine")).toContainElement(document.querySelector(".hmcard"));
    expect(document.getElementById("stpanel-machine")).toContainElement(document.querySelector("#h-cont")!.closest("section"));
    expect(document.getElementById("stpanel-workers")).toContainElement(document.querySelector("#workers"));
    expect(document.querySelector("#stpanel-workers #h-worker")).not.toBeNull();
    expect(document.getElementById("stpanel-docs")).toContainElement(document.querySelector("#providers"));
    expect(document.getElementById("stpanel-docs")).toContainElement(document.querySelector("#prompts"));
    expect(document.querySelector("#stpanel-storage #h-set")).not.toBeNull();
    expect(document.querySelector("#stpanel-storage .access")).not.toBeNull();
    // change 51: the vocabulary card is the Dictionary panel; Wording is the text model + clean up
    expect(document.querySelector("#stpanel-dictionary #h-voc")).not.toBeNull();
    expect(document.querySelector("#stpanel-text #h-voc")).toBeNull();
    expect(document.querySelector("#stpanel-text #h-tmodel")).not.toBeNull();
    expect(document.querySelector("#stpanel-text #h-clean")).not.toBeNull();
    // every tab's aria-controls resolves to a panel in the same order
    expect(screen.getAllByRole("tab").map((t) => t.getAttribute("aria-controls"))).toEqual([
      "stpanel-machine",
      "stpanel-workers",
      "stpanel-docs",
      "stpanel-storage",
      "stpanel-dictionary",
      "stpanel-text",
    ]);
  });

  it("clicking a tab shows its panel and rewrites the URL without re-rendering through the router", () => {
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: /^Workers & models/ }));
    expect(panel()).toHaveAttribute("id", "stpanel-workers");
    expect(selected()).toHaveTextContent("Workers & models");
    expect(window.location.hash).toBe("#/system?tab=workers");
    // owner request (29 Oct 2026): the section is no longer remembered
    expect(localStorage.getItem("system.tab")).toBeNull();
    // other panels stay mounted (their forms keep their state) but are hidden
    expect(document.getElementById("stpanel-storage")).toHaveAttribute("hidden");
    expect(screen.queryByRole("tabpanel", { name: "Storage & access" })).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "This machine" }));
    expect(window.location.hash).toBe("#/system");
  });

  it("a plain visit opens This machine — a stale system.tab is ignored, and tab clicks are not remembered", () => {
    localStorage.setItem("system.tab", "docs");
    const first = render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    first.unmount();
    go("#/system");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
  });

  it("opens Documents from the legacy ?providers link and normalises the URL", () => {
    go("#/system?providers");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-docs");
    expect(window.location.hash).toBe("#/system?tab=docs");
  });

  it("opens Workers & models from the deep link used by 'Download … first' and Compare", () => {
    go(hrefFor.systemTab("workers"));
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-workers");
    expect(window.location.hash).toBe("#/system?tab=workers");
  });

  it("opens Dictionary from its new deep link", () => {
    go(hrefFor.systemTab("dictionary"));
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-dictionary");
    expect(panel()).toHaveAccessibleName("Dictionary");
    expect(selected()).toHaveTextContent("Dictionary");
    expect(window.location.hash).toBe("#/system?tab=dictionary");
  });

  it("keeps #/system?tab=text on Wording, so old bookmarks still reach the text model", () => {
    go("#/system?tab=text");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(panel()).toHaveAccessibleName("Wording");
    expect(selected()).toHaveTextContent("Wording");
    // a valid id, so the URL is left exactly as it was (no rewrite, no "This machine" fallback)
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

  it("follows a System link followed while the page is already open", async () => {
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    await act(async () => {
      window.location.hash = "#/system?providers";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-docs"));
    expect(window.location.hash).toBe("#/system?tab=docs");
    // already on Documents: the legacy URL is still tidied, without changing the panel
    await act(async () => {
      window.location.hash = "#/system?providers=1";
    });
    await waitFor(() => expect(window.location.hash).toBe("#/system?tab=docs"));
    expect(panel()).toHaveAttribute("id", "stpanel-docs");
  });

  it("the sidebar's bare #/system link, followed from another section, goes back to This machine", async () => {
    go("#/system?tab=docs");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-docs");
    // Owner request (29 Oct 2026): the nav link always lands on This machine; the URL stays the bare one.
    await act(async () => {
      window.location.hash = "#/system";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-machine"));
    expect(selected()).toHaveTextContent("This machine");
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
    document.documentElement.scrollTop = 300; // the phone scrolls the window instead
    fireEvent.click(screen.getByRole("tab", { name: "Documents" }));
    expect(main.scrollTop).toBe(0);
    expect(document.documentElement.scrollTop).toBe(0);
    main.scrollTop = 640;
    fireEvent.click(screen.getByRole("tab", { name: "Documents" }));
    expect(main.scrollTop).toBe(0);
  });

  it("keeps a half-edited retention form when you leave the Storage section and come back", () => {
    act(() =>
      setStateForTests({
        settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "auto" as const },
      }),
    );
    render(<SystemPage />);
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    const audio = screen.getByLabelText("Audio");
    fireEvent.change(audio, { target: { value: "9" } });
    expect(audio).toHaveValue(9);
    fireEvent.click(screen.getByRole("tab", { name: "Documents" }));
    expect(panel()).toHaveAttribute("id", "stpanel-docs");
    expect(screen.queryByRole("tabpanel", { name: "Storage & access" })).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    // The panels only hide, never unmount, so the unsaved edit is still there.
    expect(screen.getByLabelText("Audio")).toBe(audio);
    expect(screen.getByLabelText("Audio")).toHaveValue(9);
  });

  it("falls back to This machine for an unknown ?tab= and rewrites the URL", () => {
    go("#/system?tab=bogus");
    render(<SystemPage />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    expect(window.location.hash).toBe("#/system");
  });

  it("moves selection and focus with ←/→ (wrapping) and Home/End", () => {
    render(<SystemPage />);
    screen.getByRole("tab", { name: "This machine" }).focus();

    fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
    expect(selected()).toHaveTextContent("Workers & models");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: /^Workers & models/ }));

    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" }); // wraps to the last tab
    expect(selected()).toHaveTextContent("Wording");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: "Wording" }));

    fireEvent.keyDown(document.activeElement!, { key: "Home" });
    expect(selected()).toHaveTextContent("This machine");

    fireEvent.keyDown(document.activeElement!, { key: "End" });
    expect(selected()).toHaveTextContent("Wording");
    expect(panel()).toHaveAttribute("id", "stpanel-text");

    // change 51: the new Dictionary pill sits just before Wording in the roving order
    fireEvent.keyDown(document.activeElement!, { key: "ArrowLeft" });
    expect(selected()).toHaveTextContent("Dictionary");
    expect(document.activeElement).toBe(screen.getByRole("tab", { name: /^Dictionary/ }));
    expect(panel()).toHaveAttribute("id", "stpanel-dictionary");
  });

  it("shows the worker-row count on the Workers & models chip", () => {
    act(() => setStateForTests({ workers: [worker()] }));
    render(<SystemPage />);
    const tab = screen.getByRole("tab", { name: "Workers & models, 1" });
    expect(tab).toHaveTextContent("Workers & models");
    expect(within(tab).getByText("1")).toHaveClass("stcnt");
  });

  it("renders no chip when there are no worker rows", () => {
    act(() => setStateForTests({ workers: [] }));
    render(<SystemPage />);
    expect(screen.getByRole("tab", { name: "Workers & models" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Workers & models" }).querySelector(".stcnt")).toBeNull();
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
    expect(screen.getByRole("tab", { name: "Workers & models, 1" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: /^Workers & models/ }));
    const list = document.getElementById("workers") as HTMLElement;
    expect(within(list).getByText("RTX 4070")).toBeInTheDocument();
    expect(within(list).queryByText("This Mac")).toBeNull();
  });
});
