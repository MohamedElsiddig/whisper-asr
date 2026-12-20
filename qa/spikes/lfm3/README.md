# L1b — P10 S0b: LFM3-Audio spike

Stage: `docs/plans/LAPTOP-GUIDE.md` §L1b (WYOMING-PLAN S0b). Throwaway spike scripts; **nothing here is
deployed**, and nothing outside `qa/spikes/lfm3/` is touched. `qa/` is gitignored, so this
directory is force-added at commit time.

Goal: find **which LM Studio request shape actually transcribes audio** for `lfm3-audio-2b`
(Q8_0, 2,417,083,104 B, 128000 max context, `capabilities {vision, trained_for_tool_use}`,
**no audio flag exposed**), prove the model *hears* the audio rather than inventing text, and
measure what a load costs on the 8 GB card at 8192 vs 20480 context. The Mac's LFM3 engine module
(`MR`) is built against a fake LM Studio replaying exactly the winning shape, so the shape is
reported precisely (method, path, content-part type, audio encoding, response field).

## Files

| file | does |
|---|---|
| `guard.py` | the five preconditions, one JSON line, exit 0 / 4 |
| `route_probe.py` | the LM Studio transport (load/unload/call/extract/classify) + `discover` / `controls` / `identity` |
| `load_sweep.py` | learn the echoed load config, then 10 loads at 8192/20480 × 5 options |
| `measure.py` | the 3/5/10 s p50/p95 matrix (cold + warm) — **built here, run by the QA pass** |
| `clips.sh` | cuts 3/5/10 s English clips, 5 s digital silence and the Arabic clip |
| `replay/*.json` | the exact request bodies that worked, for the Mac's fake LM Studio |

## Running it (host-side, stdlib only)

There is no image to build: these scripts only speak HTTP to LM Studio and read `nvidia-smi`,
which exists on the host GPU and nowhere else. So `guard.py`, `route_probe.py`, `load_sweep.py`
and `measure.py` are run with `python3 -I` (stdlib, no installs, no host packages) and **nothing
is installed on the host**. `clips.sh` runs in the existing app image, which already has ffmpeg:

```sh
# The box's origin comes from the live app at run time: never hardcode it, never write it down.
export LFM3_ROOT=$(curl -s http://127.0.0.1:8010/api/textmodel |
    python3 -c "import sys,json;u=json.load(sys.stdin)['base_url'].rstrip('/');print(u[:-3] if u.endswith('/v1') else u)")
export WORKER_TOKEN=$(sed -n 's/^WORKER_TOKEN=//p' .env)        # never printed, never committed
export WORKER_STATS_URL=http://127.0.0.1:9000                   # the CUDA worker's host port
export APP_URL=http://127.0.0.1:8010

python3 -I guard.py                       # 0 = go, 4 = abort (do not run a phase)
python3 -I guard.py --self-check          # offline: the /api/stats queue shapes; touches nothing
docker run --rm --network none \
  -v ~/lfm3-spike:/spike -v ~/lfm3-spike/in:/src:ro -v "$PWD/qa/spikes/lfm3":/tools:ro \
  --entrypoint /bin/sh whisper-asr-app:latest /tools/clips.sh \
  --en /src/en-src.wav --ar /src/ar-src.wav --out /spike/clips
python3 -I route_probe.py --mode discover --clip ~/lfm3-spike/clips/clip-02.wav \
  --silence ~/lfm3-spike/clips/clip-silence.wav
```

Scratch is `~/lfm3-spike/` (`in/`, `clips/`, `bodies/`, `out/`) and never the repo. No `--gpus`,
no published port, no `--network host`, `--rm` only, no image built.

## Guarantees the scripts enforce

* **`guard.py` before every phase and between phases.** LM Studio `0` loaded instances and the
  model under test present; worker `/api/stats` `active` empty **and** `queue` zero (the worker
  reports `queue` as an int count, not a list — `queued_count()` accepts both); app
  `/api/jobs?status=running|queued` both empty; `nvidia-smi memory.used` ≤ 400 MiB. Anything else
  → exit **4** and the phase does not run. An unverifiable precondition (missing env, unreachable
  service) is a violation, never a silent pass.
