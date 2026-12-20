# #56 Home Assistant (Wyoming): spec, proposed

Design only, 2026-10-29. Nothing is built, committed or written to the live app. The source plans are `docs/plans/WYOMING-PLAN.md`
(section 8 lists the screens; section 12 records "all 17 approved") and `docs/plans/PARAKEET-PLAN.md` section 10 (the English listener is
Parakeet v2 on the laptop CPU with a Turbo fallback, and LFM3-Audio is optional).

- **Sheet:** `mockups/p56-home-assistant.html`. It is self-contained (the real `styles.css` and fonts are embedded) and has a light/dark toggle.
- **Prototype:** `changes/56-home-assistant.js`. The same renderer drives the injection on the real page and the sheet.
- **Captures:** `review-out/p56-home-assistant/`, made with `tools/p56-review.cjs` (read-only: non-GET requests are aborted and the
  provider `/models` and `/test` calls are stubbed). The sheet is rebuilt with `tools/p56-sheet.py` and `tools/p56-sheetshot.cjs`.

**[sample] data, labelled in every caption:**

- HA Pi `192.168.1.60`, laptop `192.168.1.50` / `gpu-laptop`, an unknown device `192.168.1.77`.
- The migration range is `WYOMING_PORTS=10310-10319` (the old HA services keep 10300/10302), so the presets show `:10310` / `:10312`.
- The request text and the latencies are sample values.

The captures come from the owner's Mac app at `:9000`, so the card is drawn with the laptop's sample config, except 56k.

**Image naming:** `56x-<slug>-zoom-{light,dark}.png` is the 2560×1440 capture as a 2× crop (CURRENT/BEFORE on top, NEW below).
`56x-<slug>-phone-{light,dark}.png` is 390×844 at 2×, full page. `56a`/`56b` also have `-desktop-` images at the full 2560×1440 viewport.

**Rules followed:**

- The shipped classes (`.card .ch .end .pill .btn .tw table.dt .kv .tmnote .sempty .wform .fl .field .sel .seg .sw2 .chk .chip .wtest .tres`).
- One primary per view: `Add listener` in the header, or the form's `Add listener`/`Save` while the form is open (the header button is then disabled).
- Colour is never the only signal: every chip has an icon and a word.
- On a phone the targets are 40 px, nothing scrolls the page sideways (measured `scrollWidth = 390` in every state), and the last-requests list reflows to two lines per request.
- KPI cards are untouched (the System page has none).
- System nav still opens This machine. Connections is reached by its tab or by `#/system?tab=connections`, and a tab click scrolls to the top (29 Oct override).

## Changes

| # | Change | Effort |
|---|---|---|
| 56a | Connections tab | S |
| 56b | Card empty / off + network access from the UI | M |
| 56c | Listeners table | M |
| 56d | Add / edit form + validation | M |
| 56e | Engine picker, English-only guard | S |
| 56f | Security warnings | M |
| 56g | Test | S |
| 56h | "Add it in Home Assistant" | S |
| 56i | Last requests | S |
| 56j | Error states | M |
| 56k | Mac host note | S |
| 56l | Phone layout | S |
| 56m | Fewer System tabs (A/B/C) | M |
| 56n | Conversation proxy (LM Studio) | M |
| 56n3 | Proxy updated after the LM Studio API review (proposed) | S |
| 56n4 | Wording: optional LM Studio token (proposed) | S |

### 56a · Connections tab (S)

- **Problem:** #52a reserved a System `Connections` tab for connectors, but nothing lives there yet. HA needs a home.
- **Proposal:**
  - A 7th tab, `Connections`, appended last. It uses id `connections` and `#/system?tab=connections`, with no count chip.
  - The desktop strip stays on one row.
  - The phone strip grows from 3 rows to 4 (138 → 182 px), and Connections sits alone, full width, on row 4.
- **Alternative:** shorten the phone labels to keep 3 rows. Not recommended: it renames approved tabs.
- **Open question:** should a count chip show the number of listeners that are on? Recommendation: no, the status pill inside says it.

### 56b · Card, empty / off, network access from the UI (M)

