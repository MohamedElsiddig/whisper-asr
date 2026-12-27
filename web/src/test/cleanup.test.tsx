import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { api } from "../api/client";
import { getState, setStateForTests } from "../api/store";
import type { CleanedSegment, Cleanup, JobDetail, Segment, Settings } from "../api/types";
import { JobCard } from "../components/JobCard";
import { TextModelCard } from "../components/TextModel";
import { cleanupRisk, failureText, markedTokens, normaliseCleanup } from "../lib/cleanup";
import { normaliseBuiltin } from "../lib/vram";
import type { TextModelProbe, TextModelState } from "../api/types";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

type Route = (init?: RequestInit) => Response | Promise<Response>;

function stub(routes: Record<string, Route> = {}) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const hit = routes[`${method} ${url}`];
    if (hit) return hit(init);
    return json({});
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

const body = (init?: RequestInit) => JSON.parse(String(init?.body));
const calls = (f: ReturnType<typeof stub>, method: string, path: string) =>
  f.mock.calls.filter(([u, i]) => String(u) === path && ((i?.method ?? "GET").toUpperCase() === method));

const ORIGINAL: Segment[] = [
  { idx: 0, start: 0, end: 5, text: "Okay so um this is the Q3 planning session for the Qiman Platform." },
  { idx: 1, start: 6, end: 12, text: "Amal Al-Otaibi said the Kimam integration is blocked on the API keys." },
];
const CLEANED: CleanedSegment[] = [
  { idx: 0, start: 0, end: 5, text: "Okay, so, this is the Q3 planning session for the Qiman Platform.", changed: true, changed_words: [{ was: "Okay so um", now: "Okay, so," }] },
  { idx: 1, start: 6, end: 12, text: "Amal Al-Otaibi said the Qiman integration is blocked on the API keys.", changed: true, changed_words: [{ was: "Kimam", now: "Qiman" }] },
];
const CLEANUP: Cleanup = {
  status: "done",
  progress: 1,
  batches: 7,
  batches_done: 7,
  failed_batches: 0,
  lines_changed: 2,
  words_changed: 2,
  provider: "lmstudio",
  model: "qwen2.5-7b-instruct",
  error: null,
  sec: 8.4,
  created_at: new Date().toISOString(),
  lines_edited: 0,
  mode: "original",
};
const DONE = { cleanup: CLEANUP, segments_cleaned: CLEANED };

const OPENAI = { id: "openai", kind: "openai" as const, label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null };
const tmState = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio",
  base_url: "http://host.docker.internal:1234/v1",
  model: "qwen2.5-7b-instruct",
  provider_id: null,
  cloud_allowed: false,
  cleanup_auto: false,
  ready: true,
  reason: null,
  sources: [
    { id: "lmstudio", label: "LM Studio", available: true, reason: null },
    { id: "ollama", label: "Ollama", available: true, reason: null },
    { id: "builtin", label: "Built-in", available: false, reason: "Built-in runs on the Mac." },
    { id: "cloud", label: "Cloud", available: true, reason: null },
  ],
  ...o,
});
const tmProbe = (source: TextModelProbe["source"], o: Partial<TextModelProbe> = {}): TextModelProbe => ({
  source,
  available: true,
  running: false,
  models: [],
  detail: null,
  cached: false,
  fetched_at: new Date().toISOString(),
  source_kind: "local",
  ...o,
});

const base = {
  id: "j1",
  filename: "meeting.m4a",
  status: "done",
  audio_sec: 120,
  language: "en",
  language_req: "auto",
  language_source: "detected",
  audio_available: false,
  segment_count: 2,
  filtered_count: 0, // as the backend sends it for every job (no Hidden lines control)
  created_at: new Date().toISOString(),
  finished_at: new Date().toISOString(),
  processing_sec: 5,
  speed_x: 20,
  channels: 1,
  segments: ORIGINAL,
  documents: { status: "none", error: null, files: [] },
};
const job = (o: object = {}) => ({ ...base, ...o }) as unknown as JobDetail;

beforeEach(() => {
  localStorage.clear();
  act(() => setStateForTests({ providers: [], settings: null, builtinText: null }));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  act(() => setStateForTests({ providers: [], settings: null, builtinText: null }));
});

const toolbar = () => screen.getByRole("toolbar", { name: "Transcript actions" });
/**
 * 52c: the first clean-up starts on the **Clean up tab**, not from a toolbar button. The toolbar keeps the
 * controller's re-run path (⋯ → Clean up again), so these tests drive it with an existing copy — the same
 * request, body and state machine, reached the way the page now reaches it.
 */
const rerun = async () => {
  fireEvent.click(await screen.findByRole("button", { name: "Clean-up options" }));
  fireEvent.click(await screen.findByRole("menuitem", { name: /Clean up again/ }));
};

