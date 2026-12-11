# Build context: repository root (docker-compose.yml sets it).
# No BuildKit-only features: the Linux laptop's Docker has no buildx, so `RUN --mount=type=cache`
# and the `# syntax=` directive were removed (P7, 2026-10-22). Builds are a little slower; nothing
# else changes. Do not reintroduce them without checking `docker compose build` on the laptop.

# ---- web UI (tolerates a missing web/package.json: serves a placeholder) ----
# Pinned: Node.js security release 2026-10-21 (CVE-2026-111497, -106069, -105483, -105482). Bump deliberately.
FROM node:22.23.4-slim AS web
WORKDIR /web
# `web*` matches nothing until the frontend exists; app/.keep keeps the COPY valid either way.
COPY app/.keep web* /web/
# SKIP_WEB=1 (e.g. `SKIP_WEB=1 make up`) builds the API image with the placeholder page instead.
ARG SKIP_WEB=0
RUN if [ -f package.json ] && [ "$SKIP_WEB" != 1 ]; then \
      if [ -f package-lock.json ]; then npm ci; else npm install; fi && npm run build; \
    else mkdir -p dist; fi

# ---- runtime ----
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src
# ffmpeg: decode any input to PCM. chromium: HTML -> PDF. Noto: Arabic + Latin coverage in PDFs.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg chromium fonts-noto-core fonts-noto-ui-core tzdata ca-certificates \
 && rm -rf /var/lib/apt/lists/*
# BUG-13: the app writes ~/Downloads/whisper-asr (bind-mounted at /output), which on Linux must belong to the logged-in
# user, never root. `make init` writes APP_UID / APP_GID (= `id -u` / `id -g`) into .env on Linux and compose passes them
# here, so the app user IS the host user. Mac (Docker Desktop hides ownership) keeps the default 1000.
ARG APP_UID=1000
ARG APP_GID=1000
# Runs as the host user at runtime too (compose `user:`), so a pulled APP_IMAGE works. An id that already exists in the
# image (gid 100 `users`, uid 65534 `nobody`) is reused, never an error: the numeric ids are what matter.
RUN { getent group "$APP_GID" >/dev/null || groupadd --gid "$APP_GID" app; } \
 && useradd --non-unique --uid "$APP_UID" --gid "$APP_GID" --create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY app/requirements.txt app/requirements-test.txt ./
RUN pip install -r requirements.txt -r requirements-test.txt
# P3.8 S7: bake the meaning-search embedding model into the image, so a running container never downloads one
# (the console promises "nothing leaves this machine"). This is the only build step that needs the network
# beyond pip and it adds ~240 MB (model + tokenizer + ONNX graph) plus onnxruntime (~60 MB) to the image.
# `SKIP_EMBED_MODEL=1` builds without it: meaning search then reports an error in the console and word search is
# unaffected (used for a network-free build).
ARG SKIP_EMBED_MODEL=0
ENV FASTEMBED_CACHE_PATH=/models/fastembed
RUN if [ "$SKIP_EMBED_MODEL" != 1 ]; then \
      python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/models/fastembed')" \
      && chown -R "$APP_UID:$APP_GID" /models; \
    else mkdir -p /models/fastembed && chown -R "$APP_UID:$APP_GID" /models; fi
# After the download: the cache is complete, so Hugging Face access is refused from here on (a missing or half
# written model fails loudly at load instead of quietly pulling ~240 MB while the owner is searching).
ENV HF_HUB_OFFLINE=1
# P4: bake the speaker models (pyannote segmentation-3.0 MIT + ONE embedder) so a running container never downloads any.
# SPEAKER_EMBEDDER=wespeaker-r34 is the one-line switch (the engine reads the same env). `SKIP_SPEAKER_MODELS=1` builds
# without them: the speaker step then answers 409 `no_engine`. ~6 MB + 40 MB (TitaNet-S) or 26 MB (WeSpeaker).
ARG SKIP_SPEAKER_MODELS=0
ARG SPEAKER_EMBEDDER=titanet-s
ENV SPEAKER_EMBEDDER=$SPEAKER_EMBEDDER
# Each file is checked against a pinned sha256 (a moved or tampered release asset fails the build). The tag
# "speaker-recongition-models" is upstream's own spelling; do not "fix" it. curl + bzip2 are installed for this step only.
RUN if [ "$SKIP_SPEAKER_MODELS" != 1 ]; then \
      GH=https://github.com/k2-fsa/sherpa-onnx/releases/download \
      && case "$SPEAKER_EMBEDDER" in \
           titanet-s) EMB=nemo_en_titanet_small.onnx; EMB_SHA=ad4a1802485d8b34c722d2a9d04249662f2ece5d28a7a039063ca22f515a789e ;; \
           wespeaker-r34) EMB=wespeaker_en_voxceleb_resnet34.onnx; EMB_SHA=5ef208a9da1453335308a6b6f4e6dfbd7e183a38b604de0a57664f45d257fe94 ;; \
           *) echo "unknown SPEAKER_EMBEDDER" >&2; exit 1 ;; esac \
      && apt-get update && apt-get install -y --no-install-recommends curl bzip2 \
      && mkdir -p /models/speakers /tmp/seg \
      && curl -fsSL --retry 3 -o /tmp/seg.tar.bz2 "$GH/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" \
      && curl -fsSL --retry 3 -o "/models/speakers/$SPEAKER_EMBEDDER.onnx" "$GH/speaker-recongition-models/$EMB" \
      && echo "24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488  /tmp/seg.tar.bz2" | sha256sum -c - \
      && echo "$EMB_SHA  /models/speakers/$SPEAKER_EMBEDDER.onnx" | sha256sum -c - \
      && tar -xjf /tmp/seg.tar.bz2 -C /tmp/seg \
      && mv /tmp/seg/sherpa-onnx-pyannote-segmentation-3-0/model.onnx /models/speakers/segmentation.onnx \
      && rm -rf /tmp/seg /tmp/seg.tar.bz2 \
      && apt-get purge -y curl bzip2 && rm -rf /var/lib/apt/lists/* \
      && chown -R "$APP_UID:$APP_GID" /models/speakers; \
    fi
COPY THIRD_PARTY_MODELS.md /models/speakers/THIRD_PARTY_MODELS.md
COPY app/pyproject.toml ./
COPY app/src ./src
COPY app/tests ./tests
# #50 S1: the agent script the wizard's one-liner fetches (GET /api/worker/install.sh).
COPY worker/agent ./agent
# #50 S3: what a Mac without a worker installs (GET /api/worker/bundle.tar.gz) — the same files, one source each.
COPY worker/worker.py worker/paired_tokens.py worker/supervisor.sh worker/setup.sh worker/run-worker.sh \
     worker/parakeet-requirements.txt ./worker-bundle/worker/
COPY worker/cuda/idletimers.py ./worker-bundle/worker/cuda/
# P10 MW2: the Wyoming publish override, so the test suite can check it (not read at runtime).
COPY deploy/compose.wyoming.yml ./deploy/compose.wyoming.yml
# Item 6: the shared client vectors and the TLS script, so the test suite can check them (not read at runtime).
COPY dictate/testdata/tls_pins.json dictate/testdata/server_url_policy.json dictate/testdata/notes.json dictate/testdata/calendar_graph.json dictate/testdata/calendar_google.json ./dictate/testdata/
COPY scripts/tls.sh ./scripts/tls.sh
COPY --from=web /web/dist ./static
# Stage MT: /tts-models = the voice-model volume (owned by the app user, so a fresh named volume is writable)
RUN mkdir -p /data /output /tts-models && chown "$APP_UID:$APP_GID" /data /output /tts-models
# Item 6: last, so a compose edit invalidates nothing above (the test suite reads it; not used at runtime).
COPY docker-compose.yml ./docker-compose.yml
USER app
# 9000 the app; 10310-10319 the default Wyoming range (published only by deploy/compose.wyoming.yml)
EXPOSE 9000 10310-10319
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9000/v1/models', timeout=3)"
CMD ["uvicorn", "whisper_app.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "9000", "--timeout-graceful-shutdown", "10"]
