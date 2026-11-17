#!/bin/sh
# Run a review script in Docker (no host Node): design/whisper-ui/tools/run.sh <script.cjs> [args…]
# The app is reached at host.docker.internal; outputs land in design/whisper-ui/review-out.
here="$(cd "$(dirname "$0")" && pwd)"
exec docker run --rm --add-host=host.docker.internal:host-gateway \
  -v "$here/..:/work" -w /work/tools -e PLAYWRIGHT=/tools/node_modules/playwright -e NODE_PATH=/tools/node_modules \
  ${DARK:+-e DARK=$DARK} ${APP_PORT:+-e APP_PORT=$APP_PORT} ${APP_URL:+-e APP_URL=$APP_URL} ${PRE:+-e PRE=$PRE} ${CLIPH:+-e CLIPH=$CLIPH} ${ZPAD:+-e ZPAD=$ZPAD} ${ONLY:+-e ONLY=$ONLY} ${SHEETONLY:+-e SHEETONLY=$SHEETONLY} ${KEEP:+-e KEEP=$KEEP} ${THEME:+-e THEME=$THEME} ${FORCE:+-e FORCE=$FORCE} ${JOB:+-e JOB=$JOB} ${NOTE:+-e NOTE=$NOTE} ${VP:+-e VP=$VP} \
  whisper-asr-tools node "$@"
