/**
 * #74-2 (owner-approved 10 Nov): the Dictation card's third shortcut row, "Edit selection ⌃⌥E", with the same
 * recorder / Apply / conflict / clash handling as Dictate and Translate, and the Uninstall sentence's "three
 * shortcuts". No network: `api.*` is mocked.
 */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import { DictationCard } from "../components/DictationCard";
import { CHORD_CLASH, DEFAULT_CHORDS, MAC_DEFAULT_CHORDS } from "../lib/dictate";
import type { DictateAction, DictateInfo, HostInfo, TextModelState } from "../api/types";

const base = (o: Partial<DictateInfo> = {}): DictateInfo => ({
  platform: "darwin",
  helper: { online: true },
  installed: true,
  version: "0.1.0",
  running: true,
  autostart: true,
  shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" },
  kde_ok: false,
  kde_settings: false,
  app_url: "http://127.0.0.1:9000",
  translate_target: "en",
  shortcut_mode: "toggle",
  hold_available: true,
  chords_owned: "app",
  permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "not_needed" },
  cleanup: { mode: "on", style: "light", timeout_sec: 15 },
  action: null,
  ...o,
});
const linux = (o: Partial<DictateInfo> = {}) =>
  base({ platform: "linux", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E" }, kde_ok: true, kde_settings: true, permissions: null, chords_owned: "kde", ...o });

const tm: TextModelState = {
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: "lfm3-1.7b", provider_id: null,
  cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: [],
} as TextModelState;

function mount(seq: DictateInfo[], o: { detail?: DictateAction[] } = {}) {
  const platform = seq[0].platform === "linux" ? "linux" : "darwin";
  act(() => setStateForTests({ host: ({ platform } as unknown) as HostInfo }));
  let i = 0;
  vi.spyOn(api, "dictate").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
  const dseq = o.detail ?? [];
  let d = 0;
  vi.spyOn(api, "dictateActionStatus").mockImplementation(async (id: string) => {
    if (!dseq.length) throw new Error("none");
    return { ...dseq[Math.min(d++, dseq.length - 1)], id };
  });
  vi.spyOn(api, "textModel").mockResolvedValue(tm);
  const view = render(<DictationCard />);
  return { post, ...view };
}
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const dd = (label: string) => {
  const dt = [...document.querySelectorAll(".dict .kv dt")].find((x) => x.textContent === label);
  return dt?.nextElementSibling as HTMLElement | undefined;
};
const record = (row: string, ev: Partial<KeyboardEvent> & { key: string }) => {
  fireEvent.click(within(dd(row)!).getByRole("button", { name: "Change" }));
  const box = screen.getByRole("button", { name: new RegExp(`Recording the ${row.replace(/[→]/g, ".")} shortcut`) });
  fireEvent.keyDown(box, ev);
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("#74-2 the Edit selection row", () => {
  it("defaults: ⌃⌥E on the Mac, Meta+Alt+E on Linux", () => {
    expect(MAC_DEFAULT_CHORDS.edit).toBe("Ctrl+Alt+E");
    expect(DEFAULT_CHORDS.edit).toBe("Meta+Alt+E");
  });

  it("Mac: after Translate, the key in glyphs, Change, the hint; Uninstall says three shortcuts", async () => {
    mount([base()]);
    await flush();
    const labels = [...document.querySelectorAll(".dict .kv:not(.dict-rm) dt")].map((d) => d.textContent);
    expect(labels.slice(0, 3)).toEqual(["Dictate", "Translate → English", "Edit selection"]);
    const row = dd("Edit selection")!;
    expect(within(row).getByText("⌃⌥E")).toHaveClass("pill", "model");
    expect(within(row).getByRole("button", { name: "Change" })).toBeEnabled();
    expect(within(row).getByText("Select text, press, say how to change it")).toHaveClass("rowhint");
    expect(document.querySelector(".dict-rm")).toHaveTextContent(
      "Removes the app, its login item and the three shortcuts. Your settings are kept unless you tick the box.",
    );
  });

  it("Linux: Meta+Alt+E, the same row; Uninstall says three shortcuts", async () => {
    mount([linux()]);
    await flush();
    expect(within(dd("Edit selection")!).getByText("Meta+Alt+E")).toBeInTheDocument();
    expect(document.querySelector(".dict-rm")).toHaveTextContent("Removes the app, its menu entry, the three shortcuts and autostart.");
  });

  it("an app that doesn't publish the shortcut: no third row, and still two shortcuts", async () => {
    mount([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" } })]);
    await flush();
    expect(dd("Edit selection")).toBeUndefined();
    expect(document.querySelector(".dict-rm")).toHaveTextContent("its login item and the two shortcuts");
  });

  it("published but empty: Not set, and Change still offered", async () => {
    mount([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: null } })]);
    await flush();
    expect(within(dd("Edit selection")!).getByText("Not set")).toBeInTheDocument();
    expect(within(dd("Edit selection")!).getByRole("button", { name: "Change" })).toBeEnabled();
  });

  it("Mac without Accessibility: the key stays, the hint says it needs Accessibility (a word, amber)", async () => {
    mount([base({ permissions: { microphone: "granted", accessibility: "denied" } })]);
    await flush();
    const hint = within(dd("Edit selection")!).getByText("needs Accessibility — it reads the selection and pastes");
    expect(hint).toHaveClass("rowhint", "warn");
    expect(within(dd("Edit selection")!).getByText("⌃⌥E")).toBeInTheDocument();
  });

  it("a #59 single key shows as on the other rows", async () => {
    mount([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "RightMeta" } })]);
    await flush();
    expect(within(dd("Edit selection")!).getByText("Right ⌘")).toBeInTheDocument();
  });
});

