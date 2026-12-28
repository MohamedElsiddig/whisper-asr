import { afterEach, describe, expect, it, vi } from "vitest";
import { api, dictationsQueryString, jobsQueryString } from "../api/client";
import { TOPICS } from "../api/store";
import type { Dictation, Job } from "../api/types";
import {
  appOf,
  codeWords,
  copyTextOf,
  defaultRetxModel,
  dictationErrorText,
  dictationFiltered,
  dictationHref,
  dictationQuery,
  dictationSince,
  DEFAULT_DICTATION_FILTERS,
  errorCode,
  guardWords,
  isBusy,
  isRtl,
  mergeLive,
  modeOf,
  modelName,
  parseDictationFilters,
  retranscribeChoices,
  secOf,
  statusOf,
  stepsOf,
  takeLine,
  textRowsOf,
  whenOf,
} from "../lib/dictations";
import { hiddenByDefault, jobSourceQuery, looksLikeDictation, historyHref, isSourceFilter, parseHistoryFilters, passesLocalFilters, SOURCE_LABEL, SOURCE_OPTIONS, sourceOf } from "../lib/history";
import { hrefFor, parseHash } from "../lib/router";
import { D1, D2, D3, D4, D5, D6, D7, D8, NOW, dict } from "./dictationFixtures";

const words = (d: Dictation, long = false) => stepsOf(d, long).map((s) => [s.tone, s.word, s.detail]);

describe("#72-3 status: one word + one reason per sample take (spec §2)", () => {
  const cases: [string, Dictation, string, string, string][] = [
    ["d1 pasted (cleaned)", D1, "ok", "Pasted", ""],
    ["d2 clean-up timed out", D2, "warn", "Pasted as spoken", "clean-up timed out (15 s)"],
    ["d3 copied (Accessibility off)", D3, "ok", "Copied", "Accessibility is off · paste with ⌘V"],
    ["d4 worker offline", D4, "bad", "Failed", "worker offline · audio kept"],
    ["d5 clean-up refused", D5, "warn", "Pasted as spoken", "clean-up refused: it changed the length too much"],
    ["d6 translated to Arabic", D6, "ok", "Pasted", ""],
    ["d7 secure input field", D7, "warn", "Not pasted", "secure input field · text kept"],
    ["d8 audio deleted, pasted", D8, "ok", "Pasted", ""],
  ];
  it.each(cases)("%s", (_n, d, tone, word, why) => {
    expect(statusOf(d)).toEqual({ tone, word, why });
  });

  it("a console re-transcribe running is Re-transcribing (busy), on the model and the worker", () => {
    const d = { ...D1, status: "running" as const, steps: { ...D1.steps, retranscribe: { status: "running" as const, at: D1.created_at, model: "cohere", job_id: "j" } } };
    expect(statusOf(d)).toEqual({ tone: "busy", word: "Re-transcribing", why: "on Cohere Transcribe 2 · This Mac" });
    expect(isBusy(d)).toBe(true);
    expect(isBusy(D1)).toBe(false);
  });

  it("a take still transcribing says so (busy)", () => {
    const d = dict({ id: "r", status: "running", steps: { transcribe: { status: "running", at: NOW.toISOString() } } });
    expect(statusOf(d).word).toBe("Transcribing");
    expect(statusOf(d).tone).toBe("busy");
  });

  it("a failed client Retry that kept the old text is not Failed (the text is still there)", () => {
    const d = { ...D1, status: "ok" as const, steps: { ...D1.steps, transcribe: { status: "failed" as const, at: D1.created_at, code: "worker_offline" } } };
    expect(statusOf(d).word).toBe("Pasted");
  });

  it("no paste report (an older client, Linux before its report lands): Transcribed, never a claimed paste", () => {
    const d = dict({ id: "np", client: "linux", text: { spoken: "hello" } });
    expect(statusOf(d)).toEqual({ tone: "ok", word: "Transcribed", why: "" });
    const timedOut = { ...d, steps: { ...d.steps, cleanup: { status: "client-timeout" as const, at: d.created_at, sec: 17 } } };
    expect(statusOf(timedOut)).toEqual({ tone: "warn", word: "Not cleaned", why: "clean-up timed out (17 s)" });
  });

  it("a translation that failed on an English take keeps the transcript: Pasted as spoken, with why", () => {
    const d = { ...D3, steps: { ...D3.steps, translate: { status: "failed" as const, at: D3.created_at, code: "timeout" }, paste: { status: "pasted" as const, at: D3.created_at } } };
    expect(statusOf(d)).toEqual({ tone: "warn", word: "Pasted as spoken", why: "translation failed (timed out)" });
  });

  it("Copied on Linux says Ctrl+V; denied paste is Not pasted", () => {
    const lin = { ...D5, steps: { ...D5.steps, cleanup: undefined, paste: { status: "copied" as const, at: D5.created_at, via: "clipboard" as const } } };
    expect(statusOf(lin)).toEqual({ tone: "ok", word: "Copied", why: "copied to the clipboard · paste with Ctrl+V" });
    const denied = { ...D5, steps: { ...D5.steps, paste: { status: "denied" as const, at: D5.created_at, via: "portal" as const } } };
    expect(statusOf(denied)).toEqual({ tone: "warn", word: "Not pasted", why: "paste was denied · text kept" });
  });

  it("a failed take whose audio is gone says so", () => {
    expect(statusOf({ ...D4, audio_available: false }).why).toBe("worker offline · audio deleted");
  });
});

