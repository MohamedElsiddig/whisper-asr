# #92 Connectors + note templates — spec (designer, 16 Nov)

Plan: `docs/plans/P9.2-CONNECTORS-PLAN.md`. Owner direction 16 Nov (recommended answers, may change): Slack **incoming webhook**
first, then GitHub issues, Linear built the same way; templates = built-ins **1:1 · Standup · Interview · Meeting**,
editable in Settings → Notes; the #84 auto-draft wins, a template is only applied when clicked on an empty note.

Prototype `changes/92-connectors.js` (injected into the live console), captures `review-out/p92/` (`tools/p92-review.cjs`,
2560×1440 + 390×844, 2×, light + dark; read-only: every non-GET aborted, events cut, provider models/test stubbed).
CURRENT = the live app. The note's GET answer is rewritten with **[sample]** text (the live DB has one note and no
recordings), and connector names, repos, hints, results, issue numbers are **[sample]**; URLs are obvious fakes.
Where the live app lacks an approved change (#84-1 strip needs a recording; #84-3 row not deployed) it is drawn on
**both** sides and labelled. No new component: `.prov` rows (Cloud AI providers), the Share dialog (`.li-dlg.nd-dlg`,
`.nd-row`, `.nd-ck`, `.nd-ta`, `.nd-nosend`), `.spstrip` (+ `ok`/`amb`/`bad`), `.seg`, `.sel`, `Switch`, `.sempty`, `AddButton`.
No new icon: Send uses `ext` (↗, "leaves this app"); the leaves-this-machine line uses `up` in amber.

## 92-1 System → Connections → Connectors
- New section/tile **Connectors** in the Connections tab after LM Studio proxy (`systemSections.ts`). Tile chip
  `2 on` (ok) / `None` (off); small line `Slack · GitHub · Linear` or `send notes to Slack or issues`.
- Card `Connectors` · note "send a note to Slack, GitHub or Linear — only when you press Send". One list, same grid as
  Cloud AI providers: pic (SL/GH/LN) + label + kind · secret state `webhook|token|key saved ••••x7Qa` (`key_hint`) ·
  target (Slack: `#team-updates` + "the channel is fixed by the webhook"; GitHub: repos + "2 repos · label from-notes";
  Linear: `ENG · Engineering`) · On/Off switch · **Test** + result · Edit · Remove. Last row `+ Add connector ▾`
  (menu: Slack webhook · GitHub · Linear). Foot: "Secrets stay in the app's local volume and are never shown again in
  full. Test never posts. A note leaves this machine only from its Send dialog, after you see exactly what goes."
- Test results (`.tres`): Slack `✓ ok · nothing posted` (title: Slack answered no_text), GitHub `✓ 2 repos found`
  (title: write is only proven by the first send), `✗ key rejected` (401), `✗ webhook not found` (404), `testing…` with
  the button spinner; `add the webhook first` when no secret.
- Add/Edit (`.pedit` under the row): Label · secret field (password + Show, never prefilled; empty on Edit = keep) ·
  Save · Cancel · one hint line. Slack hint: "Slack → Apps → Incoming Webhooks → Add to a channel, then paste the URL.
  The URL is the secret: anyone with it can post there." Bad shape → red line "That isn't a Slack webhook — it must
  start with https://hooks.slack.com/services/" and Save disabled. GitHub adds **Repos** chips (× to remove, `owner/repo`
  input, ≤ 10, "Send refuses any repo not listed here") and **Label** (optional, `from-notes`); hint "Fine-grained token ·
  Only select repositories · Issues: read & write". Linear: key, then the team picker filled by Test.
- Remove → inline red confirm under the row: "Remove Team updates? The webhook is deleted from this app. Slack keeps it
  — remove it there too if it leaked." Cancel · Remove.
- Empty: `.sempty` "No connectors yet" + three buttons `+ Slack webhook` `+ GitHub` `+ Linear`.

## 92-2 Send from a note
- Note bar: **Send** (`btn sm`, ↗) right after Share (phone: icon only, `aria-label="Send to Slack, GitHub or Linear"`).
  Hidden in Trash. Shown even with no connector (the dialog then says how to add one).
- Dialog `Send · <note title>` (same frame as Share): **To** select (enabled connectors; off ones disabled) — GitHub adds
  a **Repo** select (allowlist only).
  - Slack: **What** seg `Summary + next steps` | `My to-dos · 3` → **Message** textarea (mono, editable) = the exact
    payload; counter "232 / 4 000 · what you see is exactly what's sent". Button **Send to Slack**.
  - Issues: **From** seg `My to-dos · 3` | `Next steps · 3` → **Issues** list: checkbox + editable title per item, sub
    "body: this to-do · [14:20] · note “<title>”" (never the transcript). Button **Create N issues** (N = ticked; 0 = disabled).
  - Always above the result: amber-up line "This text leaves this machine for Slack (#team-updates). The transcript and
    audio stay here." / "These 2 issues leave this machine for GitHub (acme/console)…".
