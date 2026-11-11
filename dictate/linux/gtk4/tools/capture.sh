#!/bin/sh
# CURRENT (GTK 3) vs NEW (GTK 4) review captures, all in Docker (the test image), light + dark, 2×.
#   sh dictate/linux/gtk4/tools/capture.sh [approved-mockup-dir]
# Writes design/whisper-ui/review-out/p12/built/ (git-ignored): raw/ shots + p12-built-* and p12-approved-vs-built-*.
set -e
root=$(cd "$(dirname "$0")/../../../.." && pwd)
out="$root/design/whisper-ui/review-out/p12/built"
mock=${1:-$root/design/whisper-ui/review-out/p12}
mkdir -p "$out/raw"
docker build -q -t whisper-asr-linux-gtk4-test -f "$root/dictate/linux/gtk4/Dockerfile.test" "$root/dictate/linux/gtk4" >/dev/null
for theme in light dark; do
  gtk_theme=Adwaita; [ "$theme" = dark ] && gtk_theme=Adwaita:dark
  docker run --rm --init --network none -v "$root/dictate:/d:ro" -v "$out/raw:/out" whisper-asr-linux-gtk4-test \
    python3 -I -B -W ignore /d/linux/gtk4/tools/shoot_gtk4.py /out "$theme"
  docker run --rm --init --network none -e GTK_THEME="$gtk_theme" -v "$root/dictate:/d:ro" -v "$out/raw:/out" \
    whisper-asr-linux-gtk4-test python3 -I -B -W ignore /d/linux/gtk4/tools/shoot_gtk3.py /out "$theme"
done
mockmount=""
[ -d "$mock" ] && mockmount="-v $mock:/mock:ro"
docker run --rm --init --network none -v "$root/dictate:/d:ro" -v "$out:/o" $mockmount whisper-asr-linux-gtk4-test \
  python3 -I -B /d/linux/gtk4/tools/compose.py /o/raw "$([ -n "$mockmount" ] && echo /mock)" /o
echo "captures in $out"
