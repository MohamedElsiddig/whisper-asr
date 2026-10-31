---
name: progress-checklist
description: Build and keep up to date a stakeholder progress checklist — "what was asked vs what we've built" — for any project: the requester's original requirements (meeting notes, requirement docs, transcripts) with each item's status (Done / Partly / Not yet + the phase it's planned in), the phase plan with current status, items added later, and a score. Produces a Markdown source, a standalone HTML page and a shareable Artifact page (always republished to the same link). Use when the user asks for a checklist / status / progress page of what a CTO, client or stakeholder requested, wants to share progress with them, or after any phase or feature lands on a project that already has such a checklist.
---

# Progress checklist

A one-page answer to "what did they ask for, and where are we?", written for the person who asked
(a CTO, a client, a manager). Generic: works for any project. An earlier project's CTO checklist was built this way
(`docs/cto-checklist.md`, shared at one fixed artifact link).

**MUST** is a requirement. **SHOULD** is the default; departing from it needs a reason.

## Files (per project)

| File | What |
|---|---|
| `docs/<name>-checklist.md` | **The source of truth.** Edit only this. |
| `docs/<name>-meeting-notes-<date>.md` | The requester's original notes, copied into the repo (MUST: downloads get cleaned up). Format below. |
| `docs/<name>-checklist.html` | Built page (open locally / commit). Never edit by hand. |
| `scripts/docs/build_checklist.py` | Copy of this skill's `scripts/build_checklist.py`, so the repo can rebuild without the skill. |
| Shared Artifact | The same page published with the Artifact tool. One link for the life of the project. |

Build (recounts the score in the .md, then writes both pages):

```bash
python3 -I scripts/docs/build_checklist.py --md docs/<name>-checklist.md --notes docs/<name>-meeting-notes-<date>.md --html docs/<name>-checklist.html --artifact <scratchpad>/<name>-checklist.html
```

Then publish `<scratchpad>/<name>-checklist.html` with the Artifact tool: the first time with an `icon`
(e.g. `checklist`) and a one-line `description`; **every later time with the existing `url`** so the
link the stakeholder already has keeps working. Record that URL in the project's memory / CLAUDE notes.

## The .md format

```markdown
# <Stakeholder> requests: checklist

Sources: <which notes / documents / dates>. <Any rule such as "where they conflict, X wins">.
✅ done (live) · 🟡 partly · ⬜ not yet (phase in brackets)

**Now (<date>): <phase> (<name>): <step: mockups / review / building / owner testing>.** Next: … After that: …

## The plan: phases (P1, P2 …)

| Phase | Name | What it delivers | Status |
|---|---|---|---|
| P1 | … | … | ✅ Done (tested 20 Oct) |
| P2 | … | … | 🟡 Next: mockups in progress |
| P3 | … | … | ⬜ Planned |

Order: P1 → P2 → … (one line on why).

## Recording 1: <topic>            ← heading starts like the notes' "## Recording 1 (…)" heading

| # | <Stakeholder> asked for | Status | Where we are |
|---|---|---|---|
| 1 | <short headline in their words> | ✅ | <what exists, plainly> |
| 2 | … | ⬜ | <what's planned> (P3) |

## From <later document> (<date>)

| Item | Status |
|---|---|
| … | ⬜ P2 |

## Added after the meeting

| Item | Status |
|---|---|
| … | ✅ |

**Score:** (recomputed on every build; the plan table isn't counted)
```

Rules:
- One row per thing the stakeholder asked for, **in their order and words** (short headline). Numbered
  rows (`| 1 |`) get the original note shown under them when `--notes` has a matching section.
- Status = the first cell starting with ✅ / 🟡 / ⬜. **✅ only for what is live and verified** (in the
  code / running app, or tested by the owner); 🟡 when part of it is live; ⬜ with the phase it's planned in.
- "Where we are" in plain language for a non-developer: what the person can now do, not file names.
- Items added later (new decisions, extra features) go in their own section, never mixed into the
  original requests.
- When a later source conflicts with an earlier decision, say which one won in the intro line.
- Keep the **"Now"** line current: which phase is running and at which step (mockups → review → building → owner testing), with the date. Update it every time the step changes, and mark that phase's row "🟡 Now: …".

Notes file format (for `--notes`):

```markdown
## Recording 1 (~14 min): Approval Workflow

1. **Who is the approver?**
   The main open question was …

2. **Data owner as first stop**
   The proposed flow …
```

## Workflow

1. **First time:** gather the sources (notes, requirement docs, transcripts; if the user hands over a
   recording, transcribe it first with the transcription skill). Copy the notes into the repo.
   **Verify every status in the code**, not in docs or plans: grep the schema, the pages, the tests.
2. Write the .md, build, publish the Artifact, give the user the link (it's private until they share it
   from the page's Share menu; say so).
3. **After every phase or feature lands** (and after the owner tests it), without being asked:
   update the statuses, the "Where we are" text and the phase table, rebuild, republish to the same
   URL, commit the .md + .html, and say "checklist updated" in the summary.
4. If the plan changes (phases renamed, reordered, added), update the phase table and every
   "(Pn)" reference in the rows in the same edit.

## Don'ts

- Don't mark ✅ from a plan, a design or an agent's report alone.
- Don't hand-edit the .html or the published page; edit the .md and rebuild.
- Don't publish to a new URL for an update; reuse the existing one.
- Don't put credentials, internal hostnames that shouldn't leave the team, or personal data in the page.
