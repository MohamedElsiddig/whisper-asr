# #58 · Dictation clean-up + GPU sharing control (design only)

**Status:** proposed 2026-10-29, nothing built. `web/`, `app/`, `worker/`, `dictate/`, `docs/` untouched; captures are
read-only (non-GET aborted, provider models/test stubbed, `/Users/<name>` masked, no job ids needed).
Behaviour, keys and defaults follow **`docs/plans/GPU-SHARING-PLAN.md` §3–§4 and §6** (architect, 29 Oct); where this spec and
the plan differ, the plan wins until the owner decides.

Files:
- Sheet `p58-dictation-cleanup.html` (self-contained, light/dark toggle, #55 skins + fonts reused verbatim)
- Icons `p58-icons/cleaning.svg` (18 pt template) · `p58-icons/whisper-dictate-cleaning-symbolic.svg` (16 px, Linux tray)
- Console prototypes `../changes/58e-gpu-sharing.js` · `../changes/58f-dictation-cleanup-line.js` (run after `55e-mac-dictation-card.js`)
- Captures `../review-out/p58-dictation-cleanup/` · script `../tools/p58-review.cjs` (+ `p58-probe.cjs`)

Sample data: model sizes, free memory, swaps, transcripts, laptop rows (gpu-laptop, qwen3.8-4b). The live Text model id and
the live "Unload Whisper while cleaning up" value are real.

## Shared rules (Mac and Linux identical)

| Item | Value |
|---|---|
| Keys (`dictate.conf`) | `CLEANUP=off\|on\|translate-only` (default **off**) · `CLEANUP_STYLE=light\|standard\|formal` (default **light**) · `CLEANUP_TIMEOUT_SEC` 3–120 (default **15**) |
| Text model | the app's System → Wording model, read-only in the dictation app; cloud source refused (“Cloud isn't used for dictation”) |
| GPU sharing | **not** a dictate.conf key: the app's one `gpu_share_policy`, shown and changed through `/api/gpu-share` |
| On failure | raw text typed + `Pasted as spoken — <reason>` + Retry (copies the cleaned text, never pastes twice) — plan decision 2, open |
| Dictionary echo | client guard always on: `Didn't paste` / `That sounded like your dictionary list`, nothing typed |

## Changes

