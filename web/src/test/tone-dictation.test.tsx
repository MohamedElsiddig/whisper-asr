/**
 * #73-3 (the Dictation card's Clean up row for Style = Per app) and #73-4 (the Dictation page shows the applied
 * tone), owner-approved 10 Nov. No network: `api.*` is mocked; every take is [sample].
 */
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { setStateForTests } from "../api/store";
import type { Dictation, DictateInfo, DictationList, HostInfo, Settings, TextModelState } from "../api/types";
import { DictationCard } from "../components/DictationCard";
import * as clip from "../lib/clipboard";
import { DictationPage } from "../pages/Dictation";
import { emitChange } from "./changeFeed";
import { D1, dict } from "./dictationFixtures";
import { DEFAULTS, RULES, answer } from "./toneFixtures";

const css = readFileSync(resolve(process.cwd(), "src/styles.css"), "utf8");
const flush = async (n = 8) => {
  for (let k = 0; k < n; k++) await act(async () => { await Promise.resolve(); });
};

afterEach(() => {
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------- 73-3
const mac = (cleanup: DictateInfo["cleanup"]): DictateInfo =>
  ({
    platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", running: true, autostart: true,
    shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" }, kde_ok: false, kde_settings: false, app_url: "http://127.0.0.1:9000",
    translate_target: "en", shortcut_mode: "toggle", hold_available: true, chords_owned: "app",
    permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "not_needed" }, cleanup, action: null,
  }) as DictateInfo;
const tm: TextModelState = {
  source: "lmstudio", base_url: "http://host.docker.internal:1234/v1", model: "sample-7b-instruct", provider_id: null,
  cloud_allowed: false, cleanup_auto: false, ready: true, reason: null, sources: [],
} as TextModelState;

function mountCard(info: DictateInfo, tones = [answer()]) {
  act(() => setStateForTests({ host: { platform: "darwin" } as unknown as HostInfo }));
  vi.spyOn(api, "dictate").mockResolvedValue(info);
  vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
  vi.spyOn(api, "textModel").mockResolvedValue(tm);
  let i = 0;
  const get = vi.spyOn(api, "tones").mockImplementation(async () => tones[Math.min(i++, tones.length - 1)]);
  render(<DictationCard />);
  return { get };
}
const dd = (label: string) => [...document.querySelectorAll(".dict .kv dt")].find((d) => d.textContent === label)?.nextElementSibling as HTMLElement;

describe("#73-3 the Clean up row for Style = Per app", () => {
  it("On · Per app · the model · N rules · others <default> · as spoken after 15 s, and a Tone per app link instead of Text model", async () => {
    const { get } = mountCard(mac({ mode: "on", style: "auto", timeout_sec: 15 }));
    await flush();
    expect(get).toHaveBeenCalledTimes(1);
    const row = dd("Clean up");
    expect(within(row).getByText("On · Per app")).toHaveClass("pill", "ok");
    expect(row).toHaveTextContent("sample-7b-instruct · 3 rules · others Light · as spoken after 15 s");
    expect(within(row).getByRole("link", { name: "Tone per app" })).toHaveAttribute("href", "#/system?tab=text&sec=tone-per-app");
    expect(within(row).queryByRole("link", { name: "Text model" })).toBeNull();
  });

  it("no rules → `no rules`; a save elsewhere (the settings topic) is read again", async () => {
    const { get } = mountCard(mac({ mode: "on", style: "auto", timeout_sec: 15 }), [answer(DEFAULTS), answer({ ...RULES, default: "standard", rules: RULES.rules.slice(0, 1) })]);
    await flush();
    expect(dd("Clean up")).toHaveTextContent("sample-7b-instruct · no rules · others Light · as spoken after 15 s");
    emitChange("settings");
    await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(2), { timeout: 2000 });
    await flush();
    expect(dd("Clean up")).toHaveTextContent("1 rule · others Standard");
  });

  it("only the translate key · Per app", async () => {
    mountCard(mac({ mode: "translate-only", style: "auto", timeout_sec: 20 }));
    await flush();
    expect(dd("Clean up")).toHaveTextContent("Only the translate key · Per appsample-7b-instruct · 3 rules · others Light · as spoken after 20 s");
  });

  it("a fixed style is unchanged (no rules read, the Text model link); Casual and Plain have words", async () => {
    const { get } = mountCard(mac({ mode: "on", style: "casual", timeout_sec: 15 }));
    await flush();
    expect(get).not.toHaveBeenCalled();
    expect(within(dd("Clean up")).getByText("On · Casual")).toBeInTheDocument();
    expect(within(dd("Clean up")).getByRole("link", { name: "Text model" })).toHaveAttribute("href", "#/system?tab=text");
  });

  it("Off reads no rules either", async () => {
    const { get } = mountCard(mac({ mode: "off", style: "auto", timeout_sec: 15 }));
    await flush();
    expect(get).not.toHaveBeenCalled();
    expect(dd("Clean up")).toHaveTextContent("Off");
  });

  it("the rules can't be read: the row still says Per app, without the count", async () => {
    act(() => setStateForTests({ host: { platform: "darwin" } as unknown as HostInfo }));
    vi.spyOn(api, "dictate").mockResolvedValue(mac({ mode: "on", style: "auto", timeout_sec: 15 }));
    vi.spyOn(api, "dictateActionStatus").mockRejectedValue(new Error("none"));
    vi.spyOn(api, "textModel").mockResolvedValue(tm);
    vi.spyOn(api, "tones").mockRejectedValue(new Error("502"));
    render(<DictationCard />);
    await flush();
    expect(dd("Clean up")).toHaveTextContent("On · Per appsample-7b-instruct · as spoken after 15 sTone per app");
  });
});

