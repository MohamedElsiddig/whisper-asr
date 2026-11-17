/**
 * #80-16 A (owner, 16 Nov) — the web recorder's "link to the calendar event happening now" strip. One test per state
 * (none · request fails · one · starts soon · two overlap · linked) and placement above Record. Every title and name is
 * [sample]; every request is a spy. The upload side (source=meeting, per take, not recovered) is in safe-recording.test.tsx.
 */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setStateForTests } from "../api/store";
import type { CalendarEvent, Health, Settings } from "../api/types";
import { NewTranscription } from "../components/NewTranscription";
import { EventLink } from "../components/EventLink";
import { meetingField, RecorderProvider, useRecorderCtx } from "../lib/RecorderContext";
import { hmRange } from "../lib/meetings";
import { startUpload } from "../lib/upload";
import { useState } from "react";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const flush = async () => {
  for (let i = 0; i < 5; i++) await act(async () => { await Promise.resolve(); });
};
const MIN = 60_000, t0 = Date.now();
const iso = (ms: number) => new Date(ms).toISOString();
const people = ["Alex Example", "Sam Sample", "Riley Test", "Jordan Demo", "Owner"].map((name) => ({ name, email: null }));
const Q4: CalendarEvent = { account_id: "cal_work", uid: "ev-q4", starts_at: iso(t0 - 10 * MIN), ends_at: iso(t0 + 35 * MIN), title: "Q4 launch sync", platform: "teams", has_conference: true, all_day: false, attendees: people };
const DR: CalendarEvent = { account_id: "cal_personal", uid: "ev-dr", starts_at: iso(t0 - 5 * MIN), ends_at: iso(t0 + 40 * MIN), title: "Design review", platform: "meet", has_conference: true, all_day: false, attendees: people.slice(0, 3) };
const ACCOUNTS = [{ id: "cal_work", label: "Work" }, { id: "cal_personal", label: "Personal" }];

function mount(now: () => Response) {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const u = String(input);
    if (u === "/api/calendar/now?margin_min=5") return now();
    if (u === "/api/calendars") return json({ accounts: ACCOUNTS });
    if (u === "/api/consent") return json({ acknowledged_at: "2026-11-11T10:00:00Z", version: 1, text: { en: "", ar: "" } });
    return json({});
  }));
  act(() => setStateForTests({ settings: { final_model: "turbo" } as unknown as Settings, health: { worker: { online: true }, app: { uptime_sec: 1 }, queue: { waiting: 0 }, limits: { max_upload_mb: 5000 } } as unknown as Health, jobs: [], jobsLoaded: true, workers: null, details: {} }));
  window.history.replaceState(null, "", "#/");
  return render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
}
const strip = () => document.querySelector(".evl") as HTMLElement | null;

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("#80-16 the calendar event strip", () => {
  it("no event now: nothing is shown (= today)", async () => {
    mount(() => json({ items: [] }));
    await flush();
    expect(strip()).toBeNull();
  });

  it("calendars not set up / the request fails: nothing is shown", async () => {
    mount(() => json({ error: "boom" }, 500));
    await flush();
    expect(strip()).toBeNull();
  });

  it("one event: title · now, time / platform · calendar · invited, above Record; Link → Linked to; Unlink → back", async () => {
    mount(() => json({ items: [Q4] }));
    const link = await screen.findByRole("button", { name: "Link to Q4 launch sync" });
    const s = strip()!;
    expect(s).not.toHaveAttribute("role"); // S3: only the words are announced, not the button
    expect(s.querySelector(".tx")).toHaveAttribute("role", "status");
    expect(s).toHaveTextContent(`Q4 launch sync · now, ${hmRange(Q4.starts_at, Q4.ends_at)}Teams · Work calendar · 5 invited`);
    expect(s.nextElementSibling).toHaveClass("acts-r"); // directly above the Record row
    fireEvent.click(link);
    expect(strip()).toHaveClass("on");
    expect(strip()).toHaveTextContent(`Linked to Q4 launch sync${hmRange(Q4.starts_at, Q4.ends_at)} · Teams · its title and 5 invitees go with this recording`);
    const unlink = screen.getByRole("button", { name: "Unlink Q4 launch sync" });
    expect(unlink).toHaveFocus();
    fireEvent.click(unlink);
    expect(strip()).not.toHaveClass("on");
    expect(screen.getByRole("button", { name: "Link to Q4 launch sync" })).toHaveFocus();
  });

  it("starts within 5 min: starts in 4 min", async () => {
    mount(() => json({ items: [{ ...Q4, starts_at: iso(Date.now() + 4 * MIN - 1000) }] }));
    await screen.findByRole("button", { name: "Link to Q4 launch sync" });
    expect(strip()).toHaveTextContent("Q4 launch sync · starts in 4 min");
  });

  it("two overlap: 2 events now · Link ▾ menu picks one (keyboard: arrows, Esc returns focus)", async () => {
    mount(() => json({ items: [Q4, DR] }));
    const toggle = await screen.findByRole("button", { name: "Link" });
    expect(strip()).toHaveTextContent("2 events nowQ4 launch sync · Design review");
    expect(toggle).toHaveAttribute("aria-haspopup", "menu");
    fireEvent.click(toggle);
    const menu = screen.getByRole("menu", { name: "Link to" });
    const items = within(menu).getAllByRole("menuitem");
    expect(items[0]).toHaveFocus();
    expect(items[1]).toHaveTextContent(`Design review${hmRange(DR.starts_at, DR.ends_at)} · Google Meet · Personal calendar`);
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(toggle).toHaveFocus();
    fireEvent.click(toggle);
    fireEvent.click(within(screen.getByRole("menu")).getAllByRole("menuitem")[1]);
    expect(strip()).toHaveTextContent("Linked to Design review");
    expect(strip()).toHaveTextContent("its title and 3 invitees go with this recording");
  });
});