describe("change 38: Clean up transcript", () => {
  it("idle: an own Text group between View and Transcript, one button, no switch", () => {
    stub();
    render(<JobCard job={job()} onNew={() => {}} />);
    const groups = [...toolbar().querySelectorAll(":scope > [role=group]")].map((g) => g.getAttribute("aria-label"));
    expect(groups).toEqual(["View", "Text", "Transcript", "Documents"]);
    const text = within(toolbar()).getByRole("group", { name: "Text" });
    // 52c: starting a clean-up is the Clean up tab; the toolbar keeps the picker and, with a copy, the switch.
    expect(within(text).queryByRole("button", { name: "Clean up transcript" })).toBeNull();
    expect(within(text).queryByRole("group", { name: "Which text" })).toBeNull();
    expect(document.querySelector(".cunote")).toBeNull();
  });

  it("running: Cleaning up 3/7, the progress line, and the transcript stays on Original", async () => {
    stub({
      "POST /api/jobs/j1/cleanup": () =>
        json(job({ cleanup: { ...CLEANUP, status: "running", progress: 0.43, batches: 7, batches_done: 3, sec: null } })),
    });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    await rerun();
    const btn = await screen.findByRole("button", { name: /Cleaning up/ });
    expect(btn).toHaveTextContent("Cleaning up");
    expect(btn).toHaveTextContent("3/7");
    expect(document.querySelector(".actsbar.clrun")).not.toBeNull();
    expect(screen.getByText(/Qiman Platform/)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Which text" })).toBeNull();
  });

  it("resumes watching a clean-up that was already running when the job opened", async () => {
    stub({ "GET /api/jobs/j1/cleanup": () => json(CLEANUP) });
    render(<JobCard job={job({ cleanup: { ...CLEANUP, status: "running", progress: 0.43, batches_done: 3 } })} onNew={() => {}} />);
    expect(screen.getByRole("button", { name: /Cleaning up/ })).toHaveTextContent("3/7");
    expect(await screen.findByText("Cleaned text is ready", {}, { timeout: 4000 })).toBeInTheDocument();
  });

  it("done: the switch appears on Original, with a dismissible 'Cleaned text is ready' line", async () => {
    stub();
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    expect(await screen.findByText("Cleaned text is ready")).toBeInTheDocument();
    expect(screen.getByText(/· 2 lines changed/)).toBeInTheDocument();
    const sw = screen.getByRole("group", { name: "Which text" });
    expect(within(sw).getByRole("button", { name: "Original" })).toHaveAttribute("aria-pressed", "true");
    expect(within(sw).getByRole("button", { name: "Cleaned" })).toHaveAttribute("aria-pressed", "false");
    // D8: nothing flips by itself, the original is still the text on screen
    expect(screen.getByText(/Kimam integration/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("Cleaned text is ready")).toBeNull();
  });

  it("view cleaned: the cleaned copy, the D9 note, Show changes, and the cleaned documents label", async () => {
    const f = stub({ "PATCH /api/jobs/j1": () => json(job({ ...DONE, cleanup: { ...CLEANUP, mode: "cleaned" } })) });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "View cleaned" }));
    expect(await screen.findByText(/Qiman integration/)).toBeInTheDocument();
    expect(screen.queryByText(/Kimam integration/)).toBeNull();
    expect(document.querySelector(".cunote.info")!.textContent).toContain(
      "Exports and documents use the cleaned text — files are saved as …_cleaned.txt.",
    );
    expect(screen.getByLabelText("Show changes")).not.toBeChecked();
    expect(document.querySelector(".tgrp-docs .clchip")!.textContent).toBe("· cleaned");
    // the switch is stored on the job so exports and documents follow it (D9)
    await waitFor(() => expect(calls(f, "PATCH", "/api/jobs/j1")).toHaveLength(1));
    expect(body(calls(f, "PATCH", "/api/jobs/j1")[0][1])).toEqual({ cleanup_mode: "cleaned" });
  });

  it("Show changes marks the changed words from the backend's own diff", async () => {
    stub({ "PATCH /api/jobs/j1": () => json(job({ ...DONE, cleanup: { ...CLEANUP, mode: "cleaned" } })) });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Cleaned" }));
    fireEvent.click(document.querySelector('input[aria-label="Show changes"]') as HTMLElement);
    const marks = await screen.findAllByText("Qiman", { selector: ".cdw" });
    expect(marks.some((m) => m.getAttribute("data-tip") === "was: Kimam")).toBe(true);
    expect(document.querySelectorAll(".segs li.cchg").length).toBeGreaterThan(0);
    expect(screen.getByText("Okay, so,", { selector: ".cdw" })).toHaveAttribute("data-tip", "was: Okay so um");
  });

  it("no text model: the failed attempt explains itself and links to Text model", async () => {
    stub({ "POST /api/jobs/j1/cleanup": () => json({ error: "No model selected." }, 409) });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    await rerun();
    expect(await screen.findByText("No text model yet.")).toBeInTheDocument();
    expect(screen.getByText("Set one up in System → Text model to clean up a transcript.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up a text model" })).toHaveAttribute("href", "#/system?tab=text");
  });

  it("failed: the original is unchanged, with Try again and the backend's reason", async () => {
    stub({
      "POST /api/jobs/j1/cleanup": () =>
        json({ error: "Clean up failed — the original transcript is unchanged. The text model stopped answering (2 of 7 parts)." }, 500),
    });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    await rerun();
    expect(await screen.findByText("Clean up failed — the original transcript is unchanged.")).toBeInTheDocument();
    expect(screen.getByText("The text model stopped answering (2 of 7 parts).")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
    expect(screen.getByText(/Kimam integration/)).toBeInTheDocument();
  });

  it("cloud asks every time, then sends confirm_cloud with the request", async () => {
    const settings = {
      text_model_source: "cloud",
      text_model_provider_id: "openai",
      text_model_name: "gpt-4o-mini",
    } as unknown as Settings;
    act(() =>
      setStateForTests({
        settings,
        providers: [{ id: "openai", kind: "openai", label: "OpenAI", base_url: null, model: "gpt-4o-mini", has_key: true, key_hint: null, is_default: true, enabled: true, last_test: null }],
      }),
    );
    const f = stub({ "POST /api/jobs/j1/cleanup": () => json(job(DONE)) });
    render(<JobCard job={job({ ...DONE, segments: [{ idx: 0, start: 0, end: 1, text: "send this" }, { idx: 1, start: 2, end: 3, text: "and this" }] })} onNew={() => {}} />);
    await rerun();
    expect(await screen.findByText("Send 2 lines (17 characters) to OpenAI · gpt-4o-mini?")).toBeInTheDocument();
    expect(screen.getByText("The text leaves this machine.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByText("The text leaves this machine.")).toBeNull();
    expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(0);
    await rerun();
    fireEvent.click(await screen.findByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({ confirm_cloud: true });
  });

  it("remove: the confirm names what stays, then the clean-up is gone", async () => {
    const f = stub({ "DELETE /api/jobs/j1/cleanup": () => new Response(null, { status: 204 }) });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Remove clean-up/ }));
    expect(await screen.findByText("Remove the cleaned text?")).toBeInTheDocument();
    expect(screen.getByText("The original transcript stays, and exports go back to the original.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls(f, "DELETE", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(screen.queryByRole("button", { name: "Clean-up options" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Which text" })).toBeNull();
  });

  it("exports follow the switch and are named …_cleaned.txt", async () => {
    stub({ "PATCH /api/jobs/j1": () => json(job({ ...DONE, cleanup: { ...CLEANUP, mode: "cleaned" } })) });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    // Original: no cleaned flag
    fireEvent.click(screen.getByRole("button", { name: /Download/ }));
    // explicit cleaned=0: the screen is on Original, so the download must not follow a stored mode
    expect(within(screen.getByRole("menu", { name: "Download" })).getAllByRole("menuitem")[0]).toHaveAttribute("href", "/api/jobs/j1/export.txt?cleaned=0");
    fireEvent.click(screen.getByRole("button", { name: /Download/ }));
    await waitFor(() => expect(screen.queryByRole("menu", { name: "Download" })).toBeNull());
    // Cleaned: the same menu carries the flag, the header and the per-row note
    fireEvent.click(screen.getByRole("button", { name: "Cleaned" }));
    fireEvent.click(screen.getByRole("button", { name: /Download/ }));
    const menu = await screen.findByRole("menu", { name: "Download" });
    expect(within(menu).getByText("Cleaned text")).toBeInTheDocument();
    expect(within(menu).getByText("Saved as …_cleaned.txt")).toBeInTheDocument();
    const items = within(menu).getAllByRole("menuitem");
    expect(items.map((i) => i.getAttribute("href"))).toEqual([
      "/api/jobs/j1/export.txt?cleaned=1",
      "/api/jobs/j1/export.txt?timestamps=1&cleaned=1",
      "/api/jobs/j1/export.srt?cleaned=1",
      "/api/jobs/j1/export.vtt?cleaned=1",
      "/api/jobs/j1/export.json?cleaned=1",
    ]);
    expect(within(items[0]).getByText("cleaned")).toBeInTheDocument();
  });

  it("documents follow the stored switch", async () => {
    const spy = vi.spyOn(api, "documents").mockResolvedValue(job({ status: "running" }));
    const f = stub({ "PATCH /api/jobs/j1": () => json(job({ ...DONE, cleanup: { ...CLEANUP, mode: "cleaned" } })) });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Cleaned" }));
    await waitFor(() => expect(calls(f, "PATCH", "/api/jobs/j1")).toHaveLength(1));
    fireEvent.click(screen.getByRole("button", { name: "Generate documents" }));
    await waitFor(() => expect(spy).toHaveBeenCalledWith("j1", undefined, "en"));
  });

  it("reopens on Original and puts the stored switch back so documents agree with the screen", async () => {
    const f = stub({ "PATCH /api/jobs/j1": () => json(job({ ...DONE, cleanup: { ...CLEANUP, mode: "original" } })) });
    render(<JobCard job={job({ ...DONE, cleanup: { ...CLEANUP, mode: "cleaned" } })} onNew={() => {}} />);
    expect(within(screen.getByRole("group", { name: "Which text" })).getByRole("button", { name: "Original" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(calls(f, "PATCH", "/api/jobs/j1")).toHaveLength(1));
    expect(body(calls(f, "PATCH", "/api/jobs/j1")[0][1])).toEqual({ cleanup_mode: "original" });
    // once per open: the owner's later flips are never undone
    await new Promise((r) => setTimeout(r, 30));
    expect(calls(f, "PATCH", "/api/jobs/j1")).toHaveLength(1);
  });

  it("a backend that asks for consent opens the cloud confirm, even when this screen thinks the source is local", async () => {
    const f = stub({
      "POST /api/jobs/j1/cleanup": (init) => {
        const b = init?.body ? JSON.parse(String(init.body)) : {};
        return b.confirm_cloud ? json(job(DONE)) : json({ error: "Confirm sending the transcript to the cloud provider first." }, 409);
      },
    });
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    await rerun();
    expect(await screen.findByText("The text leaves this machine.")).toBeInTheDocument();
    expect(screen.queryByText("No text model yet.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(2));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[1][1])).toEqual({ confirm_cloud: true });
  });

  it("switching the source to Cloud in Wording makes the job ask for consent in the same session", async () => {
    const settings = { text_model_source: "lmstudio", text_model_name: "qwen2.5-7b-instruct" } as unknown as Settings;
    act(() => setStateForTests({ settings, providers: [OPENAI] }));
    const f = stub({
      "GET /api/textmodel": () => json(tmState()),
      "GET /api/textmodel/models?source=lmstudio": () =>
        json(tmProbe("lmstudio", { running: true, models: [{ id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B Instruct", context_tokens: 32768, loaded: true }] })),
      "GET /api/textmodel/models?source=ollama": () => json(tmProbe("ollama")),
      "PUT /api/textmodel": () => json(tmState({ source: "cloud", model: "gpt-4o-mini", provider_id: "openai", cloud_allowed: true })),
    });
    render(
      <>
        <TextModelCard />
        <JobCard job={job(DONE)} onNew={() => {}} />
      </>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /^Cloud/ }));
    await waitFor(() => expect(getState().settings?.text_model_source).toBe("cloud"));
    expect(getState().settings?.text_model_cloud_allowed).toBe(true);
    await rerun();
    expect(await screen.findByText(/Send 2 lines \(.*\) to OpenAI · gpt-4o-mini\?/)).toBeInTheDocument();
    expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(0);
  });
});

describe("change 38: diff + failure copy helpers", () => {
  it("locates each changed run in the cleaned line, with the word it replaced", () => {
    expect(markedTokens("the Qiman integration", [{ was: "Kimam", now: "Qiman" }])).toEqual([
      { text: "the ", changed: false },
      { text: "Qiman", changed: true, was: "Kimam" },
      { text: " integration", changed: false },
    ]);
  });

  it("keeps the design's lead sentence and the backend's reason apart", () => {
    expect(failureText("Clean up failed — the original transcript is unchanged. The text model stopped answering (2 of 7 parts).")).toEqual({
      lead: "Clean up failed — the original transcript is unchanged.",
      text: "The text model stopped answering (2 of 7 parts).",
    });
    expect(failureText(null)).toEqual({
      lead: "Clean up failed — the original transcript is unchanged.",
      text: "The text model stopped answering.",
    });
  });
});

describe("change 39: a saved line edit makes the clean-up stale", () => {
  const STALE = { ...DONE, cleanup: { ...CLEANUP, status: "stale" as const, lines_edited: 3 } };

  it("says 3 lines edited since the clean-up, and Clean up again stays in the menu", () => {
    stub();
    render(<JobCard job={job(STALE)} onNew={() => {}} />);
    expect(document.querySelector(".cunote.info")!.textContent).toBe("3 lines edited since the clean-up.");
    // the stored cleaned copy is still viewable, and refreshing it is one click away
    expect(screen.getByRole("group", { name: "Which text" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    expect(screen.getByRole("menuitem", { name: /Clean up again/ })).toBeInTheDocument();
  });

  it("keeps the Download menu honest: Cleaned text · 3 lines out of date", async () => {
    stub({ "PATCH /api/jobs/j1": () => json(job({ ...STALE, cleanup: { ...STALE.cleanup, mode: "cleaned" } })) });
    render(<JobCard job={job(STALE)} onNew={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Cleaned" }));
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(await screen.findByText("Cleaned text · 3 lines out of date")).toBeInTheDocument();
    expect(document.querySelector(".tgrp-docs .clchip")!.textContent).toBe("· cleaned · out of date");
  });
});

describe("change 38f: the phone toolbar wraps instead of scrolling sideways", () => {
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");

  it("wraps, hides the grow spacer, and gives Documents its own row", () => {
    expect(css).toMatch(/\.acts\.tb \{ flex-wrap: wrap; row-gap: 8px; \}/);
    expect(css).toMatch(/\.acts\.tb \.tgrow \{ display: none; \}/);
    expect(css).toMatch(/\.acts\.tb \.tgrp-docs \{ margin-left: auto; \}/);
    expect(css).toMatch(/\.acts\.tb \.tgrp-docs \{ flex-basis: 100%; margin-left: 0; \}/);
  });

  it("undoes the sideways scroller and its fade on the transcript toolbar", () => {
    expect(css).toMatch(/\.actsbar \.acts\.tb \{ flex-wrap: wrap; overflow-x: visible; -webkit-mask-image: none; mask-image: none; \}/);
    expect(css).toMatch(/\.acts\.tb \.seg\.vt button \{ flex: 1; padding: 0 9px; font-size: 12\.5px; \}/);
  });
});

describe("change 46a (A8): the ways into the cleaned-vs-original page", () => {
  it("the ready note and the job page's ⋯ menu both open #/job/{id}?tab=cleanup", () => {
    stub();
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    // the note keeps its own View cleaned (the Original | Cleaned switch is untouched) and gains the pair
    expect(screen.getByRole("link", { name: "Open side by side" })).toHaveAttribute("href", "#/job/j1?tab=cleanup");
    fireEvent.click(screen.getByRole("button", { name: "Clean-up options" }));
    expect(screen.getByRole("menuitem", { name: /Open side by side/ })).toHaveAttribute("href", "#/job/j1?tab=cleanup");
  });

  // W3: A8 also draws the link on the Text group's **Cleaned** side (beside the Original | Cleaned switch),
  // not only inside ⋯ and the note bar.
  it("shows the ↗ link beside the Cleaned side when a cleaned copy exists", () => {
    stub();
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    const link = screen.getByRole("link", { name: "Open side by side — cleaned and original" });
    expect(link).toHaveAttribute("href", "#/job/j1?tab=cleanup");
    expect(link.textContent).toBe("↗");
    // it sits in the Text group, right after the switch's Cleaned button
    const group = screen.getByRole("group", { name: "Which text" });
    expect(group.nextElementSibling).toBe(link);
    expect(screen.getByRole("group", { name: "Text" })).toContainElement(link);
  });

  it("hides the ↗ link when there is no cleaned copy", () => {
    stub();
    render(<JobCard job={job()} onNew={() => {}} />);
    expect(screen.queryByRole("link", { name: "Open side by side — cleaned and original" })).toBeNull();
    // and the menu entry is not offered without a copy either
    expect(screen.queryByRole("button", { name: "Clean-up options" })).toBeNull();
  });
});

/**
 * Owner, 27 Oct 2026: **Clean up transcript** must let him choose the text model for that run, exactly like
 * Generate documents lets him choose its provider — the four sources through the shared picker, the saved
 * Text model as the default, `Make it my default` off until he ticks it.
 */
describe("change 46c: the text model for one clean-up, on the job page", () => {
  const GiB = 1024 ** 3;
  const BUILTIN = {
    available: true,
    band: "room",
    models: [{ key: "3b", id: "text-qwen2.5-3b-q4", label: "qwen2.5-3b-instruct", installed: true, size_bytes: 2 * GiB }],
    model: "3b",
    loaded: null,
  };
  const SOURCES = [
    { id: "lmstudio" as const, label: "LM Studio", available: true, reason: null },
    { id: "ollama" as const, label: "Ollama", available: true, reason: null },
    { id: "builtin" as const, label: "Built-in", available: true, reason: null },
    { id: "cloud" as const, label: "Cloud", available: true, reason: null },
  ];
  const routes = (over: Record<string, Route> = {}) => ({
    "GET /api/textmodel": () => json({ ...tmState({ sources: SOURCES }), builtin: BUILTIN }),
    "GET /api/textmodel/models?source=lmstudio": () =>
      json(
        tmProbe("lmstudio", {
          running: true,
          models: [
            { id: "qwen2.5-7b-instruct", name: "Qwen2.5 7B", context_tokens: 32768, loaded: true },
            { id: "qwen3-4b", name: "Qwen3 4B", context_tokens: 16384, loaded: false },
          ],
        }),
      ),
    "GET /api/textmodel/models?source=ollama": () =>
      json(tmProbe("ollama", { running: true, models: [{ id: "llama3.2:3b", name: "Llama 3.2 3B", context_tokens: 8192, loaded: null }] })),
    "POST /api/jobs/j1/cleanup": () => json(job({ cleanup: { ...CLEANUP, status: "done" }, segments_cleaned: CLEANED })),
    ...over,
  });
  const SAVED = {
    text_model_source: "lmstudio",
    text_model_name: "qwen2.5-7b-instruct",
    text_model_provider_id: null,
    text_model_cloud_allowed: true,
  } as unknown as Settings;
  const openPicker = () => fireEvent.click(screen.getByRole("button", { name: /Text model for the clean-up/ }));

  it("shows the saved Text model on the trigger, inside the toolbar's Text group", () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    const text = within(toolbar()).getByRole("group", { name: "Text" });
    const trigger = within(text).getByRole("button", { name: "Text model for the clean-up: qwen2.5-7b-instruct, LM Studio" });
    expect(trigger).toBeEnabled();
    // 52c: with no cleaned copy there is no ⋯ menu here — the Clean up tab starts the first run.
    expect(within(text).queryByRole("button", { name: "Clean-up options" })).toBeNull();
  });

  it("it is a per-run pick: LM Studio, Ollama, Built-in and Cloud each go in the start body only", async () => {
    act(() => setStateForTests({ settings: SAVED, providers: [OPENAI] }));
    const f = stub(routes());

    // LM Studio → another model
    const first = render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /qwen3-4b/ }));
    expect(screen.getByRole("button", { name: /Text model for the clean-up: qwen3-4b, LM Studio/ })).toBeInTheDocument();
    await rerun();
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    first.unmount();

    // Ollama
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /llama3\.2:3b/ }));
    await rerun();
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(2));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[1][1])).toEqual({ source: "ollama", model: "llama3.2:3b" });

    // Cloud asks first (see the next test), so it is not posted here; the four sources are all offered.
    openPicker();
    const dialog = await screen.findByRole("dialog", { name: "Text model for this clean-up" });
    expect(within(dialog).getByText("LM Studio")).toBeInTheDocument();
    expect(within(dialog).getByText("Ollama")).toBeInTheDocument();
    expect(within(dialog).getByText(/^Built-in/)).toBeInTheDocument();
    expect(within(dialog).getByText(/^Cloud/)).toBeInTheDocument();
    // never a write of the global setting
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });

  it("keeps the untouched picker as the saved model: no override in the body", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(routes());
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    await rerun();
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({});
  });

  it("sends the Built-in's card key, and names it by the worker's own label", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(routes());
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /qwen2\.5-3b-instruct/ }));
    // the picker's value is the card key ("3b"); the trigger prints the row's label (46d / modelLabelOf)
    expect(await screen.findByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ })).toBeInTheDocument();
    await rerun();
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({ source: "builtin", model: "3b" });
  });

  it("a stale cloud provider_id with a saved Built-in still marks the Built-in row (review C1)", async () => {
    act(() =>
      setStateForTests({
        settings: { ...SAVED, text_model_source: "builtin", text_model_provider_id: "openai" } as unknown as Settings,
        builtinText: normaliseBuiltin(BUILTIN),
      }),
    );
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    const trigger = screen.getByRole("button", { name: /Text model for the clean-up: qwen2\.5-3b-instruct, Built-in/ });
    openPicker();
    const opts = await screen.findAllByRole("option");
    const marked = opts.filter((o) => o.getAttribute("aria-selected") === "true");
    expect(marked).toHaveLength(1);
    expect(marked[0]).toHaveTextContent("qwen2.5-3b-instruct");
    fireEvent.keyDown(screen.getByRole("combobox", { name: "Search models" }), { key: "Enter" });
    expect(trigger).toHaveAccessibleName(/qwen2\.5-3b-instruct, Built-in/);
  });

  it("a saved Built-in default is named by its row label, not its card key", () => {    act(() =>
      setStateForTests({
        settings: { ...SAVED, text_model_source: "builtin" } as unknown as Settings,
        builtinText: normaliseBuiltin(BUILTIN),
      }),
    );
    stub(routes());
    render(<JobCard job={job()} onNew={() => {}} />);
    expect(screen.getByRole("button", { name: "Text model for the clean-up: qwen2.5-3b-instruct, Built-in" })).toBeInTheDocument();
  });

  it("Cloud asks on every run — for the pick, not only the saved source — and confirm_cloud rides that request", async () => {
    // the saved model is local: the consent step is triggered by the pick itself
    act(() => setStateForTests({ settings: SAVED, providers: [OPENAI] }));
    const f = stub(routes());
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /OpenAI/ }));
    await rerun();
    expect(await screen.findByText(/Send 2 lines \(.*\) to OpenAI · gpt-4o-mini\?/)).toBeInTheDocument();
    expect(screen.getByText("The text leaves this machine.")).toBeInTheDocument();
    expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Send and clean up" }));
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({
      source: "cloud",
      model: "gpt-4o-mini",
      provider_id: "openai",
      confirm_cloud: true,
    });
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });

  it("Make it my default is off; ticking it writes the setting once and then runs", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    const f = stub(
      routes({
        "PUT /api/textmodel": () => json(tmState({ source: "lmstudio", model: "qwen3-4b" })),
        "GET /api/settings": () => json({ ...SAVED, text_model_name: "qwen3-4b" }),
      }),
    );
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    const tick = await screen.findByRole("checkbox", { name: "Make it my default" });
    expect(tick).not.toBeChecked();
    fireEvent.click(tick);
    fireEvent.click(await screen.findByRole("option", { name: /qwen3-4b/ }));
    await waitFor(() => expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(1));
    expect(body(calls(f, "PUT", "/api/textmodel")[0][1])).toEqual({ source: "lmstudio", model: "qwen3-4b" });
    expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(0);
    // the settings now carry the choice, so the run needs no override of its own
    await waitFor(() => expect(getState().settings?.text_model_name).toBe("qwen3-4b"));
    await rerun();
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[0][1])).toEqual({});
  });

  it("a second run with another pick sends the new values, and the run's own model never rewrites the default", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    // first run: LM Studio → qwen3-4b; second: Ollama → llama3.2:3b (a re-run from ⋯ → Clean up again)
    let run = 0;
    const f = stub(
      routes({
        "POST /api/jobs/j1/cleanup": () => {
          run += 1;
          return run === 1
            ? json(job({ cleanup: { ...CLEANUP, status: "done", provider: "lmstudio", model: "qwen3-4b" }, segments_cleaned: CLEANED }))
            : json(job({ cleanup: { ...CLEANUP, status: "done", provider: "ollama", model: "llama3.2:3b" }, segments_cleaned: CLEANED }));
        },
      }),
    );
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /qwen3-4b/ }));
    await rerun();
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(1));
    // the copy exists now — and the same picker governs the ⋯ → Clean up again path
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /llama3\.2:3b/ }));
    expect(screen.getByRole("button", { name: /Text model for the clean-up: llama3\.2:3b, Ollama/ })).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Clean-up options" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: /Clean up again/ }));
    await waitFor(() => expect(calls(f, "POST", "/api/jobs/j1/cleanup")).toHaveLength(2));
    expect(body(calls(f, "POST", "/api/jobs/j1/cleanup")[1][1])).toEqual({ source: "ollama", model: "llama3.2:3b" });
    // the global setting is still what it was: a per-run pick is not a save
    expect(getState().settings?.text_model_name).toBe("qwen2.5-7b-instruct");
    expect(calls(f, "PUT", "/api/textmodel")).toHaveLength(0);
  });

  it("while a run is in flight the trigger names that run's model and cannot be changed", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub(
      routes({
        "POST /api/jobs/j1/cleanup": () =>
          json(job({ cleanup: { ...CLEANUP, status: "running", progress: 0.2, batches_done: 2, provider: "lmstudio", model: "qwen3-4b" } })),
      }),
    );
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    openPicker();
    fireEvent.click(await screen.findByRole("option", { name: /qwen3-4b/ }));
    await rerun();
    const trigger = await screen.findByRole("button", { name: /Text model for the clean-up: qwen3-4b, LM Studio/ });
    expect(trigger).toBeDisabled();
    expect(screen.getByRole("button", { name: /Cleaning up/ })).toBeInTheDocument();
  });

  it("names the running run, not the copy on screen, so the picker and its warning agree (W1)", async () => {
    // The stored copy was made by the Built-in 3b; the run in flight is the owner's LM Studio pick. `provider`/
    // `model` describe the copy, `run` describes the run — the picker must follow the run it is describing.
    act(() => setStateForTests({ settings: SAVED }));
    stub(routes());
    render(
      <JobCard
        job={job({
          cleanup: {
            ...CLEANUP,
            status: "running",
            progress: 0.3,
            batches_done: 2,
            provider: "builtin",
            model: "3b",
            run: { status: "running", provider: "lmstudio", model: "qwen3-4b" },
          },
          segments_cleaned: CLEANED,
        })}
        onNew={() => {}}
      />,
    );
    expect(
      await screen.findByRole("button", { name: /Text model for the clean-up: qwen3-4b, LM Studio/ }),
    ).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Text model for the clean-up: .*Built-in/ })).toBeNull();
  });
});

