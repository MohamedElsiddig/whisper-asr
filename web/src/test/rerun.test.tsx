/**
 * BUG-10 (owner Q3 A, mockup waived 31 Oct): "Re-run as Arabic / English" on a finished job — the job card's
 * header and the History row's ⋯ menu. `POST /api/jobs/{id}/retry {language}` is stubbed; nothing real is called.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { Job, JobDetail, Settings } from "../api/types";
import { JobCard } from "../components/JobCard";
import { HistoryPage } from "../pages/History";
import { canRerun, rerunLabel, rerunOrder } from "../lib/rerun";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

/** Sample data only — never a real recording. */
const job = (o: Partial<Job> = {}): Job =>
  ({
    id: "j1",
    filename: "Sample call.webm",
    source: "record",
    size_bytes: 1,
    audio_sec: 2878,
    language_req: "auto",
    language: "id",
    language_source: "detected",
    prompt: "",
    status: "done",
    progress: 1,
    eta_sec: null,
    queue_position: null,
    error: null,
    created_at: new Date(2026, 9, 31, 9, 50).toISOString(),
    started_at: null,
    finished_at: new Date(2026, 9, 31, 10, 40).toISOString(),
    processing_sec: 300,
    speed_x: 9.6,
    segment_count: 2,
    audio_available: true,
    documents: { status: "none", error: null, files: [] },
    model: "whisper-large-v3-turbo",
    ...o,
  }) as Job;

const detail = (o: Partial<Job> = {}): JobDetail =>
  ({ ...job(o), segments: [{ idx: 0, start: 0, end: 2, text: "sample line" }] }) as unknown as JobDetail;

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response> | undefined;

