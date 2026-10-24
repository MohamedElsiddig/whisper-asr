# Whisper Dictate — Linux (Wayland)

Press a shortcut once, speak, press it again: the text is typed at your cursor by your own Whisper
model. Wayland has no hold-to-talk, so it is a toggle. Nothing is installed by this script and nothing
runs in Docker — it talks to the app you already run.

## Setup (4 steps)

1. **Dependencies:** `pw-record` (PipeWire), `curl`, `python3`, `wtype` (already installed), and
   `notify-send` if you want the toasts. `wl-copy` is used only if `wtype` is missing or fails.
2. **Config:** `mkdir -p ~/.config/whisper-asr && cp dictate/linux/dictate.conf.example ~/.config/whisper-asr/dictate.conf && chmod 600 ~/.config/whisper-asr/dictate.conf`, then set `APP_URL` (laptop: `http://127.0.0.1:8010`) and `PASSWORD` if the app's access password is set.
3. **Shortcut 1 (dictate):** KDE → System Settings → Shortcuts → Add → Command:
   `~/Documents/whisper-asr/dictate/linux/dictate.sh` (full path — KDE does not expand `~`, so use
   `/home/<you>/…`). GNOME → Settings → Keyboard → Custom Shortcuts, same command.
4. **Shortcut 2 (translate into English):** the same command with `--translate`
   (uses `POST /v1/audio/translations`; needs the app's P8 translate endpoint — see Notes).

## Notes

- **Press to start, press to stop.** The first press starts recording (`pw-record`, 16 kHz mono WAV in
  `$XDG_RUNTIME_DIR/whisper-asr-dictate/`); the second press stops it, posts it, types the text and
  deletes the take. The mode is fixed when the recording starts, so the second press is always the
  plain command — even when the take started with `--translate`.
- **`--cancel`** (a third shortcut, optional) throws the current take away: no request, nothing typed.
- **Max duration:** 300 s by default (`MAX_SECONDS` in the config; `0` = no limit). At the limit the
  take stops and is transcribed like a normal second press, and the toast says why.
- **Text goes in at the cursor** with `wtype`. If `wtype` is missing or fails, the text is copied with
  `wl-copy` and a toast asks you to press Ctrl+V. Nothing is typed when the transcription fails.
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
- **`--translate` is built but waits on the app:** this app build has no `/v1/audio/translations`
  endpoint yet, so the translate shortcut reports that and types nothing. The dictation shortcut is
  unaffected.
- **Tests:** `sh dictate/linux/test_dictate.sh` — no microphone, no app, no Docker (fake `pw-record`,
  `wtype`, `wl-copy`, `curl`, `notify-send` on `PATH`).
- **The Mac half is separate:** the Swift menu-bar app (`Whisper Dictate`) is built by another session
  from the same folder; it shares the same API contract, not this script.
