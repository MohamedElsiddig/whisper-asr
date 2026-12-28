/**
 * 26 Oct 2026: the four calls behind Unload / Remove from disk, pinned to their paths.
 *
 * The screens assert *which* API function they call; this file pins the URL and method, so a backend rename
 * breaks here (one short test) instead of silently 404ing in the app. The DELETE route is the new one
 * (`/api/workers/{id}/models/{model_id}`); the other three already existed.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";

const stub = () => {
  const fetchMock = vi.fn(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
};

afterEach(() => vi.unstubAllGlobals());

const call = (f: ReturnType<typeof stub>, i = 0) => {
  const [url, init] = f.mock.calls[i] as unknown as [string, RequestInit | undefined];
  return { url, method: (init?.method ?? "GET").toUpperCase(), body: init?.body };
};

describe("model unload / remove endpoints", () => {
  it("Whisper unload: POST /api/workers/{id}/models/{model}/unload, no body", async () => {
    const f = stub();
    await api.unloadWorkerModel("wk_cuda", "cohere-transcribe-2");
    expect(call(f)).toEqual({ url: "/api/workers/wk_cuda/models/cohere-transcribe-2/unload", method: "POST", body: undefined });
  });

  it("Remove from disk: DELETE /api/workers/{id}/models/{model}", async () => {
    const f = stub();
    await api.removeWorkerModel("wk_cuda", "cohere-transcribe-2");
    expect(call(f)).toEqual({ url: "/api/workers/wk_cuda/models/cohere-transcribe-2", method: "DELETE", body: undefined });
  });

  it("clean-up unload: POST /api/textmodel/builtin/unload", async () => {
    const f = stub();
    await api.textModelBuiltinUnload();
    const { url, method } = call(f);
    expect([url, method]).toEqual(["/api/textmodel/builtin/unload", "POST"]);
  });

  it("clean-up remove: DELETE /api/textmodel/builtin/model?model=<key>", async () => {
    const f = stub();
    await api.textModelBuiltinDelete("3b");
    expect(call(f)).toEqual({ url: "/api/textmodel/builtin/model?model=3b", method: "DELETE", body: undefined });
    // A backend that deletes the saved choice takes no `model` at all.
    await api.textModelBuiltinDelete();
    expect(call(f, 1).url).toBe("/api/textmodel/builtin/model");
  });

  it("a 409 keeps the worker's own sentence for the row", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      new Response(JSON.stringify({ error: "In use — it unloads after 5 minutes idle." }), { status: 409, headers: { "Content-Type": "application/json" } }),
    ));
    await expect(api.removeWorkerModel("wk_cuda", "cohere-transcribe-2")).rejects.toMatchObject({
      status: 409,
      message: "In use — it unloads after 5 minutes idle.",
    });
  });
});
