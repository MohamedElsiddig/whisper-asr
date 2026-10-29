#!/usr/bin/env bash
# L1c: sample nvidia-smi while a command runs, report peak MiB.
# usage: ./vram.sh <label> -- <command...>
#   ./vram.sh idle                 # just read current
set -euo pipefail

if [ $# -eq 1 ]; then
  nvidia-smi --query-gpu=memory.used --format=csv,noheader
  exit 0
fi

label=$1; shift
[ "${1:-}" = "--" ] && shift
peak_file=$(mktemp)
( while :; do nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits >>"$peak_file"; sleep 0.2; done ) &
sampler=$!
"$@"
rc=$?
kill $sampler 2>/dev/null || true
wait $sampler 2>/dev/null || true
peak=$(sort -n "$peak_file" | tail -1)
base=$(head -1 "$peak_file")
printf '%s\tbase=%s\tpeak=%s\tMiB\trc=%s\n' "$label" "$base" "$peak" "$rc"
rm -f "$peak_file"
