import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import { DICTATE_PENDING_TIMEOUT_MS, DictationCard } from "../components/DictationCard";
import { chordFromKey, languageName } from "../lib/dictate";
import type { DictateAction, DictateInfo, DictateStep, HostInfo } from "../api/types";

const info = (o: Partial<DictateInfo> = {}): DictateInfo => ({
  platform: "linux",
  helper: { online: true },
  installed: true,
  version: "1.2",
  running: true,
  autostart: true,
  shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" },
  kde_ok: true,
  kde_settings: true,
  app_url: "http://127.0.0.1:8010",
  translate_target: "en",
  action: null,
  ...o,
});

const NOT_SET = info({
  installed: false, version: null, running: false, autostart: false,
  shortcuts: { dictate: null, translate: null }, app_url: null,
});

const step = (key: string, label: string, status: DictateStep["status"]): DictateStep => ({ key, label, status });
const actv = (o: Partial<DictateAction> = {}): DictateAction => ({
  id: "a1", action: "dictate_enable", status: "running", steps: [], error: null, ...o,
});

const ENABLE_STEPS = [
  step("app", "Whisper Dictate app", "done"),
  step("menu_entry", "Application menu entry", "done"),
  step("shortcuts", "Shortcuts", "running"),
  step("autostart", "Autostart", "pending"),
  step("start", "Start", "pending"),
];

/** Mounts the card on Linux with a queued /api/dictate sequence (seq[0] is the mount read). */
function mount(o: { seq?: DictateInfo[]; platform?: string } = {}) {
  act(() => setStateForTests({ host: ({ platform: o.platform ?? "linux" } as unknown) as HostInfo }));
  const seq = o.seq ?? [info()];
  let i = 0;
  const get = vi.spyOn(api, "dictate").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
  const view = render(<DictationCard />);
  return { get, post, ...view };
}

const flush = async (n = 4) => {
  for (let i = 0; i < n; i++) await act(async () => { await Promise.resolve(); });
};

