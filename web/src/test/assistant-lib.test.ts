/**
 * #75 (owner-approved 10 Nov; P8.1 item 4): the assistant's words — every status / step / text row of the spec
 * (design/whisper-ui/mockups/p75-assistant.md §3.2), the Mode filter, safe links, and the Assistant section's rules
 * (§5.2). Pure functions only.
 */
import { describe, expect, it } from "vitest";
import type { AssistantView, Dictation, Provider, TextModelState } from "../api/types";
import {
  ASSISTANT_COMMANDS,
  DEFAULT_ASSISTANT_SETTINGS,
  commandsOf,
  normaliseAssistantView,
  assistantChangeCount,
  assistantModelView,
  assistantTile,
  longMinError,
  normaliseAskAgain,
  normaliseAssistantSettings,
  sameAssistantSettings,
  voiceView,
} from "../lib/assistant";
import { DEFAULT_CHORDS, MAC_DEFAULT_CHORDS } from "../lib/dictate";
import {
  DICTATION_MODES,
  assistantErrorText,
  copyTextOf,
  dictationHref,
  intentWord,
  isBusy,
  linksOf,
  modeOf,
  noAnswerText,
  parseDictationFilters,
  safeConsolePath,
  statusOf,
  stepsOf,
  takeLine,
  textRowsOf,
  toneMetaOf,
  understoodTarget,
  withAsking,
} from "../lib/dictations";
import { TOPICS } from "../api/store";
import {
  A_ARABIC,
  A_CLOUD,
  A_DECLINED,
  A_NOCHOICE,
  A_NO_MODEL,
  A_NOT_HEARD,
  A_OPEN,
  A_REFUSED,
  A_RUNNING,
  A_SUMMARY,
  askDict,
} from "./dictationFixtures";

const strip = (d: Dictation) => stepsOf(d).map((s) => `${s.tone}:${s.word}${s.detail ? ` ${s.detail}` : ""}`);
const long = (d: Dictation) => stepsOf(d, true).map((s) => `${s.word} ${s.detail}`.trim());
const stat = (d: Dictation) => {
  const s = statusOf(d);
  return `${s.tone}:${s.word}${s.why ? ` — ${s.why}` : ""}`;
};

describe("#75-1 Mode filter and URL", () => {
  it("All modes · Dictate · Translate · Edit · Assistant; ?mode=assistant round-trips", () => {
    expect(DICTATION_MODES.map((m) => m.label)).toEqual(["All modes", "Dictate", "Translate", "Edit", "Assistant"]);
    expect(parseDictationFilters("mode=assistant")).toEqual({ mode: "assistant" });
    expect(dictationHref({ mode: "assistant" })).toBe("#/dictation?mode=assistant");
  });

  it("the live topic list carries `assistant` (plan §4.1)", () => {
    expect(TOPICS).toContain("assistant");
  });
});

