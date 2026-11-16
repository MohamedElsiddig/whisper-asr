import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { Sidebar } from "../components/Shell";
import { hrefFor, parseHash, useRoute } from "../lib/router";

/**
 * Owner request (27 Oct 2026): the brand is the app's way home, and it must return to the home route **on the
 * URL the page was loaded from** — same scheme, host and port (`https://…`, `http://<lan-ip>:<port>`,
 * `http://127.0.0.1:<port>`), never a hardcoded `:8010`, and without losing the session.
 *
 * The only construction that gives that for free is a same-document hash link: the browser resolves it against
 * the current document, so the origin cannot change and no request (and no reload) happens. An absolute URL or
 * `window.location.href = …` would reload the app and could point at the wrong host; both are pinned out below.
 */
const brand = () => screen.getByRole("link", { name: "Whisper ASR — home" });

/** The routed page behind the brand, so a test can see which page the hash lands on. */
function HomeHarness() {
  const route = useRoute();
  return <p>{route.page} page</p>;
}

beforeEach(() => {
  window.history.replaceState(null, "", "#/history");
});

describe("the brand goes home (owner request, 27 Oct 2026)", () => {
  it("is a real link to the home route, named for screen readers, keeping the shipped markup", () => {
    const { container } = render(<Sidebar page="history" />);
    const a = brand();
    expect(a.tagName).toBe("A");
    expect(a).toHaveAttribute("href", hrefFor.transcribe);
    expect(hrefFor.transcribe).toBe("#/");
    expect(a).toHaveAttribute("href", "#/");
    expect(a).toHaveAttribute("title", "Back to Transcribe");
    expect(a).toHaveAttribute("aria-describedby", "brand-device");
    // the shipped brand: the logo block plus the wordmark, unchanged
    expect(a).toHaveClass("brand");
    expect(a.querySelector(".logo svg")).not.toBeNull();
    expect(a).toHaveTextContent("Whisper ASR");
    expect(a.closest("aside.side")).not.toBeNull();
    expect(container.querySelectorAll(".brand")).toHaveLength(1);
  });

  it("keeps the origin it was served from: the href is relative, never an absolute URL", () => {
    render(<Sidebar page="history" />);
    const a = brand();
    expect(a.getAttribute("href")).not.toMatch(/^https?:/);
    expect(a.getAttribute("href")).not.toMatch(/:\d+/);
    // resolved by the browser against this document, so scheme/host/port are whatever loaded the page
    expect(new URL(a.getAttribute("href")!, location.href).origin).toBe(location.origin);
  });

  it("clicking it from #/history lands on the Transcribe home, same host and protocol", () => {
    const before = { host: location.host, protocol: location.protocol, origin: location.origin, pathname: location.pathname };
    render(<Sidebar page="history" />);
    // nothing in the app cancels the browser's own navigation (`fireEvent` returns false when it was prevented)
    expect(fireEvent.click(brand())).toBe(true);
    // jsdom does not follow links; this is exactly what the browser's default action does for `#/`, and the
    // router picks it up — so the page the click lands on is asserted, not just the href.
    window.location.hash = brand().getAttribute("href")!;
    expect(location.hash).toBe("#/");
    expect(parseHash(location.hash).page).toBe("transcribe");
    // a same-document navigation: nothing about the origin (or the document path) moved
    expect(location.origin).toBe(before.origin);
    expect(location.host).toBe(before.host);
    expect(location.protocol).toBe(before.protocol);
    expect(location.pathname).toBe(before.pathname);
  });

  it("the hash change the click causes renders the Transcribe home, not a new document", async () => {
    render(
      <>
        <Sidebar page="history" />
        <HomeHarness />
      </>,
    );
    expect(screen.getByText("history page")).toBeInTheDocument();
    fireEvent.click(brand());
    window.location.hash = brand().getAttribute("href")!;
    // the same tree switched page (a reload would have produced a fresh document instead)
    expect(await screen.findByText("transcribe page")).toBeInTheDocument();
    expect(screen.queryByText("history page")).toBeNull();
  });

  it("clicking it from a job route (a deep link with its tab and second) lands on the Transcribe home", () => {
    window.history.replaceState(null, "", "#/job/j1?tab=compare&t=812.4");
    render(<Sidebar page="job" />);
    expect(fireEvent.click(brand())).toBe(true);
    window.location.hash = brand().getAttribute("href")!;
    expect(location.hash).toBe("#/");
    expect(parseHash(location.hash)).toMatchObject({ page: "transcribe", jobId: null });
  });

  it("is keyboard reachable: a native anchor in the tab order, activated by Enter", () => {
    render(<Sidebar page="history" />);
    const a = brand();
    // a native <a href> is focusable and in the tab order
    expect(a.tabIndex).toBe(0);
    expect(a).not.toHaveAttribute("tabindex", "-1");
    a.focus();
    expect(a).toHaveFocus();
    // Enter on a focused native link is the browser's own activation (the real key press is in the browser pass);
    // what is pinned here is that no key handler swallows it — fireEvent returns false when the event was cancelled.
    expect(fireEvent.keyDown(a, { key: "Enter" })).toBe(true);
    expect(a).toHaveAttribute("href", "#/");
  });

  it("is the only home affordance — the nav still has no invented Home row", () => {
    render(<Sidebar page="history" />);
    const nav = screen.getByRole("navigation", { name: "Pages" });
    expect([...nav.querySelectorAll("a")].map((x) => x.textContent)).toEqual(["Transcribe", "History", "Notes", "Dictation", "People", "System", "API"]);
    expect(screen.queryByRole("link", { name: /^Home$/ })).toBeNull();
    expect(screen.getAllByRole("link", { name: /home/i })).toEqual([brand()]);
  });
});

