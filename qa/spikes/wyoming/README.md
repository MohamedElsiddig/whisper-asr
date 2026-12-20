# L3 — P10 S0a: Wyoming spike

Stage: `docs/plans/LAPTOP-GUIDE.md` §L3 (`docs/plans/WYOMING-PLAN.md` §2, §3.5, §5.1, §9 S0a). Throwaway spike
scripts; **nothing here is deployed**, nothing outside `qa/spikes/wyoming/` is touched, and the spike
is never merged. The real protocol core is Mac-built (`MW1`); this image only proves the wire, the
caps, and what only the laptop can measure (peer address, range publish on one address, free ports,
Smart swap cost on the 8 GB card, LM Studio from the bridge). The Local LLMs plugin's own surface is
**not** measured here — it needs the owner's HA (§6).

`qa/` is gitignored: these seven files must be `git add -f`'d at commit time, and **only** these
seven — `__pycache__/` in this directory is host-compiled bytecode and must not be committed.

**Owner gate (29 Oct, quoted):** *"all-day GPU window; permission to unload any LM Studio model."*
Baseline restored at the end: LM Studio **0 loaded**, Large-v3 **unloaded**, app/worker containers
untouched.

## Files

| file | does |
|---|---|
| `Dockerfile` | `python:3.12-slim` + `wyoming==1.10.2`, scripts copied, `ENTRYPOINT [] CMD []` |
| `server.py` | two asyncio listeners (10310 `en`, 10312 `ar`), capped framing, PCM → WAV → the live worker |
| `client.py` | the real library client (`AsyncTcpClient`): `describe` → `info`, then one `transcript` |
| `proxy_stub.py` | `:10320` logging stub for HA's Local LLMs plugin; refuses 1234 / the Wording port |
| `swap_cost.py` | host-side swap cost both ways, `nvidia-smi` sampled, JSON out |
| `.dockerignore` | no WAVs, no `.env*`, no `__pycache__`, no `out/` in the build context |

`swap_cost.py` runs on the host with `python3 -I` (it reads `nvidia-smi` and talks HTTP; nothing is
installed). The other three run in the image.

## Running it

The LAN address is entered **on the machine** and kept in a shell variable — it never goes into a
file in this repo. `192.168.1.50` below is the guide's placeholder.

```sh
cd /path/to/whisper-asr
export LAN_IP=$(ip -4 -o addr show scope global | awk '$2!="tailscale0" {split($4,a,"/"); print a[1]; exit}')
export WORKER_TOKEN=$(sed -n 's/^WORKER_TOKEN=//p' .env | tail -n 1 | tr -d '"')   # never printed

docker build -t wyoming-spike:local qa/spikes/wyoming
docker run --rm -d --name wyoming-spike --add-host host.docker.internal:host-gateway \
  -p "$LAN_IP:10310-10319:10310-10319" -p "$LAN_IP:10320:10320" \
  -e WORKER_TOKEN -e WORKER_URL=http://host.docker.internal:9000 \
  -v ~/lfm3-spike/clips:/clips:ro \
  wyoming-spike:local sh -c 'python -u /app/server.py & python -u /app/proxy_stub.py \
    --app-url http://host.docker.internal:8010 & wait'

# one request per listener, from another container (this is the "LAN-ish" client)
docker run --rm -v ~/lfm3-spike/clips:/clips:ro --entrypoint python wyoming-spike:local \
  /app/client.py --host "$LAN_IP" --port 10310 --language en --wav /clips/clip-02.wav
docker run --rm -v ~/lfm3-spike/clips:/clips:ro --entrypoint python wyoming-spike:local \
  /app/client.py --host "$LAN_IP" --port 10312 --language ar --wav /clips/clip-ar.wav

docker logs wyoming-spike          # conn peer=… / done listener=… chars=… secs=…
```

The `sh -c …` suffix is needed because the image has `ENTRYPOINT [] CMD []`: the guide's §L3 step-3
command without it starts nothing and the container exits at once.

Clips: `~/lfm3-spike/clips/clip-02.wav` (5 s English) and `clip-ar.wav` (5.6 s Arabic), cut by
`qa/spikes/lfm3/clips.sh`; missing → cut them there first.

Swap cost is five runs each way, on the host, inside the GPU window:

