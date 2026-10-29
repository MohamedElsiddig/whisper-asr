# Laptop guide: P11 Parakeet and P10 Wyoming on the Linux laptop

For the **Linux laptop's Claude Code session** (RTX 4070 8 GB, the live CUDA worker, LM Studio, the app on `:8010`).
Written 2026-10-29 from the tech-lead's plan, checked against CLAUDE.md, `docs/HANDOFF.md`, `docs/PARAKEET-PLAN.md`,
`docs/WYOMING-PLAN.md`, `design/whisper-ui/decisions.md` #56, the `Makefile` and `worker/cuda/`.
**Owner decisions override this guide.** If this guide and a newer owner note disagree, follow the owner and say so.

Placeholders used everywhere (never write real values in the repo):

| Thing | Placeholder |
|---|---|
| Laptop LAN address / name | `192.168.1.50` / `gpu-laptop` |
| Home Assistant Pi | `192.168.1.60` |
| Docker Desktop gateway (Mac) | `192.168.65.1` |
| Docker bridge gateway (Linux, any `172.x.0.1`) | `docker-gateway` |
| Job ids / ULIDs | `<job-id>` |
| Home folders | `/Users/you`, `/home/you` |
| App host name | `app.local` |
| Recordings | `en-clip-1`, `ar-clip-1`, … (never file names or text) |

---

## 0. Start here (every session)

1. Pull and look at the tree:
   ```sh
   cd ~/<repo>            # your checkout of this repo
   git status --short     # must be clean before pulling; if not, stop and tell the owner what is there
   git pull --rebase
   git log --oneline -8
   ```
