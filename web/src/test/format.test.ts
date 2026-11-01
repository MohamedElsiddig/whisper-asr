import { describe, expect, it } from "vitest";
import { fmtAudio, fmtChip, fmtClock, fmtCtx, fmtLimit, fmtProgressBytes, fmtUptime, engineOf, shortDevice, transcriptWithTimestamps } from "../lib/format";
import { healthView } from "../lib/health";
import { parseHash } from "../lib/router";
import { chunkLabel } from "../components/JobCard";

describe("format", () => {
  it("formats audio lengths like the log", () => {
    expect(fmtAudio(20)).toBe("00:20.0");
    expect(fmtAudio(1574.7)).toBe("26:14.7");
    expect(fmtAudio(3 * 3600 + 12.34)).toBe("3:00:12.3");
    expect(fmtAudio(null)).toBe("—");
  });
  it("formats chips and clock", () => {
    expect(fmtChip(4)).toBe("00:04");
    expect(fmtChip(3725)).toBe("1:02:05");
    expect(fmtClock(4.9)).toBe("0:04");
  });
  it("formats uptime", () => {
    expect(fmtUptime(3840)).toBe("1 h 04 m");
    expect(fmtUptime(30)).toBe("<1 m");
    expect(fmtUptime(2 * 86400 + 3 * 3600)).toBe("2 d 03 h");
  });
  it("formats the upload limit and progress from Health.limits", () => {
    expect(fmtLimit(5120)).toBe("5 GB");
    expect(fmtLimit(200)).toBe("200 MB");
    expect(fmtProgressBytes(1.2 * 1024 ** 3, 3.4 * 1024 ** 3)).toBe("1.2 / 3.4 GB");
    expect(fmtProgressBytes(382e6, 401215488, true)).toBe("382 / 401 MB");
    expect(fmtProgressBytes(0.99e9, 2417083104, true)).toBe("1.0 / 2.4 GB");
    expect(fmtProgressBytes(4231973, 8463946, true)).toBe("4.23 / 8.46 MB");
  });
  it("formats context windows", () => {
    expect(fmtCtx(1_000_000)).toBe("1M ctx");
    expect(fmtCtx(200_000)).toBe("200K ctx");
    expect(fmtCtx(null)).toBe("");
  });
  it("derives machine strings from health", () => {
    expect(engineOf("metal · mlx")).toBe("mlx");
    expect(shortDevice("Apple M5 Max")).toBe("M5 Max");
    expect(shortDevice(undefined)).toBe("this machine");
  });
  it("copies with [MM:SS] timestamps", () => {
    expect(transcriptWithTimestamps([{ start: 4, text: " hi " }])).toBe("[00:04] hi");
  });
});

describe("health pill", () => {
  const base = { worker: { model_loaded: true } } as any;
  it("maps Health.status", () => {
    expect(healthView({ ...base, status: "healthy" }, null)).toMatchObject({ tone: "ok", label: "Healthy" });
    expect(healthView({ ...base, status: "degraded" }, null)).toMatchObject({ tone: "warn" });
    expect(healthView({ ...base, status: "worker_offline" }, null)).toMatchObject({ tone: "bad", label: "Worker offline", hint: "run: make up" });
    expect(healthView({ status: "healthy", worker: { model_loaded: false } } as any, null).detail).toContain("model unloaded · idle");
    expect(healthView(null, "boom").tone).toBe("bad");
  });
});

describe("router", () => {
  it("parses hash routes", () => {
    expect(parseHash("#/")).toEqual({ page: "transcribe", jobId: null, t: null });
    expect(parseHash("#/job/abc")).toEqual({ page: "job", jobId: "abc", t: null });
    expect(parseHash("#/job/abc?t=812.4").t).toBe(812.4);
    expect(parseHash("#/system?providers").page).toBe("system");
    expect(parseHash("#/api-docs").page).toBe("api");
  });
});

describe("chunks", () => {
  it("shows chunk N of M only for multi-chunk audio", () => {
    expect(chunkLabel({ progress: 0.3, chunks_done: 2, chunks_total: 12 })).toBe("chunk 3 of 12");
    expect(chunkLabel({ progress: 0.5, chunks_total: 1 })).toBeNull();
    expect(chunkLabel({ progress: 0.5, chunks_total: 4 })).toBe("chunk 3 of 4");
  });
});

import { jobLanguage, langLabel } from "../lib/format";
describe("language source (2a)", () => {
  it("labels detected, chosen and detecting", () => {
    expect(jobLanguage({ language: "ar", language_source: "detected", language_req: "auto", status: "done" })).toBe("Arabic (auto-detected)");
    // Bug batch: an Auto vote that fell back says so; a chosen language never does.
    expect(jobLanguage({ language: "ar", language_source: "detected", language_confidence: "unsure", language_req: "auto", status: "done" })).toBe("Arabic (auto-detected) · unsure");
    expect(jobLanguage({ language: "ar", language_source: "detected", language_confidence: null, language_req: "auto", status: "done" })).toBe("Arabic (auto-detected)");
    expect(jobLanguage({ language: "en", language_source: "chosen", language_confidence: "unsure", language_req: "en", status: "done" })).toBe("English (en)");
    expect(jobLanguage({ language: "en", language_source: "chosen", language_req: "en", status: "done" })).toBe("English (en)");
    expect(jobLanguage({ language: null, language_source: null, language_req: "auto", status: "running" })).toBe("detecting language…");
  });

  it("phone pass (2 Nov): other codes are named, and a finished job with no speech says so", () => {
    expect(jobLanguage({ language: "nn", language_source: "detected", language_req: "auto", status: "done", segment_count: 3 })).toBe("Norwegian Nynorsk (auto-detected)");
    expect(jobLanguage({ language: "nn", language_source: "chosen", language_req: "nn", status: "done" })).toBe("Norwegian Nynorsk (nn)");
    expect(jobLanguage({ language: "nn", language_source: "detected", language_req: "auto", status: "done", segment_count: 0 })).toBe("No speech");
    // a running job's zero is "not yet", not "no speech"
    expect(jobLanguage({ language: null, language_req: "auto", status: "running", segment_count: 0 })).toBe("detecting language…");
    // a failed job with 0 segments failed; it is not "no speech"
    expect(jobLanguage({ language: null, language_req: "auto", status: "failed", segment_count: 0 })).toBe("—");
    expect(jobLanguage({ language: "en", language_source: "detected", language_req: "auto", status: "failed", segment_count: 0 })).toBe("English (auto-detected)");
    expect(langLabel("xx-notreal-zz")).toBe("XX-NOTREAL-ZZ");
    expect(langLabel("ar")).toBe("Arabic");
  });
});