describe("#80-16 refresh and stale links", () => {
  let items: CalendarEvent[] = [];
  let calls = 0;
  function Remount() {
    const [k, setK] = useState(0);
    const { event } = useRecorderCtx();
    return (
      <>
        <button onClick={() => setK(k + 1)}>remount</button>
        <output data-testid="linked">{event?.title ?? "none"}</output>
        <EventLink key={k} />
      </>
    );
  }
  const go = (first: CalendarEvent[]) => {
    items = first;
    calls = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).startsWith("/api/calendar/now")) return calls++, json({ items });
      return json({ accounts: ACCOUNTS });
    }));
    return render(<RecorderProvider confirmFn={() => true}><Remount /></RecorderProvider>);
  };
  const visible = () => act(() => void document.dispatchEvent(new Event("visibilitychange")));

  it("W3: coming back to the tab reads /now again (and stops listening once gone)", async () => {
    const { unmount } = go([]);
    await flush();
    expect(strip()).toBeNull();
    items = [Q4];
    visible();
    await screen.findByRole("button", { name: "Link to Q4 launch sync" });
    unmount();
    const n = calls;
    visible();
    await flush();
    expect(calls).toBe(n);
  });

  it("S1: no poll while linked; W1: Record (a fresh read) drops a linked event /now no longer returns unless it is running", async () => {
    const soon = { ...Q4, starts_at: iso(Date.now() + 4 * MIN), ends_at: iso(Date.now() + 49 * MIN) };
    go([soon]);
    fireEvent.click(await screen.findByRole("button", { name: "Link to Q4 launch sync" }));
    const n = calls;
    visible();
    await flush();
    expect(calls).toBe(n); // S1
    items = [];
    fireEvent.click(screen.getByText("remount")); // the recorder panel mounts at Record
    await flush();
    expect(screen.getByTestId("linked")).toHaveTextContent("none"); // cancelled before it started
  });

  it("W1: a running linked event stays linked even when /now no longer returns it", async () => {
    go([Q4]);
    fireEvent.click(await screen.findByRole("button", { name: "Link to Q4 launch sync" }));
    items = [];
    fireEvent.click(screen.getByText("remount"));
    await flush();
    expect(screen.getByTestId("linked")).toHaveTextContent("Q4 launch sync");
  });
});

describe("#80-16 W2 the upload never loses the take", () => {
  it("clamps the meeting field to the server's limits", () => {
    const many = Array.from({ length: 320 }, (_, i) => ({ name: i === 0 ? "  " : `P${i} ${"x".repeat(130)}`, email: i === 1 ? `${"e".repeat(260)}@x.io` : null }));
    const m = meetingField({ ...Q4, title: "T".repeat(250), attendees: many });
    expect(m.title).toHaveLength(200);
    expect(m.event.title).toHaveLength(200);
    expect(m.event.attendees).toHaveLength(300);
    expect(m.event.attendees[0].name).toMatch(/^P1 /); // the empty name is gone
    expect(m.event.attendees[0].name).toHaveLength(120);
    expect(m.event.attendees[0].email).toBeNull(); // too long to be kept
  });

  it("a 422 on a meeting upload is sent once more as source=record without `meeting`", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({})));
    const sent: FormData[] = [];
    const answers: [number, unknown][] = [[422, { error: "meeting is larger than 64 KB", code: "invalid" }], [201, { id: "j7", status: "queued" }], [422, { error: "bad language" }]];
    vi.stubGlobal("XMLHttpRequest", class {
      status = 0; responseText = ""; upload = { onprogress: null }; onload: (() => void) | null = null;
      open() {}
      setRequestHeader() {}
      abort() {}
      send(fd: FormData) {
        sent.push(fd);
        [this.status, this.responseText] = [answers[sent.length - 1][0], JSON.stringify(answers[sent.length - 1][1])];
        queueMicrotask(() => this.onload?.());
      }
    });
    const j = await startUpload(new Blob(["x"]), "r.webm", { language: "auto", prompt: "", source: "meeting", meeting: meetingField(Q4) });
    expect(j?.id).toBe("j7");
    expect(sent.map((f) => [f.get("source"), f.has("meeting")])).toEqual([["meeting", true], ["record", false]]);
    // a plain recording's 422 is not retried
    expect(await startUpload(new Blob(["x"]), "r.webm", { language: "auto", prompt: "", source: "record" })).toBeNull();
    expect(sent).toHaveLength(3);
  });
});
