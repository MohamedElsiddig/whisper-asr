#!/usr/bin/env python3
"""Reproduce BUG-8: LM Studio answers `Model is unloaded.` to a request that overlaps our unload.

Run it from a container on the host network (the app image has httpx):

    docker run --rm --network host -e LM_STUDIO_URL=http://<lm-studio-host>:1234 \
        -v "$PWD/qa/laptop:/q:ro" --entrypoint python3 whisper-asr-app:latest \
        /q/repro-lmstudio-unload-race.py

What it does, in one process (so the timing is real, not shell-startup):

1. ensures the chat model is loaded (a normal chat JIT-loads it),
2. starts `POST /api/v1/models/unload` in a thread — exactly what the console's proxy does after an answer,
3. sends `POST /v1/chat/completions` **while that unload is still in flight**,
4. prints the response. The failure is a **200 with a tiny SSE body**:

       event: error data: {"error":{"message":"Model is unloaded."},"message":"Model is unloaded."}

   Home Assistant shows it as
   `HomeAssistantError('Failed to communicate with the API! Model is unloaded.')`.

Measured 2026-10-30 on the owner's box: a stagger of 0 ms hit it on the first round; a request sent after
the unload had *returned* (≥1.85 s later) always reloaded and answered normally — so the race is the
overlap, not the unload itself. Nothing here is written to the console; the model is left as it was found.
"""
import os
import sys
import threading
import time

import httpx

BASE = os.environ.get("LM_STUDIO_URL", "").rstrip("/")
MODEL = os.environ.get("LM_STUDIO_MODEL", "qwen3.8-4b")
ROUNDS = int(os.environ.get("ROUNDS", "8"))

if not BASE:
    sys.exit("set LM_STUDIO_URL (e.g. http://lm-studio-host:1234) — never commit a real address")

c = httpx.Client(base_url=BASE, timeout=120)


def instances() -> list[str]:
    rows = c.get("/api/v1/models").json().get("models") or []
    return [i["id"] for m in rows if m.get("key") == MODEL for i in (m.get("loaded_instances") or [])]


def chat() -> tuple[int, bytes, float]:
    body = {"model": MODEL, "messages": [{"role": "user", "content": "say ok"}], "max_tokens": 8, "stream": True}
    t0 = time.time()
    with c.stream("POST", "/v1/chat/completions", json=body) as r:
        return r.status_code, b"".join(r.iter_raw()), time.time() - t0


def load() -> None:
    if not instances():
        chat()


def main() -> int:
    load()
    print(f"model {MODEL} loaded: {instances()}")
    for n in range(ROUNDS):
        ids = instances()
        if not ids:
            load()
            ids = instances()
        unload = threading.Thread(target=lambda: c.post("/api/v1/models/unload", json={"instance_id": ids[0]}))
        unload.start()
        status, data, took = chat()          # no sleep: the request lands while the unload is still running
        unload.join()
        body = data.decode("utf-8", "replace")
        broke = "unloaded" in body.lower() or len(data) < 300
        print(f"round {n}: {status} {took:.2f}s {len(data)}B {'<<< BUG-8 REPRODUCED' if broke else 'ok'}")
        if broke:
            print("  body:", body[:300].replace("\n", " "))
            return 0
    print("not reproduced this run — rerun (it is a race); a completed unload never shows it")
    return 1


if __name__ == "__main__":
    sys.exit(main())
