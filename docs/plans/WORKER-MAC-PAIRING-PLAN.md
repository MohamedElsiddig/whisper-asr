# #50 — a Mac as a remote worker (pairing plan)

> **Purpose:** Plan for pairing a Mac as a remote worker. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Status: **PLAN** (architect, 10 Nov). Nothing built. Owner-approved direction (10 Nov) items (1)–(4) below; the
numbered owner questions at the end are still open.

Placeholders throughout: the app machine is `192.168.1.50` / `gpu-laptop`, the Mac is `192.168.1.60`, home is
`/Users/you`. Never put real values in this file.

## 1. Summary

The laptop's app can already set up a GPU box. Setting up an **Apple Silicon Mac** as its worker fails because the agent
(`worker/agent/install.sh`) treats every Mac like a CPU-only box, looks for a repo checkout only in `$PWD` or
`~/.whisper-asr`, and would start a **second** worker on port 9000 (the Mac app's own port). The fix:
- say the right thing per CPU type;
- when the Mac already runs its own native worker, **pair** with it: add a second, per-app token that can be
  revoked, and open a separate LAN listener that accepts only paired tokens. The Mac's own token and its
  `127.0.0.1:9001` listener stay untouched;
- on a Mac with no worker, install a small worker bundle served by the app into `~/.whisper-asr`, run it under
  launchd, and pair it the same way. No repo and no GitHub are needed;
- find an existing checkout in more places.

## 2. Current behaviour (verified in the code, 10 Nov)

| # | Where | What happens | Effect on the owner's test |
|---|-------|--------------|----------------------------|
| B1 | `install.sh` `check_mac()` (~l.546) | Always prints "This Mac has no NVIDIA GPU: the worker runs on the CPU … about 1x realtime". `ARCH` is detected (`AGENT_UNAME_M`) but never used. | Wrong on Apple Silicon: MLX runs on the GPU through Metal. |
| B2 | `install.sh` `detect_repo()` (~l.403) | Looks only at `--repo`, `WHISPER_REPO`, `$PWD` and `~/.whisper-asr`. | `curl … \| sh` run from `~` → "No worker checkout found here". |
| B3 | `install.sh` `DEFAULT_PORT=9000` + `check_mac` → `require_port "$PORT"` | On a Mac, 9000 is the **app's** port (the `Makefile` default `APP_HOST_PORT`). | With a checkout found, the run would stop with "Port 9000 is already in use", or (with `--port`) start a second worker. |
| B4 | `install.sh` `start_mac()` | Starts `worker.py` with `PORT=$PORT`, but `worker.py` reads **`WORKER_PORT`** and **`WORKER_HOST`** (l.50–51). | Any Mac install would listen on `127.0.0.1:9001` whatever `--port` says, so the LAN could never reach it and the app's verify would always fail. (Latent bug; tests stub it out.) |
| B5 | `install.sh` `start_mac()` | `nohup` with a pid file: no supervisor and no restart after a reboot. `worker/supervisor.sh` exists, but the agent doesn't use it. | The app's watchdog `/shutdown` (`runner.py` `_watchdog_restart`) would kill the worker for good. |
| B6 | `install.sh` `do_uninstall()` Mac branch | Kills whatever pid is in `$REPO/run/worker.pid`. | **Hazard:** run from the owner's checkout, `--uninstall` stops the Mac's **own** supervised worker. |
| B7 | `install.sh` `check_mac()` | Accepts Python **3.9**. `worker/setup.sh` `find_python` needs **≥ 3.10** (mlx), and macOS's `/usr/bin/python3` is 3.9. | It would pass the check and then fail at `pip install`. |
| B8 | `install.sh` `ensure_mac_env()` | Installs `mlx-whisper huggingface_hub` by hand into `$REPO/.worker-env`, a copy of `setup.sh`'s `PKGS`. | Two sources for one list. |
| B9 | `install.sh` `wait_health` / `test_connection` / final message, and `resume_token` | Linux wording on the Mac (`docker compose … logs`, `worker/cuda/.env`, "Keep $REPO/worker/cuda"). | Misleading sentences on the Mac. |
| B10 | `worker.py` `_auth()` (l.1148) | One token (`WORKER_TOKEN`), one listener (`WORKER_HOST`=127.0.0.1 : `WORKER_PORT`=9001). | No way to admit a second app without sharing the Mac app's own token or exposing it on the LAN. |
| B11 | `web/src/components/WorkerSetup.tsx` l.518 | The "This machine" Mac path shows the same CPU / 1× realtime note. | Same wrong claim in the console (a UI change, so it needs a design review; see T12). |
| B12 | `install.sh` `scan_addresses()` Darwin | Uses the first of `en0/en1/en2` that has an address. | Can pick the wrong interface (for example Wi-Fi when Ethernet faces the app). |

How the Mac's own worker runs today: `make up` / `make worker-start` → `worker/setup.sh worker_start` sources the
repo's `.env` (`WORKER_TOKEN`, `WORKER_PORT`), `cd "$ROOT"`, then runs
`nohup sh worker/supervisor.sh <env>/bin/python worker/worker.py >> run/worker.log` with the pid in
`run/worker.pid`. The script path is **relative**, so the process's command line does not show the repo. The
current directory does. The Docker app reaches the worker through `host.docker.internal:9001` (`.env.example`
`WORKER_URL`).

App side (`app/src/whisper_app/worker_setup.py`): `TARGET_KINDS = {"nvidia": "openai_compatible", "mac": "native"}`.
`POST /api/worker/pair` issues a fresh 43-character token on the first callback. `_finish()` checks the worker
with that token through `WorkerClient.health()` before it creates a `native` row. `GET /api/worker/install.sh`
serves `/app/agent/install.sh` (`app/Dockerfile`: `COPY worker/agent ./agent`). It is exempt from the access
password (`auth.py` `_exempt`).

## 3. Design

### 3.1 (1) The right message for each CPU type

New `mac_kind()` in `install.sh`:
- `apple`: `uname -m` = `arm64`, **or** `sysctl -n hw.optional.arm64` = `1` (an Apple Silicon Mac whose shell runs
  under Rosetta reports `x86_64`). Message: "This Mac runs the worker on its GPU (Apple Silicon, MLX)."
- `intel`: anything else. MLX ships **no Intel wheels** and `worker.py` imports `mlx.core` at the top, so the
  native worker cannot run there at all, not even slowly. The owner asked for "the CPU warning" on x86_64; the
  honest version is to **stop** there with one sentence (see owner question Q1).
- The Python found must also be arm64: `python3 -c 'import platform; print(platform.machine())'` = `arm64`.
  Otherwise stop: "That Python is an Intel (Rosetta) build; MLX needs a native arm64 Python 3.10+ (brew install
  python@3.12)".
