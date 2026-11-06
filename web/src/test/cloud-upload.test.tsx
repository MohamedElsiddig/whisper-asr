/**
 * P6-5 review W7: a job sent to a cloud worker never carries a model (no Parakeet, no local Whisper choice) — the
 * cloud row's own model runs it. [sample] workers only; the upload itself is mocked.
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
vi.mock("../lib/upload", () => ({ startUpload: vi.fn(), useUpload: () => null, cancelUpload: vi.fn(), dismissUpload: vi.fn() }));
import { setStateForTests } from "../api/store";
import type { Health, Settings, WorkerInfo } from "../api/types";
import { NewTranscription } from "../components/NewTranscription";
import { RecorderProvider } from "../lib/RecorderContext";
import { startUpload } from "../lib/upload";

const mac: WorkerInfo = { id: "wk_mac", name: "This Mac", kind: "native", url: "http://h:9001", has_token: true, token_hint: null, model: null, is_default: true, enabled: true,
  builtin: true, status: "ready", device: "Apple M5 Max", model_line: "", latency_ms: 5, last_seen_at: null, models_capable: true, available: true };
const groq: WorkerInfo = { ...mac, id: "wk_groq", name: "Groq", kind: "cloud", provider: "groq", url: "https://api.groq.com/openai/v1", is_default: false, builtin: false,
  model: "whisper-large-v3-turbo", models_capable: false, cloud: { privacy_note: "", usd_per_hour: 0.04, timestamps: "segment", last_test_at: 1, rate_limited_until: null } };
const health = { status: "healthy", error: null, limits: { max_upload_mb: 2048 }, worker: { online: true, backend: "mlx", model_present: true, model_id: "m", models_dir: "/m" } } as unknown as Health;

afterEach(() => {
  vi.mocked(startUpload).mockClear();
  act(() => setStateForTests({ workers: null, settings: null }));
});

function drop() {
  const f = new File([new Uint8Array(2048)], "[sample].m4a", { type: "audio/mp4" });
  fireEvent.drop(document.querySelector(".dz")!, { dataTransfer: { files: [f] } });
}

describe("review W7: no model goes to a cloud worker", () => {
  it("a picked cloud worker: worker id sent, model null, even after a local model was chosen", () => {
    act(() => setStateForTests({ workers: [mac, groq], health, settings: { final_model: "parakeet-v2", job_default_worker: null } as unknown as Settings }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    fireEvent.click(screen.getByRole("button", { name: /^Options/ }));
    fireEvent.change(screen.getByRole("combobox", { name: "Worker" }), { target: { value: "wk_groq" } });
    drop();
    expect(vi.mocked(startUpload).mock.calls[0][2]).toMatchObject({ workerId: "wk_groq", model: null });
  });
  it("the cloud default (nothing picked): no worker id (the server applies the default) and model null", () => {
    act(() => setStateForTests({ workers: [mac, groq], health, settings: { final_model: "parakeet-v2", job_default_worker: "wk_groq" } as unknown as Settings }));
    render(<RecorderProvider confirmFn={() => true}><NewTranscription /></RecorderProvider>);
    drop();
    expect(vi.mocked(startUpload).mock.calls[0][2]).toMatchObject({ workerId: null, model: null });
  });
});