beforeEach(() => {
  act(() => setStateForTests({ host: ({ platform: "linux" } as unknown) as HostInfo }));
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe("language names (42i)", () => {
  it("maps the API's code to the English name, English first in the list", () => {
    expect(languageName("en")).toBe("English");
    expect(languageName("ar")).toBe("Arabic");
    expect(languageName("fa")).toBe("Persian");
    expect(languageName("th")).toBe("Thai");
    expect(languageName("xx")).toBe("xx"); // never a guess
  });
  it("builds a chord with modifiers in the app's order and rejects a modifier on its own", () => {
    expect(chordFromKey({ key: "k", metaKey: true, ctrlKey: false, altKey: true, shiftKey: false })).toBe("Meta+Alt+K");
    expect(chordFromKey({ key: "T", metaKey: false, ctrlKey: true, altKey: false, shiftKey: true })).toBe("Ctrl+Shift+T");
    expect(chordFromKey({ key: "F12", metaKey: false, ctrlKey: true, altKey: false, shiftKey: false })).toBe("Ctrl+F12");
    expect(chordFromKey({ key: "Shift", metaKey: false, ctrlKey: false, altKey: false, shiftKey: true })).toBeNull();
    expect(chordFromKey({ key: "d", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false })).toBeNull();
  });
});

describe("Dictation card (42i)", () => {
  it("renders nothing on macOS", async () => {
    const { container } = mount({ platform: "darwin" });
    await flush();
    expect(container).toBeEmptyDOMElement();
    expect(api.dictate).not.toHaveBeenCalled();
  });

  it("not set up: the primary, the description, and What gets installed closed then open", async () => {
    mount({ seq: [NOT_SET] });
    await flush();
    expect(screen.getByRole("heading", { name: "Dictation" })).toBeInTheDocument();
    expect(screen.getByText("Not set up")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeEnabled();
    expect(
      screen.getByText("Dictate anywhere on this desktop — press a shortcut, speak, the text is typed where you are."),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing is downloaded — the app ships with Whisper ASR.")).toBeInTheDocument();
    // closed: none of the destinations are on screen yet
    expect(screen.queryByText("~/.local/bin")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "What gets installed" }));
    expect(screen.getByText("~/.local/bin")).toBeInTheDocument();
    expect(screen.getByText("whisper-dictate.desktop")).toBeInTheDocument();
    expect(screen.getByText("Meta+Alt+D · Meta+Alt+T")).toBeInTheDocument();
    expect(screen.getByText("with the session")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("~/.local/bin")).toBeNull();
  });

  it("Enable: posts enable, polls, the steps advance, then Ready appears and polling stops", async () => {
    vi.useFakeTimers();
    const { get, post } = mount({
      seq: [
        NOT_SET,
        info({ installed: false, running: false, action: actv({ steps: ENABLE_STEPS }) }),
        info({
          installed: false, running: false,
          action: actv({ steps: ENABLE_STEPS.map((s) => (s.key === "shortcuts" ? { ...s, status: "done" } : s.key === "start" ? { ...s, status: "running" } : s)) }),
        }),
        info({ action: actv({ status: "done", steps: ENABLE_STEPS.map((s) => ({ ...s, status: "done" })) }) }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();

    expect(post).toHaveBeenCalledWith({ action: "enable" });
    expect(screen.getByText("Installing…")).toBeInTheDocument();
    expect(screen.getByText("Whisper Dictate app")).toBeInTheDocument();
    expect(screen.getAllByText("installed")).toHaveLength(2); // app + menu entry
    expect(screen.getByText("registering…")).toBeInTheDocument();
    expect(screen.getByText("Keep this tab open until it finishes.")).toBeInTheDocument();
    // no cancel while installing
    expect(screen.queryByRole("button", { name: /Cancel/ })).toBeNull();

    const before = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(get.mock.calls.length).toBe(before + 1);
    expect(screen.getByText("starting…")).toBeInTheDocument();

    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Open app" })).toBeInTheDocument();

    // terminal: no more polls
    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  it("a failed step: Error chip, the host's own sentence, Retry and the failed step", async () => {
    const message = "Couldn't write ~/.local/share/applications — the folder is read-only. Nothing else was changed.";
    mount({
      seq: [
        NOT_SET,
        info({
          installed: false, running: false,
          action: actv({
            status: "failed", error: message,
            steps: [
              step("app", "Whisper Dictate app", "done"),
              step("menu_entry", "Application menu entry", "failed"),
              step("shortcuts", "Shortcuts", "pending"),
              step("start", "Start", "pending"),
            ],
          }),
        }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();

    expect(await screen.findByText("Error")).toBeInTheDocument();
    // the host's sentence keeps the path in <code>, so match on the element's whole text
    expect(screen.getByText((_, el) => el?.tagName === "DIV" && el.className === "sub" && el.textContent === message)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByText("Shortcuts still work if you set them by hand.")).toBeInTheDocument();
    expect(screen.getByText("failed")).toBeInTheDocument();
  });

  it("recorder: builds Meta+Alt+K, ignores a modifier alone, Apply sends both chords, Escape sends nothing", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);

    // Escape cancels a fresh recording without a request
    const first = screen.getByRole("button", { name: /Recording the Dictate shortcut/ });
    expect(first).toHaveFocus();
    fireEvent.keyDown(first, { key: "Escape" });
    expect(screen.queryByText("Press the keys…")).toBeNull();
    expect(post).not.toHaveBeenCalled();

    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    const box = screen.getByRole("button", { name: /Recording the Dictate shortcut/ });
    expect(box).toHaveFocus();
    fireEvent.keyDown(box, { key: "Shift", shiftKey: true });
    expect(screen.getByText("Press the keys…")).toBeInTheDocument(); // still recording

    fireEvent.keyDown(box, { key: "k", metaKey: true, altKey: true });
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.getByText("Press Apply to save it for this app.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith({
        action: "set_shortcuts",
        shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+T" },
      }),
    );
  });

  it("a conflict: only a failed action that says so shows the KWin line", async () => {
    vi.useFakeTimers();
    mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) }),
        info({
          action: actv({
            action: "dictate_shortcuts", status: "failed",
            steps: [step("shortcuts", "Shortcuts", "failed")],
            error: "Meta+Alt+K is taken by KWin",
          }),
        }),
      ],
    });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();

    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("That combination is taken by KWin — try another.")).toBeInTheDocument();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument(); // the attempted chord stays on the row
    expect(screen.queryByText("Error")).toBeNull(); // the app is fine: no whole-card error
  });

  it("autostart: the checkbox posts set_autostart", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    const box = screen.getByRole("checkbox", { name: "Autostart" });
    expect(box).toBeChecked();
    fireEvent.click(box);
    await waitFor(() => expect(post).toHaveBeenCalledWith({ action: "set_autostart", autostart: false }));
    expect(screen.getByRole("checkbox", { name: "Autostart" })).not.toBeChecked();
  });

  it("Turn off posts turn_off", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith({ action: "turn_off" }));
  });

  it("uninstall: the keep-settings box is off, and remove_settings is sent only when ticked", async () => {
    const first = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    const dlg = screen.getByRole("alertdialog");
    expect(dlg).toHaveTextContent("Remove Whisper Dictate?");
    expect(dlg).toHaveTextContent(
      "This removes the app, its menu entry, the two shortcuts and autostart. Your settings are kept unless you tick the box.",
    );
    const keep = screen.getByRole("checkbox", { name: "Also delete my settings" });
    expect(keep).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(first.post).toHaveBeenCalledWith({ action: "uninstall" }));
    first.unmount();
    vi.restoreAllMocks();

    const second = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Also delete my settings" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(second.post).toHaveBeenCalledWith({ action: "uninstall", remove_settings: true }));
  });

  it("uninstall completes into Not set up with a short Removed line", async () => {
    vi.useFakeTimers();
    mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_uninstall", steps: [step("stop", "Stop", "running")] }) }),
        info({
          installed: false, version: null, running: false, shortcuts: { dictate: null, translate: null },
          action: actv({ action: "dictate_uninstall", status: "done", steps: [step("app", "Whisper Dictate app", "done")] }),
        }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await flush();
    expect(screen.getByText("Removing…")).toBeInTheDocument();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("Not set up")).toBeInTheDocument();
    expect(screen.getByText("Removed")).toBeInTheDocument();
    // focus follows the removed row to the new primary, once it renders
    const enable = screen.getByRole("button", { name: "Enable dictation" });
    expect(enable).toBeInTheDocument();
    expect(enable).toHaveFocus();
  });

  it("Escape closes the Remove dialog and changes nothing", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    const dlg = screen.getByRole("alertdialog");
    fireEvent.keyDown(dlg, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Remove dictation…" })).toHaveFocus();
  });

  it("an action that never reports back gives up after 60 s, with an honest line", async () => {
    vi.useFakeTimers();
    // the GET never carries an action, so the pending id is never seen
    const { get, post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "turn_off" });
    expect(get.mock.calls.length).toBeGreaterThan(0);

    await act(async () => { vi.advanceTimersByTime(DICTATE_PENDING_TIMEOUT_MS); });
    await flush();
    expect(
      screen.getByText("The action didn't report back after 60 seconds. Reload to see what happened."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeEnabled();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(5000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled); // polling stopped
  });

  it("names the translate target from its code, and English for en", async () => {
    const first = mount({ seq: [info({ translate_target: "ar" })] });
    await flush();
    expect(screen.getByText("Translate → Arabic")).toBeInTheDocument();
    first.unmount();
    vi.restoreAllMocks();

    mount({ seq: [info({ translate_target: "en" })] });
    await flush();
    expect(screen.getByText("Translate → English")).toBeInTheDocument();
  });

  it("Copy command writes the command to the clipboard", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Copy command" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("whisper-dictate --toggle"));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("Open Keyboard Settings is disabled with the reason when the host has no shortcut editor", async () => {
    const { post } = mount({ seq: [info({ kde_settings: false })] });
    await flush();
    const link = screen.getByRole("button", { name: "Open Keyboard Settings" });
    expect(link).toHaveAttribute("aria-disabled", "true");
    expect(link).toHaveAttribute("aria-describedby", "dict-kde-why");
    expect(link).toHaveAttribute("title", "Shortcut settings not found on this machine.");
    expect(screen.getByText("Shortcut settings not found on this machine.")).toBeInTheDocument();
    fireEvent.click(link);
    expect(post).not.toHaveBeenCalled();
  });

  it("Open Keyboard Settings sends open_settings when the editor exists", async () => {
    const { post } = mount({ seq: [info({ kde_settings: true })] });
    await flush();
    const link = screen.getByRole("button", { name: "Open Keyboard Settings" });
    expect(link).not.toHaveAttribute("aria-disabled");
    fireEvent.click(link);
    await waitFor(() => expect(post).toHaveBeenCalledWith({ action: "open_settings" }));
  });

  it("helper offline: the note and a disabled primary", async () => {
    mount({ seq: [info({ installed: false, running: false, shortcuts: { dictate: null, translate: null }, helper: { online: false } })] });
    await flush();
    expect(screen.getByText("Host helper offline")).toBeInTheDocument();
    expect(screen.getByText(/Run/)).toHaveTextContent("Run make up to enable installing dictation from here.");
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeDisabled();
  });
});
