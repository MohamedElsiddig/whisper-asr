import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import type { Health, JobDetail, Settings } from "../api/types";
import { setStateForTests } from "../api/store";
import { RecorderProvider } from "../lib/RecorderContext";
import { JobPage } from "../pages/Job";
import { TranscribePage } from "../pages/Transcribe";
import { useRoute, type JobTab } from "../lib/router";

/**
 * Change 52 (approved 2026-10-27), the structure itself:
 *  52a navigation · 52c the transcript hub · 52d simpler Transcribe · 52f the phone rules.
 * Every assertion here is about what the owner sees, not about internals; the pixel checks (no sideways
 * scroll at 390, 40 px targets) are measured in the browser pass — the CSS invariants are pinned here.
 */

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Sample data only. */
const job = (o: Partial<JobDetail> = {}): JobDetail =>
  ({
    id: "j1",
    filename: "Weekly sync.m4a",
    status: "done",
    audio_sec: 1574,
    language: "en",
    language_req: "auto",
    language_source: "detected",
    audio_available: false,
    segment_count: 2,
    created_at: new Date(2026, 9, 26, 14, 2).toISOString(),
    finished_at: new Date().toISOString(),
    processing_sec: 100,
    speed_x: 15.5,
    channels: 1,
    model: "turbo",
    segments: [
      { idx: 0, start: 0, end: 4, text: "Okay so before we start." },
      { idx: 1, start: 800, end: 820, text: "The budget for Q4 is approved." },
    ],
    documents: { status: "none", error: null, files: [] },
    ...o,
  }) as JobDetail;

const HEALTH = {
  worker: { online: true, device: "cuda", runtime: "faster-whisper", model: "large-v3-turbo", loaded_model: "large-v3-turbo", model_loaded: true },
  app: { uptime_sec: 3600 },
  queue: { waiting: 0 },
  limits: { max_upload_mb: 5000 },
} as unknown as Health;
const SETTINGS = { final_model: "turbo", import_enabled: true } as unknown as Settings;

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;
function stub(handler: Handler = () => json({})) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => handler(String(input), init));
  vi.stubGlobal("fetch", f);
  return f;
}

