import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Health, HostInfo, WorkerInfo } from "../api/types";
import { dashboardAccess, isLocalCuda } from "../lib/dashboard";
import { WorkersCard } from "../components/Workers";
/**
 * 27 Oct 2026 (owner decision, option 1): System → Workers & models gets **Open worker dashboard**. The app signs a
 * one-time ticket; the worker trades it for an HttpOnly cookie and redirects to `/`. The console must never see,
 * store or display the worker token, and a spent ticket must never be reused — hence one POST per click.
 */

const wk = (o: Partial<WorkerInfo>): WorkerInfo => ({
  id: "wk_1", name: "4070 laptop", kind: "openai_compatible", url: "http://192.168.1.50:9000/v1", has_token: true,
  token_hint: "••••3e9a", model: "large-v3-turbo", is_default: true, enabled: true, builtin: false, status: "ready",
  device: "cuda", model_line: "cuda · large-v3-turbo", latency_ms: 9, last_seen_at: null, ...o,
});

/** The Mac's native MLX worker: not a web server, so it has no dashboard. */
const mac = wk({ id: "wk_mac", name: "This Mac", kind: "native", builtin: true, url: "http://127.0.0.1:9001", model_line: "Apple M5 Max · large-v3-turbo · MLX fp16" });
/** The app's own CUDA row: no stored token, signed with WORKER_TOKEN from `.env`. */
const localCuda = wk({ id: "wk_cuda", name: "GPU worker (this machine)", url: "http://host.docker.internal:9000/v1", has_token: false, token_hint: null, models_capable: true });
/** A worker the owner added for another machine, with nothing typed into its token field. */
const noToken = wk({ id: "wk_box", name: "GPU box", has_token: false, token_hint: null, is_default: false });

const health = (): Health => ({ status: "healthy", error: null, worker: { model_loaded: false, model_path: "/m", model_id: "large-v3-turbo", model_present: true } }) as unknown as Health;
const linuxHost = { platform: "linux", os: "Linux", helper: { online: true, last_seen: null }, mode: "full", gpu: null, worker: { state: "ready", detail: null, worker_id: null }, action: null } as unknown as HostInfo;

