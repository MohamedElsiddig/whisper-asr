# L1c — LFM3-Audio (LiquidAI 2B) on mainline llama.cpp

Throwaway spike. Answers one question: **can LFM3-Audio be our local ASR/TTS/voice-assistant model on the
CUDA box, and which of the three owner options deserves a build?**

Verdict and all numbers: [`results.md`](results.md).
**GO: local TTS for HA replies (Arabic included). PARK: Wyoming STT engine, local voice assistant.**

## What this spike established

- **English ASR is excellent** — 0–7 % WER vs `large-v3`, 13–22× realtime, 0.16–0.44 s per clip.
- **Arabic ASR is broken** — 233 % (Q8_0) / 267 % (F16) WER; Arabic script but unrelated words. Model, not quant.
- **Arabic TTS is good** — intelligible to an independent ASR (11–44 % round-trip WER), correct script.
- **`-rea off` does not disable this model's thinking** for audio chat turns; the chat shape is unusable for ASR.
- **Fits in 8 GB** beside `large-v3` (~900 MiB spare, even both active) and beside qwen3.8-4b (~820 MiB).
- **Realtime works on one long-lived socket** (0.22 s/turn) but costs ~31 s/turn after a reconnect and hung once.

## Rules this spike ran under (owner)

- `server-cuda-b11960` only — **no full-cuda pull**.
- **Never Q4.** Q8_0 from LM Studio's folder first (mounted `:ro`, never moved or modified); the official
  **F16 GGUF** downloaded into the spike folder **only** for the Arabic re-test (3.47 GB).
- One container at a time; no `--network host`; only `127.0.0.1:10480` published.
- Clips and generated WAVs live outside the repo (`~/lfm3-spike/`, `~/lfm3-tts-out/`).
- Container **and** image removed at the end; GPU back to 185 MiB, LM Studio 0 loaded, app/worker untouched.

## Files

| file | purpose |
|---|---|
| `run-server.sh` | start **one** llama-server (ctx arg, weights via `MODEL_DIR`/`MODEL_FILE`/`MMPROJ_*`) |
| `ref-snapshot.sh` | reference transcripts from the live worker's `large-v3` → `~/lfm3-spike/ref/` |
| `asr.sh` | both ASR request shapes, cold + warm ×N → `~/lfm3-spike/out/asr.jsonl` |
| `wer.py` | latency p50/p95 and WER-ish vs the reference (numbers only, `--text` to inspect) |
| `tts.sh` | `/tts` EN/AR × male/female, RTF, streamed TTFB, md5 → `~/lfm3-tts-out/` |
| `realtime.py` | stdlib WebSocket client: `HassTurnOn` tool, event sequence, latencies |
| `vram.sh` | sample `nvidia-smi` around any command → peak MiB |

## Reproduce

```sh
# 0. clips: 16 kHz mono WAVs
#    ~/lfm3-spike/clips/{clip-01,clip-02,clip-03,clip-ar,clip-silence}.wav

# 1. reference (loads large-v3 in the worker, then unloads it)
./ref-snapshot.sh

# 2. ASR, both shapes
./run-server.sh 8192
./asr.sh 5
./wer.py

# 3. TTS (WAVs land in ~/lfm3-tts-out)
RESET=1 ./tts.sh

# 4. realtime
./realtime.py ~/lfm3-spike/clips/clip-02.wav 5

# 5. VRAM for any phase
./vram.sh label -- some-command

# 6. F16 comparison (Arabic)
MODEL_DIR=$HOME/lfm3-spike/models MODEL_FILE=LFM3-Audio-2B-F16.gguf \
  MMPROJ_DIR=$HOME/.lmstudio/models/LiquidAI/LFM3-Audio-2B-GGUF ./run-server.sh 8192
```

Teardown: `docker rm -f lfm3-llamacpp-spike` then
`docker image rm ghcr.io/ggml-org/llama.cpp:server-cuda-b11960`.

## Notes / gotchas

- The chat template has **no `enable_thinking` switch**; `-rea off` and `reasoning_effort:"none"` are both
  ignored on audio turns. Use `/v1/audio/transcriptions`.
- Streaming WAV responses carry a bogus `nFrames` — derive duration from bytes (24 kHz, 16-bit, mono).
- Unknown `voice` values **fall back silently** to the default voice (HTTP 200).
- `-c 8192 → 20480` costs only ~156 MiB, so a large context is nearly free.
- Realtime `n_slots = 1`: a client that does not close cleanly can hold the slot and stall the next turn.
- LM Studio needs `~/.lmstudio/.internal/temp` to exist or **every** model load fails with `ENOENT … mkdtemp`.
