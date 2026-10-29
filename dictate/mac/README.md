# Whisper Dictate for macOS — source tree (P8 G1)

`docs/P8-MAC-PLAN.md` is the plan; design #55 in `design/whisper-ui/decisions.md` is the approved UI. G1-S4 packages
this tree as the real `Whisper Dictate.app` (`make dictate`, `make dictate-install`); until the owner swaps it in
(below), the menu-bar app in use is still the spike (`spike/`, built by `spike/build.sh` into `build/Whisper Dictate.app`).

| Path | What |
|---|---|
| `Sources/DictateCore/` | **G1-S1, done.** Pure Foundation, Swift 6 language mode (strict concurrency), no AppKit: `dictate.conf` (same format as Linux), chords, translate targets, WAV + level meter + silence auto-stop, HTTP client for the app, the take state machine (`TakeCoordinator`) with injectable recorder / paster / clock / transport, `shortcuts.json` reader, log. |
| `Sources/DictateDevices/` | **G1-S2, done.** The real devices behind the core's protocols, Swift 6 (no Swift 5 islands): `AudioRecorder` (AVAudioEngine → 16 kHz mono s16, `MIC_DEVICE` with fallback to the default, virtual/aggregate inputs hidden from the picker, levels + ~100 ms tick to the take), `Paster` (⌘V via CGEvent, clipboard restore after 400 ms, `.copied` without access), `HotKeyCenter` (Carbon press + release from `shortcuts.json`, per-chord status, esc only while listening), `PermissionMonitor` (+ AccessWatch "Restart to finish", `permissions.json`), `FileChangeWatcher`, `DeviceSession` (all of it wired to one `TakeCoordinator`). |
| `Sources/DictateTestSupport/` | `FakeApp`: an in-process fake of the app on 127.0.0.1 (Network.framework), and `DeviceFakes` (capture, devices, TCC probe, pasteboard, ⌘V poster, hot-key backend). Used by the tests and by `--self-test`. |
| `Sources/WhisperDictate/` | **G1-S4.** The app: entry point + headless flags (`--self-test`, `--list-devices`, `--permissions`, `--record-test <seconds>`, `--version`, `--render-icons`, `--render-app-icon`), single-instance guard, `AppDelegate` (one `DeviceSession`, status item with the #55a Voice-bars icon, menu Start Dictation / Translate / Quit), `Icons.swift` (status + app icon, ported from the spike). G1-S3 adds the full menu, pill, Settings and permissions window at the `S3:` hooks. |
| `Sources/DictateDevices/SingleInstance.swift` | **G1-S4.** `InstanceLock` (flock on `~/.local/state/whisper-asr/dictate.lock`) + older-instance check; the relaunch handoff (`--relaunched-from <pid>`). |
| `build.sh` | **G1-S4.** Builds and signs `build/app/Whisper Dictate.app` (`make dictate`). |
| `install.sh`, `test_install.sh`, `test_install_review.sh`, `test_build.sh` | **G1-S4.** Atomic copy to `~/Applications` (`make dictate-install`) and the tests of install.sh and of build.sh's skip logic (stand-in bundles / stubbed swiftc in temp dirs). |
| `Tests/DictateCoreTests/`, `Tests/DictateDevicesTests/` | Swift Testing suites (no microphone, hot key, pasteboard, display or TCC prompt; network only to 127.0.0.1). |
| `test.sh` | Builds the five modules with the Command Line Tools' `swiftc` (macOS 27 target, like the app), runs both suites and `WhisperDictate --self-test`. |
| `dictate.conf.example` | The Mac config, documenting the Mac-only keys. |
| `spike/` | G1-S0 spike (throwaway, owner-tested; its build is `build/Whisper Dictate.app`). Never changed or rebuilt by S1–S4. |
| `../testdata/` | Shared vectors: `conf.json`, `chords.json` and the round-trip files, read by this suite and by `dictate/linux/test_shared_vectors.py`. |

## Tests

```sh
make dictate-test                         # Swift suites + --self-test + install test (host swiftc, nothing installed) + Linux vectors in Docker
dictate/mac/test.sh                       # Swift only (~25 s incl. build): 137 core + 77 device tests, 83 self-test checks
dictate/mac/test_install.sh               # install.sh against a temp Applications dir (stand-in bundles, no build)
dictate/mac/test_install_review.sh        # install.sh signing guard, install lock, swap rollback
dictate/mac/test_build.sh                 # build.sh skip logic with a stubbed swiftc (temp copy of the tree)
dictate/mac/test.sh --filter TakeTests    # one suite (no self-test)
dictate/mac/build/test/WhisperDictate --self-test     # the device self-test alone
REGEN=1 dictate/mac/test.sh               # rewrite ../testdata/conf-mac-saved.conf (review the diff)
```

Swift Testing works with plain `swiftc` from the CLT: `-F <CLT>/Library/Developer/Frameworks -framework Testing`,
`-plugin-path <CLT>/usr/lib/swift/host/plugins/testing` (the `@Test`/`#expect` macros), rpaths to that frameworks
dir and to `<CLT>/Library/Developer/usr/lib` (`lib_TestingInterop.dylib`), and a `main.swift` that calls
`Testing.__swiftPMEntryPoint()`. `#expect` cannot call a mutating method — bind the result first.

## Config (`~/.config/whisper-asr/dictate.conf`, mode 0600)

One format on both platforms. Shared keys keep the Linux meaning and spelling (`MODEL LANGUAGE TRANSLATE_TARGET
AUTO_STOP_SILENCE SILENCE_SEC SILENCE_RMS MAX_SECONDS SHOW_MIC_BUBBLE`, plus the per-machine `APP_URL PASSWORD`).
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
(repeat window `max(1.0, NSEvent.keyRepeatDelay + 0.3)`). S3 sets `take.onChange` for the pill, then calls
`start()`: it registers the chords from `shortcuts.json` (`ShortcutsState.resolved()`), writes
`permissions.json`, and polls `shortcuts.json` / `dictate.conf` once a second (stat signature; atomic saves
replace the inode). Only a chord that changed (or failed last time) is re-registered, so a held key keeps its
release while the other chord or the mode changes. A `shortcuts.json` that does not parse keeps the current
shortcuts; a missing one means the defaults. A changed `dictate.conf` applies to the next take; a refused (group/world-readable) or deleted file keeps
the settings already loaded.

- **Microphone**: denied → `.microphoneDenied` (`mic-unavailable`); not asked yet → the same, plus
  `onMicrophoneUndetermined` (the recorder never prompts; S3's first-run sheet asks). A fresh `AVAudioEngine`
  per take. `MIC_DEVICE` is a CoreAudio UID; unplugged, or failing to start → the system default
  (`lastChoice == .fallback`; `lastFallback` says `.notConnected` or `.failedToStart`, for the pill). Multichannel
  inputs are mixed down to mono. A device change mid-take is logged and reported (`onInterrupted`);
  the take keeps what it recorded.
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

## Build and install (G1-S4)

```sh
make dictate            # dictate/mac/build.sh → dictate/mac/build/app/Whisper Dictate.app (skipped when unchanged)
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
- **Launch at login** is a LaunchAgent the host helper writes in G2-S1 (`local.whisper-asr.dictate.plist`,
  `/usr/bin/open -b local.whisper-asr.dictate`); nothing in S4 writes it.
- **Not yet (G1-S3 / G2-S1):** the full #55a menu, pill, Settings, first-run permissions window; the
  single-instance socket verbs and `--status` JSON the installer will use. Until the permissions window exists, a
  take that finds the Microphone permission not asked yet asks once (from the launched app, so TCC names it).

### Swap the spike for the real app (owner, once)

1. Menu bar → spike → **Quit**.
2. `make dictate-install`.
3. `open ~/Applications/"Whisper Dictate.app"` (by path the first time: both bundles are registered with
   LaunchServices). The Voice-bars icon appears; `tail ~/.local/state/whisper-asr/dictate.log` shows
   `launch pid=… version=0.1.0 (…)`.

**Rollback:** menu → **Quit**, then `open dictate/mac/build/"Whisper Dictate.app"` (the spike's build is never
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
   `MIC_DEVICE … is not connected — system default (…)`]. `dictate/mac/build/test/WhisperDictate --list-devices`
   (no prompt) lists the built-in and USB mics, Teams/aggregate inputs `hidden`.
9. **Restart to finish (relaunch handover):** Accessibility off → dictate [`done-copied`, text on the clipboard];
   switch it on while the app runs [menu shows **Restart Whisper Dictate to finish**, `restart_needed: true` in
   `permissions.json`]; click it [the icon goes and comes back within ~1 s; `dictate.log` shows
   `relaunch: new pid N — quitting`, then `launch: relaunched by pid M` and `launch pid=N …` from the new one, and
   **no** `already running … this copy exits`; `pgrep -fl WhisperDictate` lists one process; `permissions.json`
   has the new pid and `restart_needed: false`; ⌃⌥D dictates and ⌘V pastes].
10. **Quit:** menu → Quit Whisper Dictate [icon gone, ⌃⌥D reaches other apps].
11. **Privacy:** `permissions.json` and `dictate.log` contain no password and no transcript.
