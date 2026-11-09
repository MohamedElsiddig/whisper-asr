import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { emitChange } from "./changeFeed";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../api/client";
import { setStateForTests } from "../api/store";
import { DICTATE_ACTION_POLL_MS, DICTATE_LOG_LINES, DICTATE_PENDING_TIMEOUT_MS, DICTATE_POLL_MS, DICTATE_SAVED_GIVE_UP_MS, DICTATE_SAVED_MAX_READS, DICTATE_SAVED_RETRY_MS, DICTATE_STATE_MAX_READS, DICTATE_STATE_RETRY_MS, DictationCard } from "../components/DictationCard";
import { chordFromKey, CHORD_CLASH, chordKey, chordsClash, isLinuxSingleKey, isMacSingleKey, isShortcutConflict, isSoloKey, languageName, linuxChord, sameChord } from "../lib/dictate";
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
function mount(o: { seq?: DictateInfo[]; platform?: string; detail?: DictateAction[] | null } = {}) {
  act(() => setStateForTests({ host: ({ platform: o.platform ?? "linux" } as unknown) as HostInfo }));
  const seq = o.seq ?? [info()];
  let i = 0;
  const get = vi.spyOn(api, "dictate").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
  // The action's own file. `detail` is a queue too (the last one repeats); absent = the route answers nothing,
  // which is the older-backend case the card must survive on the state read alone.
  const dseq = o.detail ?? [];
  let d = 0;
  const detail = vi.spyOn(api, "dictateActionStatus").mockImplementation(async (id: string) => {
    if (!dseq.length) throw new ApiError(404, "action not found");
    const next = dseq[Math.min(d++, dseq.length - 1)];
    return { ...next, id };
  });
  const view = render(<DictationCard />);
  return { get, post, detail, ...view };
}

const flush = async (n = 4) => {
  for (let i = 0; i < n; i++) await act(async () => { await Promise.resolve(); });
};

/** A promise the test settles by hand — a POST that has not answered yet. */
function defer<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((res) => { resolve = res; });
  return { promise, resolve };
}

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

describe("single safe keys (27 Oct 2026)", () => {
  it("a solo F1–F24, Print, Pause or ScrollLock is a whole shortcut", () => {
    for (const key of ["F1", "F8", "F24"]) {
      expect(chordFromKey({ key, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false })).toBe(key);
      expect(isSoloKey(key)).toBe(true);
    }
    for (const key of ["Print", "Pause", "ScrollLock"]) {
      expect(chordFromKey({ key, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false })).toBe(key);
      expect(isSoloKey(key)).toBe(true);
    }
    // the browser spells the print-screen key PrintScreen; the app and the installer call it Print
    expect(chordFromKey({ key: "PrintScreen", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false })).toBe("Print");
    // F25 is outside F1–F24, so it is not a key at all
    expect(chordFromKey({ key: "F25", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false })).toBeNull();
  });

  it("a bare letter, digit, Space, Enter or modifier is still not a shortcut", () => {
    for (const key of ["a", "1", "Space", "Ctrl", "Enter"]) {
      expect(chordFromKey({ key, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false })).toBeNull();
      expect(isSoloKey(key)).toBe(false);
    }
  });

  it("a modifier on a safe key builds the same chord as before", () => {
    expect(chordFromKey({ key: "F8", metaKey: false, ctrlKey: true, altKey: false, shiftKey: false })).toBe("Ctrl+F8");
    expect(chordFromKey({ key: "Print", metaKey: true, ctrlKey: false, altKey: true, shiftKey: false })).toBe("Meta+Alt+Print");
  });
});

/**
 * Owner decision 2026-10-27 (option A): Dictate and Translate may not share a shortcut. The card folds a chord
 * exactly like the app (`host.chord_key`), so it refuses the pairs the backend refuses — case and modifier order
 * do not tell two grabs apart.
 */
describe("chord clash (owner decision A, 27 Oct 2026)", () => {
  it("folds case and modifier order like the app, and leaves a solo key canonical", () => {
    expect(chordKey("F8")).toBe("f8");
    expect(chordKey("f8")).toBe("f8");
    expect(chordKey("Ctrl+Meta+D")).toBe("ctrl+meta+d");
    expect(chordKey("Meta+Ctrl+D")).toBe("ctrl+meta+d");
    expect(chordKey("  Meta+Alt+Print ")).toBe("alt+meta+print");
  });

  it("sameChord: one shortcut in two spellings, never two blanks", () => {
    expect(sameChord("F8", "f8")).toBe(true);
    expect(sameChord("Ctrl+Meta+D", "Meta+Ctrl+D")).toBe(true);
    expect(sameChord("Print", "print")).toBe(true);
    expect(sameChord("Meta+Alt+D", "Meta+Alt+T")).toBe(false);
    expect(sameChord("Meta+Alt+D", "Meta+Alt+D+Shift")).toBe(false);
    expect(sameChord("", "")).toBe(false);
    expect(sameChord(null, "F8")).toBe(false);
    expect(sameChord("F8", undefined)).toBe(false);
  });

  it("chordsClash is the pair rule, and the sentence is the backend's, verbatim", () => {
    expect(chordsClash("Meta+Alt+D", "Meta+Alt+D")).toBe(true);
    expect(chordsClash("F8", "f8")).toBe(true);
    expect(chordsClash("Meta+Alt+D", "Meta+Alt+T")).toBe(false);
    expect(chordsClash(null, null)).toBe(false);
    expect(CHORD_CLASH).toBe("That combination is already used by Dictate/Translate — choose another.");
  });

  it("isShortcutConflict is KDE's refusal only — our own pair sentence is not a KWin clash", () => {
    expect(isShortcutConflict("Meta+Alt+K is taken by KWin")).toBe(true);
    expect(isShortcutConflict("KDE already bound that combination")).toBe(true);
    expect(isShortcutConflict("shortcut conflict")).toBe(true);
    expect(isShortcutConflict(CHORD_CLASH)).toBe(false);
    expect(isShortcutConflict("That combination is already used.")).toBe(false);
    expect(isShortcutConflict(null)).toBe(false);
  });
});

