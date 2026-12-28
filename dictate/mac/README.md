# Whisper Dictate for macOS

> **Purpose:** build, install, use and test the macOS dictation app · **Audience:** users, developers · **Status:** current

Whisper Dictate is a menu-bar app that records what you say, transcribes it with your Whisper ASR server and pastes the text at the cursor.

## Overview

- Menu-bar only (`LSUIElement`), with a floating pill while a take runs and an optional mic bubble at rest.
- Four shortcuts: dictate, translate, edit the selection by voice, and ask the assistant.
- Talks to the local Docker app (`http://127.0.0.1:9000`) or to a paired remote server.
- Shares its config format (`dictate.conf`) with the Linux app.
- The plan and design history are in [docs/plans/P8-MAC-PLAN.md](../../docs/plans/P8-MAC-PLAN.md); the API contract is [docs/API-CONTRACT.md](../../docs/API-CONTRACT.md).

`spike/` is the earlier prototype. Its build (`build.noindex/Whisper Dictate.app`) is never changed or rebuilt by the real app's build.

## Requirements

- Apple silicon, macOS 27.
- The Command Line Tools (`swiftc`). Nothing else is installed.
- A running Whisper ASR app, local or on another machine.

## Build and install

```sh
make dictate                               # build + sign dictate/mac/build.noindex/app/Whisper Dictate.app (skipped when unchanged)
make dictate-install                       # also copy it to ~/Applications/Whisper Dictate.app
open -b local.whisper-asr.dictate          # launch it (never run the binary from a shell)
dictate/mac/build.sh --print-hash          # the source hash sealed in Contents/Resources/source-hash
dictate/mac/build.sh --print-sign-id       # the identity a build would sign with (- = ad-hoc)
```

The console can do the same: **System → This machine → Dictation → Enable** runs `worker/dictate-install-mac.sh` through the host helper (Command Line Tools check, build, install, merge `shortcuts.json`, Launch at login, start, read `permissions.json`). **Turn off** stops the app and removes the login agent; **Remove** deletes the app and keeps your settings unless asked. The installer never quits a running app during an upgrade, never probes permissions and never runs `xcode-select --install`.

### Build details

- Swift 6 language mode for every module, macOS 27 target. DictateCore, DictateDevices and DictateTestSupport are static libraries linked into one executable; `--self-test` ships with the app.
- All build output lives in `build.noindex/`, which Spotlight never indexes, so build copies do not appear next to installed apps.
- Bundle: `CFBundleIdentifier local.whisper-asr.dictate`, `NSMicrophoneUsageDescription`, `NSLocalNetworkUsageDescription`, `NSAppTransportSecurity → NSAllowsLocalNetworking`. `CFBundleShortVersionString` comes from `VERSION` in `build.sh` (0.3.0); `CFBundleVersion` is the UTC build time. `AppIcon.icns` is drawn by the binary (`--render-app-icon`) and `iconutil`.
- Microphone: the tap uses the node's current format and the 16 kHz converter is built from the first buffer. If the macOS 27 throwing tap fails, the classic `installTap` is used (the one intended compiler warning).

### Signing