describe("#72-3 step strip: icon + word + detail; skipped steps are not shown", () => {
  it("short strip per sample", () => {
    expect(words(D1)).toEqual([["ok", "Transcribed", "Turbo"], ["ok", "Cleaned up", "light"], ["ok", "Pasted", "into Mail"]]);
    expect(words(D2)).toEqual([["ok", "Transcribed", "Turbo"], ["warn", "Clean-up timed out", "15 s"], ["ok", "Pasted", "into Slack"]]);
    // an old take of a retired model shows the stored name
    expect(words(D3)).toEqual([["ok", "Transcribed", "large-v3"], ["ok", "Translated → English", ""], ["ok", "Copied", "Accessibility is off"]]);
    expect(words(D4)).toEqual([["bad", "Not transcribed", "worker offline"]]);
    expect(words(D5)).toEqual([["ok", "Transcribed", "Turbo"], ["warn", "Clean-up refused", "it changed the length too much"], ["ok", "Pasted", "via typing"]]);
    expect(words(D6)).toEqual([["ok", "Transcribed", "Turbo"], ["ok", "Translated → Arabic", ""], ["ok", "Pasted", "into Messages"]]);
    expect(words(D7)).toEqual([["ok", "Transcribed", "Turbo"], ["ok", "Cleaned up", "light"], ["warn", "Not pasted", "secure input field"]]);
  });

  it("long list carries model and seconds", () => {
    expect(words(D1, true)).toEqual([["ok", "Transcribed", "Turbo · 1.1 s"], ["ok", "Cleaned up", "light · 2.4 s"], ["ok", "Pasted", "into Mail"]]);
    expect(words(D3, true)[1]).toEqual(["ok", "Translated → English", "1.2 s"]);
  });

  it("a skipped translation is not shown; a re-transcribe failure is", () => {
    const d = { ...D6, steps: { ...D6.steps, translate: { status: "skipped" as const, at: D6.created_at }, retranscribe: { status: "failed" as const, at: D6.created_at, model: "large-v3", code: "audio_gone" } } };
    expect(words(d).map((x) => x[1])).toEqual(["Transcribed", "Pasted", "Re-transcribe failed"]);
    expect(words(d).at(-1)).toEqual(["warn", "Re-transcribe failed", "the audio was deleted"]);
  });
});

