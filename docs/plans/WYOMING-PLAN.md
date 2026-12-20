# Wyoming protocol for Home Assistant: plan

> **Purpose:** Plan for the Wyoming protocol for Home Assistant. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Status: **plan only** (architect, 2026-10-29). Nothing is built, and nothing is decided until the owner answers
section 12. Proposed phase **P10 Home Assistant (Wyoming)**. Design change **#56**: #55 is already taken by the Mac
dictation probe (`design/whisper-ui/tools/p55-probe.cjs`).

All addresses in this document are placeholders: HA at `192.168.1.60`, the Linux laptop at `192.168.1.50` /
`gpu-laptop`. Never put real ones in the repo.

## 1. Summary

The owner wants Home Assistant (HA) Assist voice pipelines to use this app for speech-to-text. HA talks to STT
engines over the **Wyoming protocol**: plain TCP, JSON-line events, no authentication. The plan has four parts:

- **Embedded server.** A small asyncio Wyoming server runs inside the app process and runs **several listeners**.
  Each listener has its own port, language, engine, model, allowlist, History and vocabulary choice. The owner's
  confirmed default: **English on `:10300` with LFM3-Audio and Whisper Turbo as the fallback**, and **Arabic on
  `:10302` with Whisper Large-v3** (the full model). HA adds each listener as its own Wyoming
  integration, and the owner picks one per Assist pipeline.
- **Engines.**
  - **Whisper** goes through the existing workers on the **live fast path** (`WorkerGate.acquire_live`), so no job
    is queued.
  - **LFM3-Audio** (LiquidAI LFM3-Audio-2B, served by LM Studio) is an optional **English-only** engine.
- **Safety.** Everything is off by default. Ports are published as one fixed range on their own bind, and the web app
  stays on `127.0.0.1:9000`.
- **History.** Requests go into History only when a listener says so, with Source = "Home Assistant".

### 1.1 The owner's Home Assistant setup today (shapes the design)

- HA runs in Docker on a Raspberry Pi 5 (`192.168.1.60`), with a Voice PE satellite.
- There are two Assist pipelines:
  - **English:** Parakeet STT (`wyoming-onnx-asr`, `:10300`) → LM Studio Qwen (conversation) → Piper EN.
  - **Arabic:** `wyoming-whisper` (`:10302`) → Qwen → Piper AR. Piper runs on the Pi.
- **"Arabic appears in HA's language dropdown only when every pipeline component advertises it."** So each
  listener's `info` must advertise **exactly** its own language or languages.
- Latency budget from the owner's notes: STT about **300–500 ms on GPU**, and **1.2–2 s** in total for a device
  command.

This app's listeners are therefore drop-in replacements for those two services, one listener per pipeline.

## 2. The protocol (researched 2026-10-29)

Sources:

- the `OHF-Voice/wyoming` README and source (`event.py`, `info.py`, `asr.py`, `error.py`)
- PyPI `wyoming`: latest **1.10.2** (2026-08-27), **MIT**, `requires-python >=3.8`, **no runtime dependencies**, an
  optional `zeroconf==0.88.0`
- `OHF-Voice/wyoming-faster-whisper`: the reference STT server, default port **10300**
- HA core `homeassistant/components/wyoming/{stt.py,data.py}`

### 2.1 Framing

An event has three parts, back to back on one TCP stream:

1. **Header**: one UTF-8 JSON object followed by `\n`. Its keys:
   - `type` (required)
   - `data` (optional object)
   - `data_length` (optional int)
   - `payload_length` (optional int)
   - `version`: the library's writer always adds its package version, and readers ignore it
2. **Additional data** (optional): exactly `data_length` bytes of UTF-8 JSON, **merged over** the header's `data`.
   The `wyoming` Python writer **always** moves `data` here, so HA really sends
   `{"type":…,"version":"1.10.2","data_length":N}\n{…N bytes…}`.
3. **Payload** (optional): exactly `payload_length` raw bytes (the PCM audio).

Our reader accepts `data` in the header, in the `data_length` block, or in both (merged). Our writer does the same as
the library.

### 2.2 Events

| Direction | `type` | `data` | Notes |
|---|---|---|---|
| HA → us | `describe` | none | Sent on setup and on each reconnect. HA waits **5 s** per try, with **3 retries** and 2 s between tries (`data.py`: `_INFO_TIMEOUT=5`, `_INFO_RETRIES=3`, `_INFO_RETRY_WAIT=2`). |
| us → HA | `info` | `{"asr":[AsrProgram], "tts":[], "handle":[], "intent":[], "wake":[], "mic":[], "snd":[]}` | HA adds STT only `if any(asr.installed for asr in info.asr)`. Its STT languages are the **union of the installed models' `languages`**. |
| HA → us | `transcribe` | `language` (the pipeline language). Optional: `name`, `context`, `vad_sensitivity`, `transcript_names`, `transcript_terms` | HA core sets only `language`. |
| HA → us | `audio-start` | `rate`, `width`, `channels` (required); `timestamp` (optional, ms) | HA always sends **16000 / 2 / 1** (16 kHz s16le mono). |
| HA → us | `audio-chunk` | `rate`, `width`, `channels`, `timestamp`; plus the payload | Raw PCM. |
| HA → us | `audio-stop` | `timestamp` (optional) | End of the utterance. HA's VAD ends it. |
| us → HA | `transcript` | `text` (required); `language` and `context` (optional) | HA reads **only** this; it ignores `transcript-start/-chunk/-stop`. |
| us → HA | `error` | `text` (required); `code` (optional) | HA logs it and fails the STT step. |
| either | `ping` → `pong` | `text` (optional) | We answer `pong`. |
| HA → us | `select-program` or anything else | – | **Ignored**, as the spec requires. |

Optional streaming (`supports_transcript_streaming`) sends `transcript-start`, then `transcript-chunk` events (each
one *replaces* the last), then `transcript`, then `transcript-stop`. HA's STT does not read it, so it is **not
planned**.

### 2.3 `info` for one listener

Example: the English listener on Turbo.

```json
{"type":"info","version":"1.10.2","data_length":<n>}
{"asr":[{"name":"Whisper EN (Turbo)","attribution":{"name":"Whisper ASR console","url":"https://github.com/openai/whisper"},
  "installed":true,"description":"Local Whisper via the Whisper ASR console","version":"<app __version__>",
  "models":[{"name":"large-v3-turbo","attribution":{"name":"OpenAI","url":"https://github.com/openai/whisper"},
    "installed":true,"description":"Whisper Large-v3 Turbo","version":null,"languages":["en"]}],
  "supports_transcript_streaming":false,"requires_external_vad":true,
  "prefers_auto_gain_enabled":true,"prefers_noise_reduction_enabled":true}],
 "tts":[],"handle":[],"intent":[],"wake":[],"mic":[],"snd":[]}
```

- `languages` is **exactly the listener's language**:
  - `en` → `["en"]`
  - `ar` → `["ar"]`
  - `auto` → `["ar","en"]`
  - LFM3-Audio → always `["en"]`

  This is what makes Arabic appear in HA's dropdown only for the Arabic pipeline.
- The program `name` is the listener's name, which HA shows as the STT entity. The model block names the engine model
  actually used (`large-v3-turbo`, `large-v3`, or the LM Studio key).
- `installed: true` is sent whenever the listener is running, **even if its engine is offline**, so HA keeps the
  entity. A request made while the engine is offline gets an `error` event instead.
- `requires_external_vad: true`: HA decides where speech ends. We do no endpointing.

### 2.4 One request on the wire