- **Problem:** off by default, and the owner needs to see what to do first. Owner, 29 Oct: "more UX friendly — all settings from the UI".
  So no `.env`, `COMPOSE_FILE` or `docker compose` appears anywhere in the card.
- **Card:** `Home Assistant (Wyoming)` · `speech-to-text for Assist`. The header end holds pill `Off` and the primary `Add listener`.
- **Network access row** (first thing in the card):
  - Off: lock icon, **Network access · Only this machine** · *Home Assistant on another device can't connect yet.* · `Let Home Assistant reach this machine…`
  - On: amber, **Network access · Your network · 192.168.1.50** · *Ports 10310–10319. Devices on your network can connect to these ports.
    Each listener still only accepts the addresses you allow.* · `Change…` · `Turn off`
- **Panel (`56b2`):** opens inline under the row. The header `Add listener` is disabled while it is open (one primary).
  - **Which address should Home Assistant use?** A radio list of this machine's addresses, detected by the host helper:
    - `192.168.1.50 · Wi-Fi · wlan0` `recommended` *your home network*
    - `192.168.1.51 · Ethernet · enp3s0` *cable, same network*
    - greyed and disabled, each with its reason: `172.17.0.1 · Docker` *Docker's internal network: Home Assistant can't reach it* and
      `10.8.0.2 · VPN · tun0` *VPN address, not your home network*
  - **Ports:** `10310` – `10319` (editable) · *one per listener*. A `Proxy 10320` chip shows while the conversation proxy (56n) is on.
  - One amber line: *Devices on your network can connect to these ports. Each listener still only accepts the addresses you allow.*
  - Bar: *Detected by the host helper. Nothing changes until you apply.* · `Cancel` · primary `Apply — restarts the app (about 10 s)`.
- **Applying (`56b3`):** live progress in the approved #50i pattern (`.w50-steps`, `.w50-live`, polled every 1 s):
  - **Opening ports to your network**, with elapsed time
  - steps: ✓ Saving settings `192.168.1.50 · 10310–10319` → ◌ Restarting the app *this page reconnects by itself (about 10 s)* → ○ Checking the ports
  - while the app is down, the pill shows amber `Reconnecting…` and retries every 2 s
  - the row button and `Add listener` are disabled
- **Refused while a job runs (`56b4`):** amber, **A transcription is running — try again when it finishes.** *Restarting now would stop it.*
  `Wait and apply automatically` queues the apply for when the queue is empty, and Apply is disabled.
- **Done (`56b5`):** green ✓ **Home Assistant can reach 192.168.1.50:10310–10319** · *ports checked 13:42*. The row turns amber with
  `Change…` / `Turn off`. `Turn off` runs the same progress (*Closing ports*) and goes back to **Only this machine**.
- **Empty body:** **No listeners yet** · *A listener is a port Home Assistant sends voice commands to. Add one per Assist pipeline.* Two presets,
  `English · Parakeet v2 :10310` and `Arabic · Whisper Large-v3 :10312`, with *Presets use your two pipelines. English falls back to Whisper Turbo.*
- **Backend:** the host helper writes the bind and range and recreates the app. That needs a new allowlisted helper action (an architect call).
  Preset ports follow the range start and start+2.
- **Open question:** may `Wait and apply automatically` also hold new jobs back until the restart, or only wait for the running one?

### 56c · Listeners table (S–M)

- **Proposal:** a `table.dt` inside `.tw`, one row per listener.
- **Columns:**
  - Listener: the name, with the mono sub-line *Home Assistant shows "Assist EN"*
  - Port (mono)
  - Language: `English en` / `Arabic ar`
  - Engine: `Parakeet v2` with the sub-line `→ Turbo if it fails`, or `Whisper Large-v3` with `gpu-laptop`
  - Allowed: IP chips
  - Status: a pill
  - Last request: `2 min ago` / `380 ms`
  - an on/off `.sw2`
  - `Test` · `Edit` · `Details ⌄`