- Python minimum raised to **3.10** (B7), matching `setup.sh`.
- Test hook: `AGENT_SYSCTL_ARM64` (like `AGENT_UNAME_M`).
- The machine JSON sent to the app gets `gpu: "Apple <chip> (Metal)"` from
  `sysctl -n machdep.cpu.brand_string` (hook `AGENT_CPU_BRAND`), so the wizard's machine line is right as well.

### 3.2 Three Mac modes, chosen in this order

`check_mac()` becomes a mode picker. Nothing is installed or started until the mode is known.

| Mode | When | What the agent does |
|------|------|---------------------|
| **pair** | A native worker is already running on this Mac (§3.3). | Adds a paired token and makes sure the LAN listener is up. It never starts, stops or reconfigures that worker. |
| **checkout-stopped** | No worker running, but a checkout with a usable env and `.env` is found (§3.6). | Asks (Q4). Recommended: stop and say "This Mac's own worker isn't running — start it with `make worker-start` in <repo>, then run the command again." The agent starts nothing that belongs to the Mac's own app. |
| **bundle** | Neither of the above. | Bundle install into `~/.whisper-asr` with launchd (§3.5), then pair it the same way. |

Both outcomes end the same way: the remote app reaches the Mac at **`http://<mac-lan-ip>:9002`** with its own
paired token. There is one code path for "a remote app talks to a Mac worker".

### 3.3 Finding the existing worker

`find_native_worker()`, all read-only, first hit wins:
1. `curl -s http://127.0.0.1:${WORKER_PORT:-9001}/health` **without** a token gives `401` with the body
   `{"error": "missing or invalid X-Worker-Token"}`. That exact sentence comes from `worker.py`, so a stranger's
   service on 9001 is not mistaken for a worker. A 401 with a different body means "port 9001 is taken by
   something else" and the run stops.
2. Its pid: `lsof -nP -iTCP:9001 -sTCP:LISTEN -t`. Its working directory: `lsof -a -p <pid> -d cwd -Fn`. Its
   script: `ps -o command= -p <pid>`. A relative `worker/worker.py` plus that cwd gives the checkout (this is how
   `setup.sh` starts it). An absolute path gives `dirname(dirname(path))`.
3. **Capability check:** the checkout's `worker/worker.py` must contain the marker `PAIRED_TOKENS_VERSION`
   (added in T3). If it is missing, the running worker predates pairing, and the run stops: "This Mac's worker is
   older than Mac pairing — update it (git pull, then make worker-stop worker-start), then run the command
   again." The agent never restarts the owner's worker itself (Q5).
4. Test hooks: `AGENT_LSOF`, `AGENT_PS` (stub binaries on `PATH` work too).

### 3.4 (2) Pairing an existing worker: tokens file and LAN listener

