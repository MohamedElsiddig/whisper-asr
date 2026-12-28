/**
 * P12 p12w (approved 19 Nov): the browser side of the web console's Microsoft/Google calendar rows (p12w-1) and the
 * From Teams / From Meet row (p12w-2). The desktop-window parts went with the web view at N3. [sample] data only;
 * `fetch` is stubbed.
 */
import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Attendee, CalendarAccount, JobDetail, Meeting } from "../api/types";
import { CalendarsCard } from "../components/Calendars";
import { MeetingBox } from "../components/Meeting";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const job = (id: string, o: Partial<JobDetail> = {}) =>
  ({ id, filename: `${id}.m4a`, source: "upload", status: "done", audio_sec: 20, language: "en", language_req: "auto", audio_available: true,
    segment_count: 1, created_at: new Date().toISOString(), finished_at: new Date().toISOString(), processing_sec: 1, speed_x: 20, progress: 1,
    segments: [{ idx: 0, start: 0, end: 2, text: "Sample line." }], documents: { status: "none", error: null, files: [] }, model: "whisper-large-v3-turbo", ...o }) as unknown as JobDetail;

afterEach(() => {
  vi.unstubAllGlobals();
});

const ACC = (o: Partial<CalendarAccount>): CalendarAccount => ({
  id: "c1", kind: "microsoft", network: "internet", label: "Work", account_hint: "owner@example.com", status: "ok", last_sync: null, last_error: null,
  held: "device", device: "Alex's Mac", scopes: [], ...o,
});
const ACCS = [ACC({}), ACC({ id: "c2", kind: "google", label: "Projects", held: "server", device: null })];

describe("Calendars: Microsoft / Google rows (p12w-1)", () => {
  it("plain browser: a device row is Disconnect only, the note replaces the sign-in group; waiting / reauth chips", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ accounts: [...ACCS, ACC({ id: "c3", label: "Personal", kind: "google", status: "waiting" })] })));
    render(<CalendarsCard />);
    const work = await screen.findByRole("listitem", { name: "Work" });
    expect(work).toHaveTextContent("On Alex's Mac");
    expect(within(work).queryByRole("button", { name: "Sync now" })).toBeNull();
    expect(within(work).getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
    expect(within(screen.getByRole("listitem", { name: "Projects" })).getByRole("button", { name: "Sync now" })).toBeInTheDocument();
    expect(screen.getByRole("listitem", { name: "Personal" })).toHaveTextContent("Waiting for Alex's Mac");
    expect(screen.getByRole("note")).toHaveTextContent("Open Console… in its menu bar, then System → Calendars");
    expect(screen.queryByRole("button", { name: /Sign in with/ })).toBeNull();
  });
});

const me = { id: "a1", name: "You", email: null, is_self: true, is_organizer: true, invited: true, response: "accepted", attended: true, attended_sec: null, source: "calendar", speaker_key: null, talk_sec: null } as Attendee;
const MEET: Meeting = { id: "m1", job_id: "j1", title: "Q4 launch sync", starts_at: null, ends_at: null, platform: "teams", detected_app: null, match: "auto", event: { account_id: "c1", uid: "u" }, attendees: [me] };
const box = (acc: CalendarAccount, meeting = MEET) => {
  vi.stubGlobal("fetch", vi.fn(async (u: string) => (u === "/api/calendars" ? json({ accounts: [acc] }) : json(meeting))));
  render(<MeetingBox job={job("j1", { source: "meeting" })} />);
};

describe("Meeting box: From Teams / From Meet (p12w-2, UI only until S12)", () => {
  it("a server-held account: the three imports, disabled until the import routes exist", async () => {
    box(ACC({ held: "server", device: null }));
    await screen.findByText("From Teams");
    for (const n of ["Attendance", "Import transcript", "Import recording…"]) expect(screen.getByRole("button", { name: n })).toBeDisabled();
  });
  it("a browser with the sign-in on a Mac: says where to open it; Google says From Meet", async () => {
    box(ACC({ kind: "google" }));
    await screen.findByText("From Meet");
    expect(screen.getByText(/Open this recording in Whisper Dictate .* kept on Alex's Mac\./)).toBeInTheDocument();
  });
  it("no row for a meeting you didn't organise or an ICS calendar", async () => {
    box(ACC({ held: "server" }), { ...MEET, attendees: [{ ...me, is_organizer: false }] });
    await screen.findByText("Q4 launch sync", { exact: false });
    expect(screen.queryByText("From Teams")).toBeNull();
  });
});
