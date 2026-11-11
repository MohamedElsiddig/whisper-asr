/**
 * P8.1 item 5 (#76-3, approved 10 Nov): the Dictation card's master Live preview row and the opened entry's Steps
 * line for `steps.preview`. No network: `api.*` is mocked; every value is invented.
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import { DictationCard } from "../components/DictationCard";
import { LivePreviewRow, PREVIEW_HOW, previewSub } from "../components/LivePreviewRow";
import { previewStepOf, stepsOf } from "../lib/dictations";
import type { DictateInfo, HostInfo, Settings, WorkerInfo } from "../api/types";
import { dict } from "./dictationFixtures";

const SETTINGS = { audio_retention_days: 7, dictation_history: true, dictation_live_preview: true } as Settings;
const LOCAL = { id: "w1", name: "This Mac", kind: "native", is_default: true, enabled: true } as WorkerInfo;
const CLOUD = { id: "w2", name: "Groq", kind: "cloud", is_default: true, enabled: true } as WorkerInfo;

const mac = (o: Partial<DictateInfo> = {}): DictateInfo => ({
  platform: "darwin",
  helper: { online: true },
  installed: true,
  version: "0.1.0",
  running: true,
  autostart: true,
  shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" },
  kde_ok: false,
  kde_settings: false,
  app_url: "http://127.0.0.1:9000",
  translate_target: "en",
  shortcut_mode: "toggle",
  hold_available: true,
  chords_owned: "app",
  permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "not_needed" },
  cleanup: { mode: "off", style: "light", timeout_sec: 15 },
  action: null,
  ...o,
});

const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};

function mountCard(info: DictateInfo, settings: Settings = SETTINGS, workers: WorkerInfo[] = [LOCAL]) {
  act(() => setStateForTests({ host: ({ platform: "darwin" } as unknown) as HostInfo, settings, workers }));
  vi.spyOn(api, "dictate").mockResolvedValue(info);
  vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
  vi.spyOn(api, "textModel").mockRejectedValue(new Error("none"));
  return render(<DictationCard />);
}

function mountRow(preview: NonNullable<DictateInfo["preview"]>, o: { settings?: Settings; workers?: WorkerInfo[]; mac?: boolean } = {}) {
  act(() => setStateForTests({ settings: o.settings ?? SETTINGS, workers: o.workers ?? [LOCAL] }));
  return render(<dl className="kv"><LivePreviewRow preview={preview} mac={o.mac ?? true} /></dl>);
}
const sub = () => document.getElementById("dict-pv-s")!;

afterEach(() => {
  vi.restoreAllMocks();
});

describe("#76-3 Live preview row on the Dictation card", () => {
  it("sits right after Clean up when the app publishes preview", async () => {
    mountCard(mac({ preview: { master: true, enabled: true } }));
    await flush();
    const dts = [...document.querySelectorAll(".dict .kv:not(.dict-rm) dt")].map((d) => d.textContent);
    expect(dts.slice(dts.indexOf("Clean up"), dts.indexOf("Clean up") + 2)).toEqual(["Clean up", "Live preview"]);
  });

  it("is hidden for an older backend without preview", async () => {
    mountCard(mac());
    await flush();
    expect(screen.queryByText("Live preview")).toBeNull();
  });

  it("on (default): the #71-7 switch, named by the row, described by the sub line", () => {
    mountRow({ master: true, enabled: true }, { settings: { ...SETTINGS, dictation_live_preview: undefined } });
    const sw = screen.getByRole("switch", { name: "Live preview" });
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(sw).toHaveClass("lswitch", "on");
    expect(sw).toHaveAccessibleDescription("words appear in the pill while you speak · Mac: on");
    expect(screen.queryByText("Not available")).toBeNull();
  });

  it("toggling saves dictation_live_preview and shows the off line", async () => {
    const save = vi.spyOn(api, "saveSettings").mockResolvedValue({ ...SETTINGS, dictation_live_preview: false });
    mountRow({ master: true, enabled: true });
    await act(async () => {
      fireEvent.click(screen.getByRole("switch"));
    });
    expect(save).toHaveBeenCalledWith({ dictation_live_preview: false });
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(sub()).toHaveTextContent("no device shows words while speaking · takes are unchanged");
  });

  it("a failed save goes back and says why", async () => {
    vi.spyOn(api, "saveSettings").mockRejectedValue(new Error("422 dictation_live_preview must be a boolean"));
    mountRow({ master: true, enabled: true });
    await act(async () => {
      fireEvent.click(screen.getByRole("switch"));
    });
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't save: 422 dictation_live_preview must be a boolean");
  });

  it("the Mac's own switch off", () => {
    mountRow({ master: true, enabled: false });
    expect(sub()).toHaveTextContent("words appear in the pill while you speak · Mac: off in Whisper Dictate → Settings → Recording");
  });

  it("an app too old to preview (enabled null)", () => {
    mountRow({ master: true, enabled: null });
    expect(sub()).toHaveTextContent("· Mac: this app version has no preview — update Whisper Dictate");
  });

  it("a cloud default worker: amber Not available and why", () => {
    mountRow({ master: true, enabled: true }, { workers: [{ ...LOCAL, is_default: false }, CLOUD] });
    expect(screen.getByText("Not available")).toHaveClass("pill", "warn");
    expect(sub()).toHaveTextContent("the default worker is a cloud service — audio is only sent once, at release");
  });

  it("master off from the server (no settings value yet) reads off", () => {
    mountRow({ master: false, enabled: true }, { settings: { ...SETTINGS, dictation_live_preview: undefined } });
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("How this works: the full text as its label, opened inline on click", () => {
    mountRow({ master: true, enabled: true });
    const how = screen.getByRole("button", { name: `How this works: ${PREVIEW_HOW}` });
    expect(how).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(how);
    expect(how).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById("dict-pv-how")).toHaveTextContent(PREVIEW_HOW);
  });

  it("Linux words", () => {
    expect(previewSub(true, false, true, false)).toBe("words appear in the pill while you speak · Linux: on");
    expect(previewSub(false, true, null, false)).toBe("no device shows words while speaking · takes are unchanged");
  });
});

describe("#76 Steps line for steps.preview", () => {
  const take = (preview: object | undefined) =>
    dict({ id: "pv1", steps: { transcribe: { status: "ok", at: "2026-11-10T10:00:00Z", sec: 1, model: "turbo" }, ...(preview ? { preview } : {}) } as never });

  it("shown: first words, runs, model — first in the opened Steps, never on the row's strip", () => {
    const d = take({ status: "shown", model: "large-v3-turbo", first_text_sec: 1.3, runs: 14, busy_skips: 0 });
    const long = stepsOf(d, true);
    expect(long[0]).toMatchObject({ key: "preview", tone: "ok", word: "Preview", detail: "first words 1.3 s · 14 runs · Turbo" });
    expect(stepsOf(d).some((s) => s.key === "preview")).toBe(false);
  });

  it("unavailable names the reason; paused says it gave way; failed never blames the take", () => {
    expect(previewStepOf({ status: "unavailable", reason: "cloud" } as never)).toMatchObject({ tone: "off", word: "Preview unavailable", detail: "the default worker is a cloud service" });
    expect(previewStepOf({ status: "unavailable", reason: "no_text" } as never)?.detail).toBe("no words heard");
    expect(previewStepOf({ status: "unavailable", reason: "new_thing" } as never)?.detail).toBe("new thing");
    expect(previewStepOf({ status: "paused", busy_skips: 3 } as never)).toMatchObject({ word: "Preview paused", detail: "the worker was busy with other work · gave way 3×" });
    expect(previewStepOf({ status: "failed", reason: null } as never)?.detail).toBe("an error · the take was not affected");
  });

  it("no record: nothing added", () => {
    expect(stepsOf(take(undefined), true).some((s) => s.key === "preview")).toBe(false);
    expect(previewStepOf(null)).toBeNull();
  });
});