```
{"type":"transcribe","version":"1.10.2","data_length":17}\n{"language":"en"}
{"type":"audio-start","version":"1.10.2","data_length":51}\n{"rate":16000,"width":2,"channels":1,"timestamp":0}
{"type":"audio-chunk","version":"1.10.2","data_length":52,"payload_length":2048}\n{"rate":16000,…}<2048 B PCM>
…
{"type":"audio-stop","version":"1.10.2","data_length":17}\n{"timestamp":3200}
← {"type":"transcript","version":"1.10.2","data_length":42}\n{"text":"turn on the kitchen light","language":"en"}
```

HA opens one connection per STT request. Our server still lets a connection carry several requests: the state is
reset after each `transcript` or `error`.

### 2.5 Security model

The README says Wyoming "has no authentication or encryption, by design" and that it is meant for a trusted network.
Anyone who reaches a listener port can send audio, use the GPU, and read back the text of what they sent. They cannot
read History, files, settings or keys.

## 3. Architecture

### 3.1 Embedded in the app process (recommended)

A `WyomingManager` lives on `Services` and owns one `asyncio.start_server` per enabled listener. `Services.start()`
starts them and `Services.stop()` stops them, the same way the runner, the live sweeper and the MCP session manager
are handled. Adding, editing, enabling or removing a listener starts, restarts or stops **only that listener**, with
no app restart. The reasons:

- It has direct access to `pool`, `WorkerGate`, the vocabulary, `runtime_settings()`, `store`, `broker`, and the
  LM Studio client. That is the same reason the MCP server is in-process (`mcp_tools.LocalBackend(services)`).
- It needs no internal HTTP hop and no second credential. A sidecar would call the app over the compose network,
  where **the access password's loopback exemption does not apply**. It would need a token and a new HTTP endpoint
  that the LAN could also reach.
- One image and one process: `docker compose up -d --build app` redeploys it unchanged.

Rejected alternatives:

- **Sidecar in the same image.** The same LAN exposure, plus an HTTP hop and a token.
- **Running upstream `wyoming-faster-whisper` / `wyoming-onnx-asr`.** That bypasses the app's workers, vocabulary,
  filters and History, and adds GPU tenants.
- **Proxying to the homelab services.** Out of scope.

### 3.2 Protocol code: our own small implementation, with `wyoming` as the test reference (recommended)

- **Runtime:** about 150 lines in `wyoming.py` with a **capped** reader:
  - header line ≤ 64 KiB
  - `data_length` ≤ 64 KiB
  - `payload_length` ≤ 256 KiB
  - one utterance ≤ 30 s (960 000 bytes)

  The library's `async_read_event` does `readexactly(payload_length)` with no cap. On an unauthenticated port that is
  a memory DoS.
- **Tests:** `wyoming==1.10.2` goes in `app/requirements-test.txt` (MIT, no dependencies, image only). Our listeners
  are then exercised by the **same client library HA uses** (`AsyncTcpClient`, `Info.from_event`, `Transcript`).
  That is the compatibility proof, without a runtime dependency.
- The alternative is the library at runtime (`AsyncServer` + `AsyncEventHandler`). It is less code, but it has no
  caps, and its accept loop makes the allowlist and the connection cap awkward. Decision 3.

### 3.3 Listeners

A listener is a stored row:

```
{id, name, enabled, port, language: "en"|"ar"|"auto", engine: "whisper"|"lfm3_audio", model, worker_id|null,
 fallback_model: "turbo"|"large-v3"|null, allow: [ip|cidr], allow_any: bool, keep_in_history: bool,
 vocabulary: bool, created_at}
```

- **`fallback_model`** applies to LFM3-Audio listeners only. When LM Studio is down, the model cannot be loaded
  (no VRAM), the route errors, or the call times out (a **5 s** budget for LFM3, inside the 20 s cap), the same
  utterance is sent to Whisper with this model. The `transcript` is still delivered. "Last requests" and History
  record which engine actually answered. Null means no fallback, and HA gets the `error` instead.

- **Storage:** a new table `wyoming_listeners`, managed by a `ListenerStore`. This follows the `WorkerStore` pattern
  (rows + validation + CRUD). A JSON blob in `settings` was rejected because it gets no per-row validation or ids.
- **`model`:**
  - Whisper: `turbo` or `large-v3`. The model-managing CUDA worker swaps its one resident model, as Live already does.
  - LFM3-Audio: the LM Studio model key, for example `lfm3-audio-2b`.
