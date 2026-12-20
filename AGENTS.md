# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, OpenCode, etc.) asked to install, run or check this app. For an overview read [README.md](README.md); for contributor rules read [CLAUDE.md](CLAUDE.md).

## Rules

- **Docker only.** Build, run and test in Docker. Do not install packages, runtimes or Node/Python tools on the host. The only native process is the MLX worker on macOS, which `make` sets up in its own virtual environment.
- **Never print secrets.** Do not echo `.env`, `WORKER_TOKEN`, API keys, provider keys or `docker inspect`/`env` output of the containers.
- **Never commit** `.env`, real IP addresses, host names, home-folder paths, keys or recordings/transcripts.
- **Touch only this project's Docker objects.** Leave other containers, images and volumes alone.
- **Never run destructive commands** (`make clean`, `docker compose down -v`, history clear) without the user's explicit approval.
- Ask the user before anything that needs their password (`sudo`, `pkexec`) or a paid API.

## Install

Check first: `docker info` must succeed. On Linux, `nvidia-smi` must work and Docker must have the NVIDIA Container Toolkit (`docker run --rm --gpus all ubuntu nvidia-smi`). If a prerequisite is missing, stop and tell the user what to install; do not install it yourself.

### macOS (Apple Silicon)

```sh
make init               # creates .env with a random worker token
make up MODE=full       # app + native MLX worker; sets up the worker env on first run (~2 min)
```

Requires Python 3.10+ for the worker environment (macOS's own `python3` 3.9 is too old). If it is missing, ask the user to install it from python.org or Homebrew.

### Linux (NVIDIA GPU)

```sh
make init
make up MODE=app-only   # the app (no MLX worker on Linux)
make gpu-start          # builds and starts the CUDA worker; first build ~10 min
```

The CUDA worker registers itself in the app as "GPU worker (this machine)".

### App only (worker on another machine)

```sh
make init
make up MODE=app-only
```

Then add the remote worker in **System → Workers & models**.

## Verify

```sh
make status        # helper, worker, containers, app reachable
make verify-live   # running containers match the compose config
```

Open `http://localhost:9000` (or the `APP_HOST_PORT` set in `.env`). Then download a model (Turbo) in **System → Models** and transcribe a short clip. A quick API check:

```sh
curl -s http://localhost:9000/v1/models
```

## Update a running install

```sh
git pull
make redeploy-app   # rebuilds the app from a clean checkout of HEAD and verifies it
```

Do not use `docker compose -f …` for the app: it bypasses `.env`'s `COMPOSE_FILE` and drops ports. Recreate the CUDA worker only with `sh worker/setup.sh gpu-restart`.

## Test

```sh
make test       # backend
make web-test   # web console
make test-all   # everything
```

## Troubleshooting

| Symptom | Check |
|---|---|
| "Worker not set up" | macOS: `make setup-worker`. Linux: `make gpu-start`, then `docker logs whisper-asr-api` |
| App unreachable | `make status`, `docker compose logs --tail=100 app` |
| Port in use | Set `APP_HOST_PORT` in `.env`, then `make up` |
| Root-owned `~/Downloads/whisper-asr` (Linux) | `make fix-output-owner` |
| Locked out by the access password | `make reset-password` |

More detail: [docs/OPERATIONS.md](docs/OPERATIONS.md) and `make help`.
