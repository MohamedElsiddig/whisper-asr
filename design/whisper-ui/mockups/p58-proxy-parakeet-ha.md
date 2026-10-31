# #64 Proxy card vs the built API · Parakeet in Home Assistant · Unload when idle: spec, proposed

Design only, 2026-10-30 (owner request). Nothing is built, committed or written to the live app. Owner decisions in
`decisions.md` override this spec. (The file is named `p58-…` as requested; `#58` is already used in decisions.md,
so the change ids are **#64**.)

- **Sheet:** `mockups/p58-proxy-parakeet-ha.html`. It is self-contained (real `styles.css`, Inter and JetBrains Mono embedded, the
  approved 56 renderer plus the #64 renderer), with a light/dark toggle and desktop + 375 px frames for every state. `?phone=1` gives phone only.
- **Prototype:** `changes/64-proxy-parakeet-idle.js` (`P64.proxy`, `P64.ha`, `P64.idleBlock`). The same code drives the live injection and the sheet.
- **Captures:** `review-out/p58-proxy-parakeet-ha/`, made with `tools/p58pp-review.cjs` and run through `tools/run.sh`. They are read-only:
  non-GET requests are aborted and the provider `/models` and `/test` calls are stubbed. `/Users/<name>` is masked to `/Users/you`.
  The sheet is built with `tools/p58pp-sheet.py`.
- **Image names:**
  - `64x-zoom-{desktop,phone}-{light,dark}.png` is one change at 2560×1440 or 390×844, 2×. The left side is BASE or APPROVED; the right side is NEW.
  - `64-{A,B,C}-page-*` is the whole real page today next to the page with that part injected.
  - `64-sheet-{A,B,C}-*` is the states sheet.
- **CURRENT:** the app on :9000 doesn't have the Connections tab yet (MU56 is built but not deployed), so A and B are drawn on the real
  System page. A sits on top of the **approved 56n + 56n3 renderer**. B sits on the **built MU56 form/row**, redrawn from
  `WyomingForm.tsx` and `HomeAssistant.tsx` (read only). C is the **real** Worker card (This Mac, real data).
- **[sample]:** Home Assistant `192.168.1.60`, laptop `192.168.1.50` / `gpu-laptop`, an unknown device `192.168.1.70`, keys, model ids,
  requests and latencies.
- **Overflow:** `scrollWidth = 390` in every captured state (`raw/overflow.json`) and in the sheet.

## Changes

| # | Change | Effort | Impact |
|---|---|---|---|
| **A · Proxy card: only what the built API forces** ||||
| 64a | Port is fixed (`LM_PROXY_PORT`, no `port` in PATCH): `10320 · fixed · outside the listener ports, never LM Studio's own`, no Edit and no inline port validation | S | medium |
| 64b | Not-listening strip per `reason` with a way out: port_in_use / bind_failed → `Try again`; port_is_lmstudio → `Open Wording`; port_reserved → `Change…` (Network access); needs_allowlist → 56f strip; no_key → `Create key` | M | high |
| 64c | Key: created on the **first switch-on** (PATCH answers it once), `lmp_` + 43 chars (not `wsk_`), masked `lmp_••••3f9a · created 30 Oct, 14:02`; `Rotate key` asks first (the old key stops at once) | S | high |
| 64d | `Test` in the header + one result line (POST `/test`). It replaces 56n2's "LM Studio isn't running" and "Model not found" strips, which the state can't know | M | high |
| 64e | `Last turns` → **Recent requests**: Time · From · Request · Model (+ `always use`) · First word · Total · Result in words (+ `MCP tool removed`). No "Heard" column and no GPU column: the API keeps neither | S | high |
| 64f | Refused callers are **counts only**: `3 refused · missing or wrong API key · 2 blocked · address not allowed · 1 turned away · 4 answers already running · since the app started`. 56n2's "last from 192.168.1.70, 13:58" is dropped | S | medium |
| 64g | New warnings: Wording uses another source (`upstream_not_lmstudio`), Base URL has `user:pass@` (`upstream_has_credentials`), token saved for another address (`token_not_for_this_host` → `(set · saved for another address — not sent)`), Network access off (`not_published`) | S | medium |
| 64h | Field fixes: LM Studio shown as `host:port`; "Always use" list = LM Studio's list (from Test); 422 `model_required` → `Pick the model to always use.`; HA URL from `url_hint`, or `Turn on Network access first` | S | medium |
| **B · Parakeet v2 in Home Assistant (stage MR)** ||||
| 64i | Engine card **Parakeet v2** is selectable for English (`English only` chip, `fastest for English · no word list`); English preset `English · Parakeet v2 :10310` + `English falls back to Whisper Turbo.` | S | high |
| 64j | `If Parakeet v2 can't answer` [Use Whisper Turbo (recommended) / Large-v3 / No fallback] (approved 56d) with the hint `Speech that isn't clearly English, or no answer in 6 s, goes here.` + `How this works` (80 % bar, 6 s, missing, HA lists Parakeet v2 (English)). `Runs on` = the worker select, hint `Parakeet v2 and its fallback run here.` The CPU/GPU choice is **deferred** (not shown) | S | high |
| 64k | Dictionary sub-line: `Parakeet v2 can't take a word list — only the Whisper fallback uses it.` (57g wording) | S | low |
| 64l | Row Engine: `Parakeet v2` / `gpu-laptop · → Turbo if not English or over 6 s`; Last requests show the engine that answered + tag `fallback · not English` / `fallback · Parakeet over 6 s` / `fallback · Parakeet missing`; Details step 4 `Home Assistant lists Parakeet v2 (English)…`; Test names the engine | S | high |
| 64m | Errors (57h + 56j wording): add-on missing (`make setup-parakeet` + Copy), not on the worker (`update the worker`), not downloaded (`Open Workers & models`). Amber `Listening · on fallback` while the fallback answers; red `Engine missing` with no fallback. The form card stays selectable with the reason in amber | M | high |
| **C · Unload when idle, per model kind, per worker** ||||
| 64n | Worker card: the read-only `Idle unload` row becomes **Unload when idle** with one select per kind: Whisper · Text model · Voice model (1, 2, 5, 10, 15, 30 min, 1, 2, 8, 24 h, `Never — keep it loaded`). The defaults are Whisper 5 min, text 5 min and **LFM3-Audio 30 min** (owner). The status reads `loaded now · unloads in about N min` / `not loaded · loads on the next job` / Never → amber `holds about 3.3 GB of GPU memory`. A kind the worker doesn't have shows `—` + why. Option B (a select on each model row) is drawn but not recommended | M | high |
| 64o | Plain words under the block (owner): `Room for other work: when Whisper or the text model needs space on the graphics card, an idle LFM3-Audio voice is unloaded first, even before its 30 min are up — never in the middle of a sentence. Speaking can free an idle text model, never Whisper.` | S | medium |
| 64p | Storage & access → Settings: the global `Model idle unload [5] min` row becomes a pointer: `Unload when idle · Set per model on each worker · Open Machines & models · This Mac: Whisper 5 min, text model 5 min` | S | low |

Recommended order: 64c → 64b → 64d → 64e → 64f → 64a → 64h → 64g · 64i → 64j → 64l → 64m → 64k · 64n → 64o → 64p.

## A · notes

- The approved card is kept: header, Allowed, LM Studio + token line, Model radios, GPU line, Passed through, Load and unload, MCP, HA
  copy block and phone stacking. Only the rows above change.
- **Test results** (`.wtest` under the header):
  - `listening` + `upstream_ok` → `Test passed · listening on :10320 · LM Studio answered with N models · 84 ms`.
  - Otherwise the API `error` sentence is shown as is (it is already in plain words), plus `Open Wording` for unreachable/auth.
  - `listening=false` → `the proxy isn't listening on :10320 (see above)`.
  - Model missing is derived in the UI: `model_mode=fixed` and `model ∉ models` → `Pick a model`.
- **Request words** (route key → label): `chat` Conversations · `responses` Responses · `messages` Messages · `completions` Completions ·
  `models`/`model`/`v0_*`/`v1_models` Model list · `load`/`unload` Load model / Unload model.
- **Outcome words:**
  - `ok` → Answered (+ `· streamed`)
  - `cancelled` → Stopped by Home Assistant
  - `blocked` → Refused · not passed through
  - `load_disabled` → Refused · Load and unload is off
  - `method_not_allowed` → Refused · wrong method
  - `busy` → Busy · 4 answers already running
  - `upstream_error` → LM Studio answered <status>
  - `lmstudio_unreachable` → LM Studio not answering
  - `lmstudio_auth` → LM Studio refused the token
  - `lmstudio_timeout` → Timed out (no first word)
  - `timeout` (after the answer started, idle 60 s or 600 s total) → Cut off · LM Studio went quiet
  - `upstream_broke` → Cut off · LM Studio broke off
  - `write_stall` → Home Assistant stopped reading
  - `body_*` / `invalid_json` / `unsupported_media_type` → Refused · bad request
  - `proxy_error` → Error
  - A red/green `.tres` is always paired with the word.
- `Test` is a `.btn sm` (one primary per view still holds; the card has no primary). Phone: 40 px buttons, strips stack, the key wraps
  (`word-break: break-all`), and Recent requests are two-line rows with `first word` / `total` labels.

## B · notes (backend fields MR must provide; the UI only reads them)

- The listener uses `engine: "parakeet"`, `model: "parakeet-tdt-0.6b-v2"` and `fallback_model: "turbo" | "large-v3" | null`
  (default turbo). `language` stays `en`.
- Recent rows need `fallback_from` (exists) plus a new **`fallback_reason`: `not_english` | `timeout` | `unavailable`** (optionally the
  detected language and its probability for a `title` tooltip).
- `engine_state.reason`: `addon_missing` (Mac), `not_supported` (worker lacks it), `model_missing` (not downloaded), `offline`. With a
  fallback, state stays `listening` → amber; without one → `engine_unavailable` → red (existing `statusView`).
- The Wyoming `info` advertises only Parakeet v2 with `languages: ["en"]` (owner). The Details step 4 says so.
- "Runs on: CPU / GPU" (56d edit) is **deferred** by the owner. The built worker select stays, and no device line is drawn.
- Arabic, the Text-to-speech kind and the other cards are unchanged.

## C · notes (backend needs)

- The worker `/config` today takes only `idle_unload_min` (Whisper). It needs `text_idle_unload_min` and `tts_idle_unload_min` (CUDA
  worker, `ttsruntime`) and the Mac `TextModelState`. Each value is 1–1440 min.
- **`Never` needs a new value** (for example `null` or `-1`): today `0` means "unload right after each request".
- `/health` should report, per kind: `loaded`, `last_used_at` and the setting, so the UI can show `unloads in about N min`.
- The settings are saved on the worker (it survives app restarts) and are mirrored in the app's worker row, so a restarted worker gets them
  back (same as `model_idle_unload_min` today).
- 64o describes behaviour that already exists in `ttsruntime` (a transcription's VRAM pre-flight tries `evict_if_idle`, never mid-sentence;
  speech can drop the idle text model, never Whisper). With the owner's decision, the copy says an idle LFM3 is freed even before its
  30 min are up.
- Remote workers show the same block in their Edit panel (Workers card). LM Studio models keep #54 residency, so the block says
  `LM Studio's own models follow LM Studio's settings.`

## Hand-off checklist (frontend, after approval)

- **A** goes into the `ProxyCard` in `HomeAssistant.tsx` (replace "Coming soon"). It needs `api.lmProxy.get/patch/rotate/test` in `client.ts`
  and `ProxyState` types in `types.ts`.
  - Copy helpers go in `lib/lmproxy.ts`, unit-tested like `lib/wyoming.ts`.
  - Keep the shown-once key in component state only. Never write it to the store or localStorage, and drop it on unmount.
  - Use `no-store` responses.
  - Refresh the state after PATCH/rotate. Poll `GET` every 10 s while the tab is open, for `recent`/`counters`.
- **B** goes into `WyomingForm.tsx`: enable the Parakeet card, add the fallback select + `How this works` (`aria-expanded`, a region) and the dictionary
  sub-line. `lib/wyoming.ts` gets `engineLabel` → `Parakeet v2`, `engineSub` with the fallback, and `sttOutcome` tag from
  `fallback_reason`. Add the new `stripText` cases. Update the preset label.
- **C** goes into `System.tsx` (worker card) and `WorkerForm.tsx` (remote workers). Save on change with an inline "Saved" note and roll back on
  error. In the Settings card, replace the idle row with the pointer.
- **Tests:**
  - every `reason`/`warning`/outcome has words
  - key never persisted
  - Test result variants
  - Parakeet disabled for Arabic, and switching to Arabic selects Large-v3
  - fallback tag per reason
  - idle select values incl. Never
  - `scrollWidth = 390` at 390 in every state
  - light + dark contrast

## Questions for the owner

1. **Proxy port (64a):** do you accept the port as fixed at 10320 (it is set by the install, and the UI only reports clashes)? Or should the
   backend add `port` to the settings so it can be changed in the UI, which is your "all settings from the UI" rule?
2. **Recent requests (64e):** the built proxy never keeps what was said (privacy by design), so "Heard" and the GPU column go. OK, or should
   the backend keep the last 20 texts in memory, the way the listeners do?
3. **Parakeet fallback (64j):** should the default stay **Whisper Turbo**, and should "No fallback" be offered at all?
4. **Unload when idle (64n):** option A (one row per kind on each worker), as recommended, or option B (a select on each model row)? Is the
   longest choice of 24 h OK, next to Never?
5. **64p:** should the global Settings row be removed (it becomes a pointer), or kept as "default for new workers"?