- **Status pills:** `Listening` (ok) · `Off` (idle) · `Not listening` / `Port in use` / `Engine missing` (bad, ⊗) · `Listening · worker busy` / `Listening · on fallback` (warn, ⚠).
- **Header pill:** `2 listening`, or `1 not listening` when any listener is red.
- **Footer:** *Each listener is one Wyoming service. Text is never written to the logs.*
- **GPU sharing column** (owner, 29 Oct): `Smart` with the sub-line `may unload qwen3.8-4b` (or `any LM Studio model`) · `Always swap` · `Off`.
  A Parakeet listener on the CPU reads `No GPU needed` with the sub-line `fallback: Smart`, and its engine sub-line is `CPU · → Turbo if it fails`.
  On the GPU, it reads `Smart` / `may unload qwen3.8-4b`, with the engine sub-line `GPU · → Turbo if it fails` (drawn in `56c2`).
- **Long content:** names are capped at 40 characters and ellipsised. With 8 listeners (the cap) the table grows; there is no inner scroll.

### 56d · Add / edit form + validation (M)

- **Proposal:** an inline `.wform` box under the table, like Workers → Edit. It is titled `New listener` / `Edit listener`.
- **Fields:**
  - Name *· Home Assistant shows this*
  - Port *· 10310–10319*, with the hint *Free. Not 9000, 9001, 10200 or 10201.*
  - Language: a seg, `English | Arabic` only (fixed per listener). The hint reads *Home Assistant lists this listener only for English pipelines.*
  - Engine: see 56e
  - For an English-only engine: `If Parakeet v2 can't answer` (`Use Whisper Turbo (recommended)` / `Use Whisper Large-v3` /
    `No fallback: Home Assistant gets an error`) and `Fallback runs on` (a worker select). For Whisper: `Runs on`.
  - **Share the GPU with LM Studio** (owner, 29 Oct, per listener): a seg, `Off · Smart · Always swap`, default **Smart**, with one-line hints:
    - Smart: *Frees LM Studio's model only when the speech model doesn't fit, and gives the room back after.*
    - Always swap: *Unloads LM Studio's model before every transcript — slower.*
    - Off: *Never touches models.*

    Below it (owner edit, 29 Oct):
    - The optional **Models we may unload** chips are added from a **dropdown of LM Studio's models**, read from LM Studio
      (`Add a model from LM Studio…`, with `qwen3.8-4b` and `nvidia-nemotron-3.5-bolt-e4b` [sample]). There is no free-text id; empty means any.
    - **Loaded in LM Studio now:** each loaded model with its size (`qwen3.8-4b · 3.4 GB`, marked *answering* while it replies), plus
      `Unload` and `Force unload`.
    - **Force unload** works even while LM Studio is answering, behind a confirm: **LM Studio is answering with qwen3.8-4b — force unload?** *The
      reply in progress will stop.* · `Cancel` (focused) · `Force unload` (red). Drawn in `56d4`.
    - Hint: *Smart never unloads a model LM Studio is answering with (Hermes and others share it). Force unload is the manual override.*

    **Parakeet v2 runs on** (owner edit): a seg, `CPU · GPU`, whose default comes from the laptop test. The hints:
    - CPU: *No GPU memory, never competes with LM Studio.*
    - GPU: *Faster on long audio, uses about 3 GB of GPU memory — GPU sharing applies.*

    The engine card's subtitle shows the chosen device (`fastest for English · laptop CPU` / `laptop GPU`). With **GPU**, the full sharing
    control shows (drawn in `56d3`).

    With **Parakeet v2 on the CPU**, the seg sits inside a note: **No GPU needed — nothing to share.** *Parakeet v2 runs on the laptop CPU. The
    Turbo fallback uses:* `Off · Smart · Always swap`.
  - Allowed addresses: chips with ×, an input (`IP or range, e.g. 192.168.1.0/24`) and `Add`. The hint reads *This machine is always allowed, so Test works.*
  - Ticks:
    - `Allow any address on my network` (off)
    - `Use Dictionary terms` (on). Its Parakeet note reads *Parakeet doesn't use them; the Turbo fallback does.*
    - `Keep in History` (off), with *Off: commands are not saved. On: each one appears in History with Source "Home Assistant".*
  - Bar: *Starts listening as soon as you save.* · `Cancel` · primary `Add listener`/`Save`.
