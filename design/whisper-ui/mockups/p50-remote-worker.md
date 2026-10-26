# #50 · Remote worker setup — spec (approved 2026-10-26, design only)

> **Approved 2026-10-26.** The owner approved every recommendation: **C** (the printed command, no SSH in v1),
> **print-only default with `--allow-packages` off**, the **app-issued token + CUDA worker auth as a
> prerequisite**, **`WHISPER_BIND` + token**, and **strict SSH rules only in v2**. **#50i (live progress) is
> approved as mandatory (2026-10-26)**; the static/refresh-only version is rejected. Design only — no `web/`,
> `app/`, `worker/` or `dictate/` change; nothing is built and nothing is committed.

| | |
|---|---|
| Spec | this file |
| Decisions | `p50-remote-worker-decisions.md` (50a–50h, the approved answers, what is invented) |
| Sheet | `p50-remote-worker.html` (self-contained, light/dark) |
| Prototype | `../changes/50-remote-worker.js` — `window.__D50 = {state}`, 20 states, injected on the real Workers page |
| Captures | `../review-out/p50-remote-worker/` — 2×, light + dark, 2560×1440 and 390×844 |
| Tools | `../tools/p50-review.cjs` (`ONLY=pairs,states,measure`, `FORCE=1`), `../tools/p50-probe.cjs` |

**Sample data, stated plainly.** `KITE-7M42`, `192.168.1.50:8010`, `192.168.1.60:9001`, `whisper-gpu`,
`RTX 3060 · 12 GB`, `23.8×`, `1.2 GB`, `29:41`, every log line and every timing are **invented** for the review.
The card, the shipped worker row (`GPU worker (this machine)`, `cuda · large-v3`, `Default`), the app shell and the
shipped worker form are **real**. **The failure sentences are mine** (§6) — the architect's document is
authoritative where it differs; each one is marked in the decisions file.

---

## 1 · What this is, and for whom

Today adding a worker means: install the worker by hand on the other machine, find its URL, paste it, hope the
token matches. The card offers one button (`Add worker`) and one form.

#50 turns that button into a **chooser**: the app can set the worker up on another machine for you, or you can
point it at a worker that is already running, or you can run the worker on this machine. The automatic path
prints **one command**; the other machine runs it, installs the worker, and calls back. No SSH, no credentials to
the other machine, no copy-pasting a token by hand.

Who uses it: the owner, on the laptop (8 GB, transcribing locally) and on the phone. The task is *"make the fast
box do the transcribing"* — and the honest answer must include what it will cost (a 1.2 GB image, a 4 GB model,
ten minutes) and what it will not do (reach a machine it cannot see).

## 2 · The entry (50a)

```
┌ Workers   which machine transcribes ───────────────────────────────────────────────────────────┐
│ GPU worker (this machine)  OpenAI-compatible   · no auth   ● ready 44 ms   cuda · large-v3 · Default [Test][Edit][Remove] │
│ [+ Add worker]                                                                                 │
│ If the default is offline:  (•) wait  ( ) use the next ready worker                             │
│ The app stays on localhost. Remote workers are reached from this machine only; use a token…     │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```
`Add worker` keeps its place and its size; clicking it now opens the **chooser** instead of the form:

```
┌ Add a worker                                                                    ✕ ┐
│ How do you want to add a worker?                                                   │
│ A worker is a machine that does the transcribing. It can be this one, or another    │
│ one on your network.                                                               │
│ (•) Set up automatically                         ~10 min · PC GPU                  │
│     We print one command; the other machine installs the worker and calls back here.│
│                                                       ~3 min · Mac                 │
│ ( ) I already run a worker                                                          │
│     Paste its URL and token — the same fields as today.                            │
│ Run this app on the worker machine itself → Set up this machine                     │
│ [Cancel]                                                       [Continue]           │
└────────────────────────────────────────────────────────────────────────────────────┘
```

