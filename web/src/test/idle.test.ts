/** MI · S3 (#64n–p): the words of the Unload when idle block (lib/idle.ts). */
import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { IdleKindState, WorkerIdle } from "../api/types";
import {
  aboutTime, decodeIdle, encodeIdle, idleChoices, idleErrorText, idleLabel, idleMem, idlePlace, idleReadText, idleStatus,
  IDLE_OPTIONS, IDLE_UNREADABLE, idleUnusable, errorKind, kindSub, memSize, NEVER_LABEL, pointerSummary, reasonText, roomHint, secondsLeft,
} from "../lib/idle";

const K = (o: Partial<IdleKindState> = {}): IdleKindState => ({
  supported: true, reason: null, minutes: 5, default: 5, loaded: false, busy: false, models: [], vram_mb: null, unloads_in_s: null, ...o,
});
export const idleFixture = (o: Partial<WorkerIdle> = {}, kinds: Partial<WorkerIdle["kinds"]> = {}): WorkerIdle => ({
  worker_id: "w1", worker_name: "gpu-laptop", mode: "worker", saved: true, options: IDLE_OPTIONS, read_at: "2026-10-31T10:00:00Z",
  ...o,
  kinds: { whisper: K(), text: K(), tts: K({ minutes: 30, default: 30 }), ...kinds },
});

describe("option labels", () => {
  it("names every contract option, Never in the owner's words", () => {
    expect(IDLE_OPTIONS.map(idleLabel)).toEqual(["1 min", "2 min", "5 min", "10 min", "15 min", "30 min", "1 hour", "2 hours", "8 hours", "24 hours", NEVER_LABEL]);
    expect(NEVER_LABEL).toBe("Never — keep it loaded");
  });
  it("reads a value off the list as what it is", () => {
    expect(idleLabel(0)).toBe("Right after each job");
    expect(idleLabel(0.5)).toBe("30 s");
    expect(idleLabel(7)).toBe("7 min");
    expect(idleLabel(90)).toBe("1 h 30 min");
  });
  it("round-trips the select value", () => {
    for (const v of [...IDLE_OPTIONS, 0.5, 0]) expect(decodeIdle(encodeIdle(v))).toBe(v);
  });
});

describe("idleChoices", () => {
  it("worker mode offers the contract's list with Never last", () => {
    const c = idleChoices(IDLE_OPTIONS, 5, "worker");
    expect(c.map((x) => x.value)).toEqual(["1", "2", "5", "10", "15", "30", "60", "120", "480", "1440", "never"]);
  });
  it("legacy mode never offers Never", () => {
    expect(idleChoices(IDLE_OPTIONS, 5, "legacy").some((x) => x.value === "never")).toBe(false);
  });
  it("a value not in the list is an extra option in its numeric place", () => {
    const c = idleChoices(IDLE_OPTIONS, 7, "worker").map((x) => x.label);
    expect(c.slice(0, 5)).toEqual(["1 min", "2 min", "5 min", "7 min", "10 min"]);
    const l = idleChoices(IDLE_OPTIONS, 0.5, "legacy").map((x) => x.label);
    expect(l[0]).toBe("30 s");
    expect(idleChoices(IDLE_OPTIONS, 0, "legacy")[0].label).toBe("Right after each job");
  });
  it("falls back to the contract list when the answer has none", () => {
    expect(idleChoices(undefined, 5, "worker")).toHaveLength(11);
  });
});

describe("status lines", () => {
  const t0 = 1_000_000;
  it("loaded with a timer: unloads in about N min, counted down locally", () => {
    const st = K({ loaded: true, unloads_in_s: 239, vram_mb: 2200 });
    expect(idleStatus("whisper", st, t0, t0)).toEqual({ on: true, text: "loaded now · unloads in about 4 min", amber: null });
    expect(idleStatus("whisper", st, t0, t0 + 120_000).text).toBe("loaded now · unloads in about 2 min");
    expect(idleStatus("whisper", st, t0, t0 + 239_000).text).toBe("loaded now · unloading now");
    expect(secondsLeft(st, t0, t0 + 1e9)).toBe(0);
  });
  it("not loaded: loads on the next job | clean-up | spoken reply", () => {
    expect(idleStatus("whisper", K(), t0, t0).text).toBe("not loaded · loads on the next job");
    expect(idleStatus("text", K(), t0, t0).text).toBe("not loaded · loads on the next clean-up");
    expect(idleStatus("tts", K(), t0, t0).text).toBe("not loaded · loads on the next spoken reply");
  });
  it("Never: stays loaded + an amber held memory", () => {
    const s = idleStatus("tts", K({ minutes: "never", loaded: true, vram_mb: 3300 }), t0, t0);
    expect(s).toEqual({ on: true, text: "loaded now · stays loaded", amber: "holds about 3.3 GB of GPU memory" });
    expect(idleStatus("tts", K({ minutes: "never" }), t0, t0).text).toBe("not loaded · loads on the next spoken reply, then stays loaded");
  });
  it("busy, and a legacy worker that can't say when", () => {
    expect(idleStatus("whisper", K({ loaded: true, busy: true }), t0, t0).text).toBe("loaded now · in use");
    expect(idleStatus("whisper", K({ loaded: true, default: null }), t0, t0).text).toBe("loaded now · unloads after 5 min idle");
  });
  it("time and size words", () => {
    expect(aboutTime(30)).toBe("about 1 min");
    expect(aboutTime(4800)).toBe("about 1 h 20 min");
    expect(aboutTime(3600)).toBe("about 1 h");
    expect(memSize(600)).toBe("600 MB");
    expect(memSize(2200)).toBe("2.2 GB");
  });
});