- Hardened runtime plus `com.apple.security.device.audio-input`, signed with the login keychain's **Whisper Dictate Local** identity. A stable certificate keeps the Microphone and Accessibility grants across rebuilds.
- Without that identity the build is ad-hoc and warns: grants reset on every rebuild.
- `DICTATE_SIGN_ID=-` forces ad-hoc; `DICTATE_SIGN_ID=<SHA-1 or name>` picks another identity. When several certificates share the name, the one the installed app carries wins (with a warning).
- "Up to date" means the same sources and the same signing; an ad-hoc build is re-signed once the identity exists.
- From the console, launchd may need permission to use the key. The installer test-signs first (20 s deadline; `build.sh` gets `DICTATE_SIGN_DEADLINE_SEC=60`). If nobody answers, run `make dictate` once in Terminal and choose **Always Allow** (or add `/usr/bin/codesign` to the key's Access Control), then Enable again.

### Install behaviour

- One install at a time (a lock directory with the installer's pid; a dead holder's lock is taken over).
- The new app is copied next to the target, verified (`codesign --verify --strict`, bundle id, executable, designated requirement) and swapped in with two renames. The old app is restored if anything fails, including an installer crash between the renames.
- A certificate-signed install is never replaced by an ad-hoc build (`DICTATE_ALLOW_ADHOC=1` overrides with a warning). An unchanged app is left alone; nothing is launched or quit.
- To remove the app: `rm -rf ~/Applications/"Whisper Dictate.app"`.

### Install on another Mac

```sh
make dictate-zip     # dist/Whisper-Dictate-<version>-<build>.zip + .sha256 (dist/ is git-ignored)
```

- Refuses an ad-hoc signature, because macOS would forget the permissions on every update (`DICTATE_ALLOW_ADHOC=1` for a throwaway test zip). Checks `codesign --verify --strict`, then zips with `ditto`.
- The zip holds the signed app and `Read me first.txt`; no config, key or URL.
- The app is not notarized. A downloaded copy is quarantined: open it once, then System Settings → Privacy & Security → **Open Anyway**. This repeats for each downloaded update; a copy made by USB or `scp` usually has no quarantine flag.
- Updates: quit and replace the app; settings, key and pin stay. Permissions stay only while every build uses the same certificate, so keep an offline `.p12` backup of its key (never in the repo).

## Usage

| Shortcut | Action |
|---|---|
| ⌃⌥D | Dictate in the spoken language |
| ⌃⌥T | Translate into `TRANSLATE_TARGET` |
| ⌃⌥E | Edit the selected text by voice |
| ⌃⌥A | Ask the assistant about your recordings |
| esc | Cancel a take (registered only while listening) |

- **Shortcut mode:** Press to start and stop, or Hold to talk (menu → Shortcut Mode, Settings or `shortcuts.json`). In hold mode the release of the same trigger stops the take.
- **Auto-stop:** after speech, `SILENCE_SEC` of quiet ends the take. It never stops a take that has heard nothing.
- **Pill:** a non-activating panel at the bottom centre of the screen with the pointer, on all Spaces and over full-screen apps. 300 × 56 pt during a take; results stay 8 s (hover pins). Hovering a recording pill turns the level meter into × (cancel).
- **Mic bubble:** 56 × 56 pt at rest when `SHOW_MIC_BUBBLE` is on; press and hold it to dictate.
- **Paste:** with Accessibility and post-event access the app posts ⌘V and restores the previous clipboard after 400 ms if nothing else changed it. The carrier item is marked `org.nspasteboard.TransientType`. Without access the text stays on the clipboard (`done-copied`).
- **Retry** re-reads `dictate.conf` and uses the current `APP_URL` and `PASSWORD`; language, model, mode and target stay those of the take. A failed upload re-sends the kept audio; a failed translation re-translates the kept transcript. After Settings changes the address or password while a failed take can be retried, the pill offers **Retry the last take?** and the menu shows **Retry Last Take**.
- **Translate:** every target uses the server's text model (English through `/v1/audio/translations`; others transcribe, then `/v1/text/translate`).

### Menu

`Whisper Dictate · <state>`, Start/Stop Dictation, Cancel, Translate into <target>, Edit Selection by Voice, Ask Assistant, Copy Last Transcript, Add Last Dictation to Notes, Recent Dictations ›, Last Answer…, Shortcut Mode ›, Restart Whisper Dictate to finish (only when macOS needs it), Open Whisper ASR, Open Notes, Open Console…, Settings… ⌘,, Quit ⌘Q.

The app checks `GET /api/health` at launch, every 30 s while the server answers, every 10 s while it does not, and after each take. Offline, the menu shows `Can't reach the app` with Try Again.

### Single-key shortcuts

Each shortcut field's ▾ menu offers **Record a Shortcut…**, **Single key** (Right Command, Fn / Globe, Right Option) and **Use Default**. They are stored as `RightMeta`, `Fn` and `RightAlt` (vectors in `dictate/testdata/single-keys.json`).

- A single key is heard by a listen-only `CGEventTap` that exists only while one is set; it never blocks or changes an event.
- Hold to talk starts only after the key is held alone for 0.25 s, so combos and clicks never open the microphone. Press mode reacts to a tap under 0.5 s. Choosing a single key switches the mode to Hold to talk.
- A key-up lost to sleep, a screen lock or a disabled tap drops the take instead of recording forever.
- Requires **Input Monitoring**, asked only when a single key is chosen; re-checked every 5 s.
- macOS hides keys in secure text fields (passwords), so single keys do nothing there; chords still work.
- If Fn is used and Keyboard → "Press 🌐 key to" is not Do Nothing, Settings offers **Open Keyboard Settings**.

### Shortcut rules

The recorders write `shortcuts.json` (0600, atomic) and apply at once. Refused: another shortcut's key, ⌥ or ⌥⇧ alone, a bare letter, ⇧ plus a key, ⌘ or ⌘⇧ plus a key, and two chords that map to one Carbon hot key. A chord another app holds (Carbon `-9878`) is rolled back with "That combination is used by another app — try another."

### Clean-up

With `CLEANUP` on, a take goes transcribing → **Cleaning up…** → pasted. **As spoken** pastes the raw transcript at once. Any failure (timeout after `CLEANUP_TIMEOUT_SEC` + 2 s, no text model, model or network error) pastes the text as spoken; Retry then only copies the cleaned result. A take that is only the vocabulary list is never pasted (`Didn't paste`), even with clean-up off.

### Edit selection by voice

Select text, press ⌃⌥E, say the change ("shorter", "translate to Arabic").

- The selection is read through Accessibility, or with `EDIT_COPY_FALLBACK=on` by one ⌘C (the clipboard is restored at once). Password fields and secure input are refused; nothing selected or over 20 000 characters stops before recording.
- The instruction is sent to `POST /v1/text/edit`; the client waits `EDIT_TIMEOUT_SEC` + 2 s. Instructions over 500 characters are cut at a word boundary.
- The result is pasted only if the same app is in front, the same text is still selected and the app is not copy-only (terminals) or read-only; otherwise it is copied. The pill offers **Original** and **Result** (copy only).
- The selection and the edit audio are never logged or kept on disk. Clipboard managers may record the ⌘C copy; set `EDIT_COPY_FALLBACK=off` to avoid it.

### Assistant

Press ⌃⌥A and ask about your recordings. The question goes to `POST /v1/assistant`; a running task is polled every second (× or esc cancels). The answer card offers Read aloud, Open and Copy. Nothing is ever pasted. When the console turns the assistant off, the key is not registered and its menu items hide. Questions and answers are never logged.

### Streaming preview

With `PREVIEW=on` the words so far appear in the pill while you speak (two lines, Arabic right to left). The preview reads a copy of the audio and never changes the final upload, clean-up or paste. It pauses when the server is busy and stops for the take on the first error. The console's master switch (System → Dictation → Live preview) can turn it off for all clients.

### Dictation history

- Each take sends `X-Dictation-Id`, `X-Dictation-Client: mac/<version>`, the mode, the target and the frontmost app (`X-Dictation-App-Id`, `-App-Name`, `-App-Category`). After the take the app reports the outcome to `POST /v1/dictations/{id}/report` (fire and forget).
- **Recent Dictations ›** lists the last 5 takes (`GET /v1/dictations?limit=5`); a click copies the text.
- A failed take that kept audio is saved as `failed.wav` + `failed.json` and offered as **Retry Last Take** at the next launch. It is cleared after any successful upload.
- **Add Last Dictation to Notes** appends a line to the Inbox note (`POST /v1/notes/append`), with Undo for 8 s.

## Permissions

| Permission | Needed for | Notes |
|---|---|---|
| Microphone | Recording | Asked once by the first-run window. Denied shows `Microphone is off`. |
| Accessibility | Pasting with ⌘V, reading the selection | Without it, text is copied instead of pasted. macOS grants post-event access only at launch, so the menu offers **Restart Whisper Dictate to finish**. |
| Input Monitoring | Single-key shortcuts only | Not needed for chords. |
| Local Network | Reaching a server on the LAN | Asked once by macOS. |

Hot keys use Carbon `RegisterEventHotKey` and need no permission. The state is written to `~/.local/state/whisper-asr/permissions.json` (0600) at start and on every change; it is polled every second while anything is missing.

### Plain HTTP on the LAN

App Transport Security stays on. `NSAllowsLocalNetworking` allows plain HTTP to IP addresses, `.local` names and bare host names (`http://192.168.1.50:8010`, `http://gpu-laptop:8010`). Plain HTTP to a dotted DNS name (`gpu-laptop.lan`) is blocked by macOS and the take ends `app-unreachable` with a hint. HTTPS works for any name.

## Settings

Settings has the pages General, Shortcuts, Language & Model, Clean up, Recording, Paste and Permissions. There is no Save button: each control writes its key at once; a text field writes on Return or when you leave it. An invalid App URL keeps the last good value and shows why.

The config file is `~/.config/whisper-asr/dictate.conf` (0600). The example with comments is [dictate.conf.example](dictate.conf.example).

| Key | Default | Meaning |
|---|---|---|
| `APP_URL` | `http://127.0.0.1:9000` | Server address (Linux default is 8010) |
| `PASSWORD` | empty | Console password for this Mac's own app; never sent to a remote server |
| `MODEL` | `large-v3-turbo` | Transcription model |
| `LANGUAGE` | `auto` | Spoken language |
| `TRANSLATE_TARGET` | `en` | Target of the translate key |
| `MAX_SECONDS` | `300` | Longest take |
| `AUTO_STOP_SILENCE` | `on` | Stop after silence |
| `SILENCE_SEC` | `2.5` | Seconds of quiet that end a take |
| `SILENCE_RMS` | `0.01` | Level counted as quiet |
| `SHOW_MIC_BUBBLE` | `on` | Show the mic bubble at rest |
| `CLEANUP` | `off` | `off`, `on` or `translate-only` |
| `CLEANUP_STYLE` | `auto` | `auto` (tone per app), `light`, `standard`, `formal`, `casual`, `plain` |
| `CLEANUP_TIMEOUT_SEC` | `15` | 3–120 |
| `EDIT_TIMEOUT_SEC` | `30` | 3–120 |
| `EDIT_COPY_FALLBACK` | `on` | Read the selection with ⌘C when Accessibility cannot |
| `PREVIEW` | `on` | Show words while speaking |
| `MIC_DEVICE` | empty | CoreAudio UID; falls back to the system default when missing or failing (Mac only) |
| `RESTORE_CLIPBOARD` | `on` | Restore the clipboard 0.4 s after a paste (Mac only) |
| `LAUNCH_AT_LOGIN` | `on` | Read by the login agent at every login (Mac only) |
| `AUTH` | `conf` | `conf` = `PASSWORD`; `keychain` = paired key in the login Keychain |
| `TLS_PIN` | unset | Pinned certificate key of `APP_URL` (`sha256/<base64>`) |
| `ALLOW_PLAIN_PASSWORD` | unset | Server allowed to receive the password over plain HTTP |

File rules:

- Saves are atomic (temp file, 0600, fsync, rename). A group- or world-readable file is refused on load.
- The Mac rewrites only its own keys and keeps every other line, including comments, unknown keys and the Linux-only `PASTE_PORTAL` and `PASTE_CHORD`. Linux keeps the Mac-only keys the same way.
- Invalid values fall back to the default. Numbers parse like Python's `int()` / `float()` (Unicode digits, `_`, `+` accepted; hex refused). `inf`/`nan` for `SILENCE_SEC`, `MAX_SECONDS` beyond ±9.2e18, and line breaks or NUL in values are refused.
- Platform differences are pinned in `dictate/testdata/conf.json`.

## Console window

**Open Console…** opens a native window with History (search, filters, CSV, retry and delete, live updates) and the transcript page (player, Copy, download as .txt, .srt, .vtt or .json to `~/Downloads`). When the server cannot be reached it shows saved copies: History plus the last 50 opened transcripts, read-only and without audio, kept in Application Support and cleared when the server changes. Sections that are not native open the web console in the browser.

## Use with a remote server

1. On first run with no `dictate.conf`, enter the Server URL.
2. In the console, open API keys → **Pair Whisper Dictate** and enter the pair code.
3. Compare the certificate fingerprint and trust it.
4. Run **Test**.

The server address, the API key (login Keychain, service `local.whisper-asr.dictate.server`, account = origin) and the certificate pin are stored per Mac. A changed certificate key is a hard stop until you approve it. The same app works against the local Docker app or a GPU machine such as `http://gpu-laptop.local:8010`.

## Files and logs

| Path | Contents |
|---|---|
| `~/Applications/Whisper Dictate.app` | Installed app |
| `~/.config/whisper-asr/dictate.conf` | Settings (0600) |
| `~/.local/state/whisper-asr/shortcuts.json` | Shortcuts and mode (0600) |
| `~/.local/state/whisper-asr/dictate.log` | Log; never the transcript, selection, question or password |
| `~/.local/state/whisper-asr/permissions.json` | Permission state |
| `~/.local/state/whisper-asr/dictate.lock` | Single-instance lock |
| `~/Library/Application Support/Whisper ASR/dictate/failed.wav`, `failed.json` | Last failed take (0600, folder 0700) |
| `~/Library/LaunchAgents/local.whisper-asr.dictate.plist` | Launch at login |

**Single instance:** the app holds a `flock` on `dictate.lock` and gives way to an older running copy with the same bundle id; a second launch logs `already running … this copy exits` and exits 0. **Restart to finish** hands the lock and hot keys to a new instance (`--relaunched-from <pid>`, up to 15 s); if that fails, the old instance keeps running.

**Launch at login:** the LaunchAgent is a `/bin/sh` gate that exits when `LAUNCH_AT_LOGIN` is off, otherwise runs `open -b local.whisper-asr.dictate`. It is written, never bootstrapped, so it applies from the next login.

## Source layout

| Path | Contents |
|---|---|
| `Sources/DictateCore/` | Pure Foundation: config, chords, translate targets, WAV, level meter, silence auto-stop, HTTP client, take state machine (`TakeCoordinator`), server URL, TLS pinning, Keychain credentials, pairing, preview streamer |
| `Sources/DictateDevices/` | Real devices: `AudioRecorder` (AVAudioEngine → 16 kHz mono s16), `Paster`, `HotKeyCenter`, `SingleKeyTap`, `SelectionReader`, `PermissionMonitor`, `InstanceLock`, `DeviceSession` |
| `Sources/DictateUI/` | Headless window logic: pill and menu content, icon states, Settings model, permissions, shortcut capture, server settings, `ConnectionMonitor` |
| `Sources/DictateConsole/` | Native console window: History, transcript page, offline cache |
| `Sources/WhisperDictate/` | The app: entry point, menu, pill, Settings, onboarding, icons, offscreen rendering |
| `Sources/DictateTestSupport/` | `FakeApp` (in-process fake server on 127.0.0.1), device fakes, temporary keychain |
| `Tests/` | Swift Testing suites: no microphone, hot key, pasteboard, display or permission prompt; network only to 127.0.0.1 |
| `build.sh`, `install.sh`, `zip.sh` | Build and sign, atomic install, distributable zip |
| `helper-launcher/` | Signed launcher that starts the host helper at login |
| `tls_e2e/`, `test_tls.sh` | TLS end-to-end test with throwaway containers |
| `../testdata/` | Vectors shared with the Linux app and server suites |

Headless flags: `--self-test`, `--list-devices`, `--permissions`, `--record-test <seconds>`, `--version`, `--render-icons`, `--render-ui <dir>`, `--render-app-icon`, `--render-p58`, `--render-p59`, `--render-p75`, `--render-p76`, `--render-p79`.

## Testing

```sh
make dictate-test                          # Swift suites, --self-test, install/build tests, TLS e2e, Linux vectors in Docker
dictate/mac/test.sh                        # Swift suites and the self-test only
dictate/mac/test.sh --filter TakeTests     # one suite (no self-test)
dictate/mac/build.noindex/test/WhisperDictate --self-test
dictate/mac/build.noindex/test/WhisperDictate --render-ui design/whisper-ui/review-out/p55-built
dictate/mac/test_install.sh                # install.sh against a temp Applications folder
dictate/mac/test_install_review.sh         # signing guard, install lock, swap rollback
dictate/mac/test_build.sh                  # build.sh skip logic with a stubbed swiftc
REGEN=1 dictate/mac/test.sh                # rewrite ../testdata/conf-mac-saved.conf (review the diff)
```

`make dictate-test` accepts `SKIP_TLS_E2E=1` and `SKIP_LINUX=1`. Swift Testing runs with plain `swiftc` from the Command Line Tools (the Testing framework, its macro plugin path and a `main.swift` calling `Testing.__swiftPMEntryPoint()`).

### Manual checks on a real Mac

Permissions are attributed to the launching process, so always start the app with `open`, never from a shell.

```sh
open -a ~/Applications/"Whisper Dictate.app" --args --record-test 2
grep record-test ~/.local/state/whisper-asr/dictate.log | tail -1     # expect "ok":true and rms above ~0.01
cat ~/.local/state/whisper-asr/permissions.json                       # microphone/accessibility granted
dictate/mac/build.noindex/test/WhisperDictate --list-devices          # inputs; virtual/aggregate ones hidden
```

Then check: dictation into TextEdit with the clipboard restored; Translate from the menu; hold mode; esc cancels; a LAN `APP_URL` by IP, bare name and `.local` name; `MIC_DEVICE` fallback after unplugging a USB mic; Restart to finish after granting Accessibility; a second `open -n` exits; neither log nor `permissions.json` contains a password or transcript.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Can't reach the app` | Server not running or wrong `APP_URL`. |
| `app-unreachable` with "macOS blocks plain http" | Dotted DNS name over HTTP; use the IP, a `.local` or bare name, or HTTPS. |
| Text is copied, not pasted | Accessibility missing, or granted after launch: use **Restart Whisper Dictate to finish**. |
| Permissions reset after a rebuild | Ad-hoc signature; create or restore the **Whisper Dictate Local** certificate. |
| "That combination is used by another app" | Another app holds the chord; pick another. |
| Single key does nothing | Input Monitoring not granted, or the cursor is in a password field. |
| Recording ends with `Microphone changed` | The input could not be restarted after a device change (at most 3 restarts per take). |