| Why a chooser | Why not |
|---|---|
| Three real intents, two of which the app can do for you | A menu under the button hides the recommended path |
| The recommended option can carry its cost (`~10 min · PC GPU`, `~3 min · Mac`) | A single form makes the owner find the URL first |
| The manual path is still one click away and unchanged (50e) | Removing it would break everyone who already has a worker |

## 3 · The wizard — six steps, one dialog

Same modal shell as the rest of the app (`.li-dlg` 520 px; the bottom sheet at ≤700). The header carries
`Step n of 6`; the body changes per state; the footer holds the one action.

### Step 1 — the command and a code that expires (50b)

```
┌ Add a worker                                                  Step 1 of 6   ✕ ┐
│ Run this on the other machine                                                   │
│ Ubuntu 22.04 or newer with an NVIDIA GPU, or a Mac with Python 3.10+.           │
│ ┌────────────────────────────────────────────────────────────────────────────┐ │
│ │ curl -fsSL http://192.168.1.50:8010/api/worker/install.sh \               Copy│
│ │   | sh -s -- --code KITE-7M42                                              │ │
│ └────────────────────────────────────────────────────────────────────────────┘ │
│ Code  KITE-7M42                                        Expires in 29:41          │
│ ⚠ Plain HTTP on your LAN: the code pairs that one machine with this app and     │
│   expires in 30 minutes. Nothing leaves your network.                          │
│ ◌ Waiting for that machine…                                                    │
│ [Cancel]                                                                       │
└────────────────────────────────────────────────────────────────────────────────┘
```

- **The code is the pairing secret** — issued by this app, single use, 30 minutes, tied to this app's URL. It is
  not a password: after pairing, the worker gets its **own token** (app-issued) and the wizard never shows it.
- The command is **copy-only**: nothing is pushed, nothing is executed on the other machine by this app. The
  default install is **print-only** — `--allow-packages` is off, so the installer does not add system packages
  without the owner's explicit flag.
- The app **polls for the callback**; when the worker calls home the dialog moves to step 2 on its own.
- Plain HTTP is stated in the dialog, not buried: the token the worker gets travels unencrypted on the LAN, and
  the wizard says so twice (here and on the done screen).

### Step 2 — progress, **live** (50c + 50i)

```
┌ Add a worker                                                  Step 3 of 6   ✕ ┐
│ whisper-gpu                                                                    │
│ Setting it up — you can close this window; it carries on.                       │
│ ✓ Checking the machine                                                         │
│ ✓ Installing the worker                                                        │
│ ◌ Starting the worker                                                          │
│ · Reaching it from this app                                                    │
│ · Downloading the model                                          42%            │
│ · Testing the connection                                                       │
│ ┌────────────────────────────────────────────────────────────────────────────┐ │
│ │ $ docker compose … up -d                                                  │ │
│ │ ✓ image pulled (1.2 GB)                                                   │ │
│ │ ✓ container started                                                       │ │
│ │   worker listening on 0.0.0.0:9001                                        │ │
│ └────────────────────────────────────────────────────────────────────────────┘ │
│ step 3 of 6                                                    [Cancel]        │
└────────────────────────────────────────────────────────────────────────────────┘
```

- **Live, with no page refresh (50i, owner-mandatory).** The card polls `GET /api/workers/setup/{id}` **every
  1 000 ms** (chosen over SSE: the setup is a short-lived, single-consumer view, the payload is a few hundred
  bytes, and a 1 s poll survives a proxy or a sleep that would silently kill an event stream). Every tick patches
  the DOM in place — the six steps advance on their own (each one is a 40 % slice per tick, so a step takes
  ~2.5 s in the prototype), the **current step carries a live detail** (`62% · 0.8 / 1.2 GB`, `42% · 1.7 / 4.0 GB`,
  or the latest line for the steps that have no number), **elapsed time ticks** in the footer (`step 3 of 6 ·
  0:42`), and the **log tail appends and auto-scrolls**. A small **`● Live`** pill next to the worker name says
  the stream is up.
