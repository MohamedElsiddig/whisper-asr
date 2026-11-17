/**
 * P5 S7 (#80-11 A names review, #80-12 import): the branches that are not plain markup. [sample] data; `fetch` is stubbed.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { JobDetail, NamesProposal } from "../api/types";
import { useMeetingNames } from "../components/MeetingNames";
import { lineUp, namesToApply } from "../lib/meetings";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const err = (status: number, code: string) => json({ error: code, detail: code, code }, status);
let posts: any[] = [];
function stub(h: (method: string, url: string) => Response | undefined) {
  posts = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const method = (init?.method ?? "GET").toUpperCase(), url = String(input);
    if (method === "POST") posts.push(JSON.parse(String(init!.body)));
    return h(method, url) ?? json({ error: "not found" }, 404);
  }));
}
afterEach(() => vi.unstubAllGlobals());

const job = (o: Partial<JobDetail> = {}) =>
  ({ id: "j1", filename: "call-sample.wav", meeting: { id: "m1", title: null, platform: null, attendees: 0, open_action_items: 0 },
    speakers_list: [{ key: "you", ordinal: 0, person: null }, { key: "s1", ordinal: 1, person: null }, { key: "s2", ordinal: 2, person: null }, { key: "s3", ordinal: 3, person: null }], ...o }) as unknown as JobDetail;
const row = (k: string, label: string, name: string | null, confidence: "high" | "unsure" | null, share: number | null = null) =>
  ({ speaker_key: k, label, name, attendee_id: null, confidence, share, candidates: share ? [{ name: name ?? "Riley Test", share }] : [] });
const P = (o: Partial<NamesProposal> = {}): NamesProposal => ({
  entries: 212, names: ["Alex Example", "Owner", "Sam Sample"], offset_sec: -38, aligned: true, lines: [], silent: [{ id: "a3", name: "Riley Test" }],
  mapping: [row("you", "You", "Owner", "high"), row("s1", "Speaker 1", "Alex Example", "high", 0.78), row("s2", "Speaker 2", "Sam Sample", "high", 0.64), row("s3", "Speaker 3", null, "unsure", 0.41)], ...o });

let hints: Record<number, string> | undefined;
function Harness({ j }: { j: JobDetail }) {
  const n = useMeetingNames(j);
  hints = n.hints;
  return <>{n.strip}</>;
}

describe("names helpers", () => {
  it("line-up words follow the images (+N s = the file starts earlier) and stay honest when not lined up", () => {
    expect(lineUp({ offset_sec: -38, aligned: true }).short).toBe("lined up +38 s");
    expect(lineUp({ offset_sec: 12, aligned: true }).long).toMatch(/starts 12 s later/);
    expect(lineUp({ offset_sec: 0, aligned: false }).short).toBe("not lined up");
  });
  it("Apply writes picked names that change something, never the You row or an empty pick", () => {
    const p = P();
    expect(namesToApply(p.mapping, { you: "Owner", s1: "Alex Example", s2: "Speaker 2", s3: "" })).toEqual([{ speaker_key: "s1", name: "Alex Example" }]);
  });
});

describe("useMeetingNames", () => {
  it("nothing imported → the entry strip; no meeting → nothing", async () => {
    stub((_m, u) => (u.endsWith("/meeting/names") ? err(404, "no_transcript") : undefined));
    const { unmount } = render(<Harness j={job()} />);
    expect(await screen.findByRole("button", { name: "Import transcript…" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Import transcript…" }));
    expect(screen.getByRole("button", { name: "choose one" })).toBeTruthy();
    expect(screen.getByText(/only adds names and times/)).toBeTruthy();
    unmount();
    const { container } = render(<Harness j={job({ meeting: null })} />);
    expect(container.textContent).toBe("");
  });
  it("review → Apply 2 names → Applied → Undo sends the previous labels", async () => {
    stub((_m, u) => {
      if (u.endsWith("/meeting/names")) return json(P());
      if (u.endsWith("/names/apply")) return json({ applied: posts[posts.length - 1].mapping.map((r: any) => ({ speaker_key: r.speaker_key, name: r.name, previous_label: null })) });
    });
    render(<Harness j={job()} />);
    const apply = await screen.findByRole("button", { name: "Apply 2 names" });
    expect(screen.getByText(/lined up \+38 s/)).toBeTruthy();
    expect(screen.getByText(/Silent: Riley Test/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Name for Speaker 3"), { target: { value: "Riley Test" } });
    expect(screen.getByRole("button", { name: "Apply 3 names" })).toBe(apply);
    fireEvent.change(screen.getByLabelText("Name for Speaker 3"), { target: { value: "" } });
    fireEvent.click(apply);
    expect(await screen.findByText("Names applied")).toBeTruthy();
    expect(posts[0]).toEqual({ mapping: [{ speaker_key: "s1", name: "Alex Example" }, { speaker_key: "s2", name: "Sam Sample" }] });
    expect(screen.getByText(/Speaker 3 left unnamed · Riley Test was silent/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(posts[1]).toEqual({ mapping: [{ speaker_key: "s1", name: null }, { speaker_key: "s2", name: null }] }));
    expect(await screen.findByRole("button", { name: "Apply 2 names" })).toBeTruthy();
  });
  it("without P4 speakers: a likely name per line, gone after Hide suggestions", async () => {
    stub((_m, u) => (u.endsWith("/meeting/names") ? json(P({ mapping: [], lines: [{ idx: 0, name: "Alex Example" }] })) : undefined));
    render(<Harness j={job({ speakers_list: [] })} />);
    const hide = await screen.findByRole("button", { name: "Hide suggestions" });
    expect(hints).toEqual({ 0: "Alex Example" });
    fireEvent.click(hide);
    expect(hints).toBeUndefined();
  });
  it("a read failure says so with Try again", async () => {
    stub((_m, u) => (u.endsWith("/meeting/names") ? err(500, "boom") : undefined));
    render(<Harness j={job()} />);
    expect((await screen.findByRole("alert")).textContent).toMatch(/Couldn't read the meeting's names/);
  });
});
