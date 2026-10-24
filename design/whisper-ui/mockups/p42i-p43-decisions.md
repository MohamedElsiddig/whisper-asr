# 42i + 43 — decisions (approved)

> This file records **only** #42i and #43. Both were **approved by the owner on 2026-10-24**
> ("approved for both mockups"), with the follow-ups in 42i-f (Uninstall) and the
> “unload Whisper while cleaning up” tick owned by the text-model/VRAM stage.
> Approved decisions are mirrored in `../decisions.md`.

## Approved 2026-10-24 — #42i Dictation setup card, #43 Clear all history

Design only. `web/`, `app/`, `dictate/`, `worker/` untouched; app not restarted. Both are injected into
the **real app** (localhost:8010, the running container) for the captures, so CURRENT is the app as it
is today. Captures `review-out/p42i-p43/` — 2×, light + dark; pairs composed at 5172 px (1280×800) and
10292 px (2560×1440), never downscaled. Spec + checklist: `p42i-p43.md`. Caveat: every count in the
mockups is sample data (1,284 recordings · 412 transcripts · 96 documents · 3.2 GB).

| # | Change | Decision | Owner's note |
|---|---|---|---|
| 42i-a | **Where the card lives: System → This machine**, full width, between *This machine* and *Containers*; the primary `Enable dictation` sits top-right in the card header (`.ch .end`), the card ends with a 11 px footer row so nothing is flush with the bottom edge. Also drawn as **Option B, first card in Wording** (`42i-wording-1280-*`): it has to live in a 495 px column there, so the shortcut rows and the footer wrap. **Recommended: This machine** — it is where the one-click worker install already lives, and Wording is "how words are written". | **approved** | |
| 42i-b | **One click does all four steps, and says which one failed.** `Enable dictation` → `Installing…` (chip only, no cancel) with four steps: *Whisper Dictate app* → `~/.local/bin`, *Application menu entry* → `whisper-dictate.desktop`, *Shortcuts* → `Meta+Alt+D · Meta+Alt+T`, *Start*; then `Ready`. A failed step names the exact path (`Couldn't write ~/.local/share/applications — the folder is read-only. Nothing else was changed.`), leaves the rest installed and offers `Retry`. A `What gets installed` disclosure on the first state lists the same four destinations, so nothing is a surprise. **Requires the host helper** — the web server is in a container and cannot write `~/.local` (checklist §1–5). | **approved** | |
| 42i-c | **Shortcut recorders instead of a copy-paste command.** Two rows (`Dictate`, `Translate → English`): `[Meta+Alt+D] [Change]` → dashed `● Press the keys… [Cancel]` → `[new chord] [Apply] [Cancel]` → saved. Conflict shows `That combination is taken by KWin — try another.` Saved by rewriting `X-KDE-Shortcuts` in the installed `.desktop` + `kbuildsycoca6` (the mechanism the owner verified). The manual path stays in the footer as text links (`Open Keyboard Settings`, `Copy command`), not as buttons at the bottom of the card. Defaults `Meta+Alt+D` / `Meta+Alt+T`; if the owner wants no defaults, both rows start empty with `Record`. | **approved** | |
| 42i-d | **Autostart on by default**, one checkbox row in the card (`☑ On  starts with the session`), written to `~/.config/autostart/whisper-dictate.desktop`. `Turn off` stops the app and removes the autostart entry + the two shortcut registrations, but keeps the app and menu entry so `Enable dictation` is instant next time (no reinstall). The card is Linux-only — on macOS the Swift menu-bar app owns dictation and the card is hidden. | **approved** | |
| 42i-e | **Button placement, stated as a rule.** Card actions live in the card header's top-right `.end` (as `Import`/`Export` already do in Vocabulary); a card never ends with a button on its bottom edge — it ends with a `.hint` footer; a destructive row's action sits at the row's right, vertically at its top. In the mockups the primary is 14 px inside the card's right edge and the last row keeps 11–15 px below it. | **approved** | |
| 43-a | **History block at the end of Settings (Storage & access), after Access**: a `History` subheading + one row (`Clear all history` / description / `Clear history…` danger-ghost button at the row's right, 13 px from the card edge). Reuses the card's own `.subh`/`.kv` so it cannot drift from Retention and Access. Description names what goes and what stays: `Deletes every recording, transcript and document, and clears both search indexes. Kept: workers, settings, vocabulary, providers.` | **approved** | |
| 43-b | **Confirm → progress → result, in place.** The existing `.confirm` alertdialog (`Delete all recordings, transcripts and documents? This can't be undone.` + `Search and the meaning index are cleared too. Workers, settings, vocabulary and providers stay.` + `Cancel` / `Delete everything`); then the confirm is replaced by `Deleting… 42%` with a bar and live counts (`540 of 1,284 recordings · 412 transcripts · 96 documents · 3.2 GB in total`); then a green `.fbar` `Deleted … — 3.2 GB freed.` A failure stops and reports the partial result (`Stopped at 812 recordings — …`) — no silent partial delete. The button is disabled while jobs run, with the count shown. | **approved** | |
| 42i-f | **Uninstall is separate from `Turn off`.** `Turn off` stops the app and removes autostart + the two shortcuts but keeps it installed; **`Remove dictation…`** (danger-ghost, in its own *Uninstall* row at the card's end, action at the row's right) opens a confirm: `Remove Whisper Dictate?` — `This removes the app, its menu entry, the two shortcuts and autostart. Your settings are kept unless you tick the box.` A checkbox **`Also delete my settings`**, default **off**. Then `Removing…` → `Removed` (card returns to `Not set up`, config kept). Removing settings deletes `~/.config/whisper-asr/dictate.conf` and the log folder; keeping them means a re-enable is instant. Step errors name the path and offer Retry. | **approved** | owner: keep the config, add the checkbox |
| 43-c | **Scope, written down.** Deletes the app's jobs, audio, transcripts, documents, the word-search index and the meaning index. Keeps workers, settings, vocabulary, providers and document prompts. Never touches files in `~/Downloads/whisper-asr` (the app's existing rule). The **worker's own SQLite job history is out of scope** for v1 (open question 6) — it lives on the GPU box and is pruned by its own retention. Also fixes the disabled-state defect found while drawing: `.btn.ghost.danger` out-specifies `.btn:disabled`, so a disabled destructive button still looks clickable (add `.btn.ghost.danger:disabled` to `styles.css`). | **approved** | |

Not proposed here: any change to the retention rules; a "delete one recording" flow (the History page
owns that); installing anything new on the host; a Wayland/KDE shortcut API other than
`X-KDE-Shortcuts` + `kbuildsycoca6`; a second confirm step (typing the word) for #43.

### Open questions (recommendations in **bold**)

1. Placement — **A · This machine** / B · Wording (both drawn)?
2. `Turn off` — **stop + drop autostart and shortcuts, keep the app installed** / uninstall everything?
3. Shortcut defaults — **`Meta+Alt+D` and `Meta+Alt+T` filled in** / both empty, owner records them?
4. Autostart — **on by default** / off?
5. The card on the owner's Mac — **hidden (the Swift menu-bar app)** / shown with its own steps?
6. Clear history and the worker — **app only (worker's own history stays)** / also clear the worker's SQLite?
7. While jobs run — **disable with the count** / delete only finished ones?
8. Keep the green "Deleted …" line until the page is left — **yes** / auto-hide after 6 s?

Answers are recorded here, one change at a time, and the approved ones move to `../decisions.md`.
