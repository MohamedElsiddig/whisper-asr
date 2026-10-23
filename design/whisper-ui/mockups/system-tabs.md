# #32 System tabs — spec (proposed, awaiting owner)

Design only. No production file was touched. Owner decisions live in `../decisions.md`; the owner's
answers override this spec.

Mockup sheet: `system-tabs.html` (light/dark toggle, `?theme=dark` pins it).
Injection used for the real-app captures: `../changes/32-system-tabs.js`.
CURRENT vs NEW images: `../review-out/system-tabs/` (2560×1440 and 390×844, 2×, light + dark).

---

## 1 · What this is

The System page is one column of seven cards. At 2560×1440 it is **2321 px** tall (the viewport is
1440); at 390×844 it is **5221 px**. The owner asked for tabs so each group of settings is its own tab.

**32a** — the tab taxonomy (four tabs), the tab bar's look and its behaviour. Cards are **moved**
between panels, nothing else: same components, same widths, same copy, same forms.
**32b** — the one layout question 32a leaves open: which column the lone half-width card sits in.

Who uses it: the owner on this machine (setup, models, providers, retention) and on the laptop (the
worker and its models). The main task on the page is *"is the worker ready, and which model runs?"*;
the rare tasks are setup, keys, prompts and retention. Today all four have equal weight and the
common one is third on the page.

## 2 · The two taxonomies

| | A — by task **(recommended)** | B — one tab per card |
|---|---|---|
| Tabs | This machine · Workers & models · Documents · Storage & access | This machine · Workers · Models · Storage · Security · Documents |
| Count | 4 | 6 |
| Card changes | none | 2 splits (Models out of Worker, Access out of Settings) |
| Retention form | one card, one Save | same Save would have to cover two tabs |
| Empty tabs | none | Models / Security hold one short card each |
| Phone | one row on desktop, 2×2 on phone (107 px) | two rows on desktop, three on phone (151 px) |

Panel map (card heights measured on the real console):

- **A · This machine** — This machine (145) · Containers (178). *What was detected here and what runs here.*
- **A · Workers & models** — Workers + routing (228) · Worker + its Models block (667). *Which machine transcribes, the default, failover, VRAM, models.*
- **A · Documents** — Document generation (382) · Document prompts (662).
- **A · Storage & access** — Settings: retention, idle unload, filler, live defaults, Access (582).