/** Walk the product code (never `src/test`, which keeps fixtures with real-looking hosts). */
function productFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) return name === "test" ? [] : productFiles(p);
    return /\.(ts|tsx|css)$/.test(name) ? [p] : [];
  });
}

describe("no main-app link hardcodes a host or port (owner request, 27 Oct 2026)", () => {
  const root = resolve(process.cwd(), "src");
  const files = productFiles(root).map((path) => ({ path, text: readFileSync(path, "utf8") }));
  /**
   * 27 Oct 2026: the worker dashboard is the one deliberate new-tab affordance. Its url comes back from the API
   * (a one-time ticket), so the file must never be able to name an app or worker address itself — asserted below.
   */
  const NEW_TAB = new Set(["lib/dashboard.ts"]);
  const rel = (p: string) => p.slice(root.length + 1).split("\\").join("/");

  it("found the product code to scan (the scan itself is honest)", () => {
    expect(files.length).toBeGreaterThan(40);
    expect(files.map((f) => f.path).some((p) => p.endsWith("components/Shell.tsx"))).toBe(true);
    expect(files.map((f) => f.path).some((p) => p.includes(`${"/"}test${"/"}`))).toBe(false);
  });

  it("nothing in product code names the app's host or port", () => {
    for (const { path, text } of files) {
      expect(text, path).not.toMatch(/stt\.local/i);
      expect(text, path).not.toMatch(/:8010\b/);
      expect(text, path).not.toMatch(/APP_HOST_PORT/);
    }
  });

  it("nothing navigates the app with a reload or an absolute in-app URL", () => {
    for (const { path, text } of files) {
      expect(text, path).not.toMatch(/location\.href\s*=[^=]/);
      expect(text, path).not.toMatch(/href=["'{`]+https?:\/\/(localhost|127\.|0\.0\.0\.0|\[::1\])/i);
      expect(text, path).not.toMatch(/href=\{[^}]*location\.origin/);
      // Opening a tab, or pointing one at a url, is allowed in exactly one file (see NEW_TAB above).
      if (NEW_TAB.has(rel(path))) continue;
      expect(text, path).not.toMatch(/location\.assign\(|location\.replace\(/);
      expect(text, path).not.toMatch(/window\.open\(/);
    }
  });

  it("the one new-tab affordance only opens a url the API handed it", () => {
    const dash = files.find((f) => rel(f.path) === "lib/dashboard.ts");
    expect(dash, "lib/dashboard.ts").toBeTruthy();
    // The only navigation is the caller's url, never a literal address.
    expect(dash!.text).toMatch(/export function openInNewTab\(tab: Window \| null, url: string\)/);
    expect(dash!.text).not.toMatch(/stt\.local|:8010\b|:9000|https?:\/\/(localhost|127\.|0\.0\.0\.0|\[::1\])/i);
  });
});
