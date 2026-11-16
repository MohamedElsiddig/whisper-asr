# Whisper Dictate for macOS — source tree (P8 G1)

`docs/P8-MAC-PLAN.md` is the plan; design #55 in `design/whisper-ui/decisions.md` is the approved UI. G1-S4 packages
this tree as the real `Whisper Dictate.app` (`make dictate`, `make dictate-install`); until the owner swaps it in
(below), the menu-bar app in use is still the spike (`spike/`, built by `spike/build.sh` into `build.noindex/Whisper Dictate.app`).

| Path | What |
|---|---|
| `Sources/DictateCore/` | **G1-S1, done.** Pure Foundation, Swift 6 language mode (strict concurrency), no AppKit: `dictate.conf` (same format as Linux), chords, translate targets, WAV + level meter + silence auto-stop, HTTP client for the app, the take state machine (`TakeCoordinator`) with injectable recorder / paster / clock / transport, `shortcuts.json` reader, log. |
| `Sources/DictateDevices/` | **G1-S2, done.** The real devices behind the core's protocols, Swift 6 (no Swift 5 islands): `AudioRecorder` (AVAudioEngine → 16 kHz mono s16, `MIC_DEVICE` with fallback to the default, virtual/aggregate inputs hidden from the picker, levels + ~100 ms tick to the take), `Paster` (⌘V via CGEvent, clipboard restore after 400 ms, `.copied` without access), `HotKeyCenter` (Carbon press + release from `shortcuts.json`, per-chord status, esc only while listening), `PermissionMonitor` (+ AccessWatch "Restart to finish", `permissions.json`), `FileChangeWatcher`, `DeviceSession` (all of it wired to one `TakeCoordinator`). |
| `Sources/DictateTestSupport/` | `FakeApp`: an in-process fake of the app on 127.0.0.1 (Network.framework), and `DeviceFakes` (capture, devices, TCC probe, pasteboard, ⌘V poster, hot-key backend). Used by the tests and by `--self-test`. |
| `Sources/DictateUI/` | **G1-S3.** The windows' logic, headless (Foundation + Observation, no AppKit/SwiftUI): pill copy per take state (`PillContent`, the Linux `pill_model` with ⌘V + the Mac states), menu items (`MenuContent`) and the seven icon states (`StatusIconKind`), Settings' status header + the 55d permission rows (`StatusHeader`, `PermissionsContent`), the shortcut recorder rules (`ShortcutCapture`), `SettingsModel` (every field → `dictate.conf` through DictateCore, apply at once), `ConnectionMonitor` (`/api/health`), and the observable `DictateModel` every window reads. |
| `Sources/WhisperDictate/` | The app: entry point + headless flags (`--self-test`, `--list-devices`, `--permissions`, `--record-test <seconds>`, `--version`, `--render-icons`, `--render-ui`, `--render-p58`, `--render-p76`, `--render-app-icon`), single-instance guard, `AppDelegate` (one `DeviceSession` → `DictateModel`; the take followed through `take.observe`), **G1-S3:** `StatusMenu.swift` (#55a menu), `Icons.swift` (the seven Voice-bars template icons), `Pill.swift` (#55b pill + mic bubble panel), `Settings.swift` (#55c D1 + the #58a Clean up page), `Onboarding.swift` (#55d first-run window), `Components.swift`, `Theme.swift` (tokens), `RenderUI.swift` (offscreen captures), `AppIcon.swift` (also compiled into the helper launcher's icon). |
| `Sources/DictateDevices/SingleInstance.swift` | **G1-S4.** `InstanceLock` (flock on `~/.local/state/whisper-asr/dictate.lock`) + older-instance check; the relaunch handoff (`--relaunched-from <pid>`). |
| `build.sh` | **G1-S4.** Builds and signs `build.noindex/app/Whisper Dictate.app` (`make dictate`). All Mac build output lives in `build.noindex/`: Spotlight never indexes a folder ending in `.noindex`, so the build copies never show up next to the installed apps (`.metadata_never_index` is ignored by current macOS). |
| `install.sh`, `test_install.sh`, `test_install_review.sh`, `test_build.sh` | **G1-S4.** Atomic copy to `~/Applications` (`make dictate-install`) and the tests of install.sh and of build.sh's skip logic (stand-in bundles / stubbed swiftc in temp dirs). |
| `Tests/DictateCoreTests/`, `Tests/DictateDevicesTests/`, `Tests/DictateUITests/` | Swift Testing suites (no microphone, hot key, pasteboard, display or TCC prompt; network only to 127.0.0.1). |
| `test.sh` | Builds the six modules with the Command Line Tools' `swiftc` (macOS 27 target, like the app), runs both suites and `WhisperDictate --self-test`. |
| `dictate.conf.example` | The Mac config, documenting the Mac-only keys. |
| `spike/` | G1-S0 spike (throwaway, owner-tested; its build is `build.noindex/Whisper Dictate.app`). Never changed or rebuilt by S1–S4. |
| `../testdata/` | Shared vectors: `conf.json`, `chords.json` and the round-trip files, read by this suite and by `dictate/linux/test_shared_vectors.py`. |

## Tests

```sh
make dictate-test                         # Swift suites + --self-test + install test (host swiftc, nothing installed) + Linux vectors in Docker
dictate/mac/test.sh                       # Swift only (~60 s incl. build): 151 core + 118 device + 80 UI tests, 91 self-test checks
dictate/mac/build.noindex/test/WhisperDictate --render-ui design/whisper-ui/review-out/p55-built   # the windows offscreen, light + dark
dictate/mac/test_install.sh               # install.sh against a temp Applications dir (stand-in bundles, no build)
dictate/mac/test_install_review.sh        # install.sh signing guard, install lock, swap rollback
dictate/mac/test_build.sh                 # build.sh skip logic with a stubbed swiftc (temp copy of the tree)
dictate/mac/test.sh --filter TakeTests    # one suite (no self-test)
dictate/mac/build.noindex/test/WhisperDictate --self-test     # the device self-test alone
REGEN=1 dictate/mac/test.sh               # rewrite ../testdata/conf-mac-saved.conf (review the diff)
```

Swift Testing works with plain `swiftc` from the CLT: `-F <CLT>/Library/Developer/Frameworks -framework Testing`,
`-plugin-path <CLT>/usr/lib/swift/host/plugins/testing` (the `@Test`/`#expect` macros), rpaths to that frameworks
dir and to `<CLT>/Library/Developer/usr/lib` (`lib_TestingInterop.dylib`), and a `main.swift` that calls
`Testing.__swiftPMEntryPoint()`. `#expect` cannot call a mutating method — bind the result first.

## Another server (P8.1 item 6, S5a core logic; views come with the UI stage)

`APP_URL` may be another machine. The logic is headless and tested: `DictateCore` has `ServerURL` (origin + the plain-http
rules, vectors `../testdata/server_url_policy.json`), `TLS` (DER → SPKI SHA-256 walker, vectors `../testdata/tls_pins.json`, and
`TrustStore`: trust on first use, pin per origin, a changed key is a hard stop), `Credentials` (`SecretStore`, the login
`KeychainStore`, service `local.whisper-asr.dictate.server`, account = origin), `ServerState` (`GET /v1/dictate/state`, the
`/api` fallback on 404/405), `Pairing` (`POST/DELETE /v1/dictate/pair`); `DictateUI` has `ServerSettings` (address, sign-in
states, certificate row and windows' content), `ServerTestRunner` (Test's five ordered checks), `ServerStatus` (menu / chip /
pill words) and the 401 stop-polling in `ConnectionMonitor`. `dictate.conf` gains `AUTH`, `TLS_PIN` and `ALLOW_PLAIN_PASSWORD`
(written only when set). The Keychain tests use a throwaway keychain file (`DictateTestSupport/TempKeychain.swift`), never the
login keychain.

## Use with another server

First run on a Mac with no `dictate.conf`: Server URL → Pair code (console → API keys → **Pair Whisper Dictate**) →
compare the certificate fingerprint → Test. The server address, the API key (login Keychain) and the certificate pin
are per Mac; the same app works against the local Docker app or a GPU laptop (`http://gpu-laptop.local:8010`).
Paired clients report `mac/<CFBundleShortVersionString>` (read from the bundle; `build.sh` `VERSION`, now 0.2.0).
`Info.plist` carries `NSLocalNetworkUsageDescription`, so macOS asks once for Local Network access.

## Install on another Mac (zip)

```sh
make dictate-zip        # dictate/mac/zip.sh → dist/Whisper-Dictate-<version>-<build>.zip + .sha256 (dist/ is git-ignored)
```

Runs `build.sh`, **refuses an ad-hoc signature** (macOS would forget Microphone, Accessibility and Input Monitoring at
every update; `DICTATE_ALLOW_ADHOC=1` for a throwaway test zip), checks `codesign --verify --strict`, then
`ditto -c -k --keepParent --sequesterRsrc`. The zip holds `Whisper Dictate.app` (signed "Whisper Dictate Local",
hardened runtime) and `Read me first.txt` (`Read-me-first.txt` here); no config, key or URL. Requires Apple silicon and
macOS 27.

- **Gatekeeper, honestly:** not notarized (no Apple Developer ID). A downloaded copy (browser, AirDrop, Mail) is
  quarantined: open once, then System Settings → Privacy & Security → **Open Anyway** + an admin password; repeats for
  each downloaded update. Copied by USB or `scp` it usually has no quarantine flag.
- **Updates:** quit, replace the app; settings, key and pin stay. Permissions stay only while every build is signed with
  the same certificate: keep an offline `.p12` backup of its key (never in the repo).

## Config (`~/.config/whisper-asr/dictate.conf`, mode 0600)

One format on both platforms. Shared keys keep the Linux meaning and spelling (`MODEL LANGUAGE TRANSLATE_TARGET
AUTO_STOP_SILENCE SILENCE_SEC SILENCE_RMS MAX_SECONDS SHOW_MIC_BUBBLE`, the GS-5 clean-up keys `CLEANUP`
(off · on · translate-only, default off) `CLEANUP_STYLE` (light · standard · formal, default light)
`CLEANUP_TIMEOUT_SEC` (3–120, default 15) — bad values fall back to the default, vectors in
`dictate/testdata/cleanup.json` — plus the per-machine `APP_URL PASSWORD`).
Mac-only: `MIC_DEVICE`, `RESTORE_CLIPBOARD`, `LAUNCH_AT_LOGIN`. On save the Mac rewrites only those keys and keeps
every other line — comments, unknown keys and the Linux-only `PASTE_PORTAL` / `PASTE_CHORD` — exactly as written,
and never adds the Linux keys; the Linux app keeps the Mac-only lines the same way. Saves are atomic (temp file in
the same directory, 0600, fsync, rename). A group/world-readable file is refused on load.
Numbers are read like Python's `int()`/`float()`: `1_0`, `٣٠` (any Unicode decimal digits) and `+30` work and
are saved as ASCII; hex (`0x10`) is refused on both. Values stop at Python's `str.strip()` whitespace (NBSP too).
APP_URL, PASSWORD, MODEL and MIC_DEVICE may not contain a line break or NUL (the Mac refuses them; Linux can't
write them). Differences from Linux, on purpose and pinned per platform in `../testdata/conf.json`
(`platform_files`): default `APP_URL` is `http://127.0.0.1:9000` (this Mac's app port; Linux 8010); `inf`/`nan`
for `SILENCE_SEC` are refused (Linux accepts them); `MAX_SECONDS` beyond ±9.2e18 is refused (Python ints have no
limit); a NUL in a value is refused.

## Take states

**Linux names** (dictate_core.py `TakeEngine` / `_ERROR_OUTCOMES`, same spelling): `idle`, `listening`,
`limit-reached`, `transcribing`, `typing`, `done-pasted`, `done-copied`, `cancelled`, `nothing-heard`,
`app-unreachable`, `wrong-password`, `worker-offline`, `no-translate`, `http-error`, `recorder-failed`,
`translate-failed`, `typing-failed`.
**Mac additions:** `translating` (between transcribing and typing for a non-English target; Linux stays in
`transcribing`), `rate-limited` (429 lockout), `mic-unavailable` (Microphone permission off, pill 55b). Not used on
the Mac: `done-typed`, `paste-denied`, `busy`, `config-error` (Linux-only paths).

Flow: `idle → listening → [limit-reached →] transcribing → [translating →] typing → done-pasted | done-copied`,
or an error state; `cancelled` returns to idle. A press is ignored only while a take is live; a finished result
settles to idle on the next press. Toggle mode: press starts/stops. Hold mode and the mic bubble: press starts, the
same trigger's release stops. A second press of a key already down within the repeat window is its auto-repeat
(default 1 s; S2 passes `max(1.0, NSEvent.keyRepeatDelay + 0.3)`); a lost release never wedges a shortcut (in hold
mode the next real press of the holding key stops the take). Retry (owner, 29 Oct, 55b option B) re-reads
`dictate.conf` and uses the **current** `APP_URL` and `PASSWORD`; language, model, mode and target stay the take's.
A failed POST re-sends the kept audio; a
failed text translation re-translates the kept transcript (`retryTranslate`); a paste failure after a text
translation re-pastes the kept translated text. Dictate and translate chords that would be one Carbon hot key
(e.g. `F13` / `Print`) are refused (`Chord.parsePair`, `ShortcutsState.resolved`).

## Device layer (G1-S2)

`DeviceSession` builds the recorder, paster, hot keys and permission monitor around one `TakeCoordinator`
(repeat window `max(1.0, NSEvent.keyRepeatDelay + 0.3)`). Everything that follows the take registers with
`take.observe` (an ordered observer list; `onChange` stays as one extra listener), then the app calls `start()`: it registers the chords from `shortcuts.json` (`ShortcutsState.resolved()`), writes
`permissions.json`, and polls `shortcuts.json` / `dictate.conf` once a second (stat signature; atomic saves
replace the inode). Only a chord that changed (or failed last time) is re-registered, so a held key keeps its
release while the other chord or the mode changes. A `shortcuts.json` that does not parse keeps the current
shortcuts; a missing one means the defaults. A changed `dictate.conf` applies to the next take; a refused (group/world-readable) or deleted file keeps
the settings already loaded.

- **Microphone**: denied → `.microphoneDenied` (`mic-unavailable`); not asked yet → the same, plus
  `onMicrophoneUndetermined` (the recorder never prompts; S3's first-run sheet asks). A fresh `AVAudioEngine`
  per take. `MIC_DEVICE` is a CoreAudio UID; unplugged, or failing to start → the system default
  (`lastChoice == .fallback`; `lastFallback` says `.notConnected` or `.failedToStart`, for the pill). Multichannel
  inputs are mixed down to mono. A device change mid-take (`AVAudioEngineConfigurationChange`, watched from before
  `engine.start()`, e.g. a Bluetooth headset switching to its call profile as the take starts) **restarts the
  capture** on `MIC_DEVICE` — or the system default when it is gone — into the same buffer, so the take goes on
  with every sample kept (`onRestarted`). Only when no input can be started, or after 3 restarts in one take, does
  the take end (`TakeCoordinator.interrupt`, stop reason `interrupted`): what was recorded is transcribed and
  `DeviceSession.onInterrupted` reports it.
- **Paste**: with Accessibility **and** post-event access, ⌘V is posted and the previous clipboard comes back
  after 400 ms if nobody changed it (two pastes in a row restore the owner's original). Only that ⌘V carrier
  is marked `org.nspasteboard.TransientType` (clipboard managers skip it). Without access the text stays on the
  clipboard as a normal entry (`done-copied`), and nothing is snapshotted. Only a clipboard that refuses the text
  is `typing-failed`; the owner's previous clipboard is put back only when the refusal came after it was cleared
  (`PasteboardWrite.refused(cleared:)`) — a text refused before clearing changed nothing, so nothing is rewritten.
- **Hot keys**: Carbon `RegisterEventHotKey` press + release (no Accessibility or Input Monitoring); the
  registrations are released in an `isolated deinit` (main actor, no `nonisolated(unsafe)` state). Each chord's
  OSStatus is kept (`HotKeyCenter.statuses`, `statusJSON` for `--status`); `-9878` reads "another app already
  uses ⌃⌥D". Escape is registered only while a take is listening and cancels it.
- **`permissions.json`** (`~/.local/state/whisper-asr/`, 0600, atomic), written at start and on every change:
  `{"accessibility":"granted|denied","at":<unix s>,"microphone":"granted|denied|not_determined","pid":N,
  "post_event":"granted|denied","restart_needed":bool}`. `accessibility` is `granted` only when paste works (AX
  trusted **and** post-event access); `restart_needed` is the AccessWatch state (granted while running; macOS
  hands post-event access over only at launch, so S3 offers "Restart Whisper Dictate to finish" via `Relauncher`
  when the take is idle). Polls every second while anything is missing.
- **Replies** are read up to 4 MB (`URLSessionTransport.maxReplyBytes`, Linux's cap); past it the download is
  cancelled and the take ends `http-error` as on Linux.

## Windows (G1-S3, designs #55a–d + #58a approved 29 Oct)

- **Menu-bar extra (#55a):** seven template icons (idle, recording, transcribing, translating, cleaning — used from
  GS-5 —, error until the next press, ⊘ while the app does not answer). Menu: `Whisper Dictate · <state>`,
  Start Dictation / Stop and Transcribe + Cancel (esc), Translate into <target>, Copy Last Transcript (memory only)
  + Recent Dictations › (P8.1, below; it replaced the "Last transcript" quote), Shortcut Mode › Press to Start and Stop / Hold to Talk, Restart Whisper Dictate to
  finish (only when macOS needs it, enabled when idle), Open Whisper ASR, Settings… ⌘,, Quit ⌘Q; offline:
  `Can't reach the app` + `127.0.0.1:9000 — is Whisper ASR running?` + Try Again. The connection is
  `GET /api/health` at launch, every 30 s while it answers, every 10 s while it does not, and after a take.
- **Pill + bubble (#55b):** one non-activating `NSPanel` (never key, all Spaces, over full-screen apps),
  bottom-centre of the screen with the pointer, 24 pt above the visible frame. 300 × 56 pill while a take runs and
  for its result (pasted / copied / errors 8 s, hover pins), the 56 × 56 Voice-bars bubble at rest when
  `SHOW_MIC_BUBBLE` is on (press and hold to dictate). Hovering a recording pill turns the level slot into ×
  (Cancel · esc). Retry = option B (current `APP_URL`/`PASSWORD`); with nothing kept (nothing heard, the mic did not
  start) it starts a new take in the same mode. `Microphone is off` → Open: the first-run window when never asked,
  else System Settings. A microphone fallback (`MIC_DEVICE` unplugged or failing) shows on line 2 for the first 4 s
  (`Using MacBook Pro Microphone`, the reason as the tooltip); a device change mid-take restarts the capture, and
  only a take that could not go on ends with `Microphone changed · 3.2 s of audio`.
- **Retry after fixing Settings (owner B2, both):** when Settings saves a new `APP_URL` or `PASSWORD` while the last
  take failed with something to retry (audio kept, a transcript to translate, text to paste), the pill shows
  `Settings changed` / `Retry the last take?` with Retry and × (8 s); the menu shows `Retry Last Take` above Copy
  Last Transcript for as long as such a take exists (gone once retried, or replaced by a new take).
- **Settings (#55c D1):** sidebar General · Shortcuts · Language & Model · Clean up · Recording · Paste ·
  Permissions, the status header on every page (chips open their page; Test Connection). No Save: switches and
  pickers write their own key to `dictate.conf` at once, a text field on Return (and every field on a page switch or
  leaving the window) — a change writes only its field, so a half-typed address is never saved by another switch;
  the App URL must be http(s) with a host and an optional port 1–65535; a bad value
  keeps the last good one in the file and says why under the field. The password stays in the 0600 file. The
  microphone list is `AudioDevices.pickable` and follows hot-plug. Every view reads the live shortcut state, so a
  Shortcut Mode change from the menu, Settings or `shortcuts.json` shows at once.
- **Clean up (GS-5, #58a/#58b):** with `CLEANUP` on, a take goes transcribing → `Cleaning up…` (purple budget bar,
  `As spoken` pastes the transcript at once; the menu has Paste as Spoken) → pasted (`Done · cleaned up`). The
  translate key cleans Whisper's English with a `/v1/text/cleanup` call; other targets send the style with the
  translation (one model call). Any failure — too slow (`CLEANUP_TIMEOUT_SEC` + 2 s), no text model, model error,
  network — pastes the text **as spoken** (`Pasted as spoken — <reason>`), and the pill's Retry cleans it again and
  only **copies** the result (`Cleaned text copied`), never pasting twice. A server guard pastes the input silently.
  The dictionary-echo guard is always on (also with clean-up off): a take that is only the vocabulary list is never
  pasted (`Didn't paste`). Retry (owner B2) re-runs a failed take's frozen clean-up with the current address and
  password. The Settings page writes the three keys, shows the app's text model (read-only, `Open Text model ↗`) and
  the app's GPU sharing policy (`/api/gpu-share`, the same setting as System → Text model). The log never holds the
  transcript, the cleaned text or the password.
- **Shortcuts on the Mac are the app's own:** the recorders (click, press the keys; esc cancels — the hot keys are
  released while a field listens) and Shortcut Mode write `shortcuts.json` (same shape as the installer's, 0600,
  atomic) and apply at once. Refused: the other shortcut's key, ⌥ / ⌥⇧ alone, a bare letter; a chord another app
  holds (Carbon -9878) is rolled back with `That combination is used by another app — try another.` Also refused
  on the Mac (not on Linux): ⇧ alone with a key (`⇧D` would take every capital D) and ⌘ / ⌘⇧ with a key (standard
  Mac shortcuts; ⌘V is how the app pastes).
- **Single-key shortcut (#59, approved 29 Oct, variant A):** the ▾ next to each shortcut field offers
  `Record a Shortcut…`, `Single key` → Right Command ⌘ · Fn / Globe 🌐 · Right Option ⌥, and `Use Default`. Stored in
  `shortcuts.json` as `RightMeta` / `Fn` / `RightAlt` (vectors: `dictate/testdata/single-keys.json`). A lone key is
  not a Carbon hot key: it is heard by a **listen-only** `CGEventTap` (`SingleKeyTap.swift`) that exists only while a
  single key is set and never blocks or changes an event (Right ⌘ + C still copies). Rules (`LoneKeyDetector`):
  Hold to talk (owner, 30 Oct) = the take starts only after the key has been held ALONE for 0.25 s — a combo,
  click or release inside that time never opens the microphone (no orange dot, no AirPods call profile); release
  stops; another key / click / modifier later drops the take silently. Chord holds (⌃⌥D) still start at once. The
  policy is one line (`HotKeyCenter.defaultHoldStart`). Press to start and stop = a tap (alone, under 0.5 s) starts
  or stops; combos never trigger; repeats are ignored; esc still cancels. Single keys are meant for Hold to talk:
  choosing the first single key while the mode is Press to start and stop switches it to Hold (the row says
  `Single keys work best as Hold to talk — mode changed.`); the mode can be changed back afterwards. A key-up lost
  to sleep, a session switch, a screen lock or the tap being switched off drops a listening hold take (never an
  endless recording). Needs **Input Monitoring** (asked once, only when a single key is chosen; afterwards `Allow
  Input Monitoring…` asks again and opens Privacy & Security); until then the Shortcuts row, header chip and
  Permissions page say so, and the tap starts by itself once it is allowed. While a single key is set the app
  re-checks the permission every 5 s: revoked → the tap is removed, re-granted → a fresh one is made. Fn: if System Settings → Keyboard → "Press 🌐 key to" is not Do Nothing, an amber row offers
  `Open Keyboard Settings` (re-read when Settings opens and when the app becomes active). Translate may take a
  different single key; the same key as Dictate is refused (a hand-edited file falls back to ⌃⌥T). **Secure text
  fields (passwords):** macOS hides keys from listeners there, so the single key does nothing — the chord still
  works. Linux parity (Right Meta / Right Alt via evdev; `Fn` refused) is the laptop's follow-up.
- **Launch at login** writes `LAUNCH_AT_LOGIN`; the LaunchAgent itself is written by the console's Dictation card
  (G2-S1, below), and its login gate reads `LAUNCH_AT_LOGIN`, so this switch decides at every login. **Restore clipboard** puts the old clipboard back 0.4 s after the paste.
- **First-run window (#55d):** opens at launch only when the Microphone was never asked (or when a take finds it
  so); Allow Microphone… is the only prompt, Accessibility opens System Settings and shows `Waiting…` until it
  arrives (live, 1 s poll), Input Monitoring is `Not needed`; Restart Whisper Dictate appears when macOS needs it.
- **Captures:** `WhisperDictate --render-ui <dir>` draws every window offscreen from sample data (no screen
  recording, no prompt); `design/whisper-ui/review-out/p55-built/compare.html` pairs them with the mockups.
  `--render-p59 <dir>` draws the #59 single-key states (840 × 620 and 840 × 480, light + dark) into
  `design/whisper-ui/review-out/p59-built/`.

## Dictation history (P8.1 item 1, S5; contract = docs/API-CONTRACT.md "P8.1 — Dictation history", menu = #72-4)

- **Take id + headers:** each take gets a UUID v4 at `listening`. The audio upload (`/v1/audio/transcriptions` or
  `/translations`) sends `X-Dictation-Id`, `X-Dictation-Client: mac/<CFBundleShortVersionString>`,
  `X-Dictation-Mode`, `X-Dictation-Target` (translate only) and the frontmost app at take start as
  `X-Dictation-App-Id` / `-App-Name` (percent-encoded UTF-8; `NSWorkspace.frontmostApplication`, no new permission;
  our own Settings window is never named). `/v1/text/translate` and `/v1/text/cleanup` send `X-Dictation-Id` only.
  When the app answers with `X-Dictation-Id` (also on an error), that id is used for every later call of the take.
- **Report:** after each terminal phase, `POST /v1/dictations/{id}/report` (fire and forget, 2 s, never changes the
  pill or holds the paste up), only when the upload's answer carried `X-Dictation-Id` (history off or an older app:
  nothing is sent). Pasted → `cmd-v`, copied → `clipboard`, `delivered` cleaned / translated / spoken,
  `cleanup: client-timeout` when the client gave up with no answer, `as-spoken` when chosen, a failed paste with its
  reason, `total_sec`. A failure before a transcript exists sends nothing (the app already knows).
- **Failed take on disk (owner answer 6):** `~/Library/Application Support/Whisper ASR/dictate/failed.wav` +
  `failed.json` `{id, mode, target}` (0600, folder 0700): one take, replaced by the next failure that keeps audio,
  cleared on any successful upload (the json is removed first and written last, so new audio is never paired with an
  old id). A later take that fails without keeping audio (nothing heard, too large) leaves it in place. At launch it becomes **Retry Last Take** in the menu
  (the icon stays idle) and Retry re-sends it with the **same** id.
- **Add Last Dictation to Notes (P9, #79-13 A / #79-14):** after Copy Last Transcript, always enabled. `POST
  /v1/notes/append {text, dictation_id}` (the take's id: a second click appends once) adds a `**HH:MM**` line to the
  Inbox note in Personal; the pill says `Added to Notes · Inbox · Personal · 13:02` with **Undo** (8 s, `DELETE
  /v1/notes/append/{entry_id}`; refused after the note was edited; `entry_not_found` = already removed) and **Open**
  (`<APP_URL>/#/note/<id>`). A 404 without a code is an older server (`… has no Notes yet`). The assistant's `note_add`
  (#79-15): a done reply's `note` gives the card `Added to your Inbox note` · `Inbox · Personal · N entries ↗` · Undo (8 s) ·
  Open Note · Done ↩; a model-picked one asks `Add this to your notes?` (Cancel · Add); an older server that refuses
  "add to my notes …" (`GET /api/health` without `features.notes`) shows `Couldn't add to notes` (Try Again · Copy ↩). A remote server needs the paired key, as every call. **Open Notes** (under Open
  Whisper ASR) opens `<APP_URL>/#/notes`. `--render-p79 <dir>` draws the pills and the three `note_add` cards.
- **Recent Dictations › (#72-4):** `GET /v1/dictations?limit=5` when the menu opens (kept until the next take ends or
  a minute passes; the old rows stay while it refreshes). `Click to copy` · 5 rows `13:21  <one line, 48 chars>  Mail`
  (app name, `Linux`, or nothing; Arabic lines read right to left in a bidi isolate) · a failed take is a disabled row
  `No text — worker offline` with a red `Failed` · `Open Dictation History…` (`<APP_URL>/#/dictation`). A click copies
  `text.copy` (cleaned ?? translated ?? spoken), never pastes, and the pill says `Copied · Mail 13:21` for 2 s. States:
  `Loading…` (first opening) · `No dictations yet` · `Dictation history is off` + `Turn On in Whisper ASR…`
  (`<APP_URL>/#/system?tab=dictation`) · `● Can't reach Whisper ASR` / `● Couldn't load dictations` + Try Again.
- **Tests:** `Tests/DictateCoreTests/DictationHistoryTests.swift`, `Tests/DictateUITests/RecentDictationsTests.swift`,
  the self-test's menu checks; shared vectors (ids, client header, app labels, report bodies, the list → rows) in
  `dictate/testdata/dictation.json` for the Linux client.
- **App category (10 Nov, "Category auto-detect"):** the frontmost app's `LSApplicationCategoryType` (its Info.plist,
  no permission) rides as `X-Dictation-App-Category` wherever the app headers go (audio, clean-up / translate with
  `auto`, edit). Same encoding as the app name; never logged. Vectors: `dictate/testdata/tones.json` `categories`.

## Edit selection by voice (P8.1 item 3; contract = docs/API-CONTRACT.md "P8.1 — Edit by voice", design #74)

- **The key:** a third shortcut, **Edit selection ⌃⌥E** (`shortcuts.json` `chords.edit`, always written; a #59 single
  key allowed), following Press / Hold, hot key id 4, clash rules across all three (a clash falls back to ⌃⌥E, else no
  key). Settings → Shortcuts has the third row, the header a `⌃⌥E ✎ Edit selection` chip; the menu has **Edit Selection
  by Voice ⌃⌥E** (disabled, `Needs Accessibility`, without it) and **Copy Last Edit Original** after an edit.
- **Reading the selection** (`DictateDevices/SelectionReader.swift`), at the press, before anything records: a
  password field → `Can't edit a password field`, secure input on → `Secure input is on` (nothing read); Accessibility's selected text (+ whether it
  can be set, + the element); else, with `EDIT_COPY_FALLBACK=on`, ⌘C once no modifier is held (≤ 1.5 s; a Hold take
  does it at the release; × / esc stop the read), the clipboard read once it has been still for 40 ms, and the owner's
  items put back at once (a pending paste restore is finished first; a clipboard with data that can't be copied —
  a promise — is left alone rather than restored half). Nothing selected → `Select some text first`, over
  20 000 characters → `Selection too long to edit`; no recording, no server call. The selection is memory only and
  never logged (length and `via` only); an edit take's audio is never kept on disk.
- **Flow:** `reading → listening → transcribing → editing → typing → done-edited | done-edit-copied | edit-unchanged |
  <error>`. The instruction is uploaded with `X-Dictation-Mode: edit` (language always auto), then `POST /v1/text/edit`
  `{text, instruction, timeout_sec}` + `X-Dictation-Id` + the app headers; the client gives up `EDIT_TIMEOUT_SEC` (30)
  + 2 s later. A good answer is pasted with the dictation ⌘V path (clipboard restored) only when the same app is in
  front (an app that couldn't be named at the press counts as moved), the same text is still selected (AX re-read;
  for a ⌘C selection: no key press or click since the stop / the read, `CGEventSource.secondsSinceLastEventType`),
  the app is not copy-only (terminals, `EditRules.copyOnlyApps`)
  and the text is not read-only — otherwise it is copied (`Edited text copied · Terminal / Selection changed /
  Read-only text · press ⌘V`). An instruction over 500 characters is cut at a word boundary (`Instruction shortened`).
  Refusals (`Not changed` — with **Result** copying the refused rewrite when the app sends `rejected_text`, `That isn't an edit`, `Edit took too long` + Retry, `No text
  model` + Set Up)) leave the document as it is. × / esc while editing drops the answer.
- **Pill (#74-3):** purple bars / spinner / budget bar / pencil (the text model's colour); `Replaced · ⌘Z to undo`
  with **Original** and **Result** (copy only, 8 s). **Retry edit** re-sends the kept selection + instruction.
- **Report:** `delivered: edited`, `paste.reason` (`terminal | moved | readonly | access`) when copied instead,
  `edit: {via: ax | copy, status?: kept-original | client-timeout}`; a refused edit reports only `edit.via`.
- **Tests:** `Tests/DictateCoreTests/EditTests.swift`, `Tests/DictateDevicesTests/EditDevicesTests.swift`,
  `Tests/DictateUITests/EditUITests.swift`, the self-test's `edit by voice` section; shared vectors in
  `dictate/testdata/edit.json` (defaults, limits, copy-only apps, previews, answers, guard words, report bodies, and
  the server's instruction map).
- **Known limits:** apps where a paste is not one undo step; **clipboard managers may record the ⌘C copy of the selection**
  (the target app writes it, so it can't be marked transient; turn `EDIT_COPY_FALLBACK=off` to avoid it); the console card's `set_shortcuts` (host helper) doesn't
  set `edit` yet — the app's own Settings does; the installer's `merge` keeps it and its status publishes
  `shortcuts.edit`.

## Assistant (P8.1 item 4; contract = docs/API-CONTRACT.md "P8.1 — Assistant key", design #75)

- **The key:** a fourth shortcut, **Ask assistant ⌃⌥A** (`shortcuts.json` `chords.assistant`, always written; a #59 single
  key works too; the four keys never clash). Settings → Shortcuts has the fourth row, the header a `⌃⌥A ? Ask assistant`
  chip; the menu has **Ask Assistant ⌃⌥A** after Edit Selection by Voice and **Last Answer…** (memory only, after an
  answer) after Copy Last Transcript. When the console turns the assistant off (`GET /api/dictation/assistant`, or a
  `409 assistant_off`), the key is not registered and the row, chip and menu items hide.
- **A take:** press, ask about your recordings, press again (or hold and let go). The question is uploaded with
  `X-Dictation-Mode: assistant` (language auto, no preview), sent to `POST /v1/assistant`; a `202 running` task is polled
  every second (× / esc cancels it; the client gives up at `timeout_sec + 5 s` and reports `client-timeout`).
- **The answer card (#75-4 A):** the pill grows into a 360 pt card — understood line, answer (8 lines, then it scrolls),
  sources, the cloud note when a cloud Text model answered, and Read aloud · Open · **Copy ↩**. Confirm cards (Cancel
  esc · Go) and the choose card (keys 1–3) are the same shape. Return is ignored for 0.6 s after a card shows; a
  documents or cloud / paid Go is never the plain Return (click it or press ⌘Return). The card takes the keys while it
  shows; a click in another app gives them back without closing it (a click on the card takes them again). It closes
  on esc, × or a new key press, and 30 s after the last hover.
- **Nothing is pasted, ever.** Copy puts the answer on the clipboard on press; Open opens only a server-built `/#/…`
  path under APP_URL; Read aloud (only when a voice exists) plays `/v1/audio/speech` with AVAudioPlayer (Stop / esc).
  What you did is reported on the entry (`assistant: {outcome}`: copied, opened, spoken, confirmed, declined,
  dismissed, client-timeout). The question and the answer are never logged (lengths, intent and status only).
- Tests: `Tests/DictateCoreTests/AssistantTests.swift`, `Tests/DictateDevicesTests/AssistantDevicesTests.swift`,
  `Tests/DictateUITests/AssistantPillTests.swift`, the self-test's `assistant key` section; shared vectors in
  `dictate/testdata/assistant.json`. Screens: `WhisperDictate --render-p75 <dir>` (states 1–16, Settings, menu).

## Streaming preview (P8.1 item 5; contract = docs/API-CONTRACT.md "P8.1 — Streaming preview", design #76)

- **What:** while a take listens, the words so far appear in the pill (#76-1 A: it grows upward to two 13 pt lines,
  300 × 94 pt; today's row, bars and stop button stay put). Settled words in the label colour, still-changing words
  dimmed; the tail is kept with a leading "…"; Arabic is right-to-left (the first strong character). Translate shows
  what you say + `Translate → English · on release`; edit shows the instruction under `Edit · “first words…”`.
  Busy for 5 s → words dimmed + `preview paused`; refused or stopped → today's pill + `· no preview`; switched off →
  exactly today's pill. At release the words stay dimmed under `Transcribing…`, then today's result pill.
- **Never changes a take:** the recorder, the final upload (`/v1/audio/transcriptions` / `translations`, byte for
  byte), clean-up and paste are as before. The preview reads a COPY of the samples (`AudioRecorder.samples(since:)` /
  `previewSource()`), runs off the main actor (`PreviewStreamer`, `DictateCore/Preview.swift`): open (not awaited) →
  push the new s16le samples every `push_ms` (400) with `offset`, 2 s deadline per push, ≤ 5 s per push → `DELETE`
  at release / cancel (fire and forget, before the upload). Answers older than the shown `seq` are ignored; `busy` is
  not an error; the first error (network, timeout, 404, 409, 413, 5xx) stops it for the take. Stale snapshots are
  dropped by a token (generation guard). The words are never logged, stored, copied or pasted.
- **Switches:** `PREVIEW=on|off` (Settings → Recording → **Show words while speaking**, default on; published in
  `dictate.json` as `preview: {enabled}` by `worker/dictate-install-mac.sh status`); the console's master switch
  (`GET /v1/dictations/preview/status`, read when Settings opens and on reconnect) greys the row with "Turned off in
  the console — System → Dictation → Live preview." An app without the preview route = off, no note.
- **Tests:** `Tests/DictateCoreTests/PreviewTests.swift` (shared vectors `dictate/testdata/preview.json`, rules,
  wire, streamer, the take end to end incl. "the upload is byte-identical with the preview on or off" and every
  failure still pasting), `Tests/DictateUITests/PreviewPillTests.swift` (every pill state, the resize, the Settings
  row), the self-test's `streaming preview` section (real `AudioRecorder` + device session). Captures:
  `WhisperDictate --render-p76 <dir>` (states 1–12 + Settings → Recording, light + dark, 2×).

## Build and install (G1-S4)

```sh
make dictate            # dictate/mac/build.sh → dictate/mac/build.noindex/app/Whisper Dictate.app (skipped when unchanged)
make dictate-install    # + dictate/mac/install.sh → ~/Applications/Whisper Dictate.app
open -b local.whisper-asr.dictate          # launch it (never run the binary from a shell)
dictate/mac/build.sh --print-hash          # the source hash sealed in Contents/Resources/source-hash
```

- **Microphone format:** the engine opens the system default without touching `CurrentDevice`; only another
  `MIC_DEVICE` is selected. The tap is installed with `format: nil` (the node's current format) and the 16 kHz
  converter is built from the first buffer, because tapping with the node's pre-switch format failed on the
  owner's Mac with -10868 (`kAudioUnitErr_FormatNotSupported`). If the macOS 27 throwing tap still fails, the
  classic (deprecated) `installTap` is used — the one compiler warning in the build, on purpose.
- **Toolchain:** the Command Line Tools' `swiftc` only, Swift 6 language mode for every module, macOS 27 target
  (`AVAudioInputNode.withAudioUnit` and the throwing `installTap`), Apple silicon only. DictateCore,
  DictateDevices and DictateTestSupport are static libraries linked into one executable (no dylibs in the bundle;
  `--self-test` ships with the app).
- **Bundle:** `CFBundleIdentifier local.whisper-asr.dictate` (the spike's), `LSUIElement`, `NSMicrophoneUsageDescription`,
  `NSAppTransportSecurity → NSAllowsLocalNetworking` (plain-http LAN `APP_URL`s such as `http://192.168.1.50:8010` or
  `http://gpu-laptop:8010`), `CFBundleShortVersionString` 0.1.0, `CFBundleVersion` = UTC build time (always above
  the spike's `1`, so LaunchServices prefers the real app for `open -b`), `AppIcon.icns` drawn by the binary
  (`--render-app-icon`) + `iconutil`.
- **Plain http and ATS:** App Transport Security stays on. `NSAllowsLocalNetworking` lets plain http through to
  **IP addresses**, **`.local` names** (`gpu-laptop.local`) and **bare host names** (`gpu-laptop`); plain http
  to a **dotted name** (`gpu-laptop.lan`, `box.home.arpa`, any DNS name) is blocked by macOS. The take then ends
  `app-unreachable` with "macOS blocks plain http to gpu-laptop.lan: use its IP address, a .local name, a bare
  host name (e.g. gpu-laptop) or https in APP_URL". https works for any name.
- **Signing:** hardened runtime + `com.apple.security.device.audio-input`, with the login keychain's
  **Whisper Dictate Local** identity. The designated requirement is then
  `identifier "local.whisper-asr.dictate" and certificate leaf = H"…"` — the same as the spike's, so TCC treats the
  real app as the app the owner already allowed (Microphone, Accessibility) and rebuilds keep the grants. Without
  the identity it signs ad-hoc and warns (grants reset on every rebuild). `DICTATE_SIGN_ID=-` forces ad-hoc;
  `DICTATE_SIGN_ID=<SHA-1 or name>` picks another identity. The identity is pinned by its SHA-1; when several
  certificates are named Whisper Dictate Local, the one the installed app carries wins (with a warning). "Up to
  date" means same sources **and** signed the way this build would sign: an ad-hoc build is re-signed once the
  identity exists, and a different certificate rebuilds.
- **Install:** one install at a time (a lock directory with the installer's pid next to the target; a dead
  holder's lock is taken over). Copied next to the target, verified (`codesign --verify --strict`, bundle id,
  executable, same designated requirement as the build), then swapped in with two renames; the old app is kept
  until the new one verifies in place and is put back otherwise — also if the installer dies between the renames.
  A certificate-signed install is never replaced by an ad-hoc build (`DICTATE_ALLOW_ADHOC=1` overrides, with a
  warning); a changed certificate installs with a warning. An unchanged app is left alone. Nothing is launched or quit.
- **Single instance:** the app holds an advisory `flock` on `~/.local/state/whisper-asr/dictate.lock` for its
  lifetime (dropped by the kernel on any exit) and also gives way to an older running app with the same bundle id
  (e.g. the spike). A second launch logs `launch: Whisper Dictate is already running (pid N) — this copy exits` and
  exits 0. **Restart to finish** (AccessWatch): the old instance releases its hot keys and the lock, then starts
  the new one with `--relaunched-from <old pid>`. The new instance starts NSApplication first and, if the lock is
  still held by exactly that pid, retries on a 0.1 s timer (main thread free) for up to 15 s before it starts its
  session; if the launch fails, the old instance takes the lock and its hot keys back and keeps running.
- **Console install (G2-S1):** System → This machine → Dictation drives `worker/dictate-install-mac.sh` through the
  host helper: Enable = Command Line Tools check → build (skipped when the installed app's source hash is current,
  so the TCC grants stay) → `install.sh` → merge `shortcuts.json` (keys the app wrote, single keys included, are
  kept) → Launch at login → start (`open`, LaunchServices) → read `permissions.json`. Turn off stops the app and
  removes the agent; Remove deletes the app (settings kept unless asked). The installer never quits a running app
  during an upgrade, never probes permissions and never runs `xcode-select --install`.
- **Signing from the console (one-time):** the helper builds from launchd, where the login keychain may ask once
  whether codesign may use the **Whisper Dictate Local** key. The installer signs a scratch file first with the
  identity `build.sh --print-sign-id` names (20 s deadline), and `build.sh` gets `DICTATE_SIGN_DEADLINE_SEC=60`
  for its own codesign; if nobody answers, the step stops with: run `make dictate` once in Terminal and choose
  **Always Allow** — not *Allow*, which covers a single signature (or Keychain Access → the key's private key →
  Access Control → add `/usr/bin/codesign`), then Enable again.
- `build.sh --print-sign-id` prints the identity a build would sign with (`-` = ad-hoc), same pick rule as a build. Contract:
  `docs/API-CONTRACT.md` → Dictation setup → macOS.
- **Launch at login** = `~/Library/LaunchAgents/local.whisper-asr.dictate.plist`: a `/bin/sh` gate that exits when
  `LAUNCH_AT_LOGIN` is off in dictate.conf, else `exec /usr/bin/open -b local.whisper-asr.dictate` (`RunAtLoad`,
  Aqua sessions). Written, never bootstrapped (it applies from the next login; loading it now would launch the app).
- **Not yet:** the single-instance socket verbs and `--status` JSON (the installer reads the process table and
  `permissions.json` instead).

### Swap the spike for the real app (owner, once)

1. Menu bar → spike → **Quit**.
2. `make dictate-install`.
3. `open ~/Applications/"Whisper Dictate.app"` (by path the first time: both bundles are registered with
   LaunchServices). The Voice-bars icon appears; `tail ~/.local/state/whisper-asr/dictate.log` shows
   `launch pid=… version=0.1.0 (…)`.

**Rollback:** menu → **Quit**, then `open dictate/mac/build.noindex/"Whisper Dictate.app"` (the spike's build is never
touched by S4). To remove the real app: `rm -rf ~/Applications/"Whisper Dictate.app"`.

### Manual real-device checklist (owner, after the swap; never from a shell)

TCC attributes a process started from a shell to the terminal, so everything here uses the `.app` launched with
`open`. Expected results in brackets.

0. **Microphone through the app's recorder (no hot key, no network):**
   `open -a ~/Applications/"Whisper Dictate.app" --args --record-test 2`, speak, then
   `grep record-test ~/.local/state/whisper-asr/dictate.log | tail -1` [`"ok":true`, `seconds` ≈ 2, `rms` above
   ~0.01 while speaking, `device` = the expected mic; the WAV path is in `wav`]. The lines before it show
   `recorder: hardware … Hz × …`, `recorder: input … → 16 kHz mono s16`, and — only if the macOS 27 tap call
   failed — `using the classic installTap`. Exit 3 / `"ok":false` with `microphone permission is …` = not allowed.
1. **Grants carried over:** System Settings → Privacy & Security → Microphone and Accessibility each list
   **Whisper Dictate** switched on, and no prompt appeared at launch. `cat ~/.local/state/whisper-asr/permissions.json`
   [`"microphone":"granted"`, `"accessibility":"granted"`, `"restart_needed":false`, `pid` = the new app's].
2. **Single instance:** `open -n ~/Applications/"Whisper Dictate.app"` [no second icon; the log says
   `already running … this copy exits`].
3. **Dictate:** TextEdit focused, ⌃⌥D, speak, ⌃⌥D [icon turns to the filled tile while listening; text at the
   cursor]. Copy something first and check it is back on the clipboard ~0.5 s later; with `RESTORE_CLIPBOARD=off`
   the text stays.
4. **Menu:** Start Dictation, speak, Stop Dictation [same result]; Translate [the text in the target language].
5. **Hold mode:** `shortcuts.json` set to hold (the console's Shortcut mode): hold ⌃⌥D, speak, release [pasted].
6. **Esc:** during a take press esc [cancelled]; at rest esc reaches the focused app.
7. **LAN APP_URL over plain http:** set `APP_URL` to the laptop's IP (`http://192.168.1.50:8010`), then to its bare
   name (`http://gpu-laptop:8010`) or `.local` name, and dictate each time [text arrives]. If the laptop has a
   dotted DNS name (e.g. `gpu-laptop.lan`), try it too [`app-unreachable`, log `macOS blocks plain http to
   gpu-laptop.lan: use its IP address, …`]. Set it back.
8. **Microphone fallback:** set `MIC_DEVICE` to a USB mic, unplug it, dictate [recorded from the built-in mic, log
   `MIC_DEVICE … is not connected — system default (…)`]. `dictate/mac/build.noindex/test/WhisperDictate --list-devices`
   (no prompt) lists the built-in and USB mics, Teams/aggregate inputs `hidden`.
9. **Restart to finish (relaunch handover):** Accessibility off → dictate [`done-copied`, text on the clipboard];
   switch it on while the app runs [menu shows **Restart Whisper Dictate to finish**, `restart_needed: true` in
   `permissions.json`]; click it [the icon goes and comes back within ~1 s; `dictate.log` shows
   `relaunch: new pid N — quitting`, then `launch: relaunched by pid M` and `launch pid=N …` from the new one, and
   **no** `already running … this copy exits`; `pgrep -fl WhisperDictate` lists one process; `permissions.json`
   has the new pid and `restart_needed: false`; ⌃⌥D dictates and ⌘V pastes].
10. **Quit:** menu → Quit Whisper Dictate [icon gone, ⌃⌥D reaches other apps].
11. **Privacy:** `permissions.json` and `dictate.log` contain no password and no transcript.
