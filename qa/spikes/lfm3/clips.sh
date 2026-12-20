#!/bin/sh
# P10 S0b (L1b): cut the LFM3-Audio spike's measurement WAVs.
#
# Stage: docs/plans/LAPTOP-GUIDE.md §L1b (WYOMING-PLAN S0b). ffmpeg/ffprobe only; everything is
# 16 kHz mono s16le PCM, the format the app and the worker hand LM Studio.
#
#   docker run --rm --network none \
#     -v ~/lfm3-spike:/spike -v ~/lfm3-spike/in:/src:ro \
#     --entrypoint /spike/clips.sh whisper-asr-app:latest \
#     --en /src/en-src.wav --ar /src/ar-src.wav --out /spike/clips
#
# `--network none`, no `-p`, no `--gpus`: this cuts bytes and never talks to anything. Host
# ffmpeg also works (`sh clips.sh ...`) and gives byte-identical output; the docker form is the
# documented one so nothing depends on host packages.
#
# Output (all in --out): clip-01.wav 3 s, clip-02.wav 5 s, clip-03.wav 10 s (from --en),
# clip-silence.wav 5 s (digital silence, generated), and — with --ar — clip-ar.wav 5.6 s.
# clip-01 vs clip-03 are the same speaker at two lengths: identical model output for the two
# means the audio was never heard (the mandatory control, see route_probe.py).
#
# stdout is exactly one JSON object of ids -> seconds. No source path and no file name of a
# real recording ever reaches stdout: sources are arguments only, and the source -> clip map
# goes to $OUT/manifest.json (scratch, outside the repo).
#
# Exit: 0 cut, 2 a source is missing/unreadable/shorter than the cut (nothing partial is left
# behind), 3 ffmpeg is absent, 64 usage. A manifest write failure is not swallowed: it fails the
# run (exit 1) rather than leaving a silently truncated `manifest.json` behind.
set -eu

OUT=.
EN=
AR=
AR_SECONDS=5.6

usage() {
    echo "usage: clips.sh --en FILE [--ar FILE] [--ar-seconds S] [--out DIR]" >&2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --en) EN=${2:-}; shift 2 ;;
        --ar) AR=${2:-}; shift 2 ;;
        --ar-seconds) AR_SECONDS=${2:-5.6}; shift 2 ;;
        --out) OUT=${2:-.}; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage; exit 64 ;;
    esac
done

if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
    echo '{"error":"ffmpeg_missing"}'
    exit 3
fi

# Seconds of the first audio stream (falls back to the container duration). Empty when unknown.
probe_seconds() {
    value=$(ffprobe -v error -select_streams a:0 -show_entries stream=duration \
        -of default=nw=1:nk=1 -- "$1" 2>/dev/null | head -n 1)
    case "$value" in
        ''|N/A)
            value=$(ffprobe -v error -show_entries format=duration \
                -of default=nw=1:nk=1 -- "$1" 2>/dev/null | head -n 1)
            ;;
    esac
    case "$value" in
        ''|N/A) printf '' ;;
        *) printf '%.3f' "$value" ;;
    esac
}

# `1` when the file can supply `need` seconds, else `0` (unknown duration = 0).
long_enough() {
    total=$(probe_seconds "$1")
    [ -n "$total" ] || { printf '0'; return; }
    awk -v total="$total" -v need="$2" 'BEGIN { print (total + 0 >= need + 0) ? 1 : 0 }'
}

# Cut to a temporary name, verify the real duration, then move into place: a source that ends
# early never leaves a truncated clip behind.
cut_clip() {
    source=$1
    need=$2
    target=$3
    label=$4
    tmp="$OUT/.partial.$$.wav"
    ffmpeg -nostdin -loglevel error -y -t "$need" -i "$source" \
        -vn -ac 1 -ar 16000 -c:a pcm_s16le "$tmp"
    got=$(probe_seconds "$tmp")
    ok=$(awk -v got="${got:-0}" -v need="$need" 'BEGIN { print (got + 0 >= need * 0.99) ? 1 : 0 }')
    if [ -z "$got" ] || [ "$ok" != 1 ]; then
        rm -f "$tmp"
        echo "{\"error\":\"source_too_short\",\"clip\":\"$label\"}"
        exit 2
    fi
    mv "$tmp" "$target"
}

json_escape() {
    printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

[ -n "$EN" ] || { usage; exit 64; }
[ -f "$EN" ] || { echo '{"error":"source_missing","clip":"en"}'; exit 2; }
if [ -n "$AR" ] && [ ! -f "$AR" ]; then
    echo '{"error":"source_missing","clip":"ar"}'
    exit 2
fi

# Refuse before cutting anything.
for need in 3 5 10; do
    if [ "$(long_enough "$EN" "$need")" != 1 ]; then
        echo "{\"error\":\"source_too_short\",\"need_seconds\":$need}"
        exit 2
    fi
done
if [ -n "$AR" ] && [ "$(long_enough "$AR" "$AR_SECONDS")" != 1 ]; then
    echo "{\"error\":\"source_too_short\",\"clip\":\"ar\",\"need_seconds\":$AR_SECONDS}"
    exit 2
fi

mkdir -p "$OUT"

cut_clip "$EN" 3  "$OUT/clip-01.wav" clip-01
cut_clip "$EN" 5  "$OUT/clip-02.wav" clip-02
cut_clip "$EN" 10 "$OUT/clip-03.wav" clip-03

# Digital silence, 5 s: the audio-ignored control that needs no recording.
ffmpeg -nostdin -loglevel error -y -f lavfi -i anullsrc=r=16000:cl=mono -t 5 \
    -c:a pcm_s16le "$OUT/clip-silence.wav"

AR_CUT=0
if [ -n "$AR" ]; then
    cut_clip "$AR" "$AR_SECONDS" "$OUT/clip-ar.wav" clip-ar
    AR_CUT=1
fi

# Source -> clip map: scratch only (--out lives outside the repo).
{
    printf '{\n  "generated_epoch": %s,\n  "sample_rate": 16000,\n  "channels": 1,\n  "sources": [\n' \
        "$(date +%s)"
    printf '    {"clip": "clip-01", "source": "%s", "seconds": 3},\n' "$(json_escape "$EN")"
    printf '    {"clip": "clip-02", "source": "%s", "seconds": 5},\n' "$(json_escape "$EN")"
    printf '    {"clip": "clip-03", "source": "%s", "seconds": 10},\n' "$(json_escape "$EN")"
    printf '    {"clip": "clip-silence", "source": "anullsrc", "seconds": 5}'
    if [ "$AR_CUT" = 1 ]; then
        printf ',\n    {"clip": "clip-ar", "source": "%s", "seconds": %s}\n' "$(json_escape "$AR")" "$AR_SECONDS"
    else
        printf '\n'
    fi
    printf '  ]\n}\n'
} > "$OUT/manifest.json"

d1=$(probe_seconds "$OUT/clip-01.wav")
d2=$(probe_seconds "$OUT/clip-02.wav")
d3=$(probe_seconds "$OUT/clip-03.wav")
ds=$(probe_seconds "$OUT/clip-silence.wav")
if [ "$AR_CUT" = 1 ]; then
    printf '{"clip-01": %s, "clip-02": %s, "clip-03": %s, "clip-silence": %s, "clip-ar": %s}\n' \
        "$d1" "$d2" "$d3" "$ds" "$(probe_seconds "$OUT/clip-ar.wav")"
else
    printf '{"clip-01": %s, "clip-02": %s, "clip-03": %s, "clip-silence": %s}\n' \
        "$d1" "$d2" "$d3" "$ds"
fi