- **The six steps are the worker's own phases**, in the order they happen: `Checking the machine` · `Installing
  the worker` · `Starting the worker` · `Reaching it from this app` · `Downloading the model` · `Testing the
  connection`.
- **The log tail** is the installer's own output, mono, `aria-hidden` (it is decoration; the step list is what a
  screen reader reads), capped at ~96 px and scrolled to the newest line. It exists because "Installing the
  worker" can sit still for two minutes.
- **When polling drops** (`50i`, state `reconnect`): the pill turns amber and reads `Reconnecting…`, one line
  under the log says `Lost contact with the app — retrying every 2 s. The setup carries on; nothing is lost.`,
  the steps freeze where they were, and **the card is never replaced** — the first successful poll puts the
  numbers back where they were. The retry interval backs off 1 s → 2 s after three failures.
- **`done` stops polling.** The interval is cleared when the last step completes, when `Cancel` is pressed, and
  when the dialog closes; nothing keeps ticking in the background.
- `Cancel` stops **this app's** interest: it discards the pairing code. It does not stop the other machine
  (that is what `--uninstall` is for, and the failure that names it says so).
- **The prototype animates for real**: `changes/50-remote-worker.js` runs a 1 s timer against the real page — the
  steps move, the log grows, the clock ticks — with a `▶ Play` control to restart the sequence and
  `window.__D50 = {state:"progress", at:"s2"}` to freeze a still for the sheet. The captures take **two moments
  of the same run** (`50g-live-*`: step 1 → step 4, `0:01` → `0:10`) plus the `Reconnecting…` state
  (`50i-reconnect-*`).

### Step 3 — done (50d)

```
┌ Add a worker                                                                  ✕ ┐
│ Worker ready                                                                    │
│ It is in your list and healthy — this app will use it when the default is set.  │
│ ┌────────────────────────────────────────────────────────────────────────────┐ │
│ │ ✓  whisper-gpu                                            23.8×            │ │
│ │    192.168.1.60:9001 · RTX 3060 · 12 GB                                    │ │
│ └────────────────────────────────────────────────────────────────────────────┘ │
│ ⚠ The worker answers over plain HTTP on your LAN. Keep it on a trusted network, │
│   or put it behind TLS.                                                        │
│ [Close]                                            [Make it the default]        │
└────────────────────────────────────────────────────────────────────────────────┘
```

The proposed row is the real worker row (name, URL, model, speed) — it is *not* added as the default unless the
owner presses `Make it the default`. A worker that is ready but not default is the safe outcome: the current
default keeps working until the new one is proven.

### The other two ways in

- **`I already run a worker` (50e)** — the shipped form, unchanged (Name · Kind · URL · token), inside the same
  dialog, with one extra line: `The token travels in plain HTTP on your LAN unless the worker is behind TLS.
  Anyone on the network can read it.`
- **`Set up this machine` (50f)** — a short body: what it will do (Docker image 1.2 GB, then the model), the Mac
  caveat (`This Mac has no NVIDIA GPU: the worker runs on the CPU and is much slower (about 1× realtime)`), and
  one `Start`. On a Mac with a GPU-less CPU path the wizard says the honest number instead of hiding the option.

## 4 · Both agents, both paths (50g)

The same wizard runs on **Linux/CUDA** and on the **Mac**:

| | Linux (CUDA worker) | Mac (native worker) |
|---|---|---|
| What the command installs | Docker image + compose file, model cache in the worker's own folder | Python 3.10+ virtualenv + `whisper`, model cache in `~/Library` |
| Time | `~10 min` (image + 4 GB model on a LAN) | `~3 min` |
| Prerequisites checked | Docker, compose plugin, NVIDIA driver ≥ 525.60.13, container toolkit, disk ≥ 6 GB, port 9001 | Python ≥ 3.10, disk ≥ 6 GB, port 9001, macOS firewall prompt |
| Auth | app-issued token (`X-Worker-Token`) | same token |
| Bind | worker on `0.0.0.0:9001`, this app on `WHISPER_BIND` + token | same |
| Manual path | URL + token, identical | URL + token, identical |

**The token is the only credential, and it is app-issued.** The CUDA worker must already support token auth for
this to be buildable (an approved prerequisite, not part of the wizard). The app must be reachable from the LAN
(`WHISPER_BIND`, with a token) or the worker cannot call back — the wizard refuses with a named failure rather
than timing out.

## 5 · Copy (exact)

| Where | Text |
|---|---|
| Entry title | `Add a worker` · `How do you want to add a worker?` |
| Entry note | `A worker is a machine that does the transcribing. It can be this one, or another one on your network.` |
| Option 1 | `Set up automatically` · `We print one command; the other machine installs the worker and calls back here.` · `~10 min · PC GPU` · `~3 min · Mac` |
| Option 2 | `I already run a worker` · `Paste its URL and token — the same fields as today.` |
| Link | `Run this app on the worker machine itself → Set up this machine` |
| Step 1 | `Run this on the other machine` · `Ubuntu 22.04 or newer with an NVIDIA GPU, or a Mac with Python 3.10+.` · `Copy` · `Code` · `Expires in 29:41` |
| Plain-HTTP note | `Plain HTTP on your LAN: the code pairs that one machine with this app and expires in 30 minutes. Nothing leaves your network.` |
| Waiting | `Waiting for that machine…` |
| Steps | `Checking the machine` · `Installing the worker` · `Starting the worker` · `Reaching it from this app` · `Downloading the model` · `Testing the connection` |
| Progress | `Setting it up — you can close this window; it carries on.` · `step 3 of 6` · `Cancel` |
| Done | `Worker ready` · `It is in your list and healthy — this app will use it when the default is set.` · `Make it the default` · `Close` |
| Done note | `The worker answers over plain HTTP on your LAN. Keep it on a trusted network, or put it behind TLS.` |
| Manual path | `Connect to a worker that is already running` · `The worker's URL, plus its token if it has one.` · `Name` · `Kind` · `URL` · `Worker token` · `Save worker` |
| Manual note | `The token travels in plain HTTP on your LAN unless the worker is behind TLS. Anyone on the network can read it.` |
| This machine | `Set up this machine` · `The worker runs here, in Docker, and this app talks to it on 127.0.0.1. Nothing to copy.` · `Start` |
| Mac caveat | `This Mac has no NVIDIA GPU: the worker runs on the CPU and is much slower (about 1× realtime). For speed, set up a PC with a GPU instead.` |

