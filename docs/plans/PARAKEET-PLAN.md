# Parakeet v2 as a selectable transcription model: plan

> **Purpose:** Plan for Parakeet v2 as a selectable transcription model. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Status: **plan only** (architect, 2026-10-29). Nothing is built, installed or downloaded. Nothing is decided until the
owner answers section 10. Proposed design change **#57** (#56 is Wyoming) and phase **P11 Parakeet**. Its Wyoming
part plugs into P10 (`docs/plans/WYOMING-PLAN.md`).

Owner request (29 Oct): *"can we add Parakeet v2 STT as well for the model list?"* The owner's Home Assistant English
pipeline already uses Parakeet through `wyoming-onnx-asr`.

Addresses and paths are placeholders (`192.168.1.50` / `gpu-laptop`, `/Users/you`).

---

## 1. Summary

The plan adds **NVIDIA `parakeet-tdt-0.6b-v2`** as a third local transcription model next to Turbo and Large-v3.

- **It runs inside the two existing workers as a second engine.** Nothing new listens on the network.
  - Mac: `parakeet-mlx` in `worker/worker.py`.
  - Linux laptop: `onnx-asr` + ONNX Runtime in the `worker/cuda/` image.
- **Model ids:** app key `parakeet-v2`, worker id `parakeet-tdt-0.6b-v2`.
- **English only.** The model picker shows an *English only* badge. Arabic, and any job that auto-detects as
  non-English, is always routed to Whisper.
- **Dictionary terms are not sent.** Parakeet has no prompt, and the app says so instead of hiding it.
- **Strongest use case: the Home Assistant English listener on the 8 GB laptop.** Parakeet can run on the **CPU (int8,
  0 VRAM)**, so the Arabic listener's Large-v3 can stay resident on the GPU.

---

## 2. Findings (fetched 2026-10-29; sources in section 11)

### 2.1 The model

| Fact | Value | Source |
|---|---|---|
| Licence | **CC-BY-4.0**, "ready for commercial/non-commercial use". It needs **attribution**. | [S1] |
| Size | about 600 M parameters, FastConformer-TDT (XL) | [S1] |
| Languages | **English only** (v3 is the multilingual one: 25 European languages, **no Arabic**) | [S1] |
| Input | 16 kHz mono | [S1] |
| Punctuation and capitals | **yes**, in the output | [S1] |
| Timestamps | **word, segment and character** level (`timestamps=True` in NeMo) | [S1] |
| One pass | up to **24 min** with full attention, measured on large GPUs; the card asks for at least 2 GB RAM | [S1] |
| Released | 2025-05-01 | [S1] |
| Training data | about 120 k h English (Granary: about 10 k h human-labelled + about 110 k h pseudo-labelled) | [S1] |

**Accuracy: HF Open ASR Leaderboard, greedy decoding, no LM**

| Benchmark | Parakeet v2 | Whisper Large-v3 | Whisper Turbo |
|---|---|---|---|
| Short-form English, average WER | **6.05 %** | 7.44 % | not in the fetched tables; S5 measures it |
| Long-form English, average WER | 6.91 % | **6.43 %** | – |

- Parakeet v2 per set: AMI 11.16 · Earnings-22 11.15 · GigaSpeech 9.74 · LS-clean 1.69 · LS-other 3.19 · SPGI 2.17 ·
  TED-LIUM 3.38 · VoxPopuli 5.95.
- A later leaderboard snapshot (Oct 2026) lists Parakeet v2 at 6.02 and Large-v3 at 7.16. [S1][S9][S10]
- **On long-form audio Large-v3 is ahead** (6.43 vs 6.91). This matters for meetings (section 4.4).

**Speed**

- The card's figure is **RTFx about 3 380**. That is A100 batch-128 leaderboard throughput and does not compare to our
  one-file-at-a-time path. [S1]
- Long-form leaderboard: Parakeet 955.9 vs Large-v3 68.6 RTFx. [S10]
- `onnx-asr`'s own benchmark for Parakeet v2/v3 [S4]:
  - **36×** on a Ryzen 9800X3D **CPU**
  - **57×** on a T4 with CUDA
  - **320×** on an RTX 5070 Ti with TensorRT
- `sherpa-onnx` int8 on x86 with 2 threads: RTF 0.118 on a short clip (about 8.5×), and **0.028 (about 36×) on a long
  file with VAD**. [S7]
- **No MLX speed figure is published.** S0-M measures it.

### 2.2 Mac runtime: `parakeet-mlx` (senstella)

| Item | Finding | Source |
|---|---|---|
| Package | `parakeet-mlx` **0.5.3** (2026-10-01), **Apache-2.0**, `requires-python >=3.10` | [S2][S3] |
| Declared dependencies (minimum versions) | `mlx>=0.22.1`, `numpy>=2.2.5`, `huggingface-hub>=0.30.2`, `librosa>=0.11.0`, `dacite>=1.9.2`, `typer>=0.15.3` | [S3] |
| `~/whisper-env` today (read-only check) | Python 3.14.7, mlx **0.32.4**, numpy 2.5.4, huggingface_hub 2.2.0, numba 0.68, scipy 1.18.1 → mlx, numpy and huggingface_hub already meet the minimums. **Missing:** `librosa` (and its deps `soundfile`, `soxr`, `audioread`, `scikit-learn`, `joblib`, `pooch`, `lazy_loader`, `msgpack`, `decorator`), `dacite`, `typer`. | local |
| How `librosa` is used | only `librosa.filters.mel(...)`, to build the mel filterbank | [S2b] |
| How audio is loaded | **ffmpeg subprocess** in `load_audio`. The host has no ffmpeg (owner rule), so we **bypass it**: `get_logmel(mx.array, model.preprocessor_config)` → `model.generate(mel)` takes our PCM directly. | [S2b][S2c] |
| Model weights | `mlx-community/parakeet-tdt-0.6b-v2`: **F32 safetensors, about 2.47 GB**, CC-BY-4.0, about 721 k downloads/month | [S5] |
| Precision at run time | `transcribe(dtype=bfloat16)` by default, so about **1.2 GB** resident (estimate; S0-M measures it) | [S2c] |
| Long audio | `transcribe(chunk_duration, overlap_duration=15)`. The CLI default is a **120 s** chunk with a **15 s** overlap. Tokens are merged with `merge_longest_contiguous`, falling back to `merge_longest_common_subsequence`. Optional local attention: `encoder.set_attention_model("rel_pos_local_attn",(256,256))`. | [S2][S2c] |
| Output | `AlignedResult{text, sentences[{text,start,end,tokens[{text,start,end}]}]}` | [S2] |
| Streaming | `transcribe_stream(context_size=(256,256))` with `add_audio()` and `finalized_tokens`/`draft_tokens` (local attention) | [S2][S2c] |

