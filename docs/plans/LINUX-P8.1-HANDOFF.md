# Linux GTK app — P8.1 items 1–5: handoff to LAPTOP-B (written on the Mac, 11 Nov)

> **Purpose:** Handoff notes for the dictation extras in the GTK 3 Linux app. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Owner plan, 11 Nov: the Mac writes the Linux code and its unit tests; **LAPTOP-B pulls it, runs it on KDE Plasma
Wayland, tests it and fixes desktop-specific issues.** Nothing here was run on a real KDE session — every
desktop-dependent piece is small, isolated and listed below with how to check it.

- **Branch:** `worktree-agent-ab52d5c614f7abb0d` (not pushed, not merged, not deployed).
- **Commits (one per item):** `0ae037f` item 1 · `a29667c` item 2 · `9e0abcc` item 3 · `c687007` item 4 ·
  `47f0bd5` item 5 · `ea21f98` handoff/README · plus the review/QA fix commit (below).
- **Tests (Docker, `make dictate-linux-test`):** `test_whisper_dictate.py` 734 (590 before + 144 P8.1 from
  `test_p81.py`, which it imports so the Makefile line is unchanged; 3 skipped as before) · `test_dictate.sh` 179 ·
  `test_shared_vectors.py` 31 · `whisper-dictate --self-test` 87. All pass.
- **Files:** `dictate/linux/dictate_core.py`, `dictate/linux/whisper-dictate`, `dictate/linux/test_p81.py` (new),
  `dictate/linux/test_whisper_dictate.py`, `test_shared_vectors.py`, `test_dictate.sh` (test updates),
  `dictate/linux/dictate.conf.example`, `dictate/linux/README.md`, `dictate/testdata/tones.json` (`browsers.linux`).
  The installer (`worker/dictate-install.sh`) was **not** touched — see "Gaps" below.

## What was built

### Item 1 — dictation history (contract "P8.1 — Dictation history", Linux task)
- `TakeEngine.start()` makes a UUID v4 take id; the audio upload sends `X-Dictation-Id`, `X-Dictation-Client:
  linux/1.0.0`, `X-Dictation-Mode` (`dictate|translate|edit|assistant`), `X-Dictation-Target` (translate only) and,
  from item 2, the app labels. The answer's `X-Dictation-Id` (also on errors) replaces ours for every later call.
- `/v1/text/translate` and `/v1/text/cleanup` carry `X-Dictation-Id`.
- Report after each delivery (`delivery_report()` → `report_async()`, 2 s, daemon thread): `typed`→pasted/typed,
  xdotool Ctrl+V→pasted/ctrl-v, portal→pasted/portal, portal dialog said no→denied/portal, clipboard only→copied/
  clipboard + `reason: access`, nothing worked→failed + error; `delivered`, `total_sec`; clean-up `client-timeout`
  (+ sec, only when the client gave up with no answer) or `as-spoken`. No report without an answered id.
- Failed take on disk: `~/.local/state/whisper-asr/failed.wav` + `failed.json {id, mode, target}`, both 0600, the
  old json removed before the new audio (the Mac's W3 order). On the next app start the take is adopted
  (`_adopt_failed_take`) so **Retry Last Take** re-sends it with the same id; delivered = both files go.
- Tray **Recent Dictations ›** (last 5 via `GET /v1/dictations?limit=5`, refreshed at start, 2.5 s after each take,
  and at most once a minute at rest) + **Open Dictation History…** (`<APP_URL>/#/dictation`); history off → "Dictation
  history is off" + Turn On…; unreachable → Try Again. A click copies `text.copy` (never pastes) and shows the pill
  `Copied · App HH:MM`.

### Item 2 — tone per app (+ category auto-detect)
- `CLEANUP_STYLE`: `light|standard|formal|casual|plain|auto`; no dictate.conf yet = `auto`. Settings → Clean up →
  Style is a six-item menu picker (the 58c segments could not fit six) + an **Edit Tone per app ↗** row (Per app only).
- `style: auto` sends the app headers on `/text/cleanup` and `/text/translate`; an older app's `422 bad_style` →
  one retry with `light` (logged).
- The take's app (`ActiveWindow` in `whisper-dictate`, looked up on a worker thread right after the press, ≤ 0.6 s,
  never blocking): **KDE Wayland** → `core.kwin_active_window_script()` written 0600 to
  `$XDG_RUNTIME_DIR/whisper-asr/`, `org.kde.KWin /Scripting loadScript` → `/Scripting/ScriptN` (Plasma 6, else `/N`)
  `org.kde.kwin.Script.run` → the script `callDBus`es this app's unique bus name at
  `/com/whisperasr/Dictate/ActiveWindow` `Report(token, resourceClass, desktopFileName, caption)` → `unloadScript`.
  The caption is filled **only for a known browser** (`LINUX_BROWSERS`). **X11** → `xprop -root _NET_ACTIVE_WINDOW`,
  `xprop -id … WM_CLASS _NET_WM_NAME` (else `xdotool getactivewindow getwindowclassname`). **GNOME Wayland / other** →
  no app. `core.window_app()` finds the `.desktop` file (by desktop-file name, class, lower-cased class, else
  `StartupWMClass`) for `Name=` and `Categories=` (`X-Dictation-App-Category`, e.g. `Development%3BIDE%3B`).
