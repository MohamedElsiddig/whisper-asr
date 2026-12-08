# Whisper ASR. Host stays clean: only docker + the existing ~/whisper-env are used.
SHELL := /bin/bash
# the worker's Python: .worker-env/ (made by make setup-worker or the app) if present, else ~/whisper-env
PY    := $(shell sh worker/setup.sh python)
PID   := run/worker.pid
LOG   := run/worker.log
# Host port for the app. The CUDA worker keeps 9000, so the laptop sets APP_HOST_PORT=8010 in .env.
APP_HOST_PORT := $(shell sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null)
ifeq ($(APP_HOST_PORT),)
APP_HOST_PORT := 9000
endif
URL   := http://127.0.0.1:$(APP_HOST_PORT)
MODE  ?=
UP_APP ?= docker compose up -d --build app
# Stage MT: the Paradee companion (profile `tts`, optional). Started after the app and never fatal: without it the
# app runs and English speech says `offline`.
UP_TTS ?= docker compose --profile tts up -d --build tts-paradee
TRIES ?= 1 2 3 4 5 6 7 8 9 10
# HTTPS proxy port (docker-compose.yml: app-tls, profile `tls`). `make tls` reads the same .env.
APP_TLS_PORT := $(shell sed -n 's/^APP_TLS_PORT=//p' .env 2>/dev/null)
ifeq ($(APP_TLS_PORT),)
APP_TLS_PORT := 8443
endif

.NOTPARALLEL:
.DEFAULT_GOAL := help
.PHONY: help fix-output-owner helper-start helper-stop init up up-tls tts-up down restart worker worker-start worker-stop dev logs status test clean setup-worker uninstall-worker setup-parakeet uninstall-parakeet reset-password tls dictate-test dictate dictate-install dictate-zip web-test helper-test agent-test test-all gpu-start dictate-linux-test dictate-linux-gtk4-test verify-live redeploy-app ha-test

help:  ## this list (also: plain `make`)
	@awk 'BEGIN { FS = ":.*## " ; \
	  g["up"]="Run"; g["down"]="Run"; g["restart"]="Run"; g["status"]="Run"; g["logs"]="Run"; g["dev"]="Run"; g["tts-up"]="Run"; g["up-tls"]="Run"; g["tls"]="Run"; \
	  g["redeploy-app"]="Deploy & check"; g["verify-live"]="Deploy & check"; g["ha-test"]="Deploy & check"; \
	  g["worker-start"]="Worker"; g["worker-stop"]="Worker"; g["worker"]="Worker"; g["gpu-start"]="Worker"; g["setup-worker"]="Worker"; g["uninstall-worker"]="Worker"; g["setup-parakeet"]="Worker"; g["uninstall-parakeet"]="Worker"; \
	  g["helper-start"]="Host helper"; g["helper-stop"]="Host helper"; \
	  g["dictate"]="Dictation app (Mac)"; g["dictate-install"]="Dictation app (Mac)"; g["dictate-zip"]="Dictation app (Mac)"; \
	  g["test"]="Tests (all in Docker, except the Swift ones)"; g["web-test"]=g["test"]; g["helper-test"]=g["test"]; g["agent-test"]=g["test"]; g["dictate-linux-test"]=g["test"]; g["dictate-linux-gtk4-test"]=g["test"]; g["dictate-test"]=g["test"]; g["test-all"]=g["test"]; \
	  g["init"]="Setup & recovery"; g["fix-output-owner"]="Setup & recovery"; g["reset-password"]="Setup & recovery"; g["help"]="Setup & recovery"; \
	  g["clean"]="Danger"; \
	  n=split("Run|Deploy & check|Worker|Host helper|Dictation app (Mac)|Tests (all in Docker, except the Swift ones)|Setup & recovery|Danger|Other", order, "|") } \
	/^[a-zA-Z0-9_.-]+:.*## / { t=$$1; sub(/:.*/, "", t); grp = (t in g) ? g[t] : "Other"; line[grp] = line[grp] sprintf("  \033[36m%-20s\033[0m %s\n", t, $$2) } \
	END { printf "Whisper ASR — make targets (usage: make <target> [VAR=value])\n"; \
	  for (i = 1; i <= n; i++) if (order[i] in line) printf "\n\033[1m%s\033[0m\n%s", order[i], line[order[i]]; \
	  printf "\nExamples:\n  make status                 is everything up?\n  make redeploy-app           deploy the committed code (then it runs verify-live)\n  make up MODE=app-only       app without the local worker\n  make test                   app tests in Docker\n  make dictate-install        rebuild + install the Mac dictation app\n  make clean                  DANGER: deletes all jobs, transcripts, audio and provider keys\n" }' $(MAKEFILE_LIST)
	@printf '\n\033[1mAfter a restart / shutdown (already installed)\033[0m\n'
	@printf '  Mac:    open Docker Desktop, then  make up   (app + worker + helper)    -> http://localhost:9000\n'
	@printf '  Linux:  sudo systemctl start docker   (once: sudo systemctl enable docker, so it starts at boot)\n'
	@printf '          make up   then   make gpu-start   (the CUDA worker)              -> http://localhost:8010\n'
	@printf '  Then:   make status   - only the worker down? make worker-start (Mac) / make gpu-start (Linux)\n'
	@printf '\n\033[1mFrom scratch (new machine)\033[0m\n'
	@printf '  git clone git@github.com:MohamedElsiddig/whisper-asr.git && cd whisper-asr\n'
	@printf '  Mac (Apple Silicon, Docker Desktop, Python 3.10+):  make init && make up\n'
	@printf '        then download Turbo in System > Machines & models; optional: make setup-parakeet, make dictate-install\n'
	@printf '  Linux (Docker + compose, NVIDIA driver, NVIDIA container toolkit):\n'
	@printf '        make init && echo APP_HOST_PORT=8010 >> .env && make up && make gpu-start\n'
	@printf '        a brand-new box with no worker image: use the published image (remote worker setup --image)\n'
	@printf '        ~/Downloads/whisper-asr owned by root?  make fix-output-owner\n'