- States (`aria-live`): sending (strip spinner, controls + buttons disabled; issues "Creating issue 2 of 2…") · done Slack
  (ok: "Posted to #team-updates · 14:02 — a Slack webhook gives no link to the message"; footer **Done** only) · done issues
  (ok + link list `#142 <title> ↗`) · partial (amber: "1 of 2 created — #142 ↗. “…” failed: GitHub answered 403, the
  token can't write issues in acme/console." + **Try the 1 left**, which re-sends only the failed items with a new
  `client_send_id`) · failed (red: "Couldn't send — Slack answered 404: this webhook was removed. Nothing was posted." +
  Try again; footer `Open Connectors`) · no connector (`.sempty` + **Open Connectors**, no footer).
- Inputs lock after done/partial (a second send = reopen the dialog; same `client_send_id` never posts twice).
- **Sent log** under Your notes (after the editor, `ne-marks`-style heading `SENT`), last 10 from `note.sends`:
  `✓ Slack · Team updates  summary + 3 next steps · today 14:02` · `✓ GitHub · acme/console  2 issues · today 14:05  #142 ↗ #143 ↗`
  · `⚠ Linear · ENG  1 of 2 issues · 1 failed · yesterday 17:40  ENG-88 ↗`. Hidden when empty. Text sent is not stored.

## 92-3 Templates
- **Chips** on an empty Your notes, between the #84 strip and the editor, editor width: micro label `Start from a
  template` (with the #84 strip: `Or start from a template`) · `1:1` `Standup` `Interview` `Meeting` (`btn sm`, user ones
  after) · `Edit templates` link → Settings → Storage & access → Notes. Shown only when body is empty, not in Trash, no
  version preview, and **no #84 draft running** (typing stops a draft; a template click would too).
- Click = one `PATCH body` (forced version) with the template's Markdown; Arabic note (`note.lang = ar`) gets the
  built-in's Arabic headings (1:1 `## المستجدات` `## العوائق` `## مهامي`; Standup `أمس` `اليوم` `العوائق`; Interview
  `المرشّح` `نقاط القوة` `المخاوف` `القرار`; Meeting `جدول الأعمال` `القرارات` `مهامي`), RTL as today. Then a plain
  strip "**1:1 template added** · Arabic headings, as the note is in Arabic" + **Undo** (= back to `''`), gone on first
  edit. A later #84 draft on a templated note takes the existing append path (to-dos only).
- **Templates row** in the Notes tile after "Draft my notes automatically": a bordered list (name · headings preview ·
  `Built-in` chip · Edit), `+ New template`, sub "Chips on an empty note. Clicking one fills the note once; nothing is
  added automatically, and a draft from what you said comes first." Edit inline: name field, Markdown textarea (mono),
  hint "Markdown: ## headings, - [ ] to-dos. Editing a built-in uses your text for Arabic notes too.", `Reset to
  built-in` (built-ins) / `Delete` (own), Cancel, Save. Limits from the plan (≤ 20, name ≤ 60, body ≤ 5 000) as field errors.
  Tile summary unchanged (it already truncates).

## Accessibility
Dialog: `role=dialog` + `aria-modal`, focus to To select, Esc/backdrop close (`useDialogKeys`), focus back to Send.
Every state has an icon + bold lead words (never colour only); result strip `aria-live=polite`, failure `role=alert`.
Issue checkboxes have `aria-label="Create issue N"`, title inputs `aria-label="Issue N title"`. Chips are a `role=group`
labelled by the micro label. Phone: buttons 40 px+, dialog = bottom sheet (existing). Secret fields `type=password`,
`autocomplete=off`, never echo the saved value.

## Build checklist (frontend-dev, after B1/B2)
1. `systemSections.ts`: `{ id: "connectors", title: "Connectors" }` in Connections; `System.tsx` panel; `ConnectorsCard.tsx`
   reusing `ProviderRow` markup/CSS (`.prov`, `.prow`, `.kst`, `.ptest`, `.tres`, `.pacts`, `.pedit`) and `KeyField`-like masked input.
2. `api/client.ts` + `types.ts`: connectors CRUD/test/targets, `sendNote`, `Note.sends`, `Settings.note_templates`.
3. `NoteBar.tsx`: Send button after Share → `SendDialog.tsx` (copy `ExportDialog` frame); to-dos from the body's `- [ ]`
   lines, next steps from `summary_detail.next_steps`; `client_send_id` per open dialog.
4. `NoteEditor.tsx`: Sent log after `.ne`; template chips after the #84 strip (same `offer`-style guard), applied strip + Undo.
5. `StorageCards.tsx` `NotesCard`: Templates row + inline editor.
6. Only new CSS: `.p92-*` rules in the prototype (rename: `cn-` for connectors, `nt-tpl`, `nt-sent`, `nd-issues`).
7. Tests (vitest + Playwright with `/api/connectors*` and `/send` stubbed): each Test result; bad webhook disables Save;
   preview text == request body; unticking changes the count/button; partial shows links + Try the 1 left; chips only on
   empty notes and hidden while drafting; AR note gets Arabic headings; 390 px no overflow.
