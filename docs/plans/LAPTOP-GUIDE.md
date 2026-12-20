# Laptop guide: P11 Parakeet and P10 Wyoming on the Linux laptop

> **Purpose:** Build and verification log for Parakeet and Wyoming on the Linux CUDA host. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

For the **Linux laptop's Claude Code session** (RTX 4070 8 GB, the live CUDA worker, LM Studio, the app on `:8010`).
Written 2026-10-29 from the tech-lead's plan, checked against CLAUDE.md, `docs/HANDOFF.md`, `docs/plans/PARAKEET-PLAN.md`,
`docs/plans/WYOMING-PLAN.md`, `design/whisper-ui/decisions.md` #56/#57, the `Makefile` and `worker/cuda/`.
**Owner decisions override this guide.** If this guide and a newer owner note disagree, follow the owner and say so.

> **Owner rule, 29 Oct (verbatim): "whatever you can do here do it, that's the new rule; anything that requires the
> laptop agent then make it clear."** Re-split the same day:
> - **MAC** = written and unit/integration-tested on the Mac, in Docker, with fakes (fake worker, fake LM Studio
>   transport, `qa/fake_llm.py`, headless GTK-free tests) — and, where useful, against the Mac's own LM Studio. That is
>   **all app-side and web code**: the Wyoming core, listeners/API/History, the network switch (app side **and** the
>   helper action's code + its `sh` tests, both branches), the Smart GPU sharing base and its Wyoming use, the LM
>   Studio conversation proxy, the #56 Connections card + 56m tab merge + proxy card, the #57 screens, Parakeet/LFM3
>   app routing (P11 S2 + S6, the LFM3 engine module), and the Linux `dictate_core.py` logic (Retry option B, the
>   clean-up client) — headless.
> - **LAPTOP REQUIRED** = needs the 8 GB NVIDIA card, the CUDA worker image, the laptop's LM Studio, the real LAN /
>   Home Assistant Pi, or the KDE desktop. That is: the **L1 / L1b / L3 spikes**, the **L2 CUDA Parakeet engine** in
>   `worker/cuda/`, every **deploy/recreate on the laptop** with its live checks, the real swap-cost and Smart
>   verification, the GTK/tray/portal desktop work, and the **L11 HA cut-over**.
> - For every Mac-built feature the laptop runs a short **verification stage** (pull → deploy → run the provided check
>   script → write results). **The laptop never rewrites Mac-built code**: it files a `Bug for the Mac` entry (section
>   5) — or makes a small fix only if it is laptop-specific, announced in HANDOFF first.
> - Checked 29 Oct: **nothing from the laptop has been pushed since this guide was first written**, so no pushed work
>   is taken away. **If you have local, unpushed work on the old L4–L12 (P10 build, L2b, #57 screens): stop it now**,
>   do not push it, and tell the owner under **Needs you** what is there (`git status`, `git stash list`) so the Mac
>   can reuse anything useful.
>
> | Old stage (first guide) | Now |
> |---|---|
> | L1, L1b, L3, L2 | **LAPTOP** builds/runs, as before (order L1 → L1b → L3 → L2) |
> | L2b LFM3 engine | **MAC** builds (`MR`); laptop verifies in **L8** (incl. the side-by-side comparison) |
> | L4 + L5 core, listeners, API, History | **MAC** (`MW1`, `MW2`); laptop verifies in **L4** |
> | L6 network switch + `wyoming_network` | **MAC** (`MW3`, both helper branches); laptop verifies in **L5** |
> | L7 Smart GPU sharing | **MAC** (`MG` base + `MW4`); laptop verifies in **L6** (real swap cost) |
> | L9 LM Studio proxy | **MAC** (`MP`); laptop verifies in **L7** |
> | L8 Parakeet routing (P11 S2 + S6) | **MAC** (`MR`); laptop verifies in **L8** |
> | L10 UI (#56) + L12 #57 screens | **MAC** (`MU56`, `MU57`); laptop verifies the live Linux view in **L9** |
> | — (new) Linux dictation Retry B + clean-up client | **MAC** core (`MD`); laptop wires GTK + desktop checks in **L10** |
> | L11 E2E + HA cut-over | **LAPTOP**, still **L11** |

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
     boundary for the P8 Mac build" and "For the laptop (Linux) session — next tasks"), and `## Ready for laptop
     verification` / `## Laptop results` / `## Mac results` / `## Bugs for the Mac` / `## Design requests` if they
     exist.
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

   | Stage | Kind | Gate |
   |---|---|---|
   | L1 P11 S0-L spike | LAPTOP build | owner "start" + a GPU window |
   | L1b P10 S0b LFM3 spike | LAPTOP build | owner "start" + a GPU window (separate from L1's) |
   | L3 P10 S0a spike | LAPTOP build | owner "start" + a GPU window; the Mac's §12 notes pushed (pre-check in L3) |
   | L2 P11 S1a CUDA engine | LAPTOP build | L1 pushed, decision 4 settled, owner go + a worker-recreate window (owner, 29 Oct: may run in parallel with the Mac app) |
   | L4–L9 verification | LAPTOP verify | a `RV-<n>` entry for that stage under `## Ready for laptop verification`, **pushed by the Mac**, plus owner go for the deploy window |
   | L10 Linux dictation desktop | LAPTOP build (GTK only) + verify | the Mac's `MD` RV entry pushed + its Settings mockup approved (designs come from the Mac) + owner go |
   | L11 E2E + HA cut-over | LAPTOP verify + owner | L4–L9 PASSED + owner's hands on HA |

   #56 (526c9f3) and #57 (7531064) are both approved and pushed; that no longer gates the laptop — the Mac builds them.

6. Post the status in three parts after every work batch: **Running** · **Pending** · **Needs you**. Short.

---

> **NEVER force-push (owner rule; incident 29 Oct ~19:50).** A laptop force-push that rewrote its own L1b commits to
> drop a `.pyc` erased the Mac's GPU-sharing commit (70fa2f2) from GitHub; the Mac restored it as 59a2219. To fix
> something already pushed, add a NEW commit (e.g. `git rm --cached` + commit). Always `git fetch` and rebase on
> origin/main before pushing; if a rewrite ever seems necessary, stop and ask the owner first.

## 1. Roles on the laptop

| Agent | Does on the laptop | Edits? |
|---|---|---|
| `tech-lead` | Sequences the laptop stages (spikes, L2, verification L4–L11), checks gates and locks, keeps the order | read-only |
| `architect` | Short spec per spike / L2: files, contracts (L2 must match the `/health` row in PARAKEET-PLAN §5 that the Mac's routing already uses), safety of spikes | read-only (may write plan docs only) |
| `ui-ux-designer` | **No mockups and no design changes.** In L9/L10 only: compares the live Linux view with the approved mockups and makes CURRENT vs NEW captures for the owner. Any design gap → a Design request (section 5) | captures only |
| `backend-dev` | Spikes (`qa/spikes/`), the CUDA worker (`worker/cuda/`, L2), the GTK wiring in L10, and announced laptop-specific fixes only. **Not** `app/`, `web/` or the helper (Mac-built) | yes, in those paths |
| `frontend-dev` | **Not used on the laptop** (the Mac builds every web screen) | — |
| `qa-engineer` | Independent verification: runs the Mac's RV check scripts, suites, live checks, measurements with real `~/Downloads` recordings; writes the results block | yes (QA output, results) |
| `code-reviewer` | Reviews every laptop diff before each commit (L1–L3 scripts, L2 code, L10 GTK wiring, results blocks for leaks); Critical/Warning go back to the implementer | read-only |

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
Example: `LOCK worker/cuda/server.py — laptop — L2 — since 2026-11-03 10:00 +04`.
- Files the laptop edits (lock when the Mac might touch them too): `worker/cuda/**` (L2), `qa/spikes/{parakeet,lfm3,wyoming}/**`,
  the GTK/tray parts of `dictate/linux/whisper-dictate` (L10), `docs/HANDOFF.md` (append-only, see 5),
  `docs/whisper-asr-checklist.md` (your rows only).
- A file with a Mac LOCK line: do not touch it; wait or ask.
- Remove your LOCK line in the commit that finishes the stage.
- A laptop-specific fix in a Mac-owned file (see 2.6) needs its LOCK line **and** a `Laptop fix` note in HANDOFF
  pushed before you edit.

### 2.6 Never touch (Mac-built — file a `Bug for the Mac` instead, section 5)
- **All app-side and web code:** `app/**`, `web/**`, `deploy/compose.wyoming.yml`, `.env.example`, `docs/API-CONTRACT.md`
  (except the L2 "Parakeet (P11)" worker section), `qa/**` outside `qa/spikes/` (the Mac's check scripts included).
- `worker/host-helper.sh` (both branches), `worker/test_host_helper.sh`, `scripts/install-helper-service.sh`,
  `worker/dictate-install*.sh`, `worker/worker.py`, `worker/setup.sh`, `worker/wyoming-network.sh` +
  `worker/test_wyoming_network.sh` (MW3; a Linux NIC-naming gap on the laptop is the 2.6 exception below).
- `dictate/mac/`, `dictate/testdata/`, and `dictate/linux/dictate_core.py` + its tests (Mac-built logic since 29 Oct).
- **The only exception:** a small fix that is laptop-specific (e.g. Linux NIC detection that only fails on this
  machine, an NVIDIA/driver path, a KDE-only behaviour) — announce it first (2.5), keep it minimal, run the Mac's tests
  for that file in Docker, and name it in the results block so the Mac reviews it. Anything else → `Bug for the Mac`.
- `homelab/docker/whisper-asr-api` (frozen, unsanitised): never edit, sync from or copy from it.
- Design files: `design/whisper-ui/mockups/p5[5-7]-*`, `changes/5[5-7]*`, the #55/#56/#57 rows in `decisions.md`.
- `docs/plans/WYOMING-PLAN.md` and `docs/plans/PARAKEET-PLAN.md`: do not rewrite them; record findings in HANDOFF. (One known
  mismatch: WYOMING-PLAN §9 says S0a uses `:10300`/`:10302`; the owner's decision 5, HANDOFF and #56 say
  **10310/10312** during the migration. Use 10310/10312; leave §9 for the Mac/owner to correct.)

### 2.7 Redeploy checklist (after every built stage + commit, and the deploy step of every verification stage)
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
- Laptop build stages (L2, the GTK part of L10): `architect` → `backend-dev` → `qa-engineer` → `code-reviewer` →
  fixes + re-review → redeploy → commit → sanitize → push.
- Spikes (L1, L1b, L3): `architect` (short spec) → `backend-dev` → `qa-engineer` → `code-reviewer` (scripts + results only).
- Verification stages (L4–L9, L11): `qa-engineer` pulls, deploys (2.7), runs the RV entry's check script/commands
  exactly as written, records results → `code-reviewer` reads the results block for leaks → commit (HANDOFF +
  checklist only) → sanitize → push. A failing check → roll back if the live app/worker is unhealthy, then a
  `Bug for the Mac` (section 5). No code changes in a verification stage.
- One commit per verified stage, docs and checklist included. End commit messages with your session's attribution line.

---

## 3. Stages

Order (owner re-split, 29 Oct): **L1 → L1b → L3 → L2** (laptop builds/spikes), then the verification stages L4–L10
as the Mac pushes `RV` entries, then **L11**. L1/L1b/L3 can interleave as long as their GPU windows do not overlap.

### L1 — P11 S0-L: Parakeet spike (S) — LAPTOP REQUIRED

**LAPTOP REQUIRED:** builds `FROM whisper-asr-api:local` (the CUDA image) and measures the 8 GB card.

> **Image size (owner, 29 Oct):** follow `docs/plans/PARAKEET-PLAN.md` §3.3 "Image-size rules" — CPU int8 uses the plain
> `onnxruntime` wheel, never a second CUDA runtime, `--no-cache-dir --no-deps` pins, nothing baked, and report the
> Parakeet layer size from `docker history`. Targets: CPU ≤ +150 MB, GPU ≤ +400 MB over 6.12 GB; above → stop and ask.


**Goal.** Settle PARAKEET decision 4 (CPU int8 vs GPU fp32) and the image pins. Measure: ORT CUDA major (cu12 vs
cu13) vs the base's cuBLAS 12.9 / cuDNN 9; missing libs; image size delta from 6.12 GB; fp32 CUDA VRAM peak alone and
next to a resident Large-v3; latency int8 CPU vs fp32 CUDA on 3/5/10 s English clips; ×realtime on a 15-min chunk
with VAD; whether int8 on the CUDA EP falls back to CPU; the Silero VAD repo id.
Plan: `docs/plans/PARAKEET-PLAN.md` §2.3–2.5, §3.3, §8 (S0-L), §10 decision 4.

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

### L1b — P10 S0b: LFM3-Audio spike (S) — LAPTOP REQUIRED — parallel with L1 (owner, 29 Oct: "important, in parallel with Parakeet")

**LAPTOP REQUIRED:** the laptop's LM Studio with LFM3-Audio-2B on the 8 GB card (VRAM numbers are only valid there).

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
is far from 3.3 GB. For the Mac: **the exact endpoint + request shape + prompt + numbers** — the Mac builds the LFM3
engine module (`MR`) against a fake LM Studio that replays exactly that shape, so write it precisely (method, path,
content-part type, audio encoding, response field holding the text). The old L2b engine build is now the Mac's.


---

### L1c — LFM3-Audio on llama.cpp (S) — LAPTOP REQUIRED — after L2/L6 (owner, 29 Oct: "if we can utilize it")

**Why:** L1b parked LFM3 because **LM Studio has no audio input path**. Liquid now supports LFM3-Audio-2B in **mainline
llama.cpp b11960+** (`llama serve` / `llama-server`): ASR via a system prompt, TTS (`llama-tts`, male/female voice) and
**`/v1/realtime`** voice conversation **with tool calls**. The worker's vendored llama.cpp can't load `lfm3` (HANDOFF
"seven identical dead LFM3 rows"), so this is a separate, throwaway container.

**Owner rules (29 Oct):** **full precision only, never Q4.** First try the model **already downloaded in the laptop's LM
Studio models folder** (mount it **read-only**; never move or modify it). If llama.cpp b11960+ can't load it (e.g. an
older conversion or a missing/incompatible mmproj), **download the new official full-precision files** — the F16/BF16
GGUF + its mmproj from `LiquidAI/LFM3-Audio-2B-GGUF` (~3.5 GB) — into a spike-only folder (not LM Studio's), and say
which path was used. Record the exact file names and sizes (model + mmproj) in the results.

**LAPTOP REQUIRED:** the 8 GB GPU, the LM Studio model files, the laptop's recordings.

Steps (spike only, `qa/spikes/lfm3-llamacpp/`, nothing in the app or worker):
1. Image: the official llama.cpp CUDA server image pinned to an **exact build tag ≥ b11960** (check the tag exists on
   ghcr.io/ggml-org/llama.cpp before using it; never `latest`). `docker run --rm --gpus all --name lfm3-spike`, model dir
   mounted `:ro`, published on **127.0.0.1 only**, a free port (not 1234, 8010, 9000, 10300–10320).
2. GPU window like L1/L1b: LM Studio **0 loaded**, worker `loaded_models []` before; nothing of ours left after.
3. Measure on the laptop recordings (3/5/10 s, English and Arabic, the L1 clips):
   - **ASR** ("Perform ASR." and "Perform ASR in English/Arabic."): text vs Whisper Large-v3 on the same clip (WER-ish
     diff, punctuation, proper nouns), latency p50/p95 cold + warm, **VRAM** at the context used (nvidia-smi peak).
   - **Arabic:** does it transcribe Arabic at all? (the model card says 18 languages without listing them).
   - **TTS** (`llama-tts`, male + female): one English and one Arabic sentence → WAV; time to first audio; save the
     WAVs for the owner to listen to (not committed).
   - **`/v1/realtime`**: one spoken turn with one tool (`HassTurnOn` style, a fake tool, no real HA): does it emit the
     tool call, and how fast?
4. Record VRAM next to Large-v3 (3.67 GB) and qwen (5.3 GB): can it sit beside either on the 8 GB card?

Agents: architect (short spec) → backend-dev (scripts) → qa-engineer (independent rerun + nvidia-smi) → code-reviewer
(scripts + results for leaks; no transcript text of real meetings in results — use the L1 test clips).
Results block `L1c — LFM3-Audio on llama.cpp` in HANDOFF with: image tag, model files used, the four measurements, and
**For the Mac:** the exact request shapes (ASR route + body + response field; realtime event sequence for one turn
with a tool call). The owner then picks what to build: (1) LFM3 as a Wyoming engine, (2) a local voice assistant
(speech → HA action), (3) local TTS for HA replies.

### L3 — P10 S0a: Wyoming spike (S) — LAPTOP REQUIRED parts only

Can run beside L1/L1b when the GPU windows do not overlap.

**Split.** The point of L3 is what only the laptop can measure: the **real LAN peer IP** on Linux (from the Pi or the
Mac as a LAN client), the **free ports on the laptop**, the **Smart swap cost on the 8 GB card**, the **HA Local LLMs
plugin's endpoints** (owner's HA on `192.168.1.60`) and **LM Studio from the laptop's Docker bridge**. Items 1 and 3
(Info/Transcript, range publish) are only the vehicle for that. The final Wyoming protocol core is **Mac-built**
(`MW1`) and tested there with the `wyoming` library as reference; keep the spike's `server.py` throwaway and minimal
(or, if `MW1` is already pushed, run the Mac's core in the spike container instead of writing your own — say which).

**Goal.** (1) a `wyoming==1.10.2` client gets `Info` with exactly `["en"]` / `["ar"]` and one `Transcript` from
ports **10310** and **10312**; (2) the caller address seen inside the container for a LAN client on Linux (real IP
or `docker-gateway`); (3) a range publish on a specific LAN IP; (4) which ports in 10300–10320 are free; (5) the Smart
swap cost on the 8 GB card: unload Large-v3 ↔ reload qwen3.8-4b both ways, incl. a Large-v3 cold load inside an
Arabic command; (6) a `:10320` logging stub records which endpoints HA's Local LLMs plugin calls (method + path
only) and refuses 1234 and the Wording base-URL port; (7) LM Studio reachable from the Docker bridge.
Plan: WYOMING-PLAN §2, §3.5, §5.1, §9 (S0a), §12 owner notes.

**Entry gate.**
- Owner "start L3" + a GPU window (2.8) for item 5. Owner hands on HA (`192.168.1.60`) for the optional HA step.
- The Mac's §12 notes and #56 rows must be pushed (both are pushed as of 526c9f3; re-check after the pull):
  ```sh
  grep -c 'Proxy on both platforms' docs/plans/WYOMING-PLAN.md        # ≥ 1, else ask the Mac to push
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

**For the Mac:** "S0a DONE, peer IP Linux = <real|docker-gateway>, swap cost = <p50/max>, proxy endpoints = <list>,
LM Studio from bridge = <200|unreachable>, free ports = <table>" → the Mac runs its half (Docker Desktop peer IP,
expected `192.168.65.1`; publish on a specific IP; LAN client against `192.168.1.50:10310`) and uses the numbers in
its builds: peer IP → `MW2` allowlist, swap cost → `MG`/`MW4` budgets, proxy endpoints → `MP` surface.

---

### L2 — P11 S1a: CUDA Parakeet engine (M) — LAPTOP REQUIRED

**LAPTOP REQUIRED:** `worker/cuda/` is built into the CUDA image and recreated on the live worker; the image size, ORT
libs and VRAM are only real there. This is the laptop's one code build in P10/P11 (plus the GTK part of L10).

> **Image size (owner, 29 Oct):** follow `docs/plans/PARAKEET-PLAN.md` §3.3 "Image-size rules" — CPU int8 uses the plain
> `onnxruntime` wheel, never a second CUDA runtime, `--no-cache-dir --no-deps` pins, nothing baked, and report the
> Parakeet layer size from `docker history`. Targets: CPU ≤ +150 MB, GPU ≤ +400 MB over 6.12 GB; above → stop and ask.


**Goal.** `parakeet-tdt-0.6b-v2` selectable in the CUDA worker: own CPU-Parakeet lock; strict
`400 language_unsupported` / `task_unsupported`; `/health` rows gain `engine`, `languages`, `licence`, `provider`;
`/v1/models`; download/unload/remove per id; `PARAKEET_PROVIDER` default from L1.
Plan: PARAKEET-PLAN §3.3, §4.2, §5, §6 (worker rows), §8 (S1a), §9 items 5–6.

**Entry gate.**
- L1 pushed, decision 4 written in HANDOFF.
- Owner go for S1a (owner, 29 Oct: may run in parallel with the Mac app) + OK for a worker recreate window (Hermes
  STT is down a few seconds).
- No LOCK on `worker/cuda/` by the Mac: `grep -n 'LOCK worker/cuda' docs/HANDOFF.md` → nothing.

**Steps.**
1. `architect`: confirm the file list and the `/health` row contract. **Use the keys in PARAKEET-PLAN §5** — the
   Mac's app routing (`MR`) and its S1b Mac engine are built against them with fakes. If the CUDA worker truly needs a
   different key/value, do not invent one: file a `Bug for the Mac` / contract note first and agree it. Write the
   final keys into the results block.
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
L1 by > 10 %; the `/health` keys would differ from PARAKEET-PLAN §5.

**For the Mac:** "S1a DONE, `/health` row keys = <list> (= §5 or the agreed change), worker id
`parakeet-tdt-0.6b-v2`, provider <x>" → the Mac checks its S1b and `MR` fakes against the live row and, when `MR` is
done, pushes the `RV` entry for L8.


---

### L4–L10 — laptop verification of Mac-built features

**What the Mac builds (MAC, in Docker with fakes; never on the laptop).** Plans: WYOMING-PLAN §3, §5–§7, §9, §10, §12;
PARAKEET-PLAN §4–§6, §8 (S2, S6); `docs/plans/GPU-SHARING-PLAN.md` (Smart base, being written); #56/#57 in `decisions.md`.

| Mac id | Feature (MAC) | Main files (Mac-owned) | Mac tests |
|---|---|---|---|
| `MW1` | P10 S1: Wyoming protocol core + Whisper engine | `app/src/whisper_app/wyoming.py`, `utterance.py` | `test_wyoming_protocol.py`, `test_wyoming_server.py` (fake worker, `wyoming==1.10.2` as test reference) |
| `MW2` | P10 S2: listeners, API, publish, History | `wyoming_server.py`, `wyoming_api.py`, `db.py`, `config.py`, `services.py`, `jobs.py`, `main.py`, `deploy/compose.wyoming.yml`, `.env.example`, API-CONTRACT | `test_wyoming_api.py`, multi-listener tests |
| `MW3` | Network switch: app side + helper action `wyoming_network` (**both** branches) — **built 2026-10-30** | `host.py`, `wyoming_network.py`, `wyoming_api.py`, `worker/host-helper.sh`, `worker/wyoming-network.sh` (new), `worker/test_host_helper.sh`, `worker/test_wyoming_network.sh` (new) | helper `sh` tests in Docker (both branches, faked `ip`/`ifconfig`/`ss`/`lsof`/docker/curl), `test_wyoming_network.py`; laptop check `qa/laptop/verify-mw3.sh` (L5) |
| `MG` | Smart GPU sharing base (shared with dictation clean-up) | per `docs/plans/GPU-SHARING-PLAN.md` (`app/src/whisper_app/`, reuses `lmstudio.py` #54) | fake LM Studio + fake worker; the Mac's own LM Studio |
| `MW4` | Smart for Wyoming listeners (`gpu_share` per listener, swap rows in Last requests) | `wyoming_server.py`, `services.py` on top of `MG` | fake LM Studio tests |
| `MP` | LM Studio conversation proxy (`:10320`) | proxy module + API | fake LM Studio; E2E against the Mac's own LM Studio |
| `MR` | P11 S2 + S6 Parakeet routing, and the LFM3-Audio engine (old L2b) | `models.py`, `runner.py`, `services.py`, `variants.py`, `live.py`, `openai_api.py`, `mcp_tools.py`, `workers.py`, `db.py`, `jobs.py`, `lfm3_audio.py` | `test_parakeet_routing.py`, LFM3 tests with a fake LM Studio replaying L1b's request shape |
| `MU56` | UI: 56m tab merge → Connections card (56a–56l) → proxy card (56n) | `web/src/pages/System.tsx`, `WyomingCard.tsx`, `WyomingListenerRow.tsx`, `web/src/api/*`, `ApiDocs.tsx` | vitest, tsc, vite build, e2e-tablet; captures via `tools/run.sh` with stubs |
| `MU57` | UI: #57 English-engine screens (57a–57k) | System Workers & models, Transcribe Options, Job, Compare, History, Live | same + CUDA-row captures from stubbed `/health` |
| `MD` | Linux dictation core: Retry option B (re-read `dictate.conf` at retry; take language/mode/target frozen) + clean-up client logic | `dictate/linux/dictate_core.py` + its tests, `dictate/testdata/` | headless pytest in Docker, shared vectors |

**How a verification stage starts.** When a Mac stage passes its QA + review and is pushed, the Mac adds an entry
under `## Ready for laptop verification` in HANDOFF (format in section 5) with the exact deploy and check commands —
normally a script `qa/laptop/verify-<stage>.sh` that prints PASS/FAIL lines and numbers only. The laptop waits for
that entry; it never starts a verification from a plan alone.

**Every verification stage, same shape.**
1. Pull (section 0); confirm the RV entry's commit is in `git log`; no Mac LOCK on what you deploy.
2. Idle + window checks (2.8) when the entry says `GPU window` or `LM Studio idle`.
3. Deploy exactly as the entry says (normally 2.7 step 1: app only; worker only if `worker/cuda/` changed).
4. `qa-engineer` runs the entry's check script/commands; plus the standing live checks (2.7 step 3 + smoke).
5. Results block `L<n> — verify RV-<n>` (section 4). PASSED → update the checklist row. Failed → roll back if
   unhealthy, `Bug for the Mac` (section 5), status `BLOCKED`, and do **not** patch Mac code.
6. `code-reviewer` reads the results for leaks → commit (`L<n>: verify <Mac id> — <PASSED|BLOCKED>`) → sanitize → push.

| # | Verifies | LAPTOP REQUIRED part (what the Mac cannot check) | Needs |
|---|---|---|---|
| **L4** | `MW1` + `MW2` | Live listeners on the laptop app: `Info` `["en"]`/`["ar"]` + one `Transcript` on 10310/10312 through the **live CUDA worker**; `:8010`/`:9000` bindings unchanged; the History rows (`keep_in_history`) and KPI exclusion on real data; no transcript text in `docker logs`. | deploy window |
| **L5** | `MW3` | Live apply on the laptop's **real interfaces**: the address list the helper detects (Docker/VPN greyed), Apply → app recreated ~10 s → ports bound on the chosen LAN IP only; refused while a job runs; Turn off → back to 127.0.0.1; a **LAN client from the Pi or the Mac** shows its real peer IP (L3 finding). | deploy window, owner for the Pi client |
| **L6** | `MG` + `MW4` | Real Smart swap on the 8 GB card: Arabic command with qwen3.8-4b loaded → unload/load logged, seconds within the L3 numbers; English on CPU Parakeet never swaps; never unloads while LM Studio is generating (Hermes); the dictation clean-up path uses the same base. | GPU window, LM Studio idle, L2 live |
| **L7** | `MP` | Proxy against the **laptop's** LM Studio: `/v1/models`, streamed chat with a tool call, blocked load (switch off), download/delete → 404, 1234 and the Wording port refused, key rotate; `/v1/responses` streamed with a tool call plus a `previous_response_id` follow-up (owner, 29 Oct: Responses supported too); optional: HA Local LLMs pointed at `192.168.1.50:10320` once per backend, 'Conversations', 'Responses' and 'Anthropic Messages' (owner); `/v1/messages` streamed with a tool call; a `/v1/responses` request with a `type: "mcp"` tool → forwarded without it (switch off); `POST /api/v1/chat` → forwarded (#66: the proxy now serves as LM Studio; with the MCP switch off its `integrations[]` MCP entries are removed); `DELETE /v1/responses/{id}` → 404; `POST /api/v1/models/download` → 404 `load_disabled` with Manage models off; with LM Studio "Require Authentication" on, the proxy's own LM Studio token works and HA's key is never sent upstream. | LM Studio idle, owner for HA |
| **L8** | `MR` | Live on the laptop: EN command/`/v1` on CPU Parakeet with no VRAM change, Arabic → Large-v3 with `model_note`, LFM3 via the laptop's LM Studio with Turbo fallback on timeout, non-English refused; **the side-by-side comparison** Parakeet vs LFM3 vs Turbo on the same English clips (WER where a reference exists, latency, VRAM) → the owner picks the English listener default. | L1b + L2 done, GPU window |
| **L9** | `MU56` + `MU57` | The live Linux view on laptop data: Connections card with real addresses, the CUDA Parakeet row (`Runs on` CPU/GPU), real VRAM states, the merged five System tabs; `ui-ux-designer` captures CURRENT vs NEW at 2560×1440 + 390×844 (2×, light + dark) via `tools/run.sh` against the **live** laptop app (still stubbing `/api/providers/*`); owner sees them. Any gap vs the mockup → Design request, never a fix. | deploy window |
| **L10** | `MD` (+ GTK wiring) | **The only laptop product code besides L2:** wire the approved clean-up toggle into the GTK Settings window and the tray (`dictate/linux/whisper-dictate` GTK parts only, calling the Mac's `dictate_core.py` API), reinstall (`worker/dictate-install.sh`), then desktop checks on Plasma light + dark: Retry after changing `APP_URL`/`PASSWORD` in Settings uses the new values; clean-up on/off pastes cleaned vs raw text through the **portal** in Kate; tray states; no regression of hold/toggle chords. | the Mac's Settings mockup approved; owner at the desktop |

**For the Mac (per stage):** PASSED → "nothing" or the owner's pick (L8); BLOCKED → the BUG-<n> id. L7: the Mac also
runs the same proxy E2E on the Mac (owner: both platforms).

---

### L12 — #59 single-key dictation shortcut on Linux (S/M) — laptop builds it (owner, 29 Oct)

**Owner:** "update the handoff for the Linux agent so he can work on that function key". The Mac gets a single-key
dictation shortcut (#59: **Right ⌘ recommended**, **Fn / 🌐** and **Right ⌥** as alternatives; held alone = Hold to
talk, tapped alone = Press to start and stop; used inside a combo such as Right ⌘+C it never starts dictation). The
Linux app already allows a single `F1`–`F24`/`Print`/`Pause`/`ScrollLock` key (`b50bfff`); this adds a **lone modifier
or the Fn key** on Linux, through the evdev listener that hold-to-talk already uses (`dictate/linux/dictate_evdev.py`).

**Step 1 — probe the real laptop (LAPTOP REQUIRED, start now, read-only):**
- With `evtest` (or a tiny read-only Python evdev reader in the existing `input` group — install nothing on the host
  without asking the owner), press each candidate alone and record what the kernel sees: **Fn** (does it emit
  `KEY_FN`/464 or `KEY_FN_*`, or nothing — on most PC laptops Fn is handled in the keyboard firmware and is invisible),
  **Right Ctrl** (97), **Right Alt / AltGr** (100), **Right Super** (126, many laptops have none), **Copilot/Menu** key
  if present. Note which device node emits each, and whether KDE already binds any of them (KGlobalAccel, `Meta`
  alone opens the launcher by default).
- Result: a table key → code → device → KDE conflict, in HANDOFF under `L12 step 1`.

**Step 2 — design check (Mac):** the GTK Settings variant follows the approved #59 mockup (the Mac designs it; the
laptop files a `DR-` entry if the probe changes the options). **Don't build the UI before #59 is approved.**

**Step 3 — build (laptop, after #59 approval):**
- `dictate_evdev.py`: a lone-key trigger — arms on that key's press **only if no other key goes down before its
  release** (a combo cancels it); Hold = press/release, Press-to-start = tap/tap; key repeat ignored; works with the
  existing chord latch and with the take-ending rules (`f027aa1`).
- `dictate_core.py`: the config value (shared name with the Mac — coordinate via `dictate/testdata/` vectors; the Mac
  adds the vector file when it builds #59, mirror it), parse/validate, refuse a lone key already used by the other
  action.
- GTK Settings + tray: the single-key choice from the #59 design, Linux options = what step 1 found usable (Fn only
  if the kernel sees it); the hint "Hold Right Ctrl and speak — let go to stop".
- Tests: `test_whisper_dictate.py` / `test_shared_vectors.py` (fake evdev streams: lone press/release, combo cancels,
  repeat, mode both ways); `make dictate-linux-test` on the Mac must stay green too.
- Agents: architect → backend-dev (core/evdev) + frontend-dev (GTK) → qa-engineer → code-reviewer; owner test on the
  real keyboard. Results block `L12` in HANDOFF; push without force.

### L13 — worker built-in text model on the official llama.cpp image (M) — after L1c (owner, 29 Oct)

Plan only until L1c reports, and only if L1c shows LFM3-Audio is useful. **Approach B (laptop's recommendation,
owner-accepted 29 Oct):** copy the official llama.cpp binary (the pinned `server-cuda-b11960`+ build) **into the worker
image** and run it as a **child process** supervised by the worker; delete the `llama-cpp-python` wheel (885 MB). One
VRAM owner, unload = stop the child (~0.1 s), same `/health` rows and `/text/*` contract. Not A (a separate container:
model switch = process restart, two VRAM owners). Check the binary's CUDA runtime libraries match the worker base
image (or ship them alongside). **Models must be downloadable by the worker itself** (owner, 30 Oct): the pinned official GGUF + mmproj fetched via System → Workers & models (hash check, progress, present/remove) — LM Studio's copy is only an optional shortcut, so a new Linux worker works from scratch. **Mac** writes the worker change with fake tests. **LAPTOP REQUIRED:** build + recreate on the GPU, verify the existing built-in
models still load and answer, an `lfm3` model now loads, VRAM swaps behave, image size before/after. Starts after
L1c's results (they confirm the image tag works on this card) and after P8.

### L11 — P10 S5: end-to-end QA + HA cut-over — LAPTOP REQUIRED + owner

**Gate.** L4–L9 PASSED (L10 is independent), owner go, owner's hands on HA.
**Steps.** `qa-engineer` runs the Mac-written `qa/wyoming_e2e.py` against the live laptop app with real `~/Downloads`
recordings on both listeners (WYOMING-PLAN §10.4: Linux GPU p50 ≤ 500 ms, p95 ≤ 900; deny/busy/refuse paths); the
Mac runs the remote E2E against `192.168.1.50:10310` as a LAN client; then the **owner** points both HA pipelines at
`192.168.1.50:10310` / `:10312` and tests on the Voice PE. Moving to 10300/10302 is an owner decision after
(section 6, question 3). README / ARCHITECTURE updates are the Mac's (send the numbers); the laptop writes HANDOFF
results + its checklist row.
**Commit.** `P10 S5: end-to-end QA and HA cut-over (laptop)`. Sanitize (peer IPs → placeholders), push.
**Stop and ask if:** a latency target is missed; HA needs anything the listeners don't answer; the owner is not at HA.

**Stop and ask (L4–L11) if:** an RV entry's commands would need a real provider key; the check needs a code change
(→ Bug for the Mac); the live app/worker does not come back healthy (roll back first); a Mac LOCK covers what you would
deploy; anything would need the owner's hands (HA, the desktop, LM Studio).

---

## 4. Results block (template)

Goes into `docs/HANDOFF.md` under a heading `## Laptop results` (create it right under the top "Live state" block
the first time), **newest first**. Append only.
```
### <stage id> — <PASSED|ADJUST|BLOCKED> (<YYYY-MM-DD HH:MM +04>, commit <sha>)
Gate: "<owner's words>" (<date>) · Verifies: <RV-<n> / Mac id / Mac commit, or "laptop build"> · Live before: worker <id>/<created>, app <id>/<created>
Measured:
| metric | value | target | verdict |
|---|---|---|---|
Decision settled: <e.g. decision 4 → CPU int8, PARAKEET_PROVIDER=cpu, or "none">
Changed files: <list, or "HANDOFF + checklist only" for a verification> · Tests: <suite: N passed, M skipped / check script: N PASS, M FAIL>
Live after: worker <id>/<created>, app <id>/<created>, smoke <status, seconds, chars>
Checklist: <row updated | checklist republish pending (Mac)>
Bugs filed: <BUG-<n> list, or "none"> · Laptop fixes: <file + one line, or "none">
Open / needs owner: <bullets or "none">
For the Mac: <exact next action, or "nothing">
```
Also in the same commit:
- Update the laptop line in "Who works on what":
  `Laptop: <stage> DONE <sha> → next <stage> (waiting on <gate>)`.
- Mark the RV entry `verified <sha>` or `blocked BUG-<n>` (one word on its heading line; do not rewrite it).
- Remove your released LOCK lines.

---

## 5. Cross-machine handshake

1. **Laptop → Mac.** Every stage ends with commit + push containing the results block, the updated "Who works on
   what" line, released LOCKs and the checklist row. Your owner update names the SHA.
2. **Mac.** Pulls, reads `## Laptop results` and `## Bugs for the Mac`, acts on "For the Mac": L1 → nothing; L1b →
   the LFM3 request shape for `MR`; L3 → its half of S0a + LAN client, numbers into `MW2`/`MG`/`MP`; L2 → checks S1b
   and `MR` against the live `/health` keys; L7 → proxy E2E on the Mac; L11 → remote E2E from the Mac. It republishes
   the checklist artifact.
3. **Mac → laptop: "Ready for laptop verification".** After each Mac stage passes QA + review and is pushed, the Mac
   adds under `## Ready for laptop verification` in HANDOFF (newest first):
   ```
   ### RV-<n> — <Mac id> → laptop <L-stage> — ready (<YYYY-MM-DD HH:MM +04>, commit <sha>)
   What: <one line: the feature and what the Mac already proved with fakes>
   Deploy: <exact commands, e.g. "docker compose up -d --build app"; worker: none | 2.7 step 2>
   Check: <exact commands, normally "sh qa/laptop/verify-<stage>.sh"; expected PASS lines and numbers>
   Needs: <GPU window | LM Studio idle | owner at HA / desktop | none>
   Rollback: <exact commands>
   ```
   The Mac also writes `## Mac results` in the same format as section 4, plus its LOCK lines. Pull before every stage.
4. **Laptop → Mac: "Bug for the Mac".** The laptop never rewrites Mac-built code. When a check fails or the code is
   wrong for Linux / the laptop:
   - Roll back first if the live app or worker is unhealthy (2.7).
   - Add under `## Bugs for the Mac` in HANDOFF (newest first):
     ```
     ### BUG-<n> — <RV-<n> / Mac id> — <file:function if known> — open (<YYYY-MM-DD HH:MM +04>, laptop)
     Seen: <command + output, sanitized, numbers only — never transcript text, IPs, ids>
     Expected: <what the RV entry or the plan says>
     Live state: <rolled back to <tag> | still live, harmless>
     Blocks: <laptop stage>
     ```
   - Commit (`HANDOFF: BUG-<n> for the Mac (<Mac id>)`), sanitize, push, tell the owner under **Needs you**.
   - The Mac fixes, marks it `fixed <sha>` and pushes a new RV entry; the laptop re-runs the stage.
   - **Laptop-specific fix (the only exception):** if the cause exists only on the laptop (a Linux NIC/driver quirk,
     an NVIDIA path, a KDE behaviour) and the fix is a few lines, announce it first (LOCK + a `Laptop fix — <file> —
     <why>` line in HANDOFF, pushed), make it, run that file's tests in Docker, and name it in the results block so
     the Mac reviews it. When in doubt, file the bug.
5. **Design requests (P10 / HA / proxy / Connections / #57 / dictation Settings).** The laptop never designs. When it
   finds a gap:
   - Stop that part of the work.
   - Add under `## Design requests` in HANDOFF (newest first):
     ```
     ### DR-<n> — <56x / 57x / 55x row> — open (<YYYY-MM-DD HH:MM +04>, laptop)
     What: <the missing state / error / copy / layout>
     Why: <what the build or a test ran into>
     Blocks: <stage and which part>
     ```
   - Commit (`HANDOFF: design request DR-<n> (<row>)`), sanitize, push, tell the owner under **Needs you**.
   - The Mac's `ui-ux-designer` designs it, the owner says yes/no, the Mac records it in `decisions.md`, marks the
     request `answered <sha>`, builds it and pushes a new RV entry.
6. **Conflicts.** HANDOFF blocks are append-only per machine. On a merge conflict keep both sides; never rewrite or
   delete the other machine's section; never force-push without the owner.

---

## 6. Open owner questions (ask; do not assume)

1. ~~P11 S2 (app routing) owner?~~ First answer (29 Oct): the laptop. **Superseded the same day by the owner's rule
   "whatever you can do here do it": the Mac builds P11 S2 + S6 (`MR`)**; the laptop verifies it live in L8.
2. ~~S0b (LFM3-Audio) yes or no?~~ **Answered (owner, 29 Oct): YES — LFM3-Audio is important and is developed in
   parallel with Parakeet** (spike L1b on the laptop; the engine is Mac-built in `MR`, verified in L8). Both are
   English engines for the listeners and `/v1`; the side-by-side comparison (Parakeet vs LFM3 vs Turbo, accuracy +
   latency + memory, run on the laptop in L8) decides the English listener's default (PARAKEET decision 12 / WYOMING
   decision 8), not a choice made in advance.
3. **When to move from 10310/10312 to 10300/10302?** Decision 5: after S5, once the old HA services
   (`wyoming-onnx-asr`, `wyoming-whisper`) are retired. The owner decides the moment; the range then becomes
   10300–10309 with the proxy staying on 10320.
4. ~~May L2 (S1a) and L4+ start before the #55 Mac app is finished?~~ **Answered (owner, 29 Oct): yes, in parallel.**
   Under the re-split the laptop runs L1 → L1b → L3 → L2 now, and L4–L10 as the Mac's RV entries arrive. (Plans'
   decision 1 "after #55" is superseded for these stages.)
5. ~~Correct WYOMING-PLAN §9 to 10310/10312.~~ **Done by the Mac (29 Oct).**

## 7. Troubleshooting (laptop)

### LM Studio can't load any model — missing temp folder
**Symptom:** every load fails, including a JIT load from another tool, with a temp-dir error such as
`ENOENT … mkdtemp` / `Failed to create temporary directory`. `/api/v1/models` still lists the models and reports
`loaded_instances: []`, so it looks like the model is simply not loading.
**Cause:** LM Studio's internal scratch folder is missing (`~/.lmstudio/.internal/temp`).
**Fix (on the machine running LM Studio):**
```sh
mkdir -p ~/.lmstudio/.internal/temp
```
then retry the load. Verified on the laptop 2026-10-30: nothing would load — not from the app and not through Hermes'
JIT path — until that folder existed. Create it with the same user that runs LM Studio, and check the same path on the
Mac if a load ever fails there.

### Every transcription fails with `cudaErrorInvalidDevice: invalid device ordinal`
**Symptom:** dictation and `/v1/audio/transcriptions` return **500**, the worker log ends with
`RuntimeError: parallel_for failed: cudaErrorInvalidDevice: invalid device ordinal` inside
`faster_whisper/transcribe.py` → `model.encode`. It looks like “Whisper won't load” and it is **not** a VRAM shortage —
freeing LM Studio's model changes nothing.
**Cause:** the worker's CUDA context went invalid (typically after the card was fully occupied and something reset the
device — a driver-level event, or LM Studio loading a large model while the worker held a context).
**Fix:** recreate the worker so it gets a fresh context (this is not a code change):
```sh
cd worker/cuda
WORKER_IMAGE=whisper-asr-api:local docker compose -f docker-compose.yaml --env-file ../../.env \
  up -d --force-recreate --no-build whisper-asr-api
```
Then confirm `/health` 200 and one transcription. Seen 2026-10-30 on the laptop: the same request that had failed
answered **200 in 6 s** after the recreate, with the GPU sharing freeing LM Studio's model first.