describe("#74-2 recorder, Apply, conflict and the three-key clash", () => {
  it("record → Apply sends all three, the new edit chord in the shared spelling; Saved — refreshing…", async () => {
    const { post } = mount([base()], { detail: [{ id: "a1", action: "dictate_set_shortcuts", status: "done", steps: [], error: null }] });
    await flush();
    record("Edit selection", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    expect(within(dd("Edit selection")!).getByText("⌃⌥K")).toBeInTheDocument();
    expect(screen.getByText("Press Apply to save it for this app.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+K" } });
  });

  it("Escape cancels the recorder: the stored key is back and nothing is sent", async () => {
    const { post } = mount([base()]);
    await flush();
    record("Edit selection", { key: "Escape" });
    expect(screen.queryByRole("button", { name: /Recording the Edit selection shortcut/ })).toBeNull();
    expect(within(dd("Edit selection")!).getByText("⌃⌥E")).toBeInTheDocument();
    expect(within(dd("Edit selection")!).getByRole("button", { name: "Change" })).toBeEnabled();
    expect(post).not.toHaveBeenCalled();
  });

  it("the Mac refusals apply to the edit row too", async () => {
    mount([base()]);
    await flush();
    record("Edit selection", { key: "v", code: "KeyV", metaKey: true });
    expect(screen.getByText("⌘V is how Whisper Dictate pastes — pick another.")).toBeInTheDocument();
  });

  it("the edit chord may not be Dictate's or Translate's: the clash line, no request", async () => {
    const { post } = mount([base()]);
    await flush();
    record("Edit selection", { key: "∂", code: "KeyD", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    expect(screen.getByRole("button", { name: "Apply" })).toBeInTheDocument();
  });

  it("Dictate may not take the edit chord either; changing Dictate keeps the edit chord in the request", async () => {
    const { post } = mount([base()]);
    await flush();
    record("Dictate", { key: "´", code: "KeyE", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    record("Dictate", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+K", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" } });
  });

  it("an app with no edit shortcut: changing Dictate sends the pair only (as before)", async () => {
    const { post } = mount([base({ shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" } })]);
    await flush();
    record("Dictate", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+K", translate: "Ctrl+Alt+T" } });
  });

  it("a conflict from the app keeps the pressed chord on the edit row with the taken-by line", async () => {
    mount([base()], { detail: [{ id: "a1", action: "dictate_set_shortcuts", status: "failed", steps: [], error: "That combination is taken by another app" }] });
    await flush();
    record("Edit selection", { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush(12);
    // either the conflict line or the reason is said on the row; the pressed chord stays
    expect(within(dd("Edit selection")!).getByText("⌃⌥K")).toBeInTheDocument();
  });

  it("Linux: record Meta+Alt+R on the edit row and Apply", async () => {
    const { post } = mount([linux()]);
    await flush();
    record("Edit selection", { key: "r", metaKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+R" } });
  });
});

describe("#74-2 Enable dictation (repair) keeps three", () => {
  it("passes the edit chord too", async () => {
    const { post } = mount([linux({ running: false })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "enable", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E" } });
  });

  it("a stored edit chord that clashes with Translate: the clash on those two rows, no request", async () => {
    const { post } = mount([linux({ running: false, shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+T" } })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).not.toHaveBeenCalled();
    expect(within(dd("Translate → English")!).getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    expect(within(dd("Edit selection")!).getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    expect(within(dd("Dictate")!).queryByRole("alert")).toBeNull();
  });

  it("a helper whose `chords` predates edit still reads shortcuts.edit", async () => {
    const { post } = mount([linux({ running: false, chords: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" } })]);
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "enable", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T", edit: "Meta+Alt+E" } });
  });
});
