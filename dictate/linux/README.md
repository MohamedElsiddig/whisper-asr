# Whisper Dictate for Linux

> **Purpose:** install, use and troubleshoot the Linux dictation app · **Audience:** users, developers · **Status:** current

Press a shortcut (or hold the on-screen mic bubble), speak, and the text is typed at your cursor by your own Whisper model.

## Overview

Whisper Dictate talks to the Whisper ASR app you already run; nothing in this folder runs in Docker. It works on KDE Plasma (Wayland and X11, including XWayland) and on other desktops with a reduced feature set.

KDE delivers only the key *press* of a global shortcut, so by default the shortcut is a toggle (press to start, press to stop). Hold-to-talk is available on the mic bubble, or on the shortcut through the app's own keyboard listener (see [Hold to talk](#hold-to-talk)).

| Entry point | Description |
|---|---|
| `whisper-dictate` | The app: GTK 3 mic bubble and pill, tray icon, settings window. Single instance. |
| `dictate.sh` | Headless fallback for SSH, a broken Python or no display. Includes clean-up and the dictionary guard. |
| `whisper-dictate-gtk4` | In testing, KDE Plasma 6 only: GTK 4 + libadwaita app with Settings and History, Welcome/pairing with certificate pinning, its own tray, a pill on gtk4-layer-shell (needs `/usr/lib/libgtk4-layer-shell.so`; without it, notifications and tray only) with live preview, edit and assistant card, and global shortcuts through the GlobalShortcuts portal. Run only one of the two apps. See [LINUX-GTK4-HANDOFF.md](../../docs/plans/LINUX-GTK4-HANDOFF.md). |

All entry points share one engine (`dictate_core.py`), one config file, one log and one set of exit codes.

## Requirements

| Component | Role | Required |
|---|---|---|
| `pw-record` (PipeWire) | Recording | Yes |
| GTK 3 + PyGObject | Bubble, pill, settings | Yes (app) |
| `AyatanaAppIndicator3` or `AppIndicator3` typelib | Tray icon | Yes (app); without it the app falls back to notifications |
| `wtype` or `xdotool` | Typing | One of them |
| `python3`, `curl` | Engine, headless script | Yes |
| `notify-send` | Toasts | Optional |
| `kbuildsycoca6` | KDE menu cache | Optional (KDE) |
| `wl-copy` / `wl-paste`, `xclip` | Clipboard restore, edit selection | Optional |
| `pactl` (pipewire-pulse) | Meeting detection | Optional |
| `ydotool` | Typing fallback when the KDE portal is unavailable | Optional, never installed by the app |

## Install

### One click (recommended)

In the console, open **System → Machines & models → Dictation** and choose **Enable dictation**. It:

- installs only the missing system packages with your package manager (pacman, apt, dnf or zypper), asking for your password once through pkexec, or prints the exact command if it cannot;
- installs the app under `~/.local/share/whisper-dictate/`, its desktop entries, autostart and a config file;
- binds the shortcuts in KDE and never overwrites a shortcut you recorded.

The card also shows what is installed, lets you re-record both shortcuts, turn dictation off, or remove it. Removing keeps your settings unless you tick **Also delete my settings**. The installer is `worker/dictate-install.sh`, run by the host helper.

The installer writes three desktop entries: the visible **Whisper Dictate** entry (opens tray/settings, no chord), and two hidden entries that carry the chords: **dictate** (`Exec=… --toggle`) and **translate** (`Exec=… --translate`). An older two-entry install is migrated on the next **Enable dictation**.

### Manual setup

1. Install the dependencies listed above.
2. Create the config:

   ```sh
   mkdir -p ~/.config/whisper-asr
   cp dictate/linux/dictate.conf.example ~/.config/whisper-asr/dictate.conf
   chmod 600 ~/.config/whisper-asr/dictate.conf
   ```

   Set `APP_URL` (for example `http://127.0.0.1:8010`) and `PASSWORD` if the app has an access password.
3. Shortcut 1 (dictate): KDE → System Settings → Shortcuts → Add → Command, using the full path `/home/you/whisper-asr/dictate/linux/dictate.sh` (KDE does not expand `~`). On GNOME use Settings → Keyboard → Custom Shortcuts.
4. Shortcut 2 (translate): the same command with `--translate`.

