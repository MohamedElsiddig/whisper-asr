# P4 S0 spike results (C1 sherpa-onnx, Mac Docker CPU)

> **Purpose:** Spike results for speaker diarisation with sherpa-onnx. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Status: **partial, 12 Nov 2026.** C1 measured on the Mac. C2 (pyannote), laptop runs, fingerprint EER, Whisper-based
numbers (WDER, straddling) and echo are **not done** (see "Still open"). No audio, transcript text or speaker names are
in this file. Code: `qa/spikes/speakers/` (Dockerfile, `fetch_models.py`, `run.py`, `report.py`, `synth.py`, `sweep.sh`,
`speed.sh`, `prep.sh`). Outputs (git-ignored): `qa/spikes/speakers/out/` (`runs/*.json`, `score.md`, `sheets/*.html`).

## Setup

- Docker Desktop VM: **18 CPUs, 7.75 GB RAM**, shared with the other running projects (timings are noisy; sweep runs were
  4 in parallel on 2 threads each, speed runs one at a time on 4 threads). sherpa-onnx 2.0.1, onnxruntime inside it.
- Pipeline C1: pyannote segmentation-3.0 (ONNX) + one embedder + sherpa fast agglomerative clustering
  (`threshold` = the only knob; `min_duration_on 0.3`, `off 0.5`). 16 kHz mono. Models fetched **at image build only**;
  every run used `--network none`.