- **`worker_id`:** Whisper only. Null means the default worker.
- **Validation (422):**
  - `name` is 1–40 characters and unique.
  - `port` is unique among listeners and **inside the published range** (3.5), and it is never one of the reserved
    ports. Reserved ports:
    - `9000` (the app)
    - `9001` (the native worker)
    - `10200`/`10201` (Piper / HA's usual Wyoming TTS)
    - `10400` (openWakeWord)
    - `APP_HOST_PORT`
  - `language` is one of `en`, `ar`, `auto`. **`engine=lfm3_audio` requires `language="en"`.**
  - `allow` holds at most 32 entries, each a valid IP or CIDR.
  - At most **8 listeners**.
- **Per-listener "bind":** Docker publishes **one** bind for the whole range (3.5), so the bind cannot really differ
  per listener. The per-listener control that is real is the **allowlist**. The card shows the bind read-only from
  `WYOMING_BIND` (decision 6).
- **Seeding:** none. The card offers two one-click presets, which are the **owner's confirmed default
  configuration**:

  | Preset | Port | Language | Engine / model | Fallback | `info` languages |
  |---|---|---|---|---|---|
  | **English** ("Assist EN") | 10300 | `en` | **LFM3-Audio** (LM Studio, `context_length` 20480) | **Whisper Turbo** | `["en"]` |
  | **Arabic** ("Assist AR") | 10302 | `ar` | **Whisper Large-v3** (full model; not Turbo, not LFM3) | none | `["ar"]` |

  Until LFM3-Audio ships (S7, gated by S0b), the English preset is created as **Whisper Turbo**. S7 then offers a
  one-click "Switch English to LFM3-Audio (Turbo as fallback)".

### 3.4 One utterance

```
HA ─TCP─▶ host WYOMING_BIND:<port> ─(docker publish, range)─▶ container 0.0.0.0:<same port>
  WyomingManager listener(port) ._on_connect(reader, writer)
    peer IP → listener allowlist (deny → close, no reply; counted in "last requests")
    caps: connections per listener (4), idle 30 s, utterance 30 s
    describe → info (2.3) · transcribe → language hint · audio-start/chunk → buffer · audio-stop → engine
  engine = WhisperEngine | Lfm3AudioEngine    (common interface: async transcribe(pcm_f32, language, prompt) -> text)
    silence (span_silent) → "" with no engine call
    WhisperEngine (utterance.py): worker row → worker_id_for(row, model) → gate.acquire_live()
        LiveBusy (a batch chunk in flight) → the next ready worker if routing allows, else error{busy}
        prompt = build_prompt("", vocabulary terms, language, budget) when vocabulary is on (Arabic lead-in kept)
        client.transcribe(tmp.f32, language, prompt, dur, model) → clean_segments → apply_filters
    Lfm3AudioEngine (audio_llm.py): see section 4
  → transcript{text, language} | error{code}
  keep_in_history → JobStore.create_finished(source="homeassistant", …)
  recent ring (memory, last 20 per listener): {at, peer, allowed, audio_sec, language, engine/model, worker,
                                               latency_ms, outcome, text}
```

**Why not a queued job:** `ingest_upload` → runner means ffprobe, an ffmpeg decode, a queue tick, and **one batch slot
per worker**. A voice command would wait behind a 15-minute meeting chunk. The live path was built for this case: it
goes before the *next* batch call and never interrupts a batch call that is already running.

### 3.5 Docker publishing when ports are chosen at runtime

Docker cannot add a published port to a running container. The options:

| Option | Verdict |
|---|---|
| **Publish a fixed range once** (`10300-10309`), with container port = host port | **Recommended.** Listeners can then be added and removed at runtime inside the range, and the port in the UI is the port HA uses. |
| `network_mode: host` | Rejected. On the Mac it does not give LAN reachability the normal way (Docker Desktop VM). It would also make **every** host connection look like loopback to the app, which breaks the access password's loopback trust. It exposes `:9000` on all interfaces too, which breaks "on the Mac never set APP_BIND". |
| Recreate the container per change (the host helper edits `.env` and recreates) | Rejected. It drops live sessions and running jobs, and it is slow and fragile. |
| One fixed port per language | Too rigid for the owner's "own configurable port" requirement. |

The range is published by an **optional compose override**, so `docker-compose.yml` does not change and a busy port
can never stop `make up`. The new file `deploy/compose.wyoming.yml`:

```yaml
services:
  app:
    ports:
      - ${WYOMING_BIND:-127.0.0.1}:${WYOMING_PORTS:-10300-10309}:${WYOMING_PORTS:-10300-10309}
```

- The owner enables it with one `.env` line: `COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml`. Every
  `docker compose …` honours it, including `make up` and the redeploy rule `docker compose up -d --build app`.
- The app reads `WYOMING_BIND` and `WYOMING_PORTS` from its env only to **validate** listener ports and to **show**
  the bind.
- If the old HA services stay on the laptop during migration (`:10300`, `:10302`), the owner uses
  `WYOMING_PORTS=10310-10319` until they are retired (decision 5).

> **MW3 (built 2026-10-30):** the owner no longer edits these lines. `POST /api/wyoming/network` (local | lan) runs
> the host-helper action `wyoming_network` (`worker/wyoming-network.sh`), which writes `COMPOSE_FILE`,
> `WYOMING_BIND` and `WYOMING_PORTS` (backup + journal + rollback) and recreates the app with
> `up -d --no-deps --no-build app`. "Recreate per change" is still rejected for *listener* changes (they stay
> runtime-only inside the range); only the rare network switch recreates the app, refused while a job runs. Details:
> docs/API-CONTRACT.md → "Network access (MW3)".

### 3.6 Concurrency, limits, latency

- **Connections:** up to 4 per listener and 16 in total.
- **Worker calls:** Whisper runs one call per worker at a time through the live gate. Two satellites speaking at once
  queue for a few hundred ms. LFM3-Audio runs one request per LM Studio base URL at a time (`asyncio.Semaphore`).
- **Timeouts:**
  - idle 30 s
  - utterance cap 30 s (`MAX_WINDOW_SEC`)
  - engine call 20 s → `error{timeout}`
- **Audio format:** anything other than 16000/2/1 is converted with ffmpeg at `audio-stop`. A width other than 2 gets
  `error{bad_format}`.
- **Latency targets** (from `audio-stop` to `transcript`, for an utterance of 5 s or less, warm):

  | Machine and engine | p50 | p95 |
  |---|---|---|
  | **Linux laptop GPU (CUDA Turbo)** | **≤ 500 ms** (the owner's 300–500 ms budget) | ≤ 900 ms |
  | **Mac MLX Turbo** | ≤ 1.0 s | ≤ 2.0 s |
  | **LFM3-Audio on the laptop** | ≤ 800 ms (the owner measured 0.73 s on short clips) | – |

  A cold model (after the idle unload) is allowed **≤ 6 s**. S5 and S7 measure all of these.
- **Logging:** peer, port, duration, latency and outcome only. **Never the text**, at any level.

## 4. LFM3-Audio engine (LiquidAI LFM3-Audio-2B via LM Studio)

### 4.1 What the owner measured (laptop: RTX 4070 8 GB, LM Studio 0.4.26 llama.cpp, Q8_0 + F16 mmproj, 8192 ctx)

**Accuracy and speed**

- English WER ties Large-v3:
  - 10.14% vs 10.14% on a 64 s clip
  - 1.2% vs 1.2%, and 2.5% vs 1.2%, on 8 kHz Harvard lists
- It is **1.9–5.2× faster**: 0.73 s vs 3.71 s on short clips, and 23× realtime.
- It adds punctuation and capitalisation.

**Owner's VRAM observation (2026-10-29, not yet reproduced):** at **8192 ctx** the model held **4554 MiB**
(about 4.5 GB). With the context set to **20k** it **drops to about 3.3 GB**. This is counter-intuitive, because a
bigger context normally costs more KV cache. It most likely came with another LM Studio load setting changing at the
same time, such as:

- flash attention
- a KV-cache quantisation (Q8/Q4)
- the mmproj kept off the GPU
- fewer GPU-offloaded layers

**S0b measures the real VRAM held at 8192 vs 20480 on the laptop, with the full load config recorded** (from
`GET /api/v1/models` `loaded_instances[].config` plus `nvidia-smi`) before the plan relies on 3.3 GB.

**Limits**

- No word timestamps.
- It misses proper nouns (brand names).
- It costs **+1.4 GB VRAM** (4.5 GB held).
- **Arabic failed on every prompt.**

So it is an **English-only fast path**.

### 4.2 How LM Studio takes audio: not documented, so the spike verifies it (S0b)

- LM Studio's OpenAI-compat docs list Chat Completions as "text and images". Neither the chat-completions page nor the
  API changelog mentions `input_audio` or audio input. Liquid's LM Studio guide shows text and vision only.
- Under the hood, LM Studio's engine is llama.cpp, whose `libmtmd` supports audio models (experimental), and whose
  `llama-server` accepts OpenAI-style audio content parts on `/v1/chat/completions`. That last point is from memory
  of upstream llama.cpp and was **not re-verified** in the docs on 2026-10-29.
- The owner got LFM3-Audio running in LM Studio 0.4.26, so some path exists. **S0b tries, in this order, on the
  laptop:**
  1. `POST {base}/v1/chat/completions` with
     `{"model":"<key>","temperature":0,"messages":[{"role":"system","content":"Transcribe the audio verbatim. Output only the transcript."},{"role":"user","content":[{"type":"input_audio","input_audio":{"data":"<base64 wav>","format":"wav"}}]}]}`
  2. LM Studio's native `POST {root}/api/v1/chat` with the same content (if it exists for audio in 0.4.x)
  3. `POST {base}/v1/audio/transcriptions` (multipart), if LM Studio exposes it for audio models

  Whichever one works becomes the engine's only contract. That includes the exact prompt the owner used for the WER
  numbers: ask the owner for it. **If none works, LFM3-Audio is parked**, and the rest of P10 does not depend on it.
- The **CUDA worker cannot host it**: its vendored llama.cpp rejects `lfm3` (HANDOFF "seven identical dead LFM3
  rows": `unknown model architecture: 'lfm3'`). LM Studio is the only runtime.

### 4.3 Engine design (`audio_llm.py`)

- `Lfm3AudioEngine(base_url, model_key)`:
  1. s16le → a 16 kHz WAV in memory → base64.
  2. One request on the verified route: `temperature 0`, `max_tokens` about `40 + 6 × seconds`.
  3. Strip quotes, a "Transcript:" prefix and `<think>` blocks.
  4. Apply the same `apply_filters` hallucination rules to the single text.
- **Vocabulary:** the Dictionary terms go into the system prompt as "Spell these names exactly: …" (budgeted). This is
  the one lever against the proper-noun misses. It is measured in QA, not assumed.
- **Base URL:** a new runtime setting `stt_lmstudio_base_url`, defaulting to the Wording card's LM Studio Base URL
  (`text_model_base_url` when `text_model_source=lmstudio`). Same normalisation (`text_models._normalise_base_url`).
- **Residency:** reuses `lmstudio.LmStudioClient` (#54):
  - Load only if `loaded_instances` is empty, and then that instance is **ours**.
  - Never unload an instance the owner loaded.
  - **The load passes a configurable context:** `POST /api/v1/models/load {model, context_length}`. This is
    `LmStudioClient.load_model(model, context_length=…)`, which already exists for #54. The new runtime setting
    `stt_lmstudio_context` defaults to **20480**, per the owner. If S0b shows the 3.3 GB figure needs other load
    options (flash attention, KV-cache type), those are added to the same load call, but only if LM Studio's
    `/api/v1/models/load` accepts them. Otherwise the card says which setting to set in LM Studio itself.
  - If the model is already loaded by the owner with a different context, it is used as it is and never reloaded.
  - Unload ours after `stt_lmstudio_idle_min` (default 10 min) with no request.
  - `ttl` on the request is a safety net.
  - A load on the first request costs seconds, so the card offers "Keep loaded while this listener is on"
    (decision 13).
- **Server older than 0.4.0** (404 on `/api/v1`): no load or unload. The engine works only if the owner loaded the
  model by hand. The card says so, reusing the #54b wording.

### 4.4 VRAM interplay on the 8 GB laptop

Planning figures: LFM3-Audio **3.3 GB** at 20480 ctx (the owner's observation, verified in S0b); 4.5 GB at 8192 as
measured. Whisper **Large-v3 about 3.1 GB**. Turbo about 2.2 GB (P7). The card holds 8.6 GB.

| Resident together (owner's default config) | Planning (20480 ctx) | If 3.3 GB does not reproduce (8192 ctx) |
|---|---|---|
| LFM3-Audio (EN) + Large-v3 (AR) | about **6.4 GB, fits** | about 7.6 GB, tight |
| LFM3-Audio + Turbo (the EN fallback) | about 5.5 GB, fits | about 6.7 GB, fits |
| LFM3-Audio + Large-v3 + the Wording `lfm3-1.7b` | can exceed 8 GB | exceeds |

- The CUDA worker holds **one Whisper model at a time** (`WHISPER_MAX_LOADED=1`). An Arabic command (Large-v3)
  followed by an English fallback (Turbo) swaps them, which takes a few seconds once. The English fallback is
  therefore rare by design: it is used only when LFM3 fails.
- The engine checks before loading:
  - the worker's `/health` VRAM, and LM Studio's `size_bytes` from `/api/v1/models`
  - if they do not fit: `error{code:"no_vram"}` to HA, and an amber line on the card, "LFM3-Audio needs 4.5 GB; 3.1
    GB free on gpu-laptop"

  **It never unloads Whisper or the owner's models for it.**
- The #54 "Unload Whisper while cleaning up" behaviour can unload Turbo **during** a clean-up. An HA request then
  reloads it, which is about 4 s once. This is accepted and documented.

### 4.5 Beyond Wyoming (later, opt-in, decision 15)

- **`/v1/audio/transcriptions`:** possible as `model="lfm3-audio"` (an English fast path), but with these limits:
  - no timestamps, so `srt`/`vtt`/`verbose_json` degrade to one segment
  - long audio needs chunking within 8192 ctx, so S0b measures the context cost per second of audio
  - no Arabic

  Recommendation: only for short clips (≤ 30 s, else 422), and only after the Wyoming engine has proven itself.
- **Dictation (P8):** a natural English fast path. The Linux app sends `MODEL=`, and the app maps `lfm3-audio` to
  this engine when the language is `en`. It falls back to Turbo for `auto`/`ar`. Same follow-up stage.

## 5. Security and exposure

1. **Off by default.** No listener exists until the owner adds one, and each listener has its own on/off switch.
2. **Separate host bind.** `WYOMING_BIND` defaults to `127.0.0.1`, and the owner sets the LAN address (preferred) or
   `0.0.0.0`. It is independent of `APP_BIND`, so the HANDOFF rule "on the Mac never set APP_BIND" is untouched.
3. **Per-listener allowlist** (for example `192.168.1.60`, the HA Pi only), checked on the TCP peer address before any
   byte is read. Loopback is always allowed, for the in-app self-test. **With a non-loopback bind and an empty
   allowlist, a listener refuses to start** unless "Allow any address on my network" is ticked for it. That is the
   Wyoming version of "LAN exposure only with an access password", because Wyoming cannot carry one.
4. **Visible warnings on the card:**
   - where each port can be reached from
   - red for LAN with no allowlist
   - amber when the caller's address is invisible (5.1)
   - a startup log warning like the `APP_BIND` one in `main.py`
5. **Caps** (3.6) bound what an unauthenticated client can cost. The text is never logged.

### 5.1 Mac (Docker Desktop) vs Linux laptop: who is calling

- **Linux laptop:** published ports use iptables DNAT, so the LAN client's IP reaches the container and the allowlist
  works. S0 verifies this.
- **Mac, Docker Desktop:** connections arrive from the VM gateway (**`192.168.65.1`** in many reports). The caller's
  IP is **not preserved**, and there is no official fix. There are also reports that publishing on a specific host IP
  misbehaves. S0 measures both.
  - **Measured on the Mac (29 Oct, owner's HA over Tailscale):** a listener published on the Mac's Tailscale address
    (`-p <tailscale-ip>:10310:10310`) worked, and HA added it ("Whisper EN (spike)"). But every connection, HA's
    included, was logged as **`192.168.65.1`** (Docker Desktop's gateway): the caller's address is **not** visible on the
    Mac. The amber warning stays; on the Mac the allowlist can't protect a listener. Linux sees the real caller (L3).
  - The app detects a gateway-looking peer and shows amber: "This Mac can't see who is connecting (Docker Desktop
    hides the caller's address). The allowlist can't protect this port."
  - The ways out (decision 4):
    - (a) Serve HA from the **Linux laptop's app**. **Recommended.** Its allowlist works, its GPU meets the 300–500 ms
      budget, and it is where LM Studio with LFM3-Audio was measured.
    - (b) The Mac with "Allow any" on a trusted LAN.
    - (c) macOS `pf`: a host change, not recommended.
    - (d) Docker Desktop host networking: rejected.
- **Zeroconf:** mDNS from a Docker bridge is unreliable and does not reach the LAN on Docker Desktop. **No zeroconf.**
  The owner adds each listener by host and port.

### 5.2 Adding a listener in HA (copyable, per listener, on the card)

1. In HA, go to Settings → Devices & services → **Add integration** → **Wyoming Protocol**.
2. Enter Host `192.168.1.50` (this machine's LAN address) and Port `10300`, then Submit. The service appears as
   **Whisper EN (Turbo)**.
3. Go to Settings → Voice assistants → open the **English** pipeline → **Speech-to-text: Whisper EN (Turbo)**.

For the Arabic listener: port `10302` → the **Arabic** pipeline. Arabic appears in the pipeline's language list
because that listener advertises `ar`.

The host shown is:

- `WYOMING_BIND` when it is a specific address, else
- the page's own `location.hostname` when it is not loopback (like `dictate_api.app_url`), else
- the text `<this machine's LAN address>`

## 6. Config and data

### 6.1 Env (`config.Settings`, `.env.example`). Changing these needs `docker compose up -d app`.

| Key | Default | Meaning |
|---|---|---|
| `WYOMING_BIND` | `127.0.0.1` | Host interface of the publish (override file). The app reads it for display and for the refuse rule. |
| `WYOMING_PORTS` | `10300-10309` | The published range. Listener ports must be inside it. |
| `WYOMING_MAX_LISTENERS` | `8` | Cap on stored listeners. |
| `WYOMING_MAX_CONN` | `4` | Connections per listener (16 in total). |
| `WYOMING_IDLE_SEC` / `WYOMING_MAX_UTTERANCE_SEC` / `WYOMING_ENGINE_TIMEOUT_SEC` | `30` / `30` / `20` | Limits. |

### 6.2 DB

- **Table `wyoming_listeners`:** the fields in 3.3, with `allow` stored as JSON. It is created through the existing
  migration list in `db.py`.
- **Runtime settings:**
  - `stt_lmstudio_base_url` (default: the Wording LM Studio URL)
  - `stt_lmstudio_context` (**20480**)
  - `stt_lmstudio_idle_min` (10)
  - `stt_lmstudio_keep_loaded` (false)

### 6.3 History (only for listeners with `keep_in_history`)

- Each request becomes a finished job. A new `JobStore.create_finished(...)` inserts the row, the segments and `done`
  in one transaction. The job gets:
  - `source="homeassistant"`
  - `filename="Home Assistant · <listener name> · HH:MM:SS"`
  - `model_req` and `language_req` as used
  - the audio saved as `uploads/{job_id}.wav`, so retention and replay work
- `runner.publish` sends it to the SSE feed, and `on_complete` sends it to search.
- An LFM3 job stores one segment (0 to duration), because there are no timestamps.
- `JobStore.median_speed` gets `AND source != 'homeassistant'`, so 3 s jobs never skew Throughput.

### 6.4 API (new `wyoming_api.py`, behind the access password)

- `GET /api/wyoming` →
  ```
  {bind, ports: {from,to}, published_hint, peer_visible, warnings[],
   listeners: [{…row, state: "off|listening|refused|error", reason, recent[], ha_steps{host,port}}],
   engines: {whisper: {workers[]}, lfm3_audio: {available, base_url, model_keys[], loaded, reason}}}
  ```
- `POST /api/wyoming/listeners` creates a listener; `PUT /api/wyoming/listeners/{id}` updates it; `DELETE` removes
  it. Each one validates (422 with a field name) and starts, restarts or stops only that listener.
- `POST /api/wyoming/listeners/{id}/test` connects to `127.0.0.1:<port>` from inside the app and sends `describe`,
  then a 1 s silence and a short bundled English test phrase (a fixture WAV, not the owner's audio). It returns
  `{info_ok, languages, transcript_ok, latency_ms, error}`.

## 7. Files

| File | Change |
|---|---|
| `app/src/whisper_app/wyoming.py` | **New.** Capped framing reader and writer, event builders (`info`, `transcript`, `error`, `pong`). Pure. |
| `app/src/whisper_app/utterance.py` | **New.** `WhisperEngine`: live gate, `LiveBusy` fallback, error mapping like `live.py`, prompt, filters. `live.py` is not refactored. |
| `app/src/whisper_app/audio_llm.py` | **New** (S7). `Lfm3AudioEngine`: verified LM Studio route, residency through `lmstudio.py`, VRAM pre-check, English only. |
| `app/src/whisper_app/wyoming_server.py` | **New.** `ListenerStore` (table + validation) and `WyomingManager` (per-listener servers, state machine, allowlist, caps, recent rings, History hook). |
| `app/src/whisper_app/wyoming_api.py` | **New.** The routes in 6.4. |
| `app/src/whisper_app/db.py` | `wyoming_listeners` table migration. |
| `app/src/whisper_app/config.py` | `WYOMING_*` env. |
| `app/src/whisper_app/services.py` | Build and start/stop `WyomingManager`; `stt_lmstudio_*` seeds; `store_utterance_job`. |
| `app/src/whisper_app/jobs.py` | `create_finished`; `median_speed` exclusion. |
| `app/src/whisper_app/lmstudio.py` | Reused unchanged if possible. At most a helper for model `size_bytes` (S7). |
| `app/src/whisper_app/main.py` | Router; startup warning. |
| `app/Dockerfile` | `EXPOSE 9000 10300-10309` (documentation only). |
| `app/requirements-test.txt` | `wyoming==1.10.2`. |
| `deploy/compose.wyoming.yml` | **New.** The range publish (3.5). |
| `.env.example` | `WYOMING_*` and `COMPOSE_FILE` lines, with the security note. |
| `app/tests/test_wyoming_protocol.py`, `test_wyoming_server.py`, `test_wyoming_api.py`, `test_audio_llm.py` | **New** (section 10). |
| `app/tests/fixtures/wyoming-test-en.wav` | Short synthetic or public-domain English phrase for the self-test, never the owner's audio. |
| `qa/wyoming_e2e.py`, `qa/stt_compare.py` | **New.** Live QA clients, run in Docker. |
| `web/src/components/WyomingCard.tsx` (+ `WyomingListenerRow.tsx`) | **New.** The card with a listener list. |
| `web/src/pages/System.tsx` | New `connections` tab (`#/system?tab=connections`, the #52a home). |
| `web/src/api/{types,client}.ts` | Types and calls. |
| History source label | `homeassistant` → "Home Assistant" (#52b Source filter and column). |
| `web/src/pages/ApiDocs.tsx` | Short "Home Assistant (Wyoming)" section. |
| `web/src/test/wyoming.test.tsx`, `system-tabs.test.tsx` | Tests. |
| `design/whisper-ui/mockups/p56-wyoming.{md,html}`, `changes/56*`, `review-out/p56-wyoming/`, `decisions.md` #56 | Design review. |
| `docs/API-CONTRACT.md`, `docs/ARCHITECTURE.md`, `README.md`, `docs/HANDOFF.md`, `docs/whisper-asr-checklist.md` | Docs and the P10 row. |

## 8. UI: screens for the ui-ux-designer

Each screen is captured at 2560×1440 and 390×844, 2×, light and dark, CURRENT vs NEW. One change at a time, and the
owner's yes/no is recorded before building. The card is **"Home Assistant (Wyoming)"**, in a new **System →
Connections** tab.

1. **Tab strip with `Connections`.** CURRENT 6 tabs vs NEW 7. Check how the phone strip scrolls.
2. **Card, empty.** One sentence on what it does, two presets ("English · LFM3-Audio, Turbo fallback · 10300" (Turbo until S7), "Arabic · Large-v3 · 10302")
   and "Add listener".
3. **Listener list, two rows** (the owner's shape). Each row shows:
   - name · port · language · engine/model · state dot · on/off
   - expanded: allowlist chips, Keep in History, Dictionary terms, worker picker, Test, Remove
4. **Add/edit form.** Port inside `10300–10309`, with inline errors: taken, reserved, outside range. The language
   picker. The engine picker (Whisper / LFM3-Audio). With **LFM3-Audio picked, the language is locked to English**,
   with the note "LFM3-Audio is English only; Arabic failed every test". A **Fallback** picker (Whisper Turbo by
   default / Large-v3 / none) appears, and "Last requests" marks the rows the fallback answered.
5. **Exposure banner.** Loopback ("only this machine can reach these ports" plus the `.env` lines and command to
   open them) vs LAN (the bind, the range).
6. **Refused listener** (red). LAN with an empty allowlist: why it is not listening, and the two ways out.
7. **Mac: caller address hidden** (amber), with the recommendation.
8. **Engine states:**
   - worker offline or busy
   - LM Studio not running
   - LM Studio older than 0.4.0 (#54b wording)
   - not enough VRAM
   - model loading
9. **Last requests per listener.** Empty, then rows: time · from · length · language · engine · latency · outcome ·
   text (memory only, if decision 14 is yes).
10. **"Add in Home Assistant"** copy block per listener (5.2).
11. **Test result.** Passed (info languages, transcript, latency) and failed (the reason).
12. **History** row and Source filter showing **Home Assistant**.
13. **API page** reference section.

## 9. Stages

| Stage | What | Roles | Tests | Effort |
|---|---|---|---|---|
| **S0a spike: Wyoming** | Minimal reader/writer plus two listeners (EN `:10310`, AR `:10312` — owner decision 5: migration ports while the old HA services keep 10300/10302) in a **standalone spike container** (not `make dev`, which stops the live app on the laptop) with a temporary range publish on the LAN address. Check: (1) the `wyoming` 1.10.2 client gets `Info` with the right `languages` and a `Transcript`; (2) the **peer IP seen in the container** for a LAN client on the Mac and on the laptop; (3) a range publish on a specific LAN IP under Docker Desktop; (4) which ports in 10300–10320 are free on both hosts. Optional: the owner adds the EN listener in HA once. Spike code is not merged as is. | backend-dev, qa-engineer | Library client; one ~5 s clip | **S** |
| **S0b spike: LFM3-Audio route** (on the laptop, can run beside S0a) | Find which LM Studio 0.4.26 endpoint takes audio (4.2), get the owner's prompt, measure latency for 3/5/10 s English clips, the ctx cost per second, the `/api/v1` load/unload with `context_length`, and **the VRAM held at 8192 vs 20480 ctx with the full load config recorded**, alone and next to Large-v3 and next to Turbo. Output: go or park for S7. | backend-dev (owner runs LM Studio) | Scripted calls; no paid calls | **S** |
| **S1 core + Whisper engine** | Final `wyoming.py` (caps), `utterance.py`, per-connection state machine, allowlist, caps, format conversion, error events, recent ring, no text in logs. One listener from a fixture row. | backend-dev → qa-engineer → code-reviewer | `test_wyoming_protocol.py`, `test_wyoming_server.py` | **M** |
| **S2 listeners + API + publish + History** | `wyoming_listeners` table and `ListenerStore` validation; `WyomingManager` that starts/stops one listener at a time; `/api/wyoming*` CRUD and test; refuse rule; Mac peer warning; `create_finished` and KPI exclusion; `deploy/compose.wyoming.yml`; `.env.example`; API-CONTRACT section. | backend-dev → qa-engineer → code-reviewer | `test_wyoming_api.py`; multi-listener tests | **M–L** |
| **S3 design #56** (beside S1/S2) | The screens in section 8, `decisions.md` rows, and the owner's yes/no. | ui-ux-designer | Captures in Docker (`tools/run.sh`), stubbing `/api/wyoming*` | **M** |
| **S4 UI build** | `WyomingCard` + listener rows/form, Connections tab, History label, API page section. | frontend-dev → qa-engineer → code-reviewer | Vitest, tsc | **M** |
| **S5 end-to-end QA + HA cut-over** | `qa/wyoming_e2e.py` with real `~/Downloads` recordings on both listeners; latency against the targets; the deny, busy and refuse paths. Then the owner points the two HA pipelines at the laptop app's listeners and tests on the Voice PE satellite. Update README, HANDOFF, ARCHITECTURE and checklist; commit; redeploy. | qa-engineer, then the owner | Section 10 | **M** |
| **S6 design delta for LFM3** (only if S0b says go) | Engine picker states, English-only lock, VRAM/LM Studio states. | ui-ux-designer | Captures | **S** |
| **S7 LFM3-Audio engine** (only if S0b says go) | `audio_llm.py`, residency (#54 rules) with `context_length` (default 20480), VRAM pre-check, the Whisper fallback (`fallback_model`, default Turbo), English-only validation, `info` model block, card states; switch the English preset to LFM3 + Turbo fallback. QA against Turbo (10.4). | backend-dev + frontend-dev → qa-engineer → code-reviewer | `test_audio_llm.py` (fake LM Studio transport), `qa/stt_compare.py` | **M** |
| **S8 optional** | LFM3 as `/v1` `model="lfm3-audio"` and as the dictation English fast path; HA `transcript_names/terms` in the prompt; keep Turbo warm while a listener is on. Each only if the owner asks. | backend-dev | Unit + one live check each | **S–M** each |

The pipeline per stage follows CLAUDE.md: architect → ui-ux-designer (S3/S6 before S4/S7 UI) → implementer →
**qa-engineer** → **code-reviewer** → fixes → rebuild and owner test → commit → redeploy. **tech-lead** sequences
S0–S7.

**Overall effort: L for Wyoming with Whisper (S0a–S5), and M on top for LFM3-Audio (S0b, S6, S7).**

## 10. Testing strategy

### 10.1 Protocol unit tests

- data in the header; the `data_length` block merged over the header; payload
- several events in one read, and one event split across reads
- unknown type ignored
- malformed JSON → `error{bad_event}` and close
- each cap exceeded → close without allocating
- round trip against `wyoming.event.async_read_event` / `async_write_event`

### 10.2 Server (fake worker and fake LM Studio transport)

**`info` and listeners**

- `info` languages per listener (`en` → `["en"]`, `ar` → `["ar"]`, `auto` → both, LFM3 → `["en"]`); `Info.from_event`
  parses it; `installed` is true while the engine is offline
- two listeners on two ports at the same time, each with its own model and language
- add, edit or remove one listener while the other keeps serving a request

**Transcribing**

- a full request gives a transcript; two requests on one connection both work
- silence → `""` with no engine call; a hallucination-only result → `""`
- a 31 s stream is cut at 30 s; 8 kHz stereo is converted; width 4 → `bad_format`
- vocabulary on/off; the Arabic lead-in

**Failures**

- worker offline → `error`
- `LiveBusy` → the fallback worker, else `busy`
- timeout → `error{timeout}`

**Access and limits**

- allowlist deny (no bytes written); loopback always allowed
- refuse rule; the connection cap; the idle timeout
- **no transcript text in the logs**

**API and History**

- validation: duplicate port, reserved port, port outside the range, LFM3 with `ar`, bad CIDR, more than 8 listeners
- the access password gates `/api/wyoming*`
- History on/off, and the KPI exclusion
- `/test` works

### 10.3 Web (Vitest)

Every card state in section 8, the presets, the form errors, the LFM3 English lock, the copy text, the CRUD payloads,
the Connections tab deep link, and the History label.

### 10.4 Live QA (Docker only, real recordings, no paid calls)

**Wyoming end to end (`qa/wyoming_e2e.py`).** Run it inside a compose-network container against `app-dev`:

1. ffmpeg cuts 3–8 s windows from English and Arabic recordings in `~/Downloads` to 16 kHz s16le mono.
2. The `wyoming` library client streams them in 1024-sample chunks at real-time pace, to the EN listener and to the
   AR listener.
3. Measure latency from `audio-stop` to `transcript`: 10 warm runs and 1 cold run.
4. Compare the text with `/v1/audio/transcriptions` (same model) on the same clip.
5. Repeat while a batch job runs (busy path) and from a non-allowlisted container IP (deny path).
6. On the laptop, also test from another LAN machine to confirm the real peer IP is seen.

Pass when:

- the text matches `/v1`, allowing for the vocabulary prompt
- the latency targets in 3.6 are met
- deny, busy and refuse behave as specified
- `docker compose ps` shows `:9000` still on `127.0.0.1` on the Mac

**LFM3-Audio vs Turbo (`qa/stt_compare.py`, S7, English only).** On the laptop, against local LM Studio and the CUDA
worker:

1. Use the same English clips (3–8 s command-length, plus 30–60 s) from `~/Downloads`.
2. Use a reference transcript: Large-v3 output, corrected by hand by the owner for 5 clips. WER is computed against
   that.
3. Compare per engine:
   - WER
   - proper-noun hits (the Dictionary terms present in the reference)
   - latency p50/p95
   - VRAM before and after
   - VRAM held at 8192 vs 20480 ctx (the owner's 3.3 GB observation)
   - the fallback path: LM Studio stopped mid-run, so Turbo answers within the 5 s LFM3 budget plus the Turbo
     time
4. Run LFM3 with and without the Dictionary terms in its prompt.
5. Also run 2 Arabic clips to **confirm** the English-only guard is justified.

The result table goes into HANDOFF and decides the engine of the English listener.

## 11. Risks and trade-offs

- **The LM Studio audio route is undocumented.** LFM3-Audio may be unreachable over the API, or may change between
  LM Studio versions. S0b gates it, and P10 does not depend on it. Pin the tested LM Studio version in the docs.
- **LFM3 misses proper nouns.** Device and area names are exactly what HA commands contain. The Dictionary terms in
  its prompt may help (measured, not assumed). Turbo stays the default for English.
- **8 GB VRAM.** Large-v3 + LFM3-Audio + the Wording model can exceed it. The pre-check refuses with a clear reason
  and never evicts anything.
- **Docker Desktop hides the caller's IP.** The allowlist does not work on the Mac. Detect it, warn, and recommend the
  laptop.
- **Range publish.** Ports must sit in a fixed range. Changing the range needs a container recreate, which is rare.
  A range that collides with the old homelab services stops `docker compose up` for the app only when the override is
  on. Mitigation: `WYOMING_PORTS=10310-10319` during migration, and S0 checks which ports are free.
- **Batch work blocks commands** on a single-worker machine. Mitigation: the fallback worker, then a fast `busy`
  error.
- **Cold models.** About 4–6 s for the first command after an idle unload. Option to keep warm (decisions 12 and 13).
- **Unauthenticated surface.** Bounded by the caps; STT only; no text in logs; the "last requests" text is in memory
  only.
- **Protocol drift.** The tests pin `wyoming` 1.10.2 (the package HA uses). Bump it deliberately.
- **Per-listener bind is not real under Docker.** One bind for the range; the allowlist is per listener. Stated in the
  UI rather than faked.
- **`utterance.py` mirrors parts of `live._transcribe_window`.** Live is not refactored in this phase; it can be merged
  later.

## 12. Owner decisions (with recommendations)

> **Owner, 29 Oct — LFM3-Audio: note only.** The laptop's L1b showed LM Studio's API has no audio input path (all audio shapes refused; model typed as vlm). It probably works through llama.cpp's own server (`llama-server` + mmproj, how the owner first measured it) — **not planned now; kept as a note for later.** English engine = Parakeet (GPU) + Turbo fallback.

> **Owner, 29 Oct (#56 review): 56c–56n approved**, with edits: the may-unload list is a **dropdown of LM Studio's models**; a **"Loaded in LM Studio now"** line with **Unload** and **Force unload** (Force = manual override even while it answers, with a confirm; the automatic Smart path still never unloads mid-answer); Parakeet **Runs on: CPU / GPU** per listener. 56b (UI network switch) is being redrawn.

> **Owner, 29 Oct — all settings from the UI, no `.env` editing.** The network part (publishing the Wyoming range
> and the proxy port, and the bind address) is done from the card: a switch **"Let Home Assistant reach this machine"**
> with a picker of this machine's network addresses (detected by the host helper) and an optional port range. Applying
> it runs a new allowlisted host-helper action (e.g. `wyoming_network`) that writes the `.env` keys (`COMPOSE_FILE`,
> `WYOMING_BIND`, `WYOMING_PORTS`, the proxy port) and recreates the app container, with live progress like the #50
> setup card ("Restarting the app — about 10 s"), refusing while a job runs (or asking to wait). Turning it off reverts
> to 127.0.0.1. Listeners, engines, allowlists, GPU sharing and the proxy were already UI-only.

> **Owner, 29 Oct — added: optional LM Studio conversation proxy (later P10 stage, after Smart).** A *small* service: a
> separate listener inside the app container on its own port (**owner, 29 Oct: default 10320**, published on its own in
> `deploy/compose.wyoming.yml` next to the 10300–10309 range, same `WYOMING_BIND`; never the web app's
> port and **never LM Studio's own port** — LM Studio runs on the same laptop on :1234, so the form refuses 1234 and
> whatever port the configured LM Studio base URL uses, and S0a checks the port is free), serving only `GET /v1/models` and `POST /v1/chat/completions` (streaming passthrough), with its own API key and
> the same per-listener allowlist rules. It **reuses the app's existing LM Studio settings** (System → Wording base URL,
> #54 residency) — no second LM Studio config. **Model choice:** "Use the model Home Assistant asks for" (default,
> pure passthrough) or "Always use: <picker of LM Studio models>" (the proxy rewrites `model`). It sequences the GPU
> with the Wyoming listeners (load the LLM as soon as a transcript is ready, never unload mid-answer, know when the turn
> ends) and logs each turn in Last requests. HA side: point the Local LLMs plugin's LM Studio URL at the proxy + key.
> **Proxy API surface (owner, 29 Oct):** always passed through: `/v1/models`, `/v1/chat/completions` (streaming + tool
> calls), `/v1/completions`, `/v1/responses`, and LM Studio's **read-only** `/api/v0`·`/api/v1` routes (model list,
> model info such as context length, loaded state). **Load / unload**: behind a switch "Let Home Assistant load and
> unload models", off by default; when on, they pass through and the Smart sharing is told (state refreshed, never
> unload mid-answer). **Download / delete / settings: blocked** (404). LM Studio's own :1234 is untouched.
> **Measured (L3 follow-up, 29 Oct, HA Local LLMs v0.4.12, backend "OpenAI Compatible 'Conversations' API"):** the plugin calls only
> `GET /v1/models` and `POST /v1/chat/completions`. It offers whatever `/v1/models` returns, so the proxy must list
> LM Studio's real models there. It retries a chat call up to 3 times, so the proxy must answer fast and be safe
> to call twice. These two are the must-pass tests; the other routes above stay per the owner's decision.
> HA config: `http://<laptop>:10320/v1`, "Selected LLM APIs" = `Assist`. Supported backends (owner, 29 Oct: **both**, to be on the safe side): 'Conversations' (`/v1/chat/completions`, measured) and 'Responses' (`/v1/responses`: streaming, tool calls and `previous_response_id` follow-ups passed through unchanged; retry-safe; `MP` tests it with a fake LM Studio, the laptop verifies it in L7).
> **LM Studio API review (owner, 29 Oct, from lmstudio.ai/docs/developer/rest — all three "yes"):**
> (1) **Anthropic 'Messages' backend supported too**: `POST /v1/messages` (streaming, tool calls) passes through;
> the client's `x-api-key` is the proxy key and is replaced by the single System → Wording LM Studio token (56n4; the proxy has no token of its own). How Anthropic
> clients list models is undocumented: `MP` answers `GET /v1/models` for them and L7 records what the plugin calls.
> (2) **Outside MCP tools stripped by default**: on `/v1/responses`, any `tools[]` entry of `type: "mcp"` (it carries a
> client-chosen `server_url`, which LM Studio would connect to when Remote MCP is on) is removed before forwarding and
> counted in Last requests; switch "Let Home Assistant use MCP servers", off by default. Function tools pass through.
> (3) **`POST /api/v1/chat` blocked** (404): LM Studio's native stateful chat with MCP; HA never uses it. The native
> read-only routes (`GET /api/v1/models`, download status) still pass; `models/load`·`unload` stay behind the switch;
> `models/download` stays blocked.
> **LM Studio token**: LM Studio 0.4+ can "Require Authentication" (`Authorization: Bearer`, or `x-api-key` on
> `/v1/messages`). The proxy uses the **one** optional LM Studio token set in System → Wording (56n4, owner 29 Oct; shared
> with Wording, Clean up and model load/unload; stored like the other keys, never logged, never echoed) and sends it
> upstream; HA's key to the proxy is never forwarded to LM Studio. The proxy card shows `Token: from System → Wording`. Supported HA backends: OpenAI 'Conversations', OpenAI 'Responses' and Anthropic 'Messages' (built in `MP`, 30 Oct). Not supported: Llama.cpp, Llama.cpp Server, text-generation-webui, Ollama.
> **Proxy on both platforms (owner, 29 Oct: must work on Mac and Linux).** It lives in the shared app container, so
> it is the same code on both. Per-OS points, each with a test: (1) **reaching LM Studio** — the app already uses
> `host.docker.internal` (compose `extra_hosts: host-gateway`), which works on Docker Desktop (Mac) and on Linux; on
> Linux LM Studio must accept the Docker bridge (its "Serve on local network" / bind 0.0.0.0, as Clean up already
> needs today) — the card checks this and says so plainly; (2) **who is calling** — on the Mac, Docker Desktop shows
> every caller as its gateway, so the IP allowlist can't tell clients apart: the **API key is always required** and is
> the real gate on both OSes, the allowlist is an extra layer that works on Linux; (3) **publishing 10320** — the same
> UI "Network access" flow on both (Docker Desktop publishes to the Mac's address, Linux to the chosen interface).
> QA runs the proxy end-to-end on **both** machines (models, a streamed chat with a tool call, a blocked load, 1234
> refused as the port) before it's marked done.

> **Owner, 29 Oct — added: "Share the GPU with LM Studio" per listener, default Smart.** Home Assistant's Local LLMs plugin
> calls LM Studio directly after our transcript, so the app acts around its own transcription: **Off** (never touch
> models) · **Smart** (default: before transcribing, check free VRAM and unload LM Studio's loaded model(s) only if the
> speech model doesn't fit; after transcribing, unload our speech model only if LM Studio needs the room) · **Always swap**
> (unload LM Studio's models before, our speech model after). Guards: never unload a model LM Studio is currently
> generating with (Hermes agent and others share it); optional allowlist of LM Studio models we may unload; each swap
> logged in Last requests (model, GB freed, seconds). Reuses #54 residency (LM Studio /api/v1 load/unload, our worker
> unload). **Owner tested 29 Oct: Large-v3 + qwen3.8-4b do NOT fit together on the 8 GB card** — Smart swaps on each Arabic command; S0a measures the swap cost.
> Parakeet on the laptop CPU uses no VRAM, so English commands never swap. Applies optionally to /v1 and dictation too.

> **Owner, 29 Oct: all 17 approved as recommended.** P10 goes after the Mac app (#55), starting with the S0a/S0b spikes; embedded in the app; own capped protocol code (`wyoming` library in tests only); served from the **laptop's** web app; old HA STT services kept during the switch with ours on 10310/10312, then retired; one published range with one bind; LAN listener with an empty allowlist refuses to start unless "Allow any" is ticked; defaults English :10300 LFM3-Audio (Turbo fallback after 5 s) and Arabic :10302 **Large-v3**; fixed language per listener; dictionary on; keep in History off; busy worker → next ready worker else "busy"; keep-warm off; last requests in memory only; LFM3 subject to the S0b spike; no zeroconf; LFM3 context 20480.

1. **Go, and the slot:** P10 after the current #55 work, starting with S0a + S0b. Recommend yes.
2. **Embedded in the app process** (recommended) or a sidecar.
3. **Protocol code:** our own capped implementation, with `wyoming==1.10.2` as the **test-only** reference
   (recommended), or the library at runtime.
4. **Which machine serves HA:** the **Linux laptop app** (recommended: the allowlist works, it has the GPU budget,
   and LM Studio is there) or the Mac (the allowlist cannot see callers; "Allow any" on a trusted LAN only).
5. **The old HA services** (`wyoming-onnx-asr :10300`, `wyoming-whisper :10302`): retire them after S5 and take over
   10300/10302 (recommended), or keep them and use `WYOMING_PORTS=10310-10319`.
6. **Publishing:** one fixed published range `10300-10309`, with listener ports chosen inside it at runtime and one
   bind for the range (recommended). The alternatives were host networking or a recreate per change.
7. **Exposure rule:** a listener on a LAN bind with an empty allowlist **refuses to start** unless "Allow any address"
   is ticked. Recommend yes.
8. **Default listeners:** none are created automatically. The two one-click presets are the owner's **confirmed**
   config: **English :10300 = LFM3-Audio with Whisper Turbo as fallback** (Turbo alone until S7 ships), and **Arabic
   :10302 = Whisper Large-v3** (full). *Confirmed 2026-10-29.* Still open: the 5 s LFM3 budget before falling back.
9. **Language per listener is fixed** (`en`/`ar`/`auto`), and `info` advertises exactly that. HA's
   `transcribe.language` is used only for `auto`. Recommend yes, so the HA dropdown works as the owner described.
10. **Dictionary terms** on by default per listener (recommended). HA's entity names in the prompt later (S8)?
11. **Keep in History:** off by default per listener (recommended). Source "Home Assistant", the normal retention,
    excluded from Throughput.
12. **Worker busy with a batch chunk:** use the next ready worker, else answer `busy` at once (recommended), or wait N
    seconds?
13. **Keep models warm while a listener is on** (Turbo in the worker; LFM3-Audio in LM Studio): off by default, with a
    per-listener switch (recommended). The trade-off is about 4–6 s on the first command vs memory held.
14. **"Last requests" shows the recognised text** (20 per listener, memory only, never logged)? Recommend yes.
15. **LFM3-Audio** (the owner wants it as the English engine, so (a) and (b) are effectively confirmed; S0b can
    still park it if no LM Studio route takes audio):
    - (a) Spike the LM Studio audio route (S0b): recommend yes.
    - (b) If it works, offer it as an English-only Wyoming engine (S7): recommend yes, with Turbo staying the English
      default until the QA comparison (10.4) says otherwise.
    - (c) Later, `/v1` `model="lfm3-audio"` and the dictation English fast path (S8): recommend later, short clips
      only.
16. **No zeroconf.** Add listeners in HA by host and port. Recommend yes.
17. **LFM3 context on load:** `context_length` **20480** by default, per the owner, and configurable. The plan relies
    on 3.3 GB only after S0b reproduces it. If it needs extra LM Studio load options (flash attention / KV-cache
    type), may the app send them on load, or will the owner set them in LM Studio? Recommend: send them if the API
    accepts them.