```sh
export WORKER_TOKEN=$(sed -n 's/^WORKER_TOKEN=//p' .env | tail -n 1 | tr -d '"')
python3 -I qa/spikes/wyoming/swap_cost.py --probe            # 0 = box empty & idle
python3 -I qa/spikes/wyoming/swap_cost.py --dir-a --runs 5   # qwen → unload → Arabic cold-loads Large-v3
python3 -I qa/spikes/wyoming/swap_cost.py --dir-b --runs 5   # Large-v3 → unload → load qwen (echo config)
python3 -I qa/spikes/wyoming/swap_cost.py --restore          # 0 loaded, worker []
```

## Guarantees the scripts enforce

* **Caps are checked before allocating**: header ≤ 4 KiB, `data` block ≤ 16 KiB, one event's
  payload ≤ 64 KiB, one utterance ≤ 30 s (960 000 B), 4 connections per listener. Over a cap → an
  `error` event with the code and the connection closes; the 5th connection is closed before a byte
  is read.
* **Logging is two lines and nothing else**: `conn peer=<ip> port=<p> listener=<en|ar>` and
  `done listener=<en|ar> chars=<n> secs=<f>`. A failure adds ` err=<code>` to the `done` line. Never
  transcript text, never the token, never audio, never a path.
* **The token never leaves the environment**: `-e WORKER_TOKEN` (name only), `Authorization: Bearer`
  built in-process. No `set -x`, no token on a command line, none in a log or a result.
* **The LM Studio base URL is never printed**: `swap_cost.py` and `proxy_stub.py` read it from the
  live app (`GET /api/textmodel`) and only ever report ports/counts/enums. Error messages are
  enums (`unreachable`, `lm_load_http_500`), never a URL.
* **Residency (LM Studio)**: every load keeps its `instance_id` in `--state`
  (`~/wyoming-spike/out/state.json`); every unload is **by that id**, only for instances this spike
  created, and an unload we cannot confirm keeps the id tracked (so `--restore` can still find it).
  A foreign instance stops the run and is never touched. `finally` unloads ours, so an exception
  still leaves the box clean; a run whose cleanup is not verifiably clean exits **5**.
  *The worker side is different*: it has no instance ids, so Large-v3 is dropped with
  `POST /models/large-v3/unload` (busy-gated, idempotent) and only when this spike's own `/v1` call
  caused the load.
* **No `:1234`, ever.** The stub refuses to bind 1234 and the port of the app's configured Wording
  base URL (resolved at start-up), exit 4. The spike publishes only the range + 10320 on the one LAN
  address; nothing binds `0.0.0.0:103xx`.

## Exit codes

`server.py`: 0 on Ctrl-C, 64 `WORKER_TOKEN` missing. (`docker stop` → 143; it is not a clean-exit
claim.)
`client.py`: 0 got `info` + `transcript` **and** `languages == [--language]` **and** a non-empty
transcript, 2 bad clip, 3 no `info`, 4 `error` event, 5 timeout, 6 answered but did not prove the
stage (wrong languages or 0 characters).
`proxy_stub.py`: 0 served / `--check-ports` clear (free, Wording resolved, and not a refused port),
3 the app cannot be read, 4 refused or busy port, 5 port held.
`swap_cost.py`: 0 measured and clean, 3 unreachable, 4 box not empty / not idle, 5 a model was left
loaded or cleanup could not be verified, 6 a call failed, 64 usage.

## Results (measured 2026-10-29, laptop, RTX 4070 8 GB)

Environment: `python:3.12-slim`, `wyoming==1.10.2`, the live CUDA worker (`large-v3` on disk,
`large-v3-turbo` default), the LM Studio box (7 models). Counts only — no transcript text, no base
URL, no real address. Raw JSON scratch (not committed): `/tmp/opencode/l3/`.

### 1. Info + Transcript (library client, one request per listener)

| port | listener | `Info.languages` | `chars` | `secs` (audio-stop → transcript) | model state |
|---|---|---|---|---|---|
| 10310 | en | `["en"]` | 71 | 1.731 | Large-v3 cold-loaded by this request |
| 10312 | ar | `["ar"]` | 17 | 0.576 | Large-v3 warm |