## 6 · Failures (each a state of the same dialog)

One sentence for what happened, one for why, **one action** that fixes it (plus `Close`). The next two columns
are what the wizard shows and what it offers.

| # | State | Heading | Sentence | Action |
|---|---|---|---|---|
| 1 | `fail-docker` | `Docker isn't installed on that machine.` | `The worker runs in Docker. Install Docker on it, then run the command again.` | `Copy the command` |
| 2 | `fail-compose` | `Docker is there, but the compose plugin isn't.` | `Install docker-compose-plugin (or Docker Desktop), then run the command again.` | `Copy the command` |
| 3 | `fail-nvidia` | `No NVIDIA driver on that machine.` | `Install the driver and reboot — the worker needs the GPU visible to Docker.` | `Copy the command` |
| 4 | `fail-toolkit` | `The NVIDIA container toolkit is missing.` | `Without nvidia-container-toolkit Docker can't see the GPU. Install it, then run the command again.` | `Copy the command` |
| 5 | `fail-driver` | `That driver is too old.` | `The worker needs 525.60.13 or newer; that machine reports 470.82.` | `Copy the command` |
| 6 | `fail-port` | `Port 9001 is already in use on that machine.` | `Stop what is using it, or run the command again with WHISPER_PORT=9011.` | `Copy the command` |
| 7 | `fail-disk` | `That machine has 1.8 GB free; the worker needs 6 GB.` | `Free some space, then run the command again.` | `Copy the command` |
| 8 | `fail-firewall` | `The worker started, but this app can't reach it.` | `Port 9001 is probably blocked: open it on that machine's firewall, or check that both machines are on the same network.` | `Try again` |
| 9 | `fail-code` | `That code isn't valid any more.` | `Codes last 30 minutes. Copy a new command from this window.` | `Copy a new command` |
| 10 | `fail-cancelled` | `Setup was cancelled on that machine.` | `Nothing was left behind — the installer rolls back. Run the command again if you want to retry.` | `Copy the command` |
| 11 | `fail-lost` | `Lost contact with that machine.` | `It may have gone to sleep or left the network. The worker, if it finished, is at 192.168.1.60:9001.` | `Try again` |
| 12 | `fail-mac-python` | `That Mac has Python 3.9.` | `The worker needs 3.10 or newer. Install 3.11 with brew install python@3.11, then run the command again.` | `Copy the command` |
| 13 | `wait-mac-fw` | `Approve the prompt on that Mac.` | `macOS asks once whether “whisper-worker” may accept incoming connections. Without it this app can't reach it.` | `Cancel` (waiting, spinner) |
| 14 | `fail-loopback` | `This app is only reachable on 127.0.0.1.` | `A remote worker has to call this app back. Set WHISPER_BIND=0.0.0.0 (and an access token) and restart it, then run the command again.` | `Copy the command` |