**Tokens file.** `$WORKER_DATA_DIR/paired-apps.json`. The default `WORKER_DATA_DIR` is already
`~/Library/Application Support/Whisper ASR/worker` (`worker.py` l.145; `idle.json` lives there). Mode 0600, in a
0700 folder:

```json
{"version": 1,
 "lan": {"bind": "0.0.0.0", "port": 9002},
 "apps": [{"id": "p_<8 hex>", "label": "gpu-laptop (http://192.168.1.50:8010)",
           "sha256": "<hex of the token>", "allow_from": ["192.168.1.50"],
           "created_at": "2026-11-10T12:00:00Z"}]}
```

- **Only a SHA-256 of each token is stored.** The token is 43 random URL-safe characters, so a plain hash is
  enough. Compare with `hmac.compare_digest` on the hex digests.
- `WORKER_TOKEN` (env / `.env`) is **never read, written or compared** by the pairing code. The two credentials
  never touch.
- The file is written only through a new stdlib-only helper, **`worker/paired_tokens.py`** (no mlx, so the
  agent can run it with any Python 3.9+):
  `python3 -I worker/paired_tokens.py add --label L --allow-from IP [--port 9002]` (token read from **stdin**,
  never argv) · `list` · `revoke <id|label>` · `path`. Writes are atomic (tmp + `os.replace`, umask 077). `worker.py`
  loads it by path, the same way it loads `cuda/idletimers.py`.

**Worker behaviour (`worker.py`).**
- **The primary listener is unchanged:** `WORKER_HOST:WORKER_PORT` (127.0.0.1:9001), primary token only. A
  paired token is **refused** there (401), so it can never act as the local app.
- **LAN listener:** a second `ThreadingHTTPServer` on `lan.bind:lan.port` (default `0.0.0.0:9002`) using the
  same `Handler` class with `server.scope = "paired"`. It accepts **only** paired tokens, never the primary token.
  So the Mac app's token is never usable from the LAN, even if it leaks.
- **Hot reload, no restart:** the existing `_idle_loop` thread (or a 5 s timer) stats the file. When the mtime
  changes, it reloads. With at least one paired app, it opens the LAN listener if it isn't open. With none, it
  closes it. Pairing and revoking therefore never restart the worker or interrupt a job of the Mac's own app. The
  new state is logged with ids and labels only, never token hashes.
- **Source allowlist:** on the LAN listener, a request is accepted only when the token matches an entry **and**
  the client IP is in that entry's `allow_from` (when that list isn't empty). Otherwise the answer is 401, with
  the same body as a bad token so nothing leaks. See Q3.
- **Paired scope: what a remote app may call.**

  | Route | Paired scope | Why |
  |-------|--------------|-----|
  | `GET /health` | allowed, **redacted** (`model_path`, `models_root` and other local paths dropped; adds `"scope":"paired"`) | No `/Users/you/...` leaves the Mac. |
  | `POST /transcribe`, `/detect`, `/download`, `/download/cancel`, `/unload`, `/text/generate` | allowed | What a worker is for. `busy` already serialises the GPU. `/download` is bound by `WORKER_DOWNLOAD_ALLOWLIST`. |
  | `POST /config` | **403** `{"code":"not_for_paired_app"}` | It writes the Mac owner's `idle.json`. |
  | `POST /text/context` | **403** | It drops the resident text model and changes the Mac's `n_ctx`. |
  | `POST /shutdown` | **403** | A remote watchdog must not kill the Mac's worker in the middle of its own app's job. |

  App tolerance (checked in the code): `runner._watchdog_restart` catches `WorkerError` and logs it.
  `live.py` `set_floor` logs a `WorkerStatusError`. `services.py` `set_idle` maps it to `502 worker_refused`.
  None of these crash. See Q2 for the scope choice and T9 for the console copy.
- **Sharing one GPU:** the two apps queue on the existing `ModelState.busy` lock. `/text/generate` already
  answers 409 while a transcription runs. No new locking is needed, but the remote app sees slower or "busy"
  answers while the Mac's own app is working. The owner should know this (it's in the risks).

**Agent flow in pair mode.** Phases are unchanged, so the wizard's six steps still fit:
1. `checking`: arch, Python, find the worker, capability marker, LAN port free (or already ours).
2. `installing`: `paired_tokens.py add` with the issued token on stdin, `--label "<app host> (<APP>)"`,
   `--allow-from <app host IP>` (from `--app`, resolved with `dscacheutil -q host` or used as is when it is
   already an IP). A re-run from the same app (same label) **replaces** its own entry, so there is never a pile of
   stale tokens.