Both exited 0. `Info` parsed by `wyoming.info.Info.from_event`; `Transcript` by
`Transcript.from_event`. Exit 0 is gated on the claim itself (languages exactly `["en"]`/`["ar"]`
and a non-empty transcript), not on a socket answering. An earlier run on the same code paths gave
1.428 s (cold) / 0.559 s (warm) with the same 71/17 characters; the cause of the cold-load spread was
not isolated (it also followed an image rebuild and a container restart).

### 2. Peer IP seen in the container

| client | peer logged | verdict |
|---|---|---|
| container on this host → laptop LAN address | `docker-gateway` | **`docker-gateway`** — correct for a Docker-bridge source |

The honest finding: **this is not a LAN client.** A container on the laptop reaches the published
port through the bridge, so the source is the bridge gateway. **The real LAN-client verdict is the
Mac's half** (`192.168.65.1` expected under Docker Desktop) — and, for the laptop, a client on
another machine. Exact command for the Mac (while the laptop's spike runs):

```sh
docker run --rm -v ~/lfm3-spike/clips:/clips:ro --entrypoint python wyoming-spike:local \
  /app/client.py --host 192.168.1.50 --port 10310 --language en --wav /clips/clip-02.wav
docker logs wyoming-spike        # on the laptop: `conn peer=` must be the Mac's LAN IP, not a gateway
```

### 3. Range publish on one address only

| check | result |
|---|---|
| listeners on the LAN address, 10310–10320 | 11/11 (`-p $LAN_IP:10310-10319` + `-p $LAN_IP:10320`) |
| listeners on `0.0.0.0`, ports 10300–10329 | **0** |
| `:8010` binding before → during → after | `0.0.0.0:8010` unchanged |
| `:9000` binding before → during → after | `0.0.0.0:9000` unchanged |
| app container id before → after | `2bd7d595cdf6` → `2bd7d595cdf6` |
| worker container id before → after | `ba3e605f8d17` → `ba3e605f8d17` |

### 4. Free ports 10300–10320

| window | 10300–10309 | 10310–10319 | 10320 |
|---|---|---|---|
<!-- "before" was the same `ss -ltn` probe taken at the start of the run; only the during/after
     snapshots were archived in scratch. -->
| before | free | free | free |
| during (spike up) | free | published on the LAN address only | published on the LAN address only |
| after cleanup | free | free | free |

What held 10300/10302 before the run: **nothing** — the old HA STT services are not running on this
laptop, so no migration conflict was observed here.

### 5. Smart swap cost, 5 runs each way (budget 1.2–2.0 s)

| direction | seconds (5 runs) | p50 | max | within 2 s | GB |
|---|---|---|---|---|---|
| **A** qwen loaded → unload by id → Arabic `/v1` cold-loads Large-v3 | 1.582, 1.590, 1.551, 1.588, 1.555 | **1.582** | **1.590** | 5/5 | qwen freed **5.3**, Large-v3 **5.21–5.3** |
| **B** Large-v3 → worker unload → load qwen (`echo_load_config`) | 1.840, 1.841, 1.834, 1.826, 1.823 | **1.834** | **1.841** | 5/5 | Large-v3 freed **3754 MiB (3.67)**; qwen **5.3** |

Breakdown (medians): A = LM Studio unload 0.15 s + worker call (cold load + inference on a 5.6 s
Arabic clip) ≈1.42 s. B = worker unload 0.13 s + LM Studio load 1.70 s (reported
`load_time_seconds` 1.68). Echoed load config: `context_length 45056`, `flash_attention true`,
`offload_kv_cache_to_gpu true`, `eval_batch_size 2048`, `physical_batch_size 512`, `parallel 4`,
`context_checkpoints 32` — the box chose 45056, **not** the plan's 20480.

VRAM observed (`nvidia-smi`, idle 266 MiB, sampled every 0.3 s so the peak is a **lower bound**):
qwen3.8-4b reaches **5.3 GiB**, Large-v3 **3.67 GiB steady / ~5.2–5.3 GiB peak during the first
inference** (3754 MiB freed by the worker's own unload). Both directions stay inside the 1.2–2 s
command budget on this card, but a **swap is the whole budget**: no head-room for a slow first
token.

`--probe` before and after: `lm_loaded 0`, `worker_loaded []`, `gpu ~266 MiB` — the baseline held.
`--restore` exited 0 with `lm_loaded_now 0`, `worker_loaded_now []`. Two defensive patches landed
after the 5-run numbers were taken (a failed unload can no longer drop an id from tracking; the
worker model is tracked before the call that may load it, and an unclean cleanup now exits 5); a
1-run re-validation of each direction after them passed with `cleanup` clean and exit 0 (its output was
not archived separately).

### 6. `:10320` stub — self-test (the plugin has **not** been pointed at it)

Method + path only (counts). These are the stub's own answers, not HA traffic:

| method | path | status | count |
|---|---|---|---|
| GET | `/v1/models` | 200 (one fake model) | 1 |
| POST | `/v1/chat/completions` | 501 | 1 |
| GET | `/v1/completions` | 404 | 1 |
| GET | `/api/v1/models` | 404 | 1 |
| GET | `/health` | 404 | 1 |
| POST | `/v1/models` | 404 | 1 |

Refusals:

| test | result |
|---|---|
| `--port 1234` (LM Studio) | `{"error":"refused_port","port":1234}`, exit **4** |
| `--port 18080` with a fake app reporting a Wording base URL on 18080 | `{"error":"refused_port","port":18080}`, exit **4** (proves the port comes from the app, not a hardcode) |
| `--check-ports` during the run (host view) | `free:false`, `wording_resolved:true`, `refuses_1234:true`, exit 4 |
| `--check-ports` after cleanup | `free:true`, `wording_resolved:true`, exit 0 |

**Not measured — needs the owner:** point HA's Local LLMs plugin at the laptop's `:10320` once and
record the endpoints it really calls. Hand-off: *owner, one HA edit; no laptop window needed.* Until
then the proxy surface for `MP` must be taken from the plan (§12: `/v1/models`,
`/v1/chat/completions`, `/v1/completions`, `/v1/responses`, read-only `/api/v0`·`/api/v1`), **not**
from this table.

### 7. LM Studio from the Docker bridge

| image | URL | result |
|---|---|---|
| `curlimages/curl:latest` (pulled for the test, removed after) | `host.docker.internal:1234/v1/models` | **200** |

So LM Studio already serves the Docker bridge on this laptop (the clean-up/proxy path's prerequisite
holds). If it stops working, LM Studio's "serve on local network" setting is the thing to check.

### Framing caps, exercised on the wire (no publish, `--network none`)

| attempt | answer |
|---|---|
| 5 002-byte header line | `error{header_too_large}`, closed |
| `data_length: 20000` | `error{data_too_large}`, closed |
| `payload_length: 70000` | `error{payload_too_large}`, closed |
| 31 × 32 KiB audio chunks (the cap is crossed on the 30th: 983 040 B > 960 000 B) | `error{utterance_too_long}`, closed |
| 5th concurrent connection | connection reset, **no** `conn` line (capped before reading) |

## Stop-and-ask triggers

None were hit:

| trigger | outcome |
|---|---|
| a LAN client is seen as the gateway | not applicable to this test: the client was a container on this host, so `docker-gateway` is the correct answer; the LAN verdict is the Mac's |
| 10310–10320 not free | they were free |
| swap cost blows the 1.2–2 s budget | no: p50 1.58 s (A) / 1.83 s (B), 10/10 inside 2 s |
| the plugin calls endpoints outside the approved surface | not measured (needs the owner's HA) |
| LM Studio unreachable from the bridge | no: 200 |

## Cleanup (verified)

`docker ps -a --filter name=wyoming-spike` → 0; `wyoming-spike:local` and `curlimages/curl`
removed; 10300–10320 free; LM Studio `0` loaded; worker `loaded_models: []`; app `2bd7d595cdf6` and
worker `ba3e605f8d17` unchanged; GPU back to ~266 MiB.

## For the Mac (one line)

**S0a DONE — peer IP Linux = `docker-gateway` (container client; the LAN verdict is the Mac's half),
swap cost = p50 1.58 s / max 1.59 s (A) and p50 1.83 s / max 1.84 s (B), proxy endpoints =
**unmeasured** (stub self-test only; plan surface applies), LM Studio from bridge = 200, free ports =
10300–10320 all free (nothing holds 10300/10302).**