Rules: an error never starts over (the code stays valid until it expires, so `Copy the command` is safe), the
dialog never shows a stack trace, and nothing is a toast.

## 7 · Measurements

| | Desktop 2560×1440 | Phone 390×844 |
|---|---|---|
| Workers card (CURRENT) | 2284 × 228 | 358 × ~420 |
| Chooser dialog | 520 × 382 | 390 × ~520 (sheet) |
| Step 1 · code | 520 × 362; command block 486 × 58 | 390 × 481; command 356 × 130 |
| Step 2 · progress (live) | 520 × **396** at first paint → ~470 once the log has five lines; steps 486 × 157; log 486 × 38 → 96 | 390 × ~580 |
| Done | 520 × 310 | 390 × ~360 |
| A failure | 520 × 262 | 390 × ~300 |
| Page horizontal scroll | none (2560 = 2560) | none (390 = 390) |

The command wraps at 390 and the `Copy` button moves under it (full width, 32 px) so the command itself keeps
its shape; the mono block is `overflow-wrap: anywhere`.

## 8 · Accessibility

- The dialog is `role="dialog" aria-modal="true"`, `aria-labelledby` → the title, `Esc` closes, `Tab` stays
  inside, focus lands on the first control (`Set up automatically`) and returns to `Add worker` on close.
- The step list is a real `<ul>`: finished steps say `✓` **and** are visually done; the current step has a
  spinner and `aria-current="step"`; the log tail is `aria-hidden` (decoration, not the state).
- `Expires in 29:41` uses tabular figures and is announced (`aria-live="off"`; the timer is not a status
  message). When it drops under 2 minutes the line turns amber and reads `Expires in 1:42` — colour plus words.