/**
 * QA D4/D5 (27 Oct): the toolbar has no room for the picker at 701–760 px, and the picker's popover row layout
 * used to exist only under `.cpair`. Both are CSS, so they are pinned here (the widths themselves are checked
 * in a real browser).
 */
describe("change 46c: the toolbar picker's layout (QA D4/D5)", () => {
  const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
  const narrow = css.slice(css.indexOf("@media (max-width: 760px) {\n  .acts.tb .tgrp-text {") - "@media (max-width: 760px) {".length);

  it("gives the Text group and the picker their own row up to 760 px, so the button cannot spill", () => {
    expect(narrow).toContain(".acts.tb .tgrp-text { flex: 1 1 auto; max-width: 100%; flex-wrap: wrap; }");
    expect(narrow).toContain(".acts.tb .tgrp-text .pkwrap { flex: 1 1 100%; }");
    expect(narrow).toContain(".acts.tb .tgrp-text .cpick { max-width: none; width: 100%; }");
  });

  it("shares the popover's stacked rows with the pair page, so a disabled row is not one cramped line", () => {
    expect(css).toContain(".pkpop.cpop .pkl li.off { display: grid;");
    expect(css).toContain(".pkpop.cpop .pkl li.off small { display: block;");
    expect(css).not.toContain(".cpair .pkpop .pkl li.off");
  });
});