### 2.3 Linux runtime options (RTX 4070 8 GB, Docker only)

| Option | Finding | Verdict |
|---|---|---|
| **`onnx-asr`** (istupakov) | **0.12.0** (2026-07-15), **MIT**, Python ≥ 3.11 (the worker venv is 3.11). Only depends on `numpy`, with extras `gpu` = `onnxruntime-gpu>=1.18.1` and `hub` = `huggingface-hub>=0.30.2`. Model id **`nemo-parakeet-tdt-0.6b-v2`**. Supports `.with_timestamps()` (token timestamps + logprobs), `.with_vad(load_vad("silero"))` for long audio (it warns that most models are limited to 20–30 s per pass), `quantization="int8"`, `providers=…`, and NumPy input `recognize(wave, sample_rate=…)`. No PyTorch and no ffmpeg. | **Recommended** [S4][S4b] |
| ONNX weights `istupakov/parakeet-tdt-0.6b-v2-onnx` | fp32: `encoder-model.onnx` 41.8 MB + `.onnx.data` **2.44 GB**, `decoder_joint` 35.8 MB. **int8:** encoder **652 MB** + decoder_joint 9 MB. Plus `nemo128.onnx`, `vocab.txt`. Licence CC-BY-4.0. | fp32 for the GPU, int8 for the CPU [S6] |
| `onnxruntime-gpu` | **1.31.1** (2026-10-26), cp311–cp314, the Linux x86_64 wheel is **255.6 MB**. **The docs disagree on CUDA:** the install page says the PyPI default has been CUDA 12.x since 1.19 [S8b], while the CUDA EP page says 1.27–1.30 default to **CUDA 13** with separate CUDA 12.8+ builds [S8a]. Both pages agree on cuDNN 9. Memory caps: `gpu_mem_limit`, `arena_extend_strategy=kSameAsRequested`. | **S0-L settles the CUDA major** by reading the `NEEDED` sonames |
| `sherpa-onnx` | Has int8 Parakeet v2 (encoder 622 MB) with token timestamps [S7]. Its GPU path means a separate GPU build, and its docs only show the CPU. | Rejected: a second runtime with no gain over `onnx-asr` |
| NeMo (PyTorch) | The reference implementation, with context biasing. It pulls PyTorch + NeMo, several GB more in the 6.12 GB image, plus a second CUDA stack. | **Rejected** (image size, host cleanliness, upkeep) |
| A separate `wyoming-onnx-asr` GPU container | What HA runs today, ghcr image, port 10300 [S11]. It is a **GPU tenant outside the worker's lock and VRAM pre-flight**, with no console jobs, History or app routing. | Rejected for the console; it stays HA's service until P10 S5 retires it |

**The int8 + CUDA EP trap:** int8 ONNX graphs use `MatMulInteger`/`DynamicQuantizeLinear`, and the CUDA EP only
partly supports them. Unsupported nodes fall back to the CPU with copies, so int8 on the GPU can be slower than fp32.
The rule is therefore **GPU = fp32, CPU = int8**. S0-L confirms it.

### 2.4 VRAM on the 8 GB laptop

Planning figures: weights plus the runtime context. Parakeet's figures are estimates until S0-L measures them with
`nvidia-smi`.

