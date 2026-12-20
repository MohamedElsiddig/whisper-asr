---
name: status
description: Answer the owner's "what's running / what's pending / what's needed from me / what's next" for the Whisper ASR project, on either machine (Mac main session or Linux laptop session). Use whenever the owner asks for status, progress, what's running, what's pending, what's next, or what's needed from them.
---

# Status report (Running · Pending · Needs you · Next)

The owner asks for this often, on both machines. Gather real facts first, then answer in the fixed format below. Keep it short and never invent progress.

## 1. Gather (read-only, about a minute)

1. **Which machine am I on?** macOS means the Mac main session; Linux means the laptop session. Say so in one word at the top.
2. **Agents:** list the subagents in this session with ListAgents. Report each as running, completed or waiting, with its task in a few words. Never predict a running agent's result.
3. **Git and the other machine:**
   - `git fetch -q`, then `git log --oneline HEAD..origin/main`. Any new commits are the other machine's work: summarise them.
   - In `docs/HANDOFF.md`, read the newest blocks under `## Laptop results` and `## Mac results`, plus:
     - `## Ready for laptop verification` (RV entries)
     - `## Bugs for the Mac` (BUG entries)
     - `## Design requests` (DR entries)
     - `LOCK` lines
     - "Who works on what"
4. **Live system (only what this machine runs):**
   - `docker ps --format '{{.Names}} {{.Status}} {{.Ports}}'`
   - The app's `/api/health`: `status`, `workers_ready`, worker `online`. The Mac uses `127.0.0.1:9000`; the laptop uses its app port.
   - On the Mac also check:
     - the helper: `pgrep -fl 'host-helper.sh run'`
     - Whisper Dictate: `pgrep -fl WhisperDictate`
     - its log: `tail -3 ~/.local/state/whisper-asr/dictate.log`
   - On the laptop: the CUDA worker container, its `/health` with the token (never print the token), the dictation app.
5. **Plan position:** the phase order and statuses in `docs/whisper-asr-checklist.md` (plan table + "Order" line). For the laptop, also check the current stage in `docs/plans/LAPTOP-GUIDE.md`.

## 2. Answer in exactly this shape

```
**<Mac|Laptop>**

**Running:** <agents and what they're on; live services one line: app ✓/✗, worker ✓/✗, helper ✓/✗, dictation app ✓/✗>
**Other machine:** <new commits / latest results / RV, BUG, DR entries waiting — or "nothing new">
**Pending:** <numbered, next first; blockers and gates named (e.g. "waits for owner approval of #NN", "waits for RV-3")>
**Needs you:** <only what only the owner can do: approvals, GPU windows, keyboard checks, Allow clicks, decisions — or "nothing right now">
**Next:** <the one or two things that will happen next and roughly when>
```

## Rules

- Facts come from the commands above, not from memory or earlier messages. If a check fails, say so (for example "app health: unreachable").
- Agents that have finished only count as done once their result was reviewed. Say "awaiting QA/review" otherwise.
- Never print secrets (worker token, passwords, API keys), real IPs or transcript text. Use the repo placeholders if an address must be mentioned.
- No long reports. If the owner wants detail, they will ask.
- The owner-decision gates and the Mac/laptop split are in `docs/HANDOFF.md` ("RE-SPLIT", owner rule 29 Oct): the Mac builds everything it can; the laptop only does LAPTOP REQUIRED work. Name the right machine for each pending item.