init:  ## create .env (with a random WORKER_TOKEN), run/ and ~/Downloads/whisper-asr
	@mkdir -p run/helper/requests run/tls/public
	@[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "created .env"; }
	@sh scripts/output-owner.sh init
	@if ! grep -qE '^WORKER_TOKEN=.{16,}' .env; then \
	  tok=$$(openssl rand -hex 24); \
	  if grep -q '^WORKER_TOKEN=' .env; then \
	    sed -i.bak "s/^WORKER_TOKEN=.*/WORKER_TOKEN=$$tok/" .env && rm -f .env.bak; \
	  else echo "WORKER_TOKEN=$$tok" >> .env; fi; \
	  grep -qE "^WORKER_TOKEN=$$tok$$" .env || { echo "ERROR could not write WORKER_TOKEN to .env (is sed GNU/BSD compatible?)" >&2; exit 1; }; \
	  echo "generated WORKER_TOKEN"; fi
	@tz=$$(readlink /etc/localtime 2>/dev/null | sed 's#.*/zoneinfo/##'); \
	  if [ -n "$$tz" ] && grep -q '^TZ=UTC$$' .env; then \
	    sed -i.bak "s#^TZ=UTC#TZ=$$tz#" .env && rm -f .env.bak; \
	    grep -qx "TZ=$$tz" .env || { echo "ERROR could not set TZ in .env" >&2; exit 1; }; \
	    echo "TZ=$$tz"; fi

up: init  ## build + start the app and the native worker; MODE=app-only = no local worker (decision 27)
	@d=$$(MODE="$(MODE)" sh worker/setup.sh up) || exit $$?; \
	  sh scripts/install-helper-service.sh || exit $$?; \
	  $(UP_APP) || exit $$?; \
	  case "$$d" in \
	    start) $(MAKE) --no-print-directory worker-start ;; \
	    app-only) if [ -f $(PID) ] && kill -0 $$(cat $(PID)) 2>/dev/null; then \
	        echo "note: a local worker is still running (make worker-stop stops it)"; fi ;; \
	    *) echo "(the app is up and shows \"Worker not set up\" until then)" ;; \
	  esac
	@$(UP_TTS) || \
	  echo "note: the text-to-speech companion (tts-paradee) did not start; the app runs without it (English speech is offline). Retry: make tts-up" >&2
	@# macOS: open the installed Whisper Dictate menu-bar app too (single instance: a running one is left alone).
	@if [ "$$(uname -s)" = Darwin ] && [ -d "$(HOME)/Applications/Whisper Dictate.app" ]; then \
	  if pgrep -f "/Whisper Dictate.app/Contents/MacOS/WhisperDictate" >/dev/null; then echo "dictation: Whisper Dictate already running"; \
	  elif open "$(HOME)/Applications/Whisper Dictate.app"; then echo "dictation: Whisper Dictate opened"; \
	  else echo "dictation: could not open Whisper Dictate (ignored)" >&2; fi; fi
	@$(MAKE) --no-print-directory status

fix-output-owner:  ## Linux, one time: chown ~/Downloads/whisper-asr (or DIR=... [YES=1]) to you, in Docker; BUG-13
	@sh scripts/output-owner.sh fix $(if $(YES),--yes) "$(DIR)"