3. `starting`: wait (up to about 15 s) until `127.0.0.1:9002/health` with the paired token answers 200.
   Loopback is inside `0.0.0.0`, and `127.0.0.1` gets an implicit `allow_from` pass so the agent can check it.
   Note for review: the alternative is to let the agent check from the LAN IP itself.
4. `registering`: advertise `http://<ip>:9002`. The IP is `ipconfig getifaddr` of the interface from
   `route -n get <app host>` (fixes B12), falling back to en0..en2. `AGENT_ADVERTISE_URL` still overrides it.
5. `downloading`: unchanged (`POST /download` through 9002 with the paired token; usually "already present").
6. `testing` / `ready`: unchanged. The app's `_finish()` checks `http://<ip>:9002` with its own token.
- On macOS, if `socketfilterfw --getglobalstate` reports the application firewall as on, add one line: "macOS may
  ask to allow incoming connections for Python — click Allow". If the app's check then fails, the sentence names
  port 9002 and the firewall.

**Revoking.**
- On the Mac: `python3 worker/paired_tokens.py revoke <id>`, or `make worker-paired` (list) and
  `make worker-unpair ID=…` (thin Makefile targets). The change takes effect within 5 s, with no restart.
- From the agent: `install.sh --uninstall --app <url>` in pair mode removes **only** that app's entry (matched by
  label). It never stops the worker (fixes B6). With no `--app`, it lists the entries and removes nothing.
- On the remote app: deleting the worker row doesn't revoke anything (the app never connects to the Mac). Say so
  in the Workers delete confirmation; that's a later UI item.

### 3.5 (3) Bundle install on a Mac without a worker

**What the app serves.** `GET /api/worker/bundle.tar.gz` is built at request time in memory from
`/app/agent/bundle/` with fixed mtimes and owner 0, so it's byte-stable for a given image, and returned with an
`X-Bundle-Sha256` header. Contents (`app/Dockerfile` copies them; one source each, no forks):

```
worker/worker.py
worker/cuda/idletimers.py       # worker.py loads it by path (l.129-132)
worker/paired_tokens.py         # new
worker/supervisor.sh            # restart on exit + kill after 3 failed /health
worker/setup.sh                 # creates .worker-env with find_python >= 3.10 and PKGS (fixes B7/B8)
worker/run-worker.sh            # new: sources ~/.whisper-asr/.env and execs supervisor.sh (launchd entry point)
worker/parakeet-requirements.txt  # so `setup.sh setup-parakeet` works later (optional add-on)
BUNDLE_VERSION                  # sha256 of the files above
```

- **Auth:** the bundle has no secrets, but it's gated on the **setup's issued token**
  (`X-Worker-Token`, `WorkerSetupStore.by_token`). Only an agent in the middle of a live setup can fetch it. Add
  the exact path to `auth.py` `_exempt` (GET only), next to `install.sh`. A wrong token counts against the same
  rate limit as `/api/worker/pair`.
- New setting `worker_agent_bundle: str = "/app/agent/bundle"` in `config.py`. `503` with one sentence when the
  folder is missing, like `install.sh`.

**What the agent does.**
1. `checking`: Apple Silicon, arm64 Python ≥ 3.10 (else print `brew install python@3.12` and stop; installed only
   with `--allow-packages`), disk ≥ 6 GB in `~`, **9001 and 9002 free on loopback**. If 9001 is held by a
   non-worker, stop with one sentence. The LAN port can be changed with `--port N`; on a Mac, `--port` now means
   the LAN port. `DEFAULT_PORT` becomes OS-specific: 9000 on Linux, **9002** on Darwin (fixes B3).
2. `installing`: download `$APP/api/worker/bundle.tar.gz` with the token into a fresh temp dir and compare it with
   `X-Bundle-Sha256`. This only catches a truncated download, not tampering; see the risks. Extract into
   `~/.whisper-asr/` and refuse any member path with `..` or a leading `/`. Write `~/.whisper-asr/.agent-installed`
   as the ownership marker. Then `sh ~/.whisper-asr/worker/setup.sh setup` with `WORKER_ENV_DIR=~/.whisper-asr/.worker-env`
   and `ENV_FILE=~/.whisper-asr/.env`, under the usual `--allow-packages` rule (50b: without it, print the
   commands and stop).
   - `~/.whisper-asr/.env` (0600): a **local** `WORKER_TOKEN` (random, 48 hex). It is used only by the
     supervisor's loopback health check, never sent anywhere. Plus `WORKER_PORT=9001` and `WORKER_HOST=127.0.0.1`.
   - The **issued** token goes into the tokens file through `paired_tokens.py add`, the same as pair mode.