- **Validation:** inline errors under each field, with a red border, a ⚠ icon and `aria-invalid`. The bar then says *Fix the 3 fields marked in red.*
  - *"Assist EN" is already used. Pick another name.*
  - *Use a port from 10310–10319: only these are published.*
  - *Port 10312 is used by Assist AR.*
  - *9000 is this app's port.* / *10200 is used by Piper (Home Assistant's voice).*
  - *"192.168.1.300" is not an IP address or range.*
- **Open question:** inline box (drawn, matches Workers → Edit) or the #50 dialog / bottom sheet?

### 56e · Engine picker, English-only guard (S)

- **Proposal:** four radio cards: **Parakeet v2** `English only` *fastest for English · laptop CPU* · **Whisper Turbo** *fast · GPU · any
  language* · **Whisper Large-v3** *most accurate · best for Arabic · GPU* · **LFM3-Audio** `English only` `optional` *LM Studio*.
- **The guard:**
  - With Arabic picked, Parakeet v2 and LFM3-Audio are disabled (dashed, faint), and their line reads *English only: pick Whisper for Arabic*.
  - Switching to Arabic while an English-only engine is picked selects **Large-v3**.
  - The server repeats the rule with a 422.
- **States:**
  - Parakeet not installed: the card stays selectable and its line reads *not installed on gpu-laptop · Install in Workers & models*.
  - LFM3-Audio not loaded: *loads on the first request (about 5 s)*.
  - LFM3-Audio is hidden while S0b is parked (open question).

### 56f · Security warnings (M)

- **Amber network access row (LAN, from 56b):** *Network access · Your network · 192.168.1.50* · *Ports 10310–10319. Devices on your network
  can connect to these ports. Each listener still only accepts the addresses you allow.* · `Change…` / `Turn off`.
- **Red "Any address" chip and row strip:** *Any device on your network can use this listener and get back what it heard.* · `Limit to Home Assistant`.
- **Red refused listener** (LAN bind, empty allowlist, Allow any not ticked): the status is `Not listening`, and the strip reads *Not listening: this port is
  open to your network and has no allowlist.* · `Add 192.168.1.60` (the last caller seen, else it opens Edit) · `Allow any address…`.
  That second button confirms first: *Anyone on your network will be able to use this listener. Allow?*

### 56g · Test (S)

- **Proposal:** `Test` (same label as Workers) sends `describe`, then the built-in English phrase, from this machine.
- **Result:** a `.wtest` line under the row:
  - pass: **✓ Test passed** · answered as **English** · heard "turn on the kitchen light" · **412 ms**
  - fail: **✗ Test failed** · *Parakeet v2 isn't installed on gpu-laptop, and the Turbo fallback is off.*
- **States:** while it runs, the button shows `Testing…` (disabled). The result stays until the next test or a reload.
- **Open question:** the Arabic listener gets an English phrase. Should we bundle an Arabic test clip?

### 56h · "Add it in Home Assistant" (S)

- **Proposal:** `Details` opens an inset panel. Its left column holds the three steps:
  1. Settings → **Devices & services** → **Add integration** → **Wyoming Protocol**
  2. Host `192.168.1.50` [Copy] · Port `10310` [Copy] → **Submit**
  3. Settings → **Voice assistants** → **English** → Speech-to-text: **Assist EN**
- **Footnote:** *The host is the address you chose in Network access. Home Assistant doesn't find it by itself: add it by host and port.* (no zeroconf)
- **Host rule:** the address chosen in Network access (56b) fills Host automatically. Before access is on, the steps say *Turn on Network access first*.

### 56i · Last requests (S)

- **Proposal:** the right column of Details is a small table: Time · From · Length · Engine · Latency · Result · Heard.
- **GPU column** (owner, 29 Oct): `freed qwen3.8-4b · 3.4 GB · 0.6 s` · `kept: LM Studio was answering` (the result is then *No room on the
  GPU · error*) · `no GPU needed` (Parakeet) · `–`.
- **Results in words:** `Answered`, `Answered` + amber `fallback` tag, `Blocked · not in allowlist`, `Busy · Home Assistant got an error`.
- **Empty:** *No requests yet. Ask your voice assistant something, or press Test.*
- **Footnote:** *Last 20, kept in memory only and cleared when the app restarts. Not saved to History.* With Keep in History on, it reads *Also saved to History.*