/**
 * Stage A1: the per-run model pick's risk. The app computes it, the worker writes the sentence, and the job's
 * `cleanup` block publishes both — so the view prints that sentence **verbatim** under the picker it belongs
 * to, keeps it across a reload (it is payload, not local state), and drops it the moment a later run's payload
 * has no risk.
 */
describe("stage A1: the per-run model's warning (job page)", () => {
  const RISK = "qwen3.5-9b needs at least 12 GB VRAM — this card has 8.0 GB.";
  const SAVED = {
    text_model_source: "lmstudio",
    text_model_name: "qwen2.5-7b-instruct",
    text_model_provider_id: null,
    text_model_cloud_allowed: true,
  } as unknown as Settings;
  const risky = () => job({ ...DONE, cleanup: { ...CLEANUP, risk: true, warning: RISK } });

  it("prints the worker's own sentence verbatim, right under the toolbar's picker", () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub({});
    render(<JobCard job={risky()} onNew={() => {}} />);
    const bar = document.querySelector(".actsbar") as HTMLElement;
    const line = bar.querySelector(".crisk-line")!;
    // verbatim: no prefix, no rephrasing, no full stop added
    expect(line.textContent).toBe(RISK);
    // belongs to the picker: the same sticky bar, after the Text group's picker button
    const picker = within(toolbar()).getByRole("button", { name: /Text model for the clean-up/ });
    expect(picker.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // announced when a run's payload brings it in, and never a page-wide toast
    expect(within(bar).getByRole("status")).toHaveTextContent(RISK);
    expect(document.querySelector(".cunote")?.textContent ?? "").not.toContain(RISK);
  });

  it("shows nothing without risk — `risk: false` with a warning, or a payload with neither field", () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub({});
    const first = render(<JobCard job={job({ ...DONE, cleanup: { ...CLEANUP, risk: false, warning: RISK } })} onNew={() => {}} />);
    expect(document.querySelector(".crisk-line")).toBeNull();
    expect(screen.queryByText(RISK)).toBeNull();
    first.unmount();
    // an older payload that has not shipped the two fields at all
    render(<JobCard job={job(DONE)} onNew={() => {}} />);
    expect(document.querySelector(".crisk-line")).toBeNull();
  });

  it("goes away when a fresh, safe run's payload arrives", async () => {
    act(() => setStateForTests({ settings: SAVED }));
    stub({
      "POST /api/jobs/j1/cleanup": () => json(job({ ...DONE, cleanup: { ...CLEANUP, risk: false, warning: null } })),
    });
    render(<JobCard job={risky()} onNew={() => {}} />);
    expect(screen.getByText(RISK)).toBeInTheDocument();
    await rerun();
    await waitFor(() => expect(screen.queryByText(RISK)).toBeNull());
    expect(document.querySelector(".crisk-line")).toBeNull();
  });
});

