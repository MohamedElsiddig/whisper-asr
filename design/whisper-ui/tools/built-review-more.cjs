/**
 * Second half of built-review.cjs: 56n4 (LM Studio token) and G2-S2 (Mac Dictation card, #55e + #58f).
 * Loaded by built-review.cjs; same rules (read-only, providers stubbed, [sample] data named in the captions).
 */
const { feature, states, wait } = require("./built-review.cjs");

/** A GET route that takes the live answer and patches its JSON (keeps the real card, changes one field). */
const patchLive = (fn) => ({ live: fn });

async function token(b) {
  const note = "System → Wording, LM Studio source. CURRENT = live app; NEW = this build against the same live API (no token saved); "
    + "APPROVED = changes/56n4-wording-token.js injected on the live page (sample token). Read-only: non-GET aborted, providers stubbed.";
  await feature(b, { key: "56n4-token", hash: "#/system?tab=text", sel: "#tmcard", title: "56n4 · LM Studio token", note, ready: "#tm-token",
    approved: [["56n4-wording-token.js", { state: "unset" }]] });
  const sn = "NEW build, desktop 2560, Text model card. The saved-token flag and the 401 are route-stubbed on the live answers ([sample]).";
  const SET = { "**/api/textmodel": patchLive((j) => ({ ...j, lmstudio_token_set: true })) };
  const REFUSED = { ...SET, "**/api/textmodel/models?source=lmstudio*": patchLive((j) => ({ ...j, models: [], auth: "refused",
    detail: "LM Studio refused the token — check it in LM Studio → Developer → Server Settings.", residency: { supported: null, loaded: null, model: null } })) };
  await states(b, { key: "56n4", hash: "#/system?tab=text", sel: "#tmcard", title: "56n4 · LM Studio token", note: sn, ready: "#tm-token", list: [
    { label: "Token saved: fixed mask, Save (disabled until typed) and Clear [sample]", stubs: SET },
    { label: "LM Studio refused the token (401): field + badge red [sample]", stubs: REFUSED },
    { label: "Not set (default, live)", stubs: {} },
    { label: "Typing a new token: Save enabled [sample]", stubs: SET, prep: async (p) => { await p.fill("#tm-token", "sample-token-value"); await wait(p, 200); } },
  ] });
}

// --------------------------------------------------------------------------------------------- G2-S2 · #55e + #58f
/** G2-S1's real `GET /api/dictate` shape on a Mac (host.py dictate_state); `cleanup` is the field the installers
 * will add (coordinator, 30 Oct) — [sample] values. No `input_monitoring` yet (the Mac app will add it). */
const DICT = (o = {}) => ({
  platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", build: "42", running: true, autostart: true,
  launch_at_login: true, toolchain: true,
  shortcuts: { dictate: "Ctrl+Alt+D", translate: "Ctrl+Alt+T" }, kde_ok: false, kde_settings: false,
  app_url: "http://127.0.0.1:9000", translate_target: "en", shortcut_mode: "toggle", hold_available: true, chords_owned: "app",
  listener: { state: "off", devices: 0, reason: "the Mac app registers its own shortcuts" },
  permissions: { microphone: "granted", accessibility: "denied", restart_needed: false },
  cleanup: { mode: "on", style: "light", timeout_sec: 15 },
  action: null, ...o,
});
const HOST = patchLive((j) => ({ ...j, platform: "darwin" }));
const dictStub = (d, extra = {}) => ({ "**/api/dictate": { json: d }, "**/api/host": HOST, ...extra });

async function dict(b) {
  const note = "System → This machine. CURRENT = live app (the Mac card renders nothing today); NEW = this build with /api/dictate stubbed to the "
    + "G2-S1 contract ([sample]: version, chords, permissions, clean-up) because the Mac installer API is not built yet; APPROVED = "
    + "changes/55e-mac-dictation-card.js + 58f-dictation-cleanup-line.js injected on the live page. Read-only, /Users masked.";
  await feature(b, { key: "g2s2-dict", hash: "#/system", sel: "#dict-card", title: "G2-S2 · Mac Dictation card (#55e + #58f)", note,
    ready: "#dict-card .kv", newStubs: dictStub(DICT()),
    approved: [["55e-mac-dictation-card.js", { state: "ready" }], ["58f-dictation-cleanup-line.js", { cleanup: "on", model: "lfm3-1.7b" }]] });
  const sn = "NEW build, desktop 2560, Dictation card on macOS. /api/dictate is stubbed with the G2-S1 contract ([sample]).";
  await states(b, { key: "g2s2", hash: "#/system", sel: "#dict-card", title: "G2-S2 · Mac Dictation card", note: sn, ready: "#dict-card .end .pill", list: [
    { label: "Not set up (Enable dictation) + What gets installed", stubs: dictStub(DICT({ installed: false, running: false, version: null, autostart: false, permissions: null, cleanup: null })),
      prep: async (p) => { await p.getByRole("button", { name: "What gets installed" }).click(); await wait(p, 200); } },
    { label: "Ready · permissions allowed, restart needed · Clean up off (default)", stubs: dictStub(DICT({ permissions: { microphone: "granted", accessibility: "granted", restart_needed: true }, cleanup: { mode: "off", style: "light", timeout_sec: 15 } })) },
    { label: "Clean up on, but Wording has no text model", stubs: dictStub(DICT(), { "**/api/textmodel": patchLive((j) => ({ ...j, source: "lmstudio", model: "" })) }) },
    { label: "Clean up on, Wording uses a cloud model (not used for dictation)", stubs: dictStub(DICT(), { "**/api/textmodel": patchLive((j) => ({ ...j, source: "cloud" })) }) },
    { label: "Single key (Right ⌘): Input Monitoring Unknown until the app reports it", stubs: dictStub(DICT({ shortcut_mode: "hold", shortcuts: { dictate: "RightMeta", translate: "Ctrl+Alt+T" }, permissions: { microphone: "granted", accessibility: "granted", restart_needed: false } })) },
    { label: "Installing… (live steps)", stubs: dictStub(DICT({ installed: false, running: false, action: { id: "a1", action: "dictate_enable", status: "running", error: null,
      steps: [{ key: "toolchain", label: "Command Line Tools", status: "done" }, { key: "build", label: "Build", status: "done" }, { key: "app", label: "Whisper Dictate app", status: "running" },
        { key: "shortcuts", label: "Shortcuts", status: "pending" }, { key: "autostart", label: "Launch at login", status: "pending" }, { key: "start", label: "Start", status: "pending" }, { key: "permission", label: "Permissions", status: "pending" }] } })),
      prep: async (p) => { await wait(p, 300); } },
  ] });
}

module.exports = { token, dict };