- Audio (owner's, read-only, never copied into git): English podcast 82.8 min (4 known speakers: 3 hosts + 1 guest);
  Arabic: 80 min recording (speaker count unknown), 14.4 min and 26.2 min recordings (unknown). The identical duplicate
  of the 80 min file was not used.
- Synthetic fixtures (4 x 10 min, exact truth): espeak-ng voices, EN and AR, 2 and 4 speakers, 20% overlapping turns,
  synthetic room impulse (RT60 ~0.5 s), ~20 dB noise. **espeak voices are far apart, so these are an optimistic bound
  and not a stand-in for real people.** TTS-voice fixtures (Paradee/Supertonic) were not used (kept the spike dependency-free).
- DER: own frame-based implementation (10 ms, collar 0.25 s, Hungarian mapping), not pyannote.metrics.

## Models: size and licence (read from the card at build time)

| Model | MB | Licence found on the card | Note |
|---|---|---|---|
| segmentation-3.0 (ONNX from the sherpa release) | 6.0 | **MIT** (pyannote/segmentation-3.0 HF card) | Original is "gated: auto" (contact-info form); the ONNX mirror is a plain GitHub download. |
| 3D-Speaker CAM++ zh+en "advanced" | 28.3 | **Apache-2.0** (ModelScope card) | The plan's "CAM++ / ERes2Net" candidate. |
| 3D-Speaker ERes2Net en VoxCeleb | 26.5 | **Apache-2.0** (ModelScope card) | |
| WeSpeaker ResNet34 en VoxCeleb | 26.5 | **Apache-2.0** (Wespeaker HF card) | The plan said CC-BY-4.0 ("verify"): the card says Apache-2.0. |
| NeMo TitaNet-S | 40.3 | NGC card: "covered by the license of the NeMo Toolkit" (Apache-2.0 repo, **not re-fetched**) | NGC has no licence field. HF *TitaNet-large* card says CC-BY-4.0; small not confirmed separately. Check before README attribution. |

No NC model is in the set. Models total 124 MB for all five files; the app would ship **one** embedder + segmentation:
**~35-47 MB**, plus the sherpa-onnx wheel (~50 MB incl. its onnxruntime). App image growth ~**90 MB** (bar: <= 300 MB, pass).
The spike image itself is 1.46 GB (ffmpeg, espeak, scipy; irrelevant to the app).

## Accuracy, synthetic (exact truth): mean DER %, threshold sweep

EN = s-en2, s-en4; AR = s-ar2, s-ar4 (true counts 2, 4). "Count exact" = fixtures (of 4) with the exact speaker count.

| embedder | thr | DER EN | DER AR | AR-EN | count exact |
|---|---|---|---|---|---|
| campplus-zh-en | 0.5 | 21.0 | 23.4 | +2.3 | 0 |
| campplus-zh-en | 0.7 | 4.1 | 17.8 | +13.6 | 1 |
| campplus-zh-en | 0.8 | 3.2 | 24.1 | +20.9 | 2 |
| eres2net-en | 0.7 | 26.4 | 14.8 | -11.6 | 0 |
| eres2net-en | 0.8 | 15.0 | 20.7 | +5.7 | 0 |
| titanet-s | 0.5 | 21.4 | 9.4 | -12.0 | 0 |
| titanet-s | 0.6 | 12.6 | **4.2** | -8.4 | 0 |
| titanet-s | 0.7 | 13.9 | 4.2 | -9.7 | 1 |
| titanet-s | 0.8 | 12.4 | 11.9 | -0.4 | **3** |
| wespeaker-r34 | 0.5 | 20.7 | 21.6 | +0.9 | 2 |
| wespeaker-r34 | 0.7 / 0.8 | 56.7 | 59.8 | +3.1 | 0 (collapses to one speaker) |

Full table (all 80 fixture runs with miss / false alarm / confusion / split / merged): `out/score.md`.
Reading: errors are almost all **speaker confusion** (miss+FA stay under ~2%). Every embedder over-splits at 0.4-0.5
(up to 18 clusters for 4 voices) and the best threshold is embedder-specific and narrow (wespeaker falls off a cliff
between 0.6 and 0.7). Nothing reaches the plan's exact-count behaviour at one shared threshold. On these fixtures the
AR-EN gap is not <= 5 points for CAM++ (+14 to +21) but is negative for TitaNet-S; given the optimistic voices, treat this as
"not proven either way".

## Accuracy, real files (no ground truth: counts only, owner review pending)

Speakers holding >= 5% of the talk, among all clusters found (threshold 0.5, tiny clusters are fragments):

| file | embedder | >=5% / all | top shares % |
|---|---|---|---|
| English podcast, full 82.8 min | wespeaker-r34 | **4** / 33 | 40 29 16 5 (4 known speakers) |
| English, first 40 min | titanet-s | 5 / 50 | 44 12 10 8 8 |
| English, first 40 min | campplus-zh-en | 3 / 51 | 50 15 11 |
| English, first 40 min | eres2net-en | 2 / 57 | 55 23 |
| English, 18 min excerpt (10:00-28:00), thr 0.4 | campplus / eres2net / titanet / wespeaker | 6 / 4 / 4 / 3 | see `out/score.md` (all 20 sweep rows) |
| Arabic 80 min file, first 40 min | campplus-zh-en | 4 / 40 | 26 19 18 12 |
| Arabic 14.4 min | campplus / titanet-s | 4 / 5 | 30 30 13 5 / 30 28 8 7 5 |
| Arabic 26.2 min | campplus / titanet-s | 3 / 4 | 49 7 6 / 28 12 8 6 |

In the English episode the sweep on the 18 min excerpt shows the same pattern as the synthetic one: lower thresholds
give more, smaller clusters; higher ones collapse towards one dominant speaker (wespeaker at 0.8: 98% one speaker).
**Whether any of these counts is right is exactly what the review sheets (below) are for.** Wrongly merged / split
speakers on real audio are unknown until the owner listens. Wrongly-merged cannot be seen from the counts: a
dominant cluster of 50-70% of an English panel show probably contains more than one person.

## Speed and resources (Mac Docker CPU, 4 threads, one run at a time)

| file | min | embedder | process s | x realtime | peak RSS MB |
|---|---|---|---|---|---|
| English | 82.8 | wespeaker-r34 | 695 | **7** | 1643 |
| English (first 40) | 40 | campplus-zh-en | 168 | 14 | 1464 |
| English (first 40) | 40 | eres2net-en | 331 | **7** | 1699 |
| English (first 40) | 40 | titanet-s | 138 | 17 | 1685 |
| Arabic (first 40) | 40 | campplus-zh-en | 148 | 16 | 1374 |
| Arabic | 14.4 | campplus / titanet-s | 52 / 48 | 16 / 18 | 530 / 704 |
| Arabic | 26.2 | campplus / titanet-s | 91 / 82 | 17 / 19 | 1221 / 1486 |

- Cold model load is **0.1-0.2 s** (the cost is the processing, not the load).
- **Bar >= 20x realtime: not met** by any embedder (best 19x, titanet-s / campplus; ERes2Net and the full-length wespeaker
  run 7x). Sweep runs at 2 threads shared with other jobs showed RTF 0.14. Contended machine, so likely pessimistic; a run with 8 threads and an idle VM was not done.
- **Memory grows with duration, about 55 MB per audio minute** (530 MB at 14 min, 1.2-1.5 GB at 26 min, 1.4-1.7 GB at 40 min).
  The full-episode runs of CAM++, ERes2Net and TitaNet-S on the 82.8 min file and CAM++/TitaNet-S on the 80 min Arabic file were
  **killed (exit 137, out of memory) in the 7.75 GB VM** while other projects were running; only wespeaker finished (1.6 GB).
  Long recordings therefore need windowed processing in the app (or a bigger VM), which is more code than "one call".

## Verdict against the section 3.4 bars

| Bar | Result |
|---|---|
| Licence, no NC, attribution | Pass (TitaNet-S card wording to re-check) |
| No runtime network | Pass (models baked, `--network none`) |
| F1 2-person real >= 90% / F2 meeting >= 80% | **Unknown** (no ground truth; needs the owner sheets) |
| Arabic gap <= 5 points (synthetic) | Not proven (+14/+21 CAM++, negative TitaNet-S; optimistic fixtures) |
| Mac speed >= 20x | **Not met** (7-19x on a contended VM) |
| Image growth <= 300 MB | Pass (~90 MB) |
| EER at 10 s <= 5% | Not measured |

## Recommendation (provisional, pending the owner's sheets)

1. **Stay with C1 (small, permissive, no torch) and test further before spending on C2/GPU.** Pick **TitaNet-S** as the
   default embedder (fastest at 17-19x, 5 real speakers >= 5% on the episode, best synthetic AR and exact counts at 0.8) with
   **WeSpeaker ResNet34** as the second opinion (found exactly 4 on the full episode at 0.5 but is brittle: one-speaker
   collapse at >= 0.7). CAM++ and ERes2Net lose on speed/accuracy and are dropped unless the sheets say otherwise.
2. **Threshold:** 0.6 for TitaNet-S as the starting default (synthetic AR 4.2, EN 12.6), **always overridable by a
   speaker-count hint** (`num_clusters`), which the plan already has in the Re-run popover; the count hint is what turns
   over-/under-splitting into a one-click fix.
3. **Post-process:** fold clusters under ~5% of talk into the nearest centroid (the sweeps show 20-50 labels for 3-5 real
   people, nearly all fragments of the top few).
4. **Long files:** process in windows (<= ~30 min) with a shared centroid merge, or stream embeddings, to stay under ~2 GB.
5. Re-evaluate the "CPU in app, >= 20x" bar: with titanet-s at ~18x on a contended VM it may pass on idle 8 threads, but the
   laptop run decides. If the sheets show merged speakers, escalate to **C2** (needs the HF terms) before the GPU route.

## Owner review sheets (open in a browser; clips are embedded, works offline)

In `qa/spikes/speakers/out/sheets/`:

- `en-lup692-wespeaker-r34.html` (full episode, 5 labels)
- `en-lup692-first40-titanet-s.html` (7 labels)
- `ar-aldawahi-first40-campplus.html` (7 labels)
- `ar-newrec1-titanet-s.html` (6 labels)
- `ar-newrec2-titanet-s.html` (9 labels)

Each label has up to 3 clips of <= 8 s spread over the file, its share of talk, and the question "is this one person?"
(yes / no, mixed / same as another label). For the English episode the owner can also confirm: 4 people? is a host split in two?

## Still open

- **C2 pyannote community-1:** hook ready (`docker build --secret id=hf_token,env=HF_TOKEN --build-arg WITH_C2=1`, `run.py --engine pyannote`, both **untested**); needs the owner to accept the HF terms. Token is a build secret, never written to a layer.
- **Laptop CPU and RTX 4070 runs (LAPTOP REQUIRED).** Mac 8-thread / idle-VM re-run.
- **Fingerprint EER (3/5/10/30 s), short far-field clips:** not run (needs same-person labels; use the owner-confirmed clusters from the sheets).
- **WDER and segment straddling (Whisper words):** not run, the spike has no Whisper; decide S1b once alignment is built.
- **Echo (F4), F3/F4 call recordings, F5 owner voice:** no such recordings provided yet.
- Real-file accuracy (all of it) waits on the owner's sheet answers; synthetic fixtures with TTS voices instead of espeak.