- Browser site key: `core.site_from_title()` = the Mac's SiteHint rules, tested on `tones.json` titles; only the key
  (`gmail`, `slack`, …) is sent as `X-Dictation-Site`.

### Item 3 — edit selection by voice (Meta+Alt+E)
- Mode `edit`: tray **Edit Selection by Voice**, `whisper-dictate --edit`, socket verb `edit`, Hold-mode listener
  binding (`chords.edit`, default `Meta+Alt+E`), Press mode via `--register-keys` (below).
- At the press (worker thread): `core.read_primary_selection()` — `wl-paste --primary --list-types` (refuse
  `x-kde-passwordManagerHint` unread) then `wl-paste --primary --no-newline --type text`; X11 `xclip -selection
  primary -o -t TARGETS` / `-o`; 2 s each. Empty / password / >20 000 chars / no tool → the recording stops, nothing
  is sent, the pill says why.
- Instruction: `X-Dictation-Mode: edit`, no clean-up, cut to 500 characters at a word boundary. `POST /v1/text/edit
  {text, instruction, timeout_sec}` with `X-Dictation-Id` + app headers; `EDIT_TIMEOUT_SEC` (conf only) + 2 s.
- Paste only when verified (`DictateApp._edit_verifier`, worker thread): not a copy-only terminal
  (`edit.json copy_only.linux`), the primary selection still equals the original, and the focused app id is unchanged
  (a second KWin/X11 lookup). Else the result is copied (`terminal` / `moved`) and the document keeps the original.
