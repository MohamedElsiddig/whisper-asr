# Whisper ASR. Host stays clean: only docker + the existing ~/whisper-env are used.
SHELL := /bin/bash
PY    := $(HOME)/whisper-env/bin/python
PID   := run/worker.pid
LOG   := run/worker.log
URL   := http://127.0.0.1:9000

.PHONY: init up down restart worker worker-start worker-stop dev logs status test clean

init:  ## create .env (with a random WORKER_TOKEN), run/ and ~/Downloads/whisper-asr
	@mkdir -p run "$(HOME)/Downloads/whisper-asr"
	@[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "created .env"; }
	@if ! grep -qE '^WORKER_TOKEN=.{16,}' .env; then \
	  tok=$$(openssl rand -hex 24); \
	  if grep -q '^WORKER_TOKEN=' .env; then sed -i '' "s/^WORKER_TOKEN=.*/WORKER_TOKEN=$$tok/" .env; \
	  else echo "WORKER_TOKEN=$$tok" >> .env; fi; echo "generated WORKER_TOKEN"; fi
	@tz=$$(readlink /etc/localtime | sed 's#.*/zoneinfo/##'); \
	  if [ -n "$$tz" ] && grep -q '^TZ=UTC$$' .env; then sed -i '' "s#^TZ=UTC#TZ=$$tz#" .env; echo "TZ=$$tz"; fi

up: init  ## build + start the app container and the native worker
	docker compose up -d --build app
	@$(MAKE) --no-print-directory worker-start
	@$(MAKE) --no-print-directory status

worker-start:  ## start the worker under worker/supervisor.sh (restarts it when it exits; pid = supervisor)
	@if [ -f $(PID) ] && kill -0 $$(cat $(PID)) 2>/dev/null; then \
	  echo "worker already running (supervisor pid $$(cat $(PID)))"; \
	else \
	  set -a; . ./.env; set +a; \
	  SUPERVISOR_STOP=run/worker.stop nohup sh worker/supervisor.sh $(PY) worker/worker.py >> $(LOG) 2>&1 & echo $$! > $(PID); \
	  printf "starting worker (first start imports mlx, up to ~60 s)"; \
	  for i in $$(seq 1 90); do \
	    kill -0 $$(cat $(PID)) 2>/dev/null || { echo; echo "worker failed to start, see $(LOG)"; tail -5 $(LOG); exit 1; }; \
	    curl -fs -m 2 -H "X-Worker-Token: $$WORKER_TOKEN" http://127.0.0.1:9001/health >/dev/null && break; \
	    printf .; sleep 1; done; echo; echo "worker started (supervisor pid $$(cat $(PID)), log $(LOG))"; \
	fi

worker-stop:
	@touch run/worker.stop; \
	if [ -f $(PID) ] && kill -0 $$(cat $(PID)) 2>/dev/null; then \
	  pkill -TERM -P $$(cat $(PID)) 2>/dev/null; kill $$(cat $(PID)) 2>/dev/null; \
	  for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do kill -0 $$(cat $(PID)) 2>/dev/null || break; sleep 0.5; done; \
	  echo "worker stopped"; fi; rm -f $(PID)

down:  ## stop the app container and the worker
	-docker compose --profile dev down
	@$(MAKE) --no-print-directory worker-stop

restart: down up

worker: init worker-stop  ## run the worker in the foreground
	set -a; . ./.env; set +a; exec $(PY) worker/worker.py

dev: init  ## uvicorn --reload + Vite (http://localhost:5173), worker in background
	-docker compose stop app
	@$(MAKE) --no-print-directory worker-start
	docker compose --profile dev up --build app-dev web-dev

logs:
	docker compose logs -f --tail=100 app & tail -n 50 -f $(LOG); kill %1 2>/dev/null || true

status:
	@if [ -f $(PID) ] && kill -0 $$(cat $(PID)) 2>/dev/null; then echo "worker: running (pid $$(cat $(PID)))"; else echo "worker: stopped"; fi
	@docker compose ps --format 'table {{.Name}}\t{{.Status}}\t{{.Ports}}'
	@for i in 1 2 3 4 5 6 7 8 9 10; do curl -fs $(URL)/api/health >/dev/null && break; sleep 1; done; \
	  curl -s $(URL)/api/health | head -c 600; echo

test: init  ## pytest inside the app image (no live paid API calls)
	docker compose build app
	docker compose run --rm --no-deps -T app pytest

clean:  ## down + delete the whisper-data volume (jobs, transcripts, audio, provider keys)
	@read -r -p "Delete all jobs, transcripts, audio and stored provider keys? [y/N] " a; [ "$$a" = y ] || { echo aborted; exit 1; }
	docker compose --profile dev down -v
	@$(MAKE) --no-print-directory worker-stop