Must stay together, and does in A: Workers + routing + default radio; the Worker card + its Models
block (the model rows use the worker's state and the single-resident-VRAM rule); the four retention /
live rows share one Save button and one dirty state.

**Recommendation: A.** It reaches the same goal with four tabs and no card surgery, keeps every
"these belong together" pair intact, and its phone strip stays two rows. B is not wrong, only more
expensive: each of its short tabs shows one card in a 1135 px column, and splitting Settings breaks
the one-form-one-Save rule the page is built on.

## 3 · Tab bar

Reuses the approved change-12 solid switch (grey track, border, 4 px padding, 10 px radius, solid
primary active pill with the small shadow, hover tint, 2 px focus ring). Sized one step above an
in-card tab row so the Prompts card's own SRS / Translation tabs cannot be mistaken for page tabs.

| | desktop | phone |
|---|---|---|
| Tab height | 36 px | 40 px |
| Font | 14 px / 600 | 13.5 px / 600 |
| Padding | 0 16 px | 0 10 px, centred |
| Layout | one row, left-aligned | 2 per row (grid via flex wrap), full width |
| Sticky | yes — top of the page scroller, background `--bg`, 1 px bottom rule | no (see §5) |
| Count chip | 16 px tall, 10.5 px mono 600, `--faint`; 80 % of `--on-primary` when its tab is active | same |

Labels and accessible names:

| Tab | Visible label | Count | `aria-label` when counted |
|---|---|---|---|
| This machine | `This machine` | none | — |
| Workers & models | `Workers & models` | Workers card rows (1 today) | `Workers & models, 1` |
| Documents | `Documents` | none today (no provider has a key) | — |
| Storage & access | `Storage & access` | none | — |

B's extra tabs: `Workers`, `Models` (count = models installed, 2), `Storage`, `Security`.

No new body copy is needed anywhere: every card keeps its own header, notes and empty states
(`Loading workers…`, `Loading settings…`, the missing-model rows, `+ Add worker`).

## 4 · Behaviour

| Rule | Detail |
|---|---|
| Deep link | `#/system?tab=<id>`; ids `machine`, `workers`, `docs`, `storage` (`models`, `security` in B). `/system` alone = `machine`. |
| Precedence | explicit `?tab=` → legacy `?providers` (= `docs`) → remembered tab → `machine`. |
| Remembered | `localStorage["system.tab"]`, per browser, written on every change. |
| URL update | on tab click, `history.replaceState` to `#/system?tab=<id>` (`#/system` for the first tab) so the SPA router does not re-render the page. |
| Keyboard | `role=tablist` + `role=tab` + `role=tabpanel`; roving tabindex (selected tab `0`, rest `-1`); ←/→ wrap, Home/End jump; Tab enters and leaves the strip once; panels are labelled by their tab and focusable. |
| Scroll | switching a tab returns the page scroller to the top, so a tab never opens mid-scroll. |
| Sticky | desktop only. Panels are re-laid out per tab, so a long tab (Documents, 1058 px at 2560) can still exceed a short viewport. |
| Banners | `SetupBanner`, `GlobalRecordingBar`, `RecoveryCard` stay **above** the tab bar and on every tab. The health pill in the header is unchanged. |
| Width | no new max-width: panels keep today's two-column grid, so each card keeps its present width (1135 / 2284 at 2560). |
| Not found | unknown `?tab=` falls back to `machine` and rewrites the URL. |

Deep links that exist today and where they land after 32a:

| Source | Today | After |
|---|---|---|
| ExportBar → “Manage providers”, menu item | `#/system?providers`, scrolls to the card | same URL, opens **Documents** |
| Compare → “Open System → Models”, ExportBar menu “Download <model> first” | `#/system` (top of a long page) | should become `#/system?tab=workers` — **open question 3** |
| Sidebar → System | `#/system` | `#/system` = This machine (or the remembered tab) |

## 5 · Phone (390 px)

2×2 grid of 40 px tiles inside the same track: `flex: 1 1 calc(50% - 4px)`, labels centred, count
chip inline. No horizontal scrolling strip — with four labels a scroller hides two behind a gesture.

Not sticky: the app header (60 px) and the mobile page nav (57 px) are already sticky; a third bar
would cost ~107 px of an 844 px screen. Switching tabs scrolls to the top instead.

Effect at 390: whole page **5221 px → 821 px** on This machine (the tallest tab is Workers & models,
~1.7 k px), and no horizontal page scroll (measured `scrollWidth == 390`).

## 6 · States

- **First visit, nothing set up** — same as today: `SetupBanner` above the tabs, This machine first with its set-up button. No extra badge is added to the tab: the banner and the header pill already say it, and a coloured dot on a blue active pill would break contrast.
- **Loading** — cards keep their own `Loading settings…` / `Loading workers…` lines; the tab bar is static and clickable.
- **Deep-linked to a tab that is empty in B** (`Models` with nothing installed) — the card's own download rows are the empty state; nothing new.
- **Long content** — Documents at 2560 is 1058 px: it fits under the 1440 viewport; on shorter screens the sticky bar stays. Phone: the longest tab scrolls normally.
- **Error states** — unchanged; a card's error stays inside its card. The one exception worth noting: a worker error on another tab is only visible via the header pill (same as today, where it was below the fold).

## 7 · Accessibility

- Contrast — active pill 5.17:1 (light) / 7.84:1 (dark); inactive label 8.17:1 / 9.75:1; count chip 4.56:1 / 5.28:1. No colour-only signal is introduced (the count is a number, the active tab is a filled pill **and** `aria-selected`).
- Focus — the app's `:focus-visible` ring (2 px primary, offset 2) applies to the buttons; the strip is a single tab stop.
- Targets — 36 px desktop (≥ 32 required), 40 px phone (≥ 44 recommended is missed by 4 px on the tile; the row height is 40 like every other phone control in the app, e.g. `.seg`). *Flagged, not hidden: raising phone tabs to 44 px is a one-line change if the owner prefers it.*
- Real headings stay in the cards (`h2` per card); the page keeps its single `h1` in the header.

## 8 · Frontend checklist (after approval)

1. `web/src/lib/router.ts` — parse `?tab=` from the hash (`Route.tab`); keep `focusProviders` working by mapping it to `tab=docs`.
2. New `web/src/components/Tabs.tsx` (or `SectionTabs`): generic `role=tablist` with roving tabindex, ←/→/Home/End, `value`/`onChange`; CSS in `styles.css` as `.stbar`, `.sttabs`, `.stcnt`, `.stpanel` (copy from `changes/32-system-tabs.js`; delete the `!important` row reset once the panels own the cards instead of `WorkerCard`'s inline `gridRow: span 2` — remove that inline style).
3. `web/src/pages/System.tsx` — render `<SectionTabs>` + one `role=tabpanel` per group; move `ThisMachineCard`, `WorkersCard`, `WorkerCard`, `ContainersCard`, `SettingsCard`, `ProvidersCard`, `PromptsCard` into them unchanged; keep `SetupBanner` above the bar; drop `scrollIntoView` for `?providers`.
4. `localStorage["system.tab"]` read/write + `history.replaceState` on change (never `location.hash =`, which would re-render the page through the router).
5. Update the two call sites that mean "models": `ExportBar.tsx` (menu item) and `pages/Compare.tsx` (link) to `hrefFor.system + "?tab=workers"`.
6. Tests: router parses `?tab=`; precedence (explicit > legacy > stored > first); keyboard moves selection and focus; unknown value falls back; deep link renders the right panel; `?providers` opens Documents.
7. QA in the browser: 2560×1440 and 390×844, light + dark, every tab, reload on a deep link, phone back-navigation, and the Prompts tab inside Documents (its own tabs must still look subordinate).

Backend: **no changes asked.** All counts come from data already in `/api/health` and `/api/workers`.

## 9 · Open questions

1. Containers on This machine (as proposed) or beside the Worker card (fills the Workers tab)? See `32a-alt-containers-beside-worker.png`.
2. Keep the count chips at all? Today “Workers & models 1” — with one worker they add little.
3. Should `#/system` from a “Download … first” link open the workers/models tab directly? (yes / keep)

## 10 · Files

| File | What |
|---|---|
| `mockups/system-tabs.html` | self-contained sheet: both taxonomies, the tab bar in all its states, phone frames, behaviour, contrast |
| `mockups/system-tabs.md` | this spec |
| `changes/32-system-tabs.js` | the injected prototype (CSS + DOM re-grouping) used for the real-app captures |
| `tools/sys-tabs.cjs` | captures CURRENT vs NEW (both options, both widths, both themes), per-tab sheets, deep-link/keyboard/legacy evidence |
| `tools/sys-tabs-sheet.cjs` | renders the mockup sheet to PNG |
| `review-out/system-tabs/sheet-{light,dark}.png` | the sheet |
| `review-out/system-tabs/32a-*`, `32b-*` | CURRENT vs NEW pairs, per-tab sheets, behaviour evidence |

**Pre-existing bug found while capturing (not part of #32):** on a 390 px screen the Containers card
paints its note over the table row and the table spills past the card — visible in CURRENT as well
(`current-phone-containers-bug.png`). Because 32a puts that card on the default tab it becomes more
visible; it deserves its own small fix, not a place in this proposal.
