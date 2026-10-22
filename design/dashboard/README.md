# whisper-asr dashboard — design record

Proposal artefacts, **implemented**: the D4 dashboard ships inside the worker container and its source
lives at `worker/cuda/static/` (`index.html`, `app.css`, `app.js`, fonts). This folder keeps the spec,
the directions and the review sheets as the design record; it is not the source of truth for the UI.

- `spec.md` — what the dashboard must do, and the `/api/*` routes the service has to grow.
- `decisions.md` — owner decisions, one line per change. Read this before building.
- `mockups/` — three directions as static HTML (open in a browser; append `?theme=dark`).
- `review/` — review sheets: TODAY (live capture of the real `/docs`) beside each direction at
  1440x900 and 390x844, light and dark.
- `capture.js` / `audit.js` — re-render the sheets and check for overflow/clipping with headless
  Chromium (`npm i playwright-core`).

Data provenance: model, device, VRAM, temperature and the two most recent jobs are real values
from the running container. Rows tagged SAMPLE and the speed chart are filler, labelled.