function stub(handler: Handler = () => undefined, jobs: Job[] = []) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const hit = handler(url, init);
    if (hit) return hit;
    if (url.startsWith("/api/jobs?") || url === "/api/jobs") return json({ items: jobs, next_cursor: null });
    return json({ error: `no stub for ${url}` }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const retryCalls = (f: ReturnType<typeof stub>) => f.mock.calls.filter(([u, i]) => String(u) === "/api/jobs/j1/retry" && i?.method === "POST");
const sent = (c: unknown[]) => JSON.parse(String((c[1] as RequestInit).body));
const created = (url: string, init?: RequestInit) =>
  url === "/api/jobs/j1/retry" && init?.method === "POST" ? json(job({ id: "j2", status: "queued", language: null, language_req: JSON.parse(String(init.body)).language }), 201) : undefined;

beforeEach(() => {
  window.history.replaceState(null, "", "#/job/j1");
  act(() => setStateForTests({ settings: { default_language: "ar" } as Settings }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  act(() => setStateForTests({ settings: null }));
});

describe("BUG-10: rerunOrder / canRerun", () => {
  it.each([
    ["detected English → Arabic first", { language: "en", language_req: "auto" }, null, ["ar", "en"]],
    ["detected Arabic → English first", { language: "ar", language_req: "auto" }, null, ["en", "ar"]],
    ["chosen Arabic → English first", { language: "ar", language_req: "ar" }, null, ["en", "ar"]],
    ["a wrong language (id) → the Settings default first (ar)", { language: "id", language_req: "auto" }, "ar", ["ar", "en"]],
    ["a wrong language (id) with an English default → English first", { language: "id", language_req: "auto" }, "en", ["en", "ar"]],
    ["no language yet, Auto default → Arabic first", { language: null, language_req: "auto" }, "auto", ["ar", "en"]],
  ] as const)("%s", (_n, j, def, want) => {
    expect(rerunOrder(j as Pick<Job, "language" | "language_req">, def)).toEqual(want);
  });

  it("only a finished job with its audio kept", () => {
    expect(canRerun({ status: "done", audio_available: true })).toBe(true);
    expect(canRerun({ status: "done", audio_available: false })).toBe(false);
    expect(canRerun({ status: "failed", audio_available: true })).toBe(false);
    expect(canRerun({ status: "running", audio_available: true })).toBe(false);
    expect(rerunLabel("ar")).toBe("Re-run as Arabic");
    expect(rerunLabel("en")).toBe("Re-run as English");
  });
});

describe("BUG-10: the job card's Re-run button", () => {
  it("sits in the header before Upload another, offers the other language first, and opens the new job", async () => {
    const f = stub(created);
    const { container } = render(<JobCard job={detail({ language: "en" })} onNew={() => {}} />);
    const header = container.querySelector(".jh")!;
    const btn = within(header as HTMLElement).getByRole("button", { name: "Re-run as Arabic" });
    const up = within(header as HTMLElement).getByRole("button", { name: "Upload another" });
    expect(btn.compareDocumentPosition(up) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    fireEvent.click(btn);
    await waitFor(() => expect(retryCalls(f)).toHaveLength(1));
    expect(sent(retryCalls(f)[0])).toEqual({ language: "ar" });
    await waitFor(() => expect(location.hash).toBe("#/job/j2"));
  });

  it("the ▾ menu offers the other language and sends it", async () => {
    const f = stub(created);
    render(<JobCard job={detail({ language: "ar", language_source: "chosen", language_req: "ar" })} onNew={() => {}} />);
    expect(screen.getByRole("button", { name: "Re-run as English" })).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: "More re-run languages" });
    expect(toggle).toHaveAttribute("aria-haspopup", "menu");
    fireEvent.click(toggle);
    const menu = screen.getByRole("menu", { name: "Re-run in another language" });
    const item = within(menu).getByRole("menuitem", { name: /Re-run as Arabic/ });
    await waitFor(() => expect(item).toHaveFocus());
    fireEvent.click(item);
    await waitFor(() => expect(retryCalls(f)).toHaveLength(1));
    expect(sent(retryCalls(f)[0])).toEqual({ language: "ar" });
  });

  it("Escape closes the menu and returns focus to the ▾", async () => {
    stub();
    render(<JobCard job={detail()} onNew={() => {}} />);
    const toggle = screen.getByRole("button", { name: "More re-run languages" });
    fireEvent.click(toggle);
    const menu = screen.getByRole("menu", { name: "Re-run in another language" });
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu", { name: "Re-run in another language" })).toBeNull();
    expect(toggle).toHaveFocus();
  });

  it("a refused re-run says why on the header and stays on this job", async () => {
    stub((url, init) => (url === "/api/jobs/j1/retry" && init?.method === "POST" ? json({ detail: "audio is no longer available (deleted by retention)" }, 409) : undefined));
    render(<JobCard job={detail()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Re-run as Arabic" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Couldn't start the re-run\./);
    expect(location.hash).toBe("#/job/j1");
    expect(screen.getByRole("button", { name: "Re-run as Arabic" })).toBeEnabled();
  });

  it("no Re-run when the audio is gone, and none on a failed or running job (Retry covers those)", () => {
    stub();
    const { rerender } = render(<JobCard job={detail({ audio_available: false })} onNew={() => {}} />);
    expect(screen.queryByRole("button", { name: /Re-run as/ })).toBeNull();
    rerender(<JobCard job={detail({ status: "failed", error: "x" })} onNew={() => {}} />);
    expect(screen.queryByRole("button", { name: /Re-run as/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Retry/ })).toBeInTheDocument();
    rerender(<JobCard job={detail({ status: "running", progress: 0.4 })} onNew={() => {}} />);
    expect(screen.queryByRole("button", { name: /Re-run as/ })).toBeNull();
  });

  it("phone pass (2 Nov): no Re-run on a recording with no speech; the split matches Upload another's soft style", () => {
    stub();
    const { container, rerender } = render(<JobCard job={detail()} onNew={() => {}} />);
    const split = screen.getByRole("button", { name: "Re-run as Arabic" }).closest(".split");
    expect(split).toHaveClass("soft");
    expect(container.querySelectorAll(".jh .split:not(.soft)")).toHaveLength(0);
    rerender(<JobCard job={{ ...detail({ segment_count: 0 }), segments: [] } as JobDetail} onNew={() => {}} />);
    expect(screen.queryByRole("button", { name: /Re-run as/ })).toBeNull();
    expect(screen.getByText(/· No speech ·/)).toBeInTheDocument();
  });

  it("review (2 Nov): a failed job with 0 segments never reads \"No speech\"", () => {
    stub();
    render(<JobCard job={{ ...detail({ status: "failed", error: "[sample] worker busy", segment_count: 0, finished_at: null }), segments: [] } as JobDetail} onNew={() => {}} />);
    expect(screen.queryByText(/No speech/)).toBeNull();
  });

  it("a phone gets a full-width row with 44 px targets, the label kept", () => {
    const phone = css.slice(css.indexOf("BUG-10 (owner Q3 A"));
    expect(phone).toMatch(/\.jh \.rerun \{ order: 11; flex-basis: 100%/);
    expect(phone).toMatch(/\.jh \.rerun \.split > \.btn:first-child \{[^}]*height: 44px/);
    expect(phone).toMatch(/\.jh \.rerun \.split > \.btn:last-child \{[^}]*height: 44px/);
    expect(phone).toMatch(/\.menu\.pmenu\.rrmenu button \{ height: 44px; \}/);
    // the generic phone rule hides `.lbl`; the re-run label uses its own class so it is never hidden
    expect(css).toMatch(/\.jh \.split \.btn \.lbl \{ display: none; \}/);
  });
});

describe("BUG-10: History's row menu", () => {
  it("a finished row's ⋯ menu lists both re-runs, the other language first, and the pick opens the new job", async () => {
    window.history.replaceState(null, "", "#/history");
    const f = stub(created, [job({ language: "en" })]);
    render(<HistoryPage />);
    await screen.findByText("Sample call.webm");
    fireEvent.click(screen.getByRole("button", { name: "More actions for Sample call.webm" }));
    const items = screen.getAllByRole("menuitem").map((m) => m.textContent);
    const ar = items.indexOf("Re-run as Arabic");
    const en = items.indexOf("Re-run as English");
    expect(ar).toBeGreaterThanOrEqual(0);
    expect(en).toBe(ar + 1);
    fireEvent.click(screen.getByRole("menuitem", { name: "Re-run as English" }));
    await waitFor(() => expect(retryCalls(f)).toHaveLength(1));
    expect(sent(retryCalls(f)[0])).toEqual({ language: "en" });
    await waitFor(() => expect(location.hash).toBe("#/job/j2"));
  });

  it("no re-run in the menu of a failed row or one whose audio was deleted", async () => {
    window.history.replaceState(null, "", "#/history");
    stub(undefined, [job({ audio_available: false })]);
    render(<HistoryPage />);
    await screen.findByText("Sample call.webm");
    fireEvent.click(screen.getByRole("button", { name: "More actions for Sample call.webm" }));
    expect(screen.queryByRole("menuitem", { name: /Re-run as/ })).toBeNull();
  });
});

describe("BUG-13: History's ⋯ menu sits above every row", () => {
  const rows = () => [
    job({ id: "d1", filename: "Done sample.webm" }),
    job({ id: "f1", filename: "Failed one.webm", status: "failed", error: "sample error" }),
    job({ id: "f2", filename: "Failed two.webm", status: "failed", error: "sample error" }),
  ];

  it("the menu is portalled to the page body, outside the table and every row (no row's Retry can cover it)", async () => {
    window.history.replaceState(null, "", "#/history");
    stub(undefined, rows());
    render(<HistoryPage />);
    await screen.findByText("Done sample.webm");
    expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "More actions for Done sample.webm" }));
    const menu = await screen.findByRole("menu", { name: "Actions for Done sample.webm" });
    expect(menu.closest("table")).toBeNull();
    expect(menu.closest(".pmenu-host")!.parentElement).toBe(document.body);
    expect(within(menu).getByRole("menuitem", { name: /Download \.srt/ })).toBeInTheDocument();
    // the portal host is a fixed layer above the page (z-index 40 > any row's own layer)
    expect(css).toMatch(/\.pmenu-host \{ position: fixed; z-index: 40;/);
  });

  it("Escape closes it and returns focus to ⋯; an outside click closes it", async () => {
    window.history.replaceState(null, "", "#/history");
    stub(undefined, rows());
    render(<HistoryPage />);
    await screen.findByText("Done sample.webm");
    const more = screen.getByRole("button", { name: "More actions for Done sample.webm" });
    fireEvent.click(more);
    const menu = await screen.findByRole("menu");
    await waitFor(() => expect(within(menu).getAllByRole("menuitem")[0]).toHaveFocus());
    expect(more).toHaveAttribute("aria-expanded", "true");
    fireEvent.keyDown(within(menu).getAllByRole("menuitem")[0], { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(more).toHaveFocus();
    fireEvent.click(more);
    await screen.findByRole("menu");
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("review W1: a click on the menu's padding (not an item) does not open the recording", async () => {
    window.history.replaceState(null, "", "#/history");
    stub(undefined, rows());
    render(<HistoryPage />);
    await screen.findByText("Done sample.webm");
    fireEvent.click(screen.getByRole("button", { name: "More actions for Done sample.webm" }));
    const menu = await screen.findByRole("menu");
    fireEvent.click(menu);
    fireEvent.click(menu.closest(".pmenu-host")!);
    expect(location.hash).toBe("#/history");
  });

  it("review S1: Tab closes the menu from ⋯ (focus back on it, the browser's Tab not cancelled)", async () => {
    window.history.replaceState(null, "", "#/history");
    stub(undefined, rows());
    render(<HistoryPage />);
    await screen.findByText("Done sample.webm");
    const more = screen.getByRole("button", { name: "More actions for Done sample.webm" });
    fireEvent.click(more);
    const menu = await screen.findByRole("menu");
    const first = within(menu).getAllByRole("menuitem")[0];
    await waitFor(() => expect(first).toHaveFocus());
    const notCancelled = fireEvent.keyDown(first, { key: "Tab" });
    expect(notCancelled).toBe(true);
    expect(screen.queryByRole("menu")).toBeNull();
    expect(more).toHaveFocus();
  });
});