The app resolves `dictate_core.py` and `icons/` next to itself, in `~/.local/share/whisper-dictate/`, or under `$WHISPER_DICTATE_HOME`.

## Usage

### Shortcuts

| Shortcut | Action |
|---|---|
| `Meta+Alt+D` (installer default; older installs may use `Meta+Ctrl+D`) | Dictate in the spoken language |
| `Meta+Alt+T` | Translate into the target chosen in Settings |
| `Meta+Alt+E` | Edit the selected text by voice |
| `Meta+Alt+A` | Ask the assistant |
| Right Ctrl / Right Alt (optional) | Single-key dictation (see [Single key](#single-key)) |

A chord is 1–4 modifiers plus a key, or a single safe key with no modifier: `F1`–`F24`, `Print`, `Pause` or `ScrollLock`. A bare letter, digit, `Space`, `Enter` or `Tab` needs a modifier.

The installer refuses: Shift+key, `Ctrl+V` / `Shift+Insert` (the app's paste chords), and Ctrl or Meta (+Shift) + A C F N O P Q R S T V W X Y Z. A refused or unreadable chord in `shortcuts.json` (a non-string value, or a lone `Fn`) is read as the default and logged; an installed refused chord is replaced with the default on the next Enable (vectors: `dictate/testdata/chords.json`).

Changing a chord applies at once: after `kbuildsycoca6` the installer pushes it through KGlobalAccel's D-Bus API (`setShortcut`, flags `6` = `SetPresent|NoAutoloading`), which updates the live grab and `~/.config/kglobalshortcutsrc`. If no KDE daemon is on the session bus, the log says `shortcuts: live rebind skipped (<reason>)` and the chord applies at the next sign-in.

The installer binds Dictate and Translate only. For Edit and Assistant in toggle mode, run `whisper-dictate --register-keys` once (KDE binds them at the next sign-in; `--unregister-keys` removes them). In hold mode the app's listener holds them (`chords.edit` / `chords.assistant` in `shortcuts.json` when set).

### Command line

```sh
dictate/linux/whisper-dictate              # tray + the idle mic bubble
dictate/linux/whisper-dictate --toggle     # what the shortcut calls
dictate/linux/whisper-dictate --translate  # into the target chosen in Settings
dictate/linux/whisper-dictate --settings   # the settings window
dictate/linux/whisper-dictate --quit
```

| Flag | Effect |
|---|---|
| `--toggle`, `--translate`, `--cancel` | Start/stop a take, translate, discard the current take |
| `--edit`, `--assistant` | Edit by voice, ask the assistant (for any desktop's own shortcut settings) |
| `--settings`, `--quit`, `--version` | Settings window, quit, version |
| `--no-pill` | Tray and notifications only; limits and silence auto-stop still run |
| `--self-test` | Fake-driven engine, socket and listener checks; no display needed |
| `--listener-probe [--seconds N]` | List readable keyboards; with `--seconds`, print every key event for N seconds |
| `--portal-test [--restore] [--no-paste]` | KDE paste-portal diagnostic (see [Portal diagnostic](#portal-diagnostic)) |
| `--register-keys`, `--unregister-keys` | Add or remove the Edit and Assistant desktop entries |

With no display, `whisper-dictate --toggle` runs `dictate.sh`'s headless take and passes its exit code through.

### Bubble, pill and tray

- **Mic bubble:** at rest a 56×56 round bubble sits at the bottom of the screen. Hold it with the mouse to dictate; release to stop and transcribe. `SHOW_MIC_BUBBLE=off` hides it until a take starts.
- **Pill:** during a take the bubble expands into a 300×56 pill (mic level, timer, mode, **Stop**). It shows `Done · typed` with a 35-character preview and **Copy**, then collapses back after 5 s (`Done · pasted` and `Copied` stay 8 s). Hovering a listening pill shows `×` to cancel.
- **Errors:** `Can't reach the app`, `Couldn't record`, `Nothing heard`, `Couldn't translate`, `Limit reached`.
- Neither the bubble nor the pill takes focus, so text lands in the window you were in. If the window is lost, the app recreates it (logged as `pill window recreated` / `pill window re-shown`, at most every 2 s).
- **Tray:** shows the state (idle, recording, transcribing, translating, cleaning up, error, app unreachable). Menu: status line, Start Dictation / Stop and Transcribe, Cancel, Paste as Spoken (while cleaning up), Translate into *target*, Last transcript, Retry Last Take, Copy Last Transcript, Shortcut Mode, Recent Dictations, Open Dictation History…, Ask Assistant, Show Last Answer…, Record a Call, Ask to Record Calls, Open Whisper ASR, Settings…, Quit.
- **Privacy:** the tray menu is readable by every process in the session, so it never contains transcript text or event titles. Copy Last Transcript puts the text on the clipboard; the pill is the only place a preview appears.
- When the app cannot be reached the menu shows `<host:port> — is Whisper ASR running?` and **Try Again** (a 30 s background probe).

### Stop after silence and limits

- Once speech has been heard, `SILENCE_SEC` (default 2.5 s) below `SILENCE_RMS` (default 0.01, about −40 dBFS) stops and transcribes the take. It never triggers before the first speech; any sound restarts the wait. `0` means never stop by itself.
- The pill shows `Dictate · quiet 1.2 s` while counting and `Auto-stopped · 3.2 s of audio` while transcribing.
- `MAX_SECONDS` (default 300, `0` = no limit) stops and transcribes the take at the limit.
- The headless `dictate.sh` has no silence auto-stop.

### Translate

The second shortcut translates into `TRANSLATE_TARGET` (default `en`; a missing key means English, an unknown code falls back to English with a log line). The target is frozen when the take starts.

- **English:** one `POST /v1/audio/translations`: the server transcribes, then its text model translates (needs a text model, unless the take is already English).
- **Any other language:** the take is transcribed, then `POST /v1/text/translate {"text", "target", "source"}` runs with `source` from `LANGUAGE` (`null` for `auto`). Vocabulary terms are applied server-side.
- If no text model is configured, the pill says `Couldn't translate` with the server's reason, nothing is typed, the transcript stays in Copy Last Transcript, and **Retry** re-runs only the translation. A translation failure exits 3 and is never retried automatically.
- The headless `dictate.sh` translates to English only.

### Cancel

`--cancel` (an optional third shortcut), the tray's **Cancel** and the pill's `×` discard the current take: no request, nothing typed. Esc is not captured globally.

## Settings

The settings window has seven pages: **Connection · Shortcuts · Language & Model · Clean up · Recording · Paste · Access**. A status card on every page shows state, `Connected · <model> · <n> ms`, the paste grant, keyboard access and both chords, with **Test connection**. **Apply** validates, saves and keeps the window open; **Close** hides it without stopping the app.

| Page | Contents |
|---|---|
| Connection | App URL, Password (stored 0600), config path with **Open folder**, **Launch at login** (`~/.config/autostart/whisper-dictate.desktop`, applied through the host helper; greyed if the console did not install the app) |
| Shortcuts | Shortcut mode (Hold to talk / Press to start and stop), Dictate and Translate chords (**Change Key Combination…** opens KDE's editor), single-key options |
| Language & Model | Model (presets or a typed name), Language, Translate target (26 targets) |
| Clean up | Clean up, Style, slow-model timeout, text model picker (LM Studio / Ollama / Built-in; cloud is not selectable), GPU sharing (Off · Smart · Always swap, via `/api/gpu-share`) |
| Recording | Microphone, Max seconds, Stop after silence, Mic bubble, Show words while speaking |
| Paste | Paste at the cursor (**Allow now** / **Revoke**), When to paste, Restore clipboard |
| Access | KDE paste grant and keyboard access (`input` group) |
| Calls | Ask to record calls, call audio source, per-app switches, link to console calendars |

### `dictate.conf` keys

The file is `~/.config/whisper-asr/dictate.conf`, plain `KEY=value`, mode 0600. The app and script refuse a group- or world-readable file. Settings writes it atomically and keeps unknown keys. Template: [`dictate.conf.example`](dictate.conf.example).

| Key | Default | Meaning |
|---|---|---|
| `APP_URL` | `http://127.0.0.1:8010` | App address, no trailing slash. Use plain HTTP to loopback; the HTTPS proxy is not needed here. |
| `PASSWORD` | empty | App access password, sent as `Authorization: Bearer`. Never logged. |
| `MODEL` | `large-v3-turbo` | `large-v3-turbo`, or any typed model name |
| `LANGUAGE` | `auto` | `auto`, `ar` or `en` |
| `MAX_SECONDS` | `300` | Take limit; `0` = none |
| `TRANSLATE_TARGET` | `en` | Translate key's target language |
| `MIC_DEVICE` | empty | PipeWire `node.name` (used as `pw-record --target`); empty = system default |
| `RESTORE_CLIPBOARD` | `on` | Restore the previous clipboard after a paste |
| `AUTO_STOP_SILENCE` | `on` | Stop after silence |
| `SILENCE_SEC` | `2.5` | Quiet needed to stop; `0` = never |
| `SILENCE_RMS` | `0.01` | Speech threshold (about −40 dBFS) |
| `SHOW_MIC_BUBBLE` | `on` | Idle mic bubble |
| `PASTE_PORTAL` | `auto` | Use KDE's Remote Desktop portal to paste; `off` = stop at the clipboard |
| `PASTE_CHORD` | `ctrl+v` | `ctrl+v` or `shift+insert` |
| `CLEANUP` | `off` | `off`, `on`, `translate-only` |
| `CLEANUP_STYLE` | `light` (new installs: `auto`) | `light`, `standard`, `formal`, `casual`, `plain`, `auto` (Per app) |
| `CLEANUP_TIMEOUT_SEC` | `15` | 3–120 s; client waits 2 s longer |
| `EDIT_TIMEOUT_SEC` | `30` | Edit by voice timeout, 3–120 s; client waits 2 s longer. No Settings row. |
| `PREVIEW` | `on` | Show words while speaking |
| `MEETING_DETECT` | `on` | Offer to record calls |
| `MEETING_APPS` | all | Comma list from `zoom,teams,webex,slack,discord,chrome,edge,firefox,brave,vivaldi,opera`; missing = all, empty = none |
| `MEETING_TAP` | `app` | `app` (meeting app only) or `all` (everything the computer plays) |

### Microphone

A saved microphone that is unplugged shows `Saved mic · not connected`; takes fall back to the default and the pill shows `Using <default>` for 4 s. If a take fails because a device vanished, it is re-recorded once from the system default. Without `pw-dump` the source list is unavailable. `dictate.sh` always records from the system default.

## Pasting

### Typing chain

| Situation | Method |
|---|---|
| KDE Wayland with the portal grant | Text on the clipboard; the portal presses `PASTE_CHORD` at the cursor. Works in native Wayland windows and keeps Arabic intact. |
| Otherwise | `wtype` (text on stdin) |
| `wtype` fails (KWin has no virtual-keyboard protocol) | `xdotool type` for Latin text when `DISPLAY` is set, else the clipboard plus `xdotool key ctrl+v` |
| All fail | `Copied` / `Press Ctrl+V to paste` (8 s, **Copy**) |

An X11 Ctrl+V cannot reach a native Wayland window, so the pill keeps **Copy** next to `Done · pasted` for 8 s. Fallbacks are logged with their reason, never the text. Nothing is typed when transcription fails.

### KDE Remote Desktop portal

With `PASTE_PORTAL=auto` on a KDE Wayland session, the app asks KDE for a keyboard-only grant once, at start or from **Settings → Paste → Allow now**, never during a take. KDE is detected from `XDG_CURRENT_DESKTOP`, `XDG_SESSION_DESKTOP` or `DESKTOP_SESSION`, or, when none is set, from a read-only `NameHasOwner` check for `org.freedesktop.impl.portal.desktop.kde`. X11 and non-KDE desktops never ask.

- Tick KDE's "… in the future" box to remember the grant. The restore token is `~/.local/state/whisper-asr/portal-token` (JSON, 0600; a wrong mode is repaired).
- While KDE's dialog is open the pill reads `Waiting for permission…` (after 12 s: `Still waiting — look behind this window`). A refusal gives `Not allowed to paste / Copied instead — press Ctrl+V`.
- If the portal is missing, not version 2, lacks the keyboard bit, loses the session or times out, the take falls back to the typing chain. Nothing is lost.
- The Paste row shows `Ready`, `Not allowed yet`, `Not available` or `Off`. **Revoke** closes the session, deletes the token and writes `PASTE_PORTAL=off`.
- Uninstall deletes the token, keeps `dictate.conf`, and prints KDE's revoke command: `flatpak permission-remove remote-desktop ""`.

**Known limitation:** KDE remembers the grant per launch identity. Started by its autostart unit (**Launch at login**), the grant is restored silently. Started by hand, KDE may ask again and the dialog can open behind other windows; the app then notifies `Whisper Dictate needs permission to paste — look for the KDE dialog`. Recover with **Settings → Paste → Allow now**. The token is a single file, so two launch identities overwrite each other's token.

### Clipboard restore

When text goes in through the clipboard and a paste chord, the previous clipboard returns 1.0 s later (1.5 s after a portal press), only if the clipboard still holds the dictated text. An unreadable clipboard is left alone; a password manager entry (`x-kde-passwordManagerHint`) is never read or restored; text left for your own Ctrl+V is never overwritten. `wl-paste`/`wl-copy` or `xclip` restore one representation (text first, else an image). Clipboard contents are never logged.

### Portal diagnostic

`--portal-test` asks KDE for keyboard control, pastes a marker twice and prints what the portal stored. It opens a real consent dialog and presses keys, so only run it yourself; it refuses unless stdin is a TTY and you type `yes`. Use the copy from this folder or refresh the installed one first.

```sh
dictate/linux/whisper-dictate --portal-test             # in a terminal, on your desktop session
dictate/linux/whisper-dictate --portal-test --restore   # after the first run: no dialog expected
dictate/linux/whisper-dictate --portal-test --no-paste  # only the dialog and the grant
PASTE_DELAY_SEC=8 dictate/linux/whisper-dictate --portal-test   # longer focus countdown (0–60, default 5)
```

Expected output, in order: `ENVIRONMENT`; `PROBE available=true version=2 … keyboard=true`; `TOKEN present|absent`; the KDE dialog (tick "… in the future"; stop if it asks for a screen or window); `OUR-GRANT … keyboard=yes` and `KEYBOARD-ONLY=yes`; a countdown, then the marker pasted twice and a `[y/N]` question; the permission-store rows and a revoke command. `AvailableDeviceTypes=7` in `PROBE` is the portal's capability, not the grant; `START devices` is authoritative.

The last block is `S0 RESULT PASS|FAIL` with `grant-keyboard=`, `restore=yes|no|not-tested` and `paste=ok|failed|unconfirmed`. The command exits 0 only for `PASS`. Failure signs: the dialog asks for a screen, `keyboard=no`, a dialog on `--restore`, or the chord never reaches a native Wayland window.

## Hold to talk

In **hold** mode the app reads the keyboard itself so the chord's release ends the take. A thread in `whisper-dictate` opens `/dev/input/event*` read-only (standard library only; no root, uinput, udev rule or extra daemon). Toggle is the default.

- **Permission:** `/dev/input/event*` is `0660 root:input`, so you must be in the `input` group (`sudo usermod -aG input "$USER"`, then sign out and in). A process that can read evdev sees every keystroke in every application. The installer asks once (step **Keyboard access**) and only when hold mode or a single key is chosen.
- **No grab:** `EVIOCGRAB` is never called; keys still reach the focused window.
- **Rules:** the main key's release ends the take; releasing a modifier does not. Left and right modifiers are equivalent and `Alt` matches AltGr. Autorepeat is ignored. One physical press is one take, even when a keyboard reports on several event nodes. `SYN_DROPPED` or a vanished device stops an active take.
- **One owner per mode:** in toggle mode KDE owns the chords; in hold mode the installer removes `X-KDE-Shortcuts` and releases KDE's grabs, and publishes `hold` only after the release is confirmed. Otherwise it stays on toggle with `requested: hold` and explains why; the next Enable after signing in retries.
- **State file:** `~/.local/state/whisper-asr/shortcuts.json` (`mode`, `requested`, `chords`, `hold_available`, `written_at`), written only by the installer and re-read every 2 s. Do not edit it by hand. A missing or invalid file means toggle.
- **Listener status:** `~/.local/state/whisper-asr/listener.json` (0600): `state` = `ready`, `off`, `no-permission` or `failed`, plus `devices`, `reason`, `pid`, `at`. A failed start is retried every 30 s. `worker/dictate-install.sh status` publishes it through `run/helper/dictate.json` for the console card.
- `dictate.sh` has no listener: in hold mode it prints `hold mode needs the running app; using a toggle take` and toggles.

Check the listener without dictating (prints every key you press while it runs, so type nothing secret):

```sh
whisper-dictate --listener-probe
whisper-dictate --listener-probe --seconds 10
```

### Single key

Dictation from one key, matching the macOS app's rules (`dictate/testdata/single-keys.json`). It needs the `input` group in both modes.

| Key | Offered | Notes |
|---|---|---|
| Right Ctrl (`KEY_RIGHTCTRL` 97) | Yes, default | Free in KDE |
| Right Alt (`KEY_RIGHTALT` 100) | Yes | AltGr only with another key |
| Right Super (`KEY_RIGHTMETA` 126) | Hidden; honoured if set by the Mac app | A lone Meta also opens Plasma's launcher (logged) |
| `Fn` | Refused | Handled by keyboard firmware |

- The key counts only on its own; Right Ctrl + C still copies. Mouse buttons and media keys do not interrupt.
- **Hold:** the mic opens after 0.25 s held alone; release ends the take. A combo after the mic opened cancels the take and notifies `Take dropped — another key was pressed`.
- **Press:** down and up within 0.5 s is a tap; a tap of the same action's key stops the take.
- A lost key-up ends the take (`missed-up`); a key down longer than `MAX_SECONDS` + 10 s is released.
- Stored as `chords.dictate` (`RightCtrl`) or `single_keys: {dictate, translate}` in `shortcuts.json`. The same key on both actions is refused (translate falls back to `Meta+Alt+T`).

## Clean-up and retry

- **Clean-up** (`CLEANUP`, `CLEANUP_STYLE`, `CLEANUP_TIMEOUT_SEC`; shared vectors in `dictate/testdata/cleanup.json`): the transcript goes to `POST /v1/text/cleanup` using the app's text model (never a cloud one). Translate to English is cleaned as English; other targets send the style with `/v1/text/translate`. Any failure pastes the words as spoken and the pill says why. **As spoken** on the pill pastes immediately; **Retry** after "Pasted as spoken" copies the cleaned text.
- **Per app tone** (`CLEANUP_STYLE=auto`): the console's Tone per app rules pick the tone for the target window. KDE Wayland uses a one-shot KWin script that calls back the app's D-Bus object (`/com/whisperasr/Dictate/ActiveWindow`); X11 uses `xprop`; GNOME Wayland gets the default tone. Only the app id, name, `.desktop` Categories and, for a browser, a fixed site key (e.g. `gmail`) are sent, never a window title.
- **Dictionary guard** (always on): a transcript that is only your dictionary list is never pasted (`Didn't paste`); `dictate.sh` exits 4.
- **Vocabulary:** saved terms are sent as the Whisper `prompt` (`Names and terms: …`, within the app's budget). If they cannot be fetched, the take is still transcribed.
- **Retry** uses the current `APP_URL` and `PASSWORD`; the take's language, model, mode and target stay fixed. A failed paste is retried from the kept text. After an Apply that changed App URL or Password, the pill offers `Settings changed` / `Retry the last take?` for 8 s.
- **Failed takes:** audio is kept at `~/.local/state/whisper-asr/failed.wav` with `failed.json` (`{id, mode, target}`, 0600), so Retry Last Take works after a restart.

## More features

- **Dictation history:** every take sends `X-Dictation-Id` (UUID v4, reused by Retry), `X-Dictation-Client: linux/<version>`, `-Mode` and `-Target`, then reports the outcome to `POST /v1/dictations/{id}/report` (2 s, fire and forget). Tray: **Recent Dictations** (last 5; a click copies) and **Open Dictation History…**.
- **Edit selection by voice** (`Meta+Alt+E`): select text, press, say the change, press again. Reads the primary selection (`wl-paste --primary` or `xclip -selection primary -o`); password manager entries are refused. The rewrite (`POST /v1/text/edit`) replaces the selection only if the same text is still selected in the same app and it is not a terminal; otherwise it is copied (vectors: `dictate/testdata/edit.json`).
- **Ask assistant** (`Meta+Alt+A`): press, ask about your recordings, press again. The answer opens in a card (Escape closes, Return copies, 1–3 picks, Ctrl+Return confirms a documents/cloud action) with Copy, Open (console pages under `APP_URL` only) and Read aloud (`/v1/audio/speech` → `pw-play`/`paplay`). Nothing is pasted.
- **Live preview** (`PREVIEW`): while listening, new audio streams to the preview every ~0.4 s and the pill shows the words so far. The final upload is unchanged. Disabled when the console's Live preview switch is off.

### Call recording (GTK 4 app)

- When Zoom, Teams, Webex, Slack, Discord or a browser (Chrome, Edge, Firefox, Brave, Vivaldi, Opera) uses the mic for 8 s, the pill offers **Record this call?** with **Not now** and **Record** (menu: Not This Call, Never for *app*, Calls Settings…). It never takes keyboard focus. The first recording shows a one-time consent notice.
- A paired `wak_` key cannot record calls; sign in with the password.
- While recording, the pill shows You and Others meters, the timer, **Mark** and **Stop**, and warnings such as `Others are silent` (with **Fix**) or `Your mic is quiet`. After the meeting app stops it asks **Call ended? Keep / Stop** (auto-stops after 2 min), then uploads.
- Failed uploads stay in `~/.local/state/whisper-asr/calls/`; the tray offers **Retry Call Upload** and **Show Unsent Calls**.
- Detection needs `pactl`.

## Files and logs

| Path | Contents |
|---|---|
| `~/.config/whisper-asr/dictate.conf` | Config (0600) |
| `~/.local/state/whisper-asr/dictate.log` | Log; never the transcript, password, token or clipboard |
| `~/.local/state/whisper-asr/failed.wav`, `failed.json` | Last failed take |
| `~/.local/state/whisper-asr/shortcuts.json` | Shortcut mode and chords (installer-owned) |
| `~/.local/state/whisper-asr/listener.json` | Keyboard listener status |
| `~/.local/state/whisper-asr/portal-token` | KDE portal restore token (0600) |
| `~/.local/state/whisper-asr/calls/` | Unsent call recordings |
| `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock` | Single-instance socket (0600; verbs `toggle`, `translate`, `cancel`, `status`) |
| `$XDG_RUNTIME_DIR/whisper-asr/dictate.pid` | PID file, removed on quit |
| `$XDG_RUNTIME_DIR/whisper-asr-dictate/` | Temporary take audio (16 kHz mono WAV), deleted after the take |
| `~/.local/share/whisper-dictate/` | Installed app |
| `~/.config/autostart/whisper-dictate.desktop` | Launch at login |

A second `whisper-dictate` invocation, and `dictate.sh`, forward their verb to the running instance and exit 0. A stale socket is taken over.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success (or forwarded to the running app) |
| 1 | Usage, config or dependency error |
| 2 | Recording failed |
| 3 | App or HTTP error, including a failed translation |
| 4 | Nothing heard, or the dictionary guard blocked the paste |

## Troubleshooting

| Symptom | Check |
|---|---|
| Stuck on `Waiting for permission…` | The KDE dialog may be behind other windows; use **Settings → Paste → Allow now**. |
| Text copied but not pasted in a Wayland window | Allow the portal in **Settings → Paste**, or install `ydotool`. |
| Hold mode not working | Confirm you are in the `input` group and have signed out and in; run `whisper-dictate --listener-probe`. |
| New shortcut does nothing | Look for `shortcuts: live rebind skipped` in the log; sign out and in. |
| `Can't reach the app` | Check `APP_URL` and that the app is running (`make status`). |
| `Couldn't translate` | Configure a text model in **System → Text model**, or use English. |
| Host helper not running | `systemctl --user status whisper-asr-helper` |

## Testing

No microphone, app, display or Docker is needed; every external tool is faked.

```sh
python3 -I dictate/linux/test_whisper_dictate.py   # app, engine, typing chain, listener, GTK windows (Broadway)
python3 -I dictate/linux/test_portal_bus.py        # portal, on a private D-Bus session
sh dictate/linux/test_dictate.sh                   # headless script
make dictate-linux-test                            # all Linux suites in Docker (incl. test_p81.py, shared vectors)
make dictate-linux-gtk4-test                       # GTK 4 app
dictate/linux/whisper-dictate --self-test          # built-in engine checks
```

The GTK windows are built in a headless Broadway process (`dictate/linux/Dockerfile.test` ships `broadwayd`, `pycairo` and fonts). Two checks that compare character widths print `SKIP` unless the font is `Noto Sans 10`. Hold-to-talk tests never open `/dev/input`.

Real KWin geometry, a real microphone take, real shortcut presses and the Plasma theme look are only verifiable on a desktop session.

The macOS app is separate: see [../mac/README.md](../mac/README.md). It shares the same API contract.