- Pill (#74-3 adapted): `00:03 · Edit · “first words…”`, `Editing… 00:02 · “make it formal”` (× stops),
  `Replaced · Ctrl+Z to undo [Original] [Result]` (a second compact button), `Edited text copied · Terminal · press
  Ctrl+Shift+V`, `Not changed · <reason> [Result]`, `That isn't an edit`, `Edit took too long [Retry]` (re-runs the
  edit, never re-records), `No text model [Set Up]`, `Can't edit a password field`, `Select some text first`.
- Report: `done-edited` → pasted + `delivered: edited`; copied → `reason` + `edit.status: kept-original` (not for
  `access`); client gave up → `{delivered: none, edit: {status: client-timeout}}`.

### Item 4 — the assistant key (Meta+Alt+A)
- Mode `assistant`: tray **Ask Assistant** + **Show Last Answer…**, `--assistant`, socket verb, Hold binding,
  `--register-keys` entry. The command: `X-Dictation-Mode: assistant`, language auto, no clean-up, ≤ 500 chars.
- `core.AssistantSession`: `POST /v1/assistant` (wait 20 s, timeout 120 s), `202 running` polled every 1 s
  (`GET /v1/assistant/{id}`, the step shown in the pill), confirm/choose via `POST /v1/assistant/confirm`, × cancels
  (`POST /v1/assistant/{id}/cancel`), client deadline 125 s, a generation counter drops late answers; a new key press
  replaces the question.
- `AnswerCard` (GTK window, 360 px, takes the keyboard): understood line, meta, answer (scrolls after ~8 lines; RTL
  for Arabic), sources (open the console page), cloud note, **Read aloud** (disabled + reason without a voice) ·
  **Open** · **Copy ↩**; confirm card (Cancel / Go; documents or cloud Go needs Ctrl+Return or a click; 0.6 s
  stray-Return guard); choose card (keys 1–3). Open only ever launches `<APP_URL>` + a server-built `/#/…` path with
  the same scheme/host/port (`core.assistant_open_url`). Read aloud: `/v1/audio/speech` → `answer.wav` (0600) →
  `pw-play` (else `paplay`), Stop / Escape.
- Report: `{delivered: answered, assistant: {outcome}}` for copied / opened / spoken / dismissed; confirmed /
  declined; `client-timeout`.

### Item 5 — streaming preview
- `TakeEngine.start_preview()` → `core.PreviewStreamer` (daemon thread): open `POST /v1/dictations/{id}/preview`
  (MODEL, LANGUAGE, the vocabulary prompt, mode; 3 s), every `push_ms` (~400 ms) read the new samples of `rec.wav`
  past its `data` chunk header from the last offset (`wav_samples_since`, ≤ 5 s per push) and `POST …/audio?offset=N`
  (`audio/L16; rate=16000`, 2 s); stop at release **before** the upload (`finish()`), cancel, or a refused edit
  selection; the `DELETE` runs on its own thread. dictate / translate / edit takes; never the assistant.
- `PreviewTracker` = `preview.json` rules (seq, busy ≠ error, 5 s busy = paused, first error stops). `409
  preview_off` (console master switch) or an older app → no preview, no note; other refusals → `· no preview`.
- Pill (#76-1 A): two lines above today's row (`PREVIEW_EXTRA` 40 px, the window grows upward), settled words
  normal, changing words dimmed, all dimmed once paused or after release, RTL by the first strong letter.
- `PREVIEW=on|off` (dictate.conf; Settings → Recording → Show words while speaking; greyed with "Turned off in the
  console — System → Dictation → Live preview." when `GET /v1/dictations/preview/status` says off).

## Owner decisions (11 Nov) and open points
1. **Site key from the browser window title: KEEP** (owner, 11 Nov — overrides the contract's "no title read" for
   Linux). The caption is requested from KWin/xprop only for known browsers, matched in memory, and only the site key
   is sent; it is never kept or logged.
2. **Tray Recent Dictations rows stay WITHOUT words** (owner, 11 Nov): time · app · Copy (Linux W5 rule — the dbusmenu
   is readable by every process in the session); a click still copies the full text.
3. **`edit.via` = `primary`:** `core.EDIT_VIA` is now `"primary"`. backend-dev is adding `primary` to the server's
   accepted values in a matching commit; until that is deployed an edit take's report is answered 422 (fire and
   forget — the take itself is unaffected). Deploy the server change with or before this branch.
4. **Item 6 (remote server: pairing, API key per device, TLS pin, #77) has no Linux counterpart yet.** The GTK app
   still talks to `APP_URL` with `PASSWORD` only; pairing / TLS pinning for Linux is a later task.
5. **Installer follow-ups (worker/, out of this task's scope):** (a) Press mode: `worker/dictate-install.sh` binds
   only Dictate/Translate; the app's `--register-keys` writes the two extra hidden entries itself — the installer
   should adopt them (and remove them on uninstall); (b) `status`/`dictate.json` does not yet publish
   `shortcuts.edit` / `shortcuts.assistant` / `assistant.enabled` / `preview.enabled`; (c) the console's set_shortcuts
   for edit/assistant cannot reach Linux until the installer accepts them (the GTK rows are read-only meanwhile).
6. **No GTK design-review captures were made** (the UI follows the approved Mac designs #72–#76 adapted to the GTK
   pill/tray). LAPTOP-B should capture CURRENT vs NEW of the pill states, the card and the two Settings rows on KDE
   (light + dark) for the owner, per the design-review rule.
7. GNOME Wayland / no app found: the terminal check cannot run, so an edit there is pasted if the selection still
   matches. `dictate.sh` (the headless fallback) has no history headers, edit, assistant or preview.

## Review and QA fixes (11 Nov, one commit)
- **B1 (QA):** `X-Dictation-App-Category` is sent RAW on Linux (`Development;IDE;`, only `A-Z a-z 0-9 ; . _ -`
  and space kept, ≤ 80) — the percent-encoded value never matched the server's mapping. backend-dev also makes the
  server unquote it.
- **W1:** the preview's open headers are built when the open is sent; the preview thread waits at most 0.8 s for the
  press's app lookup (`TakeEngine.set_app`), so the open carries the app labels.
- **W2:** without `XDG_RUNTIME_DIR` the runtime dirs are per user (`/tmp/whisper-asr-<uid>`,
  `/tmp/whisper-asr-dictate-<uid>`, `dictate.sh` matches). The KWin script and Read aloud's WAV are written with a
  random name, `O_CREAT|O_EXCL|O_NOFOLLOW`, 0600, into a dir checked to be a real 0700 directory owned by this user
  (refused otherwise); the WAV is removed when playback ends or stops.
- **S1:** a `Report` is accepted only from KWin's own bus name (`GetNameOwner("org.kde.KWin")`) with a pending token;
  the slot is taken under the lock, once (anything else gets `AccessDenied`).
- **S7:** a KWin that never answers within 0.6 s counts as a failure; after three the lookup rests 60 s, then asks
  KWin again (a further failure rests again).
- **Re-review (second fix commit):** the take folder, the take lock, the pid file and the command socket now also go
  through the private-folder check (a symlink or another user's folder is refused; our own folder with a loose mode is
  tightened to 0700); `dictate.sh` checks its take folder the same way (`[ -O ]`, not a symlink, `chmod 700`) and only
  forwards to a socket in a folder it owns; a Read aloud WAV is removed when the player cannot start, and an earlier
  one before a new one is written; the preview logs (no content) when its wait for the app lookup runs out. Desktop
  files are matched by their exact name, so a case-insensitive file system can no longer turn `code` into `Code`.
- **Upgrade note for the installer:** without `XDG_RUNTIME_DIR` the runtime folders moved from `/tmp/whisper-asr` and
  `/tmp/whisper-asr-dictate` to the per-user names above, so an old running instance's socket is no longer found by
  the new `dictate.sh` / `--toggle`. The installer must stop (restart) a running old instance on upgrade. With
  `XDG_RUNTIME_DIR` set (every normal KDE session) nothing moved.

## Install / restart on the laptop
1. `git fetch` and check out / merge the branch (after the owner's go and a code review), then `make dictate-linux-test`
   in Docker as usual.
2. Refresh the installed copy: console → System → Dictation → **Enable dictation** again (the installer copies
   `dictate_core.py`, `whisper-dictate`, `dictate_evdev.py`, `paste_portal.py` to `~/.local/share/whisper-dictate/`
   and restarts the app), or `sh worker/dictate-install.sh stop && sh worker/dictate-install.sh start`
   after the files are copied.
3. Make sure `wl-clipboard` (`wl-paste`), `xprop` (X11 only) and `pw-play` are present (`which wl-paste pw-play`).
4. Press mode only: `whisper-dictate --register-keys`, then sign out/in (or bind `whisper-dictate --edit` /
   `--assistant` in System Settings → Shortcuts → Add Command). Hold mode: nothing to do.
5. Watch `~/.local/state/whisper-asr/dictate.log` while testing (it must never contain dictated words, selections,
   window titles or answers).

## KDE test checklist (LAPTOP-B, Plasma 6 Wayland; tick each)
**Item 1 — history**
1. Dictate one sentence into Kate. Log: `POST /v1/audio/transcriptions -> HTTP 200`, then `report: delivered, paste,
   total_sec -> HTTP 200`. Console → Dictation: the entry shows client Linux, the app (Kate) and "Pasted".
2. Do NOT stop the live CUDA worker (it serves Home Assistant / Hermes). Instead set Settings → Connection → App URL
   to a closed port (e.g. `http://127.0.0.1:8019`), Apply, dictate: pill "Can't reach the app / Retry".
   `ls -l ~/.local/state/whisper-asr/` shows `failed.wav` and `failed.json` as `-rw-------`.
3. Quit the app (`whisper-dictate --quit`), start it again, put the real App URL back: tray **Retry Last Take** is
   there; click it — the text is pasted, the console shows ONE entry whose id equals `failed.json`'s `id` (read it
   before the retry), and both files are gone. (Optional, worker-offline variant on a test app instance only: the
   entry then shows `attempts: 2`.)
4. Tray → Recent Dictations: 5 rows `HH:MM · App · Copy`; click one → pill `Copied · App HH:MM`, Ctrl+V pastes it.
   **Open Dictation History…** opens `/#/dictation`. Turn history off in the console → the submenu says so.

**Item 2 — tone per app**
5. Log after a press: `app lookup: kwin` at start, then `app lookup (kwin): an app in N ms` (N < 600). If it says
   `KWin did not answer`, check `qdbus6 org.kde.KWin /Scripting` and the journal (`journalctl --user -b | grep -i
   kwin`) — the risky part is `register_object` + `callDBus` back to our unique name.
6. Settings → Clean up: Clean up On, Style **Per app**. Dictate into KMail/Thunderbird (Formal), Konsole (Plain),
   a chat app (Casual). Console → Dictation shows the app and the tone; Tone per app → Recent apps lists them with an
   auto-detected category for an app not in the built-in list.
7. Firefox/Chrome with a Gmail tab focused: the entry's site is `gmail`; the log has no title text.
8. (X11 session, if available) repeat 5–6: `app lookup (x11)`.

**Item 3 — edit**
9. Select a sentence in Kate, press Meta+Alt+E (Hold mode: hold it), say "make it formal", stop. The pill shows the
   first words while listening, then `Editing…`, then `Replaced · Ctrl+Z to undo`; the selection is replaced;
   Ctrl+Z restores it; **Original** / **Result** copy.
10. Select text in Konsole, edit: `Edited text copied · Terminal` and nothing typed into the terminal.
11. Select text, press, then click into another app while speaking: `Edited text copied · Selection changed`.
12. Nothing selected: `Select some text first`. A KeePassXC entry on the clipboard does not matter; a password
    field: nothing selected → same message.
13. Arabic selection, "translate to English": RTL preview in the pill, result pasted intact (portal path).
14. Press mode: `--register-keys`, sign out/in, check System Settings → Shortcuts lists "Whisper Dictate — Edit
    selection" on Meta+Alt+E; one press = one take (no double start).

**Item 4 — assistant**
15. Meta+Alt+A, "summarise my last recording": `Thinking…` / the step, then the card. Return copies (not within the
    first 0.6 s), Escape closes, Open opens the recording in the browser at `<APP_URL>/#/job/…`.
16. "generate documents for my last recording": confirm card; plain Return does nothing; Ctrl+Return or a click on
    Generate goes; Cancel declines.
17. An ambiguous name: choose card, keys 1–3 pick.
18. Arabic question: the answer reads right to left. With a voice installed: Read aloud plays via pw-play; Escape
    stops. With none: Read aloud is greyed with the reason.
19. Check the card takes keyboard focus on Plasma (focus-stealing prevention may block it — if so, note it; clicking
    the card must still work).

**Item 5 — preview**
20. Dictate 10 s of English: words appear within ~1 s of speech, the pill grows upward (it must stay on screen above
    the panel), changing words dimmed; at release the words stay dimmed under `Transcribing…` and the pasted text is
    the normal final transcript.
21. Arabic: words right-aligned, RTL.
22. Console → System → Dictation → Live preview off: no words, no "no preview" note; Settings → Recording row is
    greyed with the console sentence. `PREVIEW=off` in dictate.conf: no `/preview` calls in the log.
23. Pick a cloud worker or Parakeet + Auto: `· no preview` on line 2, the take still pastes.
24. **CUDA worker run time and Home Assistant:** while dictating a 30 s take with the preview on, run an Assist
    command from Home Assistant: it must answer with at most one preview run of extra delay (the server answers
    `busy` to the preview while HA works; the pill may show `preview paused` after 5 s). Note the first-words latency
    and the HA response time with the preview on vs off (`PREVIEW=off`).
25. Confirm the WAV header assumption: `head -c 64 $XDG_RUNTIME_DIR/whisper-asr-dictate/rec.wav | xxd` during a take
    shows `RIFF…WAVEfmt …data`; the preview finds the `data` chunk wherever it is.

**Privacy (all items)**
26. `grep -i` the log for a word you dictated, a selected word, a window title and an answer word: none must appear.