3. `starting`: write `~/Library/LaunchAgents/local.whisper-asr.worker.plist` (`RunAtLoad`, `KeepAlive`,
   `WorkingDirectory=~/.whisper-asr`, `ProgramArguments=[/bin/sh, ~/.whisper-asr/worker/run-worker.sh]`, logs to
   `~/.whisper-asr/run/worker.log`). No token in the plist. Then
   `launchctl bootstrap gui/$(id -u) <plist>` (on a re-run: `bootout` first, then `bootstrap`). The label sits
   next to the existing `local.whisper-asr.helper` and `.dictate` agents. Test hook: `AGENT_LAUNCHCTL` (stub).
   - launchd's `KeepAlive` plus `supervisor.sh` gives two layers: launchd restarts the supervisor, and the
     supervisor restarts or kills a stuck worker. Keeping the supervisor means the wedge detection
     (3 failed `/health`) isn't lost. The alternative was launchd alone; it was rejected because it loses wedge
     detection.
4. From `registering` on: the same as pair mode (9002, advertise, download, test, ready). The first model
   download is about 1.6 GB (turbo). Models go to `~/.lmstudio/models` if LM Studio is installed, otherwise the
   app models folder (the existing `worker.py` rule).
- **Re-run:** if `.agent-installed` exists and `BUNDLE_VERSION` differs, replace the files, keep `.worker-env`,
  `.env` and the tokens file, and `launchctl kickstart -k` the agent. If the version is the same, only re-pair.
- **`--uninstall`:** `bootout` the agent, remove the plist, remove its own entry from the tokens file. If
  `.agent-installed` is present and no paired apps are left, remove `~/.whisper-asr/worker` and `.env`.
  `--purge` also removes `.worker-env`. Models in `~/.lmstudio` / Application Support are kept.

### 3.6 (4) Finding a checkout in more places

`detect_repo()` candidates, in order: `--repo` → `WHISPER_REPO` → **the running worker's checkout** (§3.3) →
**the `local.whisper-asr.helper` LaunchAgent's repo argument**
(`plutil -extract ProgramArguments.1 raw ~/Library/LaunchAgents/local.whisper-asr.helper.plist`; the helper is
started with the repo path, so this finds the Mac app's checkout even when the worker is stopped) → `$PWD` →
`~/.whisper-asr`. No user path is ever hard-coded. On a Mac, the checkout is only used to **identify** the Mac's
own worker (pair / checkout-stopped). The agent **never** runs a worker from it or writes into it (no
`.worker-env`, no `run/`). This removes B4, B5 and B6 for the owner's checkout. On Linux, the existing behaviour
stays the same, plus the new candidates.

## 4. Security

1. **The Mac's own app is never touched:** the code never reads, writes or replaces `WORKER_TOKEN` or the repo
   `.env`. Port 9000 is never bound or probed on a Mac (only 9001 for detection, 9002 for LAN). The primary
   listener keeps its bind. The agent never starts, stops or restarts a worker it didn't install (it checks
   `.agent-installed` and the launchd label).
2. **Separate credentials:** one token per remote app. Only a hash is stored. Each one can be revoked alone and
   takes effect in 5 s or less. The primary token is refused on the LAN listener, and paired tokens are refused on
   the primary one.
3. **LAN exposure:** the only port open to the network is 9002, and only while at least one app is paired. It
   requires a 43-character token, plus the source address by default (Q3). It has a reduced route set and
   redacted `/health`. 9001 stays on loopback. The rejected alternative was setting `WORKER_HOST=0.0.0.0` on the
   one listener: that exposes the Mac app's own token's port and every admin route to the LAN, and any token leak
   becomes total.
4. **Plain HTTP:** the paired token, the bundle and the audio cross the LAN unencrypted. That's the same accepted
   limit as the GPU-laptop path (50a/50g) and is stated in the agent's header. A LAN attacker who can intercept
   traffic could already swap `install.sh` itself, so the bundle hash only protects against a broken download.
   HTTPS through `app-tls` (`:8443`) covers both when the owner uses it.
5. **Token handling:** the issued token is passed to `paired_tokens.py` on stdin, never in argv. The existing
   `curl -H` exposure to `ps` stays as documented. The token is never logged, and nothing on the Mac stores it in
   clear.
6. **Bundle extraction:** the bundle goes into its own new temp dir and is checked for path traversal. Scripts run
   by absolute path, and Python runs with `-I`.

## 5. Changes per file

