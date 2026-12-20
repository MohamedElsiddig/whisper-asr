# P11 S0-L — Parakeet spike image (throwaway; never deployed, never published).
#
# Stage: docs/plans/LAPTOP-GUIDE.md §L1, plan docs/plans/PARAKEET-PLAN.md §2.3-2.5, §3.3 "Image-size rules".
# Build target: the CUDA worker image, unchanged, so the measurement is against the real base.
#
# Three explicit targets — always build with `--target`, and measure cpu/gpu only:
#
#   cpu    int8 on the CPU EP. The plain `onnxruntime` wheel already in the base *is* the CPU
#          path, so nothing CUDA is installed here. Expected decision-4 winner (0 VRAM, no swap
#          with Large-v3).
#   gpu    fp32 on the CUDA EP: `onnxruntime-gpu` (which ships the CPU EP too, so the plain wheel
#          is removed first — one onnxruntime package, no stale dist-info).
#   clips  `cpu` + ffmpeg, used only by clips.sh to cut the measurement WAVs, so ffmpeg can never
#          move either measured image's size.
#
# The untargeted build is `clips` (Docker's default is always the last stage). Do not measure it:
# `docker build --target cpu` and `docker build --target gpu`.
#
# Size rules (owner 29 Oct; §3.3): `--no-cache-dir --no-deps` with explicit pins into the existing
# venv (numpy is already there — no torch, no NeMo, no extras), one layer per wheel set, **never a
# second CUDA runtime**, and no weights baked in: Parakeet's int8/fp32 files and the Silero VAD go
# into HF_HOME=/models at run time, like every other model on this worker.
# Targets: cpu ≤ +150 MB, gpu ≤ +400 MB over the 6.12 GB base. Over that → stop and ask.
# gpu measured **+884,651,435 B (+844 MiB)** with cuFFT+cuRAND — owner-approved (decision 15 band,
# "Do A"); see the gpu stage below.
#
# Phases (`spike.py`; `--phase` is repeatable, `all` is the default):
#   env · download · int8-cpu · fp32-cuda · int8-cuda · long-vad
# The documented CPU-only measurement on this image (no GPU, the decision-4 half) is these exact
# phases:
#   docker run --rm --entrypoint /usr/src/.venv/bin/python3 \
#     -v ~/parakeet-spike/models:/models -v ~/parakeet-spike/clips:/clips:ro \
#     -e HF_HOME=/models parakeet-spike:cpu /spike/spike.py --clips /clips --models /models \
#       --phase env --phase download --phase int8-cpu
# The CUDA half (`gpu` target) is the same command **plus `--gpus all`** — without it the CUDA EP
# cannot initialise and `--phase env` reports `cuda_ep_available: false`:
#   docker run --rm --gpus all --entrypoint /usr/src/.venv/bin/python3 \
#     -v ~/parakeet-spike/models:/models -v ~/parakeet-spike/clips:/clips:ro \
#     -e HF_HOME=/models parakeet-spike:gpu /spike/spike.py --clips /clips --models /models \
#       --phase env --phase download --phase fp32-cuda --phase int8-cuda --phase long-vad
# NEVER publish a port from this image: no `-p`, and never `-P`. The base image's
# `EXPOSE 9000/tcp 10300/tcp` is inherited and cannot be removed, so `-P` would bind both and
# collide with the live worker. The spike needs no inbound port at all.
# `--phase all` is safe on this CPU-only image as well: it runs the CPU phases, reports the CUDA
# phases under `skipped` (`cuda_ep_unavailable`) and still exits 0, so the CPU half never needs a
# GPU window (QA finding F3). A later CUDA phase dropped because an earlier one failed is listed
# as `prior_phase_failed`. `long-vad` needs clip-04 (900 s); in an `all` run a missing clip-04
# is not an error — it prints `"long": {"skipped": "no_clip"}` and exits 0 — while `--phase
# long-vad` on its own is a precondition and exits 2. `--skip-long` drops the 900 s run on purpose.
# `download` fetches only the file sets the requested phases will load (int8 for
# int8-cpu/int8-cuda/long-vad, fp32 for fp32-cuda/long-vad) plus the ~2.3 MB Silero VAD, so a
# CPU-only run never pulls the 2.5 GB fp32 weights (QA findings F4, F5).
#
# READ THIS BEFORE READING A NUMBER (QA finding F2): onnx-asr's Parakeet transducer decoding
# returns an EMPTY transcript (0 characters, no exception, no warning) on most non-VAD inputs of
# ~4 s and longer — measured 2026-10-29: 3 s → 28 chars, 4 s → 0, 5 s → 35, 6/7/8/9/10 s → 0, on
# int8-CPU and on fp32-CUDA; the same 10 s clip through Silero VAD gives 47 chars. Every run
# reports `vad_enabled`, and any no-VAD run of 5 s or more is tagged `"reliability":
# "no_vad_unreliable"`. L1's decision-4 numbers and S1a must always run with VAD; a zero-character
# result is a known ORT/onnx-asr decoding failure, never evidence of silence.

FROM whisper-asr-api:local AS cpu