describe("#72 details: the texts, each with why a missing one is missing", () => {
  it("dictate with clean-up: Spoken + Cleaned up (pasted)", () => {
    const rows = textRowsOf(D1);
    expect(rows.map((r) => [r.label, !!r.text, r.pasted])).toEqual([["Spoken", true, false], ["Cleaned up", true, true]]);
  });
  it("clean-up timed out / refused / off say why", () => {
    expect(textRowsOf(D2)[1]).toMatchObject({ text: null, note: "not cleaned — timed out after 15 s" });
    expect(textRowsOf(D5)[1]).toMatchObject({ text: null, note: "not cleaned — refused: it changed the length too much" });
    expect(textRowsOf(dict({ id: "x", text: { spoken: "hi" } }))[1]).toMatchObject({ note: "clean-up was off" });
  });
  it("translate: Spoken · <language> + Translated · <target>; no clean-up row when none ran", () => {
    expect(textRowsOf(D3).map((r) => [r.label, r.pasted])).toEqual([["Spoken · Arabic", false], ["Translated · English", true]]);
    expect(textRowsOf(D6).map((r) => r.label)).toEqual(["Spoken · English", "Translated · Arabic"]);
  });
  it("a failed take: Spoken says nothing was heard, and why", () => {
    expect(textRowsOf(D4)).toEqual([expect.objectContaining({ label: "Spoken", text: null, note: "nothing — worker offline" })]);
  });
  it("copy is cleaned ?? translated ?? spoken", () => {
    expect(copyTextOf(D1)).toBe(D1.text.cleaned);
    expect(copyTextOf(D3)).toBe(D3.text.translated);
    expect(copyTextOf(D2)).toBe(D2.text.spoken);
    expect(copyTextOf(D4)).toBeNull();
  });
  it("the take line", () => {
    expect(takeLine(D2, "audio deleted after 7 days")).toBe("Slack · Whisper Dictate 0.1.0 on Mac · 4.8 s audio");
    expect(takeLine(D8, "audio deleted after 7 days")).toBe("Notes · Whisper Dictate 0.1.0 on Mac · 7.4 s audio · audio deleted after 7 days");
    expect(takeLine({ ...D5, attempts: 2 }, "x")).toBe("Linux desktop · Whisper Dictate 0.1.0 on Linux · 3.2 s audio · 2 tries");
  });
});

describe("#72 words", () => {
  it("time: today, yesterday, a date", () => {
    expect(whenOf(D1.created_at, NOW)).toBe("13:21");
    expect(whenOf(D6.created_at, NOW)).toBe("Yesterday 18:13");
    expect(whenOf(D8.created_at, NOW)).toBe("31 Oct 13:25");
    expect(whenOf("not a date", NOW)).toBe("—");
  });
  it("app, mode, seconds, model, guards, codes", () => {
    expect(appOf(D1)).toBe("Mail");
    expect(appOf(D5)).toBe("Linux desktop");
    expect(appOf({ client: "mac", app: null })).toBe("Unknown app");
    expect(modeOf(D3)).toBe("Translate → English");
    expect(modeOf(D1)).toBe("Dictate");
    expect(secOf(6.2)).toBe("6.2 s");
    expect(secOf(15)).toBe("15 s");
    expect(secOf(null)).toBe("");
    expect(modelName("large-v3-turbo")).toBe("Turbo");
    expect(modelName("mlx-community/whisper-large-v3-mlx")).toBe("mlx-community/whisper-large-v3-mlx"); // retired: as stored
    expect(modelName("something-else")).toBe("something-else");
    expect(guardWords("guard:echo")).toBe("it repeated the instructions");
    expect(guardWords("guard:new")).toBe("new");
    expect(codeWords("worker_offline")).toBe("worker offline");
    expect(codeWords("weird_code")).toBe("weird code");
    expect(codeWords(null, "the model crashed")).toBe("the model crashed");
  });
  it("Arabic text reads right-to-left", () => {
    expect(isRtl(D6.text.translated)).toBe(true);
    expect(isRtl(D1.text.cleaned)).toBe(false);
    expect(isRtl(null)).toBe(false);
  });
});