beforeEach(() => {
  localStorage.clear();
  window.history.replaceState(null, "", "#/job/j1");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** The hub as the app mounts it: the tab comes from the route, so a tab click is a real URL change. */
function Hub({ tab }: { tab?: JobTab }) {
  const route = useRoute();
  return <JobPage jobId="j1" tab={route.jobTab ?? tab ?? "transcript"} at={route.t} />;
}

const mount = (tab: JobTab = "transcript", j = job()) => {
  act(() => setStateForTests({ details: { j1: j }, jobs: [], jobsLoaded: true, health: HEALTH, settings: SETTINGS, stats: null }));
  window.history.replaceState(null, "", `#/job/j1${tab === "transcript" ? "" : `?tab=${tab}`}`);
  return render(
    <RecorderProvider>
      <Hub />
    </RecorderProvider>,
  );
};

const tabs = () => screen.getByRole("tablist");

describe("52c: the transcript hub", () => {
  it("a tab click returns the page scroller to the top (owner request, 29 Oct 2026)", async () => {
    stub((url) => (url === "/api/jobs/j1" ? json(job()) : url.includes("/variants") ? json({ variants: [] }) : json({})));
    mount();
    const scroller = document.createElement("div");
    scroller.className = "main";
    document.body.appendChild(scroller);
    try {
      scroller.scrollTop = 700;
      document.documentElement.scrollTop = 300;
      await act(async () => {
        fireEvent.click(within(tabs()).getByRole("tab", { name: "AI Summary" }));
      });
      expect(scroller.scrollTop).toBe(0);
      expect(document.documentElement.scrollTop).toBe(0);
      await waitFor(() => expect(window.location.hash).toBe("#/job/j1?tab=summary"));
    } finally {
      scroller.remove();
    }
  });

  it("arrow keys end at the same place as a click: the top, with focus moved without scrolling", async () => {
    stub((url) => (url === "/api/jobs/j1" ? json(job()) : url.includes("/variants") ? json({ variants: [] }) : json({})));
    mount();
    const scroller = document.createElement("div");
    scroller.className = "main";
    document.body.appendChild(scroller);
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    try {
      within(tabs()).getByRole("tab", { name: "Transcript" }).focus();
      focus.mockClear();
      scroller.scrollTop = 700;
      document.documentElement.scrollTop = 300;
      await act(async () => {
        fireEvent.keyDown(document.activeElement!, { key: "ArrowRight" });
      });
      expect(scroller.scrollTop).toBe(0);
      expect(document.documentElement.scrollTop).toBe(0);
      expect(focus).toHaveBeenCalledWith({ preventScroll: true });
      expect(document.activeElement).toBe(within(tabs()).getByRole("tab", { name: "AI Summary" }));
    } finally {
      focus.mockRestore();
      scroller.remove();
    }
  });

  it("a click on the already-open tab also returns the page scroller to the top", async () => {
    stub((url) => (url === "/api/jobs/j1" ? json(job()) : json({})));
    mount("summary");
    const scroller = document.createElement("div");
    scroller.className = "main";
    document.body.appendChild(scroller);
    try {
      scroller.scrollTop = 700;
      document.documentElement.scrollTop = 300;
      await act(async () => {
        fireEvent.click(within(tabs()).getByRole("tab", { name: "AI Summary" }));
      });
      expect(scroller.scrollTop).toBe(0);
      expect(document.documentElement.scrollTop).toBe(0);
      expect(window.location.hash).toBe("#/job/j1?tab=summary");
    } finally {
      scroller.remove();
    }
  });

  it("keeps the KPI cards and the runtime line, then the job header and the four tabs", () => {
    stub();
    const { container } = mount();
    // Owner modification: f2 was REJECTED — the dashboard is never collapsed or removed, any page, any width.
    expect(container.querySelector(".kpis")).not.toBeNull();
    expect(within(container.querySelector(".kpis") as HTMLElement).getByText("Status")).toBeInTheDocument();
    expect(within(container.querySelector(".kpis") as HTMLElement).getByText("Throughput")).toBeInTheDocument();
    expect(within(container.querySelector(".kpis") as HTMLElement).getByText("Audio processed")).toBeInTheDocument();
    expect(container.querySelector(".runtime")).not.toBeNull();
    expect(container.querySelector(".jh .fn")).toHaveTextContent("Weekly sync.m4a");
    expect(within(tabs()).getAllByRole("tab").map((t) => t.textContent)).toEqual(["Transcript", "AI Summary", "Compare models", "Clean up"]);
    // P4/P5 tabs appear only when their phase ships — never as disabled placeholders
    expect(within(tabs()).queryByRole("tab", { name: /Speakers/ })).toBeNull();
    expect(within(tabs()).queryByRole("tab", { name: /Action items/ })).toBeNull();
    expect(within(tabs()).getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  });

  it("the toolbar lost Compare models ▾ and Clean up transcript, and the TEXT label", () => {
    stub();
    const { container } = mount();
    const tb = screen.getByRole("toolbar", { name: "Transcript actions" });
    expect(within(tb).queryByRole("button", { name: /Compare models/ })).toBeNull();
    expect(within(tb).queryByRole("button", { name: "Clean up transcript" })).toBeNull();
    expect(tb.querySelector(".tlab")?.textContent ?? "").not.toMatch(/^Text$/);
    // the Text group itself stays: the per-run model picker lives there
    expect(within(tb).getByRole("group", { name: "Text" })).toBeInTheDocument();
    expect(container.querySelector(".jh")!.textContent).toContain("Upload another");
  });

  it("arrow keys move between tabs (one Tab stop, selection follows focus) and the URL follows", async () => {
    // End now lands on Clean up (P9: AI Summary moved next to Your notes), whose panel reads the job and its runs.
    stub((url) => (url === "/api/jobs/j1" ? json(job()) : url.includes("/cleanup") ? json({ runs: [], runs_total: 0 }) : json({})));
    mount();
    const transcript = within(tabs()).getByRole("tab", { name: "Transcript" });
    transcript.focus();
    fireEvent.keyDown(tabs(), { key: "ArrowRight" });
    expect(window.location.hash).toBe("#/job/j1?tab=summary");
    // the route change re-renders the hub, so the selected tab follows focus
    await waitFor(() => expect(within(tabs()).getByRole("tab", { name: "AI Summary" })).toHaveAttribute("aria-selected", "true"));
    expect(within(tabs()).getByRole("tab", { name: "AI Summary" })).toHaveFocus();
    fireEvent.keyDown(tabs(), { key: "End" });
    await waitFor(() => expect(window.location.hash).toBe("#/job/j1?tab=cleanup"));
    await waitFor(() => expect(within(tabs()).getByRole("tab", { name: "Clean up" })).toHaveAttribute("aria-selected", "true"));
    fireEvent.keyDown(tabs(), { key: "ArrowRight" });
    // wraps to the first tab
    await waitFor(() => expect(within(tabs()).getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true"));
    expect(window.location.hash).toBe("#/job/j1?tab=transcript");
  });

  it("a tab is a deep link: ?tab=summary opens the panel with a roving tabindex", () => {
    stub();
    mount("summary");
    expect(within(tabs()).getByRole("tab", { name: "AI Summary" })).toHaveAttribute("aria-selected", "true");
    expect(within(tabs()).getByRole("tab", { name: "AI Summary" })).toHaveAttribute("tabindex", "0");
    expect(within(tabs()).getByRole("tab", { name: "Transcript" })).toHaveAttribute("tabindex", "-1");
    const panel = screen.getByRole("tabpanel");
    expect(panel).toHaveAttribute("aria-labelledby", "jtab-summary");
    expect(within(panel).getByText("No summary yet")).toBeInTheDocument();
    // P9 F3: a recording without a note can still Write summary (it makes the note first, Q5)
    expect(within(panel).getByRole("button", { name: /Write summary/ })).toBeEnabled();
  });

  it("every tab's aria-controls resolves to its own persistent panel (52 · D1)", async () => {
    stub();
    mount("transcript");
    const all = within(tabs()).getAllByRole("tab");
    expect(all.map((t) => t.getAttribute("aria-controls"))).toEqual([
      "jpanel-transcript",
      "jpanel-summary",
      "jpanel-compare",
      "jpanel-cleanup",
    ]);
    for (const t of all) {
      const panel = document.getElementById(t.getAttribute("aria-controls")!);
      expect(panel, `panel for ${t.textContent}`).not.toBeNull();
      expect(panel).toHaveAttribute("role", "tabpanel");
      expect(panel).toHaveAttribute("aria-labelledby", t.id);
      expect(panel).toHaveAttribute("tabindex", "0");
    }
    // one panel is open; the other three are persistent but hidden (never dangling references)
    expect(document.getElementById("jpanel-transcript")).not.toHaveAttribute("hidden");
    for (const id of ["jpanel-compare", "jpanel-cleanup", "jpanel-summary"]) {
      expect(document.getElementById(id)).toHaveAttribute("hidden");
    }

    // …and it still resolves after a tab change
    fireEvent.click(all[1]);
    await waitFor(() => expect(document.getElementById("jpanel-summary")).not.toHaveAttribute("hidden"));
    expect(document.getElementById("jpanel-transcript")).toHaveAttribute("hidden");
    for (const t of within(tabs()).getAllByRole("tab")) {
      expect(document.getElementById(t.getAttribute("aria-controls")!), t.id).not.toBeNull();
    }
  });

  it("?tab=compare and ?tab=cleanup render the shipped panels without their file-name header", async () => {
    const full = job();
    stub((url) => {
      if (url === "/api/jobs/j1") return json(full);
      if (url.includes("/variants")) return json({ variants: [] });
      if (url.includes("/cleanup")) return json({ runs: [], runs_total: 0 });
      return json({});
    });
    const compare = mount("compare", full);
    expect(await screen.findByText(/same audio, two models/)).toBeInTheDocument();
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", "jtab-compare");
    // the panel's own header (filename + back link) is gone: the job header above already names it
    expect(screen.getByRole("tabpanel").querySelector(".ch")).toBeNull();
    compare.unmount();

    mount("cleanup", full);
    expect(await screen.findByRole("tabpanel")).toHaveAttribute("aria-labelledby", "jtab-cleanup");
    await waitFor(() => expect(screen.getByRole("button", { name: "Clean up transcript" })).toBeInTheDocument());
    expect(screen.getByRole("tabpanel").querySelector(".ch")).toBeNull();
  });

  it("a running clean-up puts a dot on its tab, and the tab's own name says so", () => {
    stub();
    mount("transcript", job({ cleanup: { status: "running", progress: 0.4, batches: 7, batches_done: 3, failed_batches: 0, lines_changed: 0, words_changed: 0, provider: "lmstudio", model: "qwen2.5-7b-instruct", error: null, sec: null, created_at: new Date().toISOString(), mode: "original", lines_edited: 0 } as never }));
    const tab = within(tabs()).getByRole("tab", { name: "Clean up, running" });
    expect(tab.querySelector(".tdot")).not.toBeNull();
    expect(tab).toHaveAttribute("aria-selected", "false");
  });

  it("a job that is not finished has no tabs — there is nothing to compare or clean yet", () => {
    stub();
    mount("transcript", job({ status: "running", progress: 0.3, segments: [] }));
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(screen.getByText(/transcribing…/)).toBeInTheDocument();
  });
});

describe("52d: the simpler Transcribe card", () => {
  const transcribe = () => {
    stub();
    return render(
      <RecorderProvider>
        <TranscribePage />
      </RecorderProvider>,
    );
  };

  it("keeps the KPI cards and the runtime line, with the one-line card under them", () => {
    const { container } = transcribe();
    expect(container.querySelector(".kpis")).not.toBeNull();
    expect(container.querySelector(".kpis")!.querySelectorAll(".kpi")).toHaveLength(4);
    expect(container.querySelector(".runtime")).not.toBeNull();
    expect(screen.getByRole("heading", { name: "Record, upload, or drop a file here" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Record" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Upload file/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /From a link/ })).toBeInTheDocument();
    // one filled primary: the Record split (its ▾ is the second half of the same control)
    expect(container.querySelectorAll(".dz .split.primary")).toHaveLength(1);
    expect(container.querySelectorAll(".dz > .row > .btn.primary")).toHaveLength(0);
    // the old flow's "Choose file" is gone
    expect(screen.queryByRole("button", { name: "Choose file" })).toBeNull();
  });

  it("one summary line says what the next job will use", () => {
    const { container } = transcribe();
    const sum = container.querySelector(".dz .sum")!;
    expect(sum.textContent).toMatch(/^Auto · /);
    expect(sum.textContent).toMatch(/Mic only/);
    expect(sum.textContent).toMatch(/Live off/);
    expect(sum.textContent).toMatch(/terms|No names/);
  });

  it("Options is a disclosure: closed by default, aria-expanded/aria-controls, opens the shipped controls", () => {
    transcribe();
    const btn = screen.getByRole("button", { name: /^Options/ });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    expect(btn).toHaveAttribute("aria-controls", "nt-opts");
    expect(screen.queryByRole("region", { name: "Options" })).toBeNull();
    // Language, Worker, Model, Names, Microphone, Source and Live are all behind it
    expect(screen.queryByRole("group", { name: "Language" })).toBeNull();

    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    const region = screen.getByRole("region", { name: "Options" });
    expect(region).toHaveAttribute("id", "nt-opts");
    expect(within(region).getByRole("group", { name: "Language" })).toBeInTheDocument();
    expect(within(region).getByRole("group", { name: "Recording options" })).toBeInTheDocument();

    fireEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("region", { name: "Options" })).toBeNull();
  });

  it("closing the Record ▾ menu returns focus to the ▾ toggle, never to the Options button (52 · D4)", async () => {
    transcribe();
    const toggle = screen.getByRole("button", { name: /Recording options: Mic only or Mic \+ call audio/ });
    const options = screen.getByRole("button", { name: /^Options/ });

    // Escape
    fireEvent.click(toggle);
    expect(screen.getByRole("menu", { name: "Record with" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("menu", { name: "Record with" })).toBeNull();
    expect(toggle).toHaveFocus();
    expect(options).not.toHaveFocus();

    // an outside click on a non-focusable area (restored after the browser's own default action)
    fireEvent.click(toggle);
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu", { name: "Record with" })).toBeNull();
    await waitFor(() => expect(toggle).toHaveFocus());
    expect(options).not.toHaveFocus();

    // choosing a mode closes it and never leaves focus on the disclosure
    fireEvent.click(toggle);
    fireEvent.click(screen.getByRole("menuitem", { name: /Mic only/ }));
    expect(screen.queryByRole("menu", { name: "Record with" })).toBeNull();
    expect(document.activeElement).not.toBe(options);
  });

  it("the phone Options sheet carries the same nt-opts id, so aria-controls resolves there too", () => {
    const mm = (q: string) => ({ matches: q.includes("max-width: 700px"), media: q, addEventListener() {}, removeEventListener() {} });
    const original = window.matchMedia;
    Object.defineProperty(window, "matchMedia", { configurable: true, value: mm });
    try {
      transcribe();
      const btn = screen.getByRole("button", { name: /^Options/ });
      expect(btn).toHaveAttribute("aria-controls", "nt-opts");
      fireEvent.click(btn);
      const sheet = screen.getByRole("dialog", { name: "Options" });
      expect(sheet).toHaveAttribute("id", "nt-opts");
      expect(document.getElementById("nt-opts")).toBe(sheet);
      // and the desktop region is not rendered alongside it
      expect(screen.queryByRole("region", { name: "Options" })).toBeNull();
    } finally {
      Object.defineProperty(window, "matchMedia", { configurable: true, value: original });
    }
  });

  it("the Record ▾ menu carries the two modes and the browser notice, with no separate notice under the card", () => {
    transcribe();
    fireEvent.click(screen.getByRole("button", { name: /Recording options: Mic only or Mic \+ call audio/ }));
    const menu = screen.getByRole("menu", { name: "Record with" });
    expect(within(menu).getByRole("menuitem", { name: /Mic only/ })).toBeInTheDocument();
    expect(within(menu).getByRole("menuitem", { name: /Mic \+ call audio/ })).toBeInTheDocument();
    // the notice moved into the menu (only when this browser can't take call audio)
    expect(document.querySelector(".unsup")).toBeNull();
    if (within(menu).getByRole("menuitem", { name: /Mic \+ call audio/ }).hasAttribute("disabled")) {
      expect(menu).toHaveTextContent(/Call audio needs Chrome or Brave/);
    }
  });
});

describe("52f: the phone rules (the measurements themselves are the browser pass)", () => {
  it("History's table becomes two-line rows, not a sideways scroller", () => {
    const phone = css.slice(css.indexOf("@media (max-width: 700px) {\n  /* -- 52a: four phone tabs"));
    expect(phone).toContain("#p-history .dt, #p-history .dt tbody { display: block; min-width: 0; width: 100%; }");
    expect(phone).toContain("#p-history .dt .hmeta { display: block;");
    expect(phone).toContain("#p-history .dt td:last-child .iconbtn { display: inline-grid; place-items: center; width: 44px; height: 44px; }");
  });

  it("the transcript tab strip scrolls in one row instead of wrapping", () => {
    expect(css).toMatch(/\.jtabs \{[^}]*overflow-x: auto/);
    expect(css).toMatch(/\.jtabs \.sttabs \{[^}]*flex-wrap: nowrap/);
    const phone = css.slice(css.indexOf("@media (max-width: 700px) {\n  /* -- 52a: four phone tabs"));
    expect(phone).toContain(".jtabs .sttabs [role=tab] { flex: 1 0 auto; height: 44px;");
    // Phone fit (2 Nov): the rounded track itself scrolls, so no tab spills past its edge.
    expect(css).toMatch(/\.jtabs \.sttabs \{ max-width: 100%; overflow-x: auto;[^}]*scrollbar-width: none/);
  });

  it("the 30/26 px targets on the job page are 40 px on a phone", () => {
    const phone = css.slice(css.indexOf("@media (max-width: 700px) {\n  /* -- 52a: four phone tabs"));
    expect(phone).toContain(".segs li .ts, .segs li button.ts { height: 40px;");
    expect(phone).toContain(".vt button { height: 40px; }");
    expect(phone).toContain(".segs .ed, .segs li button[aria-label=\"Edit this line\"] { width: 40px; height: 40px;");
    expect(phone).toContain(".card.job .cunote .btn { height: 40px; }");
    expect(phone).toContain(".srch .mean .sw2 { width: 48px; height: 40px; }");
  });

  it("keeps no styles for the retired Search page, Compare header or History link (52 cleanup)", () => {
    for (const sel of [".cmph", ".sres", ".srchlink", ".sg-h", ".sg-f", ".sg-n", ".sg-m"]) {
      expect(css, sel).not.toMatch(new RegExp(sel.replace(".", "\\.") + "\\b"));
    }
    expect(css).not.toContain(".sg {");
    expect(css).not.toContain(".sg + .sg {");
    // the row snippets and the per-recording expander still have theirs
    for (const sel of [".snip", ".snl", ".sg-more", ".sg-note", ".sg-err"]) expect(css, sel).toContain(sel);
  });

  it("nothing hides or collapses the KPI cards on a phone (f2 rejected)", () => {
    // no rule removes `.kpis` / `.runtime`, at any width (comments stripped: they mention both by name)
    const bare = css.replace(/\/\*[\s\S]*?\*\//g, "");
    const rules = [...bare.matchAll(/([^{}]+)\{([^}]*)\}/g)];
    // only the container itself matters (`.runtime .grp span.up` has always been hidden on a phone)
    const hides = rules.filter(([, sel, body]) => /\.(kpis|runtime)\s*($|[,.])/.test(sel) && !/\s(\.|[a-z])/.test(sel.replace(/\.(kpis|runtime)/, "")) && /display:\s*none/.test(body));
    expect(hides.map((m) => m[1].trim())).toEqual([]);
  });
});

/**
 * 27 Oct 2026 — the owner opened the console from an iPad in Safari: the sidebar and content overflowed, the
 * System tab strip showed "ers & models", the Workers card was cut on the left and the Wording cards overlapped.
 * The measurements are the browser pass (`web/e2e-tablet.cjs`, 8 sizes × 2 themes × 11 pages); these assertions
 * pin the rules that made them pass, because jsdom has no layout to measure.
 */
describe("tablet band (768–1280): the shell, the System grid and the tab strip", () => {
  /** The tablet block, found by its first declaration (never by a comment: prose is not a contract). */
  const tabletStart = css.indexOf("@media (max-width: 1180px) {\n  .work {");
  const tablet = css.slice(tabletStart, css.indexOf("@media (max-width: 700px) {", tabletStart));
  /** The 1280 block (#71 d: the open section's cards stack in one column below it). */
  const wideStart = css.indexOf("@media (max-width: 1280px) {");

  it("narrows the sidebar so a 1024-px screen keeps ≥700 px of content, and follows the page gutter", () => {
    expect(tablet).toContain(".side { width: 208px;");
    expect(tablet).toContain(".page { padding: 12px 16px 16px; }");
    // the sticky tab bar's negative margins must cancel that gutter, or the shell scrolls 6 px sideways
    expect(css).toMatch(/@media \(max-width: 1180px\) \{\n  \.stbar \{ margin: 0 -16px 12px; padding: 12px 16px 10px; \}/);
  });

  it("System's open section is one column of full-width cards (#71 layout d), each its own layout container", () => {
    expect(wideStart).toBeGreaterThan(-1);
    expect(css).toMatch(/\.sysd-main \{[^}]*grid-template-columns: minmax\(0, 1fr\);/);
    expect(css).toMatch(/\.sysd-sec \{[^}]*grid-template-columns: minmax\(0, 1fr\);/);
    // card-internal rows reflow on the card's own width, not the window's
    expect(css).toMatch(/\.sysd-main > \.sysd-sec > section\.card \{[^}]*container-type: inline-size; container-name: syscard;/);
    expect(css).toMatch(/@container syscard \(max-width: 1050px\) \{[^}]*\.prow \{ grid-template-columns: minmax\(0, 1fr\) auto;/);
  });

  it("a Safari 15 browser without container queries still gets the two-line provider row", () => {
    const at = css.indexOf("@supports not (container-type: inline-size) {");
    expect(at).toBeGreaterThan(-1);
    const fallback = css.slice(at, css.indexOf("@media (max-width: 700px) {", at));
    expect(fallback).toContain("@media (max-width: 1900px) {");
    expect(fallback).toContain(".prow { grid-template-columns: minmax(0, 1fr) auto;");
    expect(fallback).toContain(".prow .pmodel { grid-column: 1 / -1; }");
  });

  it("gives the grid and its cards `min-width: 0`, so no child can widen the page", () => {
    expect(css).toMatch(/\.main \{[^}]*min-width: 0/);
    expect(css).toMatch(/\.page \{[^}]*min-width: 0/);
    expect(css).toMatch(/\.stpanel \{[^}]*min-width: 0/);
    expect(css).toMatch(/\.sysd-main > \.sysd-sec > section\.card \{[^}]*min-width: 0/);
  });

  it("makes the System tab strip full-width and wrapping, never a truncated label", () => {
    expect(css).toMatch(/@media \(max-width: 1180px\) \{\n  \.sttabs \{ display: flex; width: 100%; max-width: 100%; \}/);
    expect(css).toMatch(/\.sttabs \[role=tab\] \{ flex: 0 1 auto; height: 38px; padding: 0 12px; \}/);
    // the phone keeps its two-per-row sizing (a later block, so it wins there)
    expect(css).toMatch(/\.sttabs \[role=tab\] \{ flex: 1 1 calc\(50% - 4px\); height: 40px;/);
  });

  it("lets a card header wrap at tablet sizes (the Text model card clipped its note by 30 px at 768)", () => {
    expect(tablet).toContain(".ch { flex-wrap: wrap; row-gap: 6px;");
    expect(tablet).toContain(".ch .note { white-space: normal; min-width: 0; }");
    expect(tablet).toContain(".ch.jh { flex-wrap: nowrap;");
  });
});

/** Review C1/W3: the card raised for its popover must stay **under** the sticky tab bar. */
describe("dock order: a card with an open popover never covers the System tab bar", () => {
  const zOf = (selector: string) => {
    const block = css.slice(css.indexOf(selector), css.indexOf("}", css.indexOf(selector)));
    return Number(block.match(/z-index:\s*(\d+)/)?.[1]);
  };

  it("raises the popover card only above its siblings (z-index 2), below the sticky bar (3)", () => {
    expect(css).toMatch(/\.sysd-main > \.sysd-sec > section\.card:has\(\.menu\),\n\.sysd-main > \.sysd-sec > section\.card:has\(\.pkpop\) \{ z-index: 2; \}/);
    expect(zOf(".stbar {")).toBe(3);
    expect(zOf(".sysd-main > .sysd-sec > section.card:has(.menu),")).toBe(2);
    expect(zOf(".sysd-main > .sysd-sec > section.card:has(.menu),")).toBeLessThan(zOf(".stbar {"));
    // the retired two-column grid is gone, not left as dead CSS
    expect(css).not.toContain(".sysgrid");
  });
});

/** Review W3: a footnote written as `hint top` must not inherit the app bar's `.top`. */
describe("card footnotes stay hint blocks", () => {
  it("`.hint.top` resets the bar's height, flex, fill and stickiness", () => {
    const block = css.slice(css.indexOf(".hint.top {"), css.indexOf("}", css.indexOf(".hint.top {")));
    expect(block).toContain("display: block;");
    expect(block).toContain("height: auto;");
    expect(block).toContain("padding: 10px 13px;");
    expect(block).toContain("background: none;");
    expect(block).toContain("border-top: 1px solid var(--border);");
    expect(block).toContain("position: static;");
  });
});

describe("iPad platform layer: no text inflation, safe areas, dynamic height", () => {
  it("opts out of iPadOS landscape text autosizing", () => {
    expect(css).toContain("-webkit-text-size-adjust: 100%");
  });

  it("the app shell uses dvh with a vh fallback, and so does the link dialog", () => {
    expect(css).toContain(".app { display: flex; height: 100vh; height: 100dvh;");
    expect(css).toContain("max-height: calc(100vh - 48px); max-height: calc(100dvh - 48px);");
  });

  it("the phone pads for the notch and the home indicator, and the page nav sticks under the taller bar", () => {
    // found by its first declaration, not by a comment
    const phone = css.slice(css.indexOf("@media (max-width: 700px) {\n  .app { display: block; height: auto; min-height: 0; }"));
    expect(phone).toContain("padding-left: env(safe-area-inset-left, 0px)");
    expect(phone).toContain("padding-right: env(safe-area-inset-right, 0px)");
    expect(phone).toContain("height: calc(60px + env(safe-area-inset-top, 0px))");
    expect(phone).toContain("top: calc(60px + env(safe-area-inset-top, 0px))");
    expect(phone).toContain("calc(24px + env(safe-area-inset-bottom, 0px))");
  });

  it("index.html asks for the full screen and never disables zoom", () => {
    const html = readFileSync(resolve(process.cwd(), "index.html"), "utf8");
    expect(html).toContain('content="width=device-width, initial-scale=1, viewport-fit=cover"');
    expect(html).not.toContain("user-scalable=no");
    expect(html).not.toContain("maximum-scale");
  });
});

/** #50 S2 (QA D2): the wizard's phone Copy button must beat the generic `.btn.sm` phone rule. */
describe("#50 S2: the wizard's phone Copy button", () => {
  it("is 46 px with a selector that outranks .btn.sm", () => {
    const sel = ".w50 .btn.w50-copy";
    const at = css.indexOf(`${sel} {`);
    expect(at).toBeGreaterThan(-1);
    const block = css.slice(at, css.indexOf("}", at));
    expect(block).toContain("height: 46px");
    expect(block).toContain("font-size: 14px");
    expect(block).toContain("width: 100%");
    // 3 classes vs `.btn.sm`'s 2: the phone sheet wins regardless of source order.
    const classes = (s: string) => (s.match(/\./g) ?? []).length;
    expect(classes(sel)).toBeGreaterThan(classes(".btn.sm"));
  });
});
