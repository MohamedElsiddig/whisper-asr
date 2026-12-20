# Arabic text-to-speech: replacement evaluation (research only)

> **Purpose:** Evaluation of Arabic text-to-speech engines that led to Supertonic 3. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

**Status:** proposed. Research only, 31 Oct 2026, done by the architect agent. No app code is written. **Update (31 Oct):** the owner
approved the downloads, and the listening-test samples are generated into a scratch volume only (§5). The blind round has not been held yet.
**Why:** owner, 31 Oct: *"the LFM3 model for Arabic is not good."* Arabic stays parked only until a clearly better
engine is found. LFM3-Omni and every LiquidAI / LFM-based model are **skipped** (HANDOFF, "Owner, 31 Oct — Arabic
voice: not parked, LFM3-Omni skipped").
**Rules this follows:** local only, no paid cloud. Docker only. Nothing is downloaded until the owner picks from a
shortlist and approves the downloads for the listening test. The card is an 8 GB NVIDIA laptop GPU, and the GPU handover
already frees it for speech. The use case is Home Assistant voice replies: short sentences, where latency matters, in
MSA first, with dialect support as a bonus.

**What to beat (baseline, HANDOFF "Arabic TTS quality"):** LFM3-Audio-2B Q8_0 in a `llama-server` child. It uses
3.3 GB of VRAM, outputs 24 kHz mono s16, runs at RTF 0.17 and streams its first audio in 0.033 s. Voices are
`ar_female`/`ar_male`, served on Speak AR `:10201`. **Latency and integration already pass. Only the voice quality fails.**

---

## 0. The strongest evidence: the Arabic TTS Arena (blind human votes)

Most claims about Arabic quality come from vendors. The one independent, blind, human-rated source is the
**[Arabic TTS Arena](https://huggingface.co/spaces/Navid-AI/Arabic-TTS-Arena)** run by Navid AI. Listeners vote
A/B between anonymous models, and the votes are scored with Bradley-Terry / Elo. These numbers are read from the Space's own
[`leaderboard.json`](https://huggingface.co/spaces/Navid-AI/Arabic-TTS-Arena/blob/main/leaderboard.json),
last updated **2026-10-31T00:01Z**, with **8,793 votes** (5,134 MSA, 1,554 Gulf). Hugging Face audited the board after one vendor's
vote spike ([summary of the HF audit post, 7 Aug 2026](https://www.plushcap.com/content/huggingface/blog/huggingface-on-the-integrity-of-the-arabic-tts-arena-leaderboard));
the fix was dialect filters, not deleting votes.

Open-weight models only. Commercial models such as Coda-V2, AIC, Gemini, Audar, Grok and SILMA v2 rank above all of
these, but they are cloud services and so ruled out. Latency is the Arena's own average on the GPU it lists, including its
queue and cold starts. Read it as a rough signal, not as our latency.

| Arena rank | Model | Elo ± CI | MSA Elo | Gulf Elo | Battles | Arena GPU / avg latency | Status |
|---|---|---|---|---|---|---|---|
| 5 | Higgs TTS 3 (4B) | 1071 ± 23 | 1074 | 1009 | 575 | A10G / 8.8 s | active |
| 8 | VoxCPM 2 (2B) | 1063 ± 18 | 1028 | **1090** | 1059 | A10G / 11.5 s | active |
| 9 | Fish Speech S2 Pro (5B) | 1058 ± 19 | 1040 | 1053 | 1011 | A10G / 91.6 s | active |
| 10 | **Supertonic 3** (99M, ONNX) | 1052 ± 19 | 1042 | 1066 | 850 | **CPU** / 2.5 s | active |
| 11 | **OmniVoice** (0.6B) | 1051 ± 19 | 1048 | 1045 | 1036 | A10G / 3.3 s | active |
| 12 | **Fasih TTS V1** (XTTS fine-tune) | 1049 ± 23 | 1086 | 1003 | 569 | T4 / 7.5 s | active |
| 13 | **Chatterbox Multilingual V3** | 1045 ± 23 | **1087** | 991 | 583 | T4 / 27.9 s | active |
| 14 | XTTS v2 | 1018 ± 18 | 1021 | 1027 | 1080 | T4 / 8.3 s | active |
| 15 | SILMA TTS v1 Small | 1011 ± 19 | 1030 | 974 | 1060 | T4 / 6.3 s | active |
| 16 | Nabra 82M (Kokoro fine-tune) | 965 ± 25 | 999 | 949 | 528 | CPU / 10.6 s | active |
| — | Habibi TTS | 999 ± 21 | — | — | 684 | T4 / 36.1 s | retired |
| — | Arabic F5-TTS v2 | 966 ± 20 | — | — | 713 | T4 / 45.7 s | retired |
| — | MOSS-TTS | 956 ± 25 | — | — | 523 | A100 / 42.4 s | retired |
| — | Multilingual Chatterbox (V2) | 945 ± 25 | — | — | 463 | T4 / 47.9 s | retired |
| — | Fish Speech S1-mini | 934 ± 24 | — | — | 506 | T4 / 55.5 s | retired |
| — | KaniTTS Arabic | 924 ± 28 | — | — | 457 | T4 / 58.2 s | retired |
| — | Arabic Spark TTS | 876 ± 48 | — | — | 170 | T4 / 42.1 s | retired |
| — | Lahgatna 2.0 / Lahgtna (Chatterbox Egyptian) | 849 / 819 | — | — | 291 / 192 | T4 | retired |
| — | OuteTTS 1.0 1B | 845 ± 43 | — | — | 178 | A10G / 69.5 s | retired |
| — | SpeechT5 Arabic (ArTST) | 765 ± 50 | — | — | 147 | T4 / 20.0 s | retired |
| 17 | Voxtral TTS | 750 ± 191 | 835 | — | **3** | — | too few votes |

**How to read it:**
1. **LFM3-Audio is not on the board.** Nothing here says how any candidate compares with *our* baseline.
   Only our own blind A/B (section 3) can answer that.
2. The open models from rank 8 to 13 are within about one CI of each other (1045–1063, ±18–23). No open model
   clearly wins overall. Per dialect, Chatterbox V3 and Fasih lead **MSA**, and VoxCPM 2 and Supertonic 3 lead **Gulf**.
3. Per-dialect Elo rests on fewer battles: about 100–600 for MSA and about 50–140 for Gulf. Treat the dialect columns as
   hints only.

---

## 1. Candidate comparison

Legend. **Fits?** is checked against the acceptance budget: about 3.5 GB of VRAM on the freed card, or a CPU engine that speaks a
10-word reply in about 2 s or less. **Plug-in:** *CPU sidecar* means a container like `tts/paradee/` (compose service on the internal
network, engine class like `app/src/whisper_app/tts_paradee.py`). *GPU sidecar* means a new container on the card that uses the
existing `GpuShare` handover. *Worker child* means a supervised child in `worker/cuda/` like `ttsruntime.py` /
`ttsmodels.py`. **Image growth** is an estimate unless marked as measured. The worker image today has **no PyTorch**: it is
faster-whisper/CTranslate2 plus `onnxruntime-gpu` 1.22 and `llama-server`. So any torch engine adds an estimated
4–6 GB of torch and CUDA wheels, which breaks the "don't double the 7.25 GB worker image" criterion. That is why every torch
engine below is placed in a **separate GPU sidecar**.

### 1a. Viable on our constraints (Arabic supported, fits 8 GB, licence OK for home use)

| | **Supertonic 3** | **Chatterbox Multilingual V3** | **OmniVoice** | **Fasih TTS V1** | **Habibi-TTS** | **XTTS-v2** (idiap `coqui-tts`) | **SILMA TTS v1 Small** | **Nabra-82M** | **Piper `ar_JO-kareem`** | **MMS-TTS-ara** |
|---|---|---|---|---|---|---|---|---|---|---|
| **Licence** | Model OpenRAIL-M (use restrictions, commercial OK); code MIT | MIT | Code Apache-2.0; **weights CC-BY-NC** | **CPML** (non-commercial); CATT diacritizer Apache-2.0 | Code MIT; **MSA/EGY/IRQ/ALG/MAR checkpoints Apache-2.0**; Unified/SAU/UAE **CC-BY-NC-SA-4.0** | **CPML** (non-commercial; Coqui closed, no commercial path) | Apache-2.0 | Apache-2.0 | Voice: dataset "see URL" (unclear); piper code MIT | **CC-BY-NC-4.0** |
| **Home use OK?** | Yes | Yes | Yes (non-commercial) | Yes (non-commercial) | Yes | Yes (non-commercial) | Yes | Yes | Probably (dataset licence unstated) | Yes (non-commercial) |
| **CPU / GPU** | **CPU (ONNX Runtime)**, no GPU needed | GPU (torch); community ONNX / GGUF ports exist | GPU (torch: CUDA / MPS / XPU); no CPU path documented | GPU (torch) | GPU (torch, F5-TTS) | GPU (torch); CPU possible but slow | GPU (torch, F5-based) | CPU or GPU (torch, StyleTTS2) | **CPU (ONNX)** | CPU or GPU (torch VITS) |
| **VRAM on 8 GB** | 0 | **~3.5 GB** (NVIDIA ACE docs, TTS only) | Not published; files 3.3 GB fp32, so probably about 2–3 GB fp16 (**measure**); tested on a 4 GB Arc A310 | Not published (XTTS-class, about 2–3 GB, **measure**) | Not published (F5-TTS class, **measure**) | Not published (**measure**) | Not published | ~0 (CPU) | 0 | ~0 |
| **Speed / RTF** | Not published as a number (chart only); Arena CPU latency 2.5 s; **measure on the laptop CPU** | Not published; NVIDIA says "faster than real time" | RTF 0.025–0.09 on H100 | RTF ~0.60, **first streamed audio ~675 ms** (RTX 2080 Ti, fp32) | F5 base RTF 0.147 (PyTorch, L20, 16 NFE) | Not re-measured | RTF ~0.12 (RTX 4090) | "RTF < 1 on CPU" (no hardware stated) | Very fast (tens of ms per sentence is typical; **measure**) | Fast |
| **Model size** | **415 MB** (4 ONNX files) + 10 voice JSONs | V3 needs `t3_mtl23ls_v3` 2.14 GB + `s3gen_v3` 1.06 GB + `ve`/tokenizers, so **about 3.3 GB** of the repo's 13.9 GB | 2.45 GB + 0.81 GB tokenizer = **3.3 GB** | **1.87 GB** + CATT | **1.35 GB per checkpoint** (MSA alone) | 2.09 GB | 2.6 GB (`model.pt`) | 327 MB | **63 MB** | 145 MB |
| **Arabic quality evidence** | Arena #10: overall 1052, MSA 1042, **Gulf 1066**; vendor sample page | Arena #13: overall 1045, **MSA 1087 (best open MSA)**, Gulf 991. V2 was retired at 945, so V3 is a big jump. Single-run community note that it is "competitive on Arabic" | Arena #11: overall 1051, MSA 1048, Gulf 1045. IndexTTS-2.5's table gives OmniVoice an **Arabic WER of 17.9** (in-house set, highest of its peers) | Arena #12: overall 1049, **MSA 1086**, Gulf 1003. Card: CER 1.3 % (vs 1.8 % for human recordings), SILMA-bench WER 6.5, UTMOS 3.16 | Paper (blind MOS vs ElevenLabs v3): **MSA NMOS 4.04 vs 4.20**, MSA WER 7.8 vs 6.8; beats 11Labs on most dialects. Arena: 999 (retired) | Arena #14: 1018 | Arena #15: 1011. The v2 (closed, not open-weight) ranks #7 | Arena #16: 965 (last of active) | Not in Arena. HANDOFF expects "robotic" (to be measured) | Not in Arena. VITS: the ArVoice study found VITS intelligibility low |
| **Needs diacritized input?** | No: character-level; its indexer **accepts tashkeel** (U+064B–0652 mapped), so diacritized text may help (test both) | No; vendor tip says diacritics help | No | **Yes for correct iʿrāb**: **CATT built in** (the card notes that gender agreement on numbers is sometimes wrong) | **No** (paper: "without requiring text diacritization") | Optional (community fine-tunes add diacritization) | Supports tashkeel; **CATT** auto-diacritizes plain input | **Yes, required** (camel-tools or CATT) | **Effectively yes**: espeak-ng `ar` phonemes need vowels (Piper's Arabic path uses libtashkeel, so **verify** in the pinned version) | **Cannot use it**: the vocab has bare letters only, so harakat are dropped |
| **Voice cloning** | Not in the open package (fixed presets F1–F5, M1–M5; paid Voice Builder) | Yes (reference clip; ships default voice conds) | Yes, plus **voice design without a clip** (gender/age/pitch/accent attributes) | No (one fixed male voice, precomputed latents) | Yes; **always needs a reference clip + text** (F5) | Yes (reference clip) | Yes (< 8 s clip; sample `ar.ref.24k.wav` ships) | No (one female voice `af_msa`) | No (1 male) | No (1 voice) |
| **Streaming** | No (sentence-level; our `split_parts` already chunks) | Not official (community forks) | Not documented | **Yes** | No (non-autoregressive) | Yes | Not stated | No | No (fast enough per sentence) | No |
| **Dialects** | `ar` only | `ar` only | **646 languages incl. Standard Arabic (1,484 h), Gulf `afb` (99 h), Najdi `ars` (204 h), Omani, Hijazi, Egyptian, Levantine, Sudanese `apd` (9.9 h)** | MSA only | MSA, SAU, UAE, ALG, IRQ, EGY, MAR evaluated; **SDN accepted as an ID but only 4.2 h of training data and no eval**; OMN 20.7 h, no eval | `ar` only | MSA (+ English) | MSA only | Jordanian-tagged, MSA-ish | `ara` |
| **Output** | 44.1 kHz | 24 kHz | 24 kHz | 24 kHz | 24 kHz | 24 kHz | 24 kHz | 24 kHz | 22.05 kHz | 16 kHz |
| **Plug-in** | **CPU sidecar**: a second engine inside the Paradee image or a sibling `tts/supertonic/`. ONNX Runtime 1.31.1 is already pinned in `tts/paradee/requirements.lock` | **GPU sidecar** `tts/chatterbox/` (torch) behind `GpuShare`. Alternatively, an unofficial ONNX port on the worker's existing `onnxruntime-gpu` (V3 coverage unverified) | **GPU sidecar** (torch) | **GPU sidecar** (`coqui-tts`, torch) | **GPU sidecar** (`f5-tts`, torch) | GPU sidecar | GPU sidecar | CPU sidecar (torch CPU) | CPU sidecar (piper + onnxruntime) | CPU sidecar |
| **Image growth (est.)** | **≈ +50–150 MB** inside Paradee (onnxruntime and numpy already there), or about 350 MB as its own slim image; weights go in the `tts-models` volume | New image **~5–7 GB** (torch cu12); worker image unchanged | ~5–7 GB new image | ~5–7 GB | ~5–7 GB | ~5–7 GB | ~5–7 GB | ~1.5–2 GB (torch CPU) | ~100 MB | ~1.5 GB (torch CPU) |
| **Fits?** | Yes (CPU, if the measured CPU RTF holds) | Yes (≈ LFM3's 3.3 GB slot) | Probably (measure) | Probably | Probably | Probably | Probably | Yes | Yes | Yes |

### 1b. Checked and ruled out (with the reason)

| Model | Arabic? | Why it is out | Source |
|---|---|---|---|
| **LFM3-Omni**, **KaniTTS Arabic** | yes | **Owner rule**: skip LiquidAI/LFM models. KaniTTS-400m-ar runs on an LFM backbone (`license: lfm1.0`) | [KaniTTS card](https://huggingface.co/nineninesix/kani-tts-400m-ar) |
| **Higgs TTS 3 (4B)** | yes (WER/CER < 5 tier) | 9.3 GB bf16 weights do not fit 8 GB. Research/non-commercial licence | [card](https://huggingface.co/bosonai/higgs-tts-3-4b) |
| **VoxCPM 2 (2B)** | yes (30 languages) | Apache-2.0 and best open Gulf Elo, but the vendor states **~8 GB VRAM**, and its own table gives Arabic WER 13.0–14.9. **Watch-list**: community GGUF ports (`llama.cpp-omni` Q8_0, `VoxCPM.cpp`) might bring it under 3.5 GB, which needs measuring | [card](https://huggingface.co/openbmb/VoxCPM2), [repo](https://github.com/OpenBMB/VoxCPM) |
| **Fish Audio S2 Pro (5B)** | Tier 2 | Too big for the card. Fish Audio Research Licence (non-commercial). Arena latency 91 s | [card](https://huggingface.co/fishaudio/s2-pro) |
| **Fish Speech S1-mini / OpenAudio** | yes | Retired in the Arena at 934 | Arena |
| **Voxtral TTS (4B)** | yes | ~8 GB bf16, CC BY-NC, only 3 Arena battles | [DataCamp](https://datacamp.com/blog/voxtral-tts) |
| **IndexTTS-2.5** (Aug 2026) | **yes** | **Watch-list, not shortlisted.** Its own table gives Arabic WER 13.6–14.9 (in-house set), but it is not in the Arena. Files total 5.5 GB (GPT, Qwen-0.6B emotion model, codec, s2mel) and **always needs a reference clip**. VRAM is unpublished. Licence: bilibili Model Use Licence, free unless above 100 M MAU / RMB 1 bn revenue | [repo](https://github.com/index-tts/index-tts) |
| **CosyVoice 3 (Fun-CosyVoice3)** | **no** (9 languages) | No Arabic | [README](https://github.com/FunAudioLLM/CosyVoice) |
| **Qwen3-TTS** | **no** (10 languages) | No Arabic. Community Arabic fine-tunes (KSA, Egyptian, Emirati) are unvetted | [README](https://github.com/QwenLM/Qwen3-TTS) |
| **Kokoro-82M** | **no** | No Arabic voice in `VOICES.md`. The community Arabic fine-tune is **Nabra-82M** (table 1a) | [VOICES.md](https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md) |
| **MeloTTS** | no | No Arabic | [README](https://github.com/myshell-ai/MeloTTS) |
| **Spark-TTS** | no (zh/en) | Base has no Arabic. The `IbrahimSalah/Arabic-TTS-Spark` fine-tune is retired in the Arena at 876 | [README](https://github.com/SparkAudio/Spark-TTS) |
| **Zonos v0.1** | no (en, ja, zh, fr, de) | No Arabic | [README](https://github.com/Zyphra/Zonos) |
| **Kyutai TTS** | no (en/fr) | No Arabic | [repo](https://github.com/kyutai-labs/delayed-streams-modeling) |
| **NeuTTS (Air / Nano)** | no (en, es, de, fr) | No Arabic | [repo](https://github.com/neuphonic/neutts) |
| **VibeVoice** | no | Realtime-0.5B experimental voices cover 9 languages (DE, FR, IT, JP, KR, NL, PL, PT, ES), none Arabic | [repo](https://github.com/microsoft/VibeVoice) |
| **Orpheus (multilingual research release)** | no | The README lists English models plus a multilingual research family. Arabic does not appear in the README | [repo](https://github.com/canopyai/Orpheus-TTS) |
| **Llasa-1B-Multilingual** | no | Training data is MLS + Emilia languages only, with no Arabic | [card](https://huggingface.co/HKUSTAudio/Llasa-1B-Multilingual) |
| **OuteTTS 1.0 1B** | yes | CC-BY-NC-SA + Llama licence, retired in the Arena at 845. A third-party mirror says the 0.6B has no Arabic (not confirmed on the official card) | [card](https://huggingface.co/OuteAI/Llama-OuteTTS-1.0-1B) |
| **ArTST / SpeechT5 ClArTTS** | yes (Classical, one male voice) | CC-BY-NC, lowest in the Arena (765). It claims MOS 4.11 on ClArTTS, but that is Classical/Qur'anic-style reading | [repo](https://github.com/mbzuai-nlp/ArTST) |
| **MOSS-TTS / MOSS-TTS Nano** | yes | Retired at 956 / 908; the full model needs an A100 | Arena |
| **Arabic F5-TTS v2** (IbrahimSalah) | yes | Retired at 966; Habibi (same backbone) supersedes it | Arena |
| **Sesame CSM-1B** | no | English conversational model; gated card, no Arabic listed | [card](https://huggingface.co/sesame/csm-1b) |
| **Lahgtna** (Chatterbox Egyptian) | Egyptian only | Retired at 849 / 819; dialect is not ours | Arena |

### 1c. Diacritizers (only needed if the winner wants tashkeel)

| Diacritizer | Licence | Runtime / cost | Notes |
|---|---|---|---|
| **CATT** ([abjadai/catt](https://github.com/abjadai/catt)) | Apache-2.0 (README badge; the Fasih card says MIT) | torch or **ONNX export** (`export_to_onnx.py`), CPU. Encoder-only is the fast variant and encoder-decoder the accurate one. Checkpoint size is not in the README (**measure**) | Built into Fasih and SILMA. Best fit for a CPU sidecar |
| **Mishkal** ([linuxscout/mishkal](https://github.com/linuxscout/mishkal)) | **GPL** | Pure Python, rule- and dictionary-based, no model | GPL is fine at home, but it is a copyleft dependency in our image |
| **Shakkala** ([Barqawiz/Shakkala](https://github.com/Barqawiz/Shakkala)) | MIT | TensorFlow 2.9 (heavy, old) | Reports "up to 95 %" accuracy; the TF dependency rules it out |
| **libtashkeel** (Piper's) | MIT | ONNX, CPU, small | Only relevant if Piper is kept as a fallback |

Numbers: Home Assistant replies contain digits (`23°`, `7:45`). Supertonic 3 claims it handles numbers itself. For the
others, `num2words` (already pinned in `tts/paradee/requirements.lock`) supports `ar`, but Arabic number gender
agreement is hard, as the Fasih card itself admits. Sentence 5 below tests exactly this.

---

## 2. Shortlist and first pick

| # | Candidate | Why it is on the list | Main risk |
|---|---|---|---|
| **1** | **Chatterbox Multilingual V3** (MIT) | **Best open-weight MSA score in the blind Arena (1087)**, ahead of Fasih (1086) and Higgs (1074). Permissive licence. About 3.5 GB of VRAM, the same slot LFM3 uses today. No diacritizer and no reference clip needed. Voice cloning is available later | Torch, so it needs a new GPU sidecar image (~5–7 GB). Speed on our card is unknown (the Arena's 27.9 s average on a T4 includes its queue). Gulf score is weak (991). Every output carries an inaudible Perth watermark |
| **2** | **Supertonic 3** (OpenRAIL-M) | **CPU, 0 VRAM, 415 MB, ONNX.** It drops straight into the existing Paradee pattern; ONNX Runtime is already in that image. Speaking Arabic would never need the GPU handover. Overall Arena score (1052) is on par with Chatterbox, and its Gulf score is better (1066). Ships 10 preset voices (5 F, 5 M) and handles numbers itself | MSA score 1042 trails Chatterbox. The GitHub repo is **archived**, so the weights are final and will get no fixes. CPU latency on the laptop is unmeasured. Output is 44.1 kHz (the app resamples) |
| **3** | **OmniVoice** (CC-BY-NC weights) | **The only local engine that names Sudanese (`apd`) and Gulf (`afb`, Najdi `ars`) as separate languages**, with 1,484 h of Standard Arabic. Voice design works without a clip (e.g. "female, Gulf accent"). Small 0.6B model; Arena 1051 | Non-commercial weights (fine at home). Vendor-reported Arabic WER of 17.9 is the worst in IndexTTS's table. Torch GPU sidecar. VRAM unpublished |

**Runner-up / reserve:** **Fasih TTS V1** has the second-best MSA score (1086), streaming (~675 ms to first audio) and CATT
built in. It is not shortlisted because it has a single male voice, a CPML non-commercial licence, and RTF 0.6 on a
2080 Ti, which is slower than LFM3. Swap it in for OmniVoice if the owner says dialect does not matter (Q4).

**Recommended first pick: Chatterbox Multilingual V3.** It has the strongest independent evidence on what we actually
speak (MSA replies), the cleanest licence, and a VRAM footprint that fits the slot LFM3 already uses, so the GPU
handover rules (`GpuShare.prepare_need`, 507/409 mapping) carry over unchanged. **Supertonic 3 is the cheap
second spike.** If the owner hears no clear difference between the two, Supertonic wins on cost: 0 VRAM, about 400 MB,
no new runtime, and no handover. That is why both go into the same listening round instead of one at a time.

---

## 3. Listening plan

### 3a. The ten test sentences (MSA)

Every engine gets the **plain** column. Engines that accept tashkeel (Supertonic 3, Chatterbox, Fasih/SILMA without
their built-in CATT, Piper) also get the **diacritized** column as a separate sample, so the test shows whether
diacritization is worth a CATT step. Sentence 5 also has a **digits** version, the raw form Home Assistant sends.

| # | Kind | Plain (what HA sends) | Diacritized |
|---|---|---|---|
| 1 | Weather | الطقس اليوم مشمس، ودرجة الحرارة الآن ثلاث وعشرون درجة مئوية. | الطَّقْسُ الْيَوْمَ مُشْمِسٌ، وَدَرَجَةُ الْحَرَارَةِ الْآنَ ثَلَاثٌ وَعِشْرُونَ دَرَجَةً مِئَوِيَّةً. |
| 2 | Lights on | تم تشغيل ضوء غرفة المعيشة. | تَمَّ تَشْغِيلُ ضَوْءِ غُرْفَةِ الْمَعِيشَةِ. |
| 3 | Lights off | أطفأت جميع الأضواء في الطابق العلوي. | أَطْفَأْتُ جَمِيعَ الْأَضْوَاءِ فِي الطَّابِقِ الْعُلْوِيِّ. |
| 4 | Timer | تم ضبط مؤقت لمدة خمس عشرة دقيقة. | تَمَّ ضَبْطُ مُؤَقِّتٍ لِمُدَّةِ خَمْسَ عَشْرَةَ دَقِيقَةً. |
| 5 | Time (digits) | الساعة الآن 7:45 مساءً، ولديك موعد عند الساعة 9. | — (digits go in as-is: tests the engine's or our normaliser) |
| 5w | Time (words) | الساعة الآن السابعة وخمس وأربعون دقيقة مساءً، ولديك موعد عند الساعة التاسعة. | السَّاعَةُ الْآنَ السَّابِعَةُ وَخَمْسٌ وَأَرْبَعُونَ دَقِيقَةً مَسَاءً، وَلَدَيْكَ مَوْعِدٌ عِنْدَ السَّاعَةِ التَّاسِعَةِ. |
| 6 | Numbers / money / date | تذكير: فاتورة الكهرباء مئتان وخمسة وأربعون ريالًا، وموعد السداد يوم الخامس عشر من نوفمبر. | تَذْكِيرٌ: فَاتُورَةُ الْكَهْرَبَاءِ مِئَتَانِ وَخَمْسَةٌ وَأَرْبَعُونَ رِيَالًا، وَمَوْعِدُ السَّدَادِ يَوْمَ الْخَامِسَ عَشَرَ مِنْ نُوفَمْبِرَ. |
| 7 | Names / places | اتصل أحمد من دبي، وتركت فاطمة رسالة صوتية لخالد في الخرطوم. | اِتَّصَلَ أَحْمَدُ مِنْ دُبَيّ، وَتَرَكَتْ فَاطِمَةُ رِسَالَةً صَوْتِيَّةً لِخَالِدٍ فِي الْخُرْطُومِ. |
| 8 | Security | الباب الأمامي مقفل، ونظام الإنذار مفعّل. | الْبَابُ الْأَمَامِيُّ مُقْفَلٌ، وَنِظَامُ الْإِنْذَارِ مُفَعَّلٌ. |
| 9 | Media (English word inside Arabic) | تم تشغيل قائمة Spotify على مكبر الصوت في المطبخ. | تَمَّ تَشْغِيلُ قَائِمَةِ Spotify عَلَى مُكَبِّرِ الصَّوْتِ فِي الْمَطْبَخِ. |
| 10 | Long reply | صباح الخير، اليوم الأحد، الجو غائم جزئيًا مع احتمال هطول أمطار خفيفة بعد الظهر، لذلك أغلقت نوافذ غرفة النوم وأجلت تشغيل الرشاشات في الحديقة إلى يوم الثلاثاء، وتذكر أن لديك اجتماعًا في العاشرة والنصف صباحًا. | صَبَاحُ الْخَيْرِ، الْيَوْمُ الْأَحَدُ، الْجَوُّ غَائِمٌ جُزْئِيًّا مَعَ احْتِمَالِ هُطُولِ أَمْطَارٍ خَفِيفَةٍ بَعْدَ الظُّهْرِ، لِذَلِكَ أَغْلَقْتُ نَوَافِذَ غُرْفَةِ النَّوْمِ وَأَجَّلْتُ تَشْغِيلَ الرَّشَّاشَاتِ فِي الْحَدِيقَةِ إِلَى يَوْمِ الثُّلَاثَاءِ، وَتَذَكَّرْ أَنَّ لَدَيْكَ اجْتِمَاعًا فِي الْعَاشِرَةِ وَالنِّصْفِ صَبَاحًا. |

**Optional dialect pair** (only for engines that claim the dialect: OmniVoice `apd`/`afb`, Habibi SAU/UAE; plain
text, since dialects have no standard tashkeel). Not scored against LFM3 unless the owner asks (Q4):

| # | Dialect | Text |
|---|---|---|
| D1 | Sudanese | النور في الصالة ولّع، والسخانة برّه شديدة الليلة. |
| D2 | Gulf | شغّلت لك المكيف في الصالة، والجو اليوم وايد حار. |

The diacritization above is the architect's. A native speaker (the owner) should glance over it once before the
run. Number agreement (1, 4, 6) and iʿrāb in 10 are the places where a wrong mark would mislead the test.

### 3b. How the samples are made (Docker only, live data untouched)

0. **Zero-download preview (optional, about 10 min):** the owner votes a few rounds in the
   [Arabic TTS Arena](https://huggingface.co/spaces/Navid-AI/Arabic-TTS-Arena) to hear Chatterbox V3, Supertonic 3,
   OmniVoice and Fasih on their sentences. It is a public web page; nothing of ours is sent anywhere.
1. **Owner approves the downloads** (Q2). Weights go into a **separate scratch volume** `tts-eval-models`, never the app's
   `tts-models` volume or `worker/cuda/models/tts`. Each repo is pinned to a 40-hex commit, and every file is checked against the Hub's
   sha256, the same rule as `worker/cuda/ttsmodels.py`. Fetching is the only step with network access.
2. **One throwaway eval image per runtime**, built under `qa/tts-eval/`, which is git-ignored like `qa/`. One image covers
   Supertonic and ONNX on CPU; another covers torch cu12 for Chatterbox/OmniVoice. Each is run with
   `docker run --rm --name tts-eval-<engine> --network none --gpus all -v tts-eval-models:/m:ro -v <scratch>/out:/out`.
   There are **no published ports and no `docker compose up` in `worker/cuda/`**, because the fixed `container_name` and `:9000` would collide with
   the live worker (CLAUDE.md). No app database, job store, history or vocabulary is mounted.
3. **The LFM3 baseline** runs from the **existing** weights with no new download. A one-off `docker run --rm` of the current worker image has a
   unique name, no published port, `worker/cuda/models/tts` mounted **read-only**, and the same seed 424242 the app uses
   (`tts_lfm3.SEED`). Voices are `ar_female` and `ar_male`. The live worker is not called, so no job or history row is written. Run
   it when the owner is not using voice and check free VRAM with `nvidia-smi` first, because the card is shared.
4. **Per sample, the run records** wall time, time to first audio (streaming engines), RTF, peak VRAM (`nvidia-smi
   --query-gpu=memory.used` sampled every 100 ms) or peak RSS for CPU engines, and output rate. The runner is a Python
   script inside the eval image.
5. **Normalise for fairness:** convert to 24 kHz mono s16, trim leading and trailing silence, and loudness-normalise to the same
   LUFS (ffmpeg `loudnorm`, inside the image). Nobody should prefer a sample just because it is louder.
6. **Objective intelligibility (free and local):** transcribe every sample with Whisper large-v3 in the same throwaway
   container style (not the live worker). Compute CER against the plain sentence after normalising (strip tashkeel,
   unify alef/ya/ta-marbuta, digits to words).
7. **Voices:** use each engine's stock voice, one female and one male where offered: Supertonic F1/M1 (the owner may
   pick others in the preview), Chatterbox default conditioning, OmniVoice `instruct` "female" / "male" with
   language `arb`. **No voice cloning** in this round, and never a third party's voice.

### 3c. Blind A/B protocol

- **Pairs:** for every sentence (10 plus 5w) and every shortlisted candidate, one pair **candidate vs LFM3**, same gender
  of voice. With 3 candidates that is 33 pairs. Engines that take tashkeel get their better variant, chosen by CER in step 6
  before the blind round, so the owner hears each engine at its best.
- **Randomised labels:** a script shuffles which side is A or B per pair and names files only `P07_A.wav` / `P07_B.wav`.
  The key (`key.json`) is written to a separate scratch folder. Its sha256 is printed **before** listening, so the key
  cannot be changed afterwards, and it is opened only after the scores are in. Pair order is shuffled too.
- **Listening:** a static page in a local container: two players, no engine names. The owner plays each side as
  often as he likes on the speaker HA actually uses (the kitchen or living-room speaker), not only headphones.
- **Per pair the owner scores:**
  - **Preference:** A / B / no difference.
  - **Naturalness** (1–5): does it sound like a person, with good rhythm and intonation?
  - **Pronunciation** (1–5): correct letters, vowels and iʿrāb, numbers read right, no foreign accent.
  - **Intelligibility** (1–5): would you understand it once, across the room?
- **Decision rule ("clearly better"):** a candidate replaces LFM3 only if all of these hold:
  1. It is **preferred in ≥ 8 of 11 pairs**.
  2. Its mean pronunciation score is at least LFM3's + 0.5, and its naturalness is not lower.
  3. **No sentence is unintelligible**: intelligibility ≥ 3, and CER ≤ 10 % on the best variant.
  4. It meets the latency gate: **sentence 2 (≈ 5 words) and sentence 1 (≈ 10 words) are spoken in ≤ 2 s total** on the laptop, measured in step 4.
  If two candidates pass, a final **candidate vs candidate** blind round on the same sentences decides.
- **After the reveal:** results (scores, CER, RTF, VRAM, image size) go into this file and into HANDOFF. The scratch volume
  and eval images are deleted, per the "clear test data after each stage" rule.

---

## Owner decisions (31 Oct 2026)
Owner: *"go with all recommendations"* — every question in §4 is answered with its recommendation: download all three
(Chatterbox Multilingual V3, Supertonic 3, OmniVoice; ~7 GB into a scratch volume deleted afterwards); non-commercial
weights OK for home use; standard Arabic decides (dialect lines played, not scored); Chatterbox first with Supertonic in
the same round (Supertonic wins on cost if they sound alike); diacritizer decided from the test; a GPU winner runs in its
own container; Chatterbox's watermark is fine; stock voices, no cloning. The owner (native speaker) checked the
ten sentences and their diacritization: "ok the sentences look fine" (31 Oct).

## 4. Questions for the owner (plain A/B, with a recommendation)

**Q1. May the test include models whose weights are "non-commercial only"?**
- **A, yes, home use only:** this adds OmniVoice, and Fasih as reserve. We use them at home and never sell anything, which those licences allow.
- **B, no, permissive licences only:** only Chatterbox (MIT) and Supertonic (OpenRAIL-M) remain.
- **Recommendation: A.** It is the only way to test Sudanese and Gulf. If one of them wins, it gets a licence note in the README.

**Q2. Which downloads may the listening test use?** Weights go into a separate scratch volume and are deleted afterwards.
- **A, all three:** Chatterbox V3 (about 3.3 GB), Supertonic 3 (0.4 GB) and OmniVoice (3.3 GB), about **7 GB** in total, plus two throwaway eval images.
- **B, two:** Chatterbox V3 and Supertonic 3, about 3.7 GB.
- **Recommendation: A.** It is the same effort for one more voice, and the only dialect-capable one.

**Q3. Which engine is tried first?**
- **A, Chatterbox V3:** the best blind MSA score among open models, and it fits LFM3's 3.5 GB slot. It needs a new torch image.
- **B, Supertonic 3:** cheapest. It runs on the CPU with no GPU, adds about 400 MB, and plugs into the existing Paradee container.
- **Recommendation: A for quality, but run both in the same listening round.** If they sound alike, take B because it is far cheaper to run.

**Q4. Should dialect count in the decision?**
- **A, MSA only:** Home Assistant writes its replies in MSA. The Sudanese and Gulf sentences are played for interest but not scored.
- **B, MSA plus Sudanese or Gulf must also pass:** the winner must also sound right in the dialect. Today only OmniVoice (and Habibi for Gulf) claims these.
- **Recommendation: A.** The replies are MSA text. Dialect would mean writing HA replies in dialect, which is a separate project.

**Q5. If the winner sounds better with tashkeel, should a diacritizer be added?**
- **A, CATT:** Apache, CPU or ONNX, about 0.1–0.3 s per sentence (to be measured). It goes in the same container and runs automatically before speech.
- **B, none:** plain text only. Accept occasional wrong vowels.
- **Recommendation: decide from the test.** Both versions are generated. Add CATT only if the diacritized samples clearly win.

**Q6. Where does a GPU winner run?**
- **A, its own GPU container:** a new image beside the worker, using the same GPU handover. The worker image stays 7.25 GB.
- **B, inside the CUDA worker:** one container, but adding PyTorch grows the worker image by about 4–6 GB.
- **Recommendation: A.** This keeps the worker image from doubling, which is one of the acceptance criteria.

**Q7. Is Chatterbox's built-in watermark acceptable?** Every clip carries an inaudible "AI-generated" mark (Perth) that survives MP3.
- **A, yes:** it is inaudible and our own home use.
- **B, no:** drop Chatterbox.
- **Recommendation: A.**

**Q8. Voices: stock voices or your own cloned voice?**
- **A, stock voices only:** Supertonic F1–F5/M1–M5, Chatterbox default, OmniVoice "female" or "male" by description.
- **B, also clone:** from a short clip you record yourself. Only Chatterbox and OmniVoice support this.
- **Recommendation: A for this test.** Cloning can come later once an engine is chosen.

---

## 5. Sample run (31 Oct)

The owner approved the downloads (Owner decisions above), and the listening-test samples are ready. This is a **throwaway spike**: it lives in
`qa/spikes/arabic-tts/`, which is git-ignored, and its README holds every command, pin and the teardown. Nothing went near the live worker, the live app or their
volumes. The weights sit in a scratch volume, `arabic-tts-eval-weights` (**9.3 GB**: the three candidates plus a scratch
copy of LFM3 Q8_0, all sha256-verified against the Hub; LFM3 also matches `worker/cuda/ttsmodels.py`). Only the
download had network access. Generation, ASR, scoring and the blind build all ran with `--network none`. `nvidia-smi` was checked
before each GPU run (242 MiB used of 8,188), and torch engines were capped at 4,096 MiB.

**What was generated.** Each engine got the 11 MSA lines from §3a (plain), the diacritized lines where it accepts
tashkeel, and the 2 dialect lines. The seed was 424242 and each engine used its stock voice. LFM3 ran on the worker image's own `llama-server` b11960
(commit `8642541`) with the worker's args and `/tts` payload, as `ar_female` and `ar_male` (see the voice note below).
Chatterbox V3 used `t3_mtl23ls_v3` with `s3gen.pt` and the stock `conds.pt` voice. The official loader and the V3 Space both use `s3gen.pt`,
not `s3gen_v3`. Supertonic 3 used voice F1 and the SDK defaults. OmniVoice used fp16 with voice design `instruct="female"`, `arb` for MSA and
`apd`/`afb` for the dialect lines.

| Engine | Native rate | Load | Line 2 (≈5 words) gen | Line 1 (≈10 words) gen | Line 10 gen / audio | RTF mean (range) | First audio | Peak VRAM (own process) | CPU | CER mean / max (plain) | WER mean | Lines with CER > 10 % |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **LFM3 Q8_0** `ar_female` (baseline) | 24 kHz | 2.8 s | 0.37 s | 1.04 s | 2.90 s / 16.8 s | 0.175 (0.172–0.180) | **0.032–0.056 s** (streamed) | 3,070 MiB | — | 12.0 % / 33.3 % | 18.9 % | 2, 4, 5, 6, 9 |
| LFM3 Q8_0 `ar_male` (baseline for the male-voiced candidate) | 24 kHz | — | 0.35 s | 0.94 s | 2.80 s / 16.3 s | 0.178 (0.172–0.190) | 0.031–0.052 s | 3,070 MiB | — | 12.3 % / 43.1 % | 22.0 % | 4, 5, 6, 7, 9 |
| **Chatterbox Multilingual V3** | 24 kHz | 10.4 s | 1.27 s | **2.61 s** | 7.24 s / 14.6 s | 0.483 (0.460–0.522) | none (no streaming) | 3,588 short / **4,022 long** | — | 4.2 % / 16.7 % | 13.1 % | 1, 5 |
| **Supertonic 3** | 44.1 kHz | 0.8 s | 1.08 s | 1.73 s | 3.59 s / 19.9 s | 0.275 (0.181–0.378) | none | **0** | ≈ 29 CPU-s per clip (≈ 16 of 20 threads busy), RSS 650 MB | 2.1 % / 15.7 % | 6.1 % | 6 |
| **OmniVoice** | 24 kHz | 5.3 s | 0.42 s | 0.63 s | 1.83 s / 17.2 s | **0.144** (0.107–0.196) | none | 2,296 short / 2,854 long | — | **2.0 %** / 20.5 % | **2.3 %** | 9 (Whisper spelt "Spotify" in Arabic) |

How to read it:
- **Gen** is the wall time from request to the full waveform, after one untimed warm-up. LFM3's first audio arrives in about 0.03 s because it streams, so its
  effective latency is far below its gen time. The other three return whole sentences only.
- **CER/WER** come from Whisper large-v3 (local snapshot, beam 5, `language=ar`), scored against the plain text. Before scoring, tashkeel is
  stripped and alef/ya/ta-marbuta unified, and the number phrases in these lines are mapped to digits on both sides, because Whisper writes
  "ثلاث وعشرون" as "23". CER ignores spaces. Line 5 (digits) is scored against both the digit and the spelled-out form, and the lower score counts.
  Whisper's own errors are part of every number (for example, line 9's "Spotify" counts as an error whenever Whisper writes it in Arabic script).
- **Diacritized vs plain:** mean CER over the 10 lines that have both, plain first: Chatterbox 2.9 % vs 4.4 %, Supertonic 2.0 % vs 5.1 %,
  OmniVoice 2.2 % vs 2.4 %. **Plain is as good or better for every engine**, so the blind set uses plain text throughout, and nothing here argues for a
  CATT step (Q5). The diacritized clips are kept outside the blind set.
- **Latency gate (§3c rule 4: lines 2 and 1 spoken within 2 s):** LFM3 passes (it streams), OmniVoice passes (0.42 / 0.63 s) and Supertonic passes
  (1.08 / 1.73 s, using most of the laptop's 20 CPU threads). **Chatterbox misses on line 1 (2.61 s)** because it has no streaming.
- **VRAM:** Chatterbox reaches 4.0 GB on the long reply, above LFM3's 3.07 GB slot, with its torch allocator capped at 4 GB. OmniVoice
  needs 2.3–2.9 GB and Supertonic needs none.
- **Dialect lines (CER, D1 Sudanese / D2 Gulf):** LFM3 7.9 / 2.7 %, Chatterbox 2.6 / 5.4 %, Supertonic 7.9 / 0.0 %, OmniVoice 2.6 / 0.0 %. These are not
  scored (Q4 = A).
- **Image sizes (throwaway, measured):** Supertonic 305 MB, Chatterbox 6.18 GB (torch 2.6 cu124), OmniVoice 7.79 GB (torch 2.8 cu128).

**Voice-gender note (a deviation, flagged).** §3c asks for same-gender pairs. Chatterbox ships one stock voice
(`conds.pt`), and its median pitch is **138 Hz, in the male range**. The other medians are LFM3 `ar_female` 219 Hz, Supertonic F1 182 Hz, OmniVoice "female" 232 Hz and
LFM3 `ar_male` 129 Hz. So the builder pairs every candidate with the LFM3 voice that matches its measured pitch (< 165 Hz counts as male), and Chatterbox
is heard against LFM3 `ar_male`. Both LFM3 voices score alike (CER 12.0 vs 12.3 %). If the owner prefers an all-female round,
Chatterbox would need a cloned voice, which Q8 rules out for this round.

**Blind set (§3c).** It has 33 pairs (11 MSA lines × 3 candidates, each against the gender-matched LFM3), with sides A/B and pair order shuffled
by seed 20261031. Every clip is converted to 24 kHz mono s16, its silence trimmed (40 dB, 80 ms kept), and loudness-normalised to −20 LUFS with a peak cap at
−1 dBFS (3 of 74 clips hit the cap). The two dialect lines are added from all four engines as voices W–Z, unscored. The listening page is
`qa/spikes/arabic-tts/out/blind/index.html`: a self-contained page with the audio next to it, play A/B, 1–5 naturalness, pronunciation and intelligibility per side,
a preference, autosave, and **Export answers (JSON)**. It contains no engine names. The answer key is in a separate folder,
`qa/spikes/arabic-tts/out/key/key.json`. Do not open it, `out/raw/` or the score files before the answers are exported.

**Answer key sha256 (recorded before anyone listens): `4338d2534eb7c9b5c1d24219eec9eb0322cb7ef04a1aa99ca9ccb4419dbc981f`**

Still open: the owner's native-speaker check of the diacritized lines (the blind set uses plain text, so it does not depend on it), then the
listening round itself. After the reveal, the results go here and into HANDOFF, and the scratch volume, the three images and `out/` are deleted
(README → Teardown).

---

## Sources

- Arabic TTS Arena: [Space](https://huggingface.co/spaces/Navid-AI/Arabic-TTS-Arena), [README](https://huggingface.co/spaces/Navid-AI/Arabic-TTS-Arena/blob/main/README.md), `leaderboard.json` (read 2026-10-31); [launch article](https://www.middleeastainews.com/p/saudi-ai-firm-launches-community); [audit summary](https://www.plushcap.com/content/huggingface/blog/huggingface-on-the-integrity-of-the-arabic-tts-arena-leaderboard)
- Chatterbox: [model card](https://huggingface.co/ResembleAI/chatterbox), [discussion #61](https://huggingface.co/ResembleAI/chatterbox/discussions/61), [NVIDIA ACE model card (VRAM)](https://docs.nvidia.com/ace-for-games/chatterbox-tts/nvigi-chatterbox-model-card.html), [GGUF port](https://huggingface.co/hans00/Chatterbox-Multilingual-TTS-GGUF), [ONNX port](https://huggingface.co/hugbos/chatterbox-multilingual-ONNX-v2)
- Supertonic 3: [model card](https://huggingface.co/Supertone/supertonic-3), [repo](https://github.com/supertone-inc/supertonic)
- OmniVoice: [model card](https://huggingface.co/k2-fsa/OmniVoice), [repo](https://github.com/k2-fsa/OmniVoice), [languages.md](https://github.com/k2-fsa/OmniVoice/blob/master/docs/languages.md)
- Fasih TTS V1: [model card](https://huggingface.co/NightPrince/Fasih-TTS-V1)
- Habibi: [repo](https://github.com/SWivid/Habibi-TTS), [model card](https://huggingface.co/SWivid/Habibi-TTS/blob/main/README.md), [paper arXiv 2601.13802](https://arxiv.org/html/2601.13802v2)
- SILMA TTS: [blog](https://huggingface.co/blog/silma-ai/opensource-arabic-english-text-to-speech-model), [model card](https://huggingface.co/silma-ai/silma-tts)
- Nabra-82M: [model card](https://huggingface.co/oddadmix/Nabra-82M-v0.1)
- XTTS-v2: [model card](https://huggingface.co/coqui/XTTS-v2)
- Piper: [voices](https://huggingface.co/rhasspy/piper-voices) (`ar/ar_JO/kareem/{low,medium}`)
- MMS-TTS-ara: [model card](https://huggingface.co/facebook/mms-tts-ara); ArVoice VITS finding: [arXiv 2505.20506](https://arxiv.org/pdf/2505.20506)
- VoxCPM 2: [model card](https://huggingface.co/openbmb/VoxCPM2), [repo](https://github.com/OpenBMB/VoxCPM)
- IndexTTS-2.5: [repo / eval tables / licence](https://github.com/index-tts/index-tts)
- Higgs TTS 3: [model card](https://huggingface.co/bosonai/higgs-tts-3-4b); Fish S2 Pro: [model card](https://huggingface.co/fishaudio/s2-pro); Voxtral TTS: [DataCamp](https://datacamp.com/blog/voxtral-tts)
- F5-TTS speed/licence: [repo](https://github.com/SWivid/F5-TTS)
- Diacritizers: [CATT](https://github.com/abjadai/catt), [Mishkal](https://github.com/linuxscout/mishkal), [Shakkala](https://github.com/Barqawiz/Shakkala)

## 6. Owner's blind result (31 Oct 2026)
Answers exported by the owner (`arabic-tts-blind-2026-10-31`, key sha256 `4338d253…` matches §5), scored against the key.
Per candidate, 11 MSA pairs vs LFM3 (same-pitch voice); scores are 1–5 means (the owner gave one score per clip, so
naturalness = pronunciation = intelligibility):

| Engine | Wins / losses / ties | Candidate mean | LFM3 mean | Clips scored 1 (unintelligible) | Gate (≥8 wins, +0.5, none unintelligible, ≤2 s) |
|---|---|---|---|---|---|
| Supertonic 3 (CPU) | **8 / 2 / 1** | **3.64** | 1.91 | sentence 5 (time **as digits**) | wins + score pass; fails only on raw digits |
| OmniVoice (GPU) | **8 / 2 / 1** | **3.64** | 1.82 | sentences 2, 3, 10 | wins + score pass; 3 unintelligible clips |
| Chatterbox V3 (GPU) | 5 / 4 / 2 | 3.09 | 2.64 | sentences 5, 10 | **fails** (wins, latency 2.61 s) |

Dialect lines (not scored): the owner picked **OmniVoice** as best for both Sudanese (D1) and Gulf (D2).

Reading: Supertonic and OmniVoice both clearly beat LFM3 and tie with each other. Supertonic's only failure is the raw
digits line ("7:45", "9"), which an Arabic number-to-words step before synthesis fixes (sentence 5w, the same time in
words, was not failed); OmniVoice failed three ordinary sentences. Per §2 ("if they sound alike, Supertonic wins on
cost") the recommendation is **Supertonic 3 + a number normaliser**, with OmniVoice as the dialect option.

**Owner decision (31 Oct): A — Supertonic 3 + an Arabic number-to-words step** replaces LFM3 for Speak AR. OmniVoice stays the
later option for dialect (e.g. a Sudanese listener). Next: architect plan for the build (Paradee CPU container), then QA/review.

## 7. Build plan — Supertonic 3 as Speak AR (architect, 31 Oct; owner questions pending)
- **Where:** inside the existing Paradee CPU companion (`tts-paradee`): `supertonic==1.3.1` (pure Python, uses the
  companion's pinned onnxruntime 1.31.1 / numpy), image +~0.3 MB; weights (401 MB, 18 files, pinned
  `Supertone/supertonic-3@724fb5ab…`) in the `tts-models` volume via the app's pinned downloader, only on Download.
- **Thread caps (mandatory):** 2 intra threads, inter 1, spinning off → s02 0.55 s, s01 1.03 s, s10 3.05 s, 2 CPU-s
  (vs 27.5 CPU-s uncapped). English stays 56–90 ms while Arabic synthesises. Companion `mem_limit` 1536m → 2560m, `cpus: 4`.
- **Companion details:** own semaphore; per-call seed 424242; 44.1 → 24 kHz numpy resample (app contract unchanged);
  drop unsupported characters; 8 steps, speed 1.05; `onnxruntime.disable_telemetry_events()`.
- **Number normaliser:** our own `app/src/whisper_app/ar_numbers.py` (num2words' Arabic is wrong: no feminine forms,
  USD/AED both "ريالاً"). Runs in the app before sentence splitting for every Arabic engine: digits, times (12-h +
  period word), dates, money (noun agrees with count), gender agreement via a small lexicon, %, °, decimals, long
  digit strings read digit by digit. Golden tests from the eval sentences' digit twins.
- **Wiring:** registry `supertonic-3` (ar, CPU), voices `ar_female`=F1 / `ar_male`=M?; preset `speak_ar` → supertonic;
  one-time migration of lfm3/ar listeners (10201) to supertonic, kept off; LFM3 becomes English-only; no GPU handover
  for Arabic; the Mac gets Arabic too (aarch64 wheels). Console = copy/data changes within #65/#60b.
- **Stages:** S1 normaliser (app) → S2 Supertonic in the companion → S3 engine/registry/listeners/API + console copy →
  S4 live rollout + Home Assistant check (owner OK) → S5 optional: retire LFM3 from the console.
- Benchmark scripts (not committed): the session scratchpad `st/`. Eval scratch deleted 31 Oct (owner).

**Owner answers to the build plan (31 Oct):**
1. LFM3: **B — retire it from the console** (stage S5 is in scope: engine, preset, registry row, #65a English card and
   `GpuShare.prepare_need` go; the worker's `/tts/*` routes stay; English reverts to the approved #60a single-engine form).
2. Arabic voices: **Female only for now** (F1, the voice the owner tested); a male voice can be added later.
3. Design review: **A** — console changes are covered by #65/#60b (wording/data only); before/after captures in the stage report.
4. Numbers: **A** — formal MSA ("ثلاث وعشرون"، "مئتان").
5. 24-hour times: **A** (owner changed B → A, 31 Oct) — read as 12-hour plus the period word, e.g. "19:45" →
   "السابعة وخمس وأربعون دقيقة مساءً".
6. Speak AR on 10201: **A** — migrated to Supertonic automatically, kept off until the owner turns it on.
7. **A** — QA downloads Supertonic once (401 MB, pinned) into a throwaway volume to prove the Download path first.

**Owner, 31 Oct (later): add OmniVoice as a second Arabic voice to choose from.** Supertonic 3 stays the default Arabic
engine (CPU); OmniVoice (GPU, ~2.3–2.9 GB VRAM, ~7.8 GB image, non-commercial weights OK for home use, best for Sudanese/Gulf
dialect in the blind test) is an optional engine per listener, downloaded only when chosen. Consequences: Arabic gets an
engine choice → needs a mockup (#67) before building that UI; OmniVoice uses the GPU handover (`prepare_need` stays for it
even after LFM3 is retired); where it runs (own GPU container vs worker child) is for the architect. Built after the
Supertonic stages S1–S5.

**Owner, 31 Oct (final): OmniVoice is dropped and PARKED for the future.** After seeing the cost (PyTorch-only; a separate
~4–5 GB slim-PyTorch GPU image, or +3–5 GB in the worker), the owner chose not to build it now. Supertonic 3 is the only
Arabic engine; no #67 mockup, no ONNX experiment. Revisit only if a dialect voice is needed later (or an ONNX/GGUF
OmniVoice appears). The blind-test result above stays as the reference.
