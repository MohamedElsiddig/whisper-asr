/**
 * #74-1 A (owner-approved 10 Nov): the Dictation page's words for an edit entry — every row of the spec's §3.2 table
 * (design/whisper-ui/mockups/p74-edit-by-voice.md). Pure functions, no DOM.
 */
import { describe, expect, it } from "vitest";
import type { Dictation } from "../api/types";
import {
  DICTATION_MODES,
  copyTextOf,
  dictationHref,
  dictationQuery,
  DEFAULT_DICTATION_FILTERS,
  editErrorText,
  editWhy,
  instructionOf,
  modeOf,
  opWord,
  parseDictationFilters,
  statusOf,
  stepsOf,
  takeLine,
  textRowsOf,
  toneMetaOf,
  withEditing,
} from "../lib/dictations";
import { D1, E_ARABIC, E_GUARD, E_NO_MODEL, E_NOT_EDIT, E_NOT_HEARD, E_REPLACED, E_TERMINAL, NOW, editDict } from "./dictationFixtures";

type EditStep = NonNullable<Dictation["steps"]["edit"]>;
const step = (o: Partial<EditStep>): EditStep => ({ status: "refused", at: NOW.toISOString(), ...o });
const at = (mins: number) => new Date(NOW.getTime() - mins * 60_000).toISOString();
const withSteps = (d: Dictation, steps: Partial<Dictation["steps"]>): Dictation => ({ ...d, steps: { ...d.steps, ...steps } as Dictation["steps"] });

describe("#74-1 Mode filter: All modes · Dictate · Translate · Edit", () => {
  it("the select's options, in order (All modes replaces Dictate and translate)", () => {
    expect(DICTATION_MODES.map((m) => m.label)).toEqual(["All modes", "Dictate", "Translate", "Edit", "Assistant"]); // #75-1 adds Assistant
    expect(DICTATION_MODES.map((m) => m.value)).toEqual(["", "dictate", "translate", "edit", "assistant"]);
  });
  it("?mode=edit round-trips through the URL and reaches the query", () => {
    expect(parseDictationFilters("mode=edit")).toEqual({ mode: "edit" });
    expect(dictationHref({ mode: "edit" })).toBe("#/dictation?mode=edit");
    expect(parseDictationFilters(dictationHref({ mode: "edit", q: "formal" }).split("?")[1])).toEqual({ mode: "edit", q: "formal" });
    expect(dictationQuery({ ...DEFAULT_DICTATION_FILTERS, mode: "edit" }).mode).toBe("edit");
    // an unknown mode is dropped, as before
    expect(parseDictationFilters("mode=rewrite")).toEqual({});
  });
});

describe("#74 §3.2 words: Edit · <op>", () => {
  it.each([
    ["formal", null, "Formal"],
    ["casual", null, "Casual"],
    ["shorter", null, "Shorter"],
    ["longer", null, "Longer"],
    ["grammar", null, "Fix grammar"],
    ["bullets", null, "Bullet points"],
    ["translate", "ar", "Translate → Arabic"],
    ["cleanup", null, "Clean up"],
    ["free", null, "Your words"],
  ])("op %s → %s", (op, target, word) => {
    expect(opWord({ op, target })).toBe(word);
    expect(modeOf({ mode: "edit", target: null, steps: { edit: step({ op, target }) } as Dictation["steps"] })).toBe(`Edit · ${word}`);
  });
  it("no op yet (the edit never ran) is plain Edit; other modes are unchanged", () => {
    expect(opWord(undefined)).toBe("");
    expect(modeOf(E_NOT_HEARD)).toBe("Edit");
    expect(modeOf(D1)).toBe("Dictate");
    expect(modeOf({ mode: "translate", target: "ar" })).toBe("Translate → Arabic");
  });
});

