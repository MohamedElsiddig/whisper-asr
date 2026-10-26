# #50 · Remote worker setup — decisions (**approved 2026-10-26**)

> **Approved 2026-10-26.** The owner approved every recommendation. The five answers given were: **C**;
> **print-only default with `--allow-packages` off**; the **app-issued token + CUDA worker auth as a
> prerequisite**; **`WHISPER_BIND` + token**; **strict SSH rules only in v2**. Everything drawn in
> `p50-remote-worker.md` follows from those. **#50i (live progress) approved 2026-10-26 as mandatory** — a
> static/refresh-only progress card is rejected. Design only — nothing built.

Spec: `p50-remote-worker.md` · Sheet: `p50-remote-worker.html` · Prototype: `../changes/50-remote-worker.js`
(20 states) · Captures: `../review-out/p50-remote-worker/` (2×, light + dark).

---

## The five answers, recorded

| # | Question (as it reached the design) | Answer | What it means on screen |
|---|---|---|---|
| Q1 | How does the wizard get the worker onto the other machine — this app reaches in, or the other machine pulls? | **C** | The app prints **one command**; the owner runs it on that machine; the worker **calls back** with a one-time code. This app never opens an inbound connection to the other machine and holds no credentials for it. |
| Q2 | Does the installer install system packages? | **print-only default, `--allow-packages` off** | The dialog shows the command and the prerequisites; it does not add apt/brew packages unless the owner adds the flag himself. The wizard never claims packages were installed. |
| Q3 | How does the worker authenticate? | **app-issued token, with CUDA worker token auth as a prerequisite** | The code pairs once; this app then issues the worker its own token (`X-Worker-Token`). The token never appears in the dialog, the log tail or on the done screen. The wizard cannot ship before the CUDA worker supports token auth. |
| Q4 | Can the app be reached from another machine? | **`WHISPER_BIND` + token** | A LAN worker can only call back if the app listens beyond loopback, and that path requires an access token. When it does not, the wizard refuses up front (`fail-loopback`) instead of waiting 30 minutes. |
| Q5 | Should the wizard drive the other machine over SSH? | **v2 only, with strict rules** | v1 has no SSH at all. v2 may add it behind a separate, reviewed design (host keys pinned, no password auth, no sudo, explicit command allowlist). |

## The changes, as drawn

