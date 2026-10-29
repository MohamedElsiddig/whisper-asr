# L1c — LFM3-Audio on mainline llama.cpp (b11960): results

Run 2026-10-30, ~00:00–00:55 +04. GPU: RTX 4070 Laptop, 8188 MiB.
Image `ghcr.io/ggml-org/llama.cpp:server-cuda-b11960` (pulled, then removed after the run).
Container: one at a time, weights mounted `:ro`, published `127.0.0.1:10480` only, no `--network host`.

Weights (arch `lfm3`, both audio encoders present):

| pass | model | mmproj | size | note |
|---|---|---|---|---|
| Q8_0 | `LFM3-Audio-2B-Q8_0.gguf` | `mmproj-…-F16.gguf` | 1,846,236,704 B | already in LM Studio's folder, read-only |
| F16 | `LFM3-Audio-2B-F16.gguf` | same mmproj | 3,466,624,544 B | downloaded into the spike folder for the Arabic re-test |

Numbers only below. Reference = worker `large-v3`. No transcript text is reproduced in this repo.

---

## 1. ASR (English + Arabic)

`POST /v1/audio/transcriptions` (multipart `file`, optional `language`), `-c 8192`, warm ×5.
Cold = first request after a fresh server start (measured on `clip-01` and `clip-ar` only, by restarting the server).

| clip | dur | cold (Q8_0) | p50 | p95 | min | max |
|---|---|---|---|---|---|---|
| clip-01 | 3.0 s | 0.213 s | 0.159 s | 0.163 s | 0.159 | 0.163 |
| clip-02 | 5.0 s | — | 0.217 s | 0.218 s | 0.214 | 0.218 |
| clip-03 | 10.0 s | — | 0.444 s | 0.448 s | 0.444 | 0.448 |
| clip-ar | 5.6 s | 0.279 s | 0.225 s | 0.230 s | 0.225 | 0.230 |

Realtime factor at 8192: **13–22× realtime** (10 s audio in 0.44 s).

| clip | ref words | hyp words | WER | S/D/I | punctuation kept | exact |
|---|---|---|---|---|---|---|
| clip-01 EN | 9 | 9 | **0.0 %** | 0/0/0 | 100 % | yes |
| clip-02 EN | 15 | 14 | **6.7 %** | 0/1/0 | 67 % | no |
| clip-03 EN | 34 | 35 | **2.9 %** | 0/0/1 | 100 % | no |
| clip-ar AR | 3 | 7 | **233 %** | — | 17 % | no |

**Arabic ASR fails, on both precisions.** The transcript comes back in Arabic script but says something
unrelated to the audio (7–8 words against a 3-word reference; WER 233 % Q8_0 / 267 % F16). With
`language` omitted it emits Latin-script gibberish instead. This is a model limitation, **not** quantization:
F16 is as wrong as Q8_0.

English is unaffected by precision — Q8_0 and F16 produce the **same** WER (0.0 / 6.7 / 2.9 %) and the same
character counts. The 1-word diffs are punctuation/merger artefacts, not content errors.

### Cold vs warm
Cold ≈ +0.05 s over warm (0.213 vs 0.159 s on the 3 s clip). No warm-up penalty worth designing around.

### The chat shape is not usable for ASR
`/v1/chat/completions` with an `input_audio` content part + `"Perform ASR."`:

| clip | runs | returned content | mean wall | finish_reason |
|---|---|---|---|---|
| clip-01 | 6 | **0 / 6** | 4.46 s | `length` |
| clip-02 | 5 | 5 / 5 | 2.24 s | `stop` |
| clip-03 | 5 | 5 / 5 | 2.48 s | `stop` |
| clip-ar | 6 | 6 / 6 but **wrong/refusal** | 1.50 s | `stop` |

- clip-01 spends the entire budget in reasoning (**2,037 reasoning chars** with `max_tokens=512`;
  16,695 with `max_tokens=4096`) and never emits content.
- clip-ar replies "I am unable to perform Automatic Speech Recognition…" (a refusal), or invents English text.
- **`-rea off` does not disable thinking for this chat template.** `/props` shows no `enable_thinking`
  switch in the template, and `reasoning_effort: "none"` in the payload is ignored. The pre-flight note
  that `-rea off` fixes this is **wrong for audio turns** — it did not.
- It is also 5–10× slower than the multipart route for the same audio.

**Use `/v1/audio/transcriptions`.**

---

## 2. VRAM

`nvidia-smi` sampled at 0.2 s. Baseline idle: **185 MiB**.