describe("#72 Re-transcribe…: local models, the Compare checks, Cohere by default (owner, 28 Dec)", () => {
  const models = [
    { key: "turbo" as const, installed: true, offered: true },
    { key: "cohere" as const, installed: true, offered: true },
  ];
  it("an English dictate take: Cohere, Turbo; Arabic dialects refused; Cohere is the default", () => {
    const c = retranscribeChoices(D1, models, true);
    expect(c.map((x) => [x.label, x.why])).toEqual([
      ["Cohere Transcribe 2 · most accurate", null],
      ["Turbo · fast", null],
      ["Turbo · Arabic dialects · Arabic only", "Arabic only — this take is English"],
    ]);
    expect(defaultRetxModel(c)).toBe("cohere");
  });
  it("an Arabic translate take: Turbo · Arabic dialects can't translate; Cohere can (then the text model) and is the default", () => {
    const c = retranscribeChoices(D3, models, true);
    expect(c.find((x) => x.key === "cohere")?.why).toBeNull();
    expect(c.find((x) => x.key === "turbo-ar")?.why).toBe("can't translate");
    expect(defaultRetxModel(c)).toBe("cohere");
  });
  it("a take under 4 s: Cohere is greyed out and the default is Turbo", () => {
    const c = retranscribeChoices({ ...D1, audio_sec: 3.2 }, models, false);
    expect(c.find((x) => x.key === "cohere")?.why).toBe("too short (under 4 s)");
    expect(defaultRetxModel(c)).toBe("turbo");
  });
  it("Cohere not downloaded greys it out; a worker without Cohere doesn't list it", () => {
    const c = retranscribeChoices(D1, [{ key: "turbo", installed: true, offered: true }, { key: "cohere", installed: false, offered: true }], false);
    expect(c.map((x) => x.key)).toEqual(["cohere", "turbo"]);
    expect(c[0].why).toBe("not downloaded");
    expect(defaultRetxModel(c)).toBe("turbo");
    expect(retranscribeChoices(D1, [{ key: "turbo", installed: true, offered: true }], false).map((x) => x.key)).toEqual(["turbo"]);
  });
  it("an unknown model list greys nothing out (the backend still checks)", () => {
    const c = retranscribeChoices(D1, [], false);
    expect(c.every((x) => x.why == null)).toBe(true);
    expect(defaultRetxModel(c)).toBe("turbo");
  });
});

