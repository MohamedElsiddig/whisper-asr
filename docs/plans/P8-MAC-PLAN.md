# P8 Mac parity plan (architect, 2026-10-29)

> **Purpose:** Plan for macOS dictation parity with Linux. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Plan only. Nothing here is built. Owner said "start the swift app and fill all missing features": make this Mac do
what the Linux laptop does. Reference behaviour is `dictate/linux/*` (core: `dictate_core.py`), the host side is
`worker/host-helper.sh` + `worker/dictate-install.sh`, the API is `/api/dictate` (`app/src/whisper_app/dictate_api.py`,
`host.py`), the card is `web/src/components/DictationCard.tsx`.

## Facts checked on this Mac today (read-only)

| Fact | Evidence |
|---|---|
| Toolchain: Apple Swift 6.4, CLT only (`/Library/Developer/CommandLineTools`), `codesign`, `plutil` in `/usr/bin` | `swiftc --version`, `xcode-select -p` |
| CLT ships `Testing.framework` (Swift Testing) and the Observation/Swift macro plugins | `CommandLineTools/Library/Developer/Frameworks`, `usr/lib/swift/host/plugins` |
| Host: Apple M5 Max, 36 GB unified, macOS 27.2 | `sysctl`, `sw_vers` |
| Native worker `/health` (token-gated) **does** publish `text_model`: `band:"room"`, `mem_kind:"unified"`, `context_options:[]`, `download_supported:false`, `n_ctx:16384` | live `GET :9001/health` |
| …but `supported:false`: **`mlx_lm` is not installed in `~/whisper-env`** (`ModuleNotFoundError`), so Built-in is *not* usable on this Mac (HANDOFF's "Built-in stays available on the Mac" is true only for the block, not the runtime) | same, `runtime.error` |
| The native row is still `mlx-community/Qwen2.5-3B-Instruct-4bit`, not a #47 registry key (`3.5-2b` …) | same |
| `~/whisper-env`: Python 3.14.7, mlx 0.32.4, mlx-whisper 0.4.3, huggingface_hub 2.2.0 | `pip list` |
| LM Studio is installed with MLX + GGUF models (LFM3, gemma-4-26B MLX, gpt-oss-20b) | `~/.lmstudio/models` |
| Host helper runs (`host-helper.sh run`, pid parent 1) and publishes `platform:"darwin"`; `dictate.json` is the Linux shape with everything false | `run/helper/*.json` |
| **The helper is not reboot-proof on the Mac**: `scripts/install-helper-service.sh` writes a systemd unit or an XDG autostart file, neither of which macOS reads | script, `~/Library/LaunchAgents` has no whisper entry |
| `/api/dictate` returns `platform`, the card renders `null` unless `platform === "linux"` (`DictationCard.tsx:582`) | code |
| Dictation auth is `Authorization: Bearer <PASSWORD>`; the app accepts Basic or Bearer (`auth.py:207`) — use Bearer, as Linux does | code |
| `make dictate` does not exist; `dictate/mac/` does not exist | Makefile, tree |

---

## G1 — Whisper Dictate, native Swift menu-bar app (`dictate/mac/`)

**Exists:** nothing on the Mac. Reference: `dictate/linux/` (config, chord grammar, state machine, 26 translate
targets, silence auto-stop, bubble/pill states #42/#45, hold/toggle C1/C2, `--self-test`).

**Contract to build against**
- App API (unchanged): `POST /v1/audio/transcriptions` and `/v1/audio/translations` (multipart: `file`, `model`,
  `response_format=json`, `language` unless auto, `prompt`), `GET /api/vocabulary` (prompt), `POST /v1/text/translate
  {text, target, source?}` for non-English targets, `GET /health` for "app unreachable". Header `Authorization: Bearer`
  only when `PASSWORD` is set. Timeouts as Linux: 180 s request, 10 s vocabulary, 5 s health.
- Config `~/.config/whisper-asr/dictate.conf` (same path, 0600, refuse group/world-readable, shell-quoted `KEY=value`,
  unknown keys preserved on save):
  - **Same meaning on both:** `APP_URL PASSWORD MODEL LANGUAGE MAX_SECONDS TRANSLATE_TARGET AUTO_STOP_SILENCE
    SILENCE_SEC SILENCE_RMS SHOW_MIC_BUBBLE` (defaults identical to `DEFAULTS` in `dictate_core.py`).
  - **Linux-only, preserved untouched on the Mac:** `PASTE_PORTAL PASTE_CHORD`.
  - **New, Mac-only (per machine):** `MIC_DEVICE` (CoreAudio device UID; empty = system default),
    `RESTORE_CLIPBOARD` (`on`/`off`, default on). Documented in a new `dictate/mac/dictate.conf.example`.
- State files (same paths as Linux so the helper code stays parallel): `~/.local/state/whisper-asr/shortcuts.json`
  `{mode, requested, chords, hold_available, written_at}` (written by the installer **and, on the Mac, by the app
  itself** — Settings → Shortcuts and the menu's Shortcut Mode, same shape, 0600, atomic; owner 29 Oct, option A. The
  installer merges into an existing file instead of replacing it; the app watches it),
  `~/.local/state/whisper-asr/dictate.log`, and a new `~/.local/state/whisper-asr/permissions.json`
  `{microphone, accessibility, at, pid}` (`granted|denied|not_determined`, written by the app).
- Single instance: Unix socket in `$TMPDIR/whisper-asr/dictate.sock`; verbs `--toggle --translate --settings --quit
  --status` (the helper and `--self-test` use them; hotkeys do not need them).
- Chords: same grammar as Linux (`Meta Ctrl Alt Shift` + key; F1–F24/Print/Pause/ScrollLock solo). **Meta = ⌘,
  Alt = ⌥** on the Mac; displayed with glyphs. Darwin-only refusal: chords whose modifiers are only ⌥ or ⌥⇧
  (macOS 15+ silently refuses those in `RegisterEventHotKey`). The refusal lives in `host.py valid_chord` behind a
  platform flag, in the Mac installer, and in the Swift parser (three copies, same as Linux today).

**Mechanisms**
- Hotkeys: Carbon `RegisterEventHotKey` + `kEventHotKeyPressed`/`kEventHotKeyReleased`. That gives **press and
  release without Accessibility or Input Monitoring**, so hold-to-talk is always available (`hold_available: true`);
  no `CGEventTap`. Latch/repeat rules ported from C1/C2 (every terminal state settles to idle on the next press).
- Audio: `AVAudioEngine` input tap → `AVAudioConverter` to 16 kHz mono s16 → WAV in memory; device chosen via
  `kAudioOutputUnitProperty_CurrentDevice` from the CoreAudio device list (picker in the menu and Settings; device
  hot-plug falls back to default with a pill message). RMS silence detection = Linux algorithm, same keys.
- Paste: write text to `NSPasteboard`, post ⌘V with `CGEvent` (needs **Accessibility**; preflight
  `AXIsProcessTrusted` + `CGPreflightPostEventAccess`), restore the previous pasteboard items after ~400 ms only if
  `changeCount` is still ours. Without Accessibility: clipboard-only + pill "Copied — press ⌘V" (Linux parity).
- UI: `NSStatusItem` (SF Symbols, template) + menu; bubble/pill in a non-activating `NSPanel`
  (`.nonactivatingPanel`, floating level, all Spaces) so focus never leaves the target app; Settings window in
  SwiftUI without `#Preview` (S0 confirms the macro plugins work with plain `swiftc`).
- Notifications: `UNUserNotificationCenter` for errors only when the pill is off (owner decision 8).
- Bundle: `~/Applications/Whisper Dictate.app`, `LSUIElement`, `NSMicrophoneUsageDescription`, bundle id
  `local.whisper-asr.dictate`, ad-hoc `codesign -s - --options runtime`. Build output `dictate/mac/build.noindex/`
  (git-ignored; `.noindex` keeps Spotlight from listing the build copies). **Always launched through LaunchServices (`open -b …`) or launchd, never as a child of a shell**:
  otherwise TCC attributes the microphone/Accessibility prompts to Terminal or the helper.

**Stages**

| Stage | Scope | Files | Tests | Effort |
|---|---|---|---|---|
| **G1-S0 spike** | Prove the toolchain: menu-bar app + SwiftUI window built by `swiftc` alone; ad-hoc sign; Carbon press/release logged for a chord; 16 kHz capture from a picked device; ⌘V into TextEdit with Accessibility; **does the Accessibility/Mic grant survive a rebuild with the same bundle id?** (record result); `UNUserNotificationCenter` from an ad-hoc bundle; `swift test` with Swift Testing from CLT (fallback: plain `swiftc` test runner). Throwaway under `dictate/mac/spike/`, results appended here. | spike only | manual, recorded | S |
| **G1-S1 core** | Pure-Foundation module `DictateCore`: config read/write (0600, quoting, unknown keys kept), chord grammar + darwin rule, translate-target table, WAV writer, RMS/silence detector, multipart builder, API client over an injectable transport, the take state machine (states from #42/#45 + the hold settle rule). | `dictate/mac/Sources/DictateCore/*.swift` | Swift Testing (or `swiftc` runner) via `make dictate-test`; **shared vectors** `dictate/testdata/{conf,chords}.json` read by both this suite and a new Python test in `dictate/linux/` so the two parsers cannot drift | M |
| **G1-S2 devices** | Recorder (AVAudioEngine + device picker), Carbon hotkeys toggle/hold, paste + clipboard restore, permission preflight/prompt and `permissions.json`. | `Sources/WhisperDictate/{Recorder,Hotkeys,Paster,Permissions}.swift` | `--self-test` (no mic/keys: fake recorder, fake hotkey events, fake pasteboard, an in-process `NWListener` fake app answering the 4 routes; mirrors Linux's 82 checks); manual real-device script in README | M |
| **G1-S3 UI** | Status item + menu, bubble/pill panel and its states, Settings window (all config keys + mic picker + mode), first-run permissions sheet. **After ui-ux-designer approval.** | `Sources/WhisperDictate/{StatusItem,Pill,Bubble,Settings,Onboarding}.swift` | self-test drives every pill state; screenshots via `screencapture` of the real app at 2× for the design review (light/dark) | L |
| **G1-S4 packaging** | `make dictate` (build + sign into `dictate/mac/build.noindex/`), `make dictate-test`, Info.plist, single-instance socket + verbs, `--status` JSON, `--version`, README. | `Makefile`, `dictate/mac/{build.sh,Info.plist,README.md,dictate.conf.example}`, `.gitignore` | build smoke in `test_dictate_install_mac.sh` (stubbed swiftc) + one real build | S |

---

## G2 — Dictation card on macOS (System → This machine)

**Exists:** the helper's allowlist and step loop, `/api/dictate` + actions, `host.py DICTATE_STEPS`, the Linux card.
`detect` already reports `darwin`. Missing: a macOS installer, platform-specific step lists, the card's Mac variant,
a reboot-proof helper.

**Contract** (additive, `docs/API-CONTRACT.md` updated in the same stage):
- Helper chooses the installer by platform: `worker/dictate-install-mac.sh` on Darwin (same CLI:
  `step <mode> <step> | status | start | stop | layout`; same env hooks pattern: `DICTATE_SWIFTC`, `DICTATE_CODESIGN`,
  `DICTATE_LAUNCHCTL`, `DICTATE_OPEN`, `DICTATE_APPS_DIR`). The 2 000-line Linux script is not touched.
- Mac step lists (helper `steps_for` and `host.py DICTATE_STEPS` become platform-keyed):
  `dictate_enable`: `toolchain build app shortcuts autostart start permission` ·
  `dictate_turn_off`: `stop shortcuts autostart` · `dictate_uninstall`: `stop app shortcuts autostart settings` ·
  `dictate_shortcuts`: `shortcuts` · `dictate_autostart`: `autostart` · `dictate_open`: `open_app` ·
  `dictate_open_settings`: `open` (opens System Settings → Privacy & Security at the missing pane, not KDE).
  `build` is skipped when the installed app's recorded source hash matches (protects TCC grants, see risks).
- Autostart = `~/Library/LaunchAgents/local.whisper-asr.dictate.plist` (`/usr/bin/open -b local.whisper-asr.dictate`,
  `RunAtLoad`, `LimitLoadToSessionType Aqua`), `launchctl bootstrap/bootout gui/$UID`.
- `status` JSON = the Linux shape plus `permissions {microphone, accessibility}` (from `permissions.json`, only when
  its `pid` is the running app). On Darwin: `kde_ok:false`, `kde_settings:false`, `hold_available:true`,
  `chords_owned:"app"` while running (new enum value; `host.py CHORD_OWNERS` + card), `listener` reported `off`.
- `GET /api/dictate` adds `permissions` (null on Linux). `POST /api/dictate/actions` unchanged; `valid_chord` gets
  the darwin ⌥-only refusal when `platform == "darwin"`.
- **Helper reboot-proofing (G2-S0):** `scripts/install-helper-service.sh` gains a Darwin branch writing
  `~/Library/LaunchAgents/local.whisper-asr.helper.plist` (today's helper dies on reboot, so the card would be dead).

| Stage | Scope | Files | Tests | Effort |
|---|---|---|---|---|
| **G2-S0** | Helper LaunchAgent on Darwin (+ `--status/--stop/--remove`). | `scripts/install-helper-service.sh` | extend its test with a stubbed `launchctl` (runs in Docker) | S |
| **G2-S1** | `dictate-install-mac.sh` (all steps + status), helper platform switch, `host.py` platform step lists, `permissions`, chord rule. | `worker/dictate-install-mac.sh` (new), `worker/host-helper.sh`, `app/src/whisper_app/{host.py,dictate_api.py}`, `docs/API-CONTRACT.md` | new `worker/test_dictate_install_mac.sh` (every tool stubbed, temp `HOME`; runs in Docker like the Linux one), `worker/test_host_helper.sh` darwin cases, app `test_dictate_api`/`test_host` darwin cases | M |
| **G2-S2** | Card Mac variant: no KDE copy, ⌘⌥⌃⇧ glyph recorder, mode always offered, permissions rows with `Open Privacy settings`, toolchain-missing state (`xcode-select --install` printed, never run). **After ui-ux-designer approval.** | `web/src/components/DictationCard.tsx`, `web/src/api/types.ts`, styles | vitest for every darwin state; Playwright captures through `design/whisper-ui/tools/run.sh` with a stubbed `/api/dictate` | M |

---

## G3 — Built-in text model and #49 custom models on the Mac worker

| Option | What it takes | Numbers (estimates until G3-S0 measures them) | Risks |
|---|---|---|---|
| **(a) mlx-lm in the worker env** | `pip install mlx-lm` (pulls `transformers`, `jinja2`, `protobuf`, `sentencepiece`; ~150–300 MB) into the env; native worker gains a download route (`huggingface_hub.snapshot_download`, already installed), unload/remove routes, an MLX registry mapping #47 keys to `mlx-community/*-4bit` repos; #49 custom becomes **MLX repos (safetensors)**, not GGUF (mlx-lm's GGUF loading is partial), arch gate = mlx-lm's `models/` list. | Metal: a 2B 4-bit decodes on the order of 150+ tok/s, prefill thousands tok/s; RAM ~2 GB for 2B. Fastest local option. | **Host install** — breaks "never install on the host" unless done in the app-owned `.worker-env` (`make setup-worker`, P3.7-approved) instead of `~/whisper-env`; Python 3.14 wheel availability for `sentencepiece`/`tokenizers`; #49 UI/contract diverges (no GGUF on Mac); ~L effort. |
| **(b) llama.cpp CPU in the app container** | CPU build of `llama-cpp-python` in a sidecar image, reuse `worker/cuda/textmodels.py` + `textcustom.py`. | Docker on macOS has no Metal: CPU only inside the Linux VM; a 2B Q4_K_M at roughly 20–60 tok/s decode and a few hundred tok/s prefill → a 4K-token clean-up batch ~15–40 s; VM RAM must grow by ~3 GB. | Slower than LM Studio on the same machine by ~5–10×; a second copy of the GGUF stack to keep in step; Docker VM memory pressure next to Whisper. **Rejected.** |
| **(c) Mac stays on LM Studio / Ollama** | Nothing new: #54 already loads/unloads LM Studio models around a run; LM Studio runs MLX on Metal and has its own model browser (≈ #49 on the Mac). The card states Built-in is not set up on this Mac and points at LM Studio. | Same Metal speed as (a); zero install. | Built-in/custom rows stay empty on the Mac (parity in capability, not in UI); depends on LM Studio ≥ 0.4.0 (already true). |

**Recommendation: (c) now, (a) only on the owner's word and only into `.worker-env`.** The Mac already has a
faster-than-Docker local text model with managed residency; (a) is the only way to show Built-in rows on the Mac but
costs a host install and a second #49 flavour.

| Stage | Scope | Effort |
|---|---|---|
| **G3-S0 measure** | No installs: time a clean-up and a translation through LM Studio (MLX engine) on a real ~10 min transcript; time the same model as GGUF on CPU in a throwaway `llama.cpp` container (Docker only). Record tok/s, wall time, peak RAM here. | S |
| **G3-S1 (c)** | Native worker's Built-in row honest about why: `reason` = `mlx-lm is not installed on this Mac`; the Wording card shows `Use LM Studio` (copy reused from #37c/#48c); `custom.supported:false` already renders "managed elsewhere". Verify the existing card path, add tests only where the copy changes. | S |
| **G3-S2 (a), only if approved** | `make setup-worker WITH_TEXT=1` adds mlx-lm to `.worker-env`; worker: MLX registry rows keyed like #47, `POST /text/download` (+cancel), `DELETE /text/model`, `POST /text/unload`, `models[].can_remove`; custom MLX repos (inspect/add/remove, caps as #49). App passthroughs exist already. | L |

## G5 — Unload / Remove for the Mac built-in

Follows G3. Under (c): nothing to build — LM Studio residency (#54) unloads after each run and #48c's `Managed by LM
Studio — remove it there.` is the approved Remove story; verify `POST /api/textmodel/builtin/unload` and `DELETE
/api/textmodel/builtin/model` answer the "managed elsewhere" 409 against the native worker (S). Under (a): the routes
are part of G3-S2 (+M).

## G4 — #53 dashboard for the native worker

The native worker serves only `GET /health` on `127.0.0.1:9001` (loopback, token-gated), has no job history and no
stats store; #53 was built for a remote GPU box whose console lives elsewhere. On this Mac the console's System page
(KPI cards, runtime line, Models, resident pill) already shows the same numbers. **Recommendation: no dashboard on
the native worker; record the decision.** If wanted later: a ring buffer of finished jobs + `/api/stats` in the
`#53` shape + the shared `worker/cuda/static/` page (M).

## G6 — native worker verification on the real Mac

Done read-only today: the live block (table above). Still owed:
1. `~/whisper-env/bin/python -I -B -m unittest discover -s worker` (main session running it now).
2. `POST /text/context {"n_ctx": 8192}` → fresh block with `n_ctx 8192`, then back to 16384; a bad value → 400;
   the app's `PUT /api/textmodel` context push stores it (`context_pending` false). Through the app, not by hand on
   the worker, in a quiet moment.
3. With `supported:false`: Wording card on the Mac at 2560 and 390 shows the honest state (captures), and a
   clean-up with Built-in selected fails with the named reason, not a generic error.
4. Fix or record: the native row id is still Qwen2.5-3B, not a #47 key; `PUT /api/textmodel` must accept it on the
   Mac (test exists? add one).

---

## Risks and trade-offs

- **TCC + ad-hoc signing.** An ad-hoc signature's designated requirement is the cdhash, so every rebuild is a "new"
  app to TCC: Accessibility shows a stale ticked entry that no longer works, and the mic prompt can return. Mitigate:
  stable bundle id, install path fixed, **rebuild only when the source hash changes**, and the card detects
  `accessibility: denied` after an upgrade and says "turn it off and on again in Privacy & Security". Real fix is a
  stable signing identity (decision 2). S0 measures the actual behaviour on macOS 27.
- **Input Monitoring avoided** by Carbon hotkeys; the cost is the macOS 15+ ⌥-only refusal and that a chord already
  owned by the system (⌃⌘D Look Up, ⌥⌘D Dock) silently never fires — the app must report `RegisterEventHotKey`'s
  status per chord into `shortcuts.json`/status, so the card never claims a dead key works.
- **Paste needs Accessibility** (and Post-Event access on recent macOS); secure input fields (passwords, some
  terminals with Secure Keyboard Entry) swallow ⌘V — clipboard fallback + pill message.
- **Launch attribution:** launching the binary from the helper shell would bill TCC to the helper/Terminal. Only
  `open -b` / launchd.
- **No sandbox** (not needed, not App Store); hardened runtime on, no entitlements except `audio-input`.
- **Helper editing rule** (HANDOFF C2): restart the helper after changing `host-helper.sh`/installer scripts.
- **Native build is a host action** (swiftc from existing CLT, nothing installed) — same exception class as the
  native worker; all script/API/web tests stay in Docker.
- **Rejected:** a Python/PyObjC port of the Linux app (needs a host install), `CGEventTap` hotkeys (needs Input
  Monitoring for no gain), SwiftPM-only packaging (fine for tests, but the `.app` bundle is assembled by
  `build.sh` either way), llama.cpp-in-Docker for G3.

## What needs UI design (ui-ux-designer, `design/whisper-ui/` pattern, decisions #55)

1. Menu-bar icon states + menu (mic picker, mode, translate target, Settings, Quit).
2. Bubble and pill on macOS: #42's 8 states + #45 + hold, plus `no-accessibility` (copied, press ⌘V) and
   `mic-unavailable`; position, Spaces, full-screen apps.
3. Settings window (General: app address, password, Test; Dictation: model, language, translate target, auto-stop,
   silence, max seconds, mic, bubble; Shortcuts: two recorders + mode; Permissions).
4. First-run permissions sheet (Microphone, Accessibility; why, Open System Settings, re-check).
5. Dictation card, macOS variant: not installed, toolchain missing, installing steps, permissions needed, ready,
   turned off, error/Retry, remove dialog.
6. Wording card Mac state for Built-in under (c) (mostly reused copy; capture only).
Captures of the native app are real `screencapture` shots at 2×, light/dark; the card follows the usual
2560×1440 / 390×844 CURRENT vs NEW.

## Order and effort

G6 (S, now) → G2-S0 helper LaunchAgent (S) → G1-S0 spike (S) → G3-S0 measure (S, parallel) → design #55
(designer, screens 1–5) → G1-S1 core (M) → G1-S2 devices (M) → G1-S4 packaging (S) → G2-S1 installer/API (M) →
G1-S3 app UI (L) → G2-S2 card (M) → G3-S1 + G5 verify (S) → owner test → close P8. G4: decision only.
Each stage: implementer → qa-engineer → code-reviewer → commit → redeploy (app rebuild; reinstall Dictate via the card).

## Owner decisions (recommendation first)

> **Owner, 29 Oct: all ten approved as recommended** — LM Studio for the Mac text model (G3 option c, no host install), ad-hoc signing, LaunchAgent autostart written by the helper, ⌃⌥D / ⌃⌥T, password in `dictate.conf` (0600), no native-worker dashboard (G4), `~/Applications`, pill first (system notifications only for errors with the pill off), restore clipboard on, helper LaunchAgent (G2-S0) yes. Design #55: 55a (Voice bars icon + menu), 55b, 55d, 55e approved; 55c Settings redesign pending.

1. **G3 text model on the Mac:** (c) LM Studio, no Built-in rows — *recommended*; (a) mlx-lm into `.worker-env`
   later; (b) rejected.
2. **Signing:** ad-hoc + rebuild-only-on-change — *recommended for now*; or create a local self-signed code-signing
   certificate in the login keychain once (grants survive rebuilds; a host keychain change).
3. **Autostart:** helper-written LaunchAgent — *recommended* (testable, mirrors Linux autostart file); or
   `SMAppService` login item from inside the app.
4. **Default chords:** ⌃⌥D dictate / ⌃⌥T translate — *recommended* (⌃⌘D is Look Up, ⌥⌘D is the Dock; clashes with
   VoiceOver keys only while VoiceOver is on). Storage keeps the Linux grammar with Meta = ⌘.
5. **Password:** stays in `dictate.conf` 0600 — *recommended* (Keychain ACLs re-prompt on every ad-hoc rebuild).
6. **G4:** no dashboard on the native worker; the console covers it — *recommended*.
7. **Install location:** `~/Applications` (no admin) — *recommended*.
8. **Notifications:** pill first; system notifications only for errors while the pill is off — *recommended*.
9. **Clipboard restore** on by default (`RESTORE_CLIPBOARD=on`) — *recommended*.
10. **Helper on the Mac survives a reboot** via a LaunchAgent (G2-S0) — *recommended yes*.
