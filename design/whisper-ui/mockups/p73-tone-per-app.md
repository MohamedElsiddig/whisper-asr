# #73 — Tone per app (P8.1 item 2) — spec

Design only: no `web/`, `app/` or `dictate/` change. Plan: `docs/plans/P8.1-PLAN.md` → Item 2 (owner, 10 Nov: "approve for all" —
tones Light / Standard / Formal / Casual / Plain + Off per rule; Plain = rules only, no model; browsers B (Mac site hint
from the window title, only the site key leaves the Mac); rules edited in the console, Mac Style gets "Per app" + a link;
"Per app" is the default for new setups, the owner's Light stays; a rule never turns clean-up on; console placement = this review).

Prototype `changes/73-tone-per-app.js`, captures `review-out/p73/` (`tools/p73-review.cjs` for the console,
`tools/p73-mac.cjs` for the Mac). Base = the current web source (#71 layout d + #72 Dictation page, built and live) in a
`VITE_MOCK=1` Vite in Docker; read-only (non-GET aborted, provider `/models` and `/test` stubbed). The takes, apps, counts and
rules are **[sample]**; the text model (`sample-7b-instruct`) and GPU sharing answers are stubs because the mock has no route.
Mac CURRENT = the installed app's own offscreen render (`WhisperDictate --render-p58`), NEW = that render with only the Style
row and the header chip redrawn.

## 1. Who and what

The owner dictates into Mail, Slack, a terminal, Notes. Today one style (Light) is used everywhere. Goal: the clean-up "sounds
right" for the app without thinking — formal in email, casual in chat, untouched in code — and when it doesn't, one place to
fix it. At a glance: *what tone does each kind of app get, and what are my exceptions*. Secondary: the exact app ids, the
browser site list, the tone definitions.

## 2. Changes (one image set each; recommended order 73-1 → 73-2 → 73-3 → 73-4 → 73-5)

| # | Change | Effort · impact |
|---|---|---|
| 73-1 | **Where the rules live**: A (recommended) a *Tone per app* tile + section in System → Text & documents, Wording group, after Text model · B a *Tone per app* row in System → Machines & models → Dictation, *Edit…* opens the same editor inside the card | S (A) / M (B) · high |
| 73-2 | **The editor**: default tone, built-in categories read-only with *Change*, your rules, recent apps with one-click *+ Rule*, *Try an app*; states | M · high |
| 73-3 | **Dictation card Clean up row** for Style = Per app: `On · Per app` · `3 rules · others Light` · link *Tone per app* | S · medium |
| 73-4 | **Dictation page**: the applied tone on each take's clean-up / translate step, why in the opened take | S · medium |
| 73-5 | **Mac Settings → Clean up → Style**: a pop-up (Per app · Light · Standard · Formal · Casual · Plain), Per app hint + *Edit Tone per app ↗*; header chip `Clean up · Per app` | S · medium |

## 3. 73-1 placement

| | **A · Text & documents → Wording → Tone per app (recommended)** | **B · Dictation card row + editor in the card** |
|---|---|---|
| Where | its own tile next to *Text model* (Wording group); URL `#/system?tab=text&sec=tone-per-app`; crumb `System / Text & documents · Tone per app` | row after *Clean up* in the Dictation section: `email Formal · chat Casual · code Plain · others Light · no rules [Edit…]`; the editor opens under the row |
| At a glance | the tile says `● 3 rules` / `○ No rules` + `email Formal · chat Casual · code Plain · others…` without opening it (#71-11) | the row summary, only once the Dictation tile is open |
| Fits the model | the rules are server-side, shared by Mac and Linux, next to the model they steer (Wording owns the clean-up model, prompts and GPU sharing) | the Dictation card is "this machine's dictation app" (shortcuts, permissions, uninstall); the rules aren't per machine |
| Always reachable | yes | **no** — the Dictation section is hidden on a host that isn't Mac/Linux and only shows rows in its ready/off views (install, error, removing views have no rows) |
| One primary per view | yes (Save, top-right of its card) | no — the card's *Open app* primary + the editor's *Save* in one card |
| Card length | unchanged | the Dictation card grows from ~9 rows to ~30 while editing (phone: ≈ 2 000 px more) |
| Mac link target | stable: `…?tab=text&sec=tone-per-app` | needs a new "open the editor" URL flag |
| Effort | S (one tile + one card, the #71 SectionLayout already does it) | M (an inline editor inside a card that has 6 view states) |

**Recommendation: A.** The rules are app-wide settings for the clean-up model, so they belong beside *Text model*; a tile
shows their state without opening anything, it is reachable on every host, and it keeps one primary per view. The Dictation
card still points there: its Clean up row (73-3) says `On · Per app` and links *Tone per app*. B's only advantage — being next
to the Clean up row — is covered by that link.

## 4. 73-2 the editor (section card `Tone per app`)

Header `.ch`: **Tone per app** · note *how dictation clean-up sounds in each app* · right: **Save** (primary; disabled with
title "No changes" until something changes; `N unsaved changes` + *Cancel* when dirty). One explicit Save for the whole card
(same model as #71-8's Transcription defaults): a rule list is easy to half-edit, and the `PUT` is a full replace.

Body `.kv` (150 px labels; content capped at 1 120 px so tables don't stretch across 1 960 px):

| Row | Shows | Notes |
|---|---|---|
| Default tone | `select` Light · Standard · Formal · Casual · Plain (no Off) + "apps with no rule and no category · Light is today's style" | `settings.default`; Off is refused by the API |
| Built-in | table *Category · apps* / *Tone* / action. Email (Mail, Outlook, Spark, Thunderbird · sites Gmail, Outlook) **Formal** · Chat (Slack, Messages, WhatsApp, Teams, Telegram, Discord, Signal · sites Slack, WhatsApp, Teams, Discord) **Casual** · Code & terminals (Xcode, VS Code, Cursor, Zed, Sublime Text, JetBrains IDEs, Terminal, iTerm2, Warp, Ghostty, kitty, Alacritty) **Plain** · Browsers (Safari, Chrome, Firefox, Arc, Edge, Brave · a known site follows its category, other sites the default) **Default (Light)** | read-only tone tag + **Change**; Change swaps the tag for a `select` (tones + `Default (…)`) and the button for **Reset**; a line under the table says `Chat: was Casual · not saved yet`. App names come from `builtin.apps` (the Mac list on a Mac host; the full list in a `title`) |
| Your rules | table *App or site* (name + mono id) / *Tone* `select` (tones + `Default (Light)`) / ✕ remove (`aria-label="Remove the rule for Notes"`), kept in the order given. Under it the add row: input `App id (com.apple.Notes) or site:gmail` (datalist of `seen` + built-ins) · tone select (default Standard) · **Add rule** | empty: dashed box **No rules yet.** "The built-in categories and the default tone cover every app. Add one from Recent apps below, or type an app id." Duplicate → inline red line "Notes already has a rule (Standard) — change it in the list." (`aria-invalid`) |
| Recent apps | table *App · takes (90 days)* / *Gets today* / action, from `seen` (≤ 50, most takes first): name, `23 takes · com.apple.mail`, the tone it gets **with the saved settings** (`Formal  Email (built-in)`, `Light  default`, `Standard  your rule`), **+ Rule** | **+ Rule** adds a rule row preselected with the tone the app gets now and focuses its select (one click to add, one to choose). Apps with a rule say *Has a rule*. Site keys show as `Google Chrome · Gmail` / `site:gmail`. Empty: "No dictations in the last 90 days. Apps appear here after you dictate into them (with Keep dictation history on)." |
| Try an app | input (same datalist) → `→ [Formal] Email (built-in site Gmail)` (`role=status`) | `POST /api/dictation/tones/resolve` on change (debounced 300 ms); resolves the **draft** settings client-side first so unsaved edits show, the server call confirms on Save |
| footer `.hint` | "Applies when Whisper Dictate's Style is **Per app** (Settings → Clean up), on the Mac and Linux. A rule never turns clean-up on." + `▸ How tones work` disclosure | the disclosure lists Light / Standard / Formal / Casual / Plain / Off in one line each, and the order: your rule → built-in site or app category → default tone; "Code, paths, URLs and e-mail addresses are never changed in any tone." |

Tile (A): `Tone per app` · chip `● 3 rules` (ok) / `○ No rules` (off) · value `email Formal · chat Casual · code Plain · others Light`
(the four effective category tones + default; truncated with ellipsis like every tile).

### States (#71-11 pattern; `p73-2S-states-*`)

| State | Section | Tile |
|---|---|---|
| Loading | header + fixed-height skeleton rows (`.sload/.skg/.skrow`), `aria-busy` | skeleton chip |
| Error | `.serr` red strip "Couldn't load Tone per app: <reason>." + **Try again** | `● Couldn't load` (bad) |
| Dirty | `1 unsaved change` · Cancel · **Save** | unchanged until saved |
| Saving | `Saving…`, Save disabled `Saving…` | — |
| Saved | `✓ Saved` (green, `role=status`, 2 s), Save disabled | new count |
| Save refused (422) | the API's reason under the header in red (`Rule 2: duplicate app`), the offending row `aria-invalid` | — |
| Duplicate on Add | inline red line under the add row | — |
| No recent apps | dashed empty box (above) | — |
| Changed elsewhere (#69 `settings` topic, key `dictation_tone`) | amber strip "Changed elsewhere — someone saved Tone per app in another tab. Your edits are kept." + **Reload** (owner's #69 rule: never overwrite a form) | — |
| Long content | ≤ 200 rules: the rules table scrolls inside its box past 12 rows; long ids ellipsis with `title` | — |

## 5. 73-3 Clean up row (Dictation card)

`dictate.json` publishes `style: "auto"` when the Mac's Style is Per app. The row: `[✦ On · Per app]` (ok pill) ·
`sample-7b-instruct · 3 rules · others Light · as spoken after 15 s` · link **Tone per app** (replaces *Wording* here: the
section sits in the Wording group, beside the model). `STYLE_WORD` gains `casual → Casual`, `plain → Plain`, `auto → Per app`.
With no rules: `… · no rules · others Light`. Translate-only key: `Only the translate key · Per app`. Off / Cloud / No text
model rows unchanged. The rule count comes from `GET /api/dictation/tones` (read only when Style is Per app).

## 6. 73-4 Dictation page

The clean-up (or translate) step carries the tone the server resolved (`steps.*.tone`):

| Row strip (desktop) | Opened take → Steps |
|---|---|
| `✓ Cleaned up  Formal · Mail` | `Formal · Mail — built-in: Email · 2.4 s` |
| `✓ Cleaned up  Casual · Slack (site)` | `Casual · Slack (site) — built-in site in Google Chrome: Chat · 1.9 s` |
| `✓ Cleaned up  Plain · Terminal` | `Plain · Terminal — built-in: Code & terminals · rules, no text model` |
| `✓ Translated → English  Standard · Notes` | `… — your rule · 1.2 s` |
| `– Not cleaned  Off · 1Password` | `… — your rule — pasted as spoken` (muted dash, not a warning: it's the owner's choice; status stays *Pasted*) |
| `✓ Cleaned up  Light · default` | `… — no rule or category for Pages` |
| `✓ Cleaned up  Light` (a take from before Tone per app, no `tone`) | `… — before Tone per app: the style the app sent` |

Words: `<Tone> · <where>`; *where* = the app name, `<Site> (site)` for a site key, `default` for the default tone. The source
(`built-in: <Category>`, `built-in site in <browser>: <Category>`, `your rule`, `default`) only in the opened take.
**Phone**: the row strip is hidden (#72), so the tone word joins the meta line after the app (`Mail · Formal · Mac · Dictate · 6.2 s`).
Search (`q`) also matches the site key (contract). Re-run clean-up keeps "the entry's last style"; a later option to re-run with
*Per app* is not in this review.

## 7. 73-5 Mac Settings → Clean up

- **Style** becomes a pop-up (six choices don't fit the segmented control at 480 pt): `✓ Per app  rules in the console` ·
  — · `Light  today's style` · Standard · Formal · Casual · `Plain  no text model`.
- Per app hint (3 lines, 11 pt secondary): "**Per app** — picks the tone from the app you're dictating into: / email Formal ·
  chat Casual · code and terminals Plain · others Light. / The rules live in the console, shared with the Linux app." + link
  **Edit Tone per app ↗** right-aligned under the pop-up (same style as *Open Wording ↗*), opening
  `<app_url>/#/system?tab=text&sec=tone-per-app` (A) — the Mac never reads the rules (no `/v1` route), so the hint text is fixed.
- One style chosen: today's hint + example for that style; Casual: "Keeps contractions and your phrasing; no full stop after a
  one-line message." e.g. "yeah sounds good see you at ten" → "yeah sounds good, see you at 10"; Plain: "Removes um, uh and
  repeated words only. No text model, instant." e.g. "um git git status" → "git status".
- Header chip: `✦ Clean up · Per app`. Pill / log: unchanged (the tone is visible on the Dictation page).
- An older server answering `422 bad_style` → the app retries once with Light (plan §3) and the hint gains an amber line
  "This Whisper ASR is older — Per app falls back to Light until it's updated."
- New setups default to Per app; the owner's existing `CLEANUP_STYLE=light` stays (owner answer).
- GTK (LAPTOP-B): `Gtk.DropDown` with the same items, words and link (parity, built on the laptop).

## 8. Accessibility

- Every tone is a word; colour never carries it (the tags are neutral; Off is a dashed outline *and* the word Off).
- Built-in *Change* buttons are labelled `Change the Chat tone`; selects have `aria-label`s (`Chat tone`, `Notes tone`); remove
  buttons name the app. *Try an app* result is `role=status`; Saved is `role=status`; errors `role=alert`.
- Tables are `role=table` grids on desktop and stacked rows on a phone; targets ≥ 28 px desktop (`.btn.sm`, as the rest of
  System) and 44 px on a phone (selects, inputs, + Rule, ✕). No horizontal page scroll at 390 (measured 0 px on every capture,
  `review-out/p73/measure.json`).
- Contrast: tags use `--text-2` on `--inset` (light 15:1, dark 11:1); muted lines use `--muted` (≥ 4.5:1 both themes).

## 9. Implementation checklist (frontend-dev / Mac, after the owner's decisions)

1. `api/types.ts`: `Tone`, `ToneSettings`, `ToneAnswer {settings, builtin, seen}`, `tone?: {source, match}` on
   `steps.cleanup` / `steps.translate`, `cleanup.status` `skipped`, `app.site`; `api/client.ts` `tones()`, `saveTones()`, `resolveTone()`.
2. `lib/tones.ts` (pure, unit-tested): `resolve(settings, builtin, appId, site)` mirroring the server order (for the draft
   preview and *Gets today*), `toneWords(step, app)` → `{short, long}` for every row of §6, `tileSummary(settings)`.
3. A: `lib/systemSections.ts` add `{ id: "tone-per-app", title: "Tone per app" }` to the Wording group; `System.tsx` panel
   `<TonePerAppCard />` (new `components/TonePerApp.tsx`) with `useTileReport`. B (if chosen): a row in `DictationCard.tsx` +
   the same component inline.
4. Reuse `.card/.ch/.kv/.sel/.btn/.schip/.serr/.sload/.skel/.hint`, `ChangedElsewhere`, `useChange("settings")` (key
   `dictation_tone`); new CSS only for the tone tag and the 3-column table (`p73-*` in the prototype → `.tone`, `.ttbl`).
5. `DictationCard.tsx` `STYLE_WORD` += casual/plain/auto; `cleanupDd` for `auto` per §5 (reads the rule count).
6. `DictationEntry.tsx` / `lib/dictations.ts` `stepsOf`: tone words per §6; Off = neutral dash step; phone meta word.
7. Tests (vitest): resolve order (rule > site > category > default, `default` follows the default), tile summary,
   every §6 row, + Rule preselects the current tone, duplicate refused, dirty/Cancel/Save, 422 shown, changed-elsewhere kept,
   empty/loading/error, 390 px no overflow.
8. Mac (S4): `Settings.swift` Style → pop-up per §7 (`CleanupStyle` + casual/plain/auto), hint + link, header chip; tests with
   `FakeApp`. Linux GTK parity on the laptop.

## 10. Re-running the captures

```sh
docker run -d --name p73-mockvite -p 127.0.0.1:5174:5174 -v "$PWD/web:/web:ro" -v p73-web-nm:/web/node_modules -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p73-mockvite)   # Vite refuses host.docker.internal
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p73-review.cjs      # ONLY=1A,1B,2,2S,3,4 · THEME=light
"$HOME/Applications/Whisper Dictate.app/Contents/MacOS/WhisperDictate" --render-p58 <dir>   # then copy 58a-full-cleanup-*.png to review-out/p73/src/
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p73-mac.cjs
docker rm -f p73-mockvite && docker volume rm p73-web-nm
```
