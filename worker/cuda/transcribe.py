#!/usr/bin/env python3
"""Transcribe an audio file with faster-whisper on the laptop GPU.

Usage (inside the whisper-asr:cuda image):
    python3 /work/transcribe.py /work/in.m4a [/work/out.txt] [--lang ar]

Model cache lives in $HF_HOME (/models), so re-runs do not re-download.
"""
import os
import sys
import time

from faster_whisper import WhisperModel

args = [a for a in sys.argv[1:] if not a.startswith("--")]
flags = [a for a in sys.argv[1:] if a.startswith("--")]
lang = ""
for f in flags:
    if f.startswith("--lang="):
        lang = f.split("=", 1)[1]

if not args:
    sys.exit("usage: transcribe.py <audio> [out.txt] [--lang=ar]")

audio = args[0]
out = args[1] if len(args) > 1 else os.path.splitext(audio)[0] + ".txt"

model_name = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
t0 = time.time()
model = WhisperModel(model_name, device="cuda", compute_type="float16")
print(f"[model {model_name} loaded in {time.time() - t0:.1f}s]", flush=True)

segments, info = model.transcribe(
    audio,
    language=lang or None,
    beam_size=5,
    vad_filter=True,
    vad_parameters={"min_silence_duration_ms": 500},
    condition_on_previous_text=False,
)

print(f"[lang={info.language} p={info.language_probability:.2f} dur={info.duration:.1f}s]", flush=True)

rows = []
with open(out, "w", encoding="utf-8") as f:
    for s in segments:
        line = f"[{s.start:7.2f} -> {s.end:7.2f}] {s.text.strip()}"
        f.write(line + "\n")
        f.flush()
        print(line, flush=True)
        rows.append(s.text.strip())
    f.write("\n=== JOINED ===\n" + " ".join(rows) + "\n")

print(f"[done in {time.time() - t0:.1f}s -> {out}]", flush=True)