describe("#74 §3.2 guard reasons in words", () => {
  it.each([
    [{ reason: "guard:length", op: "shorter" }, "the rewrite wasn't shorter"],
    [{ reason: "guard:length", op: "longer" }, "the rewrite wasn't longer"],
    [{ reason: "guard:length", op: "formal" }, "the rewrite changed the length too much"],
    [{ reason: "guard:language" }, "the rewrite changed the language"],
    [{ reason: "guard:code" }, "the rewrite changed code"],
    [{ reason: "guard:list" }, "the rewrite wasn't a list"],
    [{ reason: "guard:echo" }, "the model echoed the instruction"],
    [{ reason: "guard:empty" }, "the model answered nothing"],
    [{ reason: "unchanged" }, "the model changed nothing"],
    [{ code: "not_an_edit" }, "not an edit"],
    [{ code: "no_text_model", status: "failed" as const }, "no text model"],
    [{ status: "timeout" as const, code: "timeout" }, "took too long"],
    [{ status: "client-timeout" as const, sec: 32 }, "took too long (32 s)"],
    [{ status: "failed" as const, code: "model_failed" }, "the text model failed"],
    [{ reason: "guard:new" }, "new"],
  ])("%o → %s", (o, words) => {
    expect(editWhy(step(o))).toBe(words);
  });
  it("no edit step at all", () => {
    expect(editWhy(undefined)).toBe("not edited");
  });
});

describe("#74 §3.2 Status: Replaced / Copied / Not changed / Failed / Editing", () => {
  it("Replaced: ok, pasted over the selection, no reason", () => {
    expect(statusOf(E_REPLACED)).toEqual({ tone: "ok", word: "Replaced", why: "" });
  });
  it("Copied: the terminal is copy-only (named by its app), paste with ⌘V / Ctrl+V", () => {
    expect(statusOf(E_TERMINAL)).toEqual({ tone: "ok", word: "Copied", why: "Terminal is copy-only · paste with ⌘V" });
    const linux = { ...E_TERMINAL, client: "linux" as const, app: { id: "org.kde.konsole", name: "Konsole" } };
    expect(statusOf(linux, { mac: false }).why).toBe("Konsole is copy-only · paste with Ctrl+V");
  });
  it.each([
    ["moved", "the selection changed"],
    ["readonly", "the text was read-only"],
    ["access", "Accessibility is off"],
  ])("Copied — %s", (reason, words) => {
    const d = withSteps(E_TERMINAL, { paste: { status: "copied", at: at(0), reason } });
    expect(statusOf(d).why).toBe(`${words} · paste with ⌘V`);
  });
  it("Copied — the client kept the original (kept_original) with no paste step", () => {
    const d = withSteps(E_REPLACED, { paste: undefined, edit: { ...E_REPLACED.steps.edit!, kept_original: true } });
    expect(statusOf(d).word).toBe("Copied");
  });
  it("Not changed (amber): a guard, not an edit, no text model, too long — always 'text unchanged'", () => {
    expect(statusOf(E_GUARD)).toEqual({ tone: "warn", word: "Not changed", why: "the rewrite wasn't shorter · text unchanged" });
    expect(statusOf(E_NOT_EDIT)).toEqual({ tone: "warn", word: "Not changed", why: "not an edit · text unchanged" });
    expect(statusOf(E_NO_MODEL)).toEqual({ tone: "warn", word: "Not changed", why: "no text model · text unchanged" });
    const slow = withSteps(E_GUARD, { edit: step({ status: "client-timeout", sec: 32 }) });
    expect(statusOf(slow).why).toBe("took too long (32 s) · text unchanged");
  });
  it("Failed (red): no instruction heard", () => {
    expect(statusOf(E_NOT_HEARD)).toEqual({ tone: "bad", word: "Failed", why: "no instruction heard · text unchanged" });
    const offline = withSteps(E_NOT_HEARD, { transcribe: { status: "failed", at: at(1), code: "worker_offline" } });
    expect(statusOf(offline).why).toBe("worker offline · text unchanged");
  });
  it("Editing (busy): re-running on the text model", () => {
    expect(statusOf(withEditing(E_GUARD))).toEqual({ tone: "busy", word: "Editing", why: "re-running on sample-7b-instruct" });
    expect(statusOf(withEditing(E_NOT_EDIT))).toEqual({ tone: "busy", word: "Editing", why: "re-running on the text model" });
  });
  it("re-run in the console after the paste: Edited (never Replaced — the new text is not in the document)", () => {
    const d = withSteps(E_REPLACED, { paste: { status: "pasted", at: at(5), via: "cmd-v" }, edit: { ...E_REPLACED.steps.edit!, at: at(0) } });
    expect(statusOf(d)).toEqual({ tone: "ok", word: "Edited", why: "re-run here · not pasted, ready to copy" });
    expect(textRowsOf(d).find((r) => r.key === "result")!.tag).toBeUndefined();
  });
  it("a paste that failed keeps the result: Not pasted", () => {
    const d = withSteps(E_REPLACED, { paste: { status: "failed", at: at(0), error: "secure input field" } });
    expect(statusOf(d)).toEqual({ tone: "warn", word: "Not pasted", why: "secure input field · result kept" });
  });
  it("still transcribing the instruction", () => {
    const d = { ...withSteps(E_REPLACED, { transcribe: { status: "running", at: at(0) }, edit: undefined, paste: undefined }), status: "running" as const };
    expect(statusOf(d).word).toBe("Transcribing");
  });
});