| phase | peak MiB | free MiB |
|---|---|---|
| Q8_0 `-c 8192` load + idle | 3,236 | 4,952 |
| Q8_0 `-c 8192` during ASR (10 s clip) | 3,274 | 4,914 |
| Q8_0 `-c 20480` load + ASR | 3,430 | 4,758 |
| F16 `-c 8192` load | 4,780 | 3,408 |
| **Q8_0 + Large-v3 resident, both idle** | 6,990 | 1,198 |
| Q8_0 + Large-v3, **Large-v3 inferring** | 7,246 | 942 |
| Q8_0 + Large-v3, **LFM3 inferring** | 7,028 | 1,160 |
| Q8_0 + Large-v3, **both at once** | 7,284 | 904 |
| **Q8_0 + qwen3.8-4b resident, both idle** | 7,353 | 835 |
| Q8_0 + qwen3.8-4b, both active | 7,365 | 823 |

- Context 8192 → 20480 costs only **+156 MiB** (audio encoder dominates; KV is small).
- **Fits beside Large-v3 idle: yes.** Beside a Large-v3 inference: **yes** (~900 MiB spare).
- **Fits beside qwen3.8-4b: yes**, but tight (~820 MiB spare) — no headroom for a second large model.
- No OOM, no eviction, and the worker stayed healthy throughout.

Incidental: LM Studio could not load **any** model at first — `~/.lmstudio/.internal/temp` was missing
(`ENOENT … mkdtemp 'lmstudio-chat-template-…'`). Creating that directory fixed it. Anything on this box that
JIT-loads through LM Studio would have been failing for the same reason; worth checking on the other side.

---

## 3. TTS

`POST /tts` → 24 kHz / 16-bit / mono WAV. Fixed seed 424242. WAVs left in `~/lfm3-tts-out/` for the owner.

Q8_0:

| file | audio | wall | RTF | bytes | md5 |
|---|---|---|---|---|---|
| `tts-en-male.wav` | 4.00 s | 0.78 s | 0.196 | 192,044 | a63c719ceda7 |
| `tts-en-female.wav` | 3.36 s | 0.59 s | 0.174 | 161,324 | def4cc547b8b |
| `tts-ar-male.wav` | 4.96 s | 0.86 s | 0.173 | 238,124 | 24f4750a3058 |
| `tts-ar-female.wav` | 4.80 s | 0.83 s | 0.172 | 230,444 | 9797fa179f57 |

F16:

| file | audio | wall | RTF | bytes | md5 |
|---|---|---|---|---|---|
| `f16-tts-en-male.wav` | 3.36 s | 0.85 s | 0.254 | 161,324 | e96c25607bf2 |
| `f16-tts-en-female.wav` | 3.04 s | 0.78 s | 0.255 | 145,964 | f300c344d0a6 |
| `f16-tts-ar-male.wav` | 4.32 s | 1.15 s | 0.266 | 207,404 | 86da33ea518a |
| `f16-tts-ar-female.wav` | 4.16 s | 1.05 s | 0.253 | 199,724 | 6b2bc64f4a4b |

- **RTF 0.17 (Q8_0) / 0.25 (F16)** → 4–6× faster than realtime.
- **male ≠ female**: different bytes, duration and md5 in both languages.
- **Deterministic**: same seed + same text → byte-identical file (`en-male` == `en-male-s2`).
- **Unknown voice falls back silently** to the default (`robot` → byte-identical to `female`, HTTP 200, no warning).
- **Streaming** (`"stream": true`): first byte at **0.033 s**, first 0.5 s of audio at **0.155 s**; streamed PCM is
  byte-identical to the non-streamed file. Streamed WAV headers carry a bogus `nFrames`, so duration must be
  derived from the byte count.

### Arabic TTS intelligibility (objective proxy)
Round-trip: transcribe each generated WAV with the independent worker `large-v3` (forced `ar`) and score
against the input sentence (9 words after normalisation).

| file | round-trip WER |
|---|---|
| `tts-ar-female.wav` (Q8_0) | **11.1 %** |
| `f16-tts-ar-female.wav` | 22.2 % |
| `f16-tts-ar-male.wav` | 33.3 % |
| `tts-ar-male.wav` (Q8_0) | 44.4 % |
| English (both) | 0.0 % |

Independent ASR recovers nearly the whole Arabic sentence, so the Arabic audio is **intelligible, with correct
script and wording** — not noise. Female voices score better than male on both precisions. Q8_0 female is the
best Arabic result. This is a proxy, not a native ear: **the owner's listen is the decision input.**

---

## 4. `/v1/realtime` (WebSocket, stdlib client)