| File | Change |
|------|--------|
| `worker/agent/install.sh` | `mac_kind()` + arm64-Python check, Python ≥ 3.10; `find_native_worker()`; wider `detect_repo()`; Mac mode picker (pair / checkout-stopped / bundle); per-OS `DEFAULT_PORT` (Mac 9002 = LAN port); `pair_mac()`, `install_bundle_mac()`, `write_launchd_plist()`; `scan_addresses()` uses `route -n get`; Mac wording in wait/test/final messages and `resume_token` (from the tokens-file label instead of `worker/cuda/.env`); a safe Mac `--uninstall` (entry removal; bundle removal only with the marker); remove the old `ensure_mac_env`/`start_mac` (B4, B5). New hooks: `AGENT_SYSCTL_ARM64`, `AGENT_CPU_BRAND`, `AGENT_LSOF`, `AGENT_PS`, `AGENT_LAUNCHCTL`, `AGENT_HOME_LAUNCHAGENTS`, `AGENT_WORKER_PORT`. Header comment: replace the "macOS on the CPU" limit. |
| `worker/paired_tokens.py` (new) | Stdlib-only load/save/add/revoke/list/verify for `paired-apps.json`; CLI; atomic 0600 writes; `PAIRED_TOKENS_VERSION`. |
| `worker/worker.py` | Load `paired_tokens.py` by path; `PAIRED_TOKENS_VERSION` marker; `Handler._auth()` by `server.scope`; LAN listener lifecycle in the idle loop (open/close on file change); `allow_from`; paired-scope route table (403 for `/config`, `/text/context`, `/shutdown`); redacted `/health` in paired scope; startup log line for paired apps (ids only). Docstring: endpoints + the second listener. |
| `worker/run-worker.sh` (new) | `cd` to the bundle root, `set -a; . ./.env`, `exec sh worker/supervisor.sh <env>/bin/python worker/worker.py`. |
| `worker/setup.sh` | No logic change expected. Confirm `ENV_FILE`/`WORKER_ENV_DIR` overrides cover the bundle layout; maybe a `--quiet` for agent output. |
| `app/Dockerfile` | `COPY` the bundle files into `/app/agent/bundle/…` (the list in §3.5). |
| `app/src/whisper_app/config.py` | `worker_agent_bundle`. |
| `app/src/whisper_app/worker_setup.py` | `GET /api/worker/bundle.tar.gz` (token-gated, in-memory deterministic tar, `X-Bundle-Sha256`, `no-store`); `_default_name("mac")` stays "Mac worker"; machine `gpu` shown as given. |
| `app/src/whisper_app/auth.py` | Exempt `GET /api/worker/bundle.tar.gz` (exact path), as with `install.sh`. |
| `docker-compose.yml` (dev bind mount, if `worker/agent` is mounted for dev) | Mount the bundle sources the same way. To be checked by backend-dev. |
| `Makefile` | `worker-paired`, `worker-unpair ID=` (thin wrappers around `paired_tokens.py`); `agent-test` unchanged. |
| `worker/test_agent_install.sh` | New Mac cases (§6). |
| `worker/test_paired_tokens.py` (new), `worker/test_worker.py` | Worker unit tests (§6). |
| `app/tests/test_worker_setup.py` | Bundle endpoint tests. |
| `docs/API-CONTRACT.md` | Worker: the second listener, paired scope, 403 code; app: the bundle endpoint. |
| `README.md`, `docs/HANDOFF.md`, `docs/whisper-asr-before-after.md` | One feature line each, and the tracker row for #50. |
| `web/src/components/WorkerSetup.tsx` l.518 (+ the remote Mac card copy) | **Later, separate, with design review:** the Apple Silicon wording, and "pairs with this Mac's existing worker" in the Mac target's facts. |

## 6. Test plan

