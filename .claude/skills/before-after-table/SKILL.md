---
name: before-after-table
description: Build and keep up to date ONE project tracker page — what's happening now, the phase plan, every change grouped by area (how it worked before, how it works now, which requirement or decision it answers, its status), coverage of every item the stakeholder asked for, and open items — for any project, product, process or team. Produces a Markdown source, a standalone HTML page with status chips that filter and a search box, and a shareable Artifact page republished to the same link. Replaces a separate progress checklist. Use when the user asks for a tracker, progress or status page, a before/after table, a "what changed" or "what we did" summary by area, requirements coverage, or wants to show someone everything delivered so far, and after every build, review, test or decision on a project that already has such a tracker.
---

# Project tracker (before / after)

ONE page that answers, for the user and their stakeholder (the person who asked for the work):
**what is happening now, where each phase stands, what changed and how it works now, and whether
every request is covered.** Fully generic: it works in any folder (code repo or not) and for any
subject. The audience, areas, statuses and file names come from the user and their material, never
from this skill. When the user and the stakeholder are the same person, the page is for them alone.

**MUST** is a requirement. **SHOULD** is the default; departing from it needs a reason.

## Ask (or infer) first

- **Audience**: the user, and the stakeholder if there is one. It sets the language and the eyebrow line. If unstated, ask once.
- **Scope**: "since the start" (the default for a tracker), since a date, or one phase or release.
- **Statuses**: SHOULD reuse the project's own words if it already has a checklist or tracker. Otherwise
  use: Done & tested · Done (live) · Built – awaiting owner test · In progress · Designed – not built ·
  Planned · Dropped.
- **Start by showing the plan**: before building it the first time, show the user:
  - the areas you'll use;
  - the status list;
  - how many requirement rows you found.
  Then build it.

## Files

`<dir>` is wherever the user keeps documents: `docs/` in a repo, the current folder, or the folder the
user names. `<name>` is a short slug for the project.

| File | What |
|---|---|
| `<dir>/<name>-before-after.md` | **Source of truth.** Edit only this. |
| `<dir>/<name>-before-after.html` | Built page. Never edit by hand. |
| Optional copy of this skill's `scripts/` (or the whole skill) | Only in a shared repo, so other machines or sessions rebuild the same way. Skip otherwise. |
| Shared Artifact | The built page, published with the Artifact tool. ONE fixed link for the life of the project. |

## Sections, in this order

1. **Title + eyebrow**: `# <Project> tracker`, then `<!-- eyebrow: For <user> and <stakeholder> · status <date> -->`.
   Below that, a short "where we are" paragraph and an optional `References:` line, which renders as a collapsible
   line explaining the ref codes.
2. **`## Now`**, as short bullets:
   - **Just finished**
   - **Waiting for <user>'s test**
   - **Being built**
   - **Next**
3. **`## Status legend`** (required) `| Status | Meaning | Rows |`. The builder recounts Rows.
4. **`## Phase plan`** `| Phase | What it delivers | Dates | Phase status |` with ✅ tested · 🟡 built, awaiting
   test · 🔵 in progress · ⬜ planned · ✖ dropped. If phases ran on different machines or teams, give each part its own row.
5. **Area tables**, one `## N. <Area>` each: `| Area | Before | After (now) | Requirement / decision ref | Status |`.
   - One row per change the stakeholder would notice.
   - Plain language and short cells, no code names except the references the audience knows.
6. **`## Requirements coverage`**:
   - A score line first: `Score: X done · Y partly · Z not yet (N requests)`.
   - Then `| Ref | What was asked | Covered by | Coverage |`, listing EVERY item the stakeholder asked for, from
     meeting notes, requirement docs and later additions.
   - Keep their order and wording, shortened.
   - Mark each ✅ / 🟡 / ⬜, and say where it's answered: `<area> › <row>`, or `not yet: <phase>`.
   - Give each item a stable ref, e.g. R1… for the original request and A1… for items added later.
7. **`## Not yet / planned`** and **`## Dropped by decision`**: same columns as the area tables. Dropped rows
   say who decided and when.
8. **`## Open items`**: numbered lists of:
   - questions for the stakeholder;
   - decisions waiting on the user;
   - things waiting on others (another team, machine or session).

**Builder rule:** only tables whose LAST column is exactly `Status` are counted in the legend. That is why the
phase plan ends with "Phase status" and coverage ends with "Coverage". Keep it that way.

## Accuracy rules

- **Before** MUST come from evidence: the docs, the old behaviour, or the user's notes. Otherwise write `—`.
  Never invent history ("Excel", "manual").
- **Never mark anything "tested" unless the user (or stakeholder) tested it.** That means a test is
  recorded, or the user says so.
  - Built, QA'd or reviewed by you or your agents is **Done (live)** or **Built – awaiting owner test**, not tested.
  - When the user confirms a test, update the phase row and every area row of that phase in the same edit.
- A row that mixes tested and untested parts keeps the **untested** status. Say so when you report.
- In coverage, ✅ means the request is answered (built and live). The area row still follows the tested rule.
- Statuses MUST agree across Now, the phase plan, the area tables and coverage.
- Record decisions with their reference (decision ID or date). Once the user has decided, mark an item
  **Dropped**, not "on hold".
