#!/bin/sh
# Usage: prep.sh "<file in /in>:<short name>" ...   (inputs mounted read-only at /in; no recording names live in git)
# Writes 16 kHz mono wavs + the synthetic fixtures to /out/wav.
set -e
mkdir -p /out/wav
for f in "$@"; do
  ffmpeg -nostdin -loglevel error -y -i "/in/${f%:*}" -ac 1 -ar 16000 "/out/wav/${f##*:}.wav"
done
python -I /spike/synth.py /out/wav