// ---------------------------------------------------------------- 73-4
const at = new Date(Date.now() - 60_000).toISOString();
const s = (o: object) => ({ at, ...o });
const T1 = dict({
  id: "smp-t1", app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 6.2,
  text: { spoken: "please find the contract attached", cleaned: "Please find the contract attached.", delivered: "cleaned" },
  steps: { transcribe: s({ status: "ok", sec: 1, model: "turbo" }), cleanup: s({ status: "ok", style: "formal", sec: 2.4, auto: true, tone: { source: "category", match: "email" } }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
const T2 = dict({
  id: "smp-t2", app: { id: "com.google.Chrome", name: "Google Chrome", site: "slack" },
  text: { spoken: "yeah sounds good see you at ten", cleaned: "yeah sounds good, see you at 10", delivered: "cleaned" },
  steps: { transcribe: s({ status: "ok", sec: 1, model: "turbo" }), cleanup: s({ status: "ok", style: "casual", sec: 1.9, auto: true, tone: { source: "site", match: "site:slack" } }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
const T5 = dict({
  id: "smp-t5", app: { id: "com.1password.1password", name: "1Password" },
  text: { spoken: "studio wifi notes", delivered: "spoken" },
  steps: { transcribe: s({ status: "ok", sec: 1, model: "turbo" }), cleanup: s({ status: "skipped", style: "off", reason: "tone:off", auto: true, tone: { source: "rule", match: "com.1password.1password" } }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});

function mountPage(items: Dictation[], cleanup: DictateInfo["cleanup"] = { mode: "on", style: "auto", timeout_sec: 15 }) {
  window.history.replaceState(null, "", "#/dictation");
  vi.spyOn(clip, "copyText").mockResolvedValue(true);
  vi.spyOn(api, "dictations").mockResolvedValue({ items, next_cursor: null, keep_history: true } as DictationList);
  vi.spyOn(api, "dictate").mockResolvedValue(mac(cleanup));
  act(() =>
    setStateForTests({
      host: { platform: "darwin" } as never,
      settings: { audio_retention_days: 7, dictation_history: true } as Settings,
      workers: null,
      health: null,
      live: "open",
    }),
  );
  return render(<DictationPage />);
}
const rowOf = (text: string) => [...document.querySelectorAll<HTMLElement>(".dk-it")].find((li) => li.textContent?.includes(text))!;
const openRow = (text: string) => fireEvent.click(rowOf(text).querySelector<HTMLButtonElement>(".dk-txt")!);
const strip = (li: HTMLElement, word: string) => [...li.querySelectorAll(".dk-steps:not(.long) .dk-st")].find((x) => x.querySelector("b")?.textContent === word) as HTMLElement;

describe("#73-4 the applied tone on the Dictation page", () => {
  it("the row strip: `Cleaned up  Formal · Mail`, `Casual · Slack (site)`; older takes unchanged", async () => {
    mountPage([T1, T2, D1]);
    await flush();
    expect(strip(rowOf("contract attached"), "Cleaned up")).toHaveTextContent("Cleaned upFormal · Mail");
    expect(strip(rowOf("see you at 10"), "Cleaned up")).toHaveTextContent("Cleaned upCasual · Slack (site)");
    expect(strip(rowOf("Hi Sara"), "Cleaned up")).toHaveTextContent("Cleaned uplight");
    expect(rowOf("Hi Sara").querySelector(".dk-mt")).toBeNull();
  });

  it("Off: a neutral `– Not cleaned  Off · 1Password`, the status stays Pasted", async () => {
    mountPage([T5]);
    await flush();
    const li = rowOf("studio wifi notes");
    const st = strip(li, "Not cleaned");
    expect(st).toHaveClass("dk-st", "off");
    expect(st).toHaveTextContent("–Not cleanedOff · 1Password");
    expect(st.querySelector(".dk-dash")).toHaveAttribute("aria-hidden", "true");
    expect(st.querySelector("svg")).toBeNull();
    expect(li.querySelector(".dk-stat .schip")).toHaveTextContent("Pasted");
    expect(li.querySelector(".dk-stat .schip")).toHaveClass("ok");
  });

  it("the opened take says why", async () => {
    mountPage([T1, T5]);
    await flush();
    openRow("contract attached");
    const long = rowOf("contract attached").querySelector(".dk-steps.long")!;
    expect(long).toHaveTextContent("Formal · Mail — built-in: Email · 2.4 s");
    openRow("studio wifi notes");
    const off = rowOf("studio wifi notes");
    expect(off.querySelector(".dk-steps.long")).toHaveTextContent("Off · 1Password — your rule — pasted as spoken");
    expect(off.querySelector(".dk-det")).toHaveTextContent("not cleaned — Off · 1Password (your rule)");
  });

  it("phone: the tone word joins the meta line after the app (shown only ≤700 px)", async () => {
    mountPage([T1]);
    await flush();
    const meta = rowOf("contract attached").querySelector(".dk-meta")!;
    expect([...meta.children].map((c) => c.textContent)).toEqual(["Mail", "Formal", "Mac", "Dictate", "6.2 s"]);
    expect(meta.children[1]).toHaveClass("dk-mt");
    const block = css.slice(css.indexOf("/* ===================== #73 TONE PER APP"));
    expect(block).toMatch(/\.dk-meta > \.dk-mt \{ display: none;/);
    expect(block.slice(block.indexOf("@media (max-width: 700px)"))).toMatch(/\.dk-meta > \.dk-mt \{ display: inline; \}/);
  });

  it("Re-run clean-up on a Per app take sends no style (the server re-resolves from the app); an older take keeps its style", async () => {
    const clean = vi.spyOn(api, "cleanupDictation").mockImplementation(async (id) => (id === T1.id ? T1 : D1));
    mountPage([T1, D1]);
    await flush();
    openRow("contract attached");
    fireEvent.click(within(rowOf("contract attached")).getByRole("button", { name: "Re-run clean-up" }));
    await flush();
    expect(clean).toHaveBeenLastCalledWith(T1.id, {});
    openRow("Hi Sara");
    fireEvent.click(within(rowOf("Hi Sara")).getByRole("button", { name: "Re-run clean-up" }));
    await flush();
    expect(clean).toHaveBeenLastCalledWith(D1.id, { style: "light" });
  });

  it("Re-transcribe with the app on Per app offers `Clean up again (Per app)` and sends style auto", async () => {
    const retx = vi.spyOn(api, "retranscribeDictation").mockResolvedValue(T1);
    mountPage([T1]);
    await flush();
    openRow("contract attached");
    fireEvent.click(within(rowOf("contract attached")).getByRole("button", { name: "Re-transcribe…" }));
    expect(screen.getByLabelText("Clean up again (Per app)")).toBeChecked();
    const go = within(rowOf("contract attached")).getAllByRole("button", { name: "Re-transcribe" }).find((b) => b.classList.contains("primary"))!;
    expect(go).toBeEnabled();
    fireEvent.click(go);
    await flush();
    expect(retx).toHaveBeenCalledWith(T1.id, expect.objectContaining({ cleanup: true, style: "auto" }));
  });

  it("W2: with the app's clean-up off, a take cleaned Per app still offers `Clean up again (Per app)` and sends auto", async () => {
    const retx = vi.spyOn(api, "retranscribeDictation").mockResolvedValue(T1);
    mountPage([T1], { mode: "off", style: "light", timeout_sec: 15 });
    await flush();
    openRow("contract attached");
    fireEvent.click(within(rowOf("contract attached")).getByRole("button", { name: "Re-transcribe…" }));
    expect(screen.getByLabelText("Clean up again (Per app)")).toBeChecked();
    const go = within(rowOf("contract attached")).getAllByRole("button", { name: "Re-transcribe" }).find((b) => b.classList.contains("primary"))!;
    fireEvent.click(go);
    await flush();
    expect(retx).toHaveBeenCalledWith(T1.id, expect.objectContaining({ cleanup: true, style: "auto" }));
  });
});