- Something changed twice: one row per step, or one row whose Before is the previous version.
- Report anything uncertain to the user:
  - statuses that were judgement calls;
  - Befores taken from notes rather than documents;
  - rows you merged or split.
- Never put credentials, private IPs or host names, personal data or meeting content on the page.

## The .md skeleton

```markdown
# <Project> tracker
<!-- eyebrow: For <user> and <stakeholder> · status <date> -->

<Short "where we are" paragraph.>

References: <what the ref codes mean>.

## Now

- **Just finished:** …
- **Waiting for your test:** …
- **Being built:** …
- **Next:** …

## Status legend

| Status | Meaning | Rows |
|---|---|---|
| Done & tested | Live, and your test is recorded | 0 |
| Done (live) | Live and checked, no owner test recorded | 0 |
| Built – awaiting owner test | Built and deployed, your test still owed | 0 |
| In progress | Being built, designed or investigated now | 0 |
| Designed – not built | Design approved, no build yet | 0 |
| Planned | In the plan, nothing built | 0 |
| Dropped | Dropped by your decision | 0 |
| **Total** | | **0** |

## Phase plan

✅ tested · 🟡 built, awaiting test · 🔵 in progress · ⬜ planned · ✖ dropped

| Phase | What it delivers | Dates | Phase status |
|---|---|---|---|
| P1 … | … | … | ✅ |

## 1. <Area>

| Area | Before | After (now) | Requirement / decision ref | Status |
|---|---|---|---|---|
| <thing> | <before> | <after> | <ref> | Done & tested |

## Requirements coverage

Score: X done · Y partly · Z not yet (N requests)

| Ref | What was asked | Covered by | Coverage |
|---|---|---|---|
| R1 | … | 1 › <row> | ✅ |

## Not yet / planned

| Item | Before | After (planned) | Ref | Status |
|---|---|---|---|---|

## Dropped by decision

| Item | Before | Decision | Ref | Status |
|---|---|---|---|---|

## Open items

**For you:**
1. …

**Waiting on others:**
1. …
```

Format notes:
- The `# ` line is the page title. Make it a name ("Billing system tracker"), not "X: Y".
- The builder:
  - recounts the legend's Rows from every table whose last column is `Status`;
  - writes the .md back if a count changed;
  - fails if a table uses a status that isn't in the legend.
- Columns are free, and the first is the row label.
  - A column starting with "Before" is shown muted.
  - A column whose name contains "ref", "source" or "requirement" is shown small.
- Colours follow keywords, up to 7 statuses: tested green, done/live teal, awaiting/review amber, in progress blue,
  designed violet, planned grey, dropped red.
- `**bold**`, `` `code` ``, `[links](https://…)`, `-` lists and `1.` lists are supported.

## Gathering the rows

Read whatever records exist:
- requirement docs, meeting notes and transcripts;
- decision logs, design notes;
- old checklists or trackers;
- release notes, tickets;
- the git log in a code project;
- what the user tells you.

**Verify statuses in the real thing, not in plans:** the code, the running app or the recorded tests. For a large
body of material, hand the research to a subagent with this format and these rules, then check its counts yourself.
Requirement rows in particular: count them against the source.

## Moving from a checklist

When the project has a progress checklist (e.g. one made with a `progress-checklist` skill):
- Copy **every** requirement item into Requirements coverage. Nothing may be lost: count before and after.
- Carry over the score and the phase plan.
- Keep the old checklist file as an archive: add an "Archived <date>, see the tracker" line at its top, and never
  edit it again.
- Republish its old link as a short "This has moved" note linking to the tracker.
  - If the old link belongs to another account or machine you can't reach, ask that session or the user to do it.
- Update the project's instructions (CLAUDE.md, handoff notes, memory) so every session uses the tracker and
  nobody keeps updating the checklist.

## Build and publish

```bash
python3 -I ~/.claude/skills/before-after-table/scripts/build_before_after.py --md <dir>/<name>-before-after.md --html <dir>/<name>-before-after.html
```

(Or the repo's copy, if one was made. `--html` takes several paths. Python 3 standard library only.) It prints
the counts per status.

Then publish `<dir>/<name>-before-after.html` with the Artifact tool:
- The first time, with `icon: "table"` and a one-line `description`.
- **Every later time to the same link.** In the same session, republish the same file path. From another
  session, pass the existing `url`. Never create a second link.
- Record the URL where every session finds it (project memory, CLAUDE.md or handoff notes, the .md itself).
- Tell the user the page is private until they share it from the page's Share menu.

## Keeping it current (without being asked)

After **every build, review, test or decision**:
1. Update Now, the phase plan, the row statuses (and After where it changed) and the coverage.
   - Move rows out of "Not yet" when they're built.
   - Add new decisions to Open items or Dropped.
2. Bump the eyebrow date.
3. Rebuild, then republish to the SAME link.
4. Commit the .md and .html, and push if the project syncs through a repo.
5. Tell the user the new counts in one line, e.g. "Tracker updated: 56 tested · 20 live · 7 in progress".

Several machines or sessions sharing one tracker:
- Pull before editing.
- Post a lock line in the shared handoff note while editing.
- Push after rebuilding.
- If one session can't reach the artifact link, another republishes after it pulls.

Don't keep a second progress page alongside the tracker, because the two drift apart.