# HTTPS is optional and does not touch the HTTP service: same app container, one nginx in front.
# Needed for the microphone from a phone or another machine (getUserMedia needs a secure context).
tls: init  ## self-signed HTTPS cert (run/tls/) + the HTTPS proxy; FORCE=1 re-issues it (same key), ROTATE_KEY=1 = a new key
	@sh scripts/tls.sh
	# --force-recreate: nginx reads the certificate at startup, so a regenerated one only takes
	# effect in a new container (a plain `up -d` would leave the running one on the old cert).
	@docker compose --profile tls up -d --no-deps --force-recreate app-tls
	@docker compose ps --status running --services | grep -qx app || \
	  echo "https: note: the app container is not running — use \`make up-tls\` (or \`make up\`)"
	@echo "https: proxy up on port $(APP_TLS_PORT) (plain HTTP on $(APP_HOST_PORT) is unchanged)"

ha-test:  ## Home Assistant voice test (Wyoming end to end), throwaway app in Docker; ARGS="--live" = read-only on the real ports
	@bash scripts/ha_e2e.sh $(ARGS)

verify-live:  ## read-only: the running app matches the active compose config (ports, image, user, Wyoming, proxy)
	@sh scripts/verify-live.sh

redeploy-app:  ## the only supported app redeploy: build HEAD in a clean worktree, plain `up`, then verify-live
	@sh scripts/redeploy-app.sh

# Stage MT: build + (re)start only the Paradee companion. Never touches the app container.
tts-up:  ## build + start the text-to-speech companion (tts-paradee); make up runs it too, non-fatal
	$(UP_TTS)

up-tls: init  ## make up, then the HTTPS proxy on APP_TLS_PORT (phone/another machine: microphone)
	@$(MAKE) --no-print-directory up
	@$(MAKE) --no-print-directory tls

setup-worker:  ## fresh Mac: venv + mlx-whisper in .worker-env/ (or reuse ~/whisper-env); DRY_RUN=1 to preview
	@sh worker/setup.sh setup

uninstall-worker:  ## remove .worker-env/ (never ~/whisper-env)
	@$(MAKE) --no-print-directory worker-stop
	@sh worker/setup.sh uninstall

setup-parakeet:  ## Mac: the Parakeet (English) add-on, pinned, into .worker-env/parakeet only; DRY_RUN=1 to preview
	@sh worker/setup.sh setup-parakeet

uninstall-parakeet:  ## remove .worker-env/parakeet
	@sh worker/setup.sh uninstall-parakeet

worker-start:  ## start the worker under worker/supervisor.sh (restarts it when it exits; pid = supervisor)
	@sh worker/setup.sh worker-start

worker-stop:  ## stop the native worker (and its supervisor)
	@sh worker/setup.sh worker-stop

# Linux only: build what is missing and start the CUDA worker (worker/cuda) with the repo .env's token and bind.
# Never on the Mac (its fixed ports collide with the Mac's own app/worker).
gpu-start:  ## Linux: start the CUDA worker (builds the images on first run)
	@[ "$$(uname -s)" = Linux ] || { echo "gpu-start: Linux only (on the Mac the worker is the native MLX one: make up)" >&2; exit 1; }
	@sh worker/setup.sh gpu-start

helper-start:  ## the host helper (decision 29): enabled as a user service so it survives a reboot
	@sh scripts/install-helper-service.sh

helper-stop:  ## stop the host helper (stays enabled for next login)
	@sh scripts/install-helper-service.sh --stop

down:  ## stop the host helper, the app container and the worker (the helper stays enabled for next login)
	@sh scripts/install-helper-service.sh --stop
	-docker compose --profile dev --profile tls --profile tts down
	@$(MAKE) --no-print-directory worker-stop

restart: down up  ## make down, then make up

worker: init worker-stop  ## run the worker in the foreground
	set -a; . ./.env; set +a; exec $(PY) worker/worker.py

dev: init  ## uvicorn --reload + Vite (http://localhost:5173), worker in background
	-docker compose stop app
	@sh worker/host-helper.sh start
	@$(MAKE) --no-print-directory worker-start
	docker compose --profile dev up --build app-dev web-dev

logs:  ## follow the app container log and the worker log (Ctrl-C to stop)
	docker compose logs -f --tail=100 app & tail -n 50 -f $(LOG); kill %1 2>/dev/null || true