describe("Dictation card (42i)", () => {
  it("renders nothing until the platform is known (G2-S2: macOS has its own variant, dictation-card-mac.test.tsx)", async () => {
    const { container } = mount({ platform: "unknown" });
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

  it("What gets installed names the system packages line, and says it is only installed if missing", async () => {
    mount({ seq: [NOT_SET] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "What gets installed" }));

    const line = screen.getByText("System packages").closest("li");
    expect(line).not.toBeNull();
    expect(line).toHaveTextContent("System packages");
    expect(line).toHaveTextContent("only if missing");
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

  /**
   * Owner decision 2026-10-27 (A): the two rows may not hold one chord — KDE keeps one grab and silently drops
   * the other. Nothing is sent; the sentence sits on the row and the draft stays so it can be changed.
   */
  it("recording the other row's chord: Apply sends nothing and says so on the row, then a distinct chord goes through", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]); // Dictate
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), {
      key: "t", metaKey: true, altKey: true, // = the stored Translate chord
    });
    // the draft is the same shortcut as the other row
    expect(screen.getAllByText("Meta+Alt+T")).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();

    // no request at all, and the row keeps the chord the owner pressed (Apply/Cancel still there)
    expect(post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    expect(screen.getByRole("button", { name: "Apply" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.queryByText("Press Apply to save it for this app.")).toBeNull();

    // change it: a distinct chord is applied normally
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "F9" });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({
      action: "set_shortcuts",
      shortcuts: { dictate: "F9", translate: "Meta+Alt+T" },
    });
  });

  it("the same shortcut in another spelling is the same shortcut: F8 vs f8, and modifier order", async () => {
    const first = mount({ seq: [info({ shortcuts: { dictate: "Meta+Alt+D", translate: "f8" } })] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "F8" });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(first.post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    first.unmount();
    vi.restoreAllMocks();

    const second = mount({ seq: [info({ shortcuts: { dictate: "Meta+Alt+D", translate: "Ctrl+Meta+D" } })] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    // the recorder writes Meta before Ctrl; the stored chord has them the other way round
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), {
      key: "d", metaKey: true, ctrlKey: true,
    });
    expect(screen.getByText("Meta+Ctrl+D")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(second.post).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
  });

  it("the server's 422 with our sentence is shown verbatim on the row, never as the KWin conflict step", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[1]); // Translate
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), {
      key: "j", metaKey: true, altKey: true, // a fresh render: the backend may still refuse a pair this card has not seen
    });
    post.mockRejectedValueOnce(new ApiError(422, CHORD_CLASH));
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();

    expect(post).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH); // verbatim, not the generic failure copy
    expect(screen.queryByText("That combination is taken by KWin — try another.")).toBeNull();
    expect(screen.queryByText("Error")).toBeNull(); // not a whole-card failure either
    expect(screen.getByRole("button", { name: "Apply" })).toBeInTheDocument(); // still retryable
  });

  it("a failed action carrying our pair sentence is an inline row error, not the KWin conflict step", async () => {
    vi.useFakeTimers();
    mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) }),
        info({
          action: actv({
            action: "dictate_shortcuts", status: "failed",
            steps: [step("shortcuts", "Shortcuts", "failed")],
            error: CHORD_CLASH, // defence in depth: the installer refuses the pair too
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

    expect(screen.getByRole("alert")).toHaveTextContent(CHORD_CLASH);
    expect(screen.queryByText("That combination is taken by KWin — try another.")).toBeNull();
    expect(screen.queryByText("Error")).toBeNull();
  });

  it("Enable with a stored pair that shares one chord sends nothing and says so on both rows", async () => {
    // a hand-edited install can still report one chord on both rows (the backend refuses to create one now)
    const { post } = mount({
      seq: [info({ running: false, shortcuts: { dictate: "Meta+Alt+D", translate: "meta+alt+d" } })],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();

    expect(post).not.toHaveBeenCalled();
    const alerts = screen.getAllByRole("alert");
    expect(alerts).toHaveLength(2);
    for (const a of alerts) expect(a).toHaveTextContent(CHORD_CLASH);
  });

  it("autostart: the switch posts set_autostart (payload unchanged, #71-7)", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    const box = screen.getByRole("switch", { name: "Autostart" });
    expect(box).toBeChecked();
    fireEvent.click(box);
    await waitFor(() => expect(post).toHaveBeenCalledWith({ action: "set_autostart", autostart: false }));
    expect(screen.getByRole("switch", { name: "Autostart" })).not.toBeChecked();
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

  it("helper offline: the card says so in its own status line, and no action can be sent", async () => {
    const { post } = mount({ seq: [info({ helper: { online: false } })] });
    await flush();
    const note = screen.getByText("Host helper offline").parentElement!;
    expect(note).toHaveTextContent("The host helper is offline — run make up to start it.");
    expect(screen.getByRole("region", { name: "Dictation" })).toHaveAttribute("aria-describedby", "dict-offline");
    // the card stays readable: the state, the chords and the facts are all still shown
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Meta+Alt+D")).toBeInTheDocument();
    // every mutating control is out
    expect(screen.getByRole("button", { name: "Open app" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeDisabled();
    for (const b of screen.getAllByRole("button", { name: "Change" })) expect(b).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Autostart" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Remove dictation…" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Open Keyboard Settings" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Open app" }));
    expect(post).not.toHaveBeenCalled();
  });

  it("helper offline: the not-set-up primary is disabled and the reason is on the card", async () => {
    mount({
      seq: [info({
        installed: false, running: false, shortcuts: { dictate: null, translate: null }, helper: { online: false },
      })],
    });
    await flush();
    expect(screen.getByText("Host helper offline")).toBeInTheDocument();
    expect(screen.getByText("Host helper offline").parentElement).toHaveTextContent(
      "The host helper is offline — run make up to start it.",
    );
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeDisabled();
  });

  it("a refused Apply keeps the typed chord and the Apply/Cancel row, with the reason beside it", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });
    post.mockRejectedValueOnce(new ApiError(503, "offline"));
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();

    // nothing was silently dropped: the chord, both buttons and the reason are all on the row
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("The host helper is offline — run make up to start it.");

    // applying again is possible, and Cancel leaves the saved chord alone
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledTimes(2);
    expect(post).toHaveBeenLastCalledWith({
      action: "set_shortcuts",
      shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+T" },
    });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a rejected Apply keeps the row too (422 from bad input)", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[1]); // Translate
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), { key: "j", metaKey: true, altKey: true });
    post.mockRejectedValueOnce(new ApiError(422, "That shortcut is not valid."));
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(screen.getByText("Meta+Alt+J")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("That shortcut is not valid.");

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Meta+Alt+T")).toBeInTheDocument(); // the stored chord, not the attempted one
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("applying the other row while a saved chord is refreshing sends the new chord, never the stale one", async () => {
    vi.useFakeTimers();
    const { get, post } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]); // Dictate
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });

    // the action finishes, but dictate.json is throttled: every read after it still carries the old pair
    let n = 0;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      if (n === 2) return info({ action: actv({ action: "dictate_shortcuts", status: "done", steps: [step("shortcuts", "Shortcuts", "done")] }) });
      return info();
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();

    // the row shows what was saved, not the stale pair the last read carries
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.getByText("Saved — refreshing…")).toBeInTheDocument();

    // ... and now Translate, before that read catches up: the Apply must carry Meta+Alt+K, not Meta+Alt+D
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), { key: "j", metaKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenLastCalledWith({
      action: "set_shortcuts",
      shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+J" },
    });
  });

  it("waits past the helper's 5 s publish throttle before it tells the owner to reload", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });

    // the action is done but the helper has not republished dictate.json yet: every read still carries the old pair
    let n = 0;
    let published = false;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      if (n === 2) return info({ action: actv({ action: "dictate_shortcuts", status: "done" }) });
      return published
        ? info({ shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+T" } })
        : info();
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();

    // 4.5 s of stale reads — past the old 3.6 s budget — is a normal throttle, not a reason to give up
    for (let i = 0; i < 9; i++) {
      await act(async () => { vi.advanceTimersByTime(500); });
      await flush();
    }
    expect(screen.queryByText("Saved — the app hasn't confirmed it yet. Reload the page to check.")).toBeNull();
    expect(screen.getByText("Saved — refreshing…")).toBeInTheDocument();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();

    // the helper republishes: the next read catches it
    published = true;
    await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_RETRY_MS); });
    await flush();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);
  });

  it("a read that fails while a saved chord is refreshing does not freeze the row", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });

    // the first retry read throws (helper hiccup); `info` never changes, so only a tick can re-arm the chain
    let n = 0;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      if (n === 2) return info({ action: actv({ action: "dictate_shortcuts", status: "done" }) });
      if (n === 4) throw new Error("network");
      if (n === 6) return info({ shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+T" } });
      return info();
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();

    const before = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_RETRY_MS); }); // this one rejects
    await flush();
    expect(get.mock.calls.length).toBe(before + 1);
    expect(screen.getByText("Saved — refreshing…")).toBeInTheDocument();

    // it asks again instead of staying stuck on "refreshing…" with no Change
    await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_RETRY_MS); });
    await flush();
    expect(get.mock.calls.length).toBe(before + 2);

    await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_RETRY_MS); });
    await flush();
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);
  });

  it("a pre-fix install asks for Enable dictation and cannot post a default over the bound chord", async () => {
    vi.useFakeTimers();
    const pre = info({ shortcuts: { dictate: null, translate: "Meta+Alt+T" } });
    const { post } = mount({
      seq: [
        pre,
        info({
          shortcuts: { dictate: null, translate: "Meta+Alt+T" },
          action: actv({ action: "dictate_enable", steps: [step("menu_entry", "Application menu entry", "running")] }),
        }),
        info({
          shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" },
          action: actv({ action: "dictate_enable", status: "done", steps: [step("menu_entry", "Application menu entry", "done")] }),
        }),
      ],
    });
    await flush();

    // the chord is still bound to the visible menu entry; the API just cannot see it yet
    expect(screen.getByText("Press Enable dictation to finish the upgrade")).toBeInTheDocument();
    const change = screen.getAllByRole("button", { name: "Change" });
    expect(change).toHaveLength(1); // only Translate: Dictate is the upgrade row
    expect(change[0]).toBeDisabled();
    expect(change[0]).toHaveAttribute("aria-describedby", "dict-upgrade");

    // Enable is the migration action, and it sends no chords: the installer reads the existing ones
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "enable" });

    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.queryByText("Press Enable dictation to finish the upgrade")).toBeNull();
    expect(screen.getByText("Meta+Alt+D")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);
  });

  it("a turned-off install is not an upgrade: both rows stay editable and the other chord is the default", async () => {
    const { post } = mount({
      seq: [info({ running: false, autostart: false, shortcuts: { dictate: null, translate: null } })],
    });
    await flush();
    expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();
    expect(screen.queryByText("Press Enable dictation to finish the upgrade")).toBeNull();
    const change = screen.getAllByRole("button", { name: "Change" });
    expect(change).toHaveLength(2);
    for (const b of change) expect(b).toBeEnabled();
    expect(screen.getAllByText("Not set")).toHaveLength(2);

    fireEvent.click(change[1]); // Translate
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), { key: "j", metaKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    // nothing is installed to lose: the untouched row takes the default, as before
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+J" } });
  });

  it("a successful Apply reloads once the action ends and shows the saved chord, never the old one", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });

    // reads after Apply: running, done with the old pair (dictate.json not republished yet), then the pair saved
    let n = 0;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      if (n === 2) return info({ action: actv({ action: "dictate_shortcuts", status: "done", steps: [step("shortcuts", "Shortcuts", "done")] }) });
      if (n === 3) return info(); // stale: the old pair is still in dictate.json
      return info({ shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+T" } });
    });

    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); }); // the poll that sees the action finish
    await flush();

    // the action ended: the typed chord stays on the row while the stale read catches up
    expect(get.mock.calls.length).toBeGreaterThanOrEqual(3); // the forced read is not the poll
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.queryByText("Meta+Alt+D")).toBeNull();
    expect(screen.getByText("Saved — refreshing…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();

    // the next read carries it: the row settles on the stored chord and Change is back
    await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_RETRY_MS); });
    await flush();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);

    // and it stops asking
    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  it("a saved chord the card never sees settle says so instead of claiming it silently", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });
    let n = 0;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      if (n === 2) return info({ action: actv({ action: "dictate_shortcuts", status: "done" }) });
      return info(); // the card never sees the new pair
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    for (let i = 0; i < DICTATE_SAVED_MAX_READS; i++) {
      await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_RETRY_MS); });
      await flush();
    }
    // the wait ends honestly: no promise the card cannot keep, the chord stays, Change is back
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.getByText("Saved — the app hasn't confirmed it yet. Reload the page to check.")).toBeInTheDocument();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    // not a dead end: the row can still be changed again
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled); // gives up instead of polling for ever
  });

  it("a save the API never confirms stops saying refreshing after ten seconds, even when the reads hang", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });
    let n = 0;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      if (n === 2) return info({ action: actv({ action: "dictate_shortcuts", status: "done" }) });
      return new Promise<DictateInfo>(() => {}); // the helper stops answering: no read ever lands again
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("Saved — refreshing…")).toBeInTheDocument();

    // Nine and a half seconds in, the helper's 5 s publish throttle is still a plausible reason: the row keeps
    // saying "refreshing…", so the budget is not cutting a healthy wait short.
    await act(async () => { vi.advanceTimersByTime(DICTATE_SAVED_GIVE_UP_MS - 500); });
    await flush();
    expect(screen.getByText("Saved — refreshing…")).toBeInTheDocument();

    // Ten seconds: the wait is over. This is the wall clock, not the read budget (a hanging read would still
    // be waiting for its seventh answer at 10.5 s). The chord the owner picked stays on its row.
    await act(async () => { vi.advanceTimersByTime(500); });
    await flush();
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.getByText("Saved — the app hasn't confirmed it yet. Reload the page to check.")).toBeInTheDocument();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);

    // and it stops asking: a row that said its piece is never polled for ever
    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  it("a read that carries the new chord by itself settles the row with no refreshing line at all", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Dictate shortcut/ }), { key: "k", metaKey: true, altKey: true });
    let n = 0;
    get.mockImplementation(async () => {
      n += 1;
      if (n === 1) return info({ action: actv({ action: "dictate_shortcuts", steps: [step("shortcuts", "Shortcuts", "running")] }) });
      // the read that ends the action already carries the saved pair (the helper republished in time)
      return info({ action: n === 2 ? actv({ action: "dictate_shortcuts", status: "done" }) : null, shortcuts: { dictate: "Meta+Alt+K", translate: "Meta+Alt+T" } });
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();

    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.queryByText("Saved — the app hasn't confirmed it yet. Reload the page to check.")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);

    // nothing left to ask: the row is the API's own chord
    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  it("a reload shows the chord the API has, and an empty value is `Not set` — never an empty pill", async () => {
    // The API is the truth: a fresh mount (a page reload) needs no uninstall/re-add to show the saved pair.
    const first = mount({ seq: [info({ shortcuts: { dictate: "Meta+Alt+K", translate: "Ctrl+Shift+J" } })] });
    await flush();
    expect(screen.getByText("Meta+Alt+K")).toBeInTheDocument();
    expect(screen.getByText("Ctrl+Shift+J")).toBeInTheDocument();
    expect(screen.queryByText("Not set")).toBeNull();
    expect(screen.queryByText("Saved — refreshing…")).toBeNull();
    expect(screen.getAllByRole("button", { name: "Change" })).toHaveLength(2);
    first.unmount();

    // A worker that answers with an empty or blank value has no chord: the row says so instead of drawing one.
    mount({ seq: [info({ shortcuts: { dictate: "", translate: "  " } })] });
    await flush();
    expect(screen.getAllByText("Not set")).toHaveLength(2);
  });

  it("a stale read after Remove never brings Ready back: Not set up at once, then confirmed by a re-read", async () => {
    vi.useFakeTimers();
    // The read carrying the terminal action was taken before the helper republished its state, so it still
    // reports the app as installed and running.
    const staleDone = info({
      installed: true,
      running: true,
      action: actv({ action: "dictate_uninstall", status: "done", steps: [step("app", "Whisper Dictate app", "done")] }),
    });
    const { get } = mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_uninstall", steps: [step("stop", "Stop", "running")] }) }),
        staleDone,
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await flush();
    expect(screen.getByText("Removing…")).toBeInTheDocument();

    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();

    // the card does not wait for dictate.json: it claims what the action did and never shows the old rows
    expect(screen.getByText("Not set up")).toBeInTheDocument();
    expect(screen.getByText("Removed")).toBeInTheDocument();
    expect(screen.queryByText("Ready")).toBeNull();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove dictation…" })).toBeNull();
    const enable = screen.getByRole("button", { name: "Enable dictation" });
    expect(enable).toHaveFocus();

    // the read taken at finish is stale too, so it asks again instead of settling on it
    const reads = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(get.mock.calls.length).toBe(reads + 1);
    expect(screen.getByText("Not set up")).toBeInTheDocument();

    // the helper republishes: the read now says the app is gone, and the card stops asking
    get.mockResolvedValue(info({
      installed: false, version: null, running: false, autostart: false,
      shortcuts: { dictate: null, translate: null }, app_url: null,
    }));
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(screen.getByText("Not set up")).toBeInTheDocument();
    expect(screen.queryByText("Reload to see the updated state.")).toBeNull();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  it("a stale read after Turn off says Off, and a re-read that agrees stops the asking", async () => {
    vi.useFakeTimers();
    const { get } = mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_turn_off", steps: [step("stop", "Stop", "running")] }) }),
        // done, but the read still has the app running
        info({ running: true, action: actv({ action: "dictate_turn_off", status: "done" }) }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await flush();

    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    // the footer speaks for the action's state too, not for the stale read
    expect(screen.getByText("installed, not running", { exact: false })).toBeInTheDocument();

    // it asks again rather than trusting the read that carried the action
    const reads = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(get.mock.calls.length).toBe(reads + 1);
    expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();

    // a read that agrees (still installed, no longer running) settles it
    get.mockResolvedValue(info({ running: false }));
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();
    expect(screen.queryByText("Reload to see the updated state.")).toBeNull();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  /**
   * 26 Oct 2026, live: the helper answers POST with an id immediately but reports the action as `queued` for
   * about a second. The card read that as a terminal status, dropped `pending` and went back to Ready — no
   * Turning off…, no steps, and the poll stopped before the helper ever ran the action.
   */
  it("a queued action still owns the card: queued is not a finished action", async () => {
    vi.useFakeTimers();
    const terminal = actv({ action: "dictate_turn_off", status: "done" });
    const { get } = mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_turn_off", status: "queued", steps: [
          step("stop", "Stop", "pending"), step("shortcuts", "Shortcuts", "pending"), step("autostart", "Autostart", "pending"),
        ] }) }),
        info({ action: actv({ action: "dictate_turn_off", steps: [step("stop", "Stop", "running")] }) }),
        // the read carrying the finished action was taken before dictate.json was republished: still running
        info({ running: true, action: terminal }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await flush();

    // the first read is the helper's queue, not an ending
    expect(screen.getByText("Turning off…")).toBeInTheDocument();
    expect(screen.queryByText("Ready")).toBeNull();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.getByText("Stop")).toBeInTheDocument();

    // polling continues, so the run is followed without a reload
    const reads = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
    await flush();
    expect(get.mock.calls.length).toBe(reads + 1);
    expect(screen.getByText("Turning off…")).toBeInTheDocument();
    expect(screen.getByText("stopping…")).toBeInTheDocument();

    // done → the card claims Off at once, then asks until the host agrees
    await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
    await flush();
    expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeInTheDocument();

    get.mockResolvedValue(info({ running: false, action: terminal }));
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();
    expect(screen.queryByText("Reload to see the updated state.")).toBeNull();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled);
  });

  it("an action the helper accepts but never starts still gets the 60 s give-up, and stops asking", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [info()] });
    await flush();
    // every read reports our request still sitting in the helper's queue
    get.mockResolvedValue(info({
      action: actv({ action: "dictate_turn_off", status: "queued", steps: [step("stop", "Stop", "pending")] }),
    }));
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await flush();
    expect(screen.getByText("Turning off…")).toBeInTheDocument();

    await act(async () => { vi.advanceTimersByTime(DICTATE_PENDING_TIMEOUT_MS); });
    await flush();
    expect(
      screen.getByText("The action didn't report back after 60 seconds. Reload to see what happened."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Turning off…")).toBeNull();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeEnabled();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled); // a queue the helper never drains is not polled for ever
  });

  /**
   * 26 Oct 2026 (owner, live): Turn off → Enable left the card on Off + Enable dictation until a page reload. The
   * finished enable's terminal read landed before the helper republished dictate.json (publish is throttled to
   * 5 s), and with the action over nothing kept reading. These pin the generalised settle: Installing…/steps are
   * held until a read says installed && running, and a host that never agrees is admitted, not silently ignored.
   */
  it("Enable keeps Installing… and the action's steps until a read says the app is running, then turns Ready", async () => {
    vi.useFakeTimers();
    const terminal = actv({
      action: "dictate_enable", status: "done",
      steps: [step("shortcuts", "Shortcuts", "done"), step("start", "Start", "done")],
    });
    const { get } = mount({
      seq: [
        info({ running: false }),                                           // Turn off left it installed, not running
        info({ running: false, action: actv({ action: "dictate_enable", steps: [step("start", "Start", "running")] }) }),
        // done, but the read still carries the old state: dictate.json is republished on a 5 s throttle
        info({ running: false, action: terminal }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(screen.getByText("Installing…")).toBeInTheDocument();

    await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
    await flush();

    // held: not Off, not the Enable primary — and the finished action's own steps stay on screen
    expect(screen.getByText("Installing…")).toBeInTheDocument();
    expect(screen.queryByText("Off", { selector: "span.schip" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Enable dictation" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.getByText("Start")).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument(); // the Start step is done

    // it keeps asking, on its own schedule, while the read disagrees
    const reads = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(get.mock.calls.length).toBe(reads + 1);
    expect(screen.getByText("Installing…")).toBeInTheDocument();

    // the helper republishes: installed && running agrees, and the card hands over to Ready
    get.mockResolvedValue(info({ running: true, action: terminal }));
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeInTheDocument();
    expect(screen.queryByText("Installing…")).toBeNull();
    expect(screen.queryByText("Reload to see the updated state.")).toBeNull();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled); // confirmed: no polling left behind
  });

  it("an enable that finishes before the POST answers never flashes Off", async () => {
    vi.useFakeTimers();
    const terminal = actv({ action: "dictate_enable", status: "done", steps: [step("start", "Start", "done")] });
    const { get, post } = mount({ seq: [info({ running: false })] });
    await flush();
    const d = defer<{ id: string }>();
    post.mockImplementation(() => d.promise);

    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(screen.getByText("Installing…")).toBeInTheDocument();

    // the helper is already done, but its publish is throttled: the read says done + not running
    get.mockResolvedValue(info({ running: false, action: terminal }));
    await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
    await flush();
    expect(screen.getByText("Installing…")).toBeInTheDocument(); // still the request in flight

    await act(async () => { d.resolve({ id: "a1" }); });
    await flush();
    expect(screen.getByText("Installing…")).toBeInTheDocument();
    expect(screen.queryByText("Off", { selector: "span.schip" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Enable dictation" })).toBeNull();

    get.mockResolvedValue(info({ running: true, action: terminal }));
    await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
    await flush();
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeInTheDocument();
  });

  it("an enable the host never confirms gives up on Installing… with the reload note, and stops asking", async () => {
    vi.useFakeTimers();
    const terminal = actv({
      action: "dictate_enable", status: "done",
      steps: [step("start", "Start", "done")],
    });
    const { get } = mount({
      seq: [
        info({ running: false }),
        info({ running: false, action: actv({ action: "dictate_enable", steps: [step("start", "Start", "running")] }) }),
        info({ running: false, action: terminal }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
    await flush();
    expect(screen.getByText("Installing…")).toBeInTheDocument();

    // every confirmation read still says not running
    for (let i = 0; i < DICTATE_STATE_MAX_READS; i++) {
      await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
      await flush();
    }
    expect(screen.getByText("Reload to see the updated state.")).toBeInTheDocument();
    // the held outcome is shown, flagged — not a card stuck on Installing… and not a silent claim
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeInTheDocument();
    expect(screen.queryByText("Installing…")).toBeNull();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled); // an unconfirmed state is not polled for ever
  });

  it("Remove whose re-reads all fail: the reload note, never the stale Ready rows", async () => {
    vi.useFakeTimers();
    const { get } = mount({
      seq: [
        info(),
        info({ action: actv({ action: "dictate_uninstall", steps: [step("stop", "Stop", "running")] }) }),
        info({ action: actv({ action: "dictate_uninstall", status: "done" }) }),
      ],
    });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await flush();
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("Not set up")).toBeInTheDocument();

    // every confirmation read rejects: the card retries on its own schedule, not driven by `info`
    get.mockRejectedValue(new Error("network"));
    for (let i = 0; i < DICTATE_STATE_MAX_READS; i++) {
      await act(async () => { vi.advanceTimersByTime(DICTATE_STATE_RETRY_MS); });
      await flush();
    }
    expect(screen.getByText("Reload to see the updated state.")).toBeInTheDocument();
    expect(screen.queryByText("Ready")).toBeNull();
    expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeInTheDocument();

    const settled = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(6000); });
    await flush();
    expect(get.mock.calls.length).toBe(settled); // an unconfirmed state is not polled for ever
  });

  it("Enable shows Installing… and a step list on the click, before the POST answers", async () => {
    vi.useFakeTimers();
    const { get, post } = mount({ seq: [NOT_SET] });
    await flush();
    const d = defer<{ id: string }>();
    post.mockImplementation(() => d.promise);

    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();

    // the click itself flips the card — no waiting for the request, no static plan in its place
    expect(screen.getByText("Installing…")).toBeInTheDocument();
    expect(screen.queryByText("Not set up")).toBeNull();
    expect(screen.queryByRole("button", { name: "Enable dictation" })).toBeNull();
    expect(screen.getByText("Installing for this desktop. This takes a few seconds.")).toBeInTheDocument();
    // the helper's own first step is under way in the local list
    expect(screen.getByText("System packages")).toBeInTheDocument();
    expect(screen.getByText("Whisper Dictate app")).toBeInTheDocument();
    expect(screen.getByText("Start")).toBeInTheDocument();
    expect(screen.getByText("Keep this tab open until it finishes.")).toBeInTheDocument();

    // it reads and polls for the real steps while the request is still open
    const reads = get.mock.calls.length;
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(get.mock.calls.length).toBe(reads + 1);
    expect(screen.getByText("Installing…")).toBeInTheDocument();

    // the request lands: the queued action's own steps replace the stand-in list
    get.mockResolvedValue(info({
      installed: false, running: false,
      action: actv({
        steps: [step("packages", "System packages", "done"), step("app", "Whisper Dictate app", "running")],
      }),
    }));
    await act(async () => { d.resolve({ id: "a1" }); });
    await flush();
    expect(screen.getByText("copying…")).toBeInTheDocument();
    expect(screen.queryByText("Autostart")).toBeNull(); // the mocked action has no such step
    expect(screen.queryByText("Start")).toBeNull();
  });

  it("a POST that fails drops Installing… at once and shows the reason", async () => {
    const { post } = mount({ seq: [NOT_SET] });
    await flush();
    post.mockRejectedValueOnce(new ApiError(503, "offline"));

    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();

    // not stuck on Installing…: the card is back to what it knows, with the host's reason
    expect(screen.getByText("Not set up")).toBeInTheDocument();
    expect(screen.queryByText("Installing…")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("The host helper is offline — run make up to start it.");
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeEnabled();
  });

  it("the step list follows the action's own status, live", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [NOT_SET] });
    await flush();
    get.mockResolvedValue(info({
      installed: false, running: false,
      action: actv({
        steps: [step("packages", "System packages", "done"), step("app", "Whisper Dictate app", "running")],
      }),
    }));
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(screen.getByText("copying…")).toBeInTheDocument();

    get.mockResolvedValue(info({
      installed: false, running: false,
      action: actv({
        steps: [
          step("packages", "System packages", "done"),
          step("app", "Whisper Dictate app", "done"),
          step("menu_entry", "Application menu entry", "running"),
        ],
      }),
    }));
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("installed")).toBeInTheDocument(); // the app step finished
    expect(screen.getByText("writing…")).toBeInTheDocument(); // the menu entry is being written
    expect(screen.queryByText("copying…")).toBeNull();
  });

  it("the System packages step says installing… while it runs and ready once it is done", async () => {
    vi.useFakeTimers();
    const { get } = mount({ seq: [NOT_SET] });
    await flush();
    get.mockResolvedValue(info({
      installed: false, running: false,
      action: actv({ steps: [step("packages", "System packages", "running")] }),
    }));
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await flush();
    expect(screen.getByText("installing…")).toBeInTheDocument();

    get.mockResolvedValue(info({
      installed: false, running: false,
      action: actv({ steps: [step("packages", "System packages", "done")] }),
    }));
    await act(async () => { vi.advanceTimersByTime(1500); });
    await flush();
    expect(screen.getByText("ready")).toBeInTheDocument();
    expect(screen.queryByText("installing…")).toBeNull();
  });

  it("Remove switches to Removing… on the click, with the removing steps", async () => {
    const { post } = mount({ seq: [info()] });
    await flush();
    const d = defer<{ id: string }>();
    post.mockImplementation(() => d.promise);

    fireEvent.click(screen.getByRole("button", { name: "Remove dictation…" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await flush();

    expect(screen.getByText("Removing…")).toBeInTheDocument();
    expect(screen.getByText("Removing it from this desktop. This takes a few seconds.")).toBeInTheDocument();
    expect(screen.getByText("Stop")).toBeInTheDocument();
    expect(screen.getByText("Settings")).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(screen.queryByRole("button", { name: "Remove dictation…" })).toBeNull();

    await act(async () => { d.resolve({ id: "a1" }); });
    await flush();
    expect(screen.getByText("Removing…")).toBeInTheDocument();
  });

  /**
   * 26 Oct 2026 (owner: "not showing the steps while its installing"): the card read only `GET /api/dictate`,
   * whose steps move on the helper's own cycle, and a real `dictate_enable` finished in ~1 s — so the owner saw
   * the stand-in list and then Ready. The action's own file (`/api/dictate/actions/{id}`) is now read at once
   * and every 400 ms, and its log tail is shown while it runs.
   */
  describe("live steps while an action runs", () => {
    const detailSteps = (n: number, log: string | null = null): DictateAction => ({
      id: "a1",
      action: "dictate_enable",
      status: "running",
      steps: [
        { key: "packages", label: "System packages", status: n > 0 ? "done" : "running" },
        { key: "app", label: "Whisper Dictate app", status: n > 1 ? "done" : n > 0 ? "running" : "pending" },
        { key: "menu_entry", label: "Application menu entry", status: n > 2 ? "running" : "pending" },
      ],
      error: null,
      log_tail: log,
    });

    it("reads the action's own file on the click and shows its steps instead of the stand-in list", async () => {
      vi.useFakeTimers();
      const { detail } = mount({ seq: [NOT_SET], detail: [detailSteps(1)] });
      await flush();
      fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
      await flush();

      expect(detail).toHaveBeenCalledWith("a1");
      expect(screen.getByText("Installing…")).toBeInTheDocument();
      expect(screen.getByText("copying…")).toBeInTheDocument(); // the app step, from the action's own file
      expect(screen.getByText("ready")).toBeInTheDocument(); // packages finished
      // the helper's list, not the card's plan (the plan also has Autostart and Start)
      expect(screen.queryByText("Autostart")).toBeNull();
    });

    it("advances the steps on the fast beat, well before the 1.5 s state poll", async () => {
      vi.useFakeTimers();
      const { detail, get } = mount({ seq: [NOT_SET], detail: [detailSteps(0), detailSteps(3)] });
      await flush();
      const stateReads = get.mock.calls.length;
      fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
      await flush();
      expect(screen.getByText("installing…")).toBeInTheDocument(); // packages running

      await act(async () => { vi.advanceTimersByTime(DICTATE_ACTION_POLL_MS); });
      await flush();
      expect(detail.mock.calls.length).toBeGreaterThan(1);
      expect(screen.queryByText("copying…")).toBeNull();
      expect(screen.getByText("writing…")).toBeInTheDocument(); // the menu entry is being written now
      // the 400 ms beat is not a second state poll: /api/dictate keeps its own 1.5 s cadence
      expect(get.mock.calls.length).toBe(stateReads + 1);
    });

    it("shows the installer's own last lines while it runs, and drops them when it is done", async () => {
      vi.useFakeTimers();
      const log = ["--- System packages", "packages already present", "--- Whisper Dictate app", "copying to ~/.local/bin"].join("\n");
      const { get } = mount({ seq: [NOT_SET], detail: [detailSteps(1, log)] });
      await flush();
      fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
      await flush();

      const pre = screen.getByLabelText("Installer output, last lines");
      expect(pre).toHaveTextContent("copying to ~/.local/bin");
      expect(screen.getByText("Installer output")).toBeInTheDocument();

      // The action ends: the card hands the space back to the Ready rows.
      get.mockResolvedValue(info({
        installed: true, running: true, action: actv({ status: "done", steps: [] }),
      }));
      await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
      await flush();
      expect(screen.getByText("Ready")).toBeInTheDocument();
      expect(screen.queryByLabelText("Installer output, last lines")).toBeNull();
    });

    it("keeps only the last few log lines (a long step must not push the card apart)", async () => {
      vi.useFakeTimers();
      const long = Array.from({ length: 30 }, (_, i) => `line ${i + 1}`).join("\n");
      mount({ seq: [NOT_SET], detail: [detailSteps(1, long)] });
      await flush();
      fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
      await flush();
      const pre = screen.getByLabelText("Installer output, last lines");
      expect(pre.textContent!.split("\n")).toHaveLength(DICTATE_LOG_LINES);
      expect(pre).toHaveTextContent("line 30");
      expect(pre).not.toHaveTextContent("line 22");
    });

    it("Turn off owns the card while it runs, then says Off", async () => {
      vi.useFakeTimers();
      const { get, post, detail } = mount({ seq: [info()], detail: [{ ...detailSteps(0), action: "dictate_turn_off", steps: [
        { key: "stop", label: "Stop", status: "running" },
        { key: "shortcuts", label: "Shortcuts", status: "pending" },
        { key: "autostart", label: "Autostart", status: "pending" },
      ] }] });
      await flush();
      const d = defer<{ id: string }>();
      post.mockImplementation(() => d.promise);

      fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
      await flush();
      // the click itself flips the card: no waiting for the request, no silent ~1 s
      expect(screen.getByText("Turning off…")).toBeInTheDocument();
      expect(screen.getByText("Turning it off for this desktop. This takes a few seconds.")).toBeInTheDocument();
      expect(screen.getByText("Stop")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Turn off" })).toBeNull();

      await act(async () => { d.resolve({ id: "a1" }); });
      await flush();
      expect(detail).toHaveBeenCalledWith("a1");
      expect(screen.getByText("stopping…")).toBeInTheDocument(); // the real step, not the stand-in

      get.mockResolvedValue(info({ running: false, action: actv({ action: "dictate_turn_off", status: "done", steps: [] }) }));
      await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
      await flush();
      expect(screen.getByText("Off", { selector: "span.schip" })).toBeInTheDocument();
      expect(screen.queryByText("Turning off…")).toBeNull();
    });

    it("stops both reads once the action is terminal (no polling left behind)", async () => {
      vi.useFakeTimers();
      const { get, detail } = mount({ seq: [NOT_SET], detail: [detailSteps(1)] });
      await flush();
      fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
      await flush();
      get.mockResolvedValue(info({ installed: true, running: true, action: actv({ status: "done", steps: [] }) }));

      await act(async () => { vi.advanceTimersByTime(DICTATE_POLL_MS); });
      await flush();
      expect(screen.getByText("Ready")).toBeInTheDocument();

      const stateReads = get.mock.calls.length;
      const actionReads = detail.mock.calls.length;
      await act(async () => { vi.advanceTimersByTime(6000); });
      await flush();
      expect(get.mock.calls.length).toBe(stateReads);
      expect(detail.mock.calls.length).toBe(actionReads);
    });
  });

  /**
   * Owner, 2026-10-27: the installer and the app accept a single safe key — F1–F24, Print, Pause or
   * ScrollLock — with no modifier. The recorder has to produce one, and must still refuse a bare letter
   * (the app would 422 it, and it would be typed into whatever the owner is in).
   */
  it("recorder: a single F8 is a chord, a bare letter says it needs a modifier", async () => {
    mount({ seq: [info()] });
    await flush();
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[0]);
    const box = screen.getByRole("button", { name: /Recording the Dictate shortcut/ });

    // the hint names what may be pressed alone
    expect(screen.getByText(/a single F1–F24, Print, Pause or ScrollLock/)).toBeInTheDocument();

    fireEvent.keyDown(box, { key: "k" }); // a bare letter is not a chord
    expect(screen.getByText("Press the keys…")).toBeInTheDocument(); // still recording
    expect(screen.getByText(/That key needs a modifier/)).toBeInTheDocument();

    fireEvent.keyDown(box, { key: "F8" }); // no modifier: a safe key stands alone
    expect(screen.getByText("F8")).toBeInTheDocument();
    expect(screen.queryByText(/That key needs a modifier/)).toBeNull();
    expect(screen.getByText("Press Apply to save it for this app.")).toBeInTheDocument();
  });

  it("a saved solo F8 renders on its row and is sent by the next Apply", async () => {
    const { post } = mount({ seq: [info({ shortcuts: { dictate: "F8", translate: "Meta+Alt+T" } })] });
    await flush();
    expect(screen.getByText("F8")).toBeInTheDocument();

    // the other row takes a solo chord too: Apply must carry the stored F8 for this one
    fireEvent.click(screen.getAllByRole("button", { name: "Change" })[1]);
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), { key: "F9" });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith({
        action: "set_shortcuts",
        shortcuts: { dictate: "F8", translate: "F9" },
      }),
    );
  });
});

/**
 * L12 (owner, 31 Oct 2026): the Linux dictation shortcut **works** (Right Ctrl hold-to-talk) but the card showed
 * the old chord, because it rendered `shortcuts` as a raw chord. On the Mac the same field already carries a
 * single key and the card maps it to a label. `shortcuts` is now the shortcut **in force** (chord or single key);
 * the new additive `chords` carries the stored chord the editor must send, because the API refuses a single key
 * as a chord (422) and saving a chord pair does not clear the stored single key.
 */
describe("Linux single-key shortcut (L12, 31 Oct 2026)", () => {
  const rowOf = (label: string) => {
    const dt = [...document.querySelectorAll(".dict .kv dt")].find((d) => d.textContent === label);
    return dt?.nextElementSibling as HTMLElement | undefined;
  };
  /** The Linux app's own state: Right Ctrl in force, Meta+Alt+D still the stored chord. */
  const singleKey = info({
    shortcuts: { dictate: "RightCtrl", translate: "Meta+Alt+T" },
    chords: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" },
    shortcut_mode: "hold",
  });

  it("lib: LINUX_SINGLE labels the three keys, and RightCtrl is still not a Mac single key", () => {
    expect(linuxChord("RightCtrl")).toBe("Right Ctrl");
    expect(linuxChord("RightAlt")).toBe("Right Alt");
    expect(linuxChord("RightMeta")).toBe("Right Super");
    expect(linuxChord(" rightctrl ")).toBe("Right Ctrl");
    expect(linuxChord("Meta+Alt+D")).toBe("Meta+Alt+D"); // a chord is shown as stored
    expect(linuxChord("")).toBe("");
    expect(isLinuxSingleKey("RightCtrl")).toBe(true);
    expect(isLinuxSingleKey("Meta+Alt+D")).toBe(false);
    expect(isLinuxSingleKey(null)).toBe(false);
    // dictate/testdata/single-keys.json: RightCtrl is not a Mac single key (there Ctrl is ⌃)
    expect(isMacSingleKey("RightCtrl")).toBe(false);
  });

  it("the row shows Right Ctrl with its mode word, never the stored chord", async () => {
    mount({ seq: [singleKey] });
    await flush();

    const dictate = rowOf("Dictate")!;
    expect(within(dictate).getByText("Right Ctrl")).toBeInTheDocument();
    expect(dictate).toHaveTextContent("Hold to talk");
    expect(dictate).not.toHaveTextContent("RightCtrl"); // never the storage spelling
    expect(dictate).not.toHaveTextContent("Meta+Alt+D"); // never the stale stored chord
    // the other row is a plain chord and is untouched
    expect(rowOf("Translate → English")!).toHaveTextContent("Meta+Alt+T");
  });

  it("the mode word follows shortcut_mode: Press to start and stop when it is not hold", async () => {
    mount({ seq: [info({ ...singleKey, shortcut_mode: "toggle" })] });
    await flush();
    expect(rowOf("Dictate")!).toHaveTextContent("Press to start and stop");
    expect(rowOf("Dictate")!).not.toHaveTextContent("Hold to talk");
  });

  it("editing the other row sends the stored chords — the 422 regression", async () => {
    const { post } = mount({ seq: [singleKey] });
    await flush();
    // Dictate has no Change (it is a pointer); Translate is the editable row
    const translate = rowOf("Translate → English")!;
    fireEvent.click(within(translate).getByRole("button", { name: "Change" }));
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), {
      key: "j", metaKey: true, altKey: true,
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith({
        action: "set_shortcuts",
        shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+J" }, // the chord, never "RightCtrl"
      }),
    );
  });

  it("without `chords` the editor falls back to `shortcuts` (an older helper, or the Mac)", async () => {
    const { post } = mount({
      seq: [info({ shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" } })], // no `chords` at all
    });
    await flush();
    const translate = rowOf("Translate → English")!;
    fireEvent.click(within(translate).getByRole("button", { name: "Change" }));
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), {
      key: "j", metaKey: true, altKey: true,
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith({
        action: "set_shortcuts",
        shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+J" },
      }),
    );
  });

  it("the single-key row is a pointer, not a write path: no Change, and no request", async () => {
    const { post } = mount({ seq: [singleKey] });
    await flush();

    const dictate = rowOf("Dictate")!;
    expect(within(dictate).queryByRole("button", { name: "Change" })).toBeNull();
    expect(dictate).toHaveTextContent(
      "Hold to talk · Change it in Whisper Dictate → Settings (Open app above)",
    );
    // the other row keeps its own Change
    expect(within(rowOf("Translate → English")!).getByRole("button", { name: "Change" })).toBeEnabled();
    // the action it points at already exists: the card's Open app starts the app with --settings
    expect(screen.getByRole("button", { name: "Open app" })).toBeEnabled();

    fireEvent.click(dictate);
    await flush();
    expect(post).not.toHaveBeenCalled();
  });

  it("Enable repairs with the stored chords, never with the single key", async () => {
    const { post } = mount({ seq: [info({ ...singleKey, running: false })] });
    await flush();
    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith({
        action: "enable",
        shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" },
      }),
    );
  });

  /**
   * Review W2: `chords` is published, and a null in it means "there is no stored chord" — it must never fall back
   * to the shortcut in force. The reachable state: the entries carry no chord and `single_keys.dictate` is
   * RightCtrl, so the API publishes `shortcuts: "RightCtrl"` + `chords: null`; posting that back as a chord is a
   * 422, which is exactly what `chords` exists to prevent.
   */
  it("a published null stored chord stays null: the Translate row never posts RightCtrl", async () => {
    const { post } = mount({
      seq: [info({
        shortcuts: { dictate: "RightCtrl", translate: "Meta+Alt+T" },
        chords: { dictate: null, translate: "Meta+Alt+T" },
        shortcut_mode: "hold",
      })],
    });
    await flush();

    // the shortcut in force is still shown as such
    const dictate = rowOf("Dictate")!;
    expect(within(dictate).getByText("Right Ctrl")).toBeInTheDocument();
    expect(within(dictate).queryByRole("button", { name: "Change" })).toBeNull();

    // the other row is editable; the stored dictate chord is null, so the untouched row takes the default — the
    // single key is never spelled as a chord (that is the 422 this field prevents)
    fireEvent.click(within(rowOf("Translate → English")!).getByRole("button", { name: "Change" }));
    fireEvent.keyDown(screen.getByRole("button", { name: /Recording the Translate/ }), {
      key: "j", metaKey: true, altKey: true,
    });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith({
        action: "set_shortcuts",
        shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+J" },
      }),
    );
    expect(JSON.stringify(post.mock.calls)).not.toContain("RightCtrl");
  });

  it("a published null stored chord never reaches Enable as a chord either", async () => {
    const { post } = mount({
      seq: [info({
        running: false,
        shortcuts: { dictate: "RightCtrl", translate: "Meta+Alt+T" },
        chords: { dictate: null, translate: "Meta+Alt+T" },
      })],
    });
    await flush();
    expect(within(rowOf("Dictate")!).getByText("Right Ctrl")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Enable dictation" }));
    await waitFor(() => expect(post).toHaveBeenCalledWith({ action: "enable" }));
    // the installer reads the visible entry: nothing to send, and never the single key spelled as a chord
    expect(JSON.stringify(post.mock.calls)).not.toContain("RightCtrl");
  });
});

describe("#69 live updates", () => {
  it("a dictate change (another tab, the tray app) re-reads the card and shows the new state", async () => {
    const { get } = mount({ seq: [info(), info({ version: "1.3" })] });
    await screen.findByText(/Whisper Dictate 1\.2/);
    expect(get).toHaveBeenCalledTimes(1);
    emitChange("dictate");
    expect(await screen.findByText(/Whisper Dictate 1\.3/)).toBeInTheDocument();
    expect(get).toHaveBeenCalledTimes(2);
  });
});
