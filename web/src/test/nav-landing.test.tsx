import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { Health } from "../api/types";
import { Layout } from "../components/Shell";
import { RecorderProvider } from "../lib/RecorderContext";
import { useRoute } from "../lib/router";
import { SystemPage } from "../pages/System";

/**
 * Owner request (29 Oct 2026): "clicking on System tab should always land me on This machine page, also clicking
 * on each page selector should auto scroll to the top of the page". The real Layout (sidebar + phone tab bar) and
 * the real router are mounted, like App does, without App's store start-up (no SSE or polling in a unit test).
 */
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

/** Sample data only. */
const HEALTH = {
  worker: { online: true, device: "cuda", runtime: "faster-whisper", model: "large-v3-turbo", loaded_model: null, model_loaded: false },
  app: { uptime_sec: 60 },
  queue: { waiting: 0 },
  limits: { max_upload_mb: 5000 },
} as unknown as Health;

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const panel = () => screen.getByRole("tabpanel");
const pages = () => screen.getByRole("navigation", { name: "Pages" });
const compact = () => screen.getByRole("navigation", { name: "Pages (compact)" });

/** jsdom does not follow a link's hash on click; this is what the browser does after our onClick ran. */
async function follow(link: HTMLElement) {
  await act(async () => {
    const ok = fireEvent.click(link);
    if (ok) window.location.hash = link.getAttribute("href")!;
  });
}

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/");
  // Nothing reaches a real backend: the cards' own loads get an empty list; `/api/host` a host not named yet
  // (#71: without the host API the This machine tile is hidden and System lands on Workers).
  const host = { helper: { online: true, last_seen: null }, platform: "unknown", os: null, chip: null, memory_bytes: null, lmstudio: { found: false, path: null },
    models: [], existing_env: null, gpu: null, mode: "full", worker: { state: "not_set_up", detail: null, worker_id: null }, action: null };
  vi.stubGlobal("fetch", vi.fn(async (u: RequestInfo | URL) => json(String(u).startsWith("/api/host") ? host : [])));
  act(() => setStateForTests({ health: HEALTH }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  act(() => setStateForTests({ workers: null, host: null, hostStatus: "loading", health: null }));
});

describe("System nav link lands on This machine", () => {
  it("opens This machine from another page — a stale system.tab is ignored", async () => {
    localStorage.setItem("system.tab", "storage");
    window.history.replaceState(null, "", "#/history");
    render(<App />);
    await follow(within(pages()).getByRole("link", { name: "System" }));
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-machine"));
    expect(screen.getByRole("tab", { selected: true })).toHaveTextContent("Machines & models");
  });

  it("goes back to This machine when clicked while another System section is open (phone tab bar too)", async () => {
    window.history.replaceState(null, "", "#/system?tab=docs");
    render(<App />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    await follow(within(compact()).getByRole("link", { name: "System" }));
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-machine"));
    expect(window.location.hash).toBe("#/system");
  });

  it("an explicit ?tab=text deep link still lands on Text & documents (#56m)", async () => {
    window.history.replaceState(null, "", "#/system?tab=text");
    render(<App />);
    expect(panel()).toHaveAttribute("id", "stpanel-text");
    expect(screen.getByRole("tab", { selected: true })).toHaveTextContent("Text & documents");
    expect(window.location.hash).toBe("#/system?tab=text");
  });

  it("an in-app link to a section, followed while System is open, opens that section", async () => {
    window.history.replaceState(null, "", "#/system");
    render(<App />);
    expect(panel()).toHaveAttribute("id", "stpanel-machine");
    await act(async () => {
      window.location.hash = "#/system?tab=text";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-text"));
  });
});

describe("page selectors scroll to the top", () => {
  it("every sidebar and phone nav link resets the page scroller, the current page included", async () => {
    render(<App />);
    const main = document.querySelector<HTMLElement>(".main")!;
    for (const nav of [pages, compact]) {
      for (const name of ["Transcribe", "History", "Dictation", "System", "API"]) {
        main.scrollTop = 900;
        document.documentElement.scrollTop = 400; // the phone layout scrolls the window
        await follow(within(nav()).getByRole("link", { name }));
        expect(main.scrollTop, `${name}`).toBe(0);
        expect(document.documentElement.scrollTop, `${name}`).toBe(0);
      }
    }
  });

  it("a Cmd/Ctrl/Shift/Alt-click or middle click (opens elsewhere) leaves the current page where it was", async () => {
    window.history.replaceState(null, "", "#/system");
    render(<App />);
    const main = document.querySelector<HTMLElement>(".main")!;
    const history = within(pages()).getByRole("link", { name: "History" });
    for (const mod of [{ metaKey: true }, { ctrlKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
      main.scrollTop = 900;
      document.documentElement.scrollTop = 400;
      fireEvent.click(history, mod);
      expect(main.scrollTop, JSON.stringify(mod)).toBe(900);
      expect(document.documentElement.scrollTop, JSON.stringify(mod)).toBe(400);
    }
    expect(window.location.hash).toBe("#/system");
  });

  it("the brand (home) link resets it too", async () => {
    window.history.replaceState(null, "", "#/system");
    render(<App />);
    const main = document.querySelector<HTMLElement>(".main")!;
    main.scrollTop = 900;
    await follow(screen.getByRole("link", { name: /Whisper ASR — home/ }));
    expect(main.scrollTop).toBe(0);
  });
});

describe("QA additions (owner request, 29 Oct 2026)", () => {
  it("a keyboard tab move (ArrowRight) on System also lands at the top", async () => {
    window.history.replaceState(null, "", "#/system");
    render(<App />);
    const main = document.querySelector<HTMLElement>(".main")!;
    main.scrollTop = 800;
    document.documentElement.scrollTop = 300;
    const tab = screen.getByRole("tab", { selected: true });
    await act(async () => {
      tab.focus();
      fireEvent.keyDown(tab, { key: "ArrowRight" });
    });
    expect(screen.getByRole("tab", { selected: true })).not.toHaveTextContent("Machines & models");
    expect(main.scrollTop).toBe(0);
    expect(document.documentElement.scrollTop).toBe(0);
  });

  it("Back to a System entry that carried ?tab= reopens that section, not This machine", async () => {
    window.history.replaceState(null, "", "#/system");
    render(<App />);
    fireEvent.click(screen.getByRole("tab", { name: "Text & documents" }));
    expect(window.location.hash).toBe("#/system?tab=text");
    await follow(within(pages()).getByRole("link", { name: "History" }));
    await waitFor(() => expect(screen.queryByRole("tabpanel")).toBeNull());
    // what the browser's Back does: the replaced entry is #/system?tab=text
    await act(async () => {
      window.location.hash = "#/system?tab=text";
    });
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-text"));
  });

  it("the System nav link never writes the old remembered key", async () => {
    window.history.replaceState(null, "", "#/history");
    render(<App />);
    await follow(within(pages()).getByRole("link", { name: "System" }));
    fireEvent.click(screen.getByRole("tab", { name: "Storage & access" }));
    await follow(within(compact()).getByRole("link", { name: "System" }));
    await waitFor(() => expect(panel()).toHaveAttribute("id", "stpanel-machine"));
    expect(localStorage.getItem("system.tab")).toBeNull();
  });
});