| # | Change | Effort | Best image |
|---|---|---|---|
| 58a | **Mac Settings D1 — "Clean up" page** after Language & Model (sparkle tile, purple). Group *Clean up dictated text*: `Clean up` seg Off · On · Only the translate key; `Style` seg Light · Standard · Formal with a one-line hint and an example (`“um so we uh we meet tuesday” → “So we meet Tuesday.”`); `If the text model is slow` — `Paste the text as spoken after [15] s`. Group *Text model*: read-only `● gemma-4-26b-a4b-qat · LM Studio` + `Open Wording ↗`; `GPU sharing` seg Off · Smart · Always swap, `Smart — frees Whisper only when the text model doesn't fit.` + `Always swap: before every clean-up · Off: never · same setting as System → Wording.` Footer note `Dictionary terms are kept, and a take that is only your dictionary list is never pasted.` Status header gains chip `✦ Clean up · Light`. States: `No text model set up` + `Set Up in Whisper ASR…`; `Cloud isn't used for dictation` + `Open Wording…`; Clean up Off dims Style and the slow row. | M | `58a-mac-settings-{light,dark}.png`, crop `58a-crop-new-*` |
| 58b | **Mac pill states** (300 × 56 HUD, unchanged shell): `Cleaning up…` / `00:02 · gemma-4-26b` + `As spoken` (a11y/tooltip *Paste as spoken*; purple bar = the timeout budget) → `Done · cleaned up` + Copy; timeout → `Pasted as spoken` / `Clean-up took too long` + `Retry` (tooltip *Retry clean-up — copies the cleaned text*) → `Cleaned text copied` / `Press ⌘V to use it`; `Pasted as spoken` / `No text model — set one in Wording` + `Set Up`; `Pasted as spoken` / `Couldn't clean up: <reason>` + Retry; `Didn't paste` / `That sounded like your dictionary list` (red title, book glyph); optional GPU sub-line `freed Whisper · 1.6 GB · 0.6 s`. **Menu-bar icon** `cleaning` = the transcribing tile + sparkle badge (same knock-out as translating/error). | M | `58b-mac-pill-{light,dark}.png` |
| 58c | **GTK Settings L1 rounded — the same page** (`Clean up` between Language & Model and Recording), same words; `Gtk.Box.linked` radio buttons, `Gtk.SpinButton`, `Gtk.LinkButton`, approved `.wd-group` cards; Apply writes dictate.conf and sends GPU sharing to the API. | M | `58c-gtk-settings-{light,dark}.png`, crop `58c-crop-new-*` |
| 58d | **GTK pill — the same nine states**, Ctrl+V; tray `whisper-dictate-cleaning-symbolic.svg`. | S | `58d-gtk-pill-{light,dark}.png` |
| 58e | **Console System → Wording, Text model card**: the `Unload Whisper while cleaning up` switch becomes `GPU sharing` Off · Smart · Always swap (same `.p44tick` slot), three one-line hints (chosen one in full colour), the **migrated value** line (`Set to Off from your old … switch (it was off). New installs start on Smart.`), domain line `● Shares memory with LM Studio on this machine · 31 of 48 GB free` + `Change` (other states: *different machines, nothing to share* — seg disabled; *free memory unknown — Smart frees only Whisper*), `Models we may unload` select (default `None — only models this app loaded`), `Loaded in LM Studio now` + Unload / Force unload (56d4 confirm), `Recent GPU swaps` (3 lines, #56i wording), 8 GB tip `A 2B text model (e.g. qwen3.5-2b) fits next to Whisper on this 8 GB card…`, footer `One setting for clean-ups, dictation and Home Assistant…`. Hidden as the 54d tick was (LM Studio < 0.4.0, worker offline); Built-in maps to the band copy; Ollama/cloud hidden. | M | `58e-wording-zoom-desktop-{light,dark}.png`, states `58e-states-{a,b,c}-*` |
| 58f | **Console Dictation card (55e) — one `Clean up` row** after Shortcut mode: `✦ On · Light` + `gemma-4-26b-a4b-qat · as spoken after 15 s` + `Wording`; Off (default) `Off · pasted as spoken · change it in Whisper Dictate → Settings → Clean up`; `No text model` + `Set up in Wording`; `Cloud not used` + `Open Wording`. Read-only (the setting lives in the app). | S | `58f-card-zoom-desktop-{light,dark}.png`, states `58f-states-*` |

Recommended order: 58e (the shared base) → 58a → 58b → 58c → 58d → 58f.

## Accessibility / layout notes

- Segs are `role=group` with `aria-pressed`; the disabled seg (different machines) keeps its words, the reason is the line below.
- Pill states differ by glyph (sparkle / struck lines / info / book) and words, never by colour alone; button labels are short
  (`As spoken`, `Retry`) so the second line never truncates at 300 px, full names as tooltip and accessible name.
- Console: 32 px controls desktop, 40 px at ≤ 700 px; the block drops its 132 px indent on phone; `scrollWidth` = viewport.

## Open questions (recommendation in bold)

1. **Fallback on timeout/failure** (plan decision 2): **paste the raw text and say `Pasted as spoken — <reason>` + Retry
   (copies)** / paste nothing and keep the take for Retry.
2. GPU sharing editable from the dictation Settings: **yes, same API setting, with "same setting as System → Wording"** / read-only there with a link.
3. Defaults: **Clean up Off until tested, Light, 15 s** (plan) — the 29 Oct brief said 3 s; confirm 15 s.
4. `Only the translate key` label for `translate-only`: **keep** / rename (plan decision 4).
5. Menu-bar/tray icon while cleaning up: **new sparkle-badge shape** / reuse transcribing.
6. Console label: **`GPU sharing`** (matches Mac/GTK) / the plan's "Share memory with Whisper".
7. `Models we may unload` empty means **only models this app loaded** (plan decision 7) — 56d's hint said "empty = any";
   align 56d's wording to this when built.
8. Late cleaned text after `Pasted as spoken` (timeout): **only via Retry (copies)** — the earlier "Copy cleaned when it
   arrives" idea is dropped in favour of the plan's single Retry path.

## Implementation checklist

- Mac: `CleanupPage` in the D1 sidebar (after Language & Model), segs = `NSSegmentedControl`, seconds = `NSTextField` + stepper
  3–120; GPU sharing reads/writes `/api/gpu-share`; header chip from `CLEANUP`/`CLEANUP_STYLE`; template PDF from
  `p58-icons/cleaning.svg`; pill states table above (strings verbatim), budget bar = `CLEANUP_TIMEOUT_SEC`.
- Linux: same page in L1 (`Gtk.Box.linked` radios, `Gtk.SpinButton`, `Gtk.LinkButton`), tray icon
  `whisper-dictate-cleaning-symbolic.svg`, same pill strings with Ctrl+V / the When-to-paste chord. **LAPTOP REQUIRED.**
- Console: `GpuSharing.tsx` replacing the `.p44tick` block in `TextModel.tsx`; CSS from `58e-gpu-sharing.js` (`.p58gpu`);
  `DictationCard` darwin/linux row from `58f`. Tests: migration display (true → Always swap, false → Off, unset → Smart),
  hidden states (LM < 0.4.0, worker offline, Ollama/cloud), other-machine disables the seg, Force unload confirm focus,
  phone 390 no sideways scroll; `textmodel-builtin.test.tsx:155` checkbox name changes → update the test.