| Resident | VRAM |
|---|---|
| Whisper Turbo (P7, measured) | about 2.2 GB |
| Whisper Large-v3 (+0.9 GB `VRAM_OVERHEAD_MB`) | about 3.1–4.0 GB |
| LFM3-Audio (owner's observation, P10 S0b verifies) | 3.3 GB at 20 k ctx / 4.5 GB at 8 k |
| **Parakeet v2 fp32 on CUDA EP** (estimate: 2.48 GB weights + ORT context/arena + activations of a ≤ 30 s VAD window) | **about 3.0–3.5 GB** |
| **Parakeet v2 int8 on CPU EP** | **0 VRAM**, about 0.9–1.2 GB RAM |

- The owner's rule **"never two CUDA models"** (`WHISPER_MAX_LOADED=1`) applies to a GPU Parakeet, which would swap
  with Large-v3.
- A **CPU Parakeet does not touch the card.** English Parakeet and Arabic Large-v3 can then both serve Home Assistant
  without swapping, and the Wording model keeps its room.

### 2.5 Image size (CUDA worker, today 6.12 GB)

| Component | Size |
|---|---|
| `onnxruntime-gpu` wheel | about 256 MB (about 0.5–0.7 GB unpacked) |
| `onnx-asr` | small |
| `nvidia-cufft-cu12` / `nvidia-curand-cu12`, if ORT needs them and the base lacks them | about 0.2–0.3 GB |

- Estimate: **about 6.7–7.1 GB.** S0-L measures it.
- Weights are **not** baked into the image, as with every other model. They go in the `worker/cuda/models` cache
  through the download route.

---

## 3. Where it lives: architecture

### 3.1 One engine more in each worker (recommended)

```
app (models.py registry: key → engine, languages, worker ids)
  │   routing: language/auto/detect → Parakeet only for English; else fallback Whisper (4.2)
  ▼
native worker (Mac)                          CUDA worker (laptop)
  KNOWN_MODELS + engine "parakeet"             models.KNOWN + engine "parakeet", provider cuda|cpu
  ParakeetRunner (parakeet-mlx, lazy import)   parakeet.py ParakeetEngine (onnx-asr, lazy import)
  same LRU cache / idle unload / busy lock     same ModelCache: LRU, idle unload, VRAM pre-flight (cuda only),
                                               the one GPU lock, unload/remove routes, /health rows
  POST /transcribe X-Options model=…           POST /v1/audio/transcriptions model=parakeet-tdt-0.6b-v2
  → {segments:[{start,end,text}], language:"en"}   → the same verbose_json shape as Whisper
```

The design keeps every contract the app already speaks:

- The worker `/health` `models[]` gains one row, with additive keys `engine`, `languages`, `provider`, `licence`.
- `/transcribe` and `/v1` take the new id, and the response shape is unchanged.
- `/download`, `DELETE /models/{id}`, `POST /models/{id}/unload` and `/config` work per id, exactly as for Whisper.

**Rejected alternatives:**

1. **A separate Parakeet service or container.** It adds a GPU tenant that bypasses the lock and the pre-flight, a
   second auth surface and a second port.
2. **Running Parakeet in the app container on the CPU.** The app is meant to be GPU-free and small. On the Mac the CPU
   inside Docker is slower than MLX, and it would duplicate worker routing.
3. **NeMo.** See 2.3.

### 3.2 Mac: how the dependencies get there without touching `~/whisper-env`

Owner rule: never install on the host, and use only the existing env. P8 G3 approved one pattern for new dependencies:
**an app-owned folder under `.worker-env`**.

- **Proposal: an overlay, not a second venv.** `make setup-parakeet` (`worker/setup.sh parakeet`) runs
  `~/whisper-env/bin/python -m pip install --target .worker-env/parakeet --no-deps <pinned list>`. The pinned list is
  `parakeet-mlx==0.5.3 dacite typer librosa soundfile soxr audioread scikit-learn joblib pooch lazy_loader msgpack
  decorator`, with exact versions and hashes chosen in S0-M.
  - `~/whisper-env` is **not modified**. Nothing goes into its site-packages, and its numpy/scipy/mlx stay the only
    copies, because `--no-deps` excludes them from the list.
  - `make uninstall-parakeet` deletes the folder.
- `worker.py` adds the folder to the **end** of `sys.path`, and only when the Parakeet engine is first used, so the
  env's own packages always win. If the folder is missing, the Parakeet row says `needs_setup: true` and the reason
  `Parakeet add-on not installed — run make setup-parakeet`. Whisper is unaffected.
- **Fallback if `librosa`'s chain will not install on Python 3.14** (for example `soxr` or `scikit-learn` wheels):
  ship a 40-line `librosa` stub in the overlay that only provides `filters.mel` (Slaney mel, a port of librosa's ISC
  code). That leaves `parakeet-mlx + dacite + typer`. It is decision 2b.
- **Weights:** `mlx-community/parakeet-tdt-0.6b-v2` goes into `MODELS_ROOT/<repo>` (the LM Studio folder or the app
  folder) through the existing `POST /download` (`snapshot_download`), with `allow_patterns=[config.json,
  *.safetensors]`. It is loaded **from the local folder** (`from_config` + `load_weights`), never with a hub call at
  transcription time. S0-M verifies that local loading works.

### 3.3 Laptop: the CUDA worker image

**Image-size rules for Parakeet (owner, 29 Oct — keep the slim image slim; lessons from the #50 S4 shrink 10.48 → 6.12 GB):**
1. **CPU int8 (the expected decision 4) installs the plain `onnxruntime` CPU wheel (~15–20 MB), not `onnxruntime-gpu`
   (~256 MB + CUDA libs).** Only if S0-L picks GPU fp32 does `onnxruntime-gpu` come in.
2. **Never bundle a second CUDA runtime.** If GPU is chosen, the ORT build must link the base's existing cuBLAS 12.9 /
   cuDNN 9 (check `NEEDED` sonames); add only the small missing `nvidia-*-cu12` libs (like `cudart`/NCCL for llama.cpp),
   never a wheel that ships its own CUDA. A CUDA-13 ORT (≈ +1 GB duplicate libs) is a stop-and-ask.
3. **`pip install --no-cache-dir --no-deps` with explicit pins** for `onnx-asr` and its real runtime deps (numpy is
   already in the venv; no torch, no NeMo, no extras), into the existing venv — one layer, no leftover wheel files
   (install straight from the wheel, don't `COPY` it into the final stage first).
4. **Nothing baked:** Parakeet weights (int8 ≈ 650 MB) and the Silero VAD download at runtime into `/models`, like Whisper;
   `scripts/check_build_context.py` must still pass.
5. **Measure and report** with `docker image inspect -f '{{.Size}}'` and `docker history --no-trunc` (the Parakeet layer
   alone). **Targets: CPU path ≤ +150 MB over 6.12 GB; GPU path ≤ +400 MB.** Over that → stop and ask the owner.


- `Dockerfile.api` stage 2 adds `onnx-asr==0.12.0` and `onnxruntime-gpu==<pin from S0-L>`. If S0-L shows they are
  needed, it also adds `nvidia-cufft-cu12`/`nvidia-curand-cu12` and the matching `LD_LIBRARY_PATH` entries.
- **CUDA major:** a CUDA-12 ORT build that sits on the base's cuBLAS 12.9 / cuDNN 9.27 wheels. Rejected: a CUDA-13
  ORT beside ctranslate2's CUDA-12 libraries, which would add about 1 GB of duplicate CUDA libraries to one process.
- `PARAKEET_PROVIDER=cpu|cuda` comes from compose (`${PARAKEET_PROVIDER:-cpu}` until S0-L decides).
  - `cpu` downloads and loads the **int8** files.
  - `cuda` loads **fp32**, behind the same VRAM pre-flight as Whisper (`weights_bytes` = 2.48 GB + overhead), with
    `gpu_mem_limit` set and `kSameAsRequested`.
  - `/health` reports the provider on the row.
- Silero VAD (about 2 MB ONNX, used by `with_vad`) goes into the same cache through the same download, never fetched
  at transcription time. S0-L records its repo id and adds it to the allowlist.
- Do **not** `docker compose up` in `worker/cuda/` for the spike. CLAUDE.md applies: build only, and run the spike
  container under another name with no published port.

---

## 4. Behaviour

### 4.1 Model list and ids

| | Turbo | Large-v3 | **Parakeet v2 (new)** |
|---|---|---|---|
| App key | `turbo` | `large-v3` | **`parakeet-v2`** (also accepts `parakeet-tdt-0.6b-v2`, `parakeet`) |
| Native id | `mlx-community/whisper-large-v3-turbo` | `mlx-community/whisper-large-v3-mlx` | `mlx-community/parakeet-tdt-0.6b-v2` |
| CUDA id | `large-v3-turbo` | `large-v3` | `parakeet-tdt-0.6b-v2` |
| Languages | all | all | **`["en"]`** |
| Prompt / Dictionary | yes | yes | **no** |
| Translate task | yes | yes | **no** (always routed to Whisper) |
| Download | 1.6 GB | 3.1 GB | Mac 2.5 GB · laptop 2.5 GB (cuda) / **0.7 GB (cpu int8)** |

- `app/src/whisper_app/models.py` gains `ENGINE = {key: "whisper"|"parakeet"}`, `LANGUAGES = {"parakeet-v2": ("en",)}`,
  `PROMPTABLE` and `TRANSLATES`, plus the ids above.
- A worker that does not list the row is treated like a worker from before P3.7 with Large-v3: the model counts as
  **not installed**, so the app answers 409 instead of silently serving Turbo. This covers an older worker image, a
  plain OpenAI-compatible server, or a Mac without the add-on.

### 4.2 Arabic and other non-English audio always route to Whisper

One rule everywhere: **Parakeet transcribes only audio known to be English.** The app does the routing. The worker is
also strict as a backstop: it answers `400 language_unsupported` for any language other than `en`/empty and for
`task=translate`.

| Request (model = Parakeet) | What happens |
|---|---|
| `language=en` | Parakeet |
| `language=ar` (or any other code) | **Fallback:** the job runs on `parakeet_fallback_model` (default **Large-v3**). The job records `model=large-v3`, `model_requested=parakeet-v2` and `model_note="Parakeet is English only — transcribed with Large-v3"`. |
| `language=auto` | Detect once (decision 2a's machinery) **with a Whisper model**: Turbo if installed, else the fallback. If the result is `en` with p ≥ **0.8** (stricter than the 0.5 used elsewhere, because mixed Arabic/English meetings are common here), the job uses Parakeet. Otherwise it falls back with `model_note="Not English (Arabic detected) — transcribed with Large-v3"`. |
| `task=translate` (dictation's translate chord, `/v1/audio/translations`) | Owner, 29 Oct: Whisper **transcribes** first (Parakeet only under the English rules above), then the Wording text model (local only) translates, with Whisper **Large-v3**'s translate task as the backup (`audio_translate.py`, `served_by_note`). Parakeet never gets a translate task. Large-v3 needed but missing: `409 model_not_installed` "download Large-v3 in System → Workers & models" (never Turbo, which answers in the original language). |
| **Compare** (`POST /variants {model:"parakeet-v2"}`) on a non-English parent | **409** `Parakeet is English only; this transcript is Arabic.` A fallback would just duplicate a Whisper variant. |
| **Live** session | Parakeet only when the session's language is `en`. Otherwise `422 {reason:"english_only"}` and the UI never offers it (4.6). |
| `/v1` / `/openai/v1` | The same as the console rows, and the response adds `served_by_note` when a fallback happened. |

- **The cost of detection on the laptop:** with a GPU Parakeet, detection loads Turbo and then swaps back. With a CPU
  Parakeet there is no swap. This is one more reason for the CPU default (decision 4).
- **Mixed-language risk:** a mostly-English meeting with Arabic stretches passes the 0.8 bar, and Parakeet then
  mangles the Arabic parts. The model picker says *English-only recordings*. Owners of mixed meetings keep Large-v3.

### 4.3 Segments and timestamps vs our format

Our transcript format is a list of segments `{start, end, text}`. There are no words, and nothing downstream reads
`avg_logprob`/`no_speech_prob`. `openai_api.py` already fills them with 0.

- **Mac:** `AlignedResult.sentences` maps one sentence to one segment. `SentenceConfig` (`max_duration` about 15 s and
  a silence-gap split; S0-M checks the field names) keeps segments similar in length to Whisper's.
- **Laptop:** each `with_vad` speech segment with `.with_timestamps()` becomes one segment. A VAD segment longer than
  about 15 s is split on token-timestamp gaps or punctuation.
- **Word timestamps are not stored now** (decision 11). Both runtimes have them, so word-level highlighting or karaoke
  export can come later without changing the engine.
- Punctuation and capitals come from the model, so Clean up, documents and search work unchanged.

### 4.4 Long audio (meetings)

- The app still cuts a recording into **15-minute chunks** (`chunking.CHUNK_SEC = 900`). That is unchanged and gives
  resume and progress for free.
- Inside a chunk, each worker sub-chunks, because full attention over 15 min (about 11 k encoder frames) does not fit
  on an 8 GB card:
  - **Mac:** 120 s windows with a 15 s overlap and the library's token merge (re-implemented on arrays, because
    `transcribe()` only takes a path). S0-M compares this with local attention over the whole chunk.
  - **Laptop:** Silero VAD segments (≤ 30 s each) through `onnx-asr`. VAD also drops silence, so there is less
    hallucination risk and less work.
- **Quality caveat:** on long-form audio Large-v3 beats Parakeet on the leaderboard (6.43 vs 6.91 WER, 2.1). Parakeet's
  win is speed. S5 measures this on the owner's own English recordings before the UI makes any "more accurate" claim.

### 4.5 Dictionary (vocabulary) terms

Parakeet has no initial prompt. Neither runtime exposes NeMo's context biasing.

- Jobs on Parakeet send **no prompt**: `vocab_used=[]`, plus a new `vocab_skipped="parakeet_no_prompt"`.
- The job page shows **"Dictionary not used — Parakeet can't take a word list"**. The Dictionary card notes it once.
  Nothing is hidden.
- Line-edit learning (S6) is unchanged. Corrections made on Parakeet transcripts can still become candidates.
- **Not now:** fuzzy post-correction (replacing near-miss words with Dictionary terms). It risks wrong replacements and
  would be its own change (decision 9).

### 4.6 Live, dictation, Compare

- **Live:** the window approach (a 4–8 s window, step + 2 s overlap, server-side dedup) is model-agnostic, so Parakeet
  works there for English. Short windows are its best case (sub-second, measured in S5).
  - The Live model segment gains **Parakeet**, enabled only when the recording's language is set to English. With Auto,
    Live keeps the Whisper `live_model`.
  - `parakeet-mlx`'s true streaming API (`transcribe_stream`) is **not used**. Our window pipeline already exists.
- **Dictation (`/v1`):** `MODEL=parakeet-tdt-0.6b-v2` with `LANGUAGE=en` is a natural English fast path (Mac P8 and
  Linux). With `LANGUAGE=auto` it follows the 4.2 rule. Translate always uses Whisper. No change to the dictation apps
  beyond documenting the model name. `/v1/models` lists the id when the default worker has it installed.
- **Compare (#26):** today it is strictly A/B (`otherModel()` flips Turbo and Large-v3).
  - With three models the Compare page needs a **B picker** (any installed model except A, with Parakeet disabled for
    a non-English job, giving the reason).
  - `variants` are already keyed per model, so no schema change.
  - The word diff works unchanged. Expect Parakeet's punctuation to differ from Whisper's: `fillers.normalise` already
    strips punctuation.

### 4.7 Documents and labels

- `workers.machine_label()` hard-codes "Whisper …". It becomes engine-aware, for example "Parakeet TDT 0.6B v2 ·
  RTX 4070 (OpenAI-compatible)" and "Parakeet TDT 0.6B v2 · Apple M5 Max (MLX)".
- History's model filter and `modelLabelOf` gain "Parakeet v2".
- **CC-BY-4.0 attribution** ("Parakeet TDT 0.6B v2 by NVIDIA, CC-BY-4.0") goes in three places: the model row's
  licence line, the README "Models and licences" section, and the Wyoming `info` attribution block.

### 4.8 Wyoming English listener: Parakeet vs LFM3-Audio vs Turbo

| | **Parakeet v2** | LFM3-Audio-2B (LM Studio) | Whisper Turbo |
|---|---|---|---|
| English WER | **6.05 %** leaderboard short-form [S1] | ties Large-v3 on the owner's 3 clips (WYOMING-PLAN 4.1) | slightly worse than Large-v3 |
| Short-command latency | expected **≤ 0.3 s** CPU / ≤ 0.2 s GPU for 5 s (S0-L measures) | 0.73 s measured by the owner | ≤ 0.5 s target on CUDA |
| VRAM on the 8 GB card | **0 (CPU int8)** or about 3–3.5 GB (GPU) | 3.3–4.5 GB | about 2.2 GB, swaps with Large-v3 |
| Coexists with Arabic Large-v3 without swapping | **yes (CPU)** | yes, if 3.3 GB reproduces | **no** (`WHISPER_MAX_LOADED=1`) |
| Device and area names (prompt) | **no prompt** | prompt (an LLM) | vocabulary prompt |
| Dependency | in the worker, a documented runtime | **undocumented** LM Studio audio route (S0b gate) | in the worker |
| Track record | **the owner's HA already runs it** | new | the current HA Arabic stack is Whisper |

- **Recommendation (decision 12):** make the English listener **Parakeet (CPU int8 on the laptop) with Turbo as the
  fallback**. Keep LFM3-Audio as an optional engine behind S0b.
- This reopens P10 decisions 8 and 15, which named LFM3 as the default. The owner's word decides, after the S5 /
  P10 10.4 comparison on the same clips.
- Changes to the P10 listener row: `engine: "whisper"|"parakeet"|"lfm3_audio"`. `engine=parakeet` requires
  `language="en"`, like LFM3. `info` advertises `languages:["en"]` and the model name `parakeet-tdt-0.6b-v2` with
  NVIDIA attribution.
- The Wyoming engine reuses the worker's `/transcribe` or `/v1` with the Parakeet id on the live fast path
  (`WorkerGate.acquire_live`). No new engine module is needed, unlike LFM3's `audio_llm.py`.
- **One caveat for the CPU option:** `WorkerGate` and the CUDA worker's single `_model_lock` serialise a CPU Parakeet
  call behind a running GPU batch chunk. S1a gives CPU Parakeet calls **their own lock**, so an HA command never waits
  for a meeting chunk. This is the one place the "one lock" rule is relaxed, and only for the CPU provider.

---

## 5. Data model and contract changes (all additive)

- **Settings:**
  - `final_model` and `live_model` accept `parakeet-v2`.
  - New `parakeet_fallback_model: "large-v3"|"turbo"` (default `large-v3`).
  - New `parakeet_min_en_prob` (default 0.8, internal).
- **`jobs`:** new nullable `model_note TEXT` and `vocab_skipped TEXT`. `Job` adds `model_note` and `vocab_skipped`.
- **Worker `/health` `models[]`:**
  - Every row gains `engine`, `languages`, `licence`.
  - The Parakeet row also gains `provider` (cuda only), `needs_setup` and `setup_reason` (Mac only).
  - The app's `health.worker.models[]` forwards them. `WorkerModel` gains the same optional keys.
- **Errors:**
  - Worker: `400 language_unsupported` and `400 task_unsupported` for Parakeet.
  - App: `409` on Compare and `422 english_only` on Live, as in 4.2. Everything else falls back, never refuses.
- **MCP:** `transcribe(model=…)` accepts `parakeet-v2`, with its description updated.
- **`docs/API-CONTRACT.md`:** a new section "Parakeet (P11 / #57)" and the model table update. README "Models" row and
  the licence attribution.

---

## 6. Files

| File | Change |
|---|---|
| `worker/cuda/models.py` | `KNOWN` gains `engine`/`languages`/`licence`; Parakeet row (`istupakov/parakeet-tdt-0.6b-v2-onnx`, int8 vs fp32 allow patterns, sizes); per-engine `present()` file set |
| `worker/cuda/parakeet.py` (new) | `ParakeetEngine`: lazy `onnx_asr` import, provider/precision, `with_vad` + `with_timestamps`, segments shaped like faster-whisper's (`.start/.end/.text`, an `info` with `duration`, `language="en"`) |
| `worker/cuda/modelcache.py` | loader by engine; CPU provider skips the VRAM pre-flight; unload drops the ORT session |
| `worker/cuda/server.py` | `_infer` dispatch by engine; strict language/task checks; a CPU-Parakeet lock; `/health` row keys; `/v1/models` |
| `worker/cuda/downloader.py` | per-model `allow_patterns`; Silero VAD with the model |
| `worker/cuda/Dockerfile.api`, `docker-compose.yaml` | `onnx-asr`, pinned `onnxruntime-gpu` (+ cufft/curand if needed), `LD_LIBRARY_PATH`, `PARAKEET_PROVIDER` |
| `worker/cuda/tests/test_parakeet.py` (new) | fake `onnx_asr` module: routing, the language/task 400s, segment shape, provider, unload, remove, `/health` row |
| `worker/worker.py` | `KNOWN_MODELS` row + engine; `ParakeetRunner` (overlay `sys.path` append, local-folder load, `get_logmel`→`generate`, 120/15 s windows + merge, sentences→segments); `/detect` refuses Parakeet (400); `needs_setup` |
| `worker/test_worker.py` | fake `parakeet_mlx`: dispatch, overlay missing, language 400, windows/merge offsets |
| `worker/setup.sh`, `Makefile` | `make setup-parakeet` / `uninstall-parakeet` (`pip --target --no-deps`, pinned + hashes, `DRY_RUN=1`) |
| `worker/test_setup.py` | the setup and uninstall paths, never touching `~/whisper-env` |
| `app/src/whisper_app/models.py` | engine/languages registry, the new key and ids, `check_model`/`lenient` |
| `app/src/whisper_app/runner.py` | detect with a Whisper model for Parakeet; the fallback switch + `model_note`; no prompt + `vocab_skipped` |
| `app/src/whisper_app/services.py` | `check_installed` for the fallback; the setting; translate routing |
| `app/src/whisper_app/variants.py` | the 409 English-only guard |
| `app/src/whisper_app/live.py` | the `english_only` guard |
| `app/src/whisper_app/openai_api.py`, `mcp_tools.py` | names, `/v1/models`, `served_by_note` |
| `app/src/whisper_app/workers.py` | engine-aware `machine_label` |
| `app/src/whisper_app/db.py`, `jobs.py` | `model_note`, `vocab_skipped` columns |
| `app/tests/test_parakeet_routing.py` (new) | the 4.2 table end to end with a fake worker |
| `web/src/api/types.ts`, `web/src/lib/models.ts` | `ModelKey` union, `MODELS` meta, `languages`; `otherModel` replaced by a list |
| `web/src/components/Models.tsx` | the third row, the badge, the setup and unsupported states, radios, `ModelSelect`, Live segment, the fallback picker |
| `web/src/components/NewTranscription.tsx` | the language guard note |
| `web/src/pages/Compare.tsx` | the B picker |
| `web/src/lib/history.ts`, `JobCard.tsx`, `pages/Job.tsx` | labels, filter, the fallback note, the Dictionary note |
| `web/src/pages/ApiDocs.tsx` | model ids |
| `web/src/test/parakeet.test.tsx` (new) | every UI state in section 7 |
| `qa/stt_compare.py` | shared with P10 10.4: + Parakeet, WER/latency/VRAM |
| `design/whisper-ui/changes/57-*`, `decisions.md` | design #57 |
| `docs/API-CONTRACT.md`, `README.md`, `docs/HANDOFF.md`, `docs/whisper-asr-checklist.md`, `docs/plans/WYOMING-PLAN.md` | contract, licences, state, a P11 row, the engine option |

---

## 7. UI screens for the ui-ux-designer (design #57)

Follow the `design-review` skill and the `design/whisper-ui/` pattern: a short spec, `decisions.md` rows,
self-contained mockups, CURRENT vs NEW captures at 2560×1440 and 390×844 (2×, light and dark), one change at a time,
and the owner's yes/no before any build. Captures stub `/api/providers/*` as usual.

**57a · System → Models, the Parakeet row**

- A third row, **Parakeet v2**, with an **`English only`** chip in the existing chip style (not a warning colour).
- The facts line: `NVIDIA Parakeet TDT 0.6B v2 · 2.5 GB` (laptop CPU mode: `0.7 GB · runs on the CPU`), then
  `fastest · English recordings`.
- A licence line: `CC-BY-4.0 · NVIDIA`.
- Download, Remove and Unload behave as on the other rows.
- Its states:
  - **(i)** Mac without the add-on: `Needs the Parakeet add-on — run make setup-parakeet`, with a copy button and no
    Download.
  - **(ii)** a worker that does not offer it: `Not available on <worker> — update the worker`.
  - **(iii)** downloading, installed, loaded.
  - **(iv)** laptop GPU vs CPU provider wording.

**57b · Default radios** ("Final transcripts:" / "Live:")

- Three choices: Turbo, Large-v3, **Parakeet (English)**.
- When Parakeet is picked, a sub-line appears: `Other languages use [Large-v3 ▾]`. That is the
  `parakeet_fallback_model` picker.

**57c · The New transcription model select**

- An option `Parakeet v2 (English only, fastest)`.
- Language-aware notes:
  - Arabic picked: `Arabic uses Large-v3 — Parakeet is English only.`
  - Auto: `English → Parakeet; anything else → Large-v3.`
  - English: no note.

**57d · Job page, History and the job card**

- The model pill reads `Parakeet v2`.
- The fallback note: `Requested Parakeet · Arabic detected · transcribed with Large-v3`.
- The Dictionary line: `Dictionary not used — Parakeet can't take a word list.`
- The History filter gains "Parakeet v2".

**57e · Compare: the B model picker**

- It lists the installed models except A.
- For a non-English job Parakeet is disabled, with the reason `English only`.

**57f · The Live model segment**

- Three buttons. Parakeet is disabled with the tooltip `Set the language to English to use Parakeet live` unless the
  language is English.

**57g · Dictionary card**

- One quiet note: `Parakeet doesn't use the Dictionary; Whisper models do.`

**57h · P10 #56 delta: the Wyoming listener form**

- The engine picker: Whisper / **Parakeet** / LFM3-Audio. Parakeet locks the language to English
  (`Parakeet is English only`).
- On the laptop, the provider line: `Runs on the CPU — leaves the GPU to Arabic Large-v3`.
- The English preset reads `English · Parakeet, Turbo fallback · 10300` if decision 12 is yes.

**57i · API page:** the model ids table gains `parakeet-tdt-0.6b-v2` (English only).

---

## 8. Stages

Pipeline per CLAUDE.md: architect → ui-ux-designer → backend-dev/frontend-dev → **qa-engineer** → **code-reviewer** →
fixes → rebuild and owner test → commit → redeploy. **tech-lead** sequences S0–S6.

| Stage | What | Roles | Tests / output | Effort |
|---|---|---|---|---|
| **S0-M spike, Mac** (needs decision 2 first: it installs the overlay) | `make setup-parakeet`-equivalent into `.worker-env/parakeet` (pinned, `--no-deps`) and a throwaway `qa/parakeet_spike_mac.py` run with `~/whisper-env/bin/python` as a **separate process** (it never touches the live worker on 9001). Check: the overlay imports under Python 3.14 (or the librosa stub); local-folder load; `get_logmel`→`generate` on our PCM; bf16 vs f32; 120/15 s windows vs local attention on a 15-min chunk; `SentenceConfig` segment lengths; RTF, load time, `mx.get_active_memory` peak; text vs Turbo/Large-v3 on 3 English recordings. | backend-dev, qa-engineer | numbers in HANDOFF; go / adjust | **S** |
| **S0-L spike, laptop** | A throwaway image `FROM whisper-asr-api:local` + `onnx-asr` + ORT GPU, built only, run as `docker run --rm --gpus all --name parakeet-spike` (no port, its own scratch model dir) **while the live worker is idle**. Check: the ORT CUDA major (`NEEDED` sonames vs the cu12 wheels), missing libs, image size delta; fp32 CUDA VRAM peak (`nvidia-smi`) alone and next to the live worker's resident Large-v3; int8 CPU vs fp32 CUDA latency on 3/5/10 s clips and RTF on a 15-min chunk with VAD; whether int8 on the CUDA EP falls back; the Silero repo id. | backend-dev, qa-engineer (the owner OKs the GPU window) | numbers in HANDOFF; decision 4 settled | **S** |
| **S1a CUDA engine** | `parakeet.py`, models/modelcache/downloader/server changes, Dockerfile pins, `PARAKEET_PROVIDER`, the CPU lock, `/health` rows, strict 400s. Rebuild the image (build only, then recreate the real worker per the redeploy rule). | backend-dev → qa-engineer → code-reviewer | `worker/cuda/tests/test_parakeet.py`; one live `/v1` call | **M** |
| **S1b Mac engine** | `worker.py` ParakeetRunner, `setup.sh`/`Makefile` add-on, `needs_setup`, `/detect` refusal. | backend-dev → qa-engineer → code-reviewer | `worker/test_worker.py`, `worker/test_setup.py`; one live `/transcribe` | **M** |
| **S2 app routing** | registry, the 4.2 rules (detect via Whisper, fallback, `model_note`), the no-prompt path, `vocab_skipped`, settings, variants/live guards, `/v1`/MCP names, `machine_label`, DB columns, API-CONTRACT. | backend-dev → qa-engineer → code-reviewer | `app/tests/test_parakeet_routing.py` + touched suites | **M** |
| **S3 design #57** (beside S1/S2) | Screens 57a–57i, `decisions.md`, the owner's yes/no. | ui-ux-designer | captures via `tools/run.sh` | **M** |
| **S4 UI build** | Section 7 as approved. | frontend-dev → qa-engineer → code-reviewer | `web/src/test/parakeet.test.tsx`, tsc, vite build, e2e-tablet | **M** |
| **S5 QA + owner test** | Section 9 end to end on both machines; README/HANDOFF/checklist; commit; redeploy app + CUDA worker + restart the Mac worker. | qa-engineer, then the owner | `qa/stt_compare.py` table in HANDOFF | **M** |
| **S6 Wyoming engine** (inside P10, after P10 S1/S2) | `engine=parakeet` on the listener row, its validation, `info`, the preset; QA against LFM3/Turbo (P10 10.4). | backend-dev + frontend-dev → qa-engineer → code-reviewer | P10 tests + `stt_compare.py` | **S** |

**Overall: L** (two S spikes, five M stages, one S). The laptop alone (S0-L, S1a, S2, S3, S4, S5) is **M–L**. S1b can
slip without blocking anything else.

Suggested order: S0-L and S0-M (parallel) → S3 (parallel with S1a, S1b, S2) → S4 → S5 → S6 when P10 reaches its
engine stage.

---

## 9. QA plan (Docker or the native worker only; no paid calls; never the owner's keys)

1. **Clips.**
   - The English recordings in `~/Downloads`, picked by Turbo's language detection through the app. File names and
     content stay out of the repo.
   - 3–8 s command-length cuts, 30–60 s cuts, and one full meeting (≥ 15 min, two chunks), the 17-min English call
     being the candidate.
   - Plus an objective set: **20 LibriSpeech test-clean/other utterances** (CC-BY-4.0, ground truth included),
     downloaded into a QA container, never committed.
2. **References.** The LibriSpeech ground truth, and Large-v3 output hand-corrected by the owner on 5 excerpts (the
   same 5 as P10 10.4, so one correction effort serves both).
3. **Measure per engine** (Parakeet, Turbo, Large-v3; plus LFM3 for the Wyoming table):
   - WER (`jiwer`-style normalisation in the QA container: lowercase, no punctuation)
   - proper-noun hits for the Dictionary terms present
   - wall time and ×realtime
   - short-clip latency p50/p95 (10 warm + 1 cold)
   - peak memory (MLX active / `nvidia-smi`) and RAM for the CPU provider
4. **Routing proofs.**
   - An Arabic recording with Parakeet and `language=ar` → Large-v3 with the note.
   - With `auto` → detect, then Large-v3.
   - An English recording with `auto` → Parakeet.
   - A mixed Arabic/English excerpt → shows where the 0.8 bar lands.
   - Translate chord → Whisper.
   - Compare on an Arabic job → 409.
   - Live with Auto → Parakeet disabled.
   - Dictionary terms → `vocab_skipped` shown.
5. **Laptop coexistence.**
   - A CPU Parakeet command while a Large-v3 meeting chunk runs → no wait (its own lock).
   - VRAM unchanged.
   - A GPU Parakeet → swaps with Large-v3 as `WHISPER_MAX_LOADED=1` dictates.
6. **Regression.** Every existing suite: app, worker, cuda tests, web; the e2e-tablet harness. Turbo and Large-v3
   outputs are byte-identical before and after on two clips.

**Pass bar** (proposed; the owner may move it):

- Parakeet WER ≤ Turbo's on English LibriSpeech and on the owner's references.
- Parakeet ≥ 2× faster than Turbo on the same machine.
- Command latency ≤ 500 ms p50 on the laptop.
- Every routing case behaves as in 4.2.

The result table goes into HANDOFF. It also decides the 57a facts-line wording: "fastest" always; "most accurate for
English" only if measured.

---

## 10. Owner decisions (with recommendations)

> **Owner, 29 Oct — LFM3-Audio: note only.** The laptop's L1b showed LM Studio's API has no audio input path (all audio shapes refused; model typed as vlm). It probably works through llama.cpp's own server (`llama-server` + mmproj, how the owner first measured it) — **not planned now; kept as a note for later.** English engine = Parakeet (GPU) + Turbo fallback.

> **Owner, 29 Oct — mixed-language recordings:** the owner's chosen default model is never changed automatically. Whisper defaults detect the language per recording/chunk as today (mixed Arabic + English kept as heard). Only when the owner picks an English-only engine (Parakeet/LFM3), each 15-min chunk is checked: English chunks go to that engine, Arabic or other-language chunks to the fallback (default Large-v3); the job page shows which parts used which model.

> **Owner, 29 Oct (#56 review):** Parakeet's device is **user-selectable per listener ("Runs on: CPU / GPU")**; the S0-L result only sets the default. The CUDA worker image therefore needs **both** paths available — keep the image-size rules (§3.3): if `onnxruntime-gpu` is needed for the GPU choice it must reuse the base's CUDA libs; report the size of each path.

> **Owner, 29 Oct (later):** P11 S2 (app routing) goes to the **laptop agent** after S1a. **LFM3-Audio is wanted and is developed in parallel** with Parakeet (laptop stages L1b/L2b in `docs/plans/LAPTOP-GUIDE.md`); the English listener default is chosen from the Parakeet vs LFM3 vs Turbo side-by-side comparison.

> **Owner, 29 Oct: all 16 approved as recommended.** Go (spikes soon, build after the Mac app #55); Mac packages in the app-owned `.worker-env/parakeet` (never `~/whisper-env`), with a librosa stand-in if needed; onnx-asr in the CUDA image; laptop CPU int8 if the spike meets ≤ 500 ms / 5 s clip and ≥ 15× on a meeting chunk, else GPU; names `parakeet-v2` / `parakeet-tdt-0.6b-v2`; non-English falls back to Whisper Large-v3; English bar 0.8 on auto; Dictionary not applied and said so; Live only with English; no word timestamps stored yet; Wyoming English listener = Parakeet (CPU) + Turbo fallback, LFM3 optional — confirmed after the side-by-side comparison; opt-in, defaults unchanged; dictation documents the English fast path; +0.6–1.0 GB image accepted; licence credit (CC-BY-4.0) on the row, README and Wyoming info.

1. **Go, and the slot:** P11 Parakeet with S0-L/S0-M spikes soon, the build after the #55 Mac app, and its Wyoming part
   (S6) in P10's engine stage. *Recommend yes.*
2. **Mac dependencies:**
   - (a) An app-owned overlay `.worker-env/parakeet` via `make setup-parakeet` (`pip --target --no-deps`, pinned,
     removable). `~/whisper-env` is never modified. *Recommended.*
   - (b) Skip Parakeet on the Mac (laptop only).
   - (c) A full `.worker-env` venv that replaces `~/whisper-env` for the worker. Rejected: it changes the live worker's
     interpreter.
   - **2b.** If `librosa` will not install on Python 3.14, may we ship the small `librosa.filters.mel` stub instead?
     *Recommend yes.*
3. **Laptop runtime:** `onnx-asr` + `onnxruntime-gpu` inside the existing CUDA worker image. *Recommended.* Rejected:
   sherpa-onnx, NeMo, or a separate `wyoming-onnx-asr` container.
4. **Laptop provider:** **CPU int8** (0 VRAM, no swap with Large-v3, needs the CPU lock) vs **CUDA fp32** (faster for
   long audio, about 3–3.5 GB, swaps under `WHISPER_MAX_LOADED=1`). *Recommend: CPU as the default if S0-L shows ≤ 500 ms
   p50 for a 5 s clip and ≥ 15× on a meeting chunk, else CUDA. Keep both selectable via `PARAKEET_PROVIDER`.*
5. **Names:** app key `parakeet-v2`, label **"Parakeet v2"**, worker id `parakeet-tdt-0.6b-v2`. *Recommend yes.* The
   `-v2` leaves room for v3 later.
6. **Non-English with Parakeet:** **fall back to Whisper with a visible note** (detect via Whisper for `auto`). The only
   refusals are Compare (409) and Live with Auto. *Recommended*, so that a Parakeet default never rejects an Arabic
   upload. The alternative is strict: Parakeet forces English and `auto`/`ar` are refused.
7. **Fallback model:** Large-v3 (*recommended*, matching the owner's Arabic choice), Turbo, or "the final model when it
   is Whisper".
8. **English bar for Parakeet on `auto`:** p ≥ **0.8** (*recommended*, because of mixed meetings) or the general 0.5.
9. **Dictionary:** not applied, and said so on the job and the card (*recommended*). Fuzzy post-correction of
   Dictionary terms: not now.
10. **Live:** Parakeet only when the language is English (*recommended*). True streaming (`transcribe_stream`): not now.
11. **Word timestamps:** not stored now. Segments = sentences or VAD spans capped at about 15 s (*recommended*).
12. **Wyoming English listener:** switch the default engine to **Parakeet (laptop CPU) with Turbo as the fallback**,
    and keep LFM3-Audio optional behind S0b (*recommended, confirmed by the S5/P10 10.4 table*). The alternative is to
    keep P10 decision 8 (LFM3 default). This reopens P10 decisions 8 and 15.
13. **Defaults stay as they are:** Parakeet is opt-in, and `final_model`/`live_model` do not change (*recommended*).
14. **Dictation:** document `MODEL=parakeet-tdt-0.6b-v2` as the English fast path on both platforms. Translate stays
    on Whisper. *Recommend yes.*
15. **Image size:** accept about +0.6–1.0 GB on the CUDA worker image (6.12 GB → about 6.7–7.1 GB). *Recommend yes;
    S0-L gives the real number.*
16. **Licence attribution:** CC-BY-4.0 credit on the model row, in the README and in the Wyoming `info`
    (*recommended*).

---

## 11. Risks and trade-offs

- **ORT CUDA-major ambiguity** (2.3): a wrong pin pulls CUDA 13 libraries beside CUDA 12 ones, or fails to load. S0-L
  checks the sonames before S1a pins anything.
- **Python 3.14 wheels on the Mac** for librosa's chain. Mitigations: the stub (2b), or the Mac part slips (S1b is
  independent).
- **`huggingface_hub` 2.2 vs parakeet-mlx's `>=0.30.2`:** an API drift risk for `from_pretrained`. We load from a local
  folder, which avoids most of it. S0-M proves it.
- **Mixed-language meetings:** Parakeet mangles the Arabic stretches. Mitigations: the 0.8 bar, the "English-only
  recordings" copy, and Large-v3 stays the default.
- **Long-form quality:** the leaderboard shows Large-v3 ahead on long-form. The UI makes no accuracy claim until S5.
- **No prompt:** device and area names in HA commands may be missed. HA's own Parakeet already has this, so the
  owner's current behaviour does not get worse. Turbo stays the fallback.
- **The CPU lock exception:** a CPU Parakeet runs beside a GPU Whisper chunk. CPU contention can slow the GPU job's
  host-side decode slightly. S5 measures it.
- **The GPU provider breaks Wyoming's no-swap property.** That is why CPU is the proposed default.
- **Two more runtimes to maintain** (`parakeet-mlx`, `onnx-asr`/ORT). Both are pinned, and the engine is isolated
  behind a lazy import, so a broken add-on only disables the Parakeet row.
- **Rejected:** NeMo (image size), sherpa-onnx (no gain), a separate service (lock and pre-flight bypass), Parakeet v3
  (no Arabic, and English is v2's strength; it could be added later as `parakeet-v3` with the same plumbing).

---

## 12. Sources (fetched 2026-10-29)

- [S1] NVIDIA model card — https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2
- [S2] parakeet-mlx README — https://github.com/senstella/parakeet-mlx
  · [S2b] `parakeet_mlx/audio.py` — https://raw.githubusercontent.com/senstella/parakeet-mlx/master/parakeet_mlx/audio.py
  · [S2c] `parakeet_mlx/parakeet.py` — https://raw.githubusercontent.com/senstella/parakeet-mlx/master/parakeet_mlx/parakeet.py
- [S3] parakeet-mlx `pyproject.toml` and PyPI — https://raw.githubusercontent.com/senstella/parakeet-mlx/master/pyproject.toml ·
  https://pypi.org/project/parakeet-mlx/
- [S4] onnx-asr README and `pyproject.toml` — https://github.com/istupakov/onnx-asr ·
  https://raw.githubusercontent.com/istupakov/onnx-asr/main/pyproject.toml · https://pypi.org/project/onnx-asr/
  · [S4b] usage guide — https://istupakov.github.io/onnx-asr/usage/
- [S5] MLX weights — https://huggingface.co/mlx-community/parakeet-tdt-0.6b-v2
- [S6] ONNX weights — https://huggingface.co/istupakov/parakeet-tdt-0.6b-v2-onnx/tree/main
- [S7] sherpa-onnx NeMo transducers — https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-transducer/nemo-transducer-models.html
- [S8a] ORT CUDA EP — https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html · [S8b] ORT install —
  https://onnxruntime.ai/docs/install/ · `onnxruntime-gpu` on PyPI — https://pypi.org/project/onnxruntime-gpu/
- [S9] Canary-1B-v2 & Parakeet-TDT-0.6B-v3 paper (Large-v3 7.44 / RTFx 145.51) — https://arxiv.org/pdf/2509.14128
- [S10] Open ASR Leaderboard paper (short-form and long-form tables) — https://arxiv.org/html/2510.06961v1
- [S11] wyoming-onnx-asr — https://github.com/tboby/wyoming-onnx-asr
- Local: `worker/worker.py`, `worker/cuda/{server,models,modelcache}.py`, `worker/cuda/Dockerfile.api`,
  `app/src/whisper_app/{models,runner,services,variants,workers,chunking,vocabulary}.py`, `web/src/lib/models.ts`,
  `web/src/components/Models.tsx`, `docs/{API-CONTRACT,WYOMING-PLAN,P8-MAC-PLAN,CONSOLIDATION}.md`, and a read-only
  listing of `~/whisper-env` site-packages.
