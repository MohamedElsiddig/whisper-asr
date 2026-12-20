/**
 * G2-S2 (#55e + #58f): the Dictation card on macOS, against the G2-S1 contract in docs/plans/P8-MAC-PLAN.md (the Mac
 * installer API is being built in parallel, so `/api/dictate` is a fake here), plus the read-only Clean up row on both
 * platforms. No network: `api.*` is mocked.
 */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import { DictationCard } from "../components/DictationCard";
import { isMacSingleKey, macChord, macChordRefusal } from "../lib/dictate";
import type { DictateInfo, HostInfo, TextModelState } from "../api/types";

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
  permissions: { microphone: "granted", accessibility: "denied", input_monitoring: "not_needed" },
  cleanup: { mode: "on", style: "light", timeout_sec: 15 },
  action: null,
  ...o,
});

const tm = (o: Partial<TextModelState> = {}): TextModelState => ({
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: "lfm3-1.7b", provider_id: null,
  cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: [], ...o,
});

function mount(seq: DictateInfo[], platform = "darwin", text: TextModelState = tm()) {
  act(() => setStateForTests({ host: ({ platform } as unknown) as HostInfo }));
  let i = 0;
  vi.spyOn(api, "dictate").mockImplementation(async () => seq[Math.min(i++, seq.length - 1)]);
  const post = vi.spyOn(api, "dictateAction").mockResolvedValue({ id: "a1" });
  vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
  const textModel = vi.spyOn(api, "textModel").mockResolvedValue(text);
  const view = render(<DictationCard />);
  return { post, textModel, ...view };
}
const flush = async (n = 6) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};
const dd = (label: string) => {
  const dt = [...document.querySelectorAll(".dict .kv dt")].find((d) => d.textContent === label);
  return dt?.nextElementSibling as HTMLElement | undefined;
};

afterEach(() => {
  vi.restoreAllMocks();
});