### 56j · Error states (M)

Each state is a status pill plus one strip with the way out:

- **Engine missing** (red): *Parakeet v2 isn't installed on gpu-laptop. Home Assistant gets an error until you install it or turn on the
  Turbo fallback.* · `Open Workers & models`
- **Port in use** (red): *Port 10312 is in use by another program on this machine. Stop it, or pick another port.* · `Edit port`
- **LM Studio down** (amber, fallback answering): *LM Studio isn't running at host.docker.internal:1234, so Whisper Turbo answers. Start LM
  Studio to use LFM3-Audio again (it loads on the first request, about 5 s).*
- **Worker busy** (amber, transient, shown while it is true): *The worker is busy with a transcription. Commands go to the next ready worker, else
  Home Assistant gets "busy" at once.*
- **Not enough VRAM** (amber), same slot: *LFM3-Audio needs 4.5 GB; 3.1 GB free on gpu-laptop.* LM Studio older than 0.4.0 reuses the #54b text.

### 56k · Mac host note (S)

- **Proposal:** on the Mac app, an amber note is added under the Network access row: **This Mac can't see who is connecting** · *Docker Desktop hides the
  caller's address, so allowlists can't protect these ports. Serve Home Assistant from the laptop (gpu-laptop) instead: its allowlist works
  and its GPU is faster.* · `Why this happens`.
- **Allowlist chips:** they turn amber with *not checked on a Mac*.
- **Open question:** should the Mac hide the whole card unless a listener exists?

### 56l · Phone layout (S)

- **Proposal:** below a 760 px card width (container query), each listener row becomes a block:
  - name + switch
  - the status pill
  - labelled lines: Port, Language, Engine, Allowed, Last request
  - `Test · Edit · Details` at 40 px
- **Details:** the steps stack, the Copy buttons are 36 px, and each request is two lines.
- **Form:** one column with 40 px fields (16 px input text, so iOS does not zoom).
- **Strips:** their buttons go full width.

### 56n · Conversation proxy (LM Studio) (M)

- **Problem:** HA's Local LLMs plugin calls LM Studio directly, so the app can't sequence the GPU between speech and chat (WYOMING-PLAN §12, owner, 29 Oct).
- **Proposal:** a small second card in Connections, under the Home Assistant card: **Conversation proxy (LM Studio)** · *for Home Assistant's
  Local LLMs*. The header end holds the status pill (`Listening · :10320` / `Not listening` / `Off`) and the on/off switch (off by default). There is no primary button.
- **Off state:** one line, *Home Assistant talks to LM Studio through this app, so speech and chat take turns on the GPU. Off: Home Assistant calls LM Studio directly.*
- **On, as `.kv` rows:**
  - **Port** `10320` + `Edit` · *same published range and allowlist rules as the listeners*
  - **Allowed**: chips. The 56f warnings are reused: amber LAN, red Any address, red refused when the allowlist is empty.
  - **API key**: right after it is generated, the full key + Copy + `Rotate key`, and amber *Shown once — copy it now. After this it is masked.*
    After that, `wsk_••••3f9a` + `Rotate key` · *created 29 Oct*.
  - **LM Studio**: *Uses your LM Studio settings from System → Wording*, the read-only base URL `http://host.docker.internal:1234`, and `Open Wording`.
  - **Model**: radios, *Use the model Home Assistant asks for* (default, passthrough) / *Always use:* + a select (`qwen3.8-4b`,
    `nvidia-nemotron-3.5-bolt-e4b` [sample]). The select is disabled until Always use is picked.
  - **Passed through** (owner, "Proxy API surface"): `/v1/models` · `/v1/chat/completions` (streaming, tool calls) · `/v1/completions` ·
    `/v1/responses` · LM Studio's read-only `/api/v0`·`/api/v1` model list, info and loaded state. A muted line reads *Download, delete and
    settings are never passed through.*
  - **Load and unload**: a switch, **Let Home Assistant load and unload models**, off by default, with the hint *When on, the GPU sharing is
    told, and nothing is unloaded mid-answer.*
  - **GPU**: one line, no control. *Takes turns with the listeners (Smart): loads the model as soon as a transcript is ready, never unloads mid-answer.*