**Agent (`make agent-test`: Docker, `whisper-asr-linux-test`, `--network none`), new cases in
`worker/test_agent_install.sh`.** Stubs on `PATH` for `curl`, `lsof`, `ps`, `sysctl`, `launchctl`, `plutil`,
`ipconfig`, `route`, `python3`, `tar`, `socketfilterfw`. `HOME` is a scratch dir.
1. `AGENT_UNAME_S=Darwin AGENT_UNAME_M=arm64` → the output says "GPU (Apple Silicon, MLX)" and **not** "1x realtime".
2. `AGENT_UNAME_M=x86_64 AGENT_SYSCTL_ARM64=1` (Rosetta) → treated as Apple Silicon.
3. `AGENT_UNAME_M=x86_64 AGENT_SYSCTL_ARM64=0` → Intel: the Q1 outcome (one sentence, `failed` reported).
4. Python 3.9 → refused with "3.10"; an x86_64 Python on arm64 → refused with "arm64".
5. **Pair mode:** the curl stub answers `127.0.0.1:9001/health` with 401 and the worker's exact body; `lsof`/`ps`
   give a cwd under `$T/repo` holding a `worker.py` with the marker → `paired_tokens.py add` is called with the
   token on **stdin** (the recorder shows it isn't in argv). **No** `launchctl`, **no** `setup.sh`, **no**
   `nohup`/`kill`. The repo `.env` is byte-identical before and after. Nothing listens on or probes `:9000`.
   Advertise `http://192.168.1.60:9002`. All phases are in order.
6. Pair mode with an old worker (no marker) → one "update it" sentence, nothing written.
7. 9001 answers 401 with a different body → "port 9001 is used by something else", nothing written.
8. Re-run from the same app → the entry is replaced, not duplicated (the stub tokens file has 1 entry).
9. **Bundle mode:** nothing on 9001 → the bundle is fetched with `X-Worker-Token` and extracted under
   `$HOME/.whisper-asr`; a member with `../` → refused; `setup.sh setup` only with `--allow-packages` (without
   it, the commands are printed); the plist is written with **no token in it**; `launchctl bootstrap` is called;
   `.env` is 0600 with a local token ≠ the issued token.
10. `detect_repo` finds the checkout from the helper plist (`plutil` stub) while run from `$HOME`.
11. `--uninstall` on a Mac with a running own worker and a pid file → **no kill**, only its entry is removed;
    bundle uninstall → `bootout` + files removed only when `.agent-installed` exists.
12. `scan_addresses` picks the `route -n get` interface over en0.
13. All the existing Linux cases stay green (52 + 4 QA checks).

**Worker (`worker/test_worker.py` style, stdlib `unittest`, mlx faked as today):**
- `test_paired_tokens.py`: add/list/revoke, hash-only storage, 0600 mode, atomic write, stdin-only token, the
  same label replaces its entry, a corrupt file reads as "no paired apps" plus a log line (never a crash).
- Listener tests (in-process servers on ephemeral ports): the primary token works on the primary listener and gets
  **401 on LAN**; a paired token works on LAN and gets **401 on primary**; a revoked token gets 401 within one
  reload tick; `allow_from` mismatch → 401; in paired scope `/config`, `/text/context`, `/shutdown` → 403
  `not_for_paired_app`, and `/health` has no `models_root`/`model_path`; the LAN listener closes when the last app
  is revoked; with no tokens file, behaviour is identical to today (regression).
- These run in Docker like the other worker suites. If that isn't possible for one test, run it natively with
  `~/whisper-env` only (the documented exception).

**App (`app/tests/test_worker_setup.py`, in Docker):** the bundle endpoint needs a live setup token (401 without,
401 for a wrong one, counted by the rate limiter); the tar is deterministic (same bytes twice); `X-Bundle-Sha256`
matches; the expected member list is there with no extra files; 503 when the folder is missing; the auth exemption
covers only GET on that exact path. Plus an image check: `docker run whisper-asr-app ls /app/agent/bundle/worker`.

**QA on this Mac (qa-engineer, no laptop needed):** with a throwaway worker on a **different** loopback and LAN
port pair (for example `WORKER_PORT=9101`, `lan.port=9102`, separate `WORKER_DATA_DIR`), so the live worker on
9001 is never touched, run the agent's pair mode against a throwaway app container. Confirm the live worker's pid,
its `.env` checksum and `make status` don't change. Then transcribe one real recording from `~/Downloads`
through 9102.

## 7. LAPTOP step: the real re-test (LAPTOP REQUIRED)

After deploy on both machines (the laptop app rebuilt with the new `install.sh` and bundle; this Mac's worker
restarted once with the new `worker.py` via `make worker-stop worker-start`):
1. On the laptop console: System → Workers → Set up a worker → **Mac** → copy the command.
2. On this Mac, from **`~`** (not the repo): paste the command. Expect: "runs on this Mac's GPU (Apple Silicon,
   MLX)", "Found this Mac's worker (checkout: …)", "Paired: http://192.168.1.60:9002". A macOS "allow incoming
   connections" prompt may appear: click Allow.
3. On the laptop, the wizard reaches Ready and the row "Mac worker" is online. Transcribe one short and one long
   real recording on it.
4. On this Mac, check: the Mac's own app is still online (`make status`), its `.env` `WORKER_TOKEN` is unchanged
   (compare a checksum taken before), nothing listens on a new port other than 9002
   (`lsof -nP -iTCP -sTCP:LISTEN | grep -E '900[0-2]'`), and a local job still runs.
5. Revoke: `make worker-unpair ID=…`. Within 5 s, the laptop's row goes offline (401) and 9002 closes.
6. Optional, on a second Mac with no checkout: the bundle mode end to end, then reboot it and confirm the launchd
   agent brings the worker back.

## 8. Task breakdown

