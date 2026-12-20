#!/usr/bin/env python3
"""Pre-flight guard for the P10 S0b (L1b) LFM3-Audio spike: one JSON line, exit 0 or 4.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L1b. Run it **before every phase and between phases**, and let it
abort the run: this spike measures a shared box and a shared 8 GB card, so "someone else is on it"
must stop us before we load anything rather than in the middle of a number.

What it asserts (all five, in this order, cheap reads only):

1. **LM Studio is empty** — `GET /api/v1/models` reports `loaded_instances: []` for every model.
   A model we did not load is never unloaded; we just stop.
2. **The model under test exists** — the key from `--expect-model` (default `lfm3-audio-2b`).
3. **The worker is idle** — `GET {WORKER_STATS_URL}/api/stats` (`X-Worker-Token`): `active` is null
   and `queue` is zero. This is what keeps a Whisper transcription from starting under us. The
   worker reports `queue` as an **int count** (`worker/cuda/server.py`), not a list, so the count is
   normalised by `queued_count()` (which also accepts a list shape) — reading it as a list used to
   raise `TypeError` exactly when a job was queued.
4. **The app has nothing running** — `GET {APP_URL}/api/jobs?status=running|queued` both return
   no items.
5. **The card is free** — `nvidia-smi --query-gpu=memory.used` is at most `--max-mib` (400).

Configuration is environment only, and none of it is ever echoed: `LFM3_ROOT` (required; the
LM Studio origin without `/v1`, taken at run time from `GET /api/textmodel` → `.base_url`),
`WORKER_TOKEN` (required), `WORKER_STATS_URL` (default `http://127.0.0.1:9000`), `APP_URL`
(default `http://127.0.0.1:8010`). A missing variable is a violation, never a silent skip: an
unverifiable precondition is a failed precondition.

stdout is exactly one JSON object of booleans, counts, ids and enums. No base URL, no token, no
model file name, no transcript text. Progress goes to stderr.

Exit: **0** all five hold, **4** at least one does not (the JSON says which, and the caller must
stop), **64** usage/environment. `check()` is importable: `load_sweep.py` reuses it between loads.
`--self-check` exercises `queued_count()` on fake `/api/stats` payloads and touches nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

DEFAULT_APP = "http://127.0.0.1:8010"
DEFAULT_WORKER = "http://127.0.0.1:9000"
DEFAULT_MODEL = "lfm3-audio-2b"
DEFAULT_MAX_MIB = 400
TIMEOUT = 10.0


def _get_json(url: str, headers: dict[str, str] | None = None) -> tuple[int, object]:
    """GET and decode. Raises `OSError`/`ValueError` — the caller turns those into violations."""
    request = urllib.request.Request(url, headers=headers or {}, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            body = response.read()
            status = response.status
    except urllib.error.HTTPError as error:  # a 401/500 is a result, not a crash
        body = error.read()
        status = error.code
    try:
        return status, json.loads(body or b"null")
    except ValueError as error:
        raise ValueError(f"not_json:{status}") from error


def loaded_instances(models: object) -> list[dict[str, str]]:
    """Every model that currently has a loaded instance, as `{model, instance}` (both public ids)."""
    found: list[dict[str, str]] = []
    for model in (models or {}).get("models", []) if isinstance(models, dict) else []:
        key = str(model.get("key") or model.get("id") or "")
        for instance in model.get("loaded_instances") or []:
            found.append({"model": key, "instance": str(instance.get("id") or "")})
    return found


def gpu_used_mib() -> int | None:
    """Peak `memory.used` across GPUs in MiB, or `None` when nvidia-smi is unusable."""
    try:
        done = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    values = []
    for line in done.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            values.append(int(line))
    return max(values) if values else None


def queued_count(queue: object) -> int:
    """How many jobs the worker says are queued, from either `/api/stats` shape.

    The CUDA worker reports `queue` as an **int count**; an earlier shape was a list. Treating the
    int as a list raised `TypeError` precisely when a job was queued, i.e. the guard crashed instead
    of aborting with `worker_queue_not_empty`.
    """
    if isinstance(queue, int):
        return queue
    try:
        return len(queue or [])
    except TypeError:  # an unexpected scalar: "something is there" still means busy
        return 1 if queue else 0


def root() -> str:
    return os.environ.get("LFM3_ROOT", "").rstrip("/")


def models_url() -> str:
    return f"{root()}/api/v1/models"


def check(
    *,
    expect_model: str = DEFAULT_MODEL,
    max_mib: int = DEFAULT_MAX_MIB,
    require_empty_box: bool = True,
) -> dict:
    """Run the five checks and return the report dict (`ok` is the verdict)."""
    violations: list[str] = []
    report: dict = {
        "ok": False,
        "violations": violations,
        "box_loaded": None,
        "box_loaded_instances": None,
        "model_present": None,
        "worker_active": None,
        "worker_queue": None,
        "jobs_running": None,
        "jobs_queued": None,
        "gpu_mib": None,
        "max_mib": max_mib,
    }

    if not root():
        violations.append("missing_env:LFM3_ROOT")
    if not os.environ.get("WORKER_TOKEN"):
        violations.append("missing_env:WORKER_TOKEN")

    if root():
        try:
            status, models = _get_json(models_url())
            if status != 200:
                violations.append(f"models_http:{status}")
            else:
                keys = [str(m.get("key") or "") for m in models.get("models", [])]
                report["model_present"] = expect_model in keys
                loaded = loaded_instances(models)
                report["box_loaded"] = len(loaded)
                report["box_loaded_instances"] = [entry["model"] for entry in loaded]
                if require_empty_box and loaded:
                    violations.append("box_not_empty")
                if not report["model_present"]:
                    violations.append("model_missing")
        except (OSError, ValueError) as error:
            violations.append(f"models_unreachable:{type(error).__name__}")

    if os.environ.get("WORKER_TOKEN"):
        worker = os.environ.get("WORKER_STATS_URL", DEFAULT_WORKER).rstrip("/")
        try:
            status, stats = _get_json(
                f"{worker}/api/stats",
                {"X-Worker-Token": os.environ["WORKER_TOKEN"]},
            )
            if status != 200 or not isinstance(stats, dict):
                violations.append(f"worker_http:{status}")
            else:
                active = stats.get("active")
                report["worker_active"] = bool(active)
                queued = queued_count(stats.get("queue"))
                report["worker_queue"] = queued
                if active:
                    violations.append("worker_busy")
                if queued:
                    violations.append("worker_queue_not_empty")
        except (OSError, ValueError) as error:
            violations.append(f"worker_unreachable:{type(error).__name__}")

    app = os.environ.get("APP_URL", DEFAULT_APP).rstrip("/")
    for status_name, field in (("running", "jobs_running"), ("queued", "jobs_queued")):
        try:
            code, payload = _get_json(f"{app}/api/jobs?status={status_name}&limit=5")
            items = (payload or {}).get("items", []) if isinstance(payload, dict) else []
            report[field] = len(items)
            if code != 200:
                violations.append(f"app_http:{code}")
            elif items:
                violations.append(f"app_jobs_{status_name}")
        except (OSError, ValueError) as error:
            violations.append(f"app_unreachable:{type(error).__name__}")

    mib = gpu_used_mib()
    report["gpu_mib"] = mib
    if mib is None:
        violations.append("gpu_unreadable")
    elif mib > max_mib:
        violations.append("gpu_busy")

    report["ok"] = not violations
    return report


# Fake `/api/stats` payloads -> expected queued count. No network, no box, no env.
SELF_CHECK_QUEUES: tuple[tuple[str, object, int], ...] = (
    ("int_zero", 0, 0),
    ("int_queued", 2, 2),
    ("list_empty", [], 0),
    ("list_queued", [{"id": "a"}, {"id": "b"}], 2),
    ("null", None, 0),
    ("absent", Ellipsis, 0),
)


def self_check() -> int:
    """Exercise `queued_count()` on the shapes `/api/stats` has used. Prints one JSON line."""
    cases = []
    failed = []
    for name, queue, expected in SELF_CHECK_QUEUES:
        stats = {} if queue is Ellipsis else {"queue": queue}
        got = queued_count(stats.get("queue"))
        ok = got == expected
        cases.append({"case": name, "expected": expected, "got": got, "ok": ok})
        if not ok:
            failed.append(name)
    print(json.dumps({"self_check": not failed, "cases": cases, "failed": failed}, sort_keys=True))
    return 0 if not failed else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--expect-model", default=DEFAULT_MODEL)
    parser.add_argument("--max-mib", type=int, default=DEFAULT_MAX_MIB)
    parser.add_argument("--allow-loaded", action="store_true",
                        help="only assert `model_present` (used between a sweep's load and unload)")
    parser.add_argument("--self-check", action="store_true",
                        help="test queued_count() on fake stats payloads; contacts nothing")
    args = parser.parse_args(argv)

    if args.self_check:
        return self_check()

    report = check(expect_model=args.expect_model, max_mib=args.max_mib,
                   require_empty_box=not args.allow_loaded)
    print(json.dumps(report, sort_keys=True))
    if report["ok"]:
        return 0
    print("guard: abort — " + ", ".join(report["violations"]), file=sys.stderr)
    return 4


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
