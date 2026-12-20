#!/bin/sh
# P11 S0-L: cut the Parakeet spike's measurement WAVs, inside the `clips` image target.
#
# Stage: docs/plans/LAPTOP-GUIDE.md §L1. ffmpeg/ffprobe only (the `clips` target is `cpu` + ffmpeg, so
# ffmpeg never enters either measured image). Everything is 16 kHz mono s16le PCM.
#
#   docker run --rm -v <scratch>:/clips -v <dir with recordings>:/src:ro \
#     --entrypoint /spike/clips.sh parakeet-spike:clips \
#     --out /clips --source /src/<short recording> [--long /src/<at least 15 min recording>]
#
# Output: clip-01.wav (3 s), clip-02.wav (5 s), clip-03.wav (10 s) and, with --long, clip-04.wav
# (900 s). stdout is one JSON line of clip durations — ids only, never a file name. The
# source → clip map goes to $OUT/manifest.json (scratch, never committed). Source names are
# arguments only: they must never reach the repo or stdout.
#
# Exit: 0 cut, 2 a source is missing/unreadable/shorter than the requested cut (nothing partial
# is left behind), 3 ffmpeg is absent, 64 usage.
set -eu

OUT=/clips
START=0
SOURCE=
LONG=

usage() {
    echo "usage: clips.sh --source FILE [--long FILE] [--out DIR] [--start SECONDS]" >&2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --source) SOURCE=${2:-}; shift 2 ;;
        --long) LONG=${2:-}; shift 2 ;;
        --out) OUT=${2:-}; shift 2 ;;
        --start) START=${2:-0}; shift 2 ;;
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

# `1` when the source can supply `need` seconds from `start`, else `0` (unknown duration = 0).
long_enough() {
    total=$(probe_seconds "$1")
    [ -n "$total" ] || { printf '0'; return; }
    awk -v total="$total" -v start="$2" -v need="$3" \
        'BEGIN { print (total + 0 >= start + need) ? 1 : 0 }'
}

# Cut one clip to a temporary name, verify its real duration, then move it into place: a source
# that ends early never leaves a truncated clip-0N.wav behind.
cut_clip() {
    source=$1
    start=$2
    need=$3
    target=$4
    label=$5
    tmp="$OUT/.partial.$$.wav"
    ffmpeg -nostdin -loglevel error -y -ss "$start" -t "$need" -i "$source" \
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

[ -n "$SOURCE" ] || { usage; exit 64; }
[ -f "$SOURCE" ] || { echo '{"error":"source_missing"}'; exit 2; }
if [ -n "$LONG" ] && [ ! -f "$LONG" ]; then
    echo '{"error":"long_source_missing"}'
    exit 2
fi

# Refuse before cutting anything.
if [ "$(long_enough "$SOURCE" "$START" 10)" != 1 ]; then
    echo '{"error":"source_too_short","clip":"clip-03"}'
    exit 2
fi
if [ -n "$LONG" ] && [ "$(long_enough "$LONG" 0 900)" != 1 ]; then
    echo '{"error":"source_too_short","clip":"clip-04"}'
    exit 2
fi

mkdir -p "$OUT"

cut_clip "$SOURCE" "$START" 3 "$OUT/clip-01.wav" clip-01
cut_clip "$SOURCE" "$START" 5 "$OUT/clip-02.wav" clip-02
cut_clip "$SOURCE" "$START" 10 "$OUT/clip-03.wav" clip-03
if [ -n "$LONG" ]; then
    cut_clip "$LONG" 0 900 "$OUT/clip-04.wav" clip-04
fi

# Source → clip map: scratch only ($OUT lives outside the repo).
{
    printf '{\n  "generated_epoch": %s,\n  "sample_rate": 16000,\n  "channels": 1,\n  "sources": [\n' "$(date +%s)"
    printf '    {"clip": "clip-01", "source": "%s", "start": %s, "seconds": 3},\n' "$(json_escape "$SOURCE")" "$START"
    printf '    {"clip": "clip-02", "source": "%s", "start": %s, "seconds": 5},\n' "$(json_escape "$SOURCE")" "$START"
    if [ -n "$LONG" ]; then
        printf '    {"clip": "clip-03", "source": "%s", "start": %s, "seconds": 10},\n' "$(json_escape "$SOURCE")" "$START"
        printf '    {"clip": "clip-04", "source": "%s", "start": 0, "seconds": 900}\n' "$(json_escape "$LONG")"
    else
        printf '    {"clip": "clip-03", "source": "%s", "start": %s, "seconds": 10}\n' "$(json_escape "$SOURCE")" "$START"
    fi
    printf '  ]\n}\n'
} > "$OUT/manifest.json"

d1=$(probe_seconds "$OUT/clip-01.wav")
d2=$(probe_seconds "$OUT/clip-02.wav")
d3=$(probe_seconds "$OUT/clip-03.wav")
if [ -n "$LONG" ]; then
    d4=$(probe_seconds "$OUT/clip-04.wav")
    printf '{"clip-01": %s, "clip-02": %s, "clip-03": %s, "clip-04": %s}\n' "$d1" "$d2" "$d3" "$d4"
else
    printf '{"clip-01": %s, "clip-02": %s, "clip-03": %s}\n' "$d1" "$d2" "$d3"
fi