describe("G2-S2: the Mac card", () => {
  it("ready: the 55e rows in order, Apple glyphs, no KDE copy, Open Privacy & Security", async () => {
    const { post } = mount([mac()]);
    await flush();
    // #71-3: the header word is the one System chip
    expect(screen.getByText("Ready")).toHaveClass("schip", "ok", "hd");
    expect(screen.getByRole("button", { name: "Open app" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Turn off" })).toBeEnabled();
    expect([...document.querySelectorAll(".dict .kv:not(.dict-rm) dt")].map((d) => d.textContent)).toEqual([
      "Dictate", "Translate → English", "Shortcut mode", "Clean up", "Permissions", "Launch at login", "Dictation history",
    ]);
    expect(within(dd("Dictate")!).getByText("⌃⌥D")).toBeInTheDocument();
    expect(within(dd("Translate → English")!).getByText("⌃⌥T")).toBeInTheDocument();
    expect(dd("Launch at login")).toHaveTextContent("starts with your Mac");
    expect(screen.queryByText("Open Keyboard Settings")).toBeNull();
    expect(screen.queryByText("Copy command")).toBeNull();
    expect(document.querySelector(".dict-rm")).toHaveTextContent(
      "Removes the app, its login item and the two shortcuts. Your settings are kept unless you tick the box.",
    );
    expect(document.querySelector(".dfoot")).toHaveTextContent("Whisper Dictate 0.1.0 · running · 127.0.0.1:9000");
    fireEvent.click(screen.getByRole("button", { name: "Open Privacy & Security" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "open_settings" });
  });

  it("permissions: words and glyphs carry the state; Accessibility denied says what happens instead", async () => {
    mount([mac()]);
    await flush();
    const rows = [...dd("Permissions")!.querySelectorAll(".pr")].map((r) => r.textContent);
    expect(rows).toEqual([
      "MicrophoneAllowed",
      "AccessibilityNot allowedtext is copied — press ⌘V to paste",
      "Input MonitoringNot neededonly for a single-key shortcut",
    ]);
    // #71-3: Allowed is the System chip (dot + word); the others keep their glyph — never colour alone
    expect(dd("Permissions")!.querySelector(".schip.ok")).toHaveTextContent("Allowed");
    expect(dd("Permissions")!.querySelectorAll(".pill.warn svg, .pill.neutral svg")).toHaveLength(2);
  });

  it("no permissions published (the app is not running): Unknown, and how to find out", async () => {
    mount([mac({ running: false, permissions: null })]);
    await flush();
    expect(screen.getByText("Off")).toBeInTheDocument();
    expect(dd("Permissions")).toHaveTextContent("MicrophoneUnknown");
    expect(dd("Permissions")).toHaveTextContent("Whisper Dictate reports these while it runs — open the app to check them.");
  });

  it("Shortcut mode is always offered and posts a mode-only set_shortcuts", async () => {
    const { post } = mount([mac()]);
    await flush();
    const sel = screen.getByLabelText("Shortcut mode") as HTMLSelectElement;
    expect(sel.value).toBe("toggle");
    expect(screen.getByText("Press ⌃⌥D to start, press again to stop.")).toBeInTheDocument();
    fireEvent.change(sel, { target: { value: "hold" } });
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", mode: "hold" });
    expect(screen.getByText("Hold ⌃⌥D and speak — let go to stop.")).toBeInTheDocument();
  });

  it("a #59 single key reads Right ⌘, and Input Monitoring is not claimed as not needed", async () => {
    mount([mac({ shortcut_mode: "hold", shortcuts: { dictate: "RightMeta", translate: "Ctrl+Alt+T" }, permissions: { microphone: "granted", accessibility: "granted" } })]);
    await flush();
    expect(within(dd("Dictate")!).getByText("Right ⌘")).toBeInTheDocument();
    expect(screen.getByText("Hold Right ⌘ and speak — let go to stop.")).toBeInTheDocument();
    expect(dd("Permissions")).toHaveTextContent("Input MonitoringUnknown");
  });

  it("recorder: the Mac refusals are said on the row and nothing is sent; a good chord shows in glyphs", async () => {
    const { post } = mount([mac()]);
    await flush();
    fireEvent.click(within(dd("Dictate")!).getByRole("button", { name: "Change" }));
    const box = screen.getByRole("button", { name: /Recording the Dictate shortcut/ });
    // W2: realistic Mac events — Option rewrites `key` (⌥D = "∂"), the physical key is in `code`
    fireEvent.keyDown(box, { key: "∂", code: "KeyD", altKey: true });
    expect(screen.getByText("⌥D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘.")).toBeInTheDocument();
    fireEvent.keyDown(box, { key: "v", code: "KeyV", metaKey: true });
    expect(screen.getByText("⌘V is how Whisper Dictate pastes — pick another.")).toBeInTheDocument();
    fireEvent.keyDown(box, { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    expect(within(dd("Dictate")!).getByText("⌃⌥K")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    // stored in the shared Linux spelling (dictate.conf / shortcuts.json are one format)
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "Ctrl+Alt+K", translate: "Ctrl+Alt+T" } });
  });

  it("a Mac payload with no `chords` still works: Right ⌘ shows, and Apply sends the stored single key", async () => {
    // The Mac installer publishes only `shortcuts` (it predates the additive `chords` field): it must read and
    // edit exactly as before.
    const { post } = mount([mac({ shortcuts: { dictate: "RightMeta", translate: "Ctrl+Alt+T" } })]);
    await flush();
    expect(within(dd("Dictate")!).getByText("Right ⌘")).toBeInTheDocument();

    fireEvent.click(within(dd("Translate → English")!).getByRole("button", { name: "Change" }));
    const box = screen.getByRole("button", { name: /Recording the Translate/ });
    fireEvent.keyDown(box, { key: "˚", code: "KeyK", ctrlKey: true, altKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    await flush();
    expect(post).toHaveBeenCalledWith({ action: "set_shortcuts", shortcuts: { dictate: "RightMeta", translate: "Ctrl+Alt+K" } });
  });

  it("not set up: Mac words and plan, Enable dictation", async () => {
    mount([mac({ installed: false, running: false, version: null, permissions: null, cleanup: null, shortcuts: { dictate: null, translate: null } })]);
    await flush();
    expect(screen.getByText("Not set up")).toBeInTheDocument();
    expect(screen.getByText("Dictate anywhere on this Mac — press a shortcut, speak, the text is typed where you are.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "What gets installed" }));
    const plan = [...document.querySelectorAll(".dsteps.plan li")].map((l) => l.textContent);
    expect(plan).toEqual([
      "Whisper Dictate app~/Applications",
      "Shortcuts⌃⌥D · ⌃⌥T",
      "Launch at loginlogin item",
      "Permissionsthe app asks on first start",
    ]);
    expect(screen.getByRole("button", { name: "Enable dictation" })).toBeEnabled();
  });

  it("a missing toolchain prints xcode-select --install (never runs it) next to Retry", async () => {
    mount([mac({ installed: false, running: false, action: { id: "a9", action: "dictate_enable", status: "failed", error: "The Swift toolchain is missing.", steps: [
      { key: "toolchain", label: "Developer tools", status: "failed" }, { key: "build", label: "Build the app", status: "pending" },
    ] } })]);
    await flush();
    expect(screen.getByText("Error")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
    expect(screen.getByText("xcode-select --install", { selector: "code" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy command" })).toBeInTheDocument();
  });
});

describe("#58f: the Clean up row", () => {
  it("on: the style, the model and the timeout, with a Text model link", async () => {
    const { textModel } = mount([mac()]);
    await flush();
    expect(textModel).toHaveBeenCalledTimes(1);
    const row = dd("Clean up")!;
    expect(within(row).getByText("On · Light")).toHaveClass("pill", "ok");
    expect(row).toHaveTextContent("lfm3-1.7b · as spoken after 15 s");
    expect(within(row).getByRole("link", { name: "Text model" })).toHaveAttribute("href", "#/system?tab=text");
  });

  it("off (the default): says where to change it, and reads no text model", async () => {
    const { textModel } = mount([mac({ cleanup: { mode: "off", style: "light", timeout_sec: 15 } })]);
    await flush();
    expect(dd("Clean up")).toHaveTextContent("Offpasted as spoken · change it in Whisper Dictate → Settings → Clean up");
    expect(textModel).not.toHaveBeenCalled();
  });

  it("no text model / a cloud source / only the translate key", async () => {
    const a = mount([mac()], "darwin", tm({ model: "" }));
    await flush();
    expect(dd("Clean up")).toHaveTextContent("No text modelpasted as spoken until one is setSet up in Text model");
    a.unmount();
    vi.restoreAllMocks();
    const b = mount([mac()], "darwin", tm({ source: "cloud", model: "gpt" }));
    await flush();
    expect(dd("Clean up")).toHaveTextContent("Cloud not useddictation needs a local text modelOpen Text model");
    b.unmount();
    vi.restoreAllMocks();
    mount([mac({ cleanup: { mode: "translate-only", style: "formal", timeout_sec: 20 } })]);
    await flush();
    expect(dd("Clean up")).toHaveTextContent("Only the translate key · Formallfm3-1.7b · as spoken after 20 s");
  });

  it("Linux shows it too once its installer publishes `cleanup`, and hides it when it does not", async () => {
    const linux = { ...mac(), platform: "linux" as const, shortcuts: { dictate: "Meta+Alt+D", translate: "Meta+Alt+T" }, kde_ok: true, kde_settings: true, permissions: null };
    const a = mount([linux], "linux");
    await flush();
    expect(dd("Clean up")).toHaveTextContent("On · Light");
    expect(dd("Permissions")).toBeUndefined();
    expect(dd("Shortcut mode")).toBeUndefined();
    a.unmount();
    vi.restoreAllMocks();
    mount([{ ...linux, cleanup: undefined }], "linux");
    await flush();
    expect(dd("Clean up")).toBeUndefined();
  });
});

describe("G2-S2: lib", () => {
  it("macChord: Apple order and glyphs, single keys by name", () => {
    expect(macChord("Ctrl+Alt+D")).toBe("⌃⌥D");
    expect(macChord("Meta+Ctrl+Alt+Shift+K")).toBe("⌃⌥⇧⌘K");
    expect(macChord("F13")).toBe("F13");
    expect(macChord("RightMeta")).toBe("Right ⌘");
    expect(macChord("fn")).toBe("Fn 🌐");
    expect(macChord("")).toBe("");
    expect(isMacSingleKey("RightAlt")).toBe(true);
    expect(isMacSingleKey("Ctrl+Alt+D")).toBe(false);
    // dictate/testdata/single-keys.json: RightCtrl and "Right Meta" are not Mac single keys
    expect(isMacSingleKey("RightCtrl")).toBe(false);
    expect(isMacSingleKey(" rightmeta ")).toBe(true);
  });

  it("macChordRefusal mirrors DictateCore (Chord.parse + hotKeyRefusal)", () => {
    expect(macChordRefusal("Alt+D")).toBe("⌥D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘.");
    expect(macChordRefusal("Alt+Shift+D")).toBe("⌥⇧D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘.");
    expect(macChordRefusal("Shift+D")).toBe("⇧D is how you type — add ⌃, ⌥ or ⌘.");
    expect(macChordRefusal("Meta+Shift+D")).toBe("⇧⌘D is a standard Mac shortcut — add ⌃ or ⌥.");
    expect(macChordRefusal("Meta+V")).toBe("⌘V is how Whisper Dictate pastes — pick another.");
    expect(macChordRefusal("Ctrl+Alt+D")).toBeNull();
    expect(macChordRefusal("Meta+Alt+D")).toBeNull();
    expect(macChordRefusal("F13")).toBeNull();
  });
});


/**
 * Review W1: the same table as app/tests/test_dictate_api_mac.py `test_mac_chord_refusal_matches_the_shared_vectors`
 * (host.mac_chord_refusal, which mirrors DictateCore Chord.parse + hotKeyRefusal). Keep the two lists identical.
 * dictate/testdata is not mounted in the web test container, so the table is copied rather than read.
 */
describe("W1: refusals match host.mac_chord_refusal", () => {
  const TABLE: [string, boolean][] = [
    ["Ctrl+Alt+D", false], ["Meta+Alt+D", false], ["Ctrl+Meta+C", false], ["F8", false], ["Print", false],
    ["Shift+F8", false], ["Meta+F8", false], ["Ctrl+Shift+D", false], ["RightMeta", false], ["Fn", false],
    ["Alt+D", true], ["Alt+Shift+D", true], ["Alt+F8", true], ["Shift+D", true], ["Meta+D", true],
    ["Meta+Shift+V", true], ["Meta+V", true], ["F21", true], ["Ctrl+Alt+F24", true],
  ];
  it.each(TABLE)("%s refused=%s", (chord, refused) => {
    expect(macChordRefusal(chord) !== null).toBe(refused);
  });

  it("the exact sentences, in host order (F21–F24 first, then ⌥ alone, then solo keys are fine)", () => {
    expect(macChordRefusal("F21")).toBe("F21 isn't on a Mac keyboard — pick F1–F20.");
    expect(macChordRefusal("Alt+F24")).toBe("⌥F24 isn't on a Mac keyboard — pick F1–F20.");
    expect(macChordRefusal("Alt+F8")).toBe("⌥F8 is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘.");
    expect(macChordRefusal("Meta+Shift+Print")).toBeNull();
    expect(macChordRefusal("meta+v")).toBe("⌘V is how Whisper Dictate pastes — pick another.");
    expect(macChordRefusal("shift+d")).toBe("⇧D is how you type — add ⌃, ⌥ or ⌘.");
    expect(macChord("ctrl+alt+d")).toBe("⌃⌥D");
    expect(macChord("Ctrl+scrolllock")).toBe("⌃ScrollLock");
  });

  it("W2: the key comes from `code` (Option-rewritten keys, digits, F-keys)", async () => {
    const { macChordFromKey } = await import("../lib/dictate");
    const ev = (o: Record<string, unknown>) => ({ key: "", code: "", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, ...o });
    expect(macChordFromKey(ev({ key: "∂", code: "KeyD", ctrlKey: true, altKey: true }))).toBe("Ctrl+Alt+D");
    expect(macChordFromKey(ev({ key: "∞", code: "Digit5", ctrlKey: true, altKey: true }))).toBe("Ctrl+Alt+5");
    expect(macChordFromKey(ev({ key: "F5", code: "F5" }))).toBe("F5");
    expect(macChordFromKey(ev({ key: "Alt", code: "AltLeft", altKey: true }))).toBeNull();
    expect(macChordFromKey(ev({ key: "d", ctrlKey: true }))).toBe("Ctrl+D"); // no code: the key is the fallback
  });
});

describe("QA 6: Input Monitoring and restart_needed on G2-S1's shape", () => {
  it("a single key without the field reads Unknown; restart_needed is a hint line", async () => {
    mount([mac({ shortcuts: { dictate: "Fn", translate: "Ctrl+Alt+T" }, shortcut_mode: "toggle",
      permissions: { microphone: "granted", accessibility: "granted", restart_needed: true } })]);
    await flush();
    expect(dd("Permissions")).toHaveTextContent("Input MonitoringUnknown");
    expect(dd("Permissions")).toHaveTextContent("Restart Whisper Dictate so macOS applies the permission you just gave.");
  });
});