describe("#75 §3.2 words", () => {
  it("meta mode: Assistant · <intent> for every intent of v1", () => {
    const words = ["summarise", "ask", "copy_transcript", "translate_transcript", "documents", "open", "record", "speak", "status", "help", "none"].map(intentWord);
    expect(words).toEqual(["Summarise", "Ask", "Copy transcript", "Translate", "Documents", "Open", "Record", "Read aloud", "Status", "Help", "Not supported"]);
    expect(modeOf(A_SUMMARY)).toBe("Assistant · Summarise");
    expect(modeOf(A_REFUSED)).toBe("Assistant · Not supported");
    expect(modeOf(A_NOT_HEARD)).toBe("Assistant");
  });

  it("statuses: Answered (+ what the client did), Declined, Refused, Not answered, Failed, Asking", () => {
    expect(stat(A_SUMMARY)).toBe("ok:Answered — you copied the answer");
    expect(stat(A_OPEN)).toBe("ok:Answered — opened in the browser");
    expect(stat(A_CLOUD)).toBe("ok:Answered"); // dismissed: no reason
    expect(stat(A_DECLINED)).toBe("warn:Declined — you said no · nothing was sent");
    expect(stat(A_REFUSED)).toBe("warn:Refused — not something the assistant does");
    expect(stat(A_NOCHOICE)).toBe("warn:Not answered — several recordings matched · none picked");
    expect(stat(A_NO_MODEL)).toBe("bad:Failed — needs a text model");
    expect(stat(A_NOT_HEARD)).toBe("bad:Failed — no question heard");
    expect(stat(A_RUNNING)).toBe("busy:Asking — summarising part 2 of 4");
  });

  it("more statuses: waiting for you, timeout, expired, cancelled, not understood, no match", () => {
    const a = (x: object) => askDict({ id: "x", a: x as never });
    expect(stat(a({ status: "confirm", intent: "documents" }))).toBe("busy:Waiting for you — Generate documents? — answer in the Mac app");
    expect(stat(askDict({ id: "x", client: "linux", a: { status: "choose", intent: "summarise" } }))).toBe("busy:Waiting for you — Which recording? — answer in the Linux app");
    expect(stat(a({ status: "timeout", intent: "summarise", sec: 125 }))).toBe("bad:Failed — took too long (125 s)");
    expect(stat(a({ status: "client-timeout", intent: "summarise" }))).toBe("warn:Not answered — the question expired");
    expect(stat(a({ status: "cancelled", intent: "summarise" }))).toBe("warn:Not answered — you stopped it");
    expect(stat(a({ status: "refused", intent: "none", code: "not_understood" }))).toBe("warn:Not answered — didn't understand the question");
    expect(stat(a({ status: "refused", intent: "summarise", code: "no_match" }))).toBe("warn:Not answered — no recording has that name");
    expect(stat(a({ status: "failed", intent: "documents", code: "no_provider" }))).toBe("bad:Failed — no document provider");
    expect(stat(askDict({ id: "x", a: null }))).toBe("warn:Not answered — no answer came back");
  });

  it("the step strip: Heard · Understood <intent> · <target> · Answered <model> · Copied", () => {
    expect(strip(A_SUMMARY)).toEqual(["ok:Heard Turbo", "ok:Understood Summarise · Weekly sync", "ok:Answered sample-7b-instruct", "ok:Copied"]);
    // `ask` names no target on the strip; a cloud answer says so (and carries the cloud glyph)
    // the contract carries no provider label: the model names who answered; a `provider` is used when present
    expect(strip(A_CLOUD)).toEqual(["ok:Heard Turbo", "ok:Understood Ask", "ok:Answered sample-cloud-model (cloud)"]);
    const named = { ...A_CLOUD, steps: { ...A_CLOUD.steps, assistant: { ...A_CLOUD.steps.assistant!, provider: "OpenCode Go" } } };
    expect(strip(named)[2]).toBe("ok:Answered OpenCode Go (cloud)");
    expect(long(named)[2]).toBe("Answered OpenCode Go · sample-cloud-model · cloud · 4.1 s");
    // `cloud: true` alone (engine builtin/local or absent) still marks it
    const flag = { ...A_CLOUD, steps: { ...A_CLOUD.steps, assistant: { ...A_CLOUD.steps.assistant!, engine: null } } };
    expect(stepsOf(flag).find((s) => s.key === "answer")?.cloud).toBe(true);
    expect(stepsOf(A_CLOUD).find((s) => s.key === "answer")?.cloud).toBe(true);
    expect(stepsOf(A_SUMMARY).find((s) => s.key === "answer")?.cloud).toBeUndefined();
    expect(strip(A_OPEN)).toEqual(["ok:Heard Turbo", "ok:Understood Open · Weekly sync", "ok:Answered no model needed", "ok:Opened"]);
    expect(strip(A_DECLINED)).toEqual(["ok:Heard Turbo", "ok:Understood Documents · Weekly sync", "warn:Declined nothing was sent"]);
    expect(strip(A_REFUSED)).toEqual(["ok:Heard Turbo", "warn:Refused not supported"]);
    expect(strip(A_NOCHOICE)).toEqual(["ok:Heard Turbo", "ok:Understood Summarise · design review", "warn:Not answered no recording picked"]);
    expect(strip(A_NO_MODEL)).toEqual(["ok:Heard Turbo", "ok:Understood Ask", "bad:Not answered no text model"]);
    expect(strip(A_RUNNING)).toEqual(["ok:Heard Turbo", "ok:Understood Summarise · Planning", "busy:Summarising part 2 of 4"]);
    expect(strip(A_NOT_HEARD)).toEqual(["bad:Not heard no question heard"]);
  });

  it("the long steps: the question, how it was understood, model · local/cloud · seconds, what the client did", () => {
    expect(long(A_SUMMARY)).toEqual([
      "Heard “summarise my last recording” — Turbo · 0.6 s",
      "Understood Summarise “Weekly sync” (10 Nov, 42 min) — matched a known command",
      "Answered sample-7b-instruct · local · 6.8 s",
      "Copied you copied the answer — in the Mac app",
    ]);
    expect(long(A_CLOUD)[2]).toBe("Answered sample-cloud-model · cloud · 4.1 s");
    expect(long(A_REFUSED)[1]).toBe("Refused not something the assistant does — it answers about your recordings, dictations and this app");
    expect(long(A_NO_MODEL)[2]).toBe("Not answered needs a text model — set one in Text model");
    expect(long(A_OPEN)[2]).toBe("Answered no model needed · 0.1 s");
    const model = askDict({ id: "m", a: { intent: "ask", source: "model", understood: "Search for “x”" } });
    expect(long(model)[1]).toBe("Understood Search for “x” — picked by the text model");
  });

  it("opened rows: You asked (+ intent tag, copies the bare question) · Understood · Answer (or why not)", () => {
    const [q, u, a] = textRowsOf(A_SUMMARY);
    expect(q).toMatchObject({ key: "question", label: "You asked", text: "“summarise my last recording”", intent: "Summarise", copyValue: "summarise my last recording", copyLabel: "Copy the question" });
    expect(u).toMatchObject({ key: "understood", text: "Summarise “Weekly sync” (10 Nov, 42 min)", noCopy: true });
    expect(a).toMatchObject({ key: "answer", text: A_SUMMARY.text.answer, copyLabel: "Copy the answer", pre: true });
    expect(a.cloud).toBeUndefined();
    expect(textRowsOf(A_CLOUD)[2].cloud).toBe("sample-cloud-model");
    expect(textRowsOf(A_REFUSED)[2]).toMatchObject({ text: null, note: "I can't do that. Try “summarise my last recording”, or say “help”." });
  });

  it("no-answer sentences for every state", () => {
    expect(noAnswerText(A_DECLINED)).toBe("No answer — you said no, so nothing was sent.");
    expect(noAnswerText(A_NOCHOICE)).toBe("No answer — several recordings matched and none was picked.");
    expect(noAnswerText(A_NO_MODEL)).toBe("No answer — the assistant needs a text model for that.");
    expect(noAnswerText(A_NOT_HEARD)).toBe("No answer — no question was heard.");
    expect(noAnswerText(askDict({ id: "x", a: { status: "confirm", intent: "documents" } }))).toBe("Waiting for your yes or no in the Mac app.");
    expect(noAnswerText(askDict({ id: "x", a: { status: "refused", code: "no_match", understood: "Summarise “design sync”" } }))).toBe("No answer — no recording is called “design sync”.");
    expect(noAnswerText(askDict({ id: "x", a: { status: "timeout" } }))).toBe("No answer — it took too long. Nothing changed.");
  });

  it("Copy copies the answer, else the question; the take line says question audio and No app", () => {
    expect(copyTextOf(A_SUMMARY)).toBe(A_SUMMARY.text.answer);
    expect(copyTextOf(A_REFUSED)).toBe("what's the weather tomorrow");
    expect(copyTextOf({ ...A_REFUSED, text: { ...A_REFUSED.text, copy: null } })).toBe("what's the weather tomorrow");
    expect(takeLine(A_SUMMARY, "audio deleted")).toBe("Mail · Whisper Dictate 0.1.0 on Mac · 1.8 s question audio");
    expect(takeLine(A_REFUSED, "audio deleted")).toBe("No app · Whisper Dictate 0.1.0 on Mac · 1.5 s question audio");
    expect(toneMetaOf(A_SUMMARY)).toBe("");
  });

  it("the client's outcomes are a list (contract `client[]`): the newest meaningful one wins; a string is read too", () => {
    const o = (client: unknown) => statusOf(askDict({ id: "x", a: { intent: "summarise", client: client as never } })).why;
    expect(o(["opened", "copied"])).toBe("you copied the answer");
    expect(o(["copied", "dismissed"])).toBe("you copied the answer");
    expect(o(["dismissed"])).toBe("");
    expect(o("spoken")).toBe("read aloud");
    expect(o([])).toBe("");
    expect(statusOf(askDict({ id: "x", a: { status: "ok", intent: "documents", client: ["declined"] } })).word).toBe("Declined");
  });

  it("links fall back on steps.assistant.links", () => {
    const d = { ...A_REFUSED, links: [], steps: { ...A_REFUSED.steps, assistant: { ...A_REFUSED.steps.assistant!, links: [{ path: "/#/search?q=x", label: "Search" }] } } };
    expect(linksOf(d)).toEqual([{ href: "#/search?q=x", label: "Search" }]);
  });

  it("busy while asking or waiting; Asking replaces the status while Ask again is out", () => {
    expect(isBusy(A_RUNNING)).toBe(true);
    expect(isBusy(askDict({ id: "x", a: { status: "confirm" } }))).toBe(true);
    expect(isBusy(A_SUMMARY)).toBe(false);
    const w = withAsking(A_SUMMARY, "sample-7b-instruct");
    expect(statusOf(w)).toMatchObject({ tone: "busy", word: "Asking", why: "on sample-7b-instruct" });
    expect(A_SUMMARY.steps.assistant?.status).toBe("ok"); // not mutated
  });

  it("the understood line's target (curly, straight and Arabic quotes)", () => {
    expect(understoodTarget("Summarise “Weekly sync” (10 Nov)")).toBe("Weekly sync");
    expect(understoodTarget("لخّص «تخطيط الإطلاق» (٩ نوفمبر)")).toBe("تخطيط الإطلاق");
    expect(understoodTarget("Open \"Budget\"")).toBe("Budget");
    expect(understoodTarget("Not something I can do")).toBe("");
    expect(understoodTarget(null)).toBe("");
  });
});