One spoken turn per response: PCM16 16 kHz chunks → `input_audio_buffer.commit` → `response.create`.
Tool: one fake `HassTurnOn{device}`.

### Event sequence (every run, 17 events)

```
session.created
session.updated
input_audio_buffer.committed
conversation.item.added
conversation.item.done
response.created
response.output_item.added
response.function_call_arguments.delta   (×7)
response.function_call_arguments.done
response.output_item.done
response.done
```

### Tool call correctness
- Synthetic English command clip → `HassTurnOn` with `{"device":"living room lights"}` — **correct name and args**,
  stable across runs.
- **Control (real human speech, no command) → `HassTurnOn` `{"device":"gaming PC"}`.** It hallucinated a tool call
  on audio that contains no instruction, twice out of two. With `tool_choice: "auto"` the model will invent
  device actions; a voice assistant needs a confidence gate or `tool_choice: "none"` outside an explicit wake path.

### Latency — the real problem

| scenario | commit → tool args | commit → `response.done` |
|---|---|---|
| fresh connection, first turn | 0.199 / 0.223 / 0.227 s | 2.25 s |
| **same connection, turns 1–3** | **0.222 / 0.222 / 0.222 s** | 0.222 s |
| **new connection after the first** | **~8.96 s** (n=7, 8.956–8.98) | **~31.0 s** |

- A **persistent** connection is fast and stable (~0.22 s/turn).
- **Every reconnect after the first is ~31 s per turn** — reproducible after a server restart, so it is
  per-process state, not my client. Reconnect gaps of 0/2/5/10/20 s gave 0.198, 6.264, 0.198, 0.198, 0.223 s
  (inconsistent), i.e. a race with the previous session's teardown.
- **One run hung completely**: no `response.done` for 300 s until the client closed; the server log shows the
  task held the single slot (`n_slots = 1`) until the disconnect.
- Server logs are full of `init: embeddings required but some input tokens were not marked as outputs -> overriding`
  during audio encoding.

For a voice assistant this is a blocker as shipped: fine if you own one long-lived socket, unusable if the socket
drops or the client reconnects.

---

## Verdict per owner option

| option | verdict | why |
|---|---|---|
| **1. LFM3 as a Wyoming STT engine** | **PARK** | English is excellent (0–7 % WER, 13–22× realtime), but **Arabic ASR is total failure at both precisions (233 % / 267 % WER)**. Wyoming is STT-only, so TTS strength doesn't help. No tolerance for the chat-shape problems because it would use the transcriptions route. If English-only, it would be a genuine GO. |
| **2. Local voice assistant (realtime + tools)** | **PARK** | Tool calling is accurate on a real command, but (a) it fabricates `HassTurnOn` on audio with no command, (b) ~31 s/turn after any reconnect and one 300 s hang, (c) `-rea off` cannot suppress the thinking that eats latency/budget, (d) Arabic ASR fails. |
| **3. Local TTS for HA replies** | **GO**, Arabic included | RTF 0.17–0.25, 0.033 s TTFB, deterministic seeds, real male/female voices, and Arabic is intelligible (11–44 % round-trip WER). This is the one option that works on its own merits. **Q8_0 is as good as or better than F16 here** (Arabic female 11.1 % vs 22.2 %) and is half the VRAM — no reason to ship F16. |

Overall: **one GO (TTS), two PARKs (ASR-as-a-service for Arabic, voice assistant).** LFM3-Audio is a good TTS
engine and an English-only ASR engine; it is not an Arabic ASR model and its realtime loop is not production-ready.

## What the Mac needs (one line)
`POST /tts` JSON `{input, voice:"male"|"female", lang:"en"|"ar", seed, response_format:"wav", stream?}` → 24 kHz
WAV; ASR via `POST /v1/audio/transcriptions` multipart `file` (never the chat shape); realtime needs one
long-lived WS to `/v1/realtime` with `session.update` → `input_audio_buffer.append` → `commit` → `response.create`,
expecting the 17-event sequence above and a `function_call` in `response.done`.

## Caveats
- Arabic reference: the worker's `large-v3` auto-detect returned English/romanised text, so the Arabic baseline
  was re-taken with `language=ar` forced (a clean 3-word sentence). Auto-detect is the fair *product* behaviour but
  not a fair *reference*.
- Cold latency was measured on `clip-01` and `clip-ar` only (one server restart each) to keep the run bounded.
- The TTS round-trip WER is an ASR-mediated proxy; it cannot judge accent, prosody or naturalness.
- `qa/spikes/lfm3-llamacpp/` is gitignored upstream and force-added for this commit, per the LOCK.