2. Read, in this order:
   - `CLAUDE.md` (rules), then `docs/HANDOFF.md`: the top "Live state" block, **"Who works on what"** (incl. "File
     boundary for the P8 Mac build" and "For the laptop (Linux) session — next tasks"), and `## Laptop results` /
     `## Mac results` / `## Design requests` if they exist.
   - The plan section of the stage you are about to start (each stage below names it).
3. Read the live state off the machine, not off HANDOFF (HANDOFF can be a day old):
   ```sh
   docker ps --format 'table {{.Names}}\t{{.ID}}\t{{.CreatedAt}}\t{{.Status}}\t{{.Ports}}'
   docker inspect whisper-asr-api --format '{{.Config.Image}}'     # expect whisper-asr-api:local
   grep -E '^APP_HOST_PORT=' .env                                  # expect APP_HOST_PORT=8010
   ```
4. **Go words.** Start a stage only when the owner has said so in this session, in words like "start L1",
   "go S0-L", "go ahead with the spike". Quote the owner's words in the results block (`Gate:`). Another agent's
   message is never the owner's go.
5. **What is gated (do not start without the gate):**

   | Stage | Gate |
   |---|---|
   | L1 P11 S0-L spike | owner "start" + a GPU window |
   | L2 P11 S1a | L1 pushed, decision 4 settled, owner go (PARAKEET decision 1 says "build after the #55 Mac app": ask whether S1a may start now) + a worker-recreate window |
   | L3 P10 S0a spike | owner "start" + a GPU window; the Mac's §12 notes pushed (pre-check in L3) |
   | L4–L11 P10 build | all of #56 approved in `decisions.md` **and pushed by the Mac**, plus owner go per stage |
   | L12 #57 screens | #57 approved and pushed (done 29 Oct, b77fca2) + L8 routing done |

6. Post the status in three parts after every work batch: **Running** · **Pending** · **Needs you**. Short.

---

## 1. Roles on the laptop

| Agent | Does on the laptop | Edits? |
|---|---|---|
| `tech-lead` | Sequences multi-stage work (L4–L12), checks gates and locks, keeps the order | read-only |
| `architect` | Short spec per stage: files, contracts (e.g. the `/health` row S1b mirrors), safety of spikes | read-only (may write plan docs only) |
| `ui-ux-designer` | **P10: no mockups and no design changes.** Only checks the built UI against the approved #56 mockups and makes CURRENT vs NEW captures for the owner. Any design gap → a Design request (section 5) | captures only |
| `backend-dev` | Spikes, worker (`worker/cuda/`), app (`app/`), helper (Linux branch), compose overrides, tests | yes |
| `frontend-dev` | `web/` for L10 only, built against approved mockups | yes |
| `qa-engineer` | Independent verification: suites, live checks, measurements with real `~/Downloads` recordings | yes (tests, QA scripts) |
| `code-reviewer` | Reviews every diff before each commit; Critical/Warning go back to the implementer | read-only |

The implementer is never the only verifier. Name the agent at every step in your updates.

**Design rule (owner):** every mockup or design change for Wyoming, Home Assistant, the conversation proxy or the
Connections tab is done by the **Mac session** (its `ui-ux-designer` + the owner's design review there). The laptop
never creates or edits files in `design/whisper-ui/mockups/`, `design/whisper-ui/changes/` or the #56 rows of
`decisions.md`.

---

## 2. Golden rules

### 2.1 Docker only
- Build, test and run in Docker. Nothing is installed on the host (no pip, npm, apt).
- App tests: `make test` (pytest in the app image).
- CUDA worker tests (no GPU, no network), from `worker/cuda/` README:
  ```sh
  cd worker/cuda
  docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
    whisper-asr-api:local -m unittest discover -s tests -v
  ```
  (unittest, not pytest; run against a freshly built image when `Dockerfile.api` changed.)
- Helper tests: `sh worker/test_host_helper.sh`.
- Review/screenshot scripts: `design/whisper-ui/tools/run.sh <script.cjs> …` (image `whisper-asr-tools`, Node
  22.23.4). Never host Node, never the official Playwright image.
- **Never `docker compose up` in `worker/cuda/` for a spike.** Spikes run as their own `docker run --rm --name …`.
- **Never `make dev` on the laptop for a spike:** it runs `docker compose stop app`, which takes the live app on
  `:8010` down.

### 2.2 No paid calls, no owner keys
- No paid LLM calls without the owner's approval. Never use the owner's provider keys (OpenCode Go etc.) in tests:
  fake providers, `qa/fake_llm.py`, `qa/fake_oai.py`, fake LM Studio transports.
- LM Studio on the laptop is local (not paid) but shared with Hermes: never unload a model while it is generating.

### 2.3 The worker token
- It lives in the repo `.env` as `WORKER_TOKEN`. Load it into a shell variable; never print it, never put it on a
  command line that gets logged, never commit output that contains it:
  ```sh
  WT=$(sed -n 's/^WORKER_TOKEN=//p' .env | tail -n 1 | tr -d '"')
  curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9000/health                       # 401
  curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WT" http://127.0.0.1:9000/health  # 200
  ```
- Into a container: `-e WORKER_TOKEN` (name only, the value comes from the exported shell variable):
  `export WORKER_TOKEN="$WT"; docker run … -e WORKER_TOKEN …`.
- Never `set -x` in a shell that holds it.

### 2.4 Sanitize before every push (copy-paste)
Run from the repo root, after the commit, before `git push`. GNU grep on Linux.
```sh
git fetch origin
R=origin/main..HEAD
git log --format=%B $R > /tmp/out-msgs.txt
git diff $R | grep '^+' | grep -v '^+++' > /tmp/out-added.txt
cat /tmp/out-msgs.txt >> /tmp/out-added.txt
F=/tmp/out-added.txt
# 1. private IPs other than the placeholders
grep -nE '\b(10\.[0-9]+\.[0-9]+\.[0-9]+|172\.(1[6-9]|2[0-9]|3[01])\.[0-9]+\.[0-9]+|192\.168\.[0-9]+\.[0-9]+)\b' $F \
  | grep -vE '192\.168\.1\.(50|60)\b|192\.168\.65\.1\b'
# 2. LAN host names (app.local is the placeholder)
grep -nE '[A-Za-z0-9-]+\.(local|lan|home|internal)\b' $F | grep -vE 'app\.local|host\.docker\.internal'
# 3. home folders (separate grep -P: the lookahead needs PCRE)
grep -nP '/Users/(?!you\b)[A-Za-z0-9._-]+' $F
grep -nP '/home/(?!you\b)[A-Za-z0-9._-]+' $F
# 4. job ids / ULIDs (26 chars, Crockford base32)
grep -nE '\b[0-9A-HJKMNP-TV-Z]{26}\b' $F
# 5. keys and tokens
grep -nE 'sk-[A-Za-z0-9_-]{16,}|hf_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer [A-Za-z0-9._-]{16,}' $F
[ -n "$WT" ] && grep -nF "$WT" $F
# 6. this machine's real name
grep -niF "$(hostname)" $F
```
- Every command must print **nothing**. A hit → replace it with the placeholder from the table at the top, amend,
  re-run. Transcript text from recordings never goes in at all (numbers only).
- A Docker bridge address (`172.17.0.1`, `172.18.0.1`, …) is written as `docker-gateway`, not as the number.
- **If a real value is already in a pushed commit (history), stop and ask the owner before pushing anything.**
- Then: `git pull --rebase` (the Mac may have pushed), re-run the scan if the rebase brought changes, `git push`.
- Never force-push without the owner.

### 2.5 Locks on shared files
Before editing a shared file, add a LOCK line to HANDOFF under "Who works on what", commit and push it **first**:
```
LOCK <path> — laptop — <stage id> — since <YYYY-MM-DD HH:MM +04>
```
Example: `LOCK web/src/pages/System.tsx — laptop — L10 — since 2026-11-03 10:00 +04`.
- Shared files: `web/src/pages/System.tsx`, `worker/host-helper.sh`, `app/src/whisper_app/host.py`,
  `app/src/whisper_app/dictate_api.py`, `scripts/install-helper-service.sh`, `docs/HANDOFF.md` (append-only, see 5),
  `docs/whisper-asr-checklist.md` (your rows only).
- A file with a Mac LOCK line: do not touch it; wait or ask.
- `System.tsx`: whoever locks first finishes and pushes, then removes the line.
- Remove your LOCK line in the commit that finishes the stage.
- **Today (29 Oct) the Mac has uncommitted P8 work** in `worker/host-helper.sh`, `scripts/install-helper-service.sh`,
  `worker/test_host_helper.sh`, `worker/test_setup.py` and `dictate/mac/helper-launcher/`. Treat them as locked by the
  Mac until it pushes and says so in HANDOFF.

### 2.6 Never touch
- `dictate/mac/`, the darwin branches of `worker/host-helper.sh`, `scripts/install-helper-service.sh`,
  `app/src/whisper_app/host.py`, `dictate_api.py`, `web/src/components/DictationCard.tsx`, `worker/dictate-install-mac.sh`.
- `homelab/docker/whisper-asr-api` (frozen, unsanitised): never edit, sync from or copy from it.
- P10 design files: `design/whisper-ui/mockups/p56-*`, `changes/56*`, the #56 rows in `decisions.md`.
- `docs/WYOMING-PLAN.md` and `docs/PARAKEET-PLAN.md`: do not rewrite them; record findings in HANDOFF. (One known
  mismatch: WYOMING-PLAN §9 says S0a uses `:10300`/`:10302`; the owner's decision 5, HANDOFF and #56 say
  **10310/10312** during the migration. Use 10310/10312; leave §9 for the Mac/owner to correct.)

### 2.7 Redeploy checklist (after every built stage + commit)
Order matters (worker README "Deploying a change", #50 S0): **app first**, then the worker.
```sh
# 0. rollback point for the worker image
docker tag whisper-asr-api:local whisper-asr-api:pre-<stage>
# 1. app
docker compose up -d --build app
# 2. CUDA worker, only when worker/cuda/ changed. Pin the image name: compose's default without WORKER_IMAGE
#    is the Docker Hub name, not the local build.
cd worker/cuda
WORKER_IMAGE=whisper-asr-api:local docker compose --env-file ../../.env build whisper-asr-api
WORKER_IMAGE=whisper-asr-api:local docker compose --env-file ../../.env up -d --force-recreate --no-build whisper-asr-api
cd ../..
# 3. verify
docker ps --format 'table {{.Names}}\t{{.ID}}\t{{.CreatedAt}}\t{{.Status}}'   # created after the commit time
git log -1 --format='%h %ci'
curl -s -o /dev/null -w 'app %{http_code}\n' http://127.0.0.1:8010/api/health      # 200 (401 = password on)
curl -s -o /dev/null -w 'worker %{http_code}\n' -H "X-Worker-Token: $WT" http://127.0.0.1:9000/health  # 200
docker inspect whisper-asr-api --format '{{.Config.Image}}'                        # whisper-asr-api:local
```
- `--env-file ../../.env` is mandatory: without it the worker comes back **unauthenticated**.
- Smoke: one real transcription through the app (`http://127.0.0.1:8010/v1/audio/transcriptions`, `en-clip-1`),
  report only the status code, seconds and character count.
- Not healthy within ~60 s: roll back first (`docker tag whisper-asr-api:pre-<stage> whisper-asr-api:local`, recreate
  as in step 2 without the build), then report.
- `dictate/linux` changed: reinstall with `worker/dictate-install.sh` and restart the tray app.
- Report the container IDs, creation times and what is live.

### 2.8 GPU windows
The live worker serves Hermes STT and the app; LM Studio serves Hermes too. Before any GPU measurement:
```sh
curl -s -H "X-Worker-Token: $WT" http://127.0.0.1:9000/api/stats \
  | python3 -I -c 'import json,sys; print("active:", json.load(sys.stdin).get("active"))'   # expect empty / None
curl -s 'http://127.0.0.1:8010/api/jobs?status=running&limit=5' \
  | python3 -I -c 'import json,sys; print("running jobs:", len(json.load(sys.stdin)["items"]))'  # expect 0
curl -s 'http://127.0.0.1:8010/api/jobs?status=queued&limit=5' \
  | python3 -I -c 'import json,sys; print("queued jobs:", len(json.load(sys.stdin)["items"]))'   # expect 0
nvidia-smi --query-gpu=memory.used,memory.total,utilization.gpu --format=csv
```
Ask the owner to confirm LM Studio is not answering anyone. If a request arrives during the window: stop, let it
finish, retry later.

### 2.9 Checklist rows
- Only the laptop's rows (P10, P11 lines) in `docs/whisper-asr-checklist.md`. `git pull --rebase` right before
  editing (the Mac edits the same file).
- Build: `python3 -I scripts/docs/build_checklist.py --md docs/whisper-asr-checklist.md --html docs/whisper-asr-checklist.html --artifact <scratchpad>/whisper-asr-checklist.html`
- ✅ only for what is live and verified. Republishing to the shared artifact is done by the Mac: write
  "checklist republish pending (Mac)" in the results block.

### 2.10 Pipeline per stage
- Build stages: `architect` → (`ui-ux-designer` check, UI stages only) → `backend-dev`/`frontend-dev` →
  `qa-engineer` → `code-reviewer` → fixes + re-review → redeploy → commit → sanitize → push.
- Spikes: `architect` (short spec) → `backend-dev` → `qa-engineer` → `code-reviewer` (scripts + results only).
- One commit per verified stage, docs and checklist included. End commit messages with your session's attribution line.

---

## 3. Stages

### L1 — P11 S0-L: Parakeet spike (S)

> **Image size (owner, 29 Oct):** follow `docs/PARAKEET-PLAN.md` §3.3 "Image-size rules" — CPU int8 uses the plain
> `onnxruntime` wheel, never a second CUDA runtime, `--no-cache-dir --no-deps` pins, nothing baked, and report the
> Parakeet layer size from `docker history`. Targets: CPU ≤ +150 MB, GPU ≤ +400 MB over 6.12 GB; above → stop and ask.


**Goal.** Settle PARAKEET decision 4 (CPU int8 vs GPU fp32) and the image pins. Measure: ORT CUDA major (cu12 vs
cu13) vs the base's cuBLAS 12.9 / cuDNN 9; missing libs; image size delta from 6.12 GB; fp32 CUDA VRAM peak alone and
next to a resident Large-v3; latency int8 CPU vs fp32 CUDA on 3/5/10 s English clips; ×realtime on a 15-min chunk
with VAD; whether int8 on the CUDA EP falls back to CPU; the Silero VAD repo id.
Plan: `docs/PARAKEET-PLAN.md` §2.3–2.5, §3.3, §8 (S0-L), §10 decision 4.

**Entry gate.**
- Owner: "start L1" + OK for a GPU window. Quote it.
- Pre-checks: section 2.8 all idle; `docker image inspect whisper-asr-api:local >/dev/null && echo ok`;
  `df -h /var/lib/docker` (need ~2 GB for the image delta + ~3 GB for weights).

**Steps.**
1. `architect`: one-page spike spec against §2.3–2.5: files, the decision 4 rule, the abort rule.
2. `backend-dev`: create `qa/spikes/parakeet/`:
   - `Dockerfile`: `FROM whisper-asr-api:local`, `pip install onnx-asr==0.12.0 onnxruntime-gpu==<version>` into
     `/usr/src/.venv` (try the CUDA-12 build first, per §3.3).
   - `spike.py`: loads `nemo-parakeet-tdt-0.6b-v2` int8 on `CPUExecutionProvider` and fp32 on
     `CUDAExecutionProvider`, `with_vad(load_vad("silero"))`, times 10 warm + 1 cold runs, prints JSON numbers only.
   - `clips.sh`: ffmpeg (inside the container) cuts 3/5/10 s and one 15-min English window from `~/Downloads`
     recordings to 16 kHz mono, into a scratch dir outside the repo.
3. `backend-dev`: build only:
   ```sh
   docker build -t parakeet-spike:local qa/spikes/parakeet
   docker image inspect parakeet-spike:local --format '{{.Size}}'      # vs whisper-asr-api:local
   docker run --rm --entrypoint sh parakeet-spike:local -c \
     'f=$(/usr/src/.venv/bin/python3 -c "import onnxruntime,os;print(os.path.dirname(onnxruntime.__file__))"); \
      for s in $f/capi/libonnxruntime_providers_cuda.so; do readelf -d $s | grep NEEDED; ldd $s | grep "not found"; done'
   ```
4. `qa-engineer`: run (no published port, own scratch model dir):
   ```sh
   mkdir -p ~/parakeet-spike/{models,clips}
   docker run --rm --gpus all --name parakeet-spike \
     -v ~/parakeet-spike/models:/models -v ~/parakeet-spike/clips:/clips:ro \
     -e HF_HOME=/models parakeet-spike:local /usr/src/.venv/bin/python3 /spike/spike.py
   ```
   In a second shell, sample VRAM every 0.5 s: `nvidia-smi --query-gpu=memory.used --format=csv -lms 500`.
   For "next to Large-v3": load Large-v3 in the **live** worker with one short `/v1` call (`model=large-v3`), then run
   the fp32 pass; record the peak sum against 8 GB.
5. `qa-engineer`: decide decision 4: **CPU int8** if 5 s clip p50 ≤ 500 ms **and** 15-min chunk ≥ 15× realtime;
   else GPU fp32.
6. `code-reviewer`: reviews `qa/spikes/parakeet/*` and the results (no secrets, no clip text, no paths).
7. Clean up: `docker image rm parakeet-spike:local`; keep `~/parakeet-spike/models` only if the owner wants it (it is
   outside the repo).

**Deliverables.** `qa/spikes/parakeet/{Dockerfile,spike.py,clips.sh}`, the results block in HANDOFF.

**Verification.**
```sh
docker ps -a --filter name=parakeet-spike --format '{{.Names}}'    # empty
docker ps --filter name=whisper-asr-api --format '{{.ID}} {{.CreatedAt}}'  # same ID/time as before
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WT" http://127.0.0.1:9000/health   # 200
```

**Commit.** `P11 S0-L: Parakeet spike results (decision 4 = <cpu|cuda>)`. No redeploy. Sanitize, push.

**Stop and ask if:** only a CUDA-13 ORT works; image > ~7.5 GB; Parakeet fp32 + Large-v3 do not fit 8 GB; the
verdict is within 10 % of a threshold; the live worker gets a request during the window (abort, retry later).

**For the Mac:** "decision 4 = <cpu|cuda>, ORT pin = <x>, image +<n> GB" — nothing blocking.

---

### L1b — P10 S0b: LFM3-Audio spike (S) — parallel with L1 (owner, 29 Oct: "important, in parallel with Parakeet")

Goal: prove how **LM Studio** takes audio for **LFM3-Audio-2B** (Q8_0 + F16 mmproj) and measure it on the 8 GB card —
WYOMING-PLAN S0b. Find which endpoint accepts audio (OpenAI chat `input_audio` content part / LM Studio's own REST /
other; verify against LM Studio's docs and the running version), the prompt that yields a plain transcript, latency
on 3/5/10 s English clips (p50/p95, cold + warm), **VRAM at 8192 vs 20480 context** (owner observed ~3.3 GB at 20k —
record every LM Studio load option used: flash attention, KV-cache type, mmproj offload), punctuation, proper-noun
misses, and that **Arabic is refused/flagged** (owner: Arabic failed every prompt). Reuse the #54 residency calls (load
only if needed, unload what we loaded). Never touch LM Studio while it answers Hermes; GPU window like L1; run L1 and
L1b in **separate** GPU windows so the numbers don't mix.
Agents: architect (spec) → backend-dev (`qa/spikes/lfm3/` scripts against LM Studio on the laptop, no app changes) →
qa-engineer (independent rerun + nvidia-smi) → code-reviewer (scripts + results for leaks). Results block
`L1b — P10 S0b`; stop and ask if LM Studio has no audio path (then LFM3 is parked, as the plan says) or VRAM at 20k
is far from 3.3 GB. For the Mac: the endpoint + prompt + numbers.

### L2b — LFM3-Audio engine (M) — parallel with L2, after L1b passes

Goal: LFM3-Audio as a selectable **English-only** STT engine through LM Studio, usable by Wyoming listeners and
`/v1/audio/transcriptions` (`model=lfm3-audio`), with Turbo fallback on timeout (decision 8 budget, default 5 s),
configurable context (default 20480), #54 residency (load only if needed, never evict others, memory pre-check),
strict refusal of non-English, and the same segment shape as Whisper (no word timestamps). Files: an app-side engine
module next to the LM Studio client (e.g. `app/src/whisper_app/lfm3_audio.py`) + routing in `models.py`/`runner.py`
(coordinate with L8 — same files; one lock), tests with a fake LM Studio, API-CONTRACT section. Pipeline: architect →
backend-dev → qa-engineer → code-reviewer → redeploy → commit → push. QA: the **side-by-side comparison** Parakeet vs
LFM3 vs Turbo on the same English clips (WER where a reference exists, latency, memory), results in HANDOFF — the owner
picks the English listener default from it. UI for the engine picker is in the approved #56 (56e) — no new design.

### L2 — P11 S1a: CUDA Parakeet engine (M)

> **Image size (owner, 29 Oct):** follow `docs/PARAKEET-PLAN.md` §3.3 "Image-size rules" — CPU int8 uses the plain
> `onnxruntime` wheel, never a second CUDA runtime, `--no-cache-dir --no-deps` pins, nothing baked, and report the
> Parakeet layer size from `docker history`. Targets: CPU ≤ +150 MB, GPU ≤ +400 MB over 6.12 GB; above → stop and ask.


**Goal.** `parakeet-tdt-0.6b-v2` selectable in the CUDA worker: own CPU-Parakeet lock; strict
`400 language_unsupported` / `task_unsupported`; `/health` rows gain `engine`, `languages`, `licence`, `provider`;
`/v1/models`; download/unload/remove per id; `PARAKEET_PROVIDER` default from L1.
Plan: PARAKEET-PLAN §3.3, §4.2, §5, §6 (worker rows), §8 (S1a), §9 items 5–6.

**Entry gate.**
- L1 pushed, decision 4 written in HANDOFF.
- Owner go for S1a (ask: decision 1 put the build after the #55 Mac app; may it start now?) + OK for a worker
  recreate window (Hermes STT is down a few seconds).
- No LOCK on `worker/cuda/` by the Mac: `grep -n 'LOCK worker/cuda' docs/HANDOFF.md` → nothing.

**Steps.**
1. `architect`: confirm the file list and freeze the `/health` row contract (exact keys and values) that the Mac's
   S1b will mirror. Write it into the results block.
2. `backend-dev`:
   - `worker/cuda/parakeet.py` (new): `ParakeetEngine` (lazy `onnx_asr` import, provider/precision, VAD +
     timestamps, segments shaped like faster-whisper's).
   - `models.py` (engine/languages/licence fields, the row, int8 vs fp32 allow patterns), `modelcache.py` (load by
     engine; CPU skips the VRAM pre-flight), `server.py` (dispatch, CPU lock, 400s, `/health`, `/v1/models`),
     `downloader.py` (Silero with the model, per-model allow patterns).
   - `Dockerfile.api`: the L1 pins (+ cufft/curand + `LD_LIBRARY_PATH` only if L1 showed they are needed).
   - `docker-compose.yaml`: `PARAKEET_PROVIDER: ${PARAKEET_PROVIDER:-<L1 value>}` **and** a bind mount
     `./parakeet.py:/work/parakeet.py:ro` next to the other modules (every module is mounted; a missing mount means
     a stale copy from the image).
   - `worker/cuda/tests/test_parakeet.py` (fake `onnx_asr`).
   - `docs/API-CONTRACT.md` "Parakeet (P11)", `worker/cuda/README.md` row with the CC-BY-4.0 credit.
3. `qa-engineer`:
   - Build, then the full CUDA suite (2.1) on the new image: all pass, no regressions.
   - Before/after: Turbo and Large-v3 output byte-identical on `en-clip-1` and `ar-clip-1` (compare hashes, not text).
4. `code-reviewer`: diff review. Critical/Warning → `backend-dev` → `qa-engineer` reruns.
5. Redeploy (2.7, tag `pre-p11`). Then `qa-engineer` live checks:
   ```sh
   curl -s -H "X-Worker-Token: $WT" http://127.0.0.1:9000/health | python3 -I -c \
     'import json,sys; print([m for m in json.load(sys.stdin)["models"] if "parakeet" in str(m)])'
   curl -s -X POST -H "X-Worker-Token: $WT" -H 'content-type: application/json' \
     -d '{"model_id":"parakeet-tdt-0.6b-v2"}' http://127.0.0.1:9000/download       # 202 (400 unknown, 403 not allowlisted)
   curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WT" \
     -F file=@<scratch>/en-clip-1.wav -F model=parakeet-tdt-0.6b-v2 http://127.0.0.1:9000/v1/audio/transcriptions  # 200
   curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WT" \
     -F file=@<scratch>/ar-clip-1.wav -F model=parakeet-tdt-0.6b-v2 -F language=ar \
     http://127.0.0.1:9000/v1/audio/transcriptions                                   # 400
   ```
   The Parakeet and Silero repos must be in `WHISPER_DOWNLOAD_ALLOWLIST` (compose) or `/download` answers 403. Also: a CPU Parakeet call during a
   Large-v3 chunk does not wait; VRAM unchanged with `cpu`; Hermes STT still answers.

**Deliverables.** The files above + results block + checklist row (P11: "S1a laptop live").

**Verification.** CUDA suite N passed; live `/health` row present with the frozen keys; 200/400 as above; worker
image `whisper-asr-api:local`, container created after the commit.

**Commit.** `P11 S1a: CUDA Parakeet engine (parakeet-tdt-0.6b-v2, provider <cpu|cuda>)`. Sanitize, push.

**Stop and ask if:** any Whisper regression; worker not healthy in ~60 s (roll back first); size/VRAM differ from
L1 by > 10 %; the P11 S2 owner question (section 6) is still open when L2 is done.

**For the Mac:** "S1a DONE, `/health` row keys = <list>, worker id `parakeet-tdt-0.6b-v2`, provider <x>" → the Mac
starts S1b and mirrors the keys.

---

### L3 — P10 S0a: Wyoming spike (S)

Can run beside L1/L2 when the GPU windows do not overlap.

**Goal.** (1) a `wyoming==1.10.2` client gets `Info` with exactly `["en"]` / `["ar"]` and one `Transcript` from
ports **10310** and **10312**; (2) the caller address seen inside the container for a LAN client on Linux (real IP
or `docker-gateway`); (3) a range publish on a specific LAN IP; (4) which ports in 10300–10320 are free; (5) the Smart
swap cost on the 8 GB card: unload Large-v3 ↔ reload qwen3.8-4b both ways, incl. a Large-v3 cold load inside an
Arabic command; (6) a `:10320` logging stub records which endpoints HA's Local LLMs plugin calls (method + path
only) and refuses 1234 and the Wording base-URL port; (7) LM Studio reachable from the Docker bridge.
Plan: WYOMING-PLAN §2, §3.5, §5.1, §9 (S0a), §12 owner notes.

**Entry gate.**
- Owner "start L3" + a GPU window (2.8) for item 5. Owner hands on HA (`192.168.1.60`) for the optional HA step.
- The Mac's §12 notes and #56 rows must be pushed (today they are uncommitted on the Mac):
  ```sh
  grep -c 'Proxy on both platforms' docs/WYOMING-PLAN.md        # ≥ 1, else ask the Mac to push
  grep -n '^| 56m' design/whisper-ui/decisions.md                # present
  ```
- Ports free: `ss -ltnp | grep -E ':(103[0-2][0-9])\b'` → note what holds 10300/10302 (old HA services); 10310–10320
  must be free.
- S0b (LFM3 through LM Studio) is its own stage **L1b**, run in parallel (owner said yes, 29 Oct).

**Steps.**
1. `architect`: short spike spec + stub-proxy safety: allowlist, a key, never touch `:1234`, never unload while LM
   Studio is generating.
2. `backend-dev`: `qa/spikes/wyoming/`: `Dockerfile` (python slim + `wyoming==1.10.2`), `server.py` (capped
   framing, two listeners, logs peer IP + port + duration only, forwards audio to the live worker `/v1` with the
   token), `client.py`, `proxy_stub.py` (logs method + path, answers 404, refuses to bind 1234), `swap_cost.py`.
3. `backend-dev`: build and run, publishing **on the LAN address only** (not 0.0.0.0; enter the real address on the
   machine, never in the repo):
   ```sh
   docker build -t wyoming-spike:local qa/spikes/wyoming
   export WORKER_TOKEN="$WT"
   docker run --rm -d --name wyoming-spike --add-host host.docker.internal:host-gateway \
     -p 192.168.1.50:10310-10319:10310-10319 -p 192.168.1.50:10320:10320 \
     -e WORKER_TOKEN -e WORKER_URL=http://host.docker.internal:9000 wyoming-spike:local
   ```
4. `qa-engineer`:
   - `ss -ltnp` before/after; `:8010` and `:9000` bindings unchanged.
   - Library client from a Docker container on the laptop: 5 s EN to 10310, 5 s AR to 10312 → `Info` languages +
     one `Transcript` each (log the character count, not the text).
   - Peer IP: a client on the laptop itself goes through docker-proxy and shows `docker-gateway` — that is not the
     answer. The real test is from another machine: the Pi (owner) or the Mac as a LAN client (the Mac runs it).
   - LM Studio from the bridge: `docker run --rm --add-host host.docker.internal:host-gateway curlimages/curl -s
     http://host.docker.internal:1234/v1/models -o /dev/null -w '%{http_code}\n'` → 200 (else LM Studio must serve on
     the network, as Clean up needs).
   - Swap cost, 5 runs each way, `nvidia-smi` sampled: LM Studio `POST /api/v1/models/unload` / `/load`
     (qwen3.8-4b) and worker `POST /models/large-v3/unload` + a `/v1` call that reloads Large-v3. Record seconds and
     GB freed, p50/max.
   - Optional (owner): add the 10320 stub as the Local LLMs base URL in HA once; record the paths it calls.
5. `code-reviewer`: spike + results (the spike is never merged into the app).
6. Clean up: `docker stop wyoming-spike; docker image rm wyoming-spike:local`; restore the LM Studio model the owner
   had loaded.

**Deliverables.** `qa/spikes/wyoming/*` + results: Info/Transcript ok, Linux peer IP (real or `docker-gateway`),
free-port table, swap-cost table, HA plugin endpoints, LM Studio bind finding.

**Verification.** `docker ps -a --filter name=wyoming-spike` empty; app and worker IDs unchanged; `ss -ltnp` shows
10310–10320 free again.

**Commit.** `P10 S0a: Wyoming spike results`. No redeploy. Sanitize (peer IPs → `192.168.1.60` / `docker-gateway`),
push.

**Stop and ask if:** the Linux peer IP is the gateway for a LAN client (breaks the allowlist design, §5.1);
10310–10320 not free; the swap cost blows the 1.2–2 s command budget (ask: keep Smart, pre-load via the proxy, or
Turbo for Arabic); the plugin calls endpoints outside the approved proxy surface (§12); LM Studio is unreachable
from the bridge.

**For the Mac:** "S0a DONE, peer IP Linux = <real|docker-gateway>, swap cost = <p50/max>, proxy endpoints = <list>"
→ the Mac runs its half (Docker Desktop peer IP, expected `192.168.65.1`; publish on a specific IP; LAN client against
`192.168.1.50:10310`) and folds the numbers into the #56 review.

---

### L4–L12 — the P10 build and the #57 screens (GATED)

**Gate for every stage:** every #56 row (56b–56l, 56n; 56m option A is approved) reads **approved** in
`design/whisper-ui/decisions.md`, pushed by the Mac, plus the owner's go for that stage. Check:
```sh
git pull --rebase
grep -E '^\| 56[a-n] ' design/whisper-ui/decisions.md | grep -ci proposed     # must print 0
```
`tech-lead` sequences. Each stage: one commit, redeploy (2.7), results block. Same entry pre-checks as above
(locks, ports, idle). Plan: WYOMING-PLAN §3, §5, §6, §7, §9, §10, §12.

| # | Stage | Agents | Key files | Verification |
|---|---|---|---|---|
| L4 | P10 S1 core + Whisper engine | architect → backend-dev → qa → reviewer | `app/src/whisper_app/wyoming.py`, `utterance.py`, `app/tests/test_wyoming_protocol.py`, `test_wyoming_server.py`, test deps `wyoming==1.10.2` (tests only) | `make test`; §10.1/§10.2; no transcript text in any log |
| L5 | P10 S2 listeners + API + publish + History | same | `wyoming_server.py`, `wyoming_api.py`, `db.py`, `config.py`, `services.py`, `jobs.py` (create_finished, KPI exclusion), `main.py`, `deploy/compose.wyoming.yml` (10310–10319 + 10320), `.env.example`, `docs/API-CONTRACT.md` | `test_wyoming_api.py`; live listener on 10310 answers; `:8010`/`:9000` unchanged |
| L6 | Network switch + helper action `wyoming_network` | same; LOCK `worker/host-helper.sh` + `host.py` first, only after the Mac's helper work is pushed | Linux branch of `worker/host-helper.sh` (detect addresses; write `COMPOSE_FILE`/`WYOMING_BIND`/`WYOMING_PORTS`/proxy port; recreate app; refuse while a job runs), `host.py` endpoint, `worker/test_host_helper.sh`. Darwin branch = Mac | helper tests; live apply → app recreated ~10 s → ports on the chosen IP; off → back to 127.0.0.1 |
| L7 | Smart GPU sharing | same | `services.py` / `wyoming_server.py` + `lmstudio.py` reuse (#54), per-listener `gpu_share`, guards (never unload while generating; may-unload allowlist), swap rows in Last requests | fake LM Studio tests; live Arabic command with qwen loaded → swap logged within L3 numbers |
| L8 | P11 S2 + S6: Parakeet on listeners (needs the S2 owner answer + L2) | backend-dev → qa → reviewer | `app/src/whisper_app/models.py`, `runner.py`, `services.py`, `variants.py`, `live.py`, `openai_api.py`, `mcp_tools.py`, `workers.py`, `db.py`, `jobs.py`; `engine=parakeet` on listener rows; EN preset = Parakeet + Turbo fallback | `app/tests/test_parakeet_routing.py`; live EN command on CPU Parakeet, no VRAM change. (P11's UI, design #57, is separate and not in L8.) |
| L9 | LM Studio conversation proxy (`:10320`) | architect → backend-dev → qa → reviewer | proxy module: `/v1/models`, `chat/completions` (streaming + tool calls), `completions`, `responses`, read-only `/api/v0`·`/api/v1`; load/unload behind the switch (off); download/delete/settings → 404; API key (hashed, rotate); allowlist; model rewrite; refuse 1234 + the Wording port | fake LM Studio tests; live: models, streamed chat with a tool call, blocked load, 1234 refused; the Mac repeats the same E2E (owner: both platforms) |
| L10 | UI: 56m tab merge → Connections card (56a–56l) → proxy card (56n) | frontend-dev builds → ui-ux-designer **checks only** → qa → reviewer; LOCK `System.tsx` first | `web/src/pages/System.tsx`, `WyomingCard.tsx`, `WyomingListenerRow.tsx`, proxy card, `web/src/api/{types,client}.ts`, History label, `ApiDocs.tsx`, `wyoming.test.tsx`, `system-tabs.test.tsx` | vitest, tsc, vite build, e2e-tablet; CURRENT vs NEW at 2560×1440 + 390×844, 2×, light + dark via `tools/run.sh`; owner sees the images before the commit |
| L11 | P10 S5 E2E + HA cut-over | qa-engineer → owner | `qa/wyoming_e2e.py`, `README.md`, `ARCHITECTURE`, HANDOFF, checklist | §10.4: Linux GPU p50 ≤ 500 ms (p95 ≤ 900); deny/busy/refuse; LAN test from the Mac; the owner points both HA pipelines at `192.168.1.50:10310` / `:10312` and tests on the Voice PE. Moving to 10300/10302 is an owner decision after |
| L12 | **#57 English-engine screens** (Parakeet v2 + LFM3-Audio UI, owner 29 Oct: laptop builds the shared web screens) | ui-ux-designer (check vs approved #57) → frontend-dev → qa-engineer → code-reviewer; LOCK the touched pages first (System.tsx Workers & models, Transcribe Options, Job, Compare, History) | model rows (57a, incl. Runs on CPU/GPU), Options picker + English guard (57c), job fallback note (57b), "Other languages use" picker (57d), Compare picker (57e), Live guard (57f), Dictionary note (57g), errors (57h), History model column/filter (57i), phone (57j), API ids (57k) — mockups `design/whisper-ui/mockups/p57-english-engines.{md,html}`, decisions #57 (approved; LFM3 licence = exact name from Liquid AI's model card, never a placeholder) | vitest, tsc, vite build; CURRENT vs NEW captures 2560×1440 + 390×844, 2×, light+dark; live on the laptop against the L2/L2b engines; after L8 (routing). The Mac session checks the Mac view (MLX Parakeet row, S1b) |

**L10 detail (design rule).** `frontend-dev` builds exactly what the approved #56 mockups show
(`design/whisper-ui/mockups/p56-home-assistant.html`, `changes/56-home-assistant.js`). `ui-ux-designer` compares
the built UI with them and captures CURRENT vs NEW for the owner. It does **not** draw, change or extend mockups.
A missing state, a new error, different copy, a layout that does not fit → stop that part, write a Design request
(section 5), push, continue only with parts not affected, and wait for the Mac's approved answer.

**Commit messages.** `P10 S1: Wyoming core + Whisper engine`, `P10 S2: listeners, API, publish, History`,
`P10: Home Assistant network switch (wyoming_network, Linux)`, `P10: Smart GPU sharing`,
`P11 S2+S6: Parakeet routing and listener engine`, `P10: LM Studio conversation proxy`,
`P10 S4: Connections tab and Home Assistant card`, `P10 S5: end-to-end QA and HA cut-over`.

**Stop and ask (L4–L11) if:** a #56 row comes back changed or reopened; a shared file you need is LOCKed by the Mac;
a latency target is missed; a test would need a real provider key; L6 would need the darwin branch; the UI needs
anything the mockups do not show (Design request); L11 cut-over needs the owner's hands on HA.

**For the Mac (per stage):** L4–L8 "nothing" unless the contract changed; L6 "Linux branch done, darwin branch
<yours|joint>"; L9 "run the proxy E2E on the Mac"; L10 "captures in `review-out/p56-home-assistant/`, owner review";
L11 "run the remote E2E from the Mac".

---

## 4. Results block (template)

Goes into `docs/HANDOFF.md` under a heading `## Laptop results` (create it right under the top "Live state" block
the first time), **newest first**. Append only.
```
### <stage id> — <PASSED|ADJUST|BLOCKED> (<YYYY-MM-DD HH:MM +04>, commit <sha>)
Gate: "<owner's words>" (<date>) · Live before: worker <id>/<created>, app <id>/<created>
Measured:
| metric | value | target | verdict |
|---|---|---|---|
Decision settled: <e.g. decision 4 → CPU int8, PARAKEET_PROVIDER=cpu, or "none">
Changed files: <list> · Tests: <suite: N passed, M skipped>
Live after: worker <id>/<created>, app <id>/<created>, smoke <status, seconds, chars>
Checklist: <row updated | checklist republish pending (Mac)>
Open / needs owner: <bullets or "none">
For the Mac: <exact next action, or "nothing">
```
Also in the same commit:
- Update the laptop line in "Who works on what":
  `Laptop: <stage> DONE <sha> → next <stage> (waiting on <gate>)`.
- Remove your released LOCK lines.

---

## 5. Cross-machine handshake

1. **Laptop → Mac.** Every stage ends with commit + push containing the results block, the updated "Who works on
   what" line, released LOCKs and the checklist row. Your owner update names the SHA.
2. **Mac.** Pulls, reads `## Laptop results`, acts on "For the Mac": L1 nothing; L2 → S1b; L3 → its half of S0a +
   LAN client + folds numbers into #56; after #56 approval it pushes `decisions.md` (= the go for L4); L9 → proxy E2E
   on the Mac; L11 → remote E2E from the Mac. It republishes the checklist artifact.
3. **Mac → laptop.** The Mac writes `## Mac results` in the same format plus its LOCK lines. Pull before every stage.
4. **Design requests (P10 / HA / proxy / Connections).** The laptop never designs. When it finds a gap:
   - Stop that part of the work.
   - Add under `## Design requests` in HANDOFF (newest first):
     ```
     ### DR-<n> — <56x row> — open (<YYYY-MM-DD HH:MM +04>, laptop)
     What: <the missing state / error / copy / layout>
     Why: <what the build or a test ran into>
     Blocks: <stage and which part>
     ```
   - Commit (`HANDOFF: design request DR-<n> (<56x>)`), sanitize, push, tell the owner under **Needs you**.
   - The Mac's `ui-ux-designer` designs it, the owner says yes/no, the Mac records it in `decisions.md`, marks the
     request `answered <sha>` and pushes.
   - The laptop pulls and continues with exactly what was approved.
5. **Conflicts.** HANDOFF blocks are append-only per machine. On a merge conflict keep both sides; never rewrite or
   delete the other machine's section; never force-push without the owner.

---

## 6. Open owner questions (ask; do not assume)

1. ~~P11 S2 (app routing) owner?~~ **Answered (owner, 29 Oct): the laptop agent**, after L2 (S1a) — it is part of L8.
2. ~~S0b (LFM3-Audio) yes or no?~~ **Answered (owner, 29 Oct): YES — LFM3-Audio is important and is developed in
   parallel with Parakeet** (stages L1b and L2b below). Both are English engines for the listeners and `/v1`; the
   side-by-side comparison (Parakeet vs LFM3 vs Turbo, accuracy + latency + memory) decides the English listener's
   default (PARAKEET decision 12 / WYOMING decision 8), not a choice made in advance.
3. **When to move from 10310/10312 to 10300/10302?** Decision 5: after S5, once the old HA services
   (`wyoming-onnx-asr`, `wyoming-whisper`) are retired. The owner decides the moment; the range then becomes
   10300–10309 with the proxy staying on 10320.
4. ~~May L2 (S1a) and L4+ start before the #55 Mac app is finished?~~ **Answered (owner, 29 Oct): yes, in parallel** —
   the owner agreed the split: the laptop runs L1–L3 now, L2 right after L1, and L4–L11 as soon as #56 is approved,
   while the Mac builds P8 Mac. (Plans' decision 1 "after #55" is superseded for the laptop's stages.)
5. ~~Correct WYOMING-PLAN §9 to 10310/10312.~~ **Done by the Mac (29 Oct).**