describe("#75 links: only the console's own routes", () => {
  it("accepts /#/… and #/…, refuses anything else", () => {
    expect(safeConsolePath("/#/job/abc?t=812")).toBe("#/job/abc?t=812");
    expect(safeConsolePath("#/dictation")).toBe("#/dictation");
    expect(safeConsolePath("javascript:alert(1)")).toBeNull();
    expect(safeConsolePath("https://example.com/#/job/x")).toBeNull();
    expect(safeConsolePath("//evil/#/job")).toBeNull();
    expect(safeConsolePath("/#/job/a\"onmouseover=x")).toBeNull();
    expect(safeConsolePath(null)).toBeNull();
  });

  it("links keep their order; an unsafe one is dropped; with none, the target job is the link", () => {
    expect(linksOf(A_CLOUD)).toEqual([
      { href: "#/job/job-weekly?t=812", label: "Weekly sync · 13:32" },
      { href: "#/job/job-budget?t=95", label: "Budget review · 01:35" },
    ]);
    const bad = { ...A_SUMMARY, links: [{ path: "javascript:alert(1)", label: "x" }, { path: "/#/job/ok", label: "OK" }] };
    expect(linksOf(bad)).toEqual([{ href: "#/job/ok", label: "OK" }]);
    expect(linksOf({ ...A_SUMMARY, links: [] })).toEqual([{ href: "#/job/job-weekly", label: "Weekly sync" }]);
    expect(linksOf(A_REFUSED)).toEqual([]);
  });
});

