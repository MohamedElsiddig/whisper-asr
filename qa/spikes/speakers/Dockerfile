# P4 S0 spike image: C1 (sherpa-onnx) now, C2 (pyannote) behind an optional build secret.
# Models are fetched at BUILD only; the run needs no network (docker run --network none).
#   docker build -t p4-spike qa/spikes/speakers
#   C2 later: docker build --secret id=hf_token,env=HF_TOKEN --build-arg WITH_C2=1 -t p4-spike-c2 qa/spikes/speakers
FROM python:3.12-slim
ARG WITH_C2=0
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir sherpa-onnx numpy scipy soundfile
COPY fetch_models.py /spike/fetch_models.py
RUN python /spike/fetch_models.py && du -sh /models
# C2 hook: the token comes from a BuildKit secret, is never written to a layer, never committed.
RUN --mount=type=secret,id=hf_token \
    if [ "$WITH_C2" = "1" ]; then \
      pip install --no-cache-dir torch torchaudio --index-url https://download.pytorch.org/whl/cpu \
      && pip install --no-cache-dir pyannote.audio \
      && HF_TOKEN="$(cat /run/secrets/hf_token)" python -c "from pyannote.audio import Pipeline; Pipeline.from_pretrained('pyannote/speaker-diarization-community-1')" \
      && cp -r /root/.cache/huggingface /models/hf-c2 && rm -rf /root/.cache/huggingface; \
    fi
COPY run.py report.py synth.py sweep.sh speed.sh prep.sh /spike/
WORKDIR /spike
ENTRYPOINT ["python", "-I"]
