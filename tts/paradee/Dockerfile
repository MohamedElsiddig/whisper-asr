# Paradee companion (P10 stage MT): English text-to-speech for the app's "Speak" listeners, as a small always-on
# HTTP service on the compose network only (no published port). Python 3.12: misaki 0.9.4 needs < 3.13, the app
# is on 3.13, so this is its own image. No BuildKit-only features (the Linux laptop has no buildx).
# Build context: tts/paradee. Targets: `runtime` (what compose runs) and `test` (adds pytest; `make test`).

# ---- build: everything installed into /install, copied wholesale into the runtime ----
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_NO_COMPILE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends build-essential git \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.lock requirements-test.lock /build/
# The whole resolved set, every package pinned and hash-checked (requirements.lock = `pip freeze` of this image;
# requirements.txt lists the top-level inputs it came from). --no-deps: nothing outside the lock is installed.
RUN python -m pip install --prefix=/install --require-hashes --no-deps -r /build/requirements.lock
# Paradee pinned by commit (its own repo has no release tags for the package). A VCS requirement cannot be
# hash-checked, so it goes in on its own, --no-deps (its dependencies are in the lock above).
RUN python -m pip install --prefix=/install --no-deps \
      "paradee @ git+https://github.com/sahilmahendrakar/paradee@aae3cc46657bc69c6dbf9573bba556fb233f6bc0"
# Supertonic 3 (Arabic, stage S2): supertonic==1.3.1 is in requirements.lock (hash-checked, --no-deps, pure Python on the
# pinned onnxruntime/numpy; ~0.3 MB). Only its core/loader modules are used: server.py builds the ONNX sessions itself
# and never uses the SDK's `TTS` class, which can auto-download. The 18 weight files (401 MB) are NOT in the image: the
# app's downloader puts them, checked, into the tts-models volume.
# misaki's G2P needs spaCy's en_core_web_sm and would call spacy.cli.download() at runtime (pip + network) if it
# were missing, so it is baked in, pinned by URL and sha256.
RUN python -m pip install --prefix=/install --no-deps \
      "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl#sha256=1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85"
RUN python -m pip install --prefix=/testdeps --require-hashes --no-deps -r /build/requirements-test.lock

# ---- runtime ----
FROM python:3.12-slim AS runtime
COPY --from=builder /install /usr/local
# Strip what never runs: pip/setuptools/wheel, the Hugging Face xet backend (downloads are the app's job), tests,
# caches; strip shared objects.
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip /usr/local/lib/python3.12/site-packages/pip-* \
           /usr/local/lib/python3.12/site-packages/setuptools /usr/local/lib/python3.12/site-packages/setuptools-* \
           /usr/local/lib/python3.12/site-packages/wheel /usr/local/lib/python3.12/site-packages/wheel-* \
           /usr/local/lib/python3.12/site-packages/hf_xet /usr/local/lib/python3.12/site-packages/hf_xet-* \
           /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.12 /root/.cache \
 && find /usr/local/lib/python3.12/site-packages -maxdepth 2 -type d -name tests -prune -exec rm -rf {} + \
 && find /usr/local/lib/python3.12/site-packages -type d -name __pycache__ -prune -exec rm -rf {} + \
 && (find /usr/local/lib/python3.12/site-packages -name '*.so' -exec strip --strip-unneeded {} + 2>/dev/null || true)
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin paradee \
 && mkdir -p /tts-models && chown paradee:paradee /tts-models
# The model is downloaded and checked by the app (into the shared tts-models volume, mounted read-only here);
# this service never reaches Hugging Face.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_XET=1 PARADEE_THREADS=4 SUPERTONIC_THREADS=2 \
    PARADEE_MODELS_ROOT=/tts-models PARADEE_PORT=8080
WORKDIR /srv
COPY server.py /srv/server.py
USER paradee
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"
# --no-access-log off: uvicorn's access line is method + path + status only (never a body).
CMD ["sh", "-c", "exec uvicorn server:app --host 0.0.0.0 --port ${PARADEE_PORT} --workers 1"]

# ---- test: the runtime plus pytest (never shipped) ----
FROM runtime AS test
USER root
COPY --from=builder /testdeps /usr/local
COPY tests /srv/tests
USER paradee
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/srv/tests"]