- The copy button announces `Copied` for 1.6 s (the app's own `CopyButton`), and the command block is a
  `<pre>` so a screen reader reads it as code.
- Failures are `role="alert"`; the heading is the sentence, so the fix is reachable with one Tab.
- Contrast from the shipped tokens: the amber note `--text-2` on `--amber-soft` 15.6 / 11.3; the mono command
  `--text` on `--inset` 16.3 / 14.4; the step `done` `--green-ink` 4.83 / 8.28; the failure heading `--red`
  5.07 / 6.23.
- Targets: dialog buttons 31 / 40 px, `Copy` 24 / 32, the radio cards 63 / 84 px.

## 9 · Handoff checklist

**Worker / app (prerequisites, approved)**
- [ ] CUDA worker: token auth (`X-Worker-Token`) — **prerequisite**, not part of this change.
- [ ] App: `WHISPER_BIND` + access token so a LAN worker can call back; the wizard refuses (state 14) when the
      app is loopback-only.
- [ ] `POST /api/worker/pair` → `{code, expires_at, url}` (single use, 30 min, bound to this app's URL).
- [ ] `GET /api/worker/pair/<code>` → the callback the installer uses; the wizard polls
      `GET /api/worker/pair/<code>/status` → `{step, phase, log_tail, worker?}`.
- [ ] `install.sh --code … [--allow-packages] [--uninstall] [--port]` — **print-only by default**; it checks
      Docker / compose / driver / toolkit / disk / port and reports each failure with its own code.
- [ ] The app issues the worker token on pairing; the install script never prints it.

**Frontend**
- [ ] `Add worker` opens `WorkerSetup.tsx` (chooser) instead of `WorkerForm`; the form stays reachable through
      `I already run a worker`.
- [ ] Reuse `.li-back .li-dlg .lh .lb .lf .li-fld .li-help .btn .seg .field .mono .spin`; new classes only
      `.w50-*` (radio cards, command block, step list, log tail, done row, failure block).
- [ ] States: §6's 14 + `choose`, `code`, `progress`, `done`, `url`, `machine`.
- [ ] Poll only while the dialog is open on `code`/`progress`; stop on `Cancel`, on close, and after 30 minutes.
- [ ] Phone: sheet ≤92vh, command wraps and `Copy` goes full width under it, buttons 40 px.

**Tests**
- [ ] A code is single use and expires; a wrong/expired code lands on state 9, not a stack trace.
- [ ] `Cancel` clears the pairing code and leaves nothing on the other machine.
- [ ] `Make it the default` is the only thing that changes the default worker.
- [ ] Loopback-only app → state 14 before any command is shown.
- [ ] Mac path → state 12 for Python 3.9, state 13 while the firewall prompt is open.

## 9b · Live progress — behaviour (50i)

| | |
|---|---|
| Transport | **polling**, `GET /api/workers/setup/{id}` |
| Interval | **1 000 ms**, backoff to 2 000 ms after 3 consecutive failures |
| Payload | `{step, steps[], detail, pct, log_tail[], worker?, error?}` — the card renders it, never derives a step |
| What updates | the `Live` pill, the step list (done/now), the current step's detail, the log tail (append + scroll), the elapsed clock, `step n of 6` |
| Stops | on the last step (`done`), on `Cancel`, on close, and after the code expires (30 min) |
| When it fails | `● Live` → `Reconnecting…` (amber), one explanatory line, the steps freeze, the card stays; a successful poll restores it |
| Why not SSE | a one-shot 10-minute setup with one consumer does not need a stream; a 1 s poll is one route, survives sleep/proxies, and cannot leak a subscription. (Job progress already uses SSE where it is long-lived.) |
| Accessibility | the step list is the source of truth (`aria-current="step"`); the detail and clock are `aria-live="off"` so the screen reader is not read a counter every second; the log tail is `aria-hidden`; `Reconnecting…` is `role="status"` |

## 10 · Files

| File | What |
|---|---|
| `mockups/p50-remote-worker.md` | this spec |
| `mockups/p50-remote-worker-decisions.md` | 50a–50h, the five approved answers, what is invented |
| `mockups/p50-remote-worker.html` | the review sheet |
| `changes/50-remote-worker.js` | the prototype (20 states) |
| `tools/p50-review.cjs` · `p50-probe.cjs` | pairs, state sheets, measurements · the live card probe |
| `review-out/p50-remote-worker/50a…50f-*.png` | pairs, 2×, light + dark |
| `review-out/p50-remote-worker/50-states-2560-*.png` | every state, light + dark |
| `review-out/p50-remote-worker/50-states-390-*.png` | the phone sheet |
| `review-out/p50-remote-worker/measurements.json` | the numbers in §7 |