describe("#72 error codes → words", () => {
  it("each refusal reads as a sentence; unknown codes keep the message", () => {
    expect(dictationErrorText("audio_gone", "x", "audio deleted after 7 days")).toBe("Can't re-transcribe: audio deleted after 7 days.");
    expect(dictationErrorText("running", "x")).toMatch(/still running/);
    expect(dictationErrorText("english_only", "x")).toMatch(/English only/);
    expect(dictationErrorText("model_not_installed", "x")).toMatch(/isn't downloaded/);
    expect(dictationErrorText("no_text_model", "x")).toMatch(/No local text model/);
    expect(dictationErrorText("timeout", "x")).toMatch(/timed out/);
    expect(dictationErrorText("something", "fallback")).toBe("fallback");
    expect(errorCode({ body: { code: "running" } })).toBe("running");
    expect(errorCode(new Error("x"))).toBeNull();
  });
});

describe("#72 filters and the URL", () => {
  it("round-trips through #/dictation?…, dropping defaults and unknown values", () => {
    const f = { ...DEFAULT_DICTATION_FILTERS, q: "budget", client: "mac" as const, status: "failed" as const, mode: "translate" as const, range: "7d" as const };
    const href = dictationHref(f);
    expect(href).toBe("#/dictation?q=budget&client=mac&status=failed&mode=translate&range=7d");
    expect(parseDictationFilters(href.split("?")[1])).toEqual({ q: "budget", client: "mac", status: "failed", mode: "translate", range: "7d" });
    expect(parseDictationFilters("client=windows&status=nope&mode=x&range=any")).toEqual({});
    expect(dictationHref(DEFAULT_DICTATION_FILTERS)).toBe("#/dictation");
    expect(dictationFiltered(DEFAULT_DICTATION_FILTERS)).toBe(false);
    expect(dictationFiltered(f)).toBe(true);
  });
  it("the router opens the page with its filters; the nav href", () => {
    expect(parseHash("#/dictation?client=linux")).toMatchObject({ page: "dictation", dictation: { client: "linux" } });
    expect(parseHash("#/dictation")).toMatchObject({ page: "dictation", dictation: {} });
    expect(hrefFor.dictation).toBe("#/dictation");
    expect(hrefFor.filteredDictation({ status: "partial" })).toBe("#/dictation?status=partial");
  });
  it("since: today = local midnight; 7 / 30 days", () => {
    const now = new Date(2026, 10, 9, 13, 25);
    expect(dictationSince("any", now)).toBeUndefined();
    expect(new Date(dictationSince("today", now)!).getHours()).toBe(0);
    expect(new Date(dictationSince("7d", now)!).getDate()).toBe(2);
  });
  it("the query sends only what is set", () => {
    expect(dictationQuery(DEFAULT_DICTATION_FILTERS)).toEqual({ q: undefined, client: undefined, status: undefined, mode: undefined, since: undefined, limit: 50 });
    expect(dictationsQueryString({ q: "  hi ", status: "ok", client: "mac", mode: "dictate", limit: 50, cursor: "c1" })).toBe("?q=hi&status=ok&client=mac&mode=dictate&limit=50&cursor=c1");
    expect(dictationsQueryString({})).toBe("");
    expect(dictationsQueryString({ q: "x".repeat(300) })).toBe(`?q=${"x".repeat(200)}`);
  });
});

describe("#72 API client (contract routes)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const stub = (status = 200, body: unknown = {}) => {
    const f = vi.fn(async () => new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", f);
    return f;
  };
  const call = (f: ReturnType<typeof stub>, i = 0) => {
    const [url, init] = f.mock.calls[i] as unknown as [string, RequestInit];
    return { url, method: init?.method ?? "GET", body: init?.body ? JSON.parse(String(init.body)) : undefined, headers: new Headers(init?.headers) };
  };
  it("list, one, re-transcribe, clean-up, delete, clear", async () => {
    let f = stub(200, { items: [], next_cursor: null, keep_history: true });
    await api.dictations({ client: "linux", limit: 5 });
    expect(call(f)).toMatchObject({ url: "/api/dictations?client=linux&limit=5", method: "GET" });
    expect(call(f).headers.get("X-Client-Id")).toMatch(/^c-/);
    f = stub(200, D1);
    await api.dictation("a b");
    expect(call(f).url).toBe("/api/dictations/a%20b");
    f = stub(202, D1);
    await api.retranscribeDictation("d1", { model: "cohere", cleanup: true, style: "light" });
    expect(call(f)).toMatchObject({ url: "/api/dictations/d1/retranscribe", method: "POST", body: { model: "cohere", cleanup: true, style: "light" } });
    f = stub(200, D1);
    await api.cleanupDictation("d1", { style: "formal" });
    expect(call(f)).toMatchObject({ url: "/api/dictations/d1/cleanup", method: "POST", body: { style: "formal" } });
    f = stub(204);
    await api.deleteDictation("d1");
    expect(call(f)).toMatchObject({ url: "/api/dictations/d1", method: "DELETE" });
    f = stub(200, { deleted: 8 });
    expect(await api.clearDictations()).toEqual({ deleted: 8 });
    expect(call(f)).toMatchObject({ url: "/api/dictations/clear", method: "POST", body: { confirm: true } });
  });
  it("an error keeps the backend code in ApiError.body", async () => {
    stub(409, { error: "audio deleted", detail: "audio deleted", code: "audio_gone" });
    const e = await api.retranscribeDictation("d8").catch((x) => x);
    expect(e.status).toBe(409);
    expect(errorCode(e)).toBe("audio_gone");
  });
  it("the live topic exists", () => {
    expect(TOPICS).toContain("dictations");
  });
});

describe("#72-1 B: History hides dictation takes by default, keeps a Source: Dictation option", () => {
  const job = (source: Job["source"], channels: 1 | 2 = 1) => ({ id: source, source, channels, model: "turbo" }) as unknown as Job;
  it("the source vocabulary", () => {
    expect(SOURCE_OPTIONS.map((o) => o.label)).toContain("Dictation");
    expect(SOURCE_LABEL.dictation).toBe("Dictation");
    expect(sourceOf(job("dictation"))).toBe("dictation");
    expect(sourceOf(job("homeassistant"))).toBe("api");
    expect(isSourceFilter("dictation")).toBe(true);
    expect(parseHistoryFilters("source=dictation")).toMatchObject({ source: "dictation" });
    expect(historyHref({ source: "dictation" })).toBe("#/history?source=dictation");
  });
  it("hidden under Any source, shown under Dictation, and only dictation there", () => {
    expect(hiddenByDefault(job("dictation"), { source: "" })).toBe(true);
    expect(passesLocalFilters(job("dictation"), { source: "", model: "" })).toBe(false);
    expect(passesLocalFilters(job("upload"), { source: "", model: "" })).toBe(true);
    expect(passesLocalFilters(job("dictation"), { source: "dictation", model: "" })).toBe(true);
    expect(passesLocalFilters(job("api"), { source: "dictation", model: "" })).toBe(false);
    expect(passesLocalFilters(job("dictation"), { source: "api", model: "" })).toBe(false);
  });
});

