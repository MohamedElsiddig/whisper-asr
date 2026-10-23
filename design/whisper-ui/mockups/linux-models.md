# Linux / CUDA worker: models in the console (#31a–#31d)

Status: **proposed, awaiting the owner.** Design only — no production file was changed.
Review images: `review-out/linux-models/` (CURRENT = real console, NEW = same page with
`changes/31-linux-models.js` injected). Sheet: `mockups/linux-models.html?theme=light|dark`.

Machine used for every capture: CachyOS, RTX 4070 Laptop (8.59 GB VRAM), CUDA worker `whisper-asr-api:local`
at `http://host.docker.internal:9000`, app at `127.0.0.1:8010`.

## Real values used (no invented data)

| | value |
|---|---|
| Models | `large-v3-turbo` 1,621,666,023 B (1.6 GB) · `large-v3` 3,090,839,313 B (3.1 GB) |
| Installed | both `installed: true` |
| Resident | `loaded_models` empty at capture time (5-min idle unload); `in VRAM` chip shown in the sheet only |
| Settings | `final_model: large-v3`, `live_model: turbo`, `live_default: false`, `live_latency: balanced` |
| VRAM | 2.2 / 8.6 GB with Turbo resident · 5.17 / 8.6 GB with Large-v3 resident · LM Studio can hold 5.4 GB |
| Worker cache | container `/models` = host `worker/cuda/models` |
| Platform | `host.platform: "linux"`, worker `mem_kind: "vram"`, `gpu_name: NVIDIA GeForce RTX 4070 Laptop GPU` |

Everything marked **SAMPLE** in the images is a state that cannot be produced on demand (download 41 %,
failed download, VRAM-short). The SAMPLE chip is added by the injection, not by the design.

## 31a — System → Models on Linux

**Current:** `<p>` “Models are provided by the CUDA worker. Its 1.6 GB cache lives in `worker/cuda/models`
(mounted into the container), so there is nothing to download here.” — false since the worker serves
`POST /download`; the owner downloaded 3.09 GB through it.

**New:** the same list/radios the Mac uses, with the worker's own model ids.

- Header: `MODELS` · right: `Worker cache: <code>worker/cuda/models</code> → <code>/models</code>`
- Row: `<model_id>` `Turbo|Large-v3` · `1.6 GB`/`3.1 GB` · `fast · ~35–45× realtime` / `more accurate, slower · ~10–15×` · status · tags
- Status: `● installed` (green) · `○ not downloaded` (muted) · `● not downloaded` (red, after a failure)
- Tags: `Live` when `live_model` is this model, `Final` when `final_model` is; `in VRAM` (outlined, muted) when the worker reports it `loaded`
- Actions: `Download` · `Cancel` · `Retry download` · `Download again` (cancelled) · disabled with `title="One download at a time"`
- Progress: `41% · 1.3 / 3.1 GB · 2 min left` + 6 px bar + `Cancel`
- Failure line: `Download failed: <reason from the worker>`
- Defaults (radios, as Mac): `Final transcripts:` Turbo | Large-v3 · `Live:` Turbo | Large-v3; a model that
  isn't installed is disabled and the fieldset ends with the muted `download Large-v3 first`
- Note under the radios: `Only one model stays in VRAM: the other one is unloaded first, so switching takes a few seconds.`
- VRAM-short (on the row that failed to load):
  `Not enough VRAM to load Large-v3.` + `LM Studio is using 5.4 GB of the 8.6 GB. Quit it, then Retry.` + `Retry`
  — when the worker cannot name the process: `Another program is using 5.4 GB of the 8.6 GB. Free it, then Retry.`
- Worker offline: keep the existing `Offline · start the GPU worker` pill; the list renders `○ not available`
  and the folder line stays (nothing to download while it is down).

New CSS (proposed, in `changes/31-linux-models.js`): `.mem` (in-VRAM chip) and `.mvram` (amber block inside
the row, `order: 5` below 1180 px so it sits after the status).

## 31b — Recorder → Live model

**Current:** Turbo | Large-v3, both enabled (Large-v3 is installed), hint
`Turbo: shortest delay · Large-v3: better live text, more delay` — no numbers, and on a fresh Linux
install the hint points at a Models card that had no download.

- Measured (mono figures, `saveLiveDelay` already stores seconds per model):
  `Turbo ~4 s behind · Large-v3 ~7 s behind (measured)` ← **SAMPLE figures**
- Nothing measured yet: `Turbo: shortest delay · Large-v3: better text, more delay`
- Large-v3 not installed: `Turbo: shortest delay · download Large-v3 (3.1 GB) in System → Models`
  (button disabled, `title="Download Large-v3 first (System → Models)"`; while recording: `Applies to the next recording`)

No layout change: the row stays where change 25 put it.

## 31c — Transcribe header → Model

**Current:** the select is hidden on Linux (`showModel = !linux && …` in `NewTranscription.tsx`).

