# Whisper Dictate for macOS — source tree (P8 G1)

`docs/P8-MAC-PLAN.md` is the plan; design #55 in `design/whisper-ui/decisions.md` is the approved UI. The menu-bar
app the owner runs today is still the spike (`spike/`, built by `spike/build.sh`) until G1-S4 packages this tree.

| Path | What |
|---|---|
| `Sources/DictateCore/` | **G1-S1, done.** Pure Foundation, Swift 6 language mode (strict concurrency), no AppKit: `dictate.conf` (same format as Linux), chords, translate targets, WAV + level meter + silence auto-stop, HTTP client for the app, the take state machine (`TakeCoordinator`) with injectable recorder / paster / clock / transport, `shortcuts.json` reader, log. |
| `Sources/DictateDevices/` | **G1-S2, done.** The real devices behind the core's protocols, Swift 6 (no Swift 5 islands): `AudioRecorder` (AVAudioEngine → 16 kHz mono s16, `MIC_DEVICE` with fallback to the default, virtual/aggregate inputs hidden from the picker, levels + ~100 ms tick to the take), `Paster` (⌘V via CGEvent, clipboard restore after 400 ms, `.copied` without access), `HotKeyCenter` (Carbon press + release from `shortcuts.json`, per-chord status, esc only while listening), `PermissionMonitor` (+ AccessWatch "Restart to finish", `permissions.json`), `FileChangeWatcher`, `DeviceSession` (all of it wired to one `TakeCoordinator`). |
| `Sources/DictateTestSupport/` | `FakeApp`: an in-process fake of the app on 127.0.0.1 (Network.framework), and `DeviceFakes` (capture, devices, TCC probe, pasteboard, ⌘V poster, hot-key backend). Used by the tests and by `--self-test`. |
| `Sources/WhisperDictate/` | The app's entry point. S2: headless `--self-test`, `--list-devices`, `--permissions` only; S3 adds the menu-bar app, S4 the bundle. |
| `Tests/DictateCoreTests/`, `Tests/DictateDevicesTests/` | Swift Testing suites (no microphone, hot key, pasteboard, display or TCC prompt; network only to 127.0.0.1). |
| `test.sh` | Builds the five modules with the Command Line Tools' `swiftc`, runs both suites and `WhisperDictate --self-test`. |
| `dictate.conf.example` | The Mac config, documenting the Mac-only keys. |
| `spike/` | G1-S0 spike (throwaway, owner-tested). Not changed by S1. |
| `../testdata/` | Shared vectors: `conf.json`, `chords.json` and the round-trip files, read by this suite and by `dictate/linux/test_shared_vectors.py`. |

## Tests

```sh
make dictate-test                         # Swift suites + --self-test (host swiftc, nothing installed) + Linux vectors in Docker
dictate/mac/test.sh                       # Swift only (~20 s incl. build): 137 core + 63 device tests, 74 self-test checks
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
  is `typing-failed`, and the owner's previous clipboard is put back.
- **Hot keys**: Carbon `RegisterEventHotKey` press + release (no Accessibility or Input Monitoring). Each chord's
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

### Manual real-device check (only from the packaged app, after S4; never from a shell)

TCC attributes a process started from a shell to the terminal, so these steps need the `.app` launched with
`open -b local.whisper-asr.dictate`. Nothing here is automated, and the spike's grants must not be disturbed.

1. `dictate/mac/build/test/WhisperDictate --list-devices` (no prompt): the built-in mic and USB mics listed,
   Teams/aggregate inputs marked `hidden`.
2. App running, TextEdit focused: ⌃⌥D, speak, ⌃⌥D → text at the cursor; copy something first and check it
   is back on the clipboard ~0.5 s later. With `RESTORE_CLIPBOARD=off` the text stays.
3. `shortcuts.json` set to hold (the console's Shortcut mode): hold ⌃⌥D, speak, release → pasted.
4. During a take press esc → cancelled; at rest esc reaches the focused app.
5. Set `MIC_DEVICE` to a USB mic, unplug it, dictate → recorded from the built-in mic, log line
   `MIC_DEVICE … is not connected — system default (…)`.
6. Accessibility off → `done-copied`; switch it on while the app runs → `restart_needed: true` in
   `permissions.json` and the restart offer; after the restart, ⌘V works.
7. `permissions.json` and `dictate.log` contain no password and no transcript.
