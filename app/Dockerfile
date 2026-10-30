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
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin app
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
      && chown -R app:app /models; \
    else mkdir -p /models/fastembed && chown -R app:app /models; fi
# After the download: the cache is complete, so Hugging Face access is refused from here on (a missing or half
# written model fails loudly at load instead of quietly pulling ~240 MB while the owner is searching).
ENV HF_HUB_OFFLINE=1
COPY app/pyproject.toml ./
COPY app/src ./src
COPY app/tests ./tests
# #50 S1: the agent script the wizard's one-liner fetches (GET /api/worker/install.sh).
COPY worker/agent ./agent
# P10 MW2: the Wyoming publish override, so the test suite can check it (not read at runtime).
COPY deploy/compose.wyoming.yml ./deploy/compose.wyoming.yml
COPY --from=web /web/dist ./static
# Stage MT: /tts-models = the voice-model volume (owned by the app user, so a fresh named volume is writable)
RUN mkdir -p /data /output /tts-models && chown app:app /data /output /tts-models
USER app
# 9000 the app; 10310-10319 the default Wyoming range (published only by deploy/compose.wyoming.yml)
EXPOSE 9000 10310-10319
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9000/v1/models', timeout=3)"
CMD ["uvicorn", "whisper_app.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "9000", "--timeout-graceful-shutdown", "10"]
