# Whisper Dictate — Linux (Wayland)

Press a shortcut once, speak, press it again: the text is typed at your cursor by your own Whisper
model. Wayland has no hold-to-talk, so it is a toggle. Nothing is installed by this script and nothing
runs in Docker — it talks to the app you already run.

Two entry points share one engine (`dictate_core.py`), one config file, one log and one set of exit
codes:

| Entry point | What it is |
|---|---|
| `whisper-dictate` | **the app** (design #42): floating pill + tray icon + settings window, GTK3 |
| `dictate.sh` | the headless fallback for SSH, a broken Python or no display — unchanged behaviour |

## The app — `whisper-dictate`

A floating **300 × 56 pill** appears over whatever you are doing while a take runs (mic level, timer,
`Dictate` / `Translate → Arabic`, `Stop`), then shows `Done · typed` with a 60-character preview and a
`Copy` button; failures say `Can't reach the app`, `Couldn't record`, `Nothing heard`,
`Couldn't translate` or `Limit reached`. It never takes focus, so the text still lands in the window you
were in. A **tray icon** carries the state when the pill is hidden and offers Start/Stop,
`Translate into <target>`, `Copy last transcript`, `Settings…` and `Quit`. The **settings window**
(500 px, one column) edits the same `~/.config/whisper-asr/dictate.conf` (atomically, 0600, unknown keys
kept) with a `Test connection` button and a `Translate target` picker in the Dictation section — a
button that opens a scrollable list of the 26 targets (it stays open while you click; Up/Down + Enter to
pick, Escape to close).

Run it from the repo:

```sh
dictate/linux/whisper-dictate              # tray only (the pill stays hidden at rest)
dictate/linux/whisper-dictate --toggle     # what the shortcut calls
dictate/linux/whisper-dictate --translate  # into the target chosen in Settings
dictate/linux/whisper-dictate --settings   # the settings window
dictate/linux/whisper-dictate --quit
```

Arguments: `--toggle`, `--translate`, `--cancel`, `--settings`, `--quit`, `--no-pill` (tray +
notifications only), `--self-test` (fake-driven engine and socket checks, no display needed),
`--version`.

- **No focus, always on top.** GTK3 toplevel launched with `GDK_BACKEND=x11` (the Wayland session runs
  XWayland): undecorated, keep-above, `set_accept_focus(False)`, `UTILITY` hint, placed on the pointer's
  monitor 72 px above its work area. If KWin refuses to keep it above, the tray icon still carries the
  state and errors are also notifications.
- **One instance.** The Gio app id plus `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock` (0600, verbs
  `toggle|translate|cancel|status`). A second `whisper-dictate` press, and `dictate.sh` itself, forward
  the verb and exit 0. A stale socket is taken over. The pid file is
  `$XDG_RUNTIME_DIR/whisper-asr/dictate.pid`, removed on quit. The script's take lock remains the second
  guard, so two recorders can never run at once.
- **No display, no crash.** `whisper-dictate --toggle` with no display `exec`s `dictate.sh`'s headless
  take and passes its exit code through; `--settings` says so on stderr. A missing tray typelib falls
  back to notifications, and a missing icon falls back to the stock microphone icon with a log line.
- **Same contract as the script:** `POST /v1/audio/transcriptions` / `/v1/audio/translations`,
  multipart with `model`, `response_format`, optional `language` and `prompt`, `Authorization: Bearer`
  when a password is set, the same log (`~/.local/state/whisper-asr/dictate.log`, never the transcript or
  the password), the same failed take at `~/.local/state/whisper-asr/failed.wav`, and exit codes
  0/1/2/3/4.
- **Translate target.** The second shortcut translates into the language picked in
  **Settings → Dictation → Translate target** (stored as `TRANSLATE_TARGET` in the config, `en` by
  default; a missing key means English, and an unknown code falls back to English with a log line). The
  target is frozen when the take starts, like the mode, and the pill/tray show its English name.
  - **English** (the default): unchanged — one `POST /v1/audio/translations`, Whisper's own translate
    task, no text model needed.
  - **Any other language:** the take is transcribed first with the normal fields (configured `MODEL`,
    `LANGUAGE`, the vocabulary prompt), then `POST /v1/text/translate {"text", "target", "source"}`
    runs, with `source` set from `LANGUAGE` (or `null` when it is `auto`). The vocabulary terms are
    applied server-side for that call — the app does not send them. No text model configured on the
    server is the common failure: the pill says `Couldn't translate` + the server's reason, a
    notification carries `Couldn't translate — …`, **nothing is typed**, the original transcript stays
    in `Copy last transcript`, and `Retry` re-runs only the translation (it never re-records). A
    translation failure maps to exit code **3** (app/HTTP) and is never retried automatically.
  - English is always the safe choice: it needs no text model and is the fastest.
- **Typing:** `wtype` with the text on stdin. KWin has no virtual-keyboard protocol, so on KDE Wayland
  it fails (`Compositor does not support the virtual keyboard protocol`) and the app tries `xdotool`:
  `xdotool type` for Latin/ASCII text when `DISPLAY` is set (an XWayland target), else the GTK clipboard
  plus an `xdotool key ctrl+v`. Only when that paste fails does it fall back to `Done · copied` /
  `press Ctrl+V to paste`; the fallbacks are logged with their reason, never the text.
- **Icons:** `icons/whisper-dictate-{idle,listening,busy,error}-symbolic.svg`, 24-grid symbolic shapes so
  Plasma recolours them for a light or dark panel.
- **Install layout** the app resolves at startup: `dictate_core.py` and `icons/` either next to the app,
  or in `~/.local/share/whisper-dictate/` (what the installer uses), or under `$WHISPER_DICTATE_HOME`.
  The **three** menu entries are written by the installer itself (`worker/dictate-install.sh`), not from
  a file in this folder: the visible **Whisper Dictate** entry (opens the tray/settings, **no** shortcut
  chord), and two hidden entries that carry the chords — **dictate** (`Exec=… --toggle`) and
  **translate** (`Exec=… --translate`). KDE launches the entry whose `X-KDE-Shortcuts` matches, so the
  chord must sit on an entry that actually performs the verb. An older two-entry install is migrated on
  the next **Enable dictation** (the existing dictate chord moves to the hidden entry).
- **Not verified yet:** the real KDE shortcut, a real microphone take through the pill, the real
  `/v1/text/translate` endpoint and text model (built in parallel against the same contract), and the
  visual look on the KDE panel/desktop — all of that needs the owner's desktop.
- **Tests:** `python3 -I dictate/linux/test_whisper_dictate.py` — no display, mic, app or Docker (temp
  HOME/XDG, fake `pw-record`/`wtype`/`notify-send`, a fake HTTP app on 127.0.0.1). It covers the config
  round-trip (including `TRANSLATE_TARGET` defaults and fallback), shortcuts, both translate paths
  (English = Whisper only; other = transcript + `POST /v1/text/translate`), translation failures
  (409/502/422/refused) with retry-without-recording, every pill state and exit-code mapping, the socket
  verbs (including stale-socket takeover and second-instance forwarding), the installed-layout resolver,
  the icon fallback, log hygiene and the typing chain (`wtype` → `xdotool` → clipboard/Ctrl+V, with fake
  helpers and `DISPLAY` cleared). `whisper-dictate --self-test` runs the same fake-driven sequence
  from the app itself.

## Setup (4 steps)

1. **Dependencies:** `pw-record` (PipeWire), `curl`, `python3`, `wtype` (already installed), and
   `notify-send` if you want the toasts. `xdotool` is the fallback on KDE Wayland (where `wtype` has no
   protocol); `wl-copy` is used only if both fail and the GTK clipboard is unavailable.
2. **Config:** `mkdir -p ~/.config/whisper-asr && cp dictate/linux/dictate.conf.example ~/.config/whisper-asr/dictate.conf && chmod 600 ~/.config/whisper-asr/dictate.conf`, then set `APP_URL` (laptop: `http://127.0.0.1:8010`) and `PASSWORD` if the app's access password is set.
3. **Shortcut 1 (dictate):** KDE → System Settings → Shortcuts → Add → Command:
   `~/Documents/whisper-asr/dictate/linux/dictate.sh` (full path — KDE does not expand `~`, so use
   `/home/<you>/…`). GNOME → Settings → Keyboard → Custom Shortcuts, same command.
4. **Shortcut 2 (translate into English):** the same command with `--translate`
   (uses `POST /v1/audio/translations`, implemented and verified).

## Notes

- **Press to start, press to stop.** The first press starts recording (`pw-record`, 16 kHz mono WAV in
  `$XDG_RUNTIME_DIR/whisper-asr-dictate/`); the second press stops it, posts it, types the text and
  deletes the take. The mode is fixed when the recording starts, so the second press is always the
  plain command — even when the take started with `--translate`.
- **`--cancel`** (a third shortcut, optional) throws the current take away: no request, nothing typed.
- **Max duration:** 300 s by default (`MAX_SECONDS` in the config; `0` = no limit). At the limit the
  take stops and is transcribed like a normal second press, and the toast says why.
- **Text goes in at the cursor**: `wtype` first, then `xdotool` (`type` for Latin text, or a Ctrl+V after
  the clipboard took it), then the clipboard alone with a toast asking you to press Ctrl+V. A native
  Wayland window can ignore the synthetic Ctrl+V — the pill keeps `Copy` next to `Done · pasted` for
  that. Nothing is typed when the transcription fails.
- **Vocabulary:** the saved terms from the app (Wording) are sent as the Whisper `prompt` in the same
  `Names and terms: …` shape the app itself uses, capped at the app's budget. If the app can't be asked,
  the take is still transcribed, just without the terms.
- **Password:** if the app has one, put it in the config (mode 0600). The script refuses a
  group/world-readable config, never logs the password or the transcript (log:
  `~/.local/state/whisper-asr/dictate.log`), and sends `Authorization: Bearer <password>`.
- **Failures keep the audio:** a take that could not be sent/typed is copied to
  `~/.local/state/whisper-asr/failed.wav` (the toast/exit code says so), so it isn't lost.
- **Exit codes:** 0 ok · 1 usage/config/dependency · 2 recording · 3 app/HTTP · 4 nothing heard.
- **The Caddy/`https://app.local` URL is not needed here:** dictation runs on the laptop and talks to
  loopback. Use the HTTP URL in `APP_URL` unless you deliberately point it somewhere else.
- **`--translate` works:** the app serves `/v1/audio/translations` (Whisper translate task) and
  `/v1/text/translate` for other targets. The **app** reads `TRANSLATE_TARGET` from the config and picks
  its target in Settings; the **headless script** is unchanged and still translates to English only, so
  SSH/fallback takes always use Whisper's translate task.
- **Tests:** `sh dictate/linux/test_dictate.sh` — no microphone, no app, no Docker (fake `pw-record`,
  `wtype`, `wl-copy`, `curl`, `notify-send` on `PATH`).
- **The Mac half is separate:** the Swift menu-bar app (`Whisper Dictate`) is built by another session
  from the same folder; it shares the same API contract (including `/v1/text/translate` for non-English
  targets), not this app.