- **Inset footer:**
  - left, **In Home Assistant → Local LLMs → LM Studio service**: URL `http://192.168.1.50:10320/v1` [Copy] · API key [Copy]. The key is shown only
    while it is new; after that it reads *the key you saved*.
  - right, **Last turns**: time · "heard" → · model · answer seconds · GPU (`kept loaded` / `freed Turbo · 2.2 GB`), with *Memory only, last 20. Text is never logged.*
- **Validation** (owner rule): the port refuses `1234`, the port of the configured LM Studio base URL, 9000/9001/10200/10201 and any listener port.
  The LM Studio case reads *That's LM Studio's own port — pick another one (e.g. 10320).* (drawn in `56n2`). The other cases reuse 56d's messages.
- **Error states (`56n2`):**
  - red *LM Studio isn't running at host.docker.internal:1234. Home Assistant gets an error for every turn.* · `Open Wording`
  - red *Model not found: qwen3.8-4b isn't in LM Studio any more.* · `Pick a model`
  - amber *3 requests refused · missing or wrong API key (401) · last from 192.168.1.77, 13:58.*
- **Open question:** 10320 is outside both `10300–10309` (default) and `10310–10319` (migration). Should the published range be widened to
  `…–10320`, or should the proxy default to the last port of the range (e.g. 10319)?

### 56n3 · Proxy updated after the LM Studio API review (S) — proposed

Drawn on top of approved 56n (states `proxy3`, `proxy3-err`); nothing else changes. Owner decisions 29 Oct: both OpenAI backends, then
"yes to all three" (Anthropic Messages, strip outside MCP tools, block `/api/v1/chat`) plus a proxy-held LM Studio token.

1. **Passed through** names the three HA backends: *OpenAI 'Conversations' (`/v1/chat/completions`) · OpenAI 'Responses' (`/v1/responses`) ·
   Anthropic 'Messages' (`/v1/messages`)*, then *Plus the model list (`/v1/models`), `/v1/completions` and LM Studio's read-only model info.*
   Muted: *Download, delete and settings are never passed through, and neither is LM Studio's own chat (`/api/v1/chat`).*
2. **MCP servers** row under *Load and unload*, same switch style: **Let Home Assistant use MCP servers** (off) · *Off: tools that point at
   outside servers are removed from requests. Home Assistant's own tools still work.*
3. **Token** (coordinator change of plan, 29 Oct): the proxy has **no token field of its own**. It reads the one LM Studio token from System →
   Wording (56n4). The LM Studio row gets a read-only second line: *Token: from System → Wording **(set)*** / ***(not set)*** · *Home Assistant's
   key is never sent to LM Studio.*
4. **Last turns**: a neutral `MCP tool removed` tag after the heard text on a turn where one was stripped (text, not colour; `title` explains).
5. **HA copy block**: *In Home Assistant choose: **OpenAI Compatible 'Conversations' API*** above URL + key.
- **Error (`proxy3-err`)**: LM Studio answers 401 → red line at the top (56n2 style): *LM Studio refused the token — check it in LM Studio →
  Developer → Server Settings. Home Assistant gets an error for every turn.* · `Open Wording`; the token line reads *(set · refused)*.
- **Phone**: rows stack like 56n; no sideways scroll at 390 (measured).

### 56n4 · Wording: optional LM Studio token (S) — proposed

- **Problem:** the app sends a fixed key `lm-studio` today, so Wording, Clean up and the proxy all fail if LM Studio's "Require
  Authentication" is on.
- **Proposal:** one row in the Wording card's **LM Studio** source, between Base URL and Model (Ollama: not shown):
  `LM Studio token` · masked password field · `Save` · `Clear` · hint *Optional · only needed if LM Studio requires authentication.*
  - Not set (default): placeholder *Not set*, Save disabled until typed, no Clear.
  - 401 from LM Studio: field red (`aria-invalid`) + *LM Studio refused the token — check it in LM Studio → Developer → Server Settings.* (`role=alert`).
