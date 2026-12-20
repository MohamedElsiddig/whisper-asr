# Audio8-TTS-Realistic-0.6B as a downloadable voice model: plan

> **Purpose:** Plan for Audio8-TTS-Realistic-0.6B as a downloadable voice model. · **Audience:** developers · **Status:** historical (dropped, not built)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> **DROPPED (owner, 30 Oct):** "drop it, no need for it, will stick with the current plan". Kept only as a record of the evaluation — do not build or reintroduce it.


Status: **plan only, nothing built** (architect, 2026-10-30). Owner request (30 Oct): add
[Edge0/Audio8-TTS-Realistic-0.6b](https://huggingface.co/Edge0/Audio8-TTS-Realistic-0.6b) as another TTS model, and
**no TTS model is ever downloaded by default** (LFM3 and Paradee included). Section 7 lists the owner decisions.

## 1. Summary

We add Audio8 as a third voice model (`audio8-realistic-0.6b`, engine `audio8`) on the **CUDA worker**, as a
supervised **child process** like LFM3's `llama-server`, and as one more row in the app's voice-model list and
Wyoming TTS catalog. It costs a new PyTorch runtime in the worker image and needs **reference voices**, because the
model has no built-in voices. A Mac CPU spike (M0) lets the owner hear English and Arabic before any GPU time is used.
"Never download by default" is already true in the code. This plan makes it a tested rule for every row.

## 2. Facts verified (2026-10-30) and open unknowns

Verified with the HF API (`/api/models/…?blobs=true`), the model card, the GitHub API, and the pinned remote code
(read in the scratchpad only; nothing executed):

| Item | Value |
|---|---|
| Publisher / lineage | HF org **`Edge0`**. Code at **github.com/Edge0-AI/Audio8_TTS** (Apache-2.0). `github.com/Audio8-AI/Audio8_TTS` answers **301 → Edge0-AI**, so it is the same repo after an org rename. `base_model: Edge0/Audio8-TTS-Preview-0.6b` (Preview card still links the old org name). Architecture "inspired by Fish Audio S2 Pro" (DualAR). Paper arXiv 2610.14776. |
| Pinned revision | **`1e857568bfd4f02931aca3988ee773a44d2d26d3`** (lastModified 2026-10-27 11:07 UTC) |
| Licence | Apache-2.0 for code and weights. A `NOTICE` file must ship with it and be shown. |
| Precision | BF16 safetensors (native, so this counts as "full precision"). The remote code upcasts to FP32 on CPU. There are 4 community quantizations, which we do not use (owner rule). |
| Model | 601 M params: slow AR 24 layers plus fast AR 4 layers, width 896, 10 codebooks × 4096, context **2,048 positions** (reference + text + generated frames share it) |
| Codec | Bundled `codec.pth`, 44.1 kHz, 2,048 samples/frame (≈21.5 frames/s). Loaded with `torch.load(..., weights_only=True)` (modeling_arktts.py:768). Read from the local folder when present; otherwise `cached_file()` would fetch it from the Hub (see 2.2). |
| Languages | 23, including **en** and **ar** (Arabic is new in Realistic). Card: "Language quality varies". Arabic: CV3 WER **21.1 %**, MiniMax CER 2.4 %, SIM 0.61–0.70. English: Seed-TTS WER 1.46 %. |
| Voices | None built in. Two modes: zero-shot cloning (reference audio **or pre-encoded `reference_codes` [10, T]** plus an exact transcript), or no reference. The processor accepts `reference_codes`, so no audio has to be decoded at request time. |
| Generation | Autoregressive `generate()` runs to the end, then `decode_audio(codes)`. **No streaming** in the transformers path. Python loop per frame, `sdpa_kernel(MATH)`, no CUDA graphs. Defaults: temp 0.7, top_p 0.9, top_k 50, `max_new_tokens` 512 (≈24 s of audio). |
| Runtime deps (card) | `torch>=2.5`, `torchaudio>=2.5`, `transformers>=4.57,<5`, `soundfile>=0.12`, `safetensors>=0.4`. Tested with **torch 2.8.0 + transformers 4.57.3 on an H20, BF16**. Tokenizer = `PreTrainedTokenizerFast` (no remote tokenizer code). |
| Remote code scan | 4 files. Imports are torch / transformers / numpy / stdlib only. No `subprocess`, `exec`, `eval`, `requests` or `urllib`. `shutil` is used only in `save_pretrained`. The one network path is `cached_file()` for the codec. |
| SGLang Omni | Separate plugin, `/v1/audio/speech`. Validated non-streaming on an H20 only. **Rejected** for us: another large runtime, H20-only validation, and it would duplicate our own `/v1/audio/speech`. |

Pinned files at `1e857568…` (sizes and sha256 from the Hub LFS entries; small files hashed from `resolve/<rev>`):

| File | Bytes | sha256 |
|---|---:|---|
| `model.safetensors` | 1,202,342,528 | `f590053e980a45ebcbb2e787cff4f2dead932b2b61e5cf54d05664d9764e12d8` |
| `codec.pth` | 1,349,857,559 | `c310505aa11fe2f6cc63b8d3130dc7e77e73227774f5c62575769b1f47a8d048` |
| `tokenizer.json` | 12,217,872 | `f24e08099d45a8adf3f52f5f0b03276e433bb9d689bb15fcbcc48ce58744588b` |
| `tokenizer_config.json` | 860,832 | `b8d149343ae425b0da67e6708686aceb51be7815d9792f265fc12ff04d5e9856` |
| `special_tokens_map.json` | 101,864 | `c2ff18fde6e43b7408435bc8ed079af74531befba549358a97cbc59ce606bc6b` |
| `config.json` | 1,692 | `a6a2189cb6938b117ad388bad1e4ad786df416170046a0082f07fad28438de0c` |
| `generation_config.json` | 190 | `afdc07303d332679ab9b71265c7c1b8519ace777cfa8cac057b30f01f08b5023` |
| `preprocessor_config.json` | 254 | `e626df9aa1cbe25c4e0999a470c6598d58f172169a5488357b594795d85b5208` |
| `processor_config.json` | 207 | `4df1f6d2a8ca9d1976b75378847a9de6c3d4db6e34240788b7b9ffa053c00aa2` |
| `configuration_arktts.py` | 4,554 | `27fa4fd4073ef1983a48919a4562300cace84687335035a9b9a077966e1ac04e` |
| `modeling_arktts.py` | 34,737 | `b320b6c875e6a57afb9745cc98fc72c116d9df6b3bf20d092a5ad3095026911f` |
| `modeling_arktts_codec.py` | 19,838 | `e1d6b0e1ef1e9ad303dc01d45d86229cf7f2e98d06a7b426234a7e4d7e3ede68` |
| `processing_arktts.py` | 11,185 | `eba6ecb6b7f0e221bcd19c5e3fe5978e677faf6b362912ff4febc08c3dc7f9df` |
| `LICENSE` | 11,357 | `c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4` |
| `NOTICE` | 95 | `819129644b28fb066221d782dd27a6fe1d35f33f46718d4e61570614fb38854e` |

**Total download: 2,565,464,764 B (2.57 GB).** The badges, banner, `README.md` and `.gitattributes` are not fetched.
M1 re-checks every pin against `/api/models/Edge0/Audio8-TTS-Realistic-0.6b/revision/1e857568…?blobs=true`.

### 2.1 Open unknowns (answered by M0 on the Mac and L-A8 on the laptop)

1. **VRAM on the 4070.** Estimate: 1.2 GB weights + ~0.7 GB codec in BF16 + CUDA context/allocator ≈ **2.5–3.3 GB**. Codec decode of a long part may spike it. → L-A8.
2. **RTF and first audio on the 4070.** The per-frame Python loop (1 slow + 10 fast steps) is launch-bound. Expected roughly 0.4–1.2×, so it is likely **much slower than LFM3 (0.18)**. → L-A8. This number decides whether it is usable for Home Assistant.
3. **Arabic quality** (CV3 WER 21 % is weak), and English quality next to Paradee and LFM3. → owner listening, M0 then L-A8.
4. **Voice consistency.** No-reference mode samples a new speaker on every call. Does a fixed seed plus a reference keep one voice across sentences? → M0.
5. **Part length** before early stopping or repetition inside the 2,048-position context. → M0 (sets `max_part_chars`).
6. **Image growth.** A separate torch 2.8 cu12 venv (torch, torchaudio, triton, ~10 `nvidia-*` wheels, transformers 4.57.3, tokenizers, safetensors, huggingface_hub) is estimated at **+4.5–6 GB** on the 7.25 GB worker image. Exact size and the laptop's free disk → M1 build + L-A8 `df -h`.
7. **CPU on the Mac (Docker, FP32).** RAM (~5 GB?) and RTF. This is only for the spike and tests, never for serving.

### 2.2 trust_remote_code: nothing unpinned ever runs

- **Vendor the 4 `.py` files** from the pinned revision into `worker/cuda/audio8/arktts/` (Apache-2.0, keep LICENSE + NOTICE, add a header naming the revision and sha256). The child imports `ArkttsModel` / `ArkttsProcessor` **directly** with `trust_remote_code=False`, so transformers never loads dynamic modules. A test hashes the vendored files against the pins, so any later edit must be deliberate and reviewed.
- The downloaded `.py` files stay in the pinned file list (so the folder hash marker covers the whole revision) but are **never imported**.
- Load with `local_files_only=True` from the model folder only, with the child env `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`. `_codec_path()` then resolves locally, and a missing codec fails with `FileNotFoundError`, never a fetch.
- Pin the venv with `--require-hashes` (`worker/cuda/audio8/requirements.lock`, the `tts/paradee/requirements.lock` pattern).

## 3. Where it runs

**Recommendation: the CUDA worker, as a child process with its own venv** (`/opt/audio8/venv`, built in a separate
`Dockerfile.api` stage). A tiny stdlib HTTP server `worker/cuda/audio8/child.py` listens on `127.0.0.1:10481` inside
the container and is supervised exactly like LFM3's `llama-server`.

- `ttsruntime.TtsRuntime` already owns one child, the GPU lock rules (`_speak` → `gpu`), `need_mb = vram_mb + 300`, idle-text eviction, "never evict Whisper", 30-minute idle unload, crash backoff and `FailureLog`. Generalise `_make_server()` to choose by row: `llamaserver.LlamaServer` for `runtime="llama"`, and a new `audio8server.Audio8Server` (same `start/backoff/stop/ready` surface) for `runtime="audio8"`.
- The child returns the **same WAV framing as llama-server (24 kHz mono s16)**: it resamples 44.1 → 24 kHz with `torchaudio.functional.resample`. `_post`, `read_wav_header`, `TtsStream`, the app's `X-Sample-Rate` check and Wyoming all stay unchanged. 44.1 kHz pass-through is a later option (decision 6).
- **One TTS child at a time.** Loading Audio8 stops an idle LFM3 child, and the reverse. Listeners that alternate between the two pay a cold load on every switch; L-A8 measures that cost.
- GPU sharing: Audio8 is evicted by a transcription pre-flight (`_evict_idle_tts_for_transcription`) and by the text model (`_evict_idle_tts_for_text`), as LFM3 is today. It never evicts Whisper or LM Studio (owner default 8: a 507 is `no_vram` at once). Budget beside a resident Large-v3: 3.9 + ~3.0 GB ≈ 6.9 of 8.19 GB, the same as LFM3's measured 6,945 MiB peak. That fits, but not together with an LM Studio model.

Rejected alternatives:
- **In-process torch in the worker venv.** Clashes with the pinned cuDNN 9.27 / cuBLAS 12.9 / onnxruntime-gpu stack. A CUDA context is never fully freed in-process (~0.4 GB stays after unload). A crash would take Whisper down.
- **A separate GPU sidecar container.** The worker cannot account for, lock or kill its VRAM, so it would need a second GPU-sharing domain.
- **The Mac as the server.** Docker on the Mac has no MPS, so it is CPU FP32 only (far below realtime). MPS would need a host torch install, which the "never install on the host" rule forbids. The Mac does the spike, the code and the tests.
- **SGLang Omni.** See section 2.

## 4. Voices

No built-in voices exist, so every listed voice is a **reference pack**: `worker/cuda/audio8/voices/<voice>.json` =
`{lang, transcript, codes (base64 int16 [10,T]), source, seed, sha256}`. It is encoded once with the pinned codec,
committed, and sha256-pinned in the `ttsmodels` row. Packs are tied to the pinned revision. Every part also uses a
fixed seed (424242, as for LFM3) so the same sentence always sounds the same.

| Option | Quality | Privacy / risk | Verdict |
|---|---|---|---|
| A. **Synthetic references from voices we already ship**: English from Paradee (`af_heart`, `am_puck`, Apache-2.0), Arabic from LFM3 (`ar_female`, `ar_male`, owner-approved voices). 6–10 s fixed sentences, exact transcripts. | A clone of a TTS voice. Good enough to judge the model; may sound "TTS-of-TTS". | No real person and no consent issue. LFM Open License v1.0 does not address outputs; personal, non-commercial use is far below its USD 10 M threshold. Low risk. | **Recommended for v1** |
| B. Owner-recorded clips | Most natural, and the owner's own voice | Biometric data. Anyone allowed through a listener could make "the owner" say anything. Would be stored only in the `tts-models` volume, never committed or pushed, gitignored, with an explicit opt-in. | Later, only if the owner asks |
| C. No reference | Random speaker on every part, so voices drift mid-answer | none | Not offered for listeners. Spike only. |
| D. Public CC0 recordings of real people | Natural | Clones a real person without explicit consent (the card asks for permission) | Rejected |

v1 voice ids: `en_female`, `en_male`, `ar_female`, `ar_male`. Labels name the source, e.g. "English — female
(cloned from Paradee Heart)". Only **en + ar** are exposed, though the model knows 23 languages (decision 4).

## 5. API and registry changes

Worker (`worker/cuda/`):
- `ttsmodels.py`: add a `runtime: str = "llama"` field and replace `model_file`/`mmproj_file` with per-runtime accessors. New row `audio8-realistic-0.6b`: `repo="Edge0/Audio8-TTS-Realistic-0.6b"`, the revision and 15 files above, `languages=("en","ar")`, the 4 voices, `vram_mb` from L-A8 (placeholder 3300), `min_total_mb` 6000, `licence="Apache-2.0"`. `textdownloader.TextDownloader(registry=ttsmodels)` already handles N files, so nothing changes there. `DEFAULT_ID` stays LFM3. Defaulting a missing `model_id` is a speak/load default only and never a download.
- `ttsruntime.py`: `validate()` uses the row's own voices/langs (it already reads `known`), plus per-row `MAX_CHARS` (Audio8 is lower, set in M0). Add the generic child factory.
- New: `audio8server.py` (supervisor), `audio8/child.py`, `audio8/arktts/` (vendored), `audio8/voices/*.json`, `audio8/requirements.lock`.
- `server.py`: `/tts/models`, `/tts/download`, `/tts/load`, `/tts/speak`, `DELETE /tts/model` are already per `model_id`. `/health` `tts` lists every row. `Dockerfile.api`: new `audio8-venv` stage plus `COPY`, `ENV AUDIO8_PYTHON=/opt/audio8/venv/bin/python AUDIO8_PORT=10481`. **No weights baked.**

App (`app/src/whisper_app/`):
- `voice_models.py`: a `REGISTRY` row (`engine="audio8"`, `runs_on="gpu"`, `location="worker"`, `languages=("en","ar")`). Generalise the LFM3-only paths (`_worker_for` with `engine == "lfm3"`, `engine_status()` → one block per worker engine, `rows()` engine choice).
- `tts_lfm3.py` → generic `WorkerTtsEngine(model_id, engine, voices, voice_map, max_part_chars)`, with `lfm3` and `audio8` as two instances. This avoids a copied `tts_audio8.py`.
- `wyoming_listeners.py`: `ENGINES["tts"] += ("audio8",)`, `ENGINE_LANGUAGES["audio8"] = ("en","ar")`, a `TTS_CATALOG` entry. Wyoming `info` then lists the 4 voices with their languages through `tts_info_data` (no protocol change).
- `tts_api.py`: `_engine()` / `_model_for()` accept `audio8` (`/v1/audio/speech {model: "audio8"}`, the sample route).
- `PRESETS`: **none in v1** (decision 5). After the verdict, at most one, on **:10317** (`10315` is reserved for DR-1's Speak EN (LFM3); 10318/10319 are QA).
- Docs: `docs/API-CONTRACT.md` (Text-to-speech), `worker/cuda/README.md`, `README.md`, `docs/HANDOFF.md`.

**"Never downloaded by default": verified today and made a tested rule.** The only download starters are
`POST /tts/download` (worker, `server.py:2442`) and `POST /api/tts/models/{id}/download` (app, `tts_api.py:126` →
`voice_models.py:445`). Neither the Paradee companion nor any startup path downloads. New tests:
- Worker `test_tts_routes.py`: start with an empty `TTS_MODELS_DIR` and a downloader transport that fails on any request. After startup, `/health`, `/tts/models`, `/tts/load` (404 `model_missing`) and `/tts/speak` (409), `TTS_DOWNLOAD.snapshot()` stays `idle` for **every** row and no request was made. An AST test asserts that `TTS_DOWNLOAD.start` is called only inside the `/tts/download` handler.
- Worker: the Audio8 child argv/env carries the offline vars and `local_files_only`. A child test with the codec missing raises `FileNotFoundError`, and `cached_file` is patched to fail if it is ever called.
- Worker `test_setup`-style static test: `Dockerfile.api` has no `hf_hub_download`, `snapshot_download`, `huggingface-cli` or `wget/curl …huggingface` lines.
- App: start with an empty `tts-models` volume, a fake worker and an HF transport that fails on any call. Rows are `absent` and nothing is POSTed to `/tts/download`. Creating a listener or preset for an absent model, a row Test, `/api/tts/sample` and `/v1/audio/speech` all answer `model_missing` and start no download. Parametrised over all three engines.
- QA scripts download only behind `DOWNLOAD_AUDIO8=1` (as `DOWNLOAD_LFM3=1`).

## 6. UI impact and design review

The Voices group (`web/src/components/VoiceModels.tsx`) renders rows from the API, but parts are hard-coded to two
engines: the `COST` map, `engine === "lfm3"` host/reason lines, `WyomingForm.tsx:261` (`ar ? "lfm3" : "paradee"`, and
the engine cards at 431/462), `lib/wyoming.ts` labels and GPU/CPU tags, and `HomeAssistant.tsx:250`. Adding Audio8
means **a real engine picker per language** (EN: Paradee | LFM3 | Audio8, AR: LFM3 | Audio8), a third voice row with
a "cloned voices" note and a speed/VRAM trade-off line. That is a visible change, so **a mockup is required**
(design-review skill, new decision **#64** in `design/whisper-ui/decisions.md`). It must reuse DR-1's picker if DR-1
adds one. It covers: the row in absent / downloading / installed / not-supported states, the form's engine choice,
voice labels, and the trade-off copy (Paradee ~15× faster with 0 VRAM, LFM3 ~3.3 GB, Audio8 measured). CURRENT vs NEW
at 2560×1440 and 390×844, 2×, light and dark. **The UI is built only after L-A8 says GO**, so no screen is designed
around numbers we have not measured.

## 7. Stages (owner machine for each)

Order: **DR-1 first** (approved and queued). It already generalises LFM3 to `en`+`ar`, the per-language engine choice
and the `:10315` preset. Audio8 builds on that.

| Stage | Machine | Owner role(s) | Work | Gate |
|---|---|---|---|---|
| A8-0 | Mac | owner | Answer section 8 | decisions recorded in HANDOFF |
| A8-M0 spike | **Mac** (Docker, CPU, throwaway image, internal network) | backend-dev, qa-engineer | Throwaway arm64 CPU venv (torch 2.8.0 CPU, transformers 4.57.3, hash-locked). Fetch the pinned files into a spike folder and check sha256. Load the vendored code with `trust_remote_code=False`. Measure RAM, load time, CPU RTF and the part-length limit. Build EN reference packs from the Paradee companion. Synthesize a fixed EN set plus AR (no-reference and, if the owner copies the two approved LFM3 AR clips from the laptop's `~/lfm3-tts-out/voices/`, cloned). Run 3-sentence voice-consistency runs. Listening set for the owner. | **Owner: is EN/AR good enough to spend GPU time?** No → park (cost: one Mac session). |
| A8-M1 worker | Mac (Docker; worker tests via the fake child) | backend-dev → qa-engineer → code-reviewer | Section 5 worker changes, `audio8-venv` stage + lock (amd64 build is attempted on the Mac under buildx; the real build is L-A8 if too slow), vendored code + hash test, voice-pack format, never-download tests. Commit. | QA PASS, review |
| A8-L spike | **LAPTOP REQUIRED** (GPU window) | qa-engineer on the laptop | Build the worker image (size, `df -h`). Explicit `POST /tts/download` (time, sha OK, `.verified.json`). Restart on a fresh volume: still `absent`. `nvidia-smi` 1 s: idle / load / peak beside turbo and Large-v3. Cold load time. Warm first audio and RTF for a ≤120-char HA reply and a 40-sentence text, EN + AR. LFM3↔Audio8 switch cost. `/tts/unload` returns to baseline. Transcription pre-flight evicts an idle Audio8. Generate the LFM3 AR reference packs if M0 did not. Child has no outbound traffic (`ss`/logs). Sentinel text lines = 0. **EN/AR listening set for the owner** beside Paradee and LFM3. | Proposed GO: peak ≤ 3.5 GB, warm first audio ≤ 2.5 s, RTF ≤ 0.6, owner says yes to the voices. Otherwise park, and the row stays out. |
| A8-M2 app | Mac | backend-dev → qa-engineer → code-reviewer | Section 5 app changes, real `vram_mb`/`max_part_chars` from A8-L, generic `WorkerTtsEngine`, never-download tests across 3 engines, API-CONTRACT/README. Commit + redeploy the app. | QA PASS, review |
| A8-D design | Mac | ui-ux-designer → owner | #64 mockup per section 6 | owner yes/no in decisions.md |
| A8-M3 UI | Mac | frontend-dev → qa-engineer → code-reviewer | Build #64. Commit + redeploy. | QA + captures |
| RV-A8 | **LAPTOP REQUIRED** | qa-engineer, owner | Deploy worker (`--force-recreate`) + app. `verify-a8.sh` (`DOWNLOAD_AUDIO8=1` opt-in). Optional HA listener once the owner picks a preset. | owner test |

## 8. Owner decisions (recommendation in bold)

1. **Runtime location:** **CUDA worker child process with its own pinned venv** (vs in-process, sidecar, or Mac).
2. **Worker image growth (~+5 GB, measured in M1):** **always built in, as its own layer** (vs an opt-in `WITH_AUDIO8` build arg, which means two image variants to test).
3. **Voices:** **synthetic reference packs from Paradee (EN) and LFM3 (AR), 4 voices**. Owner-recorded clips later and local only, if wanted. No-reference is not offered.
4. **Languages exposed:** **en + ar only** (the model has 23, quality varies).
5. **Presets:** **none until the A8-L verdict**, then at most one on **:10317**.
6. **Output rate:** **resample to 24 kHz** so every existing contract holds (vs 44.1 kHz end to end later).
7. **Remote code:** **vendor the 4 pinned `.py` files and import them directly, `trust_remote_code=False`, offline env** (vs `trust_remote_code=True` on the downloaded files).
8. **Spike order:** **Mac CPU spike (M0) with an owner listening gate before any laptop GPU window**.
9. **GO thresholds for A8-L:** **peak ≤ 3.5 GB, warm first audio ≤ 2.5 s, RTF ≤ 0.6, owner yes on EN and AR**. Otherwise park.
10. **Sequencing:** **DR-1 first, Audio8 after**, reusing DR-1's per-language engine choice.

## 9. Risks and trade-offs

- **Speed** is the main risk. A Python per-frame loop with MATH attention may miss realtime on a 4070, and Home Assistant waits for the first part. Mitigation: short parts and the A8-L gate. torch.compile / CUDA graphs are not validated by the authors, so they are not v1.
- **Arabic quality** (WER 21 % on CV3) may lose to LFM3. The owner listens before any build.
- **VRAM contention:** a third GPU consumer on 8 GB. Mitigation: one TTS child, the existing eviction rules, no LM Studio eviction.
- **Supply chain:** torch/transformers venv plus pickle codec. Mitigation: hash-locked venv, pinned and hashed files, `weights_only=True` (verified), vendored reviewed code, offline env.
- **Image size and build time** on the laptop (CUDA torch wheels). Measured in M1/A8-L. Decision 2.
- **Lineage drift:** the org rename (Audio8-AI → Edge0-AI). We pin a commit, so a later push or rename cannot change what we fetch. A rename of the HF repo would break downloads, and the row would show "download failed".