status:  ## one-screen status: host helper, worker, containers, app reachable
	@sh worker/host-helper.sh status
	@if [ -f $(PID) ] && kill -0 $$(cat $(PID)) 2>/dev/null; then echo "worker: running (pid $$(cat $(PID)))"; else echo "worker: stopped"; fi
	@docker compose --profile tls --profile tts ps --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'
	@code=; for i in $(TRIES); do \
	  code=$$(curl -s -o /dev/null -w '%{http_code}' $(URL)/v1/models); \
	  [ "$$code" = 200 ] && break; [ "$$code" = 401 ] && break; sleep 1; \
	done; \
	case "$$code" in \
	  200) echo "app: up" ;; \
	  401) echo "app: up (password required)" ;; \
	  *) echo "app: not responding (HTTP $$code)" ;; \
	esac

reset-password:  ## clear the app-wide access password (recovery: forgotten password or lockout)
	docker compose exec -T app python -m whisper_app.reset_password

test: init  ## pytest inside the app image (no live paid API calls) + the Paradee companion's tests (stage MT)
	docker compose build app
	docker compose run --rm --no-deps -T app pytest
	@# stage MT: the tts-paradee companion (its `test` target = runtime + pytest; fake Paradee, no network)
	docker build -q --target test -t whisper-asr-tts-paradee-test tts/paradee >/dev/null
	docker run --rm --network none whisper-asr-tts-paradee-test

# The web UI: vitest + the TypeScript check in the pinned Node image (node:22.23.4; never host Node).
# `npm run lint` = `tsc -b --force --noEmit`: a warm incremental cache (node_modules/.tmp) must not hide errors.
web-test:  ## web UI tests (vitest) + tsc, in Docker
	docker run --rm --user "$$(id -u):$$(id -g)" -e HOME=/tmp -v "$(CURDIR)/web":/w -w /w node:22.23.4 sh -c \
	  "{ [ -d node_modules/.bin ] || npm ci; } && npx --no vitest run && npm run lint"

# The host helper and its installers (shell, everything scratch + stubbed: no real launchd, ~/Applications or worker).
# Linux: natively (test_host_helper.sh also runs worker/test_dictate_install.sh and scripts/test_install_helper_service.sh).
# macOS: the helper in the Linux test container (its Linux branch; the Linux-only dictation installer is skipped and
# said so), then the macOS dictation installer (G2-S1: real plutil/osascript, everything else stubbed), the macOS
# LaunchAgent installer, the end-to-end with fake launchd and the signed launcher on the host.
helper-test:  ## host helper + installers (+ the macOS helper launcher) tests
	@if [ "$$(uname -s)" = Darwin ]; then \
	  docker build -q -t whisper-asr-linux-test -f dictate/linux/Dockerfile.test dictate/linux >/dev/null && \
	  docker run --rm --init --network none -e HELPER_TEST_SKIP_DICTATE=1 -v "$(CURDIR):/r:ro" -w /r whisper-asr-linux-test \
	    sh worker/test_host_helper.sh && \
	  sh worker/test_dictate_install_mac.sh && sh worker/test_dictate_install_mac_qa.sh && \
	  sh scripts/test_install_helper_service.sh && sh scripts/test_helper_launchagent_e2e.sh && \
	  bash dictate/mac/helper-launcher/test_launcher.sh && bash dictate/mac/helper-launcher/test_launcher_rehearsal.sh; \
	else sh worker/test_host_helper.sh && sh scripts/test_helper_launchagent_e2e.sh; fi
	@sh scripts/test_verify_live.sh   # make verify-live / redeploy-app guards, stubbed docker + curl
	@sh scripts/test_output_owner.sh   # BUG-13: output folder ownership (init + repair), scratch folders only

# Remote worker agent script (Linux shell): in the Linux test container on the Mac (BSD tools differ), natively on Linux.
agent-test:  ## remote worker agent script tests (#50, stubbed docker/curl/nvidia-smi)
	@if [ "$$(uname -s)" = Darwin ]; then \
	  docker build -q -t whisper-asr-linux-test -f dictate/linux/Dockerfile.test dictate/linux >/dev/null && \
	  docker run --rm --init --network none -v "$(CURDIR):/r:ro" -w /r whisper-asr-linux-test \
	    sh -c "sh worker/test_agent_install.sh && sh worker/test_agent_install_qa.sh"; \
	else sh worker/test_agent_install.sh && sh worker/test_agent_install_qa.sh; fi

