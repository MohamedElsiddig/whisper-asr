# whisper-asr dashboard — design record

Proposal artefacts only. No production code lives here yet.

- `spec.md` — what the dashboard must do, and the `/api/*` routes the service has to grow.
- `decisions.md` — owner decisions, one line per change. Read this before building.
- `mockups/` — three directions as static HTML (open in a browser; append `?theme=dark`).
- `review/` — review sheets: TODAY (live capture of the real `/docs`) beside each direction at
  1440x900 and 390x844, light and dark.
- `capture.js` / `audit.js` — re-render the sheets and check for overflow/clipping with headless
  Chromium (`npm i playwright-core`).

Data provenance: model, device, VRAM, temperature and the two most recent jobs are real values
from the running container. Rows tagged SAMPLE and the speed chart are filler, labelled.