describe("unsupported kinds and copy", () => {
  it("says why a kind shows —", () => {
    expect(reasonText("text", "worker_update_needed")).toBe("update this worker to set it");
    expect(reasonText("tts", "not_on_this_worker")).toBe("no voice model on this worker");
    expect(reasonText("text", "runtime_missing")).toMatch(/runtime isn't installed/);
    expect(reasonText("tts", "something_new")).toBe("not available on this worker");
  });
  it("sub line: resident models and the default", () => {
    expect(kindSub(K({ models: ["large-v3-turbo"], default: 5 }))).toBe("large-v3-turbo · default 5 min");
    expect(kindSub(K({ default: null }))).toBe("");
  });
  it("64o in the owner's wording", () => {
    const t = roomHint(idleFixture(), "the graphics card");
    expect(t).toBe(
      "when Whisper, the text model or LM Studio needs space on the graphics card, an idle voice model is unloaded first, even before its 30 min are up — never in the middle of a sentence. Speaking can free an idle text model, never Whisper.",
    );
    expect(roomHint(idleFixture({}, { tts: K({ minutes: 60 }) }), "the graphics card")).toMatch(/before its 1 hour is up/);
    expect(roomHint(idleFixture({}, { tts: K({ minutes: "never" }) }), "the graphics card")).toMatch(/even though it is set to Never/);
    const mac = roomHint(idleFixture({}, { tts: { supported: false, reason: "not_on_this_worker" } }), "the Mac's memory");
    expect(mac).toMatch(/^when Whisper, the text model or LM Studio needs space on the Mac's memory/);
    expect(mac).not.toMatch(/voice/);
    // LFM3-Audio is retired from the console: no engine is named in any variant.
    for (const m of [30, 60, "never", null] as const) expect(roomHint(idleFixture({}, { tts: K({ minutes: m }) }), "the graphics card")).not.toMatch(/LFM3/);
  });
  it("where the room is", () => {
    // The built-in worker: the host platform decides (it is the Mac's MLX worker unless the host is Linux).
    expect(idlePlace({ builtin: true, device: null }, "darwin")).toBe("the Mac's memory");
    expect(idleMem({ builtin: true, device: null }, "darwin")).toBe("memory");
    expect(idlePlace({ builtin: true, device: null }, "linux")).toBe("the graphics card");
    expect(idleMem({ builtin: true, device: "Apple M3" }, "linux")).toBe("GPU memory");
    // Any other worker: its device decides, whatever its kind; unknown = a graphics card.
    expect(idlePlace({ builtin: false, device: "Apple M3 Max" }, "linux")).toBe("the Mac's memory");
    expect(idleMem({ builtin: false, device: "mps" })).toBe("memory");
    expect(idlePlace({ builtin: false, device: "cuda" }, "darwin")).toBe("the graphics card");
    expect(idleMem({ builtin: false, device: "NVIDIA GeForce RTX 4070" })).toBe("GPU memory");
    expect(idleMem({ builtin: false, device: null })).toBe("GPU memory");
  });
  it("64p pointer: the settable kinds of the default worker", () => {
    expect(pointerSummary(idleFixture({ worker_name: "This Mac" }, { tts: { supported: false, reason: "not_on_this_worker" } }))).toBe("This Mac: Whisper 5 min, text model 5 min");
    expect(pointerSummary(idleFixture({}, { tts: K({ minutes: "never" }) }))).toBe("gpu-laptop: Whisper 5 min, text model 5 min, voice model Never");
  });
});

describe("errors", () => {
  const E = (status: number, body: object) => new ApiError(status, String((body as { error?: string }).error), null, body);
  it("PUT errors read in plain words", () => {
    expect(idleErrorText(E(422, { error: "invalid_idle", field: "whisper", detail: "use a whole number of minutes 1–1440, or \"never\"" }), "whisper")).toBe(
      'Not saved: use a whole number of minutes 1–1440, or "never".',
    );
    expect(idleErrorText(E(409, { error: "kind_unsupported", kind: "tts" }), "tts")).toBe("Not saved: this worker can't set the voice model timer — update this worker to set it.");
    expect(idleErrorText(E(409, { error: "never_unsupported" }), "whisper")).toMatch(/can't keep a model loaded/);
    expect(idleErrorText(E(409, { error: "idle_unsupported" }), "whisper")).toMatch(/unloads its models itself/);
    expect(idleErrorText(E(503, { error: "worker_offline" }), "whisper")).toMatch(/isn't reachable right now/);
    expect(idleErrorText(E(502, { error: "worker_refused", detail: "x", worker: { error: "idle_not_saved", detail: "disk full" } }), "text")).toBe("Not saved: the worker refused (disk full).");
  });
  it("never shows a bare code", () => {
    const reach = "Not saved: the worker isn't reachable right now. Try again when it is back.";
    expect(idleErrorText(E(502, { error: "worker_unreachable" }), "whisper")).toBe(reach);
    expect(idleErrorText(E(503, { error: "worker_offline" }), "whisper")).toBe(reach);
    expect(idleErrorText(E(502, { error: "worker_error", detail: "gpu-laptop could not report its idle timers; try again" }), "whisper")).toBe(
      "Not saved: the worker couldn't read its timers. Try again.",
    );
    // the worker's own reason is a code: translated, or dropped when unknown
    expect(idleErrorText(E(502, { error: "worker_refused", worker: { error: "idle_not_saved" } }), "text")).toBe("Not saved: the worker refused (the worker couldn't save its timers).");
    expect(idleErrorText(E(502, { error: "worker_refused", worker: { detail: "not_on_this_worker" } }), "tts")).toBe("Not saved: the worker refused (that model isn't on this worker).");
    expect(idleErrorText(E(502, { error: "worker_refused", detail: "worker_refused", worker: { error: "some_new_code" } }), "text")).toBe("Not saved: the worker refused.");
    expect(idleErrorText(E(422, { error: "invalid_idle", detail: "not_on_this_worker" }), "tts")).toBe("Not saved: that model isn't on this worker.");
    // unknown codes: a generic line by status; a sentence in detail is kept
    expect(idleErrorText(E(502, { error: "brand_new_failure" }), "whisper")).toBe(reach);
    expect(idleErrorText(E(500, { error: "brand_new_failure" }), "whisper")).toBe("Not saved: something went wrong. Try again.");
    expect(idleErrorText(E(500, { error: "brand_new_failure", detail: "The disk is full." }), "whisper")).toBe("Not saved: The disk is full.");
    expect(idleErrorText(new Error("worker_unreachable"), "whisper")).toBe("Not saved: the worker isn't reachable right now");
    expect(idleErrorText(new Error("some_code"), "whisper")).toBe("Not saved: something went wrong. Try again.");
    for (const code of ["worker_unreachable", "worker_offline", "worker_error", "worker_refused", "brand_new_failure"]) {
      expect(idleErrorText(E(502, { error: code }), "whisper")).not.toMatch(/\b[a-z]+_[a-z_]+\b/);
    }
  });
  it("GET errors: offline, plain server, older app (null = keep the old row)", () => {
    expect(idleReadText(E(503, { error: "worker_offline" }))).toMatch(/offline/);
    expect(idleReadText(E(502, { error: "worker_unreachable" }))).toMatch(/offline/);
    expect(idleReadText(E(409, { error: "idle_unsupported" }))).toMatch(/itself/);
    expect(idleReadText(E(404, { detail: "Not Found" }))).toBeNull();
    expect(idleReadText(E(404, { error: "worker not found" }))).toBe("this worker is gone");
  });
});

describe("contract follow-ups (S2 changes)", () => {
  const E = (status: number, body: object) => new ApiError(status, "x", null, body);
  it("idle: null — mode worker with no usable kinds reads as unreadable", () => {
    expect(idleUnusable(idleFixture({}, { whisper: { supported: false, reason: "worker_update_needed" } }))).toBe(true);
    expect(idleUnusable({ ...idleFixture(), kinds: {} as WorkerIdle["kinds"] })).toBe(true);
    expect(idleUnusable(idleFixture())).toBe(false);
    expect(idleUnusable(idleFixture({ mode: "legacy" }))).toBe(false);
    expect(pointerSummary({ ...idleFixture(), kinds: {} as WorkerIdle["kinds"] })).toBe("");
    expect(idleReadText(E(502, { error: "worker_error" }))).toBe(IDLE_UNREADABLE);
  });
  it("a 422's field picks the row its detail is shown on", () => {
    expect(errorKind(E(422, { error: "invalid_idle", field: "text", detail: "…" }), "whisper")).toBe("text");
    expect(errorKind(E(422, { error: "invalid_idle", field: "bogus", detail: "unknown setting 'bogus'" }), "tts")).toBe("tts");
    expect(errorKind(E(422, { error: "invalid_idle", detail: "send at least one of whisper, text, tts" }), "tts")).toBe("tts");
    expect(errorKind(E(409, { error: "kind_unsupported", kind: "text" }), "whisper")).toBe("text");
  });
});