| # | Task | Owner |
|---|------|-------|
| T1 | `worker/paired_tokens.py` + `worker/test_paired_tokens.py` | backend-dev |
| T2 | `worker.py`: scope-aware `_auth`, LAN listener lifecycle, `allow_from`, paired route table, redacted health, marker; worker tests | backend-dev |
| T3 | `install.sh` §3.1 (arch / Python ≥ 3.10 / arm64 Python, Mac `DEFAULT_PORT`) + B9 wording; tests 1–4 | backend-dev |
| T4 | `install.sh` §3.3/§3.6 detection + pair mode (§3.4) + safe Mac uninstall; tests 5–8, 10–12 | backend-dev |
| T5 | `worker/run-worker.sh`, the bundle copy in `app/Dockerfile`, `config.py`, `GET /api/worker/bundle.tar.gz`, `auth.py` exemption; app tests | backend-dev |
| T6 | `install.sh` bundle mode (§3.5): fetch, extract, `setup.sh`, launchd; test 9 | backend-dev |
| T7 | Makefile `worker-paired` / `worker-unpair`; API-CONTRACT, README, HANDOFF, tracker | backend-dev (docs: architect checks) |
| T8 | Independent QA: all suites in Docker; the Mac throwaway-port pairing run (§6) with a real recording; verify the live worker is untouched | qa-engineer |
| T9 | Console: how a paired Mac worker's refused `/config` (idle timers) shows (a clear "set on that Mac" instead of `502 worker_refused`). Design first. | ui-ux-designer → frontend-dev |
| T10 | Diff review (security focus: listeners, scope, token never in argv/logs, uninstall safety) | code-reviewer |
| T11 | Deploy (`make redeploy-app`, `make verify-live`), restart this Mac's worker once, LAPTOP re-test §7 | main session + owner (LAPTOP) |
| T12 | `WorkerSetup.tsx` Apple Silicon wording (B11) + the Mac target's "pairs with the existing worker" fact: design-review CURRENT vs NEW, then build | ui-ux-designer → frontend-dev → qa-engineer |

Order: T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T10 → T11. T9 and T12 run alongside, after the owner approves the
designs. T3 alone already fixes the wrong message and is small enough to ship first.

## 9. Risks and trade-offs

- **Running the worker restarts the owner's worker once** (to load the new `worker.py`). After that, pairing and
  revoking never restart it. Rejected: the agent restarts the worker itself, because it would interrupt the Mac
  app's job.
- **Two apps share one GPU:** remote jobs wait on the Mac's `busy` lock and the other way round. A long remote job
  delays local dictation. No priority scheme in v1 (Q6).
- **`allow_from` and DHCP:** if the laptop's address changes, the pairing returns 401 until the owner re-pairs. The
  fix is safe but manual (Q3).
- **macOS firewall prompt** for Python on the first LAN listen. On a headless or remote session, nobody clicks it
  and the app's check fails with the "unreachable" sentence. That is documented, not automated.
- **Identifying the existing worker by its 401 body** depends on `worker.py`'s exact text. A test pins that
  sentence on both sides.
- **The bundle duplicates files into the app image.** They are copied by the Dockerfile from the same sources, so
  they can't drift within one build. A remote Mac only updates when the command is run again (BUNDLE_VERSION).
- **Intel Macs** (Q1): no MLX means no native worker there. Rejected: a CPU fallback (faster-whisper on CPU) is a
  new engine, which is out of scope.
- **Rejected:** `WORKER_HOST=0.0.0.0` on the one listener (see §4.3); a reverse proxy in the app container (the
  app on the Mac might be down while the worker should serve); putting the issued token in `.env` as a list
  `WORKER_TOKENS=` (needs a restart for every change, and it sits next to the owner's token in one file); SSH.

## 10. Owner questions (with recommendations)

1. **Intel Macs (x86_64):** MLX doesn't run there at all, so "CPU, 1× realtime" would still be untrue. *Recommend:*
   stop with "Intel Macs can't run the MLX worker — use an Apple Silicon Mac or a PC with an NVIDIA GPU" and
   report `failed`.
2. **What a paired app may do:** *recommend* transcribe/detect/download/unload/text-generate only. Refuse
   `/config` (your idle timers), `/text/context` and `/shutdown` with 403, so the laptop can never change this
   Mac's settings or restart its worker.
3. **Source lock:** accept a paired token only from the address of the app that paired it? *Recommend yes.* It
   costs a re-pair if the laptop's IP changes; a fixed DHCP lease avoids that.
4. **A Mac with this app's checkout but its worker stopped:** *recommend* the agent stops and says "start it with
   make worker-start", rather than starting your own worker for you.
5. **An old worker that can't pair yet:** *recommend* the agent says "update and restart it" instead of
   restarting it itself.
6. **Shared GPU:** OK for remote jobs to queue behind this Mac's own work with no priority in v1? *Recommend yes;*
   revisit if dictation feels slow while the laptop sends jobs.
7. **LAN port 9002:** OK as the default? It's free in this repo (not 9000/9001/10400/Wyoming). *Recommend yes,*
   changeable with `--port`.
8. **Ship order:** *recommend* shipping T3 (the right message + Python 3.10 + the port fix) first as a small stage,
   then pairing (T1, T2, T4), then the bundle (T5, T6).