describe("#74 §3.2 Steps", () => {
  const strip = (d: Dictation, long = false) => stepsOf(d, long).map((s) => `${s.tone}|${s.word}|${s.detail}`);
  it("strip: ✓ Heard Turbo · ✓ Edited Formal · ✓ Replaced in Mail", () => {
    expect(strip(E_REPLACED)).toEqual(["ok|Heard|Turbo", "ok|Edited|Formal", "ok|Replaced|in Mail"]);
  });
  it("opened: the instruction, the model and seconds, how to undo", () => {
    expect(strip(E_REPLACED, true)).toEqual([
      "ok|Heard|“make it formal” — Turbo · 0.6 s",
      "ok|Edited|Formal — sample-7b-instruct · 2.1 s",
      "ok|Replaced|in Mail with ⌘V — ⌘Z in Mail brings the original back",
    ]);
  });
  it("the ⌘C path says so; a copy says the selection was left as it was", () => {
    expect(strip(E_TERMINAL)).toEqual(["ok|Heard|Turbo", "ok|Edited|Shorter", "ok|Copied|Terminal is copy-only"]);
    expect(strip(E_TERMINAL, true)).toEqual([
      "ok|Heard|“shorter” — Turbo · 0.5 s",
      "ok|Edited|Shorter — sample-7b-instruct · 1.4 s · selection read with ⌘C",
      "ok|Copied|Terminal is copy-only — the selection was left as it was",
    ]);
  });
  it("⚠ Not edited <why> for a refusal, ✗ for no text model; no paste step when nothing was pasted", () => {
    expect(strip(E_GUARD)).toEqual(["ok|Heard|Turbo", "warn|Not edited|the rewrite wasn't shorter"]);
    expect(strip(E_GUARD, true)[1]).toBe("warn|Not edited|the rewrite wasn't shorter — Shorter · sample-7b-instruct · 1.2 s");
    expect(strip(E_NOT_EDIT)[1]).toBe("warn|Not edited|not an edit");
    expect(strip(E_NO_MODEL)[1]).toBe("bad|Not edited|no text model");
  });
  it("↻ Editing while a re-run is out", () => {
    expect(strip(withEditing(E_GUARD))[1]).toBe("busy|Editing|Shorter");
  });
  it("Linux: Ctrl+V / Ctrl+Z, and the desktop has no app name", () => {
    const d: Dictation = { ...E_REPLACED, client: "linux", app: null, steps: { ...E_REPLACED.steps, paste: { status: "pasted", at: at(0), via: "ctrl-v" } } };
    expect(strip(d, true)[2]).toBe("ok|Replaced|over the selection with Ctrl+V — Ctrl+Z brings the original back");
  });
  it("a failed instruction: ✗ Not heard", () => {
    expect(strip(E_NOT_HEARD)[0]).toBe("bad|Not heard|failed");
  });
});

