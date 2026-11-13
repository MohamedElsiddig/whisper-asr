/**
 * #78 P4 Speakers (approved 11 Nov) — the console side of S1: bubbles (78-1 C), Name a speaker (78-2), consent
 * (78-3), a line's speaker (78-4), the Speakers tab (78-5), the strip and `no_engine` (78-6), People (78-11 C / 78-12),
 * History's "Who spoke" (78-14) and the suggested name (A87). Every name and line is [sample]; `fetch` is stubbed.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getState, setStateForTests } from "../api/store";
import { emitChange } from "./changeFeed";
import type { Job, JobDetail, JobSpeaker, Person, Segment, Settings } from "../api/types";
import { JobCard } from "../components/JobCard";
import { Snippet } from "../components/Snippet";
import { SpeakersPanel } from "../components/Speakers";
import { PeoplePage } from "../pages/People";
import { transcriptText, transcriptWithTimestamps } from "../lib/format";
import { hitClass, slotClass, speakerStatus } from "../lib/speakers";
import { HistoryPage } from "../pages/History";

const json = (body: unknown, status = 200) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

const SPK = (o: Partial<JobSpeaker>): JobSpeaker => ({
  key: "s1", lane: "mono", ordinal: 1, name: "Speaker 1", label: null, person: null, match: null, match_score: null,
  talk_sec: 60, segments: 2, can_enrol: true, enrol_block: null, remembered: false, suggestion: null, ...o,
});
const SARA = SPK({ key: "s1", ordinal: 1, name: "Sara", person: { id: "p-sara", name: "Sara", is_me: false }, match: "auto", match_score: 0.86 });
const ME = SPK({ key: "s2", ordinal: 2, name: "You", person: { id: "p-me", name: "You", is_me: true }, match: "manual", talk_sec: 30 });
const S3 = SPK({ key: "s3", ordinal: 3, name: "Speaker 3", segments: 1, talk_sec: 14, suggestion: { name: "Nadia", quote: "I'm Nadia from the north beds" } });
const SEGS: Segment[] = [
  { idx: 0, start: 0, end: 10, text: "Okay, let's start.", speaker_key: "s1", speaker_name: "Sara", speaker_manual: false },
  { idx: 1, start: 10, end: 20, text: "Six weekends left.", speaker_key: "s1", speaker_name: "Sara", speaker_manual: false },
  { idx: 2, start: 20, end: 30, text: "I drafted a plan.", speaker_key: "s2", speaker_name: "You", speaker_manual: true },
  { idx: 3, start: 30, end: 44, text: "I can bring four people.", speaker_key: "s3", speaker_name: "Speaker 3", speaker_manual: false },
];

const job = (o: Partial<JobDetail> = {}): JobDetail =>
  ({
    id: "j1", filename: "garden-meeting.m4a", source: "upload", size_bytes: 1, audio_sec: 312, language_req: "en", language: "en",
    language_source: "chosen", prompt: "", status: "done", progress: 1, eta_sec: null, queue_position: null, error: null,
    created_at: "2026-11-11T09:00:00Z", started_at: null, finished_at: "2026-11-11T09:01:00Z", processing_sec: 10, speed_x: 20,
    segment_count: SEGS.length, audio_available: true, documents: { status: "none", error: null, files: [] }, model: "turbo",
    speakers: { status: "done", error: null, model: "sample-engine", at: "2026-11-11T09:02:00Z", count: 3, hint: null },
    segments: SEGS, speakers_list: [SARA, ME, S3], ...o,
  }) as unknown as JobDetail;

const PEOPLE: Person[] = [
  { id: "p-me", name: "You", is_me: true, recognise: true, recognise_ha: true, consent_at: "2026-11-04T10:00:00Z", recordings: 14, voiceprints: [{ id: "v1", seconds: 127, source: "job", job_id: "j1", created_at: "2026-11-04T10:00:00Z" }] },
  { id: "p-sara", name: "Sara", is_me: false, recognise: true, recognise_ha: false, consent_at: "2026-11-04T10:00:00Z", recordings: 6, voiceprints: [{ id: "v2", seconds: 142, source: "job", job_id: "j1", created_at: "2026-11-04T10:00:00Z" }] },
  { id: "p-lina", name: "Lina", is_me: false, recognise: false, recognise_ha: false, consent_at: null, recordings: 2, voiceprints: [] },
];

type Handler = (url: string, init?: RequestInit) => Response | undefined;
function stub(handler: Handler = () => undefined) {
  const f = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const hit = handler(url, init);
    if (hit) return hit;
    if (url === "/api/people") return json(PEOPLE);
    if (url.startsWith("/api/jobs/j1") && (!init?.method || init.method === "GET")) return json(job());
    return json({ error: `no stub for ${url}` }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
const calls = (f: ReturnType<typeof stub>, url: string, method: string) => f.mock.calls.filter(([u, i]) => String(u) === url && i?.method === method);
const body = (c: unknown[]) => JSON.parse(String((c[1] as RequestInit).body));

beforeEach(() => {
  window.history.replaceState(null, "", "#/job/j1");
  act(() => setStateForTests({ settings: { default_language: "en" } as Settings }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("lib/speakers", () => {
  it("colours by ordinal (slot 9 wraps), You is primary; the status says 86% match (78-5 answer 8)", () => {
    expect(slotClass(SARA)).toBe("sp-c1");
    expect(slotClass(ME)).toBe("sp-you");
    expect(slotClass(SPK({ ordinal: 9 }))).toBe("sp-c1");
    expect(speakerStatus(SARA)).toBe("Recognised · 86% match");
    expect(speakerStatus(ME)).toBe("This is you");
    expect(speakerStatus(S3)).toBe("Not named yet");
    expect(speakerStatus(SPK({ label: "Nadia", match: "manual" }))).toBe("Named by you");
  });
  it("78-14: a hit's name filter (Anyone, a person, Speaker not named) and its chip colour", () => {
    expect(hitClass("Speaker 3")).toBe("sp-c3");
    expect(hitClass("You")).toBe("sp-you");
  });
  it("78-13: Copy names the speaker at each change, timestamps on every line", () => {
    expect(transcriptText(SEGS)).toBe("Sara: Okay, let's start.\nSix weekends left.\nYou: I drafted a plan.\nSpeaker 3: I can bring four people.");
    expect(transcriptWithTimestamps(SEGS.slice(0, 1))).toBe("[00:00] Sara: Okay, let's start.");
  });
  it("the 8-slot palette keeps ≥ 4.5:1 text on its own tint in both themes", () => {
    const lum = (hex: string) => {
      const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
      return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    };
    const ratio = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
    for (const sel of [":root { --s1:", "[data-theme=dark] { --s1:"]) {
      const block = css.slice(css.indexOf(sel), css.indexOf("}", css.indexOf(sel)));
      for (let n = 1; n <= 8; n++) {
        const fg = block.match(new RegExp(`--s${n}:(#[0-9a-f]{6})`))![1];
        const bg = block.match(new RegExp(`--s${n}s:(#[0-9a-f]{6})`))![1];
        expect(ratio(fg, bg), `${sel} s${n}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });
});

describe("78-1 C bubbles + 78-2 / 78-4 / A87 on the transcript", () => {
  it("one bubble per line, a name on the first line of each turn, You on the right, moved lines tagged", () => {
    stub();
    const { container } = render(<JobCard job={job()} onNew={() => {}} />);
    const ol = container.querySelector("ol.segs.chat")!;
    const lis = [...ol.querySelectorAll("li[data-idx]")];
    expect(lis.map((l) => l.className.split(" ").filter((c) => /^(bub|me|cont|sp-)/.test(c)).join(" "))).toEqual([
      "bub sp-c1", "bub sp-c1 cont", "bub sp-you me", "bub sp-c3",
    ]);
    expect(within(ol as HTMLElement).getAllByRole("button", { name: /^Speaker: .* — rename$/ }).map((b) => b.textContent)).toEqual(["Sara", "You", "Speaker 3"]);
    expect(lis[2]).toHaveTextContent("moved");
    expect(lis[0]).not.toHaveTextContent("moved");
  });

  it("without speakers the lines are one neutral group with no names (no jump when names arrive)", () => {
    stub();
    const plain = SEGS.map(({ idx, start, end, text }) => ({ idx, start, end, text }));
    const { container } = render(<JobCard job={job({ segments: plain, speakers_list: [], speakers: undefined })} onNew={() => {}} />);
    const lis = [...container.querySelectorAll("ol.segs.chat li[data-idx]")];
    expect(lis[0].className).toContain("sp-none");
    expect(lis.filter((l) => !l.classList.contains("cont"))).toHaveLength(1);
    expect(container.querySelector(".bname")).toBeNull();
  });

  it("78-2: a typed new name renames every line (person_name creates the person); Enter saves", async () => {
    const f = stub((u, i) => (u === "/api/jobs/j1/speakers/s3" && i?.method === "PATCH" ? json({ ...S3, name: "Nadia", person: { id: "p-n", name: "Nadia", is_me: false } }) : undefined));
    render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Speaker: Speaker 3 — rename" }));
    const dlg = await screen.findByRole("dialog", { name: "Name Speaker 3" });
    const field = within(dlg).getByLabelText("Name");
    await waitFor(() => expect(field).toHaveFocus());
    fireEvent.change(field, { target: { value: "Nadia" } });
    expect(within(dlg).getByRole("button", { name: /New person “Nadia”/ })).toHaveAttribute("aria-pressed", "true");
    expect(within(dlg).getByText("Renames all 1 line of Speaker 3 in this recording.")).toBeInTheDocument();
    fireEvent.submit(field.closest("form")!);
    await waitFor(() => expect(calls(f, "/api/jobs/j1/speakers/s3", "PATCH")).toHaveLength(1));
    expect(body(calls(f, "/api/jobs/j1/speakers/s3", "PATCH")[0])).toEqual({ person_name: "Nadia" });
  });

  it("78-2 → 78-3: Remember this voice opens the consent dialog; Remember voice waits for the agreed tick", async () => {
    const f = stub((u, i) => {
      if (u === "/api/jobs/j1/speakers/s3" && i?.method === "PATCH") return json({ ...S3, person: { id: "p-lina", name: "Lina", is_me: false } });
      if (u === "/api/people/p-lina" && i?.method === "PATCH") return json(PEOPLE[2]);
      if (u === "/api/people/p-lina/voiceprints" && i?.method === "POST") return json(PEOPLE[2], 201);
      return undefined;
    });
    render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Speaker: Speaker 3 — rename" }));
    const dlg = await screen.findByRole("dialog", { name: "Name Speaker 3" });
    fireEvent.click(await within(dlg).findByRole("button", { name: /Lina/ }));
    fireEvent.click(within(dlg).getByRole("checkbox", { name: /^Remember this voice/ }));
    fireEvent.click(within(dlg).getByRole("button", { name: "Save" }));
    const consent = await screen.findByRole("dialog", { name: "Remember Lina's voice?" });
    expect(consent).toHaveAttribute("aria-modal", "true");
    const go = within(consent).getByRole("button", { name: "Remember voice" });
    expect(go).toBeDisabled();
    fireEvent.click(within(consent).getByRole("checkbox", { name: /Lina agreed/ }));
    fireEvent.click(go);
    await waitFor(() => expect(calls(f, "/api/people/p-lina/voiceprints", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/people/p-lina", "PATCH")[0])).toEqual({ consent: true });
    expect(body(calls(f, "/api/people/p-lina/voiceprints", "POST")[0])).toEqual({ job_id: "j1", key: "s3" });
    expect(await screen.findByText("Lina's voice remembered.")).toBeInTheDocument();
  });

  it("78-4: the line ▾ menu moves one line (menuitemradio), New speaker sends `new`", async () => {
    const f = stub((u, i) => (u.startsWith("/api/jobs/j1/segments/") && i?.method === "PATCH" ? json({ ...SEGS[1], speaker_manual: true }) : undefined));
    render(<JobCard job={job()} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Change the speaker of the line at 00:10" }));
    const menu = await screen.findByRole("menu", { name: "Speaker for the line at 00:10" });
    expect(within(menu).getByRole("menuitemradio", { name: /Sara/ })).toHaveAttribute("aria-checked", "true");
    await waitFor(() => expect(within(menu).getByRole("menuitemradio", { name: /Sara/ })).toHaveFocus());
    fireEvent.click(within(menu).getByRole("menuitemradio", { name: /Speaker 3/ }));
    await waitFor(() => expect(calls(f, "/api/jobs/j1/segments/1/speaker", "PATCH")).toHaveLength(1));
    expect(body(calls(f, "/api/jobs/j1/segments/1/speaker", "PATCH")[0])).toEqual({ key: "s3" });
  });

  it("A87: a pending suggestion shows once, on the speaker's first group; the enrol reason is the real one", async () => {
    stub();
    const segs = [...SEGS, { idx: 4, start: 44, end: 50, text: "Back to Sara.", speaker_key: "s1", speaker_name: "Sara" }, { idx: 5, start: 50, end: 60, text: "Me again.", speaker_key: "s3", speaker_name: "Speaker 3" }];
    const nofp = { ...S3, can_enrol: false, enrol_block: "no_fingerprint" as const, talk_sec: 30 };
    render(<JobCard job={job({ segments: segs, speakers_list: [SARA, ME, nofp] })} onNew={() => {}} />);
    expect(screen.getAllByText("Nadia?")).toHaveLength(1);
    fireEvent.click(screen.getAllByRole("button", { name: "Speaker: Speaker 3 — rename" })[0]);
    const dlg = await screen.findByRole("dialog", { name: "Name Speaker 3" });
    expect(within(dlg).getByRole("checkbox", { name: /^Remember this voice/ })).toBeDisabled();
    expect(within(dlg).getByText(/No voice fingerprint for this speaker/)).toBeInTheDocument();
  });

  it("A87: the suggested name sits on the speaker's chip with Use / Dismiss", async () => {
    const f = stub((u, i) => (u.includes("/suggestion/") && i?.method === "POST" ? json({ ...S3, suggestion: null, name: "Nadia" }) : undefined));
    render(<JobCard job={job()} onNew={() => {}} />);
    expect(screen.getByText("Nadia?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Use the name Nadia for Speaker 3" }));
    await waitFor(() => expect(calls(f, "/api/jobs/j1/speakers/s3/suggestion/accept", "POST")).toHaveLength(1));
  });
});

describe("78-6 states and the engine that isn't installed yet", () => {
  it("running: a status strip says names appear when done", () => {
    stub();
    render(<JobCard job={job({ speakers: { status: "running", error: null, model: null, at: null, count: null, hint: null }, speakers_list: [] })} onNew={() => {}} />);
    expect(screen.getByText("Finding speakers…").closest("[role=status]")).toHaveTextContent("names appear on the lines when it's done");
  });
  it("failed: a red strip with Try again; the transcript is fine", async () => {
    const f = stub((u, i) => (u === "/api/jobs/j1/speakers/run" && i?.method === "POST" ? json(job(), 202) : undefined));
    render(<JobCard job={job({ speakers: { status: "failed", error: "RuntimeError", model: null, at: null, count: null, hint: null } })} onNew={() => {}} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Couldn't find speakers — RuntimeError. The transcript is fine.");
    fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(calls(f, "/api/jobs/j1/speakers/run", "POST")).toHaveLength(1));
  });
  it("skipped (no_engine): a quiet strip says why, and Re-run ▾ has no Find speakers", async () => {
    stub();
    render(<JobCard job={job({ speakers: { status: "skipped", error: "no_engine", model: null, at: null, count: null, hint: null }, speakers_list: [] })} onNew={() => {}} />);
    expect(screen.getByText("Speakers not looked for").closest("[role=status]")).toHaveTextContent("the speaker engine isn't installed on this server yet");
    fireEvent.click(screen.getByRole("button", { name: "More re-run languages" }));
    await screen.findByRole("menu");
    expect(screen.queryByRole("menuitem", { name: /Find speakers/ })).toBeNull();
  });
  it("skipped (no_engine) but the server now has an engine: no strip, Re-run ▾ offers Find speakers", async () => {
    stub();
    act(() => setStateForTests({ settings: { default_language: "en", speakers_engine: true } as Settings }));
    render(<JobCard job={job({ speakers: { status: "skipped", error: "no_engine", model: null, at: null, count: null, hint: null }, speakers_list: [] })} onNew={() => {}} />);
    expect(screen.queryByText("Speakers not looked for")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "More re-run languages" }));
    expect(await screen.findByRole("menuitem", { name: /Find speakers/ })).toBeInTheDocument();
  });
  it("never asked (none): Re-run ▾ → Find speakers answers 409 no_engine with a clear sentence", async () => {
    stub((u, i) => (u === "/api/jobs/j1/speakers/run" && i?.method === "POST" ? json({ error: "no speaker engine is installed", detail: "no speaker engine is installed", code: "no_engine" }, 409) : undefined));
    render(<JobCard job={job({ speakers: { status: "none", error: null, model: null, at: null, count: null, hint: null }, speakers_list: [] })} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "More re-run languages" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Find speakers/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("the speaker engine isn't installed on this server");
  });
});

it("409 already_enrolled reads as a plain sentence", async () => {
  const { speakersError } = await import("../lib/speakers");
  const { ApiError } = await import("../api/client");
  expect(speakersError(new ApiError(409, "x", "x", { code: "already_enrolled" }))).toBe("This voice from this recording is already remembered.");
});

describe("78-5 the Speakers tab", () => {
  it("a row per speaker: chip, recognised %, talk time, lines, Remember voice; footer explains merge", () => {
    stub();
    render(<SpeakersPanel job={job()} />);
    expect(screen.getByRole("heading", { name: "3 speakers" })).toBeInTheDocument();
    expect(screen.getByText("Recognised · 86% match")).toBeInTheDocument();
    const rows = screen.getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("✓ Remembered")).toBeInTheDocument();
    expect(within(rows[2]).getByRole("button", { name: "Remember voice" })).toBeInTheDocument();
    expect(within(rows[0]).getByText(/1:00 · 58%/)).toBeInTheDocument();
    expect(screen.getByText(/Wrong split\?/)).toBeInTheDocument();
  });
  it("a speaker whose voice was remembered from this recording shows ✓ Remembered, not the button", () => {
    stub();
    render(<SpeakersPanel job={job({ speakers_list: [SARA, { ...ME, remembered: true }, S3] })} />);
    const row = screen.getAllByRole("row")[2];
    expect(within(row).getByText("✓ Remembered")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: "Remember voice" })).toBeNull();
  });
  it("can't remember: too little speech, Find speakers again (opens Re-run speakers), audio deleted; no button while running", () => {
    stub();
    const no = (key: string, ordinal: number, enrol_block: JobSpeaker["enrol_block"]) => SPK({ key, ordinal, name: `Speaker ${ordinal}`, can_enrol: false, enrol_block, talk_sec: 556 });
    const speakers_list = [no("s1", 1, "short"), no("s2", 2, "no_fingerprint"), no("s3", 3, "audio_gone")];
    const { unmount } = render(<SpeakersPanel job={job({ speakers_list })} />);
    const rows = screen.getAllByRole("row").slice(1);
    expect(within(rows[0]).getByText("too little speech")).toBeInTheDocument();
    expect(within(rows[2]).getByText("audio deleted")).toBeInTheDocument();
    fireEvent.click(within(rows[1]).getByRole("button", { name: "Find speakers again to remember" }));
    expect(screen.getByRole("dialog", { name: "Re-run speakers" })).toBeInTheDocument();
    unmount();
    render(<SpeakersPanel job={job({ speakers_list, speakers: { status: "running", error: null, model: null, at: null, count: null, hint: null } })} />);
    expect(screen.queryByRole("button", { name: "Find speakers again to remember" })).toBeNull();
    expect(screen.getByText("no voice fingerprint")).toBeInTheDocument();
  });
  it("a `people` change (a voiceprint forgotten on the People page) re-reads open recordings: ✓ Remembered goes", async () => {
    const f = stub();
    act(() => setStateForTests({ details: { j1: job({ speakers_list: [SARA, { ...ME, remembered: true }, S3] }) } }));
    emitChange("people");
    await waitFor(() => expect(getState().details.j1.speakers_list?.[1].remembered).toBe(false));
    expect(f.mock.calls.some(([u]) => String(u) === "/api/jobs/j1")).toBe(true);
  });
  it("Re-run speakers: How many people spoke? sends `num`", async () => {
    const f = stub((u, i) => (u === "/api/jobs/j1/speakers/run" && i?.method === "POST" ? json(job(), 202) : undefined));
    render(<SpeakersPanel job={job()} />);
    fireEvent.click(screen.getByRole("button", { name: /Re-run speakers/ }));
    const pop = screen.getByRole("dialog", { name: "Re-run speakers" });
    fireEvent.click(within(pop).getByRole("button", { name: "3" }));
    fireEvent.click(within(pop).getByRole("button", { name: "Re-run" }));
    await waitFor(() => expect(calls(f, "/api/jobs/j1/speakers/run", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/jobs/j1/speakers/run", "POST")[0])).toEqual({ num: 3 });
  });
  it("⋯ → Merge into… opens the merge choice and posts {from, into}", async () => {
    const f = stub((u, i) => (u === "/api/jobs/j1/speakers/merge" && i?.method === "POST" ? json([SARA, ME]) : undefined));
    render(<SpeakersPanel job={job()} />);
    fireEvent.click(screen.getByRole("button", { name: "More for Speaker 3" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "Merge into…" }));
    const dlg = await screen.findByRole("dialog", { name: "Name Speaker 3" });
    fireEvent.click(within(dlg).getByRole("radio", { name: "Sara" }));
    fireEvent.click(within(dlg).getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(calls(f, "/api/jobs/j1/speakers/merge", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/jobs/j1/speakers/merge", "POST")[0])).toEqual({ from: ["s3"], into: "s1" });
  });
  it("running: skeleton rows, busy", () => {
    stub();
    render(<SpeakersPanel job={job({ speakers: { status: "running", error: null, model: null, at: null, count: null, hint: null }, speakers_list: [] })} />);
    expect(screen.getByText(/Finding speakers…/)).toBeInTheDocument();
    expect(document.querySelector("table[aria-busy=true]")).not.toBeNull();
  });
});

describe("78-11 C / 78-12 the People page", () => {
  it("lists people with voices, switches only with a voice, details, and Forget all voices with a confirm", async () => {
    const f = stub((u, i) => (u === "/api/voices/forget" && i?.method === "POST" ? json({ voiceprints: 2, centroids: 5 }) : undefined));
    render(<PeoplePage />);
    expect(await screen.findByText("Sara")).toBeInTheDocument();
    expect(screen.getByText("Remember a voice to recognise Lina")).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Recognise Sara in recordings" })).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("button", { name: "Details for Sara" }));
    expect(screen.getByText(/Sara agreed on 4 Nov/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Forget all voices…" }));
    const confirm = screen.getByRole("alertdialog");
    expect(confirm).toHaveTextContent("This deletes 2 voiceprints");
    fireEvent.click(within(confirm).getByRole("button", { name: "Forget all voices" }));
    await waitFor(() => expect(calls(f, "/api/voices/forget", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/voices/forget", "POST")[0])).toEqual({ confirm: true });
    expect(await screen.findByText(/All voices forgotten — 2 voiceprints and 5 recording fingerprints deleted/)).toBeInTheDocument();
  });
  it("empty: No people yet", async () => {
    stub((u) => (u === "/api/people" ? json([]) : undefined));
    render(<PeoplePage />);
    expect(await screen.findByText("No people yet")).toBeInTheDocument();
  });
  it("Add person posts the name", async () => {
    const f = stub((u, i) => (u === "/api/people" && i?.method === "POST" ? json(PEOPLE[2], 201) : undefined));
    render(<PeoplePage />);
    fireEvent.click(await screen.findByRole("button", { name: "Add person" }));
    fireEvent.change(screen.getByRole("textbox", { name: "New person's name" }), { target: { value: "Omar" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls(f, "/api/people", "POST")).toHaveLength(1));
    expect(body(calls(f, "/api/people", "POST")[0])).toEqual({ name: "Omar", is_me: false });
  });
});

describe("P4 S4: voice samples, find in past recordings, voice clips", () => {
  const openDetails = async (name: string) => fireEvent.click(await screen.findByRole("button", { name: `Details for ${name}` }));
  it("Find in past recordings lists suggestions with a score; only “This is Sara” names one", async () => {
    const m = { job_id: "j2", filename: "weekly-sync.m4a", key: "s2", name: "Speaker 2", talk_sec: 75, score: 0.82, person: null };
    const f = stub((u, i) =>
      u === "/api/people/p-sara/match" && i?.method === "POST" ? json({ matches: [m] })
      : u === "/api/jobs/j2/speakers/s2" && i?.method === "PATCH" ? json(SPK({ key: "s2" }))
      : undefined);
    render(<PeoplePage />);
    await openDetails("Sara");
    fireEvent.click(screen.getByRole("button", { name: "Find in past recordings" }));
    expect(await screen.findByText(/Sara may be in 1 more recording/)).toBeInTheDocument();
    expect(screen.getByText(/Speaker 2 · 1:15 · 82% match/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Play Speaker 2 in weekly-sync.m4a" })).toBeInTheDocument();
    expect(f.mock.calls.filter(([, i]) => i?.method === "PATCH")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "This is Sara" }));
    await waitFor(() => expect(calls(f, "/api/jobs/j2/speakers/s2", "PATCH")).toHaveLength(1));
    expect(body(calls(f, "/api/jobs/j2/speakers/s2", "PATCH")[0])).toEqual({ person_id: "p-sara" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "This is Sara" })).toBeNull());
  });
  it("no voiceprint: a plain sentence", async () => {
    stub((u) => (u === "/api/people/p-sara/match" ? json({ error: "x", code: "no_voiceprint" }, 409) : undefined));
    render(<PeoplePage />);
    await openDetails("Sara");
    fireEvent.click(screen.getByRole("button", { name: "Find in past recordings" }));
    expect(await screen.findByText("Remember a voice for this person first.")).toBeInTheDocument();
  });
  it("Record a voice sample: the agreed tick comes first, then consent + upload; too_short and no_engine read plainly", async () => {
    let answer = json({ error: "x", code: "too_short" }, 409);
    const f = stub((u, i) =>
      u === "/api/people/p-lina/voiceprints/sample" ? answer
      : u === "/api/people/p-lina" && i?.method === "PATCH" ? json(PEOPLE[2])
      : undefined);
    render(<PeoplePage />);
    await openDetails("Lina");
    fireEvent.click(screen.getByRole("button", { name: "Record a voice sample…" }));
    const dlg = screen.getByRole("dialog", { name: "Record Lina's voice" });
    const up = within(dlg).getByRole("button", { name: "Upload a file…" });
    expect(up).toBeDisabled();
    expect(within(dlg).getByRole("button", { name: "Start recording" })).toBeDisabled();
    fireEvent.click(within(dlg).getByRole("checkbox", { name: /Lina agreed/ }));
    expect(up).toBeEnabled();
    const pick = () => fireEvent.change(dlg.querySelector("input[type=file]")!, { target: { files: [new File(["x"], "lina.m4a", { type: "audio/mp4" })] } });
    pick();
    expect(await within(dlg).findByText(/at least 10 seconds of speech/)).toBeInTheDocument();
    expect(body(calls(f, "/api/people/p-lina", "PATCH")[0])).toEqual({ consent: true });
    const post = calls(f, "/api/people/p-lina/voiceprints/sample", "POST")[0][1] as RequestInit;
    expect((post.body as FormData).get("file")).toBeInstanceOf(File);
    answer = json({ error: "x", code: "no_engine" }, 409);
    fireEvent.click(within(dlg).getByRole("button", { name: "Try again" })); // the same take, not a new pick
    expect(await within(dlg).findByText(/speaker engine, which isn't installed/)).toBeInTheDocument();
    const posts = calls(f, "/api/people/p-lina/voiceprints/sample", "POST");
    expect(((posts[1][1] as RequestInit).body as FormData).get("file")).toEqual((post.body as FormData).get("file"));
    answer = json(PEOPLE[2], 201);
    pick();
    expect(await screen.findByText("Lina's voice remembered.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(body(calls(f, "/api/people/p-lina", "PATCH").at(-1)!)).toEqual({ recognise: true }); // her first voice
  });
  it("a sample for someone who already has a voice leaves their Recordings switch alone", async () => {
    const f = stub((u) => (u === "/api/people/p-sara/voiceprints/sample" ? json(PEOPLE[1], 201) : undefined));
    render(<PeoplePage />);
    await openDetails("Sara");
    fireEvent.click(screen.getByRole("button", { name: "Record a voice sample…" }));
    fireEvent.change(document.querySelector(".li-dlg input[type=file]")!, { target: { files: [new File(["x"], "s.m4a")] } });
    expect(await screen.findByText("Sara's voice remembered.")).toBeInTheDocument();
    expect(calls(f, "/api/people/p-sara", "PATCH")).toHaveLength(0);
  });
  it("voice Play fetches the clip and hides when the server has no audio (404 audio_gone)", async () => {
    const f = stub((u) => (u.endsWith("/clip") ? json({ error: "x", code: "audio_gone" }, 404) : undefined));
    render(<PeoplePage />);
    await openDetails("Sara");
    fireEvent.click(screen.getByRole("button", { name: "Play this voice of Sara" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Play this voice of Sara" })).toBeNull());
    expect(f.mock.calls.some(([u]) => String(u) === "/api/people/p-sara/voiceprints/v2/clip")).toBe(true);
  });
  it("the Speakers tab plays the speaker's clip; How this works opens", async () => {
    const f = stub((u) => (u.endsWith("/clip") ? json({ error: "x", code: "audio_gone" }, 404) : undefined));
    render(<SpeakersPanel job={job()} />);
    fireEvent.click(screen.getByRole("button", { name: "Play a sample of Sara" }));
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u) === "/api/jobs/j1/speakers/s1/clip")).toBe(true));
    fireEvent.click(screen.getByText("How this works"));
    expect(screen.getByText(/nothing is renamed until you click/)).toBeVisible();
  });
});

describe("78-14 search hits say who said it", () => {
  it("Who spoke sends `speaker` (a person id, you, unnamed) with the word search; hidden in meaning mode", async () => {
    window.history.replaceState(null, "", "#/history?q=four");
    const f = stub((u) => (u === "/api/search" ? json({ hits: [], total: 0, recordings: 0, took_ms: 1, next_cursor: null }) : u.startsWith("/api/jobs") ? json({ items: [], next_cursor: null }) : undefined));
    const { unmount } = render(<HistoryPage />);
    const sel = await screen.findByRole("combobox", { name: "Who spoke" });
    await waitFor(() => expect(within(sel).getByRole("option", { name: "Sara" })).toBeInTheDocument());
    expect(within(sel).getAllByRole("option").map((o) => (o as HTMLOptionElement).value)).toEqual(["", "you", "p-sara", "p-lina", "unnamed"]);
    fireEvent.change(sel, { target: { value: "p-sara" } });
    await waitFor(() => expect(calls(f, "/api/search", "POST").some((c) => body(c).speaker === "p-sara")).toBe(true));
    unmount();
    window.history.replaceState(null, "", "#/history?q=four&by=meaning");
    render(<HistoryPage />);
    await waitFor(() => expect(calls(f, "/api/search", "POST").length).toBeGreaterThan(1));
    expect(screen.queryByRole("combobox", { name: "Who spoke" })).toBeNull();
  });

  it("a name chip leads the words and the link's name", () => {
    render(<Snippet hit={{ job_id: "j1", filename: "garden-meeting.m4a", created_at: "", language: "en", model: null, audio_sec: 1, start: 70, idx: 3, speaker: "Speaker 3", snippet: "I can bring <mark>four</mark> people", score: -1, matched: 1 }} query="four" mixed={false} />);
    const link = screen.getByRole("link");
    expect(link).toHaveAccessibleName("Open garden-meeting.m4a at 01:10: Speaker 3 — I can bring four people");
    expect(link.querySelector(".spk.sp-c3")).toHaveTextContent("Speaker 3");
  });
});

describe("Job typing stays additive", () => {
  it("an older backend without `speakers` still renders the transcript", () => {
    stub();
    const old = job({ speakers: undefined, speakers_list: undefined }) as Job as JobDetail;
    render(<JobCard job={old} onNew={() => {}} />);
    expect(screen.getAllByRole("listitem").length).toBeGreaterThan(0);
  });
});