- Stored like the other keys, never logged or echoed back (the field shows a fixed mask, not the value). Used by Wording, Clean up and the proxy.
- Injection: `changes/56n4-wording-token.js` (prefix `p56t-`); captures `tools/p56n3-review.cjs` → `review-out/p56-home-assistant/56n3/`.

### 56m · Fewer System tabs (M)

- **Problem:** 6 tabs today, and Connections makes 7. On a phone that is 4 rows and 182 px before any content.
- **Proposal:** group the shipped panels. No card changes. A merged tab shows its panels one after another, each under a small
  section heading (`THIS MACHINE`, `WORKERS & MODELS`, …).
- **Ids and links:**
  - Group ids reuse the first member's id, so most links need no mapping: `machine`, `text`, `storage`, `dictionary`, `connections`.
  - Aliases scroll to their section heading: `?tab=workers` → `machine#sec-workers`, `?tab=docs` → `text#sec-docs` (and in C,
    `?tab=dictionary` → `machine#sec-dictionary`; in B/C, `?tab=connections` → `storage#sec-connections`).
  - A plain `#/system` (sidebar / phone nav) still opens the first group at the top (29 Oct override). A tab click still scrolls to the top;
    only an alias deep link lands on its heading. There are no KPI cards on System, and none are touched elsewhere.

Measured on the real page at 390×844 and 2560×1440 (`raw/56m-measure.json`):

| Option | Tabs | Phone rows / strip height | Desktop strip | Phone landing page | What merges |
|---|---|---|---|---|---|
| Today | 6 | 3 / 138 px | 1 row | 844 px | – |
| #56 alone | 7 | **4 / 182 px** | 1 row | 846 px | – |
| **A (recommended)** | **5** | **3 / 138 px** | 1 row, 743 px | 2,450 px | **Machines & models** = This machine + Workers & models · **Text & documents** = Wording + Documents · Dictionary, Storage & access, Connections unchanged |
| B | 4 | 2 / 94 px | 1 row, 653 px | 2,406 px | as A, plus **Access & connections** = Storage & access + Connections |
| C | 3 | 2 / 94 px | 1 row, 484 px | 3,018 px | **Transcription** = This machine + Workers & models + Dictionary · Text & documents · Access & connections |

- **Recommendation: A.**
  - It absorbs Connections at today's phone height (3 rows, 138 px).
  - It keeps every approved split: Dictionary stays its own tab (#51), and Connections is the #52a home.
  - Each merge joins two things the owner already uses together: the worker and its models, and the text model and the documents.
- **Why not the others:**
  - B saves one more phone row, but it puts retention and the network password in the same tab as Home Assistant.
  - C files Dictionary under Transcription. That is a reasonable reading, because the terms feed Whisper, but it undoes #51's tab, and its
    landing page is the longest (3,018 px on a phone).
- **Labels:** `Machines & models` and `Text & documents` both fit one line at 390 px.
- **Open questions:**
  - Keep the per-section headings (drawn), or drop them?
  - Should the Workers count chip move to `Machines & models` (drawn)?

## Not in this round

The History `Home Assistant` Source label (plan screen 12) and the API page section (13) need no new pattern. They reuse the #52b Source filter
and the ApiDocs sections, and they can be added at build time without review.

## Handoff (after approval)

- **Components:**
  - `web/src/components/WyomingCard.tsx` + `WyomingListenerRow.tsx`
  - the form, a `WyomingForm` that reuses `.wform`/`.fl`
  - the new CSS from `changes/56-home-assistant.js` (`.ha …`, prefix `p56-`, rename on build)
- **System.tsx:** tab `{ id: "connections", label: "Connections" }` appended, plus `isSystemTab` in `lib/router.ts`.
- **Tests:**
  - every state above
  - the English-only lock (Arabic disables Parakeet/LFM3 and moves to Large-v3)
  - port validation (range, duplicate, reserved)
  - the refuse rule copy, the presets' payloads, the Copy text, the `?tab=connections` deep link
  - the strip at 390 has no sideways scroll
  - the last-requests text never appears in the logs (backend)
