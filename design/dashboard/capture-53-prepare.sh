#!/bin/sh
# Freeze the deployed dashboard (HEAD) as the CURRENT side of capture-53.js.
# CURRENT must be the files the container was actually running, and :9000 serves a bind mount that
# other agents may be editing — so the capture reads this copy instead and proxies /api/* to the live
# worker (real 401s, real "no token" behaviour).
#
#   cd design/dashboard && ./capture-53-prepare.sh && <the docker capture command from capture-53.js>
#
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
out="$here/.tmp-current"
rev="${1:-HEAD}"

rm -rf "$out"
mkdir -p "$out/fonts"
cd "$root"
git show "$rev:worker/cuda/static/index.html" > "$out/index.html"
git show "$rev:worker/cuda/static/app.css" > "$out/app.css"
git show "$rev:worker/cuda/static/app.js" > "$out/app.js"
git show "$rev:worker/cuda/static/fonts.css" > "$out/fonts.css"
for f in $(git ls-tree --name-only "$rev" worker/cuda/static/fonts/); do
  git show "$rev:$f" > "$out/fonts/$(basename "$f")"
done

echo "frozen $rev -> $out ($(git rev-parse --short "$rev"))"