* **Residency.** Load only when the box is empty, keep the returned `instance_id`, unload **by
  that id** in a `finally`. Never unload by model name, never unload an instance we did not load,
  never touch a model the owner loaded himself.
* **`ttl: 300` on every OpenAI-compatible inference request**, so a JIT-loaded model cannot outlive
  the run. The native `/api/v1/chat` route **rejects `ttl`** (`Unrecognized key(s) in object: 'ttl'`),
  so native calls rely on the explicit unload instead (`replay/rejections.json`, `g1`).
* **Foreign activity stops the run**: before every attempt and every sweep load, the only loaded
  instance must be ours and the worker must still be idle; otherwise unload ours and exit **5**.
* **Re-check the box after any ad-hoc probe.** LM Studio JIT-loads the model *before* it validates
  the request body, so a request that ends in `400` can still leave an instance loaded (measured
  2026-10-29). Every ad-hoc `curl` here must be followed by a `guard.py`; only instances the spike
  created are ever unloaded, always by the exact `instance_id` the box returned.
* **No payload in the output.** stdout is one JSON object of ids, counts, enums, booleans and
  12-hex text hashes. Never transcript text, never a recording's file name, never the base URL,
  never the token. Error bodies are redacted (`data:…` and any URL removed) before printing,
  because a rejected request can echo the payload back.

## The request shapes tried

All attempts use `temperature 0`, `max_tokens`/`max_output_tokens` 1024, the system prompt
`Transcribe the audio verbatim. Output only the transcript.`, and `ttl: 300`. Audio is a 16 kHz
mono WAV.

| id | path | audio part |
|---|---|---|
| a1 | `POST /v1/chat/completions` | `{"type":"input_audio","input_audio":{"data":"<raw b64>","format":"wav"}}` |
| a2 | `POST /v1/chat/completions` | same part, `data` = `data:audio/wav;base64,<b64>` |
| b1 | `POST /v1/chat/completions` | `{"type":"audio_url","audio_url":{"url":"data:audio/wav;base64,<b64>"}}` |
| c1 | `POST /api/v1/chat` | `input[].content[]` `{"type":"audio","data_url":"data:…"}` |
| c2 | `POST /api/v1/chat` | `input[].content[]` `{"type":"input_audio","input_audio":{…}}` |
| c3 | `POST /api/v1/chat` | `input[].content[]` `{"type":"file","file":{"data_url":"data:…"}}` |
| d1 | `POST /v1/responses` | `input[].content[]` `{"type":"input_audio","input_audio":{…}}` |
| e1 | `POST /v1/audio/transcriptions` | multipart `file` |
| f1 | `POST /v1/chat/completions` | a WAV behind `image_url` — probes the media pipeline itself |

Every attempt is also written, byte for byte, to `~/lfm3-spike/bodies/<id>-<clip>.json` (or
`.multipart`), so a result can be reproduced with `curl` without this script.

`extract()` reports which response field carried the text (`choices[0].message.content`,
`output[].content`, `output_text`, `text`, …) — that field name is part of the contract for the
Mac's engine module.

## When a route counts as **working** (the decision rule)

A 200 response is not enough. A route is accepted only if **all** of these hold:

1. It returns `looks: transcript` — ≥ 2 words, mostly letters, not a refusal, not an echo of the
   prompt (refusal / echo / empty / garbage are defined in `classify()`).
2. **Text-only control**: the same request with **no audio part** returns a different text hash
   (or nothing). Same hash = the audio was ignored and the answer came from the prompt.
3. **Silence control**: the same request on 5 s of digital silence does not return a transcript.
   A transcript for silence means the model is hallucinating, not transcribing.