/** `host` defaults to null (the Mac case, where the native "This Mac" row is listed). */
const show = (workers: WorkerInfo[], host: HostInfo | null = null) =>
  act(() =>
    setStateForTests({
      workers,
      routing: { fallback: "next_ready" },
      health: health(),
      host,
      hostStatus: host ? "ok" : "absent",
      settings: { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", filler_filter: true },
    }),
  );

const rowOf = (name: string) => {
  const row = screen.getAllByRole("listitem").find((r) => r.textContent?.includes(name));
  if (!row) throw new Error(`no row for ${name}`);
  return row;
};
/**
 * #71-6 (ruling 5): Dashboard and its reason live in the row's ⋯ menu (a portal menu). Opens the menu if needed and
 * returns the Dashboard item.
 */
const dashButton = (name: string) => {
  if (!screen.queryByRole("menu", { name: `More actions for ${name}` })) fireEvent.click(within(rowOf(name)).getByRole("button", { name: `More actions for ${name}` }));
  return within(screen.getByRole("menu", { name: `More actions for ${name}` })).getByRole("menuitem", { name: /^Dashboard/ });
};

/** A stand-in for the tab `window.open` hands back (jsdom has no real one). */
function fakeTab() {
  return { opener: {} as unknown, location: { replace: vi.fn() }, close: vi.fn() };
}
type FakeTab = ReturnType<typeof fakeTab>;
const ticket = (url = "http://192.168.1.50:9000/dashboard?ticket=signed.body", id = "wk_1", name = "4070 laptop") =>
  ({ dashboard_url: url, expires_in: 60, worker: { id, name } });

let open: ReturnType<typeof vi.fn<() => FakeTab | null>>;
beforeEach(() => {
  open = vi.fn<() => FakeTab | null>(() => fakeTab());
  vi.stubGlobal("open", open);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("who gets the action", () => {
  it("is enabled for an OpenAI-compatible row with a token, and for the local CUDA row without one", () => {
    show([mac, localCuda, wk({ id: "wk_remote", name: "Office PC" })], linuxHost);
    render(<WorkersCard />);
    expect(dashButton("Office PC")).not.toBeDisabled();
    expect(dashButton("GPU worker (this machine)")).not.toBeDisabled();
    // The Mac-only row is not listed on Linux at all (existing behaviour), so nothing disabled shows for it.
    expect(screen.queryByText("This Mac")).toBeNull();
  });

  it("is disabled with the reason for a native worker, and names it in aria-describedby", () => {
    show([mac]);
    render(<WorkersCard />);
    const btn = dashButton("This Mac");
    expect(btn).toBeDisabled();
    // The reason sits with the item in the ⋯ menu (no line under the row any more).
    expect(btn).toHaveTextContent("Not a web server, so it has no dashboard.");
    expect(rowOf("This Mac").querySelector(".whint")).toBeNull();
    // The option stays listed (not hidden): the owner can see it exists and why it is unavailable.
    expect(btn).toHaveTextContent(/^Dashboard/);
  });

  it("is disabled with the reason when an OpenAI-compatible row has no token", () => {
    show([noToken]);
    render(<WorkersCard />);
    const btn = dashButton("GPU box");
    expect(btn).toBeDisabled();
    expect(btn).toHaveTextContent("Add this worker's token first — the app needs it to sign the dashboard session.");
  });

  it("only treats the app's own CUDA row as token-free (a localhost row of the owner's still needs its token)", () => {
    expect(isLocalCuda(localCuda)).toBe(true);
    expect(isLocalCuda(noToken)).toBe(false);
    expect(isLocalCuda(wk({ url: "http://127.0.0.1:9000/v1", has_token: false }))).toBe(false);
    expect(dashboardAccess(noToken)).toEqual({ ok: false, why: "Add this worker's token first — the app needs it to sign the dashboard session." });
    expect(dashboardAccess(mac)).toEqual({ ok: false, why: "Not a web server, so it has no dashboard." });
    expect(dashboardAccess(localCuda)).toEqual({ ok: true });
  });
});

describe("opening the dashboard", () => {
  it("POSTs once, opens the returned url in a new tab without an opener, and keeps the ticket out of the page", async () => {
    show([wk({})]);
    const mint = vi.spyOn(api, "workerDashboardTicket").mockResolvedValue(ticket());
    const before = JSON.stringify(localStorage);
    const title = document.title;
    render(<WorkersCard />);
    const tab = fakeTab();
    open.mockReturnValue(tab);

    fireEvent.click(dashButton("4070 laptop"));

    await waitFor(() => expect(tab.location.replace).toHaveBeenCalledWith("http://192.168.1.50:9000/dashboard?ticket=signed.body"));
    expect(mint).toHaveBeenCalledTimes(1);
    expect(mint).toHaveBeenCalledWith("wk_1");
    expect(open).toHaveBeenCalledTimes(1);
    expect(open).toHaveBeenCalledWith("", "_blank");
    expect(tab.opener).toBeNull();
    // Single-use bearer material: nowhere but the tab's own navigation.
    expect(document.body.innerHTML).not.toContain("ticket=signed.body");
    expect(JSON.stringify(localStorage)).toBe(before);
    expect(document.title).toBe(title);
  });

  it("shows the server's sentence inline on a 409, closes the blank tab and loads nothing", async () => {
    show([wk({})]);
    const sentence = "this worker has no token, so the app cannot sign a dashboard session";
    vi.spyOn(api, "workerDashboardTicket").mockRejectedValue(new Error(sentence));
    render(<WorkersCard />);
    const tab = fakeTab();
    open.mockReturnValue(tab);

    fireEvent.click(dashButton("4070 laptop"));

    expect(await within(rowOf("4070 laptop")).findByRole("alert")).toHaveTextContent(sentence);
    expect(tab.location.replace).not.toHaveBeenCalled();
    expect(tab.close).toHaveBeenCalledTimes(1);
    expect(document.body.innerHTML).not.toContain("ticket=");
  });

  it("asks for a fresh ticket on every click (a spent one is never retried)", async () => {
    show([wk({})]);
    const mint = vi
      .spyOn(api, "workerDashboardTicket")
      .mockResolvedValueOnce(ticket("https://w/dashboard?ticket=first.body"))
      .mockResolvedValueOnce(ticket("https://w/dashboard?ticket=second.body"));
    render(<WorkersCard />);
    const tabs = [fakeTab(), fakeTab()];
    open.mockReturnValueOnce(tabs[0]).mockReturnValueOnce(tabs[1]);

    fireEvent.click(dashButton("4070 laptop"));
    await waitFor(() => expect(tabs[0].location.replace).toHaveBeenCalledWith("https://w/dashboard?ticket=first.body"));
    await waitFor(() => expect(dashButton("4070 laptop")).not.toBeDisabled());
    fireEvent.click(dashButton("4070 laptop"));

    await waitFor(() => expect(tabs[1].location.replace).toHaveBeenCalledWith("https://w/dashboard?ticket=second.body"));
    expect(mint).toHaveBeenCalledTimes(2);
    // The first link is gone from the page, its ticket already spent.
    expect(document.body.innerHTML).not.toContain("ticket=first.body");
  });

  it("offers the one-time link when the browser blocks the tab", async () => {
    show([wk({})]);
    vi.spyOn(api, "workerDashboardTicket").mockResolvedValue(ticket("https://w/dashboard?ticket=blocked.body"));
    render(<WorkersCard />);
    open.mockReturnValue(null);

    fireEvent.click(dashButton("4070 laptop"));

    const link = await within(rowOf("4070 laptop")).findByRole("link", { name: "Open the worker dashboard" });
    expect(link).toHaveAttribute("href", "https://w/dashboard?ticket=blocked.body");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link.getAttribute("rel")).toContain("noreferrer");
    expect(within(rowOf("4070 laptop")).getByRole("status")).toHaveTextContent("within 60 seconds");
  });
});
