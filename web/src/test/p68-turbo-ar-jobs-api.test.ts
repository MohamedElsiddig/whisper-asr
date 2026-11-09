/**
 * #68 S2: the requests behind Turbo · Arabic dialects jobs — the upload form carries `model=turbo-ar` with the language
 * as picked (Auto stays `auto`; the backend reads it as Arabic), and a refusal from POST /api/jobs or
 * /api/jobs/from-url reads as the plain sentence (a 422 from the link route is not "that isn't a link").
 * Fake XHR / fetch only; every value is [sample].
 */
import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { dismissUpload, startUpload, useUpload } from "../lib/upload";
import { turboArErrorText } from "../lib/turboAr";

class FakeXhr {
  static last: FakeXhr | null = null;
  static reply: { status: number; body: unknown } = { status: 201, body: { id: "[sample]-job" } };
  status = 0;
  responseText = "";
  upload = { onprogress: null as unknown };
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onabort: (() => void) | null = null;
  sent: FormData | null = null;
  method = "";
  url = "";
  open(m: string, u: string) {
    this.method = m;
    this.url = u;
    FakeXhr.last = this;
  }
  setRequestHeader() {}
  abort() {}
  send(fd: FormData) {
    this.sent = fd;
    this.status = FakeXhr.reply.status;
    this.responseText = JSON.stringify(FakeXhr.reply.body);
    queueMicrotask(() => this.onload?.());
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  FakeXhr.last = null;
  FakeXhr.reply = { status: 201, body: { id: "[sample]-job" } };
});

const blob = () => new Blob([new Uint8Array(64)], { type: "audio/mp4" });

describe("#68 jobs · POST /api/jobs", () => {
  it("sends model turbo-ar with language auto as picked", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    await startUpload(blob(), "[sample].m4a", { language: "auto", prompt: "", source: "upload", model: "turbo-ar" });
    const fd = FakeXhr.last!.sent!;
    expect(FakeXhr.last!.method).toBe("POST");
    expect(FakeXhr.last!.url).toBe("/api/jobs");
    expect(fd.get("model")).toBe("turbo-ar");
    expect(fd.get("language")).toBe("auto");
  });

  it.each([
    [422, "language_unsupported", "Whisper Turbo · Arabic dialects only reads Arabic. Set the language to Arabic or Auto, or pick another model."],
    [422, "task_unsupported", "Whisper Turbo · Arabic dialects can't translate. Pick Large-v3 to translate."],
    [422, "cloud_not_allowed", "Whisper Turbo · Arabic dialects runs on your own GPU worker, not on a cloud worker. Pick a local worker."],
    [422, "model_unsupported", "This worker can't run Whisper Turbo · Arabic dialects — it runs on the GPU (CUDA) worker only. Pick that worker or another model."],
    [409, "model_not_installed", "Whisper Turbo · Arabic dialects isn't downloaded on this worker yet. Download it in System → Models, or pick another model."],
  ])("a %i %s reads as a sentence on the upload card", async (status, code, text) => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    FakeXhr.reply = { status, body: { error: `[sample] ${code}`, code } };
    expect(await startUpload(blob(), "[sample].m4a", { language: "en", prompt: "", source: "upload", model: "turbo-ar" })).toBeNull();
    // the error lands on the upload state the card reads
    expect(renderHook(() => useUpload()).result.current?.error).toBe(text);
    dismissUpload();
  });

  it("another model's refusal keeps the server's own words", async () => {
    vi.stubGlobal("XMLHttpRequest", FakeXhr);
    FakeXhr.reply = { status: 422, body: { error: "[sample] Parakeet runs locally", code: "cloud_not_allowed" } };
    await startUpload(blob(), "[sample].m4a", { language: "en", prompt: "", source: "upload", model: "parakeet-v2" });
    expect(renderHook(() => useUpload()).result.current?.error).toBe("[sample] Parakeet runs locally");
    dismissUpload();
  });
});

describe("#68 jobs · POST /api/jobs/from-url", () => {
  it("sends model turbo-ar; a 422 refusal is a model refusal, not a bad link", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ error: "[sample] only reads Arabic", code: "language_unsupported" }), { status: 422, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);
    const err = await api.fromUrl({ url: "https://example.com/[sample].mp3", language: "en", model: "turbo-ar" }).catch((e) => e);
    const body = JSON.parse(String((fetchMock.mock.calls[0] as unknown as [string, RequestInit])[1].body));
    expect(body).toMatchObject({ model: "turbo-ar", language: "en" });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.name).not.toBe("LinkError");
    expect(turboArErrorText(err, "turbo-ar")).toBe("Whisper Turbo · Arabic dialects only reads Arabic. Set the language to Arabic or Auto, or pick another model.");
  });
});
