/**
 * P5 S5 (#80-10 B, #80-13 A, #80-14, #80-8 ICS): the branches that are not plain markup. [sample] data; `fetch` is stubbed.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ActionItem, Attendee, CalendarEvent, JobDetail, Meeting } from "../api/types";
import { ActionItemsPanel } from "../components/ActionItems";
import { CalendarsCard } from "../components/Calendars";
import { MeetingBox } from "../components/Meeting";
import { sourceOf } from "../lib/history";
import { attendeeNote, coverage, historySub, saidName } from "../lib/meetings";

const json = (body: unknown, status = 200) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const err = (status: number, code: string) => json({ error: code, detail: code, code }, status);

type Call = { method: string; url: string; body: any };
let calls: Call[] = [];
function stub(h: (method: string, url: string, body: any) => Response | undefined) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const method = (init?.method ?? "GET").toUpperCase(), url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    return h(method, url, body) ?? json({ error: "not found" }, 404);
  }));
}
afterEach(() => vi.unstubAllGlobals());

const A = (name: string, o: Partial<Attendee> = {}): Attendee => ({
  id: `a-${name}`, name, email: null, is_self: false, is_organizer: false, invited: true, response: "accepted", attended: true, attended_sec: null,
  source: "calendar", speaker_key: null, talk_sec: null, ...o,
});
const job = (o: Partial<JobDetail> = {}) =>
  ({ id: "j1", filename: "call-sample.wav", audio_sec: 2400, recorded_at: "2026-11-10T10:02:00Z", documents: { status: "none", error: null, files: [] },
    meeting: { id: "m1", title: null, platform: null, attendees: 0, open_action_items: 0 }, ...o }) as unknown as JobDetail;
const EV = (title: string, s: string, e: string): CalendarEvent => ({ account_id: "c1", uid: title, starts_at: s, ends_at: e, title, platform: "teams", has_conference: true, all_day: false, attendees: [] });
const MEET = (o: Partial<Meeting> = {}): Meeting => ({ id: "m1", job_id: "j1", title: null, starts_at: null, ends_at: null, platform: null, detected_app: null, match: null, event: null, attendees: [], ...o });
const ITEM = (o: Partial<ActionItem>): ActionItem => ({ id: "i1", job_id: "j1", meeting_id: "m1", text: "Do it", assignee_id: null, assignee_name: null, status: "open", due: null, t_sec: null, origin: "document", position: 0, created_at: "", updated_at: "", done_at: null, ...o });

describe("lib/meetings", () => {
  it("attendee chip words: declined, talk time, silent, nothing", () => {
    expect(attendeeNote(A("x", { response: "declined", attended: false }))).toEqual({ note: "declined", cls: "off" });
    expect(attendeeNote(A("x", { talk_sec: 552 })).note).toBe("9:12");
    expect(attendeeNote(A("x", { talk_sec: 0 })).note).toBe("silent");
    expect(attendeeNote(A("x", { attended: null })).note).toBeNull();
  });
  it("a said name is split off an unassigned item only", () => {
    expect(saidName("Ask about the beta numbers (Morgan Mock)", false)).toEqual({ text: "Ask about the beta numbers", said: "Morgan Mock" });
    expect(saidName("Ask about the beta numbers (Morgan)", true).said).toBeNull();
    expect(saidName("No name here", false).said).toBeNull();
  });
  it("coverage is the share of the recording the event overlaps; null without a start", () => {
    expect(coverage(EV("a", "2026-11-10T10:00:00Z", "2026-11-10T10:22:00Z"), job())).toBe(50);
    expect(coverage(EV("a", "2026-11-10T10:00:00Z", "2026-11-10T10:22:00Z"), job({ recorded_at: null }))).toBeNull();
  });
  it("History: the line under a meeting title, and Source Meeting", () => {
    expect(historySub({ id: "m", title: "Q4", platform: "teams", attendees: 5, open_action_items: 4 }, "call.wav")).toBe("Teams · 5 attendees · 4 open action items · call.wav");
    expect(historySub({ id: "m", title: "Q4", platform: null, attendees: 1, open_action_items: 0 }, "call.wav")).toBe("1 attendee · no action items · call.wav");
    expect(sourceOf({ source: "meeting", channels: 2 })).toBe("meeting");
  });
});

describe("Meeting box (80-10 B)", () => {
  it("no meeting (404 meeting_not_found) shows nothing", async () => {
    stub(() => err(404, "meeting_not_found"));
    const { container } = render(<MeetingBox job={job()} />);
    await waitFor(() => expect(calls.length).toBe(1));
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
  it("two events overlap: pick one and link it", async () => {
    const cands = [EV("Q4 launch sync", "2026-11-10T10:00:00Z", "2026-11-10T10:45:00Z"), EV("Design review", "2026-11-10T10:30:00Z", "2026-11-10T11:00:00Z")];
    stub((m, url) => (m === "GET" && url === "/api/jobs/j1/meeting" ? json(MEET({ match: "suggested", candidates: cands })) : m === "PUT" ? json(MEET({ title: "Design review", event: { account_id: "c1", uid: "Design review" }, match: "manual" })) : undefined));
    render(<MeetingBox job={job()} />);
    await screen.findByText("Which meeting was this?");
    expect(screen.getByText(/covers 100 % of the recording/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Design review/ }));
    fireEvent.click(screen.getByRole("button", { name: "Link this event" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ event: { account_id: "c1", uid: "Design review", starts_at: "2026-11-10T10:30:00Z" } }));
    await screen.findByText("Meeting");
  });
  it("matched: attendee chips say declined / silent / talk time; Unlink asks first", async () => {
    stub((m, url) => (url === "/api/jobs/j1/meeting" && m === "GET" ? json(MEET({ title: "Q4 launch sync", event: { account_id: "c1", uid: "u" }, match: "auto", attendees: [A("Alex Example", { talk_sec: 552 }), A("Owner", { is_self: true }), A("Jordan Demo", { response: "declined", attended: false })] })) : url === "/api/calendars" ? json({ accounts: [{ id: "c1", label: "Work" }] }) : m === "DELETE" ? json(undefined, 204) : undefined));
    const { container } = render(<MeetingBox job={job()} />);
    await screen.findByText("Q4 launch sync · Work calendar · matched automatically");
    expect(screen.getByText("You")).toBeInTheDocument();
    expect(screen.getByText("declined")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Unlink" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getAllByRole("button", { name: "Unlink" })[1]);
    await waitFor(() => expect(container).toBeEmptyDOMElement());
  });
  it("a meeting recording keeps the box after Unlink, so it can be linked again", async () => {
    stub((m, url) => (url === "/api/jobs/j1/meeting" && m === "GET" ? json(MEET({ title: "Q4 launch sync", attendees: [A("Alex Example")] })) : m === "DELETE" ? json(undefined, 204) : undefined));
    render(<MeetingBox job={job({ source: "meeting" })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Unlink" }));
    fireEvent.click(screen.getAllByRole("button", { name: "Unlink" })[1]);
    await screen.findByText("Not linked to a calendar event");
    expect(screen.getByRole("button", { name: "Link to an event…" })).toBeInTheDocument();
  });
});

describe("Action items (80-13 A)", () => {
  it("a failed edit keeps the form and the typed text", async () => {
    stub((m, url) => (url === "/api/jobs/j1/action-items" ? json({ items: [ITEM({})] }) : url === "/api/jobs/j1/meeting" ? json(MEET()) : m === "PATCH" ? err(500, "boom") : undefined));
    render(<ActionItemsPanel job={job()} />);
    fireEvent.click(await screen.findByRole("button", { name: "More actions: Do it" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Edit" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Action item" }), { target: { value: "Do it today" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByRole("alert");
    expect(screen.getByRole("textbox", { name: "Action item" })).toHaveValue("Do it today");
  });
  it("a said name shows on the Unassigned pill; ticking sends status done", async () => {
    stub((m, url) =>
      url === "/api/jobs/j1/action-items" ? json({ items: [ITEM({ text: "Ask about the beta numbers (Morgan)" })] })
      : url === "/api/jobs/j1/meeting" ? json(MEET())
      : m === "PATCH" ? json(ITEM({ status: "done" })) : undefined);
    render(<ActionItemsPanel job={job()} />);
    await screen.findByText("Ask about the beta numbers");
    expect(screen.getByText("said “Morgan”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Done: Ask about the beta numbers" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PATCH")?.body).toEqual({ status: "done" }));
    await screen.findByRole("button", { name: /1 done/ });
  });
  it("Get from Meeting notes → 409 no_document says so", async () => {
    stub((m, url) => (url === "/api/jobs/j1/action-items" ? json({ items: [ITEM({})] }) : url === "/api/jobs/j1/meeting" ? err(404, "meeting_not_found") : m === "POST" ? err(409, "no_document") : undefined));
    render(<ActionItemsPanel job={job()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Get from Meeting notes" }));
    await screen.findByText(/This recording has no Meeting notes yet/);
    expect(screen.queryByRole("alert")).toBeNull();
  });
  it("empty: with Meeting notes offers Get them; without, Generate Meeting notes", async () => {
    stub((_m, url) => (url === "/api/jobs/j1/action-items" ? json({ items: [] }) : url === "/api/jobs/j1/meeting" ? json(MEET()) : undefined));
    const notes = { status: "done", error: null, doc_type: "notes", files: [{ kind: "srs", format: "html", name: "n.html", url: "", host_path: "" }] };
    const { unmount } = render(<ActionItemsPanel job={job({ documents: notes as JobDetail["documents"] })} />);
    await screen.findByRole("button", { name: "Get them from Meeting notes" });
    unmount();
    render(<ActionItemsPanel job={job()} />);
    await screen.findByRole("link", { name: "Generate Meeting notes" });
  });
});

describe("Calendars (80-8, ICS)", () => {
  it("a private address turns the form into Add home-network link, sent with network home", async () => {
    stub((m, _url, b) => (m === "GET" ? json({ accounts: [] }) : b?.network === "home" ? json({ id: "c9", kind: "ics", network: "home", label: "Family", account_hint: "http://192.168.1.50/••••/f.ics", status: "ok", last_sync: null, last_error: null }, 201) : err(422, "private_address")));
    render(<CalendarsCard />);
    await screen.findByText("No calendars yet");
    fireEvent.click(screen.getByRole("button", { name: "Add calendar link" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Calendar link" }), { target: { value: "http://192.168.1.50/owner/f.ics" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await screen.findByText("Home-network address.");
    fireEvent.click(screen.getByRole("button", { name: "Add home-network link" }));
    await screen.findByText("Home network");
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body.network)).toEqual(["internet", "home"]);
  });
  it("not_ics shows the not-a-calendar line", async () => {
    stub((m) => (m === "GET" ? json({ accounts: [] }) : err(422, "not_ics")));
    render(<CalendarsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Add calendar link" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Calendar link" }), { target: { value: "https://calendar.example.com/share/team" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't a calendar (ICS)");
  });
});