describe("#74 §3.2 opened: Instruction · Original · Result", () => {
  it("Instruction (quoted, + op tag, no Copy) · Original + Copy · Result + replaced + Copy", () => {
    const [i, o, r] = textRowsOf(E_REPLACED);
    expect(i).toMatchObject({ key: "instruction", label: "Instruction", text: "“make it formal”", op: "Formal", noCopy: true });
    expect(o).toMatchObject({ key: "original", label: "Original", text: "hey can u send me the file by tmrw thx", copyLabel: "Copy the original" });
    expect(r).toMatchObject({ key: "result", label: "Result", text: "Could you please send me the file by tomorrow? Thank you.", tag: "replaced", copyLabel: "Copy the result" });
    expect(textRowsOf(E_REPLACED)).toHaveLength(3);
  });
  it("a copy is tagged copied", () => {
    expect(textRowsOf(E_TERMINAL)[2].tag).toBe("copied");
  });
  it("not changed: no result text (so no Copy), the reason muted in its place", () => {
    const r = textRowsOf(E_GUARD)[2];
    expect(r.text).toBeNull();
    expect(r.note).toBe("not changed — the rewrite wasn't shorter");
    expect(textRowsOf(E_NOT_EDIT)[2].note).toBe("not changed — not an edit");
    expect(textRowsOf(E_NOT_HEARD)[2].note).toBe("not changed — no instruction heard");
    expect(textRowsOf(withEditing(E_GUARD))[2].note).toBe("editing…");
  });
  it("a missing instruction / original says so", () => {
    expect(textRowsOf(E_NOT_HEARD)[0]).toMatchObject({ text: null, note: "nothing heard — failed" });
    const gone = editDict({ id: "x", original: null, steps: E_GUARD.steps });
    expect(textRowsOf(gone)[1]).toMatchObject({ text: null, note: "the selected text wasn't kept" });
  });
  it("Re-run edit's own instruction wins over the spoken one", () => {
    const d = { ...E_REPLACED, text: { ...E_REPLACED.text, instruction: "make it casual" } };
    expect(instructionOf(d)).toBe("make it casual");
    expect(textRowsOf(d)[0].text).toBe("“make it casual”");
    expect(instructionOf(D1)).toBeNull();
  });
});

describe("#74 Copy, take line, tone", () => {
  it("Copy copies what the document says now: the result, else the original — never the instruction", () => {
    expect(copyTextOf(E_REPLACED)).toBe("Could you please send me the file by tomorrow? Thank you.");
    expect(copyTextOf(E_GUARD)).toBe("ok thanks");
    expect(copyTextOf({ ...E_ARABIC, text: { ...E_ARABIC.text, copy: null } })).toBe("نشوفك في المحطة الساعة ستة");
    expect(copyTextOf({ ...E_GUARD, text: { ...E_GUARD.text, copy: null } })).toBe("ok thanks");
  });
  it("the Take line says instruction audio", () => {
    expect(takeLine(E_REPLACED, "audio deleted after 7 days")).toBe("Mail · Whisper Dictate 0.1.0 on Mac · 1.6 s instruction audio");
  });
  it("no tone word on the phone meta line for an edit (the op is already there)", () => {
    expect(toneMetaOf(E_REPLACED)).toBe("");
  });
  it("Re-run edit errors in words", () => {
    expect(editErrorText("timeout", "x")).toBe("The edit took too long — nothing was changed.");
    expect(editErrorText("not_an_edit", "x")).toBe("That isn't an edit — try “make it shorter”.");
    expect(editErrorText("original_gone", "x")).toBe("The original text wasn't kept, so the edit can't run again.");
    expect(editErrorText("no_text_model", "x")).toMatch(/System → Text model/);
    expect(editErrorText("model_failed", "x")).toBe("The text model failed — nothing was changed.");
    expect(editErrorText(null, "fallback")).toBe("fallback");
  });
  it("withEditing keeps the old result on screen", () => {
    const d = withEditing(E_REPLACED);
    expect(d.steps.edit!.status).toBe("running");
    expect(d.text).toBe(E_REPLACED.text);
    expect(E_REPLACED.steps.edit!.status).toBe("ok"); // not mutated
  });
});