describe("#75 error words", () => {
  it("Ask again / confirm refusals in words", () => {
    expect(assistantErrorText("no_text_model", "x")).toMatch(/needs a text model/);
    expect(assistantErrorText("expired", "x")).toBe("That question expired — ask again.");
    expect(assistantErrorText("unknown_token", "x")).toBe("That question expired — ask again.");
    expect(assistantErrorText("used", "x")).toMatch(/already answered/);
    expect(assistantErrorText("assistant_off", "x")).toMatch(/The assistant is off/);
    expect(assistantErrorText("no_provider", "x")).toMatch(/No document provider/);
    expect(assistantErrorText("text_too_long", "x")).toMatch(/500 characters/);
    expect(assistantErrorText("audio_gone", "x")).toMatch(/Can't re-transcribe/);
    expect(assistantErrorText("weird", "fallback")).toBe("fallback");
  });
});

describe("#75 Ask again's answer (contract shape not fixed yet)", () => {
  it("reads the entry, the reply, or both", () => {
    const reply = { id: "t1", status: "running", intent: "summarise" };
    expect(normaliseAskAgain(A_SUMMARY)).toEqual({ dictation: A_SUMMARY, reply: null });
    expect(normaliseAskAgain({ dictation: A_SUMMARY, reply })).toEqual({ dictation: A_SUMMARY, reply });
    expect(normaliseAskAgain({ entry: A_SUMMARY })).toEqual({ dictation: A_SUMMARY, reply: null });
    expect(normaliseAskAgain(reply)).toEqual({ dictation: null, reply });
    expect(normaliseAskAgain({ ...A_SUMMARY, reply })).toEqual({ dictation: { ...A_SUMMARY, reply }, reply });
    expect(normaliseAskAgain(null)).toEqual({ dictation: null, reply: null });
    expect(normaliseAskAgain("nope")).toEqual({ dictation: null, reply: null });
  });
});

// ---------------------------------------------------------------- the Assistant section (§5.2)
const tm = (o: Partial<TextModelState> = {}): TextModelState =>
  ({ source: "lmstudio", base_url: null, model: "sample-7b-instruct", provider_id: null, cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: [], ...o }) as TextModelState;
const PROV = [{ id: "p-go", label: "OpenCode Go", model: "sample-cloud-model" }] as Provider[];
const M = (o: Partial<NonNullable<AssistantView["model"]>> = {}): NonNullable<AssistantView["model"]> => ({ name: "sample-7b-instruct", engine: "local", cloud: false, ready: true, reason: null, ...o });
const sp = (available: boolean, model: string | null = null, reason: string | null = available ? null : "no_voice") => ({ available, model, voice: null, reason });
const VIEW = { settings: { enabled: true, speak_answers: false, confirm_long_min: 30, documents: "confirm" }, model: M(), speech: { en: sp(false), ar: sp(false) }, commands: [{ intent: "summarise", en: "Summarise my last recording", ar: "لخّص آخر تسجيل" }] };

describe("#75-3 the Assistant settings (contract GET/PUT /api/dictation/assistant)", () => {
  it("defaults and the key defaults (A1)", () => {
    expect(DEFAULT_ASSISTANT_SETTINGS).toEqual({ enabled: true, speak_answers: false, confirm_long_min: 30, documents: "confirm" });
    expect(MAC_DEFAULT_CHORDS.assistant).toBe("Ctrl+Alt+A");
    expect(DEFAULT_CHORDS.assistant).toBe("Meta+Alt+A");
  });

  it("reads {settings, model, speech, commands}; keeps only the four PUT fields; refuses junk", () => {
    const v = normaliseAssistantView({ ...VIEW, settings: { ...VIEW.settings, extra: 1 } })!;
    expect(v.settings).toEqual({ enabled: true, speak_answers: false, confirm_long_min: 30, documents: "confirm" });
    expect(v.model).toEqual(M());
    expect(v.speech?.en).toEqual(sp(false));
    expect(v.commands).toHaveLength(1);
    expect(normaliseAssistantView({ settings: { enabled: false } })).toMatchObject({ settings: { enabled: false, confirm_long_min: 30 }, model: null, speech: null, commands: [] });
    expect(normaliseAssistantView({ commands: [] })).toBeNull();
    expect(normaliseAssistantView(null)).toBeNull();
    expect(normaliseAssistantSettings({ enabled: true, confirm_long_min: 999 })!.confirm_long_min).toBe(240);
    expect(normaliseAssistantSettings({ enabled: true, documents: "off", confirm_long_min: 45.4 })).toEqual({ enabled: true, speak_answers: false, confirm_long_min: 45, documents: "off" });
  });

  it("dirty and change count compare the four fields", () => {
    const a = DEFAULT_ASSISTANT_SETTINGS;
    expect(sameAssistantSettings(a, { ...a })).toBe(true);
    expect(assistantChangeCount(a, { ...a, enabled: false, confirm_long_min: 45 })).toBe(2);
  });

  it("Long summaries: whole minutes, 5–240 (contract)", () => {
    expect(longMinError("30")).toBeNull();
    expect(longMinError("5")).toBeNull();
    expect(longMinError("240")).toBeNull();
    expect(longMinError("")).toBe("Enter a number of minutes.");
    expect(longMinError("2.5")).toBe("Whole minutes only.");
    expect(longMinError("4")).toBe("Between 5 and 240 minutes.");
    expect(longMinError("241")).toBe("Between 5 and 240 minutes.");
  });

  it("Model (A2): local, cloud (the provider from the Text model, else the model), none, unknown", () => {
    expect(assistantModelView(M(), tm(), null)).toEqual({ kind: "local", pill: "sample-7b-instruct", line: "LM Studio · the Text model · nothing leaves this machine" });
    expect(assistantModelView(M({ engine: "builtin" }), null, null).line).toBe("Built-in · the Text model · nothing leaves this machine");
    const cloud = M({ name: "sample-cloud-model", engine: "cloud", cloud: true });
    expect(assistantModelView(cloud, tm({ source: "cloud", provider_id: "p-go" }), PROV)).toEqual({
      kind: "cloud", pill: "Cloud", line: "OpenCode Go · sample-cloud-model — the Text model", provider: "OpenCode Go",
    });
    expect(assistantModelView(cloud, null, null)).toEqual({ kind: "cloud", pill: "Cloud", line: "sample-cloud-model — the Text model", provider: "sample-cloud-model" });
    expect(assistantModelView(M({ name: null }), null, null).kind).toBe("none");
    expect(assistantModelView(M({ ready: false }), null, null).kind).toBe("none");
    expect(assistantModelView(null, null, null).kind).toBe("unknown");
  });

  it("Read answers aloud (A9): no voice → off; companion offline; Paradee only → Arabic answers stay text", () => {
    expect(voiceView(null)).toEqual({ any: false, line: "", offline: false });
    expect(voiceView({ en: sp(false), ar: sp(false) })).toEqual({ any: false, line: "", offline: false });
    expect(voiceView({ en: sp(false, null, "companion_offline"), ar: sp(false) }).offline).toBe(true);
    expect(voiceView({ en: sp(true, "paradee"), ar: sp(false) })).toEqual({ any: true, line: "English: Paradee · Arabic: no voice — Arabic answers stay text", offline: false });
    expect(voiceView({ en: sp(true, "paradee"), ar: sp(true, "supertonic") }).line).toBe("English: Paradee · Arabic: Supertonic 3");
  });

  it("the tile: On · key · model / Off · key hidden / Cloud model / No text model", () => {
    const s = DEFAULT_ASSISTANT_SETTINGS;
    expect(assistantTile(s, assistantModelView(M(), null, null), "⌃⌥A")).toEqual({ tone: "ok", word: "On", value: "⌃⌥A · sample-7b-instruct" });
    expect(assistantTile({ ...s, enabled: false }, assistantModelView(M(), null, null), "⌃⌥A")).toEqual({ tone: "off", word: "Off", value: "⌃⌥A hidden" });
    expect(assistantTile(s, assistantModelView(M({ cloud: true }), tm({ source: "cloud", provider_id: "p-go" }), PROV), "⌃⌥A")).toEqual({ tone: "warn", word: "Cloud model", value: "⌃⌥A · OpenCode Go" });
    expect(assistantTile(s, assistantModelView(M({ name: null }), null, null), "Meta+Alt+A")).toEqual({ tone: "warn", word: "No text model", value: "open, copy, status only" });
  });

  it("commands: the server's list in the table's words; none → the plan's ten", () => {
    expect(ASSISTANT_COMMANDS.map((c) => c.command)).toEqual(["Summarise", "Ask", "Copy", "Translate", "Documents", "Open", "Record", "Read aloud", "Status", "Help"]);
    for (const c of ASSISTANT_COMMANDS) expect(c.ar).toMatch(/[\u0600-\u06FF]/);
    expect(commandsOf(VIEW.commands)).toEqual([{ intent: "summarise", command: "Summarise", en: "Summarise my last recording", ar: "لخّص آخر تسجيل", note: "asks first for a long recording" }]);
    expect(commandsOf([])).toBe(ASSISTANT_COMMANDS);
    expect(commandsOf([{ intent: "new_thing", en: "x", ar: "ي" }])[0].command).toBe("new thing");
  });

  it("an Arabic entry keeps its RTL text", () => {
    expect(textRowsOf(A_ARABIC)[2].text).toMatch(/^اجتماع/);
  });
});
