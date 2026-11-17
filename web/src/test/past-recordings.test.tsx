/**
 * #84-4 (approved 16 Nov) System → Notes → Past recordings: each state of the one-time draft run. Counts are [sample].
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { DraftPast, Settings } from "../api/types";
import { NotesCard } from "../components/StorageCards";
import { hrefFor } from "../lib/router";

const past = (o: Partial<DraftPast> = {}): DraftPast => ({ count: 0, blocked: null, running: null, last: null, ...o });
const LAST = { drafted: 5, todos_only: 2, skipped_by_reason: { not_matched: 2, not_diarized: 1 } };
const row = () => screen.getByRole("status", { name: "Past recordings" });
async function mount(p: DraftPast) {
  const get = vi.spyOn(api, "draftPast").mockResolvedValue(p);
  render(<NotesCard />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  await act(async () => {});
  return get;
}

beforeEach(() => {
  vi.spyOn(api, "noteFolders").mockResolvedValue([]);
  act(() => setStateForTests({ settings: { notes_auto_draft: false } as Settings }));
});
afterEach(() => vi.restoreAllMocks());

describe("84-4 Past recordings", () => {
  it("idle (auto drafts off): the count and the button; a click starts the run, then the button is gone while it runs", async () => {
    const get = await mount(past({ count: 5 }));
    expect(row()).toHaveTextContent("5 recordings where you speak have no draft yet");
    const start = vi.spyOn(api, "startDraftPast").mockResolvedValue({ notes_created: 1, matched: 5, queued: 5, skipped_by_reason: {} });
    get.mockResolvedValue(past({ running: { done: 0, total: 5 } }));
    fireEvent.click(within(row()).getByRole("button", { name: "Draft notes for past recordings" }));
    await waitFor(() => expect(row()).toHaveTextContent("Drafting 1 of 5…you can leave this page"));
    expect(start).toHaveBeenCalledOnce();
    expect(within(row()).queryByRole("button")).toBeNull();
  });

  it("running: Drafting 2 of 5…, no button", async () => {
    await mount(past({ running: { done: 1, total: 5 } }));
    expect(row()).toHaveTextContent("Drafting 2 of 5…you can leave this page");
    expect(within(row()).queryByRole("button")).toBeNull();
  });

  it("done: ✓ 5 drafted · 3 skipped, and Why 3 skipped? opens by keyboard with the reasons", async () => {
    await mount(past({ last: LAST }));
    expect(row()).toHaveTextContent("5 drafted · 3 skipped");
    const why = screen.getByText("Why 3 skipped?");
    const details = why.closest("details")!;
    expect(details.open).toBe(false);
    const user = userEvent.setup();
    await user.tab(); // the switches come first; the summary is the next stop
    while (document.activeElement !== why && document.activeElement !== document.body) await user.tab();
    expect(why).toHaveFocus();
    // jsdom has no Enter/Space activation for <summary>; browsers fire a click on it, which is what this sends.
    await user.click(why);
    expect(details.open).toBe(true);
    const items = within(details).getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual([
      "2 — you don't speak in them (no 65 %+ match or This is me)",
      "1 — no speakers found · fix: Re-run ▾ → Find speakers on its page",
      "Also: 2 of the 5 already had your writing → only My to-dos added at the end",
    ]);
  });

  it("nothing to do: All past recordings are drafted", async () => {
    await mount(past());
    expect(row()).toHaveTextContent("All past recordings are drafted");
    expect(within(row()).queryByRole("button")).toBeNull();
  });

  it.each([
    ["no_text_model", "No text model set up — drafting needs one."],
    ["cloud_off", "Your text model is in the cloud and cloud is off."],
  ] as const)("blocked %s: one line and Open Text model", async (blocked, text) => {
    await mount(past({ count: 5, blocked }));
    expect(row()).toHaveTextContent(text);
    expect(within(row()).getByRole("link", { name: "Open Text model" })).toHaveAttribute("href", hrefFor.systemSection("text-model"));
    expect(within(row()).queryByRole("button")).toBeNull();
  });

  it("a refused start says so", async () => {
    await mount(past({ count: 5 }));
    vi.spyOn(api, "startDraftPast").mockRejectedValue(new Error("[sample] busy"));
    fireEvent.click(screen.getByRole("button", { name: "Draft notes for past recordings" }));
    await waitFor(() => expect(row()).toHaveTextContent("Couldn't start: [sample] busy"));
  });

  it("390 px: the button is full width and 44 px tall", async () => {
    await mount(past({ count: 1 }));
    expect(row()).toHaveTextContent("1 recording where you speak has no draft yet");
    expect(within(row()).getByRole("button")).toHaveClass("btn", "sm");
    const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
    expect(css).toContain("@media (max-width: 760px) { .sysnotes .past .btn { flex-basis: 100%; height: 44px; justify-content: center; } }");
  });
});