- Show it whenever the selected/default worker manages models (`models_capable`), on any platform.
- Label `Model`, then the select after `Worker`, before `Names & terms`.
- Options: `Default · Large-v3` (= `settings.final_model` label) · `Turbo (fast)` · `Large-v3 (more accurate)`;
  missing: `Large-v3 (more accurate) · not downloaded` and disabled.
- `title` on the select: `This model runs the job; a switch reloads the GPU model (a few seconds).`
- Job meta already ends `· large-v3` / `· turbo` — unchanged.
- Phone: both selects full width and the field labels stay visible (`Worker`, `Model`), because both values
  start with “Default ·”. The Worker value truncates with an ellipsis (already true on desktop).

## 31d — Missing-model banner (Transcribe + System → Workers)

Mac banner (`ModelBanner`), Linux noun, one model:

| state | title | sub | action |
|---|---|---|---|
| missing | `Large-v3 isn't downloaded on this machine` | `Turbo keeps working until it's here — 3.1 GB.` | `Download Large-v3` (primary) |
| downloading | `Downloading Large-v3` | `41% · 1.3 / 3.1 GB · 2 min left` + bar | `Cancel` |
| failed | `Large-v3 download failed` | `Connection reset at 1.9 / 3.1 GB. Turbo keeps working.` | `Retry download` (primary) |
| cancelled | `Large-v3 download cancelled` | `Nothing was installed. Turbo keeps working.` | `Download Large-v3 again` |
| inline (System → Workers) | `Large-v3 isn't downloaded on this machine` | `Turbo keeps working · 3.1 GB` | `Download Large-v3` |

Position: first element of `main.page` on Transcribe (above the KPI strip), `.wsub` under the GPU worker
row on System. Disappears when `models[large-v3].installed`.

## Why each one matters

1. **31a** a single misleading paragraph becomes the same model card the Mac has; the defaults and the
   one-model-in-VRAM rule are visible where the download lives.
2. **31b** the only thing that tells you whether Large-v3 Live is usable is the delay — show it.
3. **31c** on Linux the per-job model was silently impossible; `model` is already accepted by the worker.
4. **31d** without a banner the console looks healthy while half the configured setup is missing.

## Frontend checklist (after the owner says yes)

- `web/src/components/Models.tsx` — `ModelsSection`: drop the Linux branch, render `mlist` + both `DefaultRadios`
  on Linux too; header `fold` = `Worker cache: <host path> → <models_dir>`; `useModelDownload`/`modelWorker`
  must accept a non-native worker that reports `models` and `/download` (today `modelWorker` and
  `Workers.useStartDownload` are native-only → nothing downloads on Linux).
- `Models.tsx` — add the `.mem` chip from `worker.models[].loaded`; add `.mvram` with the VRAM-short copy and `Retry`.
- `Models.tsx` — `liveModelHint()`: measured `~N s behind (measured)` when `readLiveDelay` has a value;
  Linux wording when Large-v3 is missing.
- `NewTranscription.tsx` — `showModel` = “the selected/default worker manages models”, not `!linux`.
- `Workers.tsx` — `ModelBanner`: Linux variant, one model, target = the model-managing worker (any kind).
- `styles.css` — `.mem`, `.mvram`, `.ctl2 .wsel { flex: 0 0 auto }`, `.ctl2 .wsel .sel { min-width: 128px }`,
  phone `@media` for `.ctl2 .wsel .lab` and `.mrow .mvram { order: 5 }`.
- Backend asks: `worker.models_dir_host` (e.g. `worker/cuda/models`); `gpu_processes: [{name, used_mb}]`
  from `nvidia-smi --query-compute-apps` for the VRAM copy (otherwise the generic sentence);
  a `vram_short` flag when a load is refused; `live_delay_sec` per model (already read by the UI).
- Tests: Models card on Linux (installed / downloading / failed / vram), `showModel` on Linux,
  banner disappears after install, no horizontal scroll at 390 (`?debug=1` → `sw=390`),
  radio/fieldset keyboard order, progressbar `aria-valuenow` follows the percentage.

## Open questions

1. Row name on Linux: the worker's own id (`large-v3-turbo`, `large-v3`) — recommended — or the Mac's
   MLX names (`whisper-large-v3-turbo`, `whisper-large-v3-mlx`)?
2. Keep the `in VRAM` chip (shows the single-resident rule) or drop it to keep the card short?
3. Before anything is measured: leave the words “more delay” (recommended) or estimate the number from
   the Live-speed setting?
4. Add the “Live and Final on the same model avoids a reload” hint, or leave the single note?
5. 31c phone: keep the visible `Worker` / `Model` labels (recommended) even though the Worker name truncates?
6. Sizes: `1.6 GB` / `3.1 GB` (app format, recommended) or `1.61` / `3.09` as written in the brief?

## Not captured

- A real download in progress, a failed download and a VRAM-short load: those states are SAMPLE
  (injecting a real 3 GB download or forcing an OOM would disturb the live worker).
- The Mac side of every change (unchanged; `c=26` mockup covers it).