/**
 * Stage A/W1: the single-job payload's newest run. Its producer can differ from the stored copy's, so the
 * browser reads it separately and never lets junk stand in for a source or a status.
 */
describe("stage A/W1: the newest run's own producer", () => {
  it("reads the three fields, null-safe", () => {
    const r = normaliseCleanup({ ...CLEANUP, run: { status: "running", provider: "builtin", model: "3b" } })!;
    expect(r.run).toEqual({ status: "running", provider: "builtin", model: "3b" });
  });

  it("an older payload has no `run` at all — null, never an invented one", () => {
    expect(normaliseCleanup(CLEANUP)!.run).toBeNull();
    expect(normaliseCleanup({ ...CLEANUP, run: "3b" })!.run).toBeNull();
  });

  it("an unknown status or source degrades to null instead of the nearest guess", () => {
    const r = normaliseCleanup({ ...CLEANUP, run: { status: "exploded", provider: "carrier-pigeon", model: 42 } })!;
    expect(r.run).toEqual({ status: null, provider: null, model: null });
  });
});

/**
 * Stage A/S6: "verbatim" is the whole point of the warning — the worker writes the sentence and the view hands
 * it back exactly as it arrived. Only a blank string means "no warning".
 */
describe("stage A/S6: cleanupRisk hands the worker's sentence back untouched", () => {
  const c = (o: Partial<Cleanup>) => ({ ...CLEANUP, ...o }) as Cleanup;

  it("keeps the string exactly as it arrived, spacing included", () => {
    const s = "  qwen3.5-9b needs at least 12 GB VRAM — this card has 8.0 GB.  ";
    expect(cleanupRisk(c({ risk: true, warning: s }))).toBe(s);
  });

  it("is null for a blank or whitespace-only sentence, and for anything without `risk: true`", () => {
    expect(cleanupRisk(c({ risk: true, warning: "" }))).toBeNull();
    expect(cleanupRisk(c({ risk: true, warning: "   \n\t " }))).toBeNull();
    expect(cleanupRisk(c({ risk: true, warning: null }))).toBeNull();
    expect(cleanupRisk(c({ risk: false, warning: "still risky" }))).toBeNull();
    expect(cleanupRisk(c({}))).toBeNull();
    expect(cleanupRisk(null)).toBeNull();
  });
});
