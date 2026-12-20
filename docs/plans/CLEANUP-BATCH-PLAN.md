# Clean-up batch — plan (small items + laptop Restart/Stop)

> **Purpose:** Plan for a batch of small fixes and worker Restart/Stop controls. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> **Owner answers (10 Nov): "yes" — all 13 recommendations** (thinking auto/per task/high doubles local budget only; OpenCode format check only; LM Studio token checked as you type; Mac password checked on Return; one far-field switch + "boost off" tag; Restart/Stop on the Mac too; refuse while a job runs with "Stop anyway"; network warning banner + header pill; HTTPS proxy counts as open; no Mac menu warning now; revert this Mac to 127.0.0.1 — done 10 Nov). UI approved without mockups (decisions.md "Clean-up batch").

Status: **PLAN** (architect, 10 Nov). Nothing built. Owner, 10 Nov: do these after P8.1 and before the next phase.
Source rows: `docs/whisper-asr-before-after.md` "Small items" and "Laptop Restart/Stop button" (A64, A65, A76; the
far-field switch belongs to #70). The fourth item of the batch, **a Mac as a remote worker (#50)**, has its own plan,
`docs/plans/WORKER-MAC-PAIRING-PLAN.md`, and is being built; it is not repeated here.

Placeholders only: app machine `192.168.1.50` / `gpu-laptop`, home `/Users/you`, ids `<job-id>`.

Every UI item below goes through the `design-review` skill (ui-ux-designer: spec, `decisions.md` entries starting
at the next free number after #76, CURRENT vs NEW at 2560x1440 and 390x844, light and dark, owner yes/no) **before**
it is built. This plan lists UI options only; it makes no UI decisions.

---

## Summary

Four small items:
1. **Thinking level per task (A64).** Let the owner set how much a text model "thinks" separately for clean-up,
   translate, edit, assistant, summaries and documents, wherever the model supports it.
2. **Keys checked as you type (A65).** The key format is checked at once. A free, debounced live check then
   confirms the key, but only where a free endpoint exists. It never makes a paid call.
3. **Far-field boost switch (#70).** The existing hidden `wyoming_enhance` setting gets a visible, global on/off switch
   (default on) on the Home Assistant card.
4. **Laptop Restart/Stop (A76).** Fix the Linux "This machine" card, which always offers "Set up…" because its state is
   computed from the Mac-only builtin row. Add Restart/Stop for the local CUDA worker through the host helper, and warn
   when the app is published on the network with no access password (Mac and Linux).

Suggested order: **4 → 3 → 2 → 1** (smallest risk first, laptop-dependent work batched; see the end).

---

## Item 1 — "Thinking" level per task (A64, OpenWhispr sweep)

### 1.1 What exists

| Where | What |
|---|---|
| `app/src/whisper_app/text_models.py:128-133` | `REASONING_EFFORT_OFF = "none"`, `RETRY_TIMEOUT_MAX_SEC = 60` |
| `text_models.py:1881-1897` `generate()` | One entry point for every text-model task; routes to builtin / cloud / local. No task name is passed. |
| `text_models.py:2048-2103` `_generate_local()` | LM Studio / Ollama body has **no reasoning field**. A 200 with empty `content` plus `reasoning_content` (or `finish_reason: length`) → `_retry_without_reasoning()` (`:2013`) sends `reasoning_effort: "none"` once. The response_format 4xx-retry pattern is at `:2072-2083`. |
| `text_models.py:2008-2010` `_chat_once` | Reads `reasoning_content` (LM Studio) or `reasoning` (some Ollama builds). |
| `text_models.py:2038-2046` `_no_answer_sentence` | "Turn thinking off in …" failure text. |
| `text_models.py:787` | Built-in registry rows carry `thinking_default` (forwarded, not used). |
| `worker/cuda/textruntime.py:386` | Built-in llama-server child runs with `--reasoning off --reasoning-format none`: **the built-in can never think**. |
| `app/src/whisper_app/providers.py:272-277` `_anthropic_generate` | Claude: `thinking={"type":"adaptive"}, output_config={"effort":"high"}`, **hard-coded**. |
| `providers.py:300-330` `_openai_generate` | OpenAI / OpenCode Zen / Go / custom: no reasoning parameter sent. |
| Callers (each is one "task") | `cleanup.py:668,752` (transcript clean-up, per-run pick via `run_config`), `dictation_cleanup.py:465` (dictation clean-up), `translate.py:265` + `audio_translate.py:252` (translate), `dictation_edit.py:480` (edit by voice), `assistant.py:483-487` `_call` (assistant routing / ask / summaries; `assistant_summary.py` goes through it), `docs_gen/service.py:196,207` (documents; calls `ProviderClients.generate` directly, cloud only) |
| Settings | One global text model (`text_model_*` keys, `PUT /api/textmodel`, contract `docs/API-CONTRACT.md:2003+`, row at `:2035`). The change feed already maps the `text_model_*` prefix to topic `textmodel`. |

### 1.2 Design

**Levels:** `auto | off | low | medium | high`.
- `auto` means today's behaviour, byte for byte. Local requests send no field and keep the existing reasoning-only retry.
  Claude keeps adaptive thinking with effort `high`. Other cloud providers send no field. Making `auto` the default
  means nothing changes until the owner picks a level.

**Tasks (six keys):** `cleanup` (transcript and dictation clean-up), `translate` (text and audio translate), `edit`
(edit by voice), `assistant` (intent routing and ask), `summaries` (assistant summaries), `documents` (docs_gen).

**How each level is sent** (one helper, `thinking_params(source_or_kind, level) -> dict | None`, in `text_models.py`):

| Where the model runs | auto | off | low / medium / high |
|---|---|---|---|
| LM Studio, Ollama (OpenAI-compatible `/v1/chat/completions`) | nothing | `reasoning_effort: "none"` | `reasoning_effort: "<level>"` |
| Built-in (worker llama-server) | n/a | n/a | n/a. Always off; the setting reads "not available" for this source. |
| Claude (`anthropic`) | adaptive + effort `high` (today) | `thinking: {type: "disabled"}` | adaptive + `output_config.effort: <level>` |
| OpenAI | nothing | `reasoning_effort: "none"` (verify per model; older models accept only `minimal`) | `reasoning_effort: <level>` |
| OpenCode Zen / Go, custom OpenAI-compatible | nothing | `reasoning_effort: "none"` | `reasoning_effort: <level>` |

**Refusal rule** (reuse the `response_format` pattern at `text_models.py:2072-2083`). If the server answers 400, 404,
415 or 422 to a request carrying the field, retry **once** without it. Remember "unsupported" for that
`(source/provider id, model)` in memory for the process lifetime, and log one line. A cloud retry costs a second
request. It is a failed request, normally not billed, but say so in the contract.

The existing reasoning-only retry stays. With a level other than `auto`/`off`, a reply that is only reasoning still
gets one `off` retry, as today.

**Plumbing.** Add `task: str | None = None` to `TextModels.generate()`. It resolves the level from settings and passes
`thinking=<params>` into `_generate_local` (merged into `body`) and `_generate_cloud` → `ProviderClients.generate(...,
effort=<level>)`. `docs_gen/service.py` passes `effort` straight to `clients.generate`. Each caller in 1.1 passes its
task name, a one-line change per call site.

**Storage.** One settings key, `text_model_thinking` = `{task: level}`, with missing tasks meaning `auto`. Its prefix
gives live updates on topic `textmodel` for free.

### 1.3 API changes (contract text draft, to append to "Text model + Clean up")

> **Thinking level per task (A64).** `GET /api/textmodel` gains `thinking`: `{cleanup, translate, edit, assistant,
> summaries, documents}`, each `"auto" | "off" | "low" | "medium" | "high"` (a missing or unknown stored value reads
> as `"auto"`), and `thinking_support`: `"yes" | "no" | "unknown"` for the saved source (`no` for Built-in;
> `unknown` for LM Studio/Ollama/custom until a request with a level has been answered; `yes` for Claude/OpenAI).
> `PUT /api/textmodel` accepts a partial `thinking` object (`{"cleanup": "off"}` changes one task); `422` for an
> unknown task or level, or a non-object. `auto` = the request is sent exactly as before this change. Any other
> level adds `reasoning_effort` (OpenAI-compatible servers and providers) or the Claude `thinking`/`effort`
> fields; a server that refuses the field (400/404/415/422) gets one retry without it and the pair
> (source or provider, model) is remembered as unsupported until the app restarts (one log line, no error shown).
> The Built-in model never thinks; its levels are ignored. Higher levels on a cloud provider cost more output
> tokens. The per-run clean-up pick (#46c) uses the `cleanup` level.

### 1.4 UI options for ui-ux-designer (no decision here)

- **A.** A compact "Thinking" table in System → Text & documents → Text model: six rows (task name + a select).
  It is greyed with one line when the source says `no`, and a note appears when the source says `unknown`.
- **B.** One select ("Thinking: auto") on the Text model card, with a "Per task…" disclosure that opens the six
  selects.
- **C.** A select on each task's own card (Clean up, Translate, Dictation edit, Assistant, Documents/Prompts).
  This is closest to the work, but six places to maintain.
- **Mac app:** (a) nothing, because the setting lives in the app and the Mac app only triggers tasks; or (b) a read-only
  line in Settings → Clean up. The pair page's per-run picker (#46c) could show the level as text; no new control.

### 1.5 Tests (Docker)

- `app/tests/test_text_models*.py`: the body for each source × level (fake transport). `auto` is byte-identical to
  today, which is a snapshot of the request. Check the 4xx refusal → one retry without the field → remembered (the
  second call sends no field). Check the reasoning-only retry still works with a level set. The Built-in ignores the
  level.
- `test_providers*.py` with fake Anthropic/OpenAI factories: `effort` mapping (`disabled`, `low`…`high`, default
  unchanged). **No real provider calls and never the owner's keys.**
- API: `PUT /api/textmodel {thinking}` validation (422s), merge semantics, change event `keys: ["text_model_thinking"]`.
- Every caller passes its task name (one test per caller asserts the level reached the fake server).
- Web (vitest): renders the chosen option, sends the partial PUT, and shows the greyed state for the Built-in.

### 1.6 Laptop / Mac, effort, risks

- **Mac can do all of it** with fakes. One optional real check: LM Studio on the Mac with a reasoning model (for
  example a Qwen3 thinking model) at `off` and at `high`. It is free and local.
- **LAPTOP REQUIRED (verify only):** Ollama on the laptop. Check whether its `/v1/chat/completions` honours
  `reasoning_effort` (version-dependent; if not, the refusal or ignore path applies and the UI says "unknown").
- **Effort:** M. Backend about 1 day, web about 0.5 day after the mockup, tests about 0.5 day.
- **Risks:** (1) Providers ignore the field silently. It is harmless but looks like it "doesn't work"; `thinking_support`
  says `unknown`. (2) `high` on a local reasoning model can exhaust `max_tokens` and the per-call timeouts (clean-up
  batches 300 s, assistant `PER_CALL_MAX_SEC`). Mitigation: keep the reasoning-only retry, and consider raising
  `max_tokens` with the level (open question 3). (3) Claude effort names and `disabled` must match the SDK version in
  the image. Verify against the pinned `anthropic` package, with a test using the fake factory.
- **Rejected:** a per-provider or per-model level (too many knobs); one global level (the owner asked for per task);
  sending `chat_template_kwargs.enable_thinking` (server-specific; `reasoning_effort` is the common field LM Studio
  already accepts here).

---

## Item 2 — Provider / API keys checked as you type (A65, OpenWhispr sweep)

### 2.1 What exists

| Where | What |
|---|---|
| `web/src/components/ProvidersCard.tsx:43` | Key field (`KeyField`, password/show). `:51` `TestResult`, `:230` **Test** button → `POST /api/providers/{id}/test`. `:300-320` custom-provider form (label, base URL, model, key). |
| `app/src/whisper_app/providers.py:332-352` `ProviderClients.test` | A **1-token completion**. That is a real, tiny, possibly billed call. It is not "free". |
| `providers.py:359-391` `list_models` | `GET /models` with the key. Free on Anthropic and OpenAI and rejects a bad key (`KEY_REJECTED`). **OpenCode Zen/Go's list is public, so a bad key still returns 200** (`PUBLIC_MODEL_LISTS`, `:51`). Custom: `GET {base}/models` with the key. |
| `app/src/whisper_app/api.py:576-605` | `POST /providers/{pid}/test`, `GET /providers/{pid}/models` (saved rows, plus `new:<kind>` without a key). |
| `web/src/components/CloudWorkerForm.tsx:213-225` | Cloud STT key (Groq/OpenAI). Its Test already uses the free path: `POST /api/workers/test` → `cloud_stt.py:442` `GET {base}/models`. |
| `web/src/lib/cloud.ts:12-13` | `KEY_HINT`, `KEY_PLACEHOLDER` (`gsk_…`, `sk-…`). |
| `web/src/components/TextModel.tsx:197-203,532-545` | LM Studio token field (write-only). It is checked only after save, by the probe. |
| `dictate/mac/Sources/WhisperDictate/Settings.swift:168-175` | Mac app: the app's access password (`SecureField`), checked only on use. |
| `ApiKeys.tsx` | App-generated client keys. Nothing is typed there, so out of scope. |

### 2.2 Design

**Stage A, instant format check (web only, no network).** A pure function `keyFormat(kind, value)` in a new
`web/src/lib/keys.ts` returns `{state: "empty" | "ok" | "warn" | "bad", message}`:
- `bad` (Save disabled): whitespace or a line break inside the key; a `Bearer ` prefix (offer to strip it); a value
  that is a URL; fewer than 16 characters.
- `warn` (Save allowed): a prefix that does not match the provider, for example a Claude key in the OpenAI field
  (`sk-ant-` vs `sk-`, `gsk_` for Groq). Known prefixes are only a hint, because providers change formats. Anything
  else is `ok`.
- Same rules for the cloud-worker key field and the custom-provider form. The LM Studio token gets the whitespace and
  URL rules only.

**Stage B, debounced free live check.** It runs when Stage A says `ok`/`warn` and the value has not changed for
800 ms. It runs once per distinct value, cancels the previous request (AbortController), and only while the form is
open. It uses **only free list endpoints:**
- Claude, OpenAI, custom: a new **draft** endpoint (below) that runs `list_models` with the typed key and **stores
  nothing**. 200 → "Key works · N models". `KEY_REJECTED` → "Key rejected".
- OpenCode Zen/Go: **no free check exists** (the public list does not authenticate). Show "Format looks right ·
  checked when you press Test". No automatic call.
- Cloud STT workers (Groq/OpenAI): reuse `POST /api/workers/test` with the draft body, which is already free.
- LM Studio token: optional. Reuse `GET /api/textmodel/models?source=lmstudio` with a draft `token` header, which is
  local and free. Open question 5.
- The existing **Test** button stays manual (1 token). Its label or help text should say it sends one tiny request
  (designer).

### 2.3 API changes (contract text draft, to append to "Document-generation providers")

> **`POST /api/providers/check`** (A65, new): checks a key **without saving it**. Body `{kind, api_key, base_url?}`
> (`base_url` required for `openai_compatible`; `kind` one of `anthropic | openai | opencode_zen | opencode_go |
> openai_compatible`). Calls only the provider's free model list with that key (never a completion), with a 10 s
> timeout, no cache write. `200 {ok: true, models: N}`; `200 {ok: false, code: "key_rejected" | "unreachable" |
> "unexpected", message}`; `200 {ok: null, code: "not_checkable", message}` for OpenCode Zen/Go (their model list is
> public, so a bad key cannot be told apart without a paid call). `422` bad kind / missing base URL / key over 512
> characters. Same-origin check as the other writes; behind the access password. The key is never logged, stored,
> echoed or included in an error message (redacted like `cloud_stt._redact`). Rate limit: 10 checks per minute per
> client, then `429`.

The cloud-worker draft test (`POST /api/workers/test`) is unchanged.

### 2.4 UI options for ui-ux-designer

- **A.** An inline status line under the key field (aria-live): grey "checking…", green "Key works · 42 models",
  amber "Looks like a Claude key", red "Key rejected".
- **B.** An icon inside the field's right edge (tick, spinner, warning) with a tooltip, plus the same text for
  screen readers.
- **C.** A only for errors, nothing when it is fine (quietest).
- Applies to the Providers card key field, the custom-provider form and the cloud-worker form. Optionally the LM Studio
  token.
- **Mac app:** the access-password field could get a "Check" that calls `GET /api/health` with Basic auth (free).
  Options: (a) none; (b) a check on commit (Return); (c) a debounced check. This is a separate, small Swift change
  (open question 6).

### 2.5 Tests (Docker)

- `app/tests/test_providers_api.py`: `/providers/check` with fake factories / `httpx.MockTransport`. Cover ok,
  rejected, unreachable, OpenCode → `not_checkable` with **no outbound call**, 422s, 429, key absent from logs and
  responses (caplog), nothing written to the `providers` table or the model cache, and the cross-origin 403.
- Web vitest: `keyFormat` table tests. Debounce (fake timers): one request per distinct value, the stale one aborted,
  no request for `bad`. OpenCode makes no request.
- Playwright review script (tools image): stubs `/api/providers/*` and `/check`, as all scripts already stub `/test`.
- **Never the owner's keys** (OpenCode Go especially). Fakes only.

### 2.6 Laptop / Mac, effort, risks

- All of it on the Mac. **No laptop work.**
- **Effort:** S-M. Backend about 0.5 day, web about 1 day after the mockup.
- **Risks:** (1) Prefix rules go stale, so a mismatch is only `warn`, never a block. (2) Sending a key while typing
  means partial keys hit the provider. The debounce, the format gate and the length minimum keep this to about one
  call per finished paste. (3) The custom `base_url` is user-supplied, the same exposure as the existing
  `/api/workers/test`. Same-origin and password protection apply. (4) OpenCode cannot be checked for free. Do not
  pretend otherwise.
- **Rejected:** auto-running the existing Test (a paid 1-token call, against the owner's rule); validating by saving
  first (it leaves a bad key stored).

---

## Item 3 — Optional visible on/off switch for the far-field boost (#70)

### 3.1 What exists

| Where | What |
|---|---|
| `app/src/whisper_app/config.py:90-93` | `WYOMING_ENHANCE` (default 1), `WYOMING_DENOISE` (default 0) env |
| `app/src/whisper_app/api.py:128-130` | Hidden `wyoming_enhance` / `wyoming_denoise` in `SettingsPatch` (StrictBool; null → 422 at `:494-500`) |
| `app/src/whisper_app/services.py:543-553` `farfield_options()` | Cached switch read per utterance; `:558` `GET /api/settings` returns them **only once stored**; `:693-695` cache dropped on change (applies to the next utterance, no restart) |
| `app/src/whisper_app/wyoming_server.py:524-532` | Off → `farfield.off_record()`; on → `farfield.enhance` in a thread |
| `app/src/whisper_app/farfield.py:144` | `off_record("off")`; `web/src/components/HomeAssistant.tsx:865-878` `levelLabel` shows no tag for `off` |
| `app/src/whisper_app/wyoming_api.py:149` | `GET /api/wyoming` overview (the HA card's endpoint; `wyoming_*` keys already emit topic `wyoming`) |
| `docs/API-CONTRACT.md:1465-1474` | Contract: global, "no per-listener setting", switch is env + hidden runtime setting |
| `docs/HANDOFF.md:93-95` | #70 guard retune notes; tested by the owner 9 Nov ("better, still monitoring") |
| `app/tests/test_wyoming_api.py:280`, `test_wyoming_server.py:1106` | Existing switch tests (the second asserts the key is absent from `GET /api/settings` until stored) |

### 3.2 Design

The backend already works. Only an **effective-value read** and the UI are missing.
- `GET /api/wyoming` gains `farfield: {enhance: bool, from: "default" | "saved"}`. `enhance` is the value
  `farfield_options()` returns (saved wins over env). `GET /api/settings` stays as it is, so the existing test holds.
- The switch writes `PUT /api/settings {"wyoming_enhance": true|false}`, which already exists.
- Default **on** (env default unchanged). It stays **global**, as in the contract.
- Recent rows when off: today the tag is hidden (`levelLabel` returns null for `off`). Optional: a muted "boost off" tag
  so a quiet miss can be explained (designer).
- `wyoming_denoise` stays hidden (the owner asked only for the boost).

### 3.3 API change (contract text draft, to append to the #70 bullet)

> **Switch (visible, clean-up batch):** `GET /api/wyoming` returns `farfield: {enhance, from}`: the value the
> listeners use now (`from: "saved"` when `wyoming_enhance` is stored, else `"default"` = `WYOMING_ENHANCE`). The
> Home Assistant card's switch writes `PUT /api/settings {wyoming_enhance}`; it applies to the next utterance with
> no restart and emits the `wyoming` change topic. `wyoming_denoise` stays hidden.

### 3.4 UI options for ui-ux-designer

- **A.** A card-level row on Home Assistant (Connections → Home Assistant): "Hear quiet commands from across the room",
  with a switch and a one-line hint. It sits above the listener list, near the presets.
- **B.** Inside the speech-to-text part of the card's settings/disclosure, so it is less prominent.
- **C.** In each STT listener's Details. This misleads, because the setting is global, so it would need "applies to all
  listeners" wording.
- Optional "boost off" tag in Recent rows (3.2). **Mac app:** none; HA is configured in the console.

### 3.5 Tests (Docker)

- `test_wyoming_api.py`: `farfield` in the overview with the default, saved true/false, env 0. A PUT flips the next
  utterance (fake worker) and emits the `wyoming` topic.
- Web vitest: the switch renders the effective value, PUTs, rolls back on error; the HA tests in
  `web/src/test/home-assistant*.test.tsx` are extended.
- Regression: `app/tests/data/farfield/` clips unchanged with the switch on; with it off, the old -44 dBFS gate.
- Run the `make ha-test` suite (HANDOFF: required for any far-field / listener change) before telling the owner.

### 3.6 Laptop / Mac, effort, risks

- Build, unit tests and design captures on the Mac.
- **LAPTOP REQUIRED:** the live check. The listeners serve Home Assistant from the laptop app. Turn it off, send a
  quiet far command, see "silent", turn it on, see it heard. Then the owner test in HA.
- **Effort:** S. About 0.5 day backend + web after the mockup.
- **Risks:** a switched-off boost brings back the "quiet commands thrown away" problem (about 30% in testing). The hint
  text must say so. If the env says 0, the switch shows off with `from: default`; the switch can still turn it on.

---

## Item 4 — Laptop Restart/Stop + network warning (A76)

### 4.1 What exists

| Where | What |
|---|---|
| `app/src/whisper_app/host.py:26` | `ACTIONS = ("detect","setup","start","stop","uninstall","start_gpu")`; `STEPS` around `:229-245` (`start_gpu: ("start_gpu",)`) |
| `host.py:787-817` `_worker()` | State is computed from the **builtin "This Mac" row**. On Linux `_enforce_platform()` (`:851-866`) disables that row, so `_worker()` returns **`not_set_up` on Linux every time, even while the CUDA worker runs**. This is the root cause of the "Set up" button. |
| `host.py:905-920` `_register_gpu()` | Registers / enables the local CUDA row (`GPU_URL`, `workers.LOCAL_CUDA_*`) |
| `web/src/lib/health.ts:98-113` `hostView` | Linux → `"linux"` unless `error` |
| `web/src/components/ThisMachine.tsx:123-131` | `hostOnlyState` Linux: "Ready" if the default openai_compatible row is ready (so the chip says Ready…) |
| `ThisMachine.tsx:456-465` | …but the button shows whenever `host.worker.state !== "ready"`, which is always, so "Set up this machine as a GPU worker" appears next to "Ready". |
| `ThisMachine.tsx:395-410` | Mac: Start in `stopped`/`error`, Remove in `ready`. **No Restart/Stop on the Mac either** (the `stop` action exists in the API but has no button). |
| `worker/host-helper.sh:83-86` `allowed()`, `:293-305` `steps_for`, `:335-365` `step_cmd` | `start_gpu` → `sh worker/setup.sh gpu-start`. No gpu stop or restart. |
| `worker/setup.sh:222+` `gpu_start()` | Exports `WORKER_TOKEN`/`WHISPER_BIND`/`WORKER_HOST_BIND` from `.env`, builds if missing, `docker compose -f worker/cuda/docker-compose.yaml up -d`. `:208` `worker_stop` is Mac/native only. |
| `worker/cuda/docker-compose.yaml:43` | `container_name: ${WORKER_NAME:-whisper-asr-api}` (parameterised) |
| `app/src/whisper_app/main.py:45-48` | Log-only warning about `APP_BIND` + `AUTH_TRUST_LOOPBACK`. No UI signal. |
| `docker-compose.yml:16,87` | `env_file: .env` (so `APP_BIND` from `.env` is visible in the container); the publish is `${APP_BIND:-127.0.0.1}` |
| `app/src/whisper_app/services.py:598` | `GET /api/settings` → `access_password_set` |
| `web/src/components/Workers.tsx:734` | Footer: "The app stays on localhost…". Wrong when `APP_BIND=0.0.0.0` (the Mac has this today, HANDOFF "Mac app on the LAN (owner, 10 Nov)", no password). |
| `docs/HANDOFF.md` "P7 closed (owner, 23 Oct)" | The two follow-ups recorded then (Restart/Stop; LAN warning) |

### 4.2 Design

**a) Linux state from the right row.** In `_worker()`, when `platform() == "linux"`, read the local CUDA row
(`kind='openai_compatible' AND url=GPU_URL`) and its probe instead of the builtin:
- row enabled and probe `ready`/`busy`/`model_missing` → `ready` (detail "ready · default" as on the Mac);
- container running but not answering → `error` ("the worker runs but doesn't answer");
- container stopped (exists) → `stopped`;
- no container and no row → `not_set_up`.

The container's existence and state come from the helper. In `heartbeat()`, at most every 5 s on Linux, it runs
`docker inspect -f '{{.State.Status}}' "${WORKER_NAME:-whisper-asr-api}"` and writes `run/helper/gpu.state` =
`running | exited | absent`. `host.py` reads that, as it reads `worker.state`. `worker_id` = the CUDA row's id.

**b) New helper actions** `stop_gpu` and `restart_gpu` (Linux only; the Mac's existing `stop`/`start` cover native):
- `setup.sh gpu-stop` runs `docker compose -f worker/cuda/docker-compose.yaml stop` (keeps the container, no `down`, no
  `-v`, never touches other projects).
- `setup.sh gpu-restart` runs `gpu-stop`, then `gpu_start` with `up -d --force-recreate`. That re-reads `.env`
  (token, binds) and bind-mounted code, and matches the redeploy rule for the CUDA worker.
- Mirror them in `host-helper.sh` `allowed()`, `steps_for()`, `label()`, `step_cmd()` and in `host.py`
  `ACTIONS`/`STEPS`. `apply_outcomes()` re-registers after `restart_gpu` like `start_gpu`. A stop leaves the row
  enabled. Routing then follows the existing "If the default is offline" rule.
- Refuse `stop_gpu` / `restart_gpu` with 409 `jobs_running` while a job runs on that worker, unless `force` (open
  question 9). It stops HA listeners' STT too.

**c) Mac parity:** the Mac card gets **Restart** (`stop` then `start`, or a new `restart` that runs
`worker-stop; worker-start`) and **Stop** in `ready`, through the existing actions. Same UI, both platforms.

**d) Network warning.** `GET /api/settings` gains `app_published: "local" | "network"`, from `APP_BIND` in the
container env, via the same `is_loopback()` used in `main.py`. Together with `access_password_set: false` it drives a
warning in the console (both platforms). The `Workers.tsx:734` footer stops claiming "stays on localhost" when the bind
is `network`. The TLS proxy (`app-tls`, published on `APP_TLS_PORT` on all interfaces when running) also counts as
`network`, but the app cannot see it reliably. See open question 11.

### 4.3 API changes (contract text draft, append to "This machine: host helper")

> **Restart / Stop the local worker (A76).** `POST /api/host/actions` accepts two more actions on Linux:
> `stop_gpu` (steps `["stop_gpu"]`: `docker compose stop` of `worker/cuda` only; the container and its models stay)
> and `restart_gpu` (steps `["stop_gpu","start_gpu"]`: stop, then start with a forced recreate that re-reads `.env`).
> On a Mac they are `422 "not available on this machine"`; on Linux `stop`/`start`/`setup`/`uninstall` are `422`
> likewise. Both: `503` helper offline, `409` another action running, `409 {code:"jobs_running"}` while a job runs on
> that worker. On the Mac, `restart` (steps `["stop_worker","start_worker"]`) joins `stop`/`start`.
> **Linux `worker.state`** in `GET /api/host` now describes the local CUDA worker (`worker/cuda`): `ready` (its row is
> enabled and answers), `error` (the container runs but does not answer), `stopped` (the container exists but is not
> running), `not_set_up` (no container), `setting_up` (`start_gpu`/`restart_gpu` running); `worker_id` is that row's
> id. The helper reports the container state in `run/helper/gpu.state` (`running|exited|absent`, every 5 s at most).
> **`GET /api/settings`** gains read-only `app_published: "local" | "network"` (`APP_BIND` loopback or not).

### 4.4 UI options for ui-ux-designer

- **Restart/Stop placement:** (A) two buttons in the This machine card's action row when `ready` (Restart secondary,
  Stop secondary-danger with an inline confirm naming the HA impact); (B) one "Worker ▾" menu (Restart, Stop, View
  log); (C) on the Workers row of the local worker ("Details / Test / Edit / Remove" + Restart/Stop). The `stopped`
  state shows "Start the GPU worker" (Linux) / "Start worker" (Mac), never "Set up…".
- **Network warning:** (A) an amber banner in System → Storage & access next to the access-password row, with a "Set a
  password" action; (B) the same plus a small warning pill in the header or status chip on every page; (C) the
  replacement footer line in Workers only (the HANDOFF wording, which is the weakest). Copy should say "Anyone on your
  network can open this app" and offer the password field. No mention of real addresses.
- **Mac app:** none required. Optional: the menu's status header could show "Open on the network without a password"
  when the app reports it (open question 12).

### 4.5 Tests (Docker)

- `app/tests/test_host*.py`: `_worker()` Linux matrix (row ready / container running+unanswering / exited / absent /
  action running), with `gpu.state` fixtures. `ACTIONS` validation per platform. `jobs_running` 409.
  `apply_outcomes` after `restart_gpu`.
- `worker/test_host_helper.sh` (sh, in Docker): `stop_gpu`/`restart_gpu` allowlisted, steps, labels;
  `SETUP_DRY=1`-style dry runs print `docker compose -f worker/cuda/docker-compose.yaml stop` and `up -d
  --force-recreate`, never `down`/`-v`/other compose files; `gpu.state` written from a fake `docker` on `PATH`.
- `worker/test_setup.py`: `gpu-stop` / `gpu-restart` dry-run output and env export.
- `GET /api/settings` `app_published` with `APP_BIND` unset / `127.0.0.1` / `0.0.0.0` / `::`.
- Web vitest: `ThisMachine` Linux ready → Restart/Stop, no "Set up"; stopped → Start; Mac ready → Restart/Stop;
  warning shown iff `network && !access_password_set`; `Workers.tsx` footer wording.

### 4.6 Laptop / Mac, effort, risks

- Mac: all code, unit tests, dry-run helper tests, the Mac Restart/Stop live check (native worker), the warning (the Mac
  has `APP_BIND=0.0.0.0` right now).
- **LAPTOP REQUIRED:** the live `stop_gpu` / `restart_gpu` against the real CUDA container, the `gpu.state` heartbeat
  with real Docker, HA listeners answering again after a restart, `make verify-live`, and the owner's click test.
  **Do not run `docker compose up` in `worker/cuda/` from the Mac.**
- **Effort:** M. Helper + setup.sh about 0.5 day, host.py state + actions about 0.5 day, web about 1 day after the
  mockup, laptop verification about 0.5 day.
- **Risks:** (1) A Stop takes Home Assistant STT down (the listeners use this worker). Confirm text plus the
  `jobs_running` guard. (2) The `docker inspect` cadence adds load. It is throttled to 5 s and cheap. (3) A restart
  with a changed `.env` token is fine because `gpu_start` exports it and `_register_gpu` reseeds the row. (4) The
  warning can miss exposure through the TLS proxy or a reverse proxy (open question 11). (5) Linux state semantics change: the
  existing web tests that assume `not_set_up` on Linux must be updated, not deleted.
- **Rejected:** `docker compose down` for Stop (it removes the container, and the next start pays the
  create/register path); `docker restart` (it keeps a stale env); deriving Linux state from the probe alone (it cannot
  tell "stopped" from "never set up").

---

## Owner questions (with recommendations)

1. **Thinking default:** `auto` (today's behaviour) for all six tasks, and you opt in. *Recommended:* yes. Alternative:
   `off` for clean-up/edit/assistant (faster, fewer wasted tokens).
2. **Thinking scope:** one level per task, the same for every source (not per task per source). *Recommended:* yes.
3. **Thinking budget:** should `high` also raise the local token budget (a fixed ×2 cap)? *Recommended:* yes for
   local; no change for cloud.
4. **Keys, OpenCode Zen/Go:** there is no free way to check these keys. OK to show "format looks right · checked when
   you press Test" with no automatic call? *Recommended:* yes.
5. **Keys, LM Studio token:** check it as you type too (local, free)? *Recommended:* yes.
6. **Keys, Mac app password field:** check it on Return (free `GET /api/health`)? *Recommended:* yes, on Return only,
   not while typing.
7. **Far-field switch:** global (one switch for all listeners, as built), not per listener? *Recommended:* global,
   plus a muted "boost off" tag in Recent while it is off.
8. **Restart/Stop on the Mac too** (the Mac card has none today)? *Recommended:* yes, same design.
9. **Stop/Restart while a job runs:** refuse, with a "Stop anyway" option? *Recommended:* yes.
10. **Network warning placement:** a Storage & access banner plus a small header pill on every page (the pill only while
    the app is open on the network with no password)? *Recommended:* yes, both.
11. **HTTPS proxy:** should a running HTTPS proxy also count as "open on the network"? *Recommended:* yes; the helper
    already sees the containers and can report it in `host.json`.
12. **Mac app menu line** for the network warning? *Recommended:* not for now.
13. **The Mac's `APP_BIND=0.0.0.0` today without a password:** set a password now, or revert to `127.0.0.1` after the
    #50 test? *Recommended:* revert after the test (the `.env.bak-appbind` backup exists).

## Suggested order

1. **Item 4 (Restart/Stop + warning).** It fixes a real wrong state, and its laptop check can share a trip with #50's
   laptop work. architect (this) → ui-ux-designer (mockup) → backend-dev (host.py, helper, setup.sh) → frontend-dev →
   qa-engineer (Docker + LAPTOP) → code-reviewer → commit/redeploy.
2. **Item 3 (far-field switch).** It is tiny, and its LAPTOP HA check batches with item 4's laptop session.
3. **Item 2 (keys as you type).** Mac only, no laptop.
4. **Item 1 (thinking per task).** The largest; it touches every text-model caller. The Ollama verification is
   LAPTOP-only and can be done last.

Mockups for items 2, 3 and 4 can be prepared in one design-review batch (one change at a time per capture). The
tracker rows A64, A65, A76 and "Small items" are updated after each stage.