# Linux dictation (dictate/linux): the GTK app's logic, dictate.sh and the shared vectors, in a throwaway Debian
# container with PyGObject + GTK typelibs (dictate/linux/Dockerfile.test; nothing on the host, no network at run time).
dictate-linux-test:  ## Linux dictation tests (whisper-dictate, dictate.sh, shared vectors), in Docker
	docker build -q -t whisper-asr-linux-test -f dictate/linux/Dockerfile.test dictate/linux >/dev/null
	docker run --rm --init --network none -v "$(CURDIR)/dictate:/d:ro" whisper-asr-linux-test sh -c \
	  "python3 -I -B /d/linux/test_whisper_dictate.py && python3 -I -B /d/linux/test_calls_qa.py && sh /d/linux/test_dictate.sh && python3 -I -B /d/linux/test_shared_vectors.py"

# The GTK 4 + libadwaita app (P12, dictate/linux/gtk4): pure parts, the pin check on a real TLS socket, the tray and the
# keyring on a private D-Bus, the take controller with fakes, and a Broadway render of every window. Nothing on the host.
dictate-linux-gtk4-test:  ## Linux GTK 4 dictation app tests (P12), in Docker
	docker build -q -t whisper-asr-linux-gtk4-test -f dictate/linux/gtk4/Dockerfile.test dictate/linux/gtk4 >/dev/null
	docker run --rm --init --network none -v "$(CURDIR)/dictate:/d:ro" whisper-asr-linux-gtk4-test \
	  sh /d/linux/gtk4/tests/run.sh

# Everything before a commit: app pytest, web, shell suites and (macOS) the dictation app.
test-all: test web-test helper-test agent-test dictate-linux-test dictate-linux-gtk4-test  ## all suites (dictate-test too on macOS)
	@if [ "$$(uname -s)" = Darwin ]; then $(MAKE) --no-print-directory dictate-test; \
	else echo "test-all: not macOS — dictate-test (Swift) did not run"; fi

# The Mac dictation core + device layer (P8 G1-S1/S2): host swiftc from the Command Line Tools (nothing installed,
# no TCC prompt, no real hot key/mic/pasteboard,
# no live app), then the Linux half of the shared dictate.conf/shortcut vectors in a throwaway Python container
# (no network). Docker down is a failure — the two halves only prove parity together; SKIP_LINUX=1 skips it.
# test_tls.sh (P8.1 item 6): the real client against throwaway qa77b-* nginx/upstream containers (never the live app);
# Docker down is a failure too; SKIP_TLS_E2E=1 skips it.
dictate-test:  ## Swift DictateCore + DictateDevices + DictateUI tests, the --self-test, install/build script tests (CLT swiftc), the TLS end-to-end test (throwaway containers; SKIP_TLS_E2E=1 to skip) + the Linux shared-vector test in Docker (SKIP_LINUX=1 to skip)
	@bash dictate/mac/test.sh
	@bash dictate/mac/test_install.sh
	@bash dictate/mac/test_install_review.sh
	@bash dictate/mac/test_build.sh
	@bash dictate/mac/test_tls.sh
	@if [ "$(SKIP_LINUX)" = 1 ]; then echo "dictate-test: SKIP_LINUX=1 — the Linux shared-vector test did not run"; \
	elif ! docker info >/dev/null 2>&1; then \
	  echo "dictate-test: Docker is not running — start it, or SKIP_LINUX=1 to skip the Linux shared-vector test" >&2; exit 1; \
	else docker run --rm --network none -v "$(CURDIR)/dictate:/d:ro" python:3.12-slim python3 -I -B /d/linux/test_shared_vectors.py; fi

# The real Mac menu-bar app (P8 G1-S4): CLT swiftc only, signed with the local "Whisper Dictate Local" identity
# (else ad-hoc), into dictate/mac/build.noindex/app/ — never the spike's dictate/mac/build.noindex/Whisper Dictate.app. Skipped when
# the sources are unchanged. Neither target launches the app: open it with `open ~/Applications/"Whisper Dictate.app"` (or `make up`).
dictate:  ## build + sign "Whisper Dictate.app" (Mac menu-bar dictation) into dictate/mac/build.noindex/app/
	@bash dictate/mac/build.sh

dictate-zip:  ## signed zip of the Mac app for another Mac (dist/Whisper-Dictate-<version>-<build>.zip + .sha256); refuses an ad-hoc signature (DICTATE_ALLOW_ADHOC=1)
	@bash dictate/mac/zip.sh

dictate-install: dictate  ## copy it to ~/Applications atomically (verified before the swap; the old one kept until then)
	@bash dictate/mac/install.sh

clean:  ## down + delete the whisper-data volume (jobs, transcripts, audio, provider keys)
	@read -r -p "Delete all jobs, transcripts, audio and stored provider keys? [y/N] " a; [ "$$a" = y ] || { echo aborted; exit 1; }
	docker compose --profile dev down -v
	@$(MAKE) --no-print-directory worker-stop
