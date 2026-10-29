# Whisper Dictate for macOS — source tree (P8 G1)

`docs/P8-MAC-PLAN.md` is the plan; design #55 in `design/whisper-ui/decisions.md` is the approved UI. The menu-bar
app the owner runs today is still the spike (`spike/`, built by `spike/build.sh`) until G1-S4 packages this tree.

| Path | What |
|---|---|
| `Sources/DictateCore/` | **G1-S1, done.** Pure Foundation, Swift 6 language mode (strict concurrency), no AppKit: `dictate.conf` (same format as Linux), chords, translate targets, WAV + level meter + silence auto-stop, HTTP client for the app, the take state machine (`TakeCoordinator`) with injectable recorder / paster / clock / transport, `shortcuts.json` reader, log. |
| `Sources/DictateTestSupport/` | `FakeApp`: an in-process fake of the app on 127.0.0.1 (Network.framework). Used by the tests; S2's `--self-test` links it too. |
| `Tests/DictateCoreTests/` | Swift Testing suite (no microphone, pasteboard, display or TCC prompt; network only to 127.0.0.1). |
| `test.sh` | Builds the three modules with the Command Line Tools' `swiftc` and runs the suite. |
| `dictate.conf.example` | The Mac config, documenting the Mac-only keys. |
| `spike/` | G1-S0 spike (throwaway, owner-tested). Not changed by S1. |
| `../testdata/` | Shared vectors: `conf.json`, `chords.json` and the round-trip files, read by this suite and by `dictate/linux/test_shared_vectors.py`. |

## Tests

```sh
make dictate-test                         # Swift suite (host swiftc, nothing installed) + Linux vectors in Docker
dictate/mac/test.sh                       # Swift suite only (~8 s incl. build)
dictate/mac/test.sh --filter TakeTests    # one suite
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
mode the next real press of the holding key stops the take). Retry: a failed POST re-sends the kept audio; a
failed text translation re-translates the kept transcript (`retryTranslate`); a paste failure after a text
translation re-pastes the kept translated text. Dictate and translate chords that would be one Carbon hot key
(e.g. `F13` / `Print`) are refused (`Chord.parsePair`, `ShortcutsState.resolved`).
