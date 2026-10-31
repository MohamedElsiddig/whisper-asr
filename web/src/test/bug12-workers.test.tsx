/**
 * BUG-12: wherever workers are offered, a row the backend marks `available: false` (reason `not_this_platform`,
 * the builtin "This Mac" on a Linux host) is never offered — also before the host helper has named the platform.
 */
import { act, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { setStateForTests } from "../api/store";
import type { HostInfo, WorkerInfo } from "../api/types";
import { WorkerSelect } from "../components/Workers";
import { appliesHere, downloadWorker, modelWorker, shownWorkers } from "../lib/models";

const w = (o: Partial<WorkerInfo>): WorkerInfo => ({
  id: "w", name: "W", kind: "openai_compatible", url: "http://gpu-laptop:9000/v1", has_token: false, token_hint: null, model: null,
  is_default: false, enabled: true, builtin: false, status: "ready", device: null, model_line: null, latency_ms: null, last_seen_at: null,
  ...o,
});
const MAC = w({ id: "mac", name: "This Mac", kind: "native", builtin: true, status: "offline", url: "http://host.docker.internal:9001", available: false, reason: "not_this_platform" });
const GPU = w({ id: "gpu", name: "GPU worker", is_default: true, models_capable: true });

afterEach(() => act(() => setStateForTests({ workers: null, host: null })));

describe("BUG-12: the worker helpers follow the backend's `available`", () => {
  it("shownWorkers drops an unavailable row even while the platform is still unknown", () => {
    expect(shownWorkers([MAC, GPU], false).map((x) => x.id)).toEqual(["gpu"]);
    expect(shownWorkers([MAC, GPU], true).map((x) => x.id)).toEqual(["gpu"]);
    // an older backend without the field keeps the old behaviour
    const legacy = { ...MAC, available: undefined, reason: undefined };
    expect(shownWorkers([legacy, GPU], false).map((x) => x.id)).toEqual(["mac", "gpu"]);
    expect(shownWorkers([legacy, GPU], true).map((x) => x.id)).toEqual(["gpu"]);
  });

  it("appliesHere reads a missing field as available", () => {
    expect(appliesHere({})).toBe(true);
    expect(appliesHere({ available: true })).toBe(true);
    expect(appliesHere({ available: false })).toBe(false);
  });

  it("downloads and model management never target an unavailable builtin row", () => {
    const enabledMac = { ...MAC, enabled: true };
    expect(modelWorker([enabledMac, GPU])?.id).toBe("gpu");
    expect(downloadWorker([{ ...enabledMac, is_default: true }, { ...GPU, is_default: false }])?.id).toBe("gpu");
  });
});

describe("BUG-12: the Transcribe page's Worker select", () => {
  it("offers neither This Mac nor its '(offline)' label on a host that can't run it", () => {
    act(() => setStateForTests({ workers: [MAC, GPU], host: null as unknown as HostInfo }));
    render(<WorkerSelect value="" onChange={() => {}} />);
    const sel = screen.getByRole("combobox", { name: "Worker" });
    expect(within(sel).getAllByRole("option").map((o) => o.textContent)).toEqual(["Default · GPU worker", "GPU worker"]);
    expect(sel.textContent).not.toMatch(/This Mac/);
  });
});
