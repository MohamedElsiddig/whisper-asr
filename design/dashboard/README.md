# whisper-asr dashboard — design record

Proposal artefacts, **implemented**: the D4 dashboard ships inside the worker container and its source
lives at `worker/cuda/static/` (`index.html`, `app.css`, `app.js`, fonts). This folder keeps the spec,
the directions and the review sheets as the design record; it is not the source of truth for the UI.

- `spec.md` — what the dashboard must do, and the `/api/*` routes the service has to grow.
- `spec-stats-only.md` — **current design** (change #53, 2026-10-27): the statistics-only page, block by
  block copy + data source, the 7 states, the 2 Hz polling/visibility rules and the token gate. Implement
  `worker/cuda/static/` from this, not from `spec.md`.
- `decisions.md` — owner decisions, one line per change. Read this before building.
- `mockups/` — four directions as static HTML (open in a browser; append `?theme=dark`).
  `53-stats-only.html` is the current proposal: `?theme=light|dark` and
  `?state=gate|rejected|unreachable|empty|live|paused` (plus `&popover=1`, `&tooltip=1`).
- `review/` — review sheets: TODAY (live capture of the real `/docs`) beside each direction at
  1440x900 and 390x844, light and dark.
- `capture.js` / `audit.js` — re-render the old sheets and check for overflow/clipping with headless
  Chromium (`npm i playwright-core`).
- `capture-53.js` — CURRENT (deployed static, real 401s from the live worker) vs NEW, at 2560×1440 and
  390×844, light and dark, composed at native 2× into `review/53/`. `audit-53.cjs` — WCAG AA audit of the
  mockup in every state. Both run in Docker only:
  `docker run --rm --add-host=host.docker.internal:host-gateway -v "$PWD/design/dashboard:/work" -w /work -e PLAYWRIGHT=/tools/node_modules/playwright -e NODE_PATH=/tools/node_modules whisper-asr-tools node capture-53.js`

Data provenance: model, device, VRAM, temperature and the two most recent jobs are real values
from the running container. Rows tagged SAMPLE and the speed chart are filler, labelled.