| # | Change | Effort | Decision |
|---|---|---|---|
| 50a | **`Add worker` becomes a chooser**, not a form: `Set up automatically` (recommended, `~10 min · PC GPU` / `~3 min · Mac`), `I already run a worker` (today's fields), and the quiet link `Run this app on the worker machine itself → Set up this machine`. 520 px modal, the app's own shell. | S | **approved** |
| 50b | **Automatic setup prints one command and one expiring code** (`KITE-7M42`, `Expires in 29:41`, `Copy`), states plainly that it is **plain HTTP on the LAN**, and then waits (`Waiting for that machine…`). The command is copy-only; nothing is executed by this app on the other machine. | M | **approved (Q1 = C, Q2)** |
| 50c | **Six steps, one source of truth**: `Checking the machine · Installing the worker · Starting the worker · Reaching it from this app · Downloading the model · Testing the connection`, with `step n of 6`, a four-line log tail (decoration, `aria-hidden`) and `Cancel`. The dialog moves on by itself when the worker calls home. | M | **approved** |
| 50d | **Done proposes, never imposes**: the new worker row with its URL, GPU and speed, and `Make it the default`. Adding a worker never changes the default by itself. | S | **approved** |
| 50e | **The manual path is unchanged and still one click away** (`I already run a worker`), inside the same dialog, with one added sentence about the token travelling in plain HTTP. | S | **approved** |
| 50f | **`Set up this machine`** — a short body with what it installs and one `Start`; on a Mac with no GPU it says the honest number (`about 1× realtime`) instead of hiding the option. | S | **approved** |
| 50g | **Auth and bind, made visible**: the app-issued token (never printed), `WHISPER_BIND` + access token as the prerequisite for a LAN callback, and the plain-HTTP warning on both screens where it matters (step 1 and done). | S | **approved (Q3, Q4)** |
| 50i | **Live progress (owner-mandatory, 2026-10-26).** The setup card polls **`GET /api/workers/setup/{id}` every 1 000 ms** and patches the card in place — no refresh: steps advance on their own, the current step shows a live detail (bytes/percent or the latest log line), the log tail appends and auto-scrolls, elapsed time ticks, a `● Live` pill shows the stream is up. Polling drops → `Reconnecting…` (amber) + one line, the steps freeze, the card is kept, retry backs off to 2 s. `done`, `Cancel`, close and code-expiry all stop the interval. Drawn live in the prototype (1 s timer, `▶ Play`, `at:"s2"` stills) and captured at **two moments of one run** plus the reconnecting state. | M | **approved — mandatory** | Polling over SSE: one short-lived consumer, a tiny payload, and a poll cannot silently die behind a proxy or a sleep. |
| 50h | **Phone**: the dialog is the app's bottom sheet; the command wraps (`overflow-wrap: anywhere`) and `Copy` moves under it full width; buttons 46 px; `scrollWidth = clientWidth = 390`. | S | **approved** |

## Deliberately not proposed

- **A static progress card** (steps that only change on a page refresh). Rejected by the owner on 2026-10-26:
  the card polls `GET /api/workers/setup/{id}` every 1 s and patches itself in place, with `● Live` /
  `Reconnecting…` and no refresh — see **50i**.
- **Auto-detecting workers on the LAN (mDNS/broadcast).** It turns a pair of explicit actions into a background
  scan, and it would find machines the owner did not offer. Not in v1, not in v2 without a separate decision.
- **A silent default switch after setup.** The done screen offers `Make it the default` instead; a wrong default
  is a transcription sent to the wrong machine.
- **Storing the code or the worker token in the browser.** The code lives on the server, once; the token is
  issued to the worker and never rendered.
- **`--allow-packages` on by default.** Packages are the one thing that leaves the worker's own folder.

## What is invented here (and must be replaced by the architect's words)

The architect's copy is authoritative. These strings were **written for this mockup** and are marked so nobody
ships them as if they were reviewed:

- **All fourteen failure sentences** in `p50-remote-worker.md` §6 (headings and sentences). The *conditions* came
  from the brief (Docker missing, compose plugin, no NVIDIA driver, no toolkit, driver too old, port busy, low
  disk, unreachable firewall, wrong code, cancelled with `--uninstall`, lost contact, Mac Python 3.9, Mac
  firewall prompt, loopback-only app); the wording is mine.
- The **command text** (`curl … | sh -s -- --code KITE-7M42`), the **install script path**
  (`/api/worker/install.sh`), the **pair endpoints** in the checklist, and `--allow-packages` / `--uninstall` /
  `--port` as the flag names.
- The **numbers**: `1.2 GB` image, `4 GB` model, `6 GB` free disk, `525.60.13` driver floor, `~1× realtime` on
  the Mac CPU, `23.8×` on the RTX 3060, `29:41`.
- The **log-tail lines** and the **`WHISPER_PORT=9011`** remedy.

Given verbatim by the brief and kept exactly: the three entry options and their timings (`~10 min GPU / 3 min
Mac`), the six step names, the code shape (`KITE-7M42`), `Expires in 29:41`, `Copy`, `Cancel`, the done row with
`Make it the default`, the log tail, and the plain-HTTP-on-the-LAN statement.

## Questions left open (not part of the approval)

1. **Where does the code live?** Server-side single-use is assumed; if the paired machine retries after a
   reboot, should the code survive (same code, still inside 30 min) or must the owner start over?
2. **What does `Cancel` do to a machine that is halfway through?** Today's copy says "this app stops waiting"
   and points at `--uninstall`. Is that enough, or should the wizard offer a `Stop it on that machine` action
   (a second command)?
3. **Two workers at once.** The wizard sets up one machine at a time. Setting up a second while the first is
   still installing — block it, or allow it in two dialogs?
4. **The Mac path in a mixed network.** If this app runs on the Mac and the worker on the PC, the Mac's own
   firewall prompt (state 13) does not apply — should the wizard hide it by detecting the platform?

## Owner answers

**Approved 2026-10-26 — every recommendation.** The five answers above were given explicitly; 50a–50h were
approved as drawn, none modified.

| # | Answer | Date |
|---|---|---|
| Q1 | **C** — one printed command, the worker calls back; no SSH in v1 | 2026-10-26 |
| Q2 | **print-only default**, `--allow-packages` off | 2026-10-26 |
| Q3 | **app-issued token**, CUDA worker token auth as a prerequisite | 2026-10-26 |
| Q4 | **`WHISPER_BIND` + token** | 2026-10-26 |
| Q5 | **strict SSH rules, v2 only** | 2026-10-26 |
| 50a–50h | **approved as drawn** | 2026-10-26 |
| Open 1–4 | not asked yet | |