# The base image (whisper-asr-api:local) carries ENTRYPOINT ["/usr/src/.venv/bin/python3",
# "/work/server.py"]. Inherited, `docker run <spike image> python3 /spike/spike.py …` starts the
# worker server and silently ignores the spike (found 2026-10-29: a 10-minute run, empty /models,
# a "healthy" server inside the spike container). Clear it here so every stage runs the explicit
# command; the live worker image is untouched.
ENTRYPOINT []
CMD []

ENV PATH=/usr/src/.venv/bin:$PATH

# The base ships onnx-asr 0.11.0 (with onnxruntime 1.30.0, pysilero-vad, huggingface_hub, numpy,
# av); only onnx-asr itself changes. `--no-deps`: nothing else is needed, and nothing else may
# arrive by accident.
RUN /usr/src/.venv/bin/pip install --no-cache-dir --no-deps onnx-asr==0.12.0

COPY spike.py /spike/spike.py
COPY clips.sh /spike/clips.sh
RUN chmod 0755 /spike/clips.sh

FROM cpu AS gpu

# One onnxruntime package only. Remove the CPU wheel's files *and* its dist-info before the GPU
# wheel lands, so no half-CPU/half-GPU install can be measured.
RUN /usr/src/.venv/bin/pip uninstall -y onnxruntime

# The CUDA build must sit on the base's existing CUDA 12 libraries — cuBLAS 12.9.2.10, cuDNN
# 9.27.0.42, cuda-runtime 12.9.79 (LD_LIBRARY_PATH is already set in the base). 1.22.0 is the
# documented CUDA 12 / cuDNN 9 build.
# Fallback order if 1.22.0 does not link cleanly: 1.22.0 → 1.23.2 → 1.26.0 → 1.30.0.
#   (onnx-asr 0.12.0's own metadata excludes 1.24.1, 1.25.* and 1.26.0, so 1.26.0 is the fallback
#   of last resort before 1.30.0 and deserves a note in the results.)
# HARD RULE: never 1.27+ if the wheel links libcudart.so.13 — that is a CUDA 13 build and a
# duplicate CUDA runtime in one process. Stop and ask instead. Verify with readelf/ldd (L1 step 3).
# onnx-asr is already at 0.12.0 from the cpu stage; pip sees it satisfied and installs only ORT.
RUN /usr/src/.venv/bin/pip install --no-cache-dir --no-deps \
      onnx-asr==0.12.0 onnxruntime-gpu==1.22.0

# Owner decision 2026-10-29 ("Do A"): the base already ships cuBLAS 12.9 / cuDNN 9 / cudart 12.9
# **and NVRTC 12.9.86**, but it ships neither cuFFT nor cuRAND — and ORT 1.22.0's CUDA provider
# links all three (measured `cuda_ep_available:false, missing_libcurand.so.10` before they were
# added). Pin only cuFFT + cuRAND: installing nvidia-cuda-nvrtc-cu12 is a no-op (pip sees 12.9.86
# satisfied and adds 0 B). NVRTC is installed, but the base's LD_LIBRARY_PATH lists only
# cuda_runtime/cublas/cudnn/nccl — not cuda_nvrtc — so the ENV below still adds its `lib`
# directory; that adds no bytes.
# They are same-generation cu12 runtime components, not a second CUDA runtime. Measured cost:
# cuFFT + cuRAND ≈ 402 MB unpacked, and the gpu image is +884,655,200 B (+844 MiB / +884 MB) over
# the 6,123,582,644 B base (the same wheels measured +884,651,435 B before the last spike.py edit;
# only the copied sources differ) — inside the owner's decision-15 band (+0.6–1.0 GB), above
# §3.3's +400 MB, which the owner explicitly approved. A child image cannot hand that base wheel
# back: `pip uninstall -y onnxruntime` above leaves the CPU wheel's bytes in place (Docker layers
# only ever grow), so the ≈ +398 MB deployment figure is reachable only by choosing the wheel at
# base build time. Do not extend this list without asking.
RUN /usr/src/.venv/bin/pip install --no-cache-dir --no-deps \
      nvidia-cufft-cu12==11.3.3.83 nvidia-curand-cu12==10.3.9.90

ENV LD_LIBRARY_PATH=/usr/src/.venv/lib/python3.11/site-packages/nvidia/cufft/lib:/usr/src/.venv/lib/python3.11/site-packages/nvidia/curand/lib:/usr/src/.venv/lib/python3.11/site-packages/nvidia/cuda_nvrtc/lib:$LD_LIBRARY_PATH

FROM cpu AS clips

# ffmpeg for clips.sh only. Never in cpu/gpu: it must not appear in the measured size.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# The base image (whisper-asr-api:local) carries ENTRYPOINT ["/usr/src/.venv/bin/python3",
# "/work/server.py"]. Inheriting it means `docker run <image> python3 /spike/spike.py …`
# starts the worker server and silently ignores the spike (found 2026-10-29: a 10-minute run
# with an empty /models). Clear it in every stage so the command is explicit.
ENTRYPOINT []
CMD []