4. **Identity control**: `identity` on 3 s (`clip-01`) vs 10 s (`clip-03`) of the *same* recording
   returns different content. Identical content across two different durations means the audio was
   never encoded — the classic "200 OK, audio dropped" failure.

Only when 1–4 hold are `measure.py`'s numbers meaningful. If **no** shape accepts audio, LFM3 is
parked as the plan says (stop and report; do not invent a wrapper for an endpoint that hears
nothing).

## The load sweep

`load_sweep.py` first loads with `echo_load_config: true` to learn which keys the box accepts
(`flash_attention`, `offload_kv_cache_to_gpu`, `eval_batch_size`, `context_length`), then loads
`context_length ∈ {8192, 20480}` × {bare, flash_attention, offload_kv_cache_to_gpu,
eval_batch_size 512, all three}, unloading between each. Per run it records the echoed
`load_config`, `load_time_seconds`, and the VRAM delta = peak `nvidia-smi memory.used` in the ~3 s
after the load minus the idle baseline.

**Stop-and-ask:** if 20480 is not heavier than 8192 by more than 64 MiB, the sweep exits **7**
with `needs_owner: true`. The owner's observed ~3.3 GB at 20k then came from an LM Studio UI
option that is not context length, and the next move is his call.

## Exit codes

`guard.py`: 0 ok · 4 abort · 64 usage.
`route_probe.py`: 0 ran · 2 clip missing · 3 LM Studio unusable · 4 box not empty · 5 foreign
activity · 6 no attempt produced text.
`load_sweep.py`: 0 swept · 4 box not empty · 5 foreign activity · 6 a load failed · 7 stop and ask.
`measure.py`: 0 measured · 2 clip missing · 3 LM Studio unusable · 4 box not empty · 5 foreign
activity · 6 the route produced no transcript.

## Not this stage

The full latency matrix (`measure.py`) is the independent QA pass, not the L1b discovery run; the
Mac's LFM3 engine (`MR`) and any app/web/worker code are out of scope here.

## Result (measured 2026-10-29)

**There is no audio input path in this LM Studio.** Every shape in the table above is refused
before inference (see `replay/rejections.json` for the exact requests, statuses and messages) and
the box has no `/v1/audio/transcriptions` route. `/api/v0/models` classifies `lfm3-audio-2b` as
`type: vlm, arch: lfm3` — vision. The model's own chat template *does* carry `<|audio|>` for
audio-typed parts, so the block is LM Studio's request schema, not the model.

**Images do not work on this box either, but that is a separate verdict.** A valid PNG behind
`image_url` passes the schema and is then refused by the **engine** (`image input is not supported —
hint: … you may need to provide the mmproj`), i.e. the model is loaded without its multimodal
projector — recorded as `engine_image_unsupported` (`f2`) in `replay/rejections.json`. It is **not**
the audio verdict and it does not open a retry path: audio is refused one layer **earlier**, by the
request schema (`content` parts must be `text` or `image_url`; the native union is `text|image`),
before any projector is consulted, so fitting an mmproj cannot make LM Studio accept audio.

The trap this spike was built for is real: a **text-only** request to the same endpoint answers
`200` with text on this model, so "200 + words" would have looked like a working transcription
route. Only the audio part is rejected.

Load cost on the 8 GB card (`nvidia-smi`, idle 266 MiB): 8192 context → 3327 MiB total
(+3061), 20480 → 3483 MiB (+3217); `flash_attention` and `offload_kv_cache_to_gpu` default to
`true` on this version, so the only knob that moved was `eval_batch_size` (2048 → 512, 0 MiB), and
the default 128000 context → ≈4,850 MiB (one observation each, not part of the sweep table: see
`load_sweep.default_context_load` in `replay/rejections.json` for the method and the two reads). The
owner's ~3.3 GB at 20k is the **total**, not an extra option. Numbers, not conclusions, live in
`replay/rejections.json`.

LFM3 is therefore parked as the plan says: stop and ask the owner.
