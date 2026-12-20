# Whisper Dictate for macOS — G1-S0 spike (throwaway)

Proves the toolchain for `docs/plans/P8-MAC-PLAN.md` G1: Command Line Tools only (swiftc 6.4), no Xcode, no SwiftPM
packages, nothing installed. Replaced by `dictate/mac/Sources/…` in G1-S1+.

```sh
dictate/mac/spike/build.sh            # → dictate/mac/build.noindex/Whisper Dictate.app (git-ignored); skips if sources unchanged
dictate/mac/spike/build.sh --force    # rebuild anyway (new ad-hoc cdhash: TCC may treat it as a new app)
dictate/mac/spike/build.sh --out dictate/mac/build.noindex/next   # build elsewhere while a copy runs (never rebuild a running app in place)
E="dictate/mac/build.noindex/Whisper Dictate.app/Contents/MacOS/WhisperDictate"
"$E" --self-test                      # no prompts, no window, fake app on 127.0.0.1; exit 0/1
"$E" --list-devices                   # CoreAudio inputs + UIDs (MIC_DEVICE values) + transport; "hidden" = not in the picker
"$E" --render-icons <dir>             # idle/recording template PNGs (drawn in code from #55a Voice bars)
"$E" --render-app-icon <dir>          # <dir>/AppIcon.iconset, 16…1024 px (build.sh runs it, then iconutil → AppIcon.icns)
"$E" --transcribe-file <16k.wav>      # POSTs to APP_URL — creates a job in the live app; delete it afterwards
```

App icon: the console brand tile (white Voice bars on the #3d5af1 → #5b4be8 rounded tile), drawn by the binary
offscreen and packed with `/usr/bin/iconutil` — no converters. Preview: `dictate/mac/build.noindex/AppIcon.iconset/icon_512x512@2x.png`.
Mic picker hides virtual/aggregate inputs (e.g. "Microsoft Teams Audio"); built-in, USB, Bluetooth and unknown stay,
and a configured `MIC_DEVICE` always stays. The shown/hidden list is logged (`mic: N of M inputs shown: …`).

Accessibility: every paste logs `ax_trusted=… post_event=…` separately. While AX trust is false the app polls it
every 1 s; if it turns true in the running process but post-event access stays false (owner test 29 Oct: paste only
worked after a relaunch), an alert and a menu item "Restart Whisper Dictate to finish" relaunch the app (new
instance via NSWorkspace, then quit). Paste stays copy-only until then.

CLI flags never start the app, open the microphone or prompt. `--permissions` from a shell reports the
**terminal's** TCC grants (the responsible process), not the app's — use the menu of the launched app.

## Owner at the keyboard (interactive part)

Launch only through LaunchServices so TCC bills the app, not Terminal:
`open "dictate/mac/build.noindex/Whisper Dictate.app"` · log: `tail -f ~/.local/state/whisper-asr/dictate.log`.

1. Menu-bar icon (bars) appears, no Dock icon. Menu shows permissions and hotkey registration status.
2. Press and release ⌃⌥D / ⌃⌥T: the log shows `PRESSED` and `RELEASED` for each.
3. Menu → Request Microphone access → prompt names "Whisper Dictate". Then ⌃⌥D, speak, ⌃⌥D (toggle) or hold
   ⌃⌥D ≥ 0.4 s and release (hold): icon turns to the filled square while recording; log shows the take,
   `last-take.wav` in `$TMPDIR/whisper-asr/`, and the POST result. **This creates a job in the live app.**
4. Menu → Request Accessibility → tick Whisper Dictate in Privacy & Security → Paste test (focus TextEdit
   within 3 s): sample text appears, then the previous clipboard comes back.
5. Test notification (ad-hoc bundle + UNUserNotificationCenter). Spike window (SwiftUI built by swiftc).
6. Quit, `build.sh --force`, relaunch: do Microphone and Accessibility still work, or must they be re-granted?