describe("review S1: Copied with a failed clean-up keeps the reason", () => {
  it("copied + clean-up timed out / failed / refused / translation failed: warn, the problem first", () => {
    const base = { ...D3, mode: "dictate" as const, steps: { ...D3.steps, translate: undefined } };
    const st = (extra: object) => statusOf({ ...base, steps: { ...base.steps, ...extra } } as Dictation);
    expect(st({ cleanup: { status: "client-timeout", at: "x", sec: 15 } })).toEqual({ tone: "warn", word: "Copied", why: "clean-up timed out (15 s) · Accessibility is off · paste with ⌘V" });
    expect(st({ cleanup: { status: "failed", at: "x", code: "model_failed" } }).why).toMatch(/^clean-up failed \(the text model failed\) · /);
    expect(st({ cleanup: { status: "refused", at: "x", reason: "guard:echo" } }).why).toMatch(/^clean-up refused: it repeated the instructions · /);
    expect(statusOf({ ...D3, steps: { ...D3.steps, translate: { status: "failed", at: "x", code: "timeout" } } }).why).toMatch(/^translation failed \(timed out\) · /);
    // nothing went wrong: still the ok Copied
    expect(statusOf(D3).tone).toBe("ok");
  });
});

describe("review S2: a live refetch merges into the paged-in rows", () => {
  const mk = (n: number) => dict({ id: `e${n}`, mins: n * 10, text: { spoken: `take ${n}` } });
  const all = Array.from({ length: 6 }, (_, i) => mk(i + 1)); // newest first
  it("not paged past the first page: the page is the truth, with its cursor", () => {
    expect(mergeLive(all.slice(0, 3), "3", [mk(0), ...all.slice(0, 2)], "3")).toEqual({ items: [mk(0), ...all.slice(0, 2)], cursor: "3" });
  });
  it("paged in: new on top, changed replaced, deleted in the window dropped, older rows and the cursor kept", () => {
    const changed = { ...all[1], text: { ...all[1].text, copy: "new text" } };
    const page = [mk(0), all[0], changed]; // e3 deleted (inside the window? no: window ends at e2)
    const r = mergeLive(all, "6", page, "3");
    expect(r.items.map((d) => d.id)).toEqual(["e0", "e1", "e2", "e3", "e4", "e5", "e6"]);
    expect(r.items[2].text.copy).toBe("new text");
    expect(r.cursor).toBe("6");
    // a take deleted inside the window goes
    const r2 = mergeLive(all, "6", [all[0], all[2]], "2");
    expect(r2.items.map((d) => d.id)).toEqual(["e1", "e3", "e4", "e5", "e6"]);
  });
  it("the page is everything: replace, no cursor", () => {
    expect(mergeLive(all, "6", all.slice(0, 2), null)).toEqual({ items: all.slice(0, 2), cursor: null });
  });
});

describe("review W2: History asks the server to hide dictation jobs", () => {
  it("exclude_source by default, source=dictation when picked; in the query string", () => {
    expect(jobSourceQuery({ source: "" })).toEqual({ exclude_source: "dictation" });
    expect(jobSourceQuery({ source: "upload" })).toEqual({ exclude_source: "dictation" });
    expect(jobSourceQuery({ source: "dictation" })).toEqual({ source: "dictation" });
    expect(jobsQueryString({ limit: 50, exclude_source: "dictation" })).toBe("?limit=50&exclude_source=dictation");
    expect(jobsQueryString({ source: "dictation" })).toBe("?source=dictation");
  });
  it("a search-only row is recognised by the contract's dictation file name", () => {
    expect(looksLikeDictation("Dictation · Mac · 13:21:04")).toBe(true);
    expect(looksLikeDictation("Dictation · Linux · 09:02:59")).toBe(true);
    expect(looksLikeDictation("Dictation notes.m4a")).toBe(false);
    expect(looksLikeDictation(null)).toBe(false);
  });
});
