/**
 * #75-1 A (owner-approved 10 Nov; P8.1 item 4): assistant entries on the Dictation page — answer-first rows, the
 * ? "question" chip, the cloud tag and note (owner A2), Sources, Ask again… (inline, never pastes), the documents
 * confirm in the console, Stop, the Mode filter's Assistant and its empty state. No network: `api.*` is mocked.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Dictation, DictateInfo, DictationList, Settings, TextModelState } from "../api/types";
import * as clip from "../lib/clipboard";
import { DictationPage } from "../pages/Dictation";
import { A_ARABIC, A_CLOUD, A_DECLINED, A_NOCHOICE, A_NO_MODEL, A_OPEN, A_REFUSED, A_RUNNING, A_SUMMARY, ASKS, D1, E_REPLACED } from "./dictationFixtures";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const list = (items: Dictation[], o: Partial<DictationList> = {}): DictationList => ({ items, next_cursor: null, keep_history: true, ...o });
const INFO = (o: Partial<DictateInfo> = {}): DictateInfo =>
  ({
    platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", running: true, autostart: true,
    shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E", assistant: "Ctrl+Alt+A" }, kde_ok: false, app_url: null, translate_target: "en",
    cleanup: { mode: "on", style: "light", timeout_sec: 15 }, action: null, ...o,
  }) as DictateInfo;
const SETTINGS = { audio_retention_days: 7, transcript_retention_days: null, document_retention_days: null, model_idle_unload_min: 5, default_language: "ar", dictation_history: true } as Settings;
const TM = { source: "lmstudio", model: "sample-7b-instruct", ready: true } as TextModelState;

function mount(opts: { lists?: DictationList[]; info?: DictateInfo; hash?: string; platform?: "darwin" | "linux" } = {}) {
  window.history.replaceState(null, "", opts.hash ?? "#/dictation");
  const lists = opts.lists ?? [list([A_RUNNING, A_SUMMARY, E_REPLACED, A_CLOUD, D1, ...ASKS.slice(2), A_NO_MODEL])];
  let i = 0;
  const get = vi.spyOn(api, "dictations").mockImplementation(async () => lists[Math.min(i++, lists.length - 1)]);
  vi.spyOn(api, "dictate").mockResolvedValue(opts.info ?? INFO());
  const tm = vi.spyOn(api, "textModel").mockResolvedValue(TM);
  act(() => setStateForTests({ host: { platform: opts.platform ?? "darwin" } as never, settings: SETTINGS, workers: null, health: null, live: "open" }));
  const view = render(<DictationPage />);
  return { get, tm, ...view };
}
const rows = () => screen.queryAllByRole("listitem").filter((li) => li.classList.contains("dk-it"));
const rowOf = (text: RegExp | string) =>
  rows().find((r) => {
    const t = r.querySelector(".dk-txt")!.textContent ?? "";
    return typeof text === "string" ? t === text : text.test(t);
  })!;
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const open = (row: HTMLElement) => fireEvent.click(row.querySelector(".dk-txt")!);
const dd = (row: HTMLElement, label: string) => {
  const dt = [...row.querySelectorAll(".dk-det .kv dt")].find((d) => d.textContent === label);
  return dt?.nextElementSibling as HTMLElement;
};

beforeEach(() => {
  vi.spyOn(clip, "copyText").mockResolvedValue(true);
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("#75-1 A: an assistant row is answer-first", () => {
  it("headline = the answer; the meta line starts with ? “question”, then app · client · Assistant · <intent> · seconds", async () => {
    mount();
    await flush();
    const r = rowOf(/^Weekly sync: the launch moves/);
    const meta = r.querySelector(".dk-meta")!;
    const first = meta.firstElementChild!;
    expect(first).toHaveClass("ins", "ask");
    expect(first).toHaveTextContent("“summarise my last recording”");
    expect(first.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    expect([...meta.children].map((c) => c.textContent)).toEqual(["“summarise my last recording”", "Mail", "Mac", "Assistant · Summarise", "1.8 s"]);
    expect(within(r.querySelector(".dk-stat") as HTMLElement).getByText("Answered")).toHaveClass("schip", "ok");
    expect(r.querySelector(".dk-stat small")).toHaveTextContent("you copied the answer");
    expect([...r.querySelectorAll(".dk-steps:not(.long) li")].map((li) => li.textContent)).toEqual([
      "HeardTurbo", "UnderstoodSummarise · Weekly sync", "Answeredsample-7b-instruct", "Copied",
    ]);
  });

  it("no answer: the question is the headline and there is no ? chip; no app = the meta starts at the client", async () => {
    mount();
    await flush();
    const r = rowOf("what's the weather tomorrow");
    expect(r.querySelector(".dk-meta .ins")).toBeNull();
    expect([...r.querySelector(".dk-meta")!.children].map((c) => c.textContent)).toEqual(["Mac", "Assistant · Not supported", "1.5 s"]);
    expect(r.querySelector(".dk-stat")).toHaveTextContent("Refusednot something the assistant does");
    expect(r.querySelector(".dk-stat .schip")).toHaveClass("warn");
  });

  it("Copy copies the answer (labelled so); with no answer it copies the question", async () => {
    mount();
    await flush();
    fireEvent.click(within(rowOf(/^Weekly sync: the launch/)).getByRole("button", { name: "Copy the answer" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith(A_SUMMARY.text.answer);
    fireEvent.click(within(rowOf("what's the weather tomorrow")).getByRole("button", { name: "Copy the question" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith("what's the weather tomorrow");
  });

  it("a cloud Text model (A2): the ☁ cloud tag on the row, the cloud step, and the privacy note under the answer", async () => {
    mount();
    await flush();
    const r = rowOf(/^You agreed to cap/);
    const tag = r.querySelector(".dk-meta .dk-cloud")!;
    expect(tag).toHaveTextContent("cloud");
    expect(tag).toHaveAttribute("title", "Answered by sample-cloud-model (cloud)");
    expect(r.querySelector(".dk-steps:not(.long) svg.dk-cl")).not.toBeNull();
    // a local answer has neither
    expect(rowOf(/^Weekly sync: the launch/).querySelector(".dk-cloud")).toBeNull();
    open(r);
    const note = within(dd(r, "Answer")).getByRole("note");
    expect(note).toHaveTextContent("Answered by sample-cloud-model (cloud). The matching transcript lines left this machine; audio stayed here. Set in Text model.");
    expect(within(note).getByRole("link", { name: "Text model" })).toHaveAttribute("href", "#/system?tab=text");
    open(rowOf(/^Weekly sync: the launch/));
    expect(within(dd(rowOf(/^Weekly sync: the launch/), "Answer")).queryByRole("note")).toBeNull();
  });

  it("statuses with reasons: Declined, Not answered, Failed (no text model), Asking", async () => {
    mount();
    await flush();
    const stat = (t: RegExp | string) => rowOf(t).querySelector(".dk-stat")!.textContent;
    expect(stat("generate the documents for the weekly sync")).toBe("Declinedyou said no · nothing was sent");
    expect(stat("summarise the design review")).toBe("Not answeredseveral recordings matched · none picked");
    expect(stat("what did Ahmed say about hosting")).toBe("Failedneeds a text model");
    expect(stat("summarise yesterday's meeting")).toBe("Askingsummarising part 2 of 4");
    expect(rowOf("summarise yesterday's meeting")).toHaveAttribute("aria-busy", "true");
  });

  it("RTL: an Arabic answer, question and source are drawn right-to-left", async () => {
    mount();
    await flush();
    const r = rowOf(/^اجتماع التخطيط/);
    expect(r.querySelector(".dk-txt")).toHaveAttribute("dir", "rtl");
    expect(r.querySelector(".dk-meta .ins")).toHaveAttribute("dir", "rtl");
    open(r);
    expect(dd(r, "Answer").querySelector(".dk-t")).toHaveAttribute("dir", "rtl");
    expect(within(dd(r, "Sources")).getByRole("link")).toHaveAttribute("dir", "auto");
  });
});

describe("#75 §3.2 opened entry", () => {
  it("You asked (+ intent tag + Copy), Understood, Answer (+ Copy, line breaks kept), Sources, Steps, Take", async () => {
    mount();
    await flush();
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    const labels = [...r.querySelectorAll(".dk-det .kv dt")].map((d) => d.textContent);
    expect(labels).toEqual(["You asked", "Understood", "Answer", "Sources", "Steps", "Take"]);
    expect(dd(r, "You asked")).toHaveTextContent("“summarise my last recording”Summarise");
    expect(dd(r, "You asked").querySelector(".dk-intent")).toHaveTextContent("Summarise");
    fireEvent.click(within(dd(r, "You asked")).getByRole("button", { name: "Copy the question" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith("summarise my last recording");
    expect(dd(r, "Understood")).toHaveTextContent("Summarise “Weekly sync” (10 Nov, 42 min)");
    expect(within(dd(r, "Understood")).queryByRole("button")).toBeNull();
    expect(dd(r, "Answer").querySelector(".dk-t")).toHaveClass("pre");
    fireEvent.click(within(dd(r, "Answer")).getByRole("button", { name: "Copy the answer" }));
    await flush();
    expect(clip.copyText).toHaveBeenLastCalledWith(A_SUMMARY.text.answer);
    expect(within(dd(r, "Sources")).getByRole("link", { name: /Weekly sync/ })).toHaveAttribute("href", "#/job/job-weekly");
    expect(dd(r, "Steps")).toHaveTextContent("Heard“summarise my last recording” — Turbo · 0.6 s");
    expect(dd(r, "Steps")).toHaveTextContent("Answeredsample-7b-instruct · local · 6.8 s");
    expect(dd(r, "Take")).toHaveTextContent("Mail · Whisper Dictate 0.1.0 on Mac · 1.8 s question audio");
  });

  it("two sources are numbered [1] [2] and keep their times", async () => {
    mount();
    await flush();
    const r = rowOf(/^You agreed to cap/);
    open(r);
    const links = within(dd(r, "Sources")).getAllByRole("link");
    expect(links.map((l) => l.textContent)).toEqual(["[1]Weekly sync · 13:32", "[2]Budget review · 01:35"]);
    expect(links[0]).toHaveAttribute("href", "#/job/job-weekly?t=812");
  });

  it("no answer: a muted sentence says why, without a Copy", async () => {
    mount();
    await flush();
    const r = rowOf("what's the weather tomorrow");
    open(r);
    const a = dd(r, "Answer");
    expect(a.querySelector(".dk-t.none")).toHaveTextContent("I can't do that. Try “summarise my last recording”, or say “help”.");
    expect(within(a).queryByRole("button")).toBeNull();
    expect(dd(r, "Sources")).toBeUndefined();
  });

  it("actions: Ask again…, Re-transcribe question…, Open “<target>”, Delete — no Re-run clean-up", async () => {
    mount();
    await flush();
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    const acts = r.querySelector(".dk-dacts") as HTMLElement;
    expect(within(acts).getByRole("button", { name: "Ask again…" })).toBeEnabled();
    expect(within(acts).getByRole("button", { name: "Re-transcribe question…" })).toBeEnabled();
    expect(within(acts).getByRole("link", { name: "Open “Weekly sync”" })).toHaveAttribute("href", "#/job/job-weekly");
    expect(within(acts).getByRole("button", { name: "Delete" })).toBeEnabled();
    expect(within(acts).queryByRole("button", { name: /clean-up/ })).toBeNull();
    expect(within(acts).queryByRole("link", { name: "Open recording" })).toBeNull();
  });

  it("the ⋯ menu offers the same", async () => {
    mount();
    await flush();
    const r = rowOf(/^Weekly sync: the launch/);
    fireEvent.click(within(r).getByRole("button", { name: "More for this dictation" }));
    const menu = await screen.findByRole("menu");
    expect(within(menu).getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["Ask again…", "Re-transcribe question…", "Open “Weekly sync”", "Delete"]);
  });

  it("no text model: Ask again says it needs one, linking to Text model", async () => {
    mount();
    await flush();
    const r = rowOf("what did Ahmed say about hosting");
    open(r);
    const why = r.querySelector(".dk-why")!;
    expect(why).toHaveTextContent("Ask again needs a text model — set one up in Text model");
    expect(within(why as HTMLElement).getByRole("link")).toHaveAttribute("href", "#/system?tab=text");
  });

  it("Re-transcribe question… says it re-transcribes the question only", async () => {
    mount();
    await flush();
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    fireEvent.click(within(r.querySelector(".dk-dacts") as HTMLElement).getByRole("button", { name: "Re-transcribe question…" }));
    const g = within(r).getByRole("group", { name: "Re-transcribe question" });
    expect(g).toHaveTextContent("Re-transcribes the question only — use Ask again to get a new answer.");
    expect(within(g).queryByRole("checkbox")).toBeNull(); // no clean-up tick
  });
});

describe("#75 §3.4 Ask again…", () => {
  it("opens inline with the question (focused, editable), names the Text model, Escape closes it", async () => {
    const { tm } = mount();
    await flush();
    await waitFor(() => expect(tm).toHaveBeenCalledTimes(1));
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    const g = within(r).getByRole("group", { name: "Ask again" });
    const box = within(g).getByRole("textbox", { name: "Question" });
    expect(box).toHaveValue("summarise my last recording");
    expect(box).toHaveFocus();
    expect(g).toHaveTextContent("Runs here with the Text model (sample-7b-instruct). Nothing is pasted; the new answer replaces this one. Documents still ask first.");
    fireEvent.keyDown(box, { key: "Escape" });
    expect(within(r).queryByRole("group", { name: "Ask again" })).toBeNull();
    expect(within(r).getByRole("button", { name: "Ask again…" })).toHaveFocus();
  });

  it("an unchanged question sends {}; an edited one sends {text}; the entry shows Asking meanwhile, then the new answer", async () => {
    mount();
    await flush();
    let resolveIt: (v: unknown) => void = () => {};
    const next = { ...A_SUMMARY, text: { ...A_SUMMARY.text, answer: "New answer.", copy: "New answer." } };
    const ask = vi.spyOn(api, "askAgain").mockImplementation(() => new Promise((res) => (resolveIt = res)));
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    const box = within(r).getByRole("textbox", { name: "Question" });
    fireEvent.change(box, { target: { value: "  summarise   the weekly sync " } });
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    expect(ask).toHaveBeenCalledWith("smp-a1", { text: "summarise the weekly sync" });
    expect(r.querySelector(".dk-stat")).toHaveTextContent("Asking");
    expect(r).toHaveAttribute("aria-busy", "true");
    await act(async () => resolveIt({ dictation: next, reply: { id: "t", status: "done", intent: "summarise" } }));
    await flush();
    expect(rowOf("New answer.")).toBeTruthy();
    ask.mockResolvedValue(next);
    const r2 = rowOf("New answer.");
    fireEvent.click(within(r2).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r2).getByRole("button", { name: "Ask again" }));
    expect(ask).toHaveBeenLastCalledWith("smp-a1", {});
    await flush();
    await waitFor(() => expect(within(rowOf("New answer.")).getByRole("button", { name: "Ask again…" })).toHaveFocus());
  });

  it("the contract's answer (an AssistantReply only): the entry is read again", async () => {
    mount();
    await flush();
    const fresh = { ...A_SUMMARY, text: { ...A_SUMMARY.text, answer: "Fresh.", copy: "Fresh." } };
    vi.spyOn(api, "askAgain").mockResolvedValue({ id: "t", status: "done", intent: "summarise" });
    const one = vi.spyOn(api, "dictation").mockResolvedValue(fresh);
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    await flush();
    expect(one).toHaveBeenCalledWith("smp-a1");
    expect(rowOf("Fresh.")).toBeTruthy();
  });

  it("an error is said in words and the row stays open with the question", async () => {
    mount();
    await flush();
    vi.spyOn(api, "askAgain").mockRejectedValue(new ApiError(409, "no", "no", { code: "no_text_model" } as never));
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    await flush();
    expect(within(r).getByRole("alert")).toHaveTextContent("The assistant needs a text model for that");
    expect(within(r).getByRole("group", { name: "Ask again" })).toBeInTheDocument();
  });

  it("documents ask first in the console, naming the provider; Generate accepts, Cancel declines", async () => {
    mount();
    await flush();
    const r = rowOf("generate the documents for the weekly sync");
    vi.spyOn(api, "askAgain").mockResolvedValue({
      id: "t", status: "confirm", intent: "documents", confirm: { token: "tok-1", prompt: "Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)?", expires_sec: 120 },
    });
    const waiting = { ...A_DECLINED, status: "running" as const, steps: { ...A_DECLINED.steps, assistant: { ...A_DECLINED.steps.assistant!, status: "confirm" as const, client: null } } };
    const done = { ...A_DECLINED, text: { ...A_DECLINED.text, answer: "Documents ready.", copy: "Documents ready." }, steps: { ...A_DECLINED.steps, assistant: { ...A_DECLINED.steps.assistant!, status: "ok" as const, client: "confirmed" } } };
    const conf = vi.spyOn(api, "askConfirm").mockResolvedValue({ id: "t", status: "done", intent: "documents" });
    vi.spyOn(api, "dictation").mockResolvedValueOnce(waiting).mockResolvedValue(done);
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    await flush();
    const dlg = within(r).getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)? It may be a paid cloud call — the transcript is sent to the provider it names.");
    expect(within(dlg).getByRole("button", { name: "Cancel" })).toHaveFocus();
    expect(r.querySelector(".dk-stat")).toHaveTextContent("Waiting for you");
    fireEvent.click(within(dlg).getByRole("button", { name: "Generate" }));
    await flush();
    expect(conf).toHaveBeenCalledWith("smp-a3", "tok-1", true);
    expect(rowOf("Documents ready.")).toBeTruthy();
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("Escape on the confirm declines it; an expired token says so and closes the strip", async () => {
    mount();
    await flush();
    const r = rowOf("generate the documents for the weekly sync");
    vi.spyOn(api, "askAgain").mockResolvedValue({ id: "t", status: "confirm", intent: "documents", confirm: { token: "tok-2", prompt: "Generate documents?", expires_sec: 120 } });
    vi.spyOn(api, "dictation").mockResolvedValue(A_DECLINED);
    const conf = vi.spyOn(api, "askConfirm").mockRejectedValue(new ApiError(410, "gone", "gone", { code: "expired" } as never));
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    await flush();
    fireEvent.keyDown(within(r).getByRole("alertdialog"), { key: "Escape" });
    await flush();
    expect(conf).toHaveBeenCalledWith("smp-a3", "tok-2", false);
    expect(within(r).getByRole("alert")).toHaveTextContent("That question expired — ask again.");
    expect(within(r).queryByRole("alertdialog")).toBeNull();
  });

  it("a choose reply lists up to three recordings; picking one sends its token", async () => {
    mount();
    await flush();
    const r = rowOf("summarise the design review");
    vi.spyOn(api, "askAgain").mockResolvedValue({
      id: "t", status: "choose", intent: "summarise", choices: [1, 2, 3, 4].map((n) => ({ token: `c${n}`, label: `Design review ${n}` })),
    });
    vi.spyOn(api, "dictation").mockResolvedValue(A_NOCHOICE);
    const conf = vi.spyOn(api, "askConfirm").mockResolvedValue({ id: "t", status: "running", intent: "summarise" });
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    await flush();
    const g = within(r).getByRole("group", { name: /Which recording\?/ });
    expect(within(g).getAllByRole("button").map((b) => b.textContent)).toEqual(["Design review 1", "Design review 2", "Design review 3", "Cancel"]);
    fireEvent.click(within(g).getByRole("button", { name: "Design review 2" }));
    await flush();
    expect(conf).toHaveBeenCalledWith("smp-a6", "c2", true);
  });
});

describe("#75 §3.4 Which recording? — Cancel", () => {
  async function openPicks() {
    mount();
    await flush();
    const r = rowOf("summarise the design review");
    vi.spyOn(api, "askAgain").mockResolvedValue({ id: "t", status: "choose", intent: "summarise", choices: [{ token: "c1", label: "Design review 1" }, { token: "c2", label: "Design review 2" }] });
    vi.spyOn(api, "dictation").mockResolvedValue(A_NOCHOICE);
    open(r);
    fireEvent.click(within(r).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r).getByRole("button", { name: "Ask again" }));
    await flush();
    return r;
  }

  it("declines the token (accept: false) and closes the list", async () => {
    const r = await openPicks();
    const conf = vi.spyOn(api, "askConfirm").mockResolvedValue({ id: "t", status: "cancelled", intent: "summarise" });
    fireEvent.click(within(within(r).getByRole("group", { name: /Which recording\?/ })).getByRole("button", { name: "Cancel" }));
    await flush();
    expect(conf).toHaveBeenCalledWith("smp-a6", "c1", false);
    expect(within(r).queryByRole("group", { name: /Which recording\?/ })).toBeNull();
    expect(within(r).queryByRole("alert")).toBeNull();
  });

  for (const [status, code] of [[404, "unknown_token"], [409, "used"], [410, "expired"]] as const) {
    it(`a token already gone (${status} ${code}) is ignored quietly`, async () => {
      const r = await openPicks();
      vi.spyOn(api, "askConfirm").mockRejectedValue(new ApiError(status, code, code, { code }));
      fireEvent.click(within(within(r).getByRole("group", { name: /Which recording\?/ })).getByRole("button", { name: "Cancel" }));
      await flush();
      expect(within(r).queryByRole("group", { name: /Which recording\?/ })).toBeNull();
      expect(within(r).queryByRole("alert")).toBeNull();
    });
  }

  it("another failure is said in words", async () => {
    const r = await openPicks();
    vi.spyOn(api, "askConfirm").mockRejectedValue(new ApiError(502, "bad", "bad", { code: "model_failed" }));
    fireEvent.click(within(within(r).getByRole("group", { name: /Which recording\?/ })).getByRole("button", { name: "Cancel" }));
    await flush();
    expect(within(r).getByRole("alert")).toHaveTextContent("The text model failed — nothing changed.");
  });
});

describe("#75 §3.4 Asking", () => {
  it("Ask again that is still running (202): Stop cancels the reply's task", async () => {
    mount();
    await flush();
    const r0 = rowOf(/^Weekly sync: the launch/);
    const running = { ...A_SUMMARY, status: "running" as const, steps: { ...A_SUMMARY.steps, assistant: { ...A_SUMMARY.steps.assistant!, status: "running" as const, progress: { step: "summarising part 1 of 2", done: 0, total: 2 } } } };
    vi.spyOn(api, "askAgain").mockResolvedValue({ id: "task-x", status: "running", intent: "summarise" });
    vi.spyOn(api, "dictation").mockResolvedValue(running);
    open(r0);
    fireEvent.click(within(r0).getByRole("button", { name: "Ask again…" }));
    fireEvent.click(within(r0).getByRole("button", { name: "Ask again" }));
    await flush();
    const r = rowOf(/^Weekly sync: the launch/);
    const stop = vi.spyOn(api, "assistantCancel").mockResolvedValue({ id: "task-x", status: "cancelled", intent: "summarise" });
    fireEvent.click(within(r).getByRole("button", { name: "Stop" }));
    await flush();
    expect(stop).toHaveBeenCalledWith("task-x");
  });

  it("progress bar + step · model; Stop cancels the task; the rest is disabled", async () => {
    mount();
    await flush();
    const r = rowOf("summarise yesterday's meeting");
    open(r);
    const prog = within(dd(r, "Answer")).getByRole("status");
    expect(prog).toHaveTextContent("Summarising part 2 of 4 · sample-7b-instruct");
    expect(within(prog).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "25");
    const acts = r.querySelector(".dk-dacts") as HTMLElement;
    expect(within(acts).getByRole("button", { name: "Ask again…" })).toBeDisabled();
    expect(within(acts).getByRole("button", { name: "Re-transcribe question…" })).toBeDisabled();
    expect(within(acts).getByRole("button", { name: "Delete" })).toBeDisabled();
    const cancelled = { ...A_RUNNING, status: "partial" as const, steps: { ...A_RUNNING.steps, assistant: { ...A_RUNNING.steps.assistant!, status: "cancelled" as const, task_id: null } } };
    const stop = vi.spyOn(api, "assistantCancel").mockResolvedValue({ id: "task-9", status: "cancelled", intent: "summarise" });
    vi.spyOn(api, "dictation").mockResolvedValue(cancelled);
    fireEvent.click(within(acts).getByRole("button", { name: "Stop" }));
    await flush();
    expect(stop).toHaveBeenCalledWith("task-9");
    expect(rowOf("summarise yesterday's meeting").querySelector(".dk-stat")).toHaveTextContent("Not answeredyou stopped it");
  });

  it("no Stop on an entry that names no task", async () => {
    mount();
    await flush();
    const r = rowOf(/^Weekly sync: the launch/);
    open(r);
    expect(within(r).queryByRole("button", { name: "Stop" })).toBeNull();
  });
});

describe("#75-1 Mode filter and §3.3 empty state", () => {
  it("Mode = Assistant asks ?mode=assistant and shows Clear", async () => {
    const { get } = mount();
    await flush();
    const sel = screen.getByRole("combobox", { name: "Mode" }) as HTMLSelectElement;
    expect([...sel.options].map((o) => o.text)).toEqual(["All modes", "Dictate", "Translate", "Edit", "Assistant"]);
    fireEvent.change(sel, { target: { value: "assistant" } });
    await flush();
    expect(get).toHaveBeenLastCalledWith(expect.objectContaining({ mode: "assistant" }));
    expect(location.hash).toBe("#/dictation?mode=assistant");
    expect(screen.getByRole("button", { name: "Clear" })).toBeInTheDocument();
  });

  it("no questions yet: names the real key (⌃⌥A on the Mac), the examples and Clear filters", async () => {
    mount({ lists: [list([])], hash: "#/dictation?mode=assistant" });
    await flush();
    await waitFor(() => expect(screen.getByRole("heading", { name: "No questions yet" })).toBeInTheDocument());
    const p = screen.getByText(/ask about your recordings/).closest("p")!;
    expect(p).toHaveTextContent("Press ⌃⌥A and ask about your recordings — “summarise my last recording”, “what did we say about the budget?”, «لخّص آخر تسجيل».");
    expect(p.querySelector("bdi")).toHaveAttribute("dir", "rtl");
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await flush();
    expect(location.hash).toBe("#/dictation");
  });

  it("Linux names Meta+Alt+A; an app without the key says 'your Ask assistant shortcut'", async () => {
    mount({ lists: [list([])], hash: "#/dictation?mode=assistant", platform: "linux", info: INFO({ platform: "linux", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", assistant: "Meta+Alt+A" } }) });
    await flush();
    await waitFor(() => expect(screen.getByText(/ask about your recordings/)).toHaveTextContent("Press Meta+Alt+A and ask"));
  });

  it("an older app (no assistant shortcut)", async () => {
    mount({ lists: [list([])], hash: "#/dictation?mode=assistant", info: INFO({ shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T" } }) });
    await flush();
    await waitFor(() => expect(screen.getByText(/ask about your recordings/)).toHaveTextContent("Press your Ask assistant shortcut and ask"));
  });

  it("the Text model is read only when an assistant entry is on screen", async () => {
    const { tm } = mount({ lists: [list([D1, E_REPLACED])] });
    await flush();
    expect(tm).not.toHaveBeenCalled();
  });
});

describe("#75 safety and layout", () => {
  it("a source path that isn't a console route is never a link", async () => {
    const bad = { ...A_OPEN, links: [{ path: "javascript:alert(1)", label: "Evil" }] };
    mount({ lists: [list([bad])] });
    await flush();
    const r = rowOf("Opening “Weekly sync”.");
    open(r);
    // falls back to the target job, never the bad path
    const links = [...r.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    expect(links.some((h) => h?.startsWith("javascript"))).toBe(false);
    expect(links).toContain("#/job/job-weekly");
  });

  it("the stylesheet: teal tokens in both themes, the cloud tag amber, 44 px phone targets", () => {
    expect(css).toMatch(/:root \{[^}]*--ask: #0f766e;/);
    expect(css).toMatch(/\[data-theme=dark\] \{[^}]*--ask: #2dd4bf;/);
    expect(css).toMatch(/\.dk-meta > \.dk-cloud \{[^}]*color: var\(--amber\)/);
    expect(css).toMatch(/\.dk-meta > \.ins\.ask svg\.i \{ color: var\(--ask\); \}/);
    expect(css).toMatch(/@media \(max-width: 700px\) \{\s*\.dk-src a, \.dk-conf \.btn \{ min-height: 44px; \}/);
    expect(css).toMatch(/prefers-reduced-motion: reduce\) \{ \.dk-prog \.bar\.ind i/);
  });

  it("contrast: the teal on surface and on its soft background ≥ 4.5:1 in both themes", () => {
    const lum = (hex: string) => {
      const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
      return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
    };
    const ratio = (a: string, b: string) => {
      const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m);
      return (x + 0.05) / (y + 0.05);
    };
    const tok = (sel: string, name: string) => {
      const start = css.indexOf(`${sel} {`);
      const block = css.slice(start, css.indexOf("}", start));
      return block.match(new RegExp(`${name.replace(/-/g, "\\-")}:\\s*(#[0-9a-fA-F]{6})`))![1];
    };
    for (const sel of [":root", "[data-theme=dark]"]) {
      expect(ratio(tok(sel, "--ask"), tok(sel, "--surface"))).toBeGreaterThanOrEqual(4.5);
      expect(ratio(tok(sel, "--ask"), tok(sel, "--ask-soft"))).toBeGreaterThanOrEqual(4.5);
    }
  });
});

it("every [sample] assistant entry renders without throwing (A_ARABIC included)", async () => {
  mount({ lists: [list([...ASKS, A_ARABIC, A_RUNNING, A_NO_MODEL, A_REFUSED])] });
  await flush();
  expect(rows().length).toBeGreaterThanOrEqual(ASKS.length);
});
