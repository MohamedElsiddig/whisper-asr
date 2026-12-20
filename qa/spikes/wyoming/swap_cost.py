#!/usr/bin/env python3
"""P10 S0a (L3): Smart-swap cost on the 8 GB card — host-side, stdlib only.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L3 item 5 / `docs/plans/WYOMING-PLAN.md` §12 (Smart GPU sharing). Large-v3
and `qwen3.8-4b` do not fit together on the 8 GB card, so an Arabic Home Assistant command pays for
a swap on every turn. This measures that swap **both ways**, against the owner's 1.2–2 s command
budget:

* **`--dir-a`** — LM Studio `qwen3.8-4b` loaded by us → unload it **by `instance_id`** → an Arabic
  `POST /v1/audio/transcriptions` cold-loads Large-v3 on the CUDA worker. The measured window is the
  whole command (unload + cold load + inference).
* **`--dir-b`** — Large-v3 resident → `POST /models/large-v3/unload` on the worker (reporting
  `freed_mb`) → load `qwen3.8-4b` with `echo_load_config: true`. The measured window is the two
  calls.
* **`--probe`** — the baseline only (LM Studio loaded instances, the worker's `loaded_models`, GPU
  MiB, worker/app idle). Exit 4 when the box is not empty or not idle: nothing is measured on someone
  else's model.
* **`--restore`** — unload only the `instance_id`s this spike recorded, then prove LM Studio is at
  0 loaded and the worker's `loaded_models` is empty; exit 5 if it cannot.

Safety, enforced in code:

* The LM Studio origin is read from the live app (`GET /api/textmodel`) on every run and **never
  printed** — no base URL, no address, in stdout, stderr or an error message.
* Every load keeps its `instance_id` in `--state`; every unload is **by that id**, never by model
  name, and only for instances this spike created. Foreign instances stop the run (`--probe` not
  clean; a direction fails `lm_box_not_empty` — both exit 4) and are never touched.
* `finally` unloads ours, so an exception still leaves the box clean.
* `nvidia-smi memory.used` is sampled every 0.3 s for the whole window (host GPU only).
* The worker must be idle (`active` empty, `queue` empty) and the app must have no running or queued
  job before anything is loaded; otherwise exit 4.

Run with `python3 -I` (no installs). `WORKER_TOKEN` comes from the environment and is never echoed.

Exit: 0 measured and clean, 3 a service is unreachable, 4 box not empty / not idle, 5 a model was
left loaded or cleanup could not be verified, 6 a call failed, 64 usage.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

DEFAULT_APP = "http://127.0.0.1:8010"
DEFAULT_WORKER = "http://127.0.0.1:9000"
DEFAULT_MODEL = "qwen3.8-4b"
DEFAULT_WORKER_MODEL = "large-v3"
DEFAULT_CLIP = os.path.expanduser("~/lfm3-spike/clips/clip-ar.wav")
DEFAULT_OUT = os.path.expanduser("~/wyoming-spike/out")
GPU_INTERVAL = 0.3
BUDGET_SECONDS = (1.2, 2.0)


class Unreachable(RuntimeError):
    """A service did not answer; the message is an enum, never a URL."""


class CallFailed(RuntimeError):
    """A call answered, but not with what the measurement needs; the message is an enum."""


def _http(method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None,
          timeout: float = 120.0) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()  # a 4xx/5xx is a result; its body is never printed
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Unreachable("unreachable") from exc


def _json(raw: bytes) -> dict:
    try:
        parsed = json.loads(raw or b"{}")
    except ValueError as exc:
        raise CallFailed("not_json") from exc
    if not isinstance(parsed, dict):
        raise CallFailed("not_json")
    return parsed


# ------------------------------------------------------------------ app / worker / LM Studio facts


def app_textmodel_base(app_url: str) -> str:
    """The configured Wording base URL. Held in memory only — never printed."""
    status, raw = _http("GET", app_url.rstrip("/") + "/api/textmodel", timeout=10)
    if status != 200:
        raise CallFailed(f"textmodel_http_{status}")
    base = str(_json(raw).get("base_url") or "")
    if not base:
        raise CallFailed("textmodel_no_base_url")
    return base


def lm_origin(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base[:-3] if base.endswith("/v1") else base


def lm_loaded(origin: str) -> list[dict[str, str]]:
    status, raw = _http("GET", origin + "/api/v1/models", timeout=15)
    if status != 200:
        raise CallFailed(f"lm_models_http_{status}")
    found: list[dict[str, str]] = []
    for model in _json(raw).get("models") or []:
        for instance in (model.get("loaded_instances") or []) if isinstance(model, dict) else []:
            found.append({"model": str(model.get("key") or ""), "instance": str(instance.get("id") or "")})
    return found


def lm_load(origin: str, model: str, echo: bool) -> dict:
    body = {"model": model}
    if echo:
        body["echo_load_config"] = True
    status, raw = _http("POST", origin + "/api/v1/models/load", json.dumps(body).encode(),
                        {"Content-Type": "application/json"}, timeout=180)
    payload = _json(raw) if raw else {}
    if status != 200 or not payload.get("instance_id"):
        raise CallFailed(f"lm_load_http_{status}")
    return payload


def lm_unload(origin: str, instance_id: str) -> bool:
    status, _ = _http("POST", origin + "/api/v1/models/unload",
                      json.dumps({"instance_id": instance_id}).encode(),
                      {"Content-Type": "application/json"}, timeout=60)
    return status == 200


def worker_headers(token: str) -> dict[str, str]:
    return {"X-Worker-Token": token, "Authorization": f"Bearer {token}"}


def worker_loaded(worker_url: str, token: str) -> list[str]:
    status, raw = _http("GET", worker_url.rstrip("/") + "/health", headers=worker_headers(token), timeout=10)
    if status != 200:
        raise CallFailed(f"worker_health_http_{status}")
    return [str(item) for item in (_json(raw).get("loaded_models") or [])]


def worker_busy(worker_url: str, token: str) -> bool:
    status, raw = _http("GET", worker_url.rstrip("/") + "/api/stats", headers=worker_headers(token), timeout=10)
    if status != 200:
        raise CallFailed(f"worker_stats_http_{status}")
    stats = _json(raw)
    return bool(stats.get("active")) or bool(stats.get("queue"))


def app_running_jobs(app_url: str) -> int:
    total = 0
    for status_name in ("running", "queued"):
        status, raw = _http("GET", f"{app_url.rstrip('/')}/api/jobs?status={status_name}&limit=5", timeout=10)
        if status != 200:
            raise CallFailed(f"app_jobs_http_{status}")
        total += len(_json(raw).get("items") or [])
    return total


def worker_unload(worker_url: str, token: str, model: str) -> dict:
    status, raw = _http("POST", f"{worker_url.rstrip('/')}/models/{model}/unload", b"",
                        worker_headers(token), timeout=120)
    if status != 200:
        raise CallFailed(f"worker_unload_http_{status}")
    return _json(raw)


def worker_transcribe(worker_url: str, token: str, clip: str, language: str, model: str) -> tuple[int, float]:
    """Arabic `/v1` call: returns (text characters, seconds). The text itself is never returned."""
    with open(clip, "rb") as handle:
        audio = handle.read()
    boundary = "----swap" + uuid.uuid4().hex
    parts = []
    for name, value in (("model", model), ("language", language), ("response_format", "json")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="utterance.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n".encode() + audio + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    started = time.monotonic()
    status, raw = _http("POST", f"{worker_url.rstrip('/')}/v1/audio/transcriptions", b"".join(parts),
                        {"Content-Type": f"multipart/form-data; boundary={boundary}",
                         "Authorization": f"Bearer {token}"}, timeout=180)
    elapsed = time.monotonic() - started
    if status != 200:
        raise CallFailed(f"worker_transcribe_http_{status}")
    text = _json(raw).get("text")
    if not isinstance(text, str):
        raise CallFailed("worker_transcribe_no_text")
    return len(text), elapsed


def gpu_used_mib() -> int | None:
    try:
        done = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    values = [int(line) for line in done.stdout.split() if line.strip().isdigit()]
    return max(values) if values else None


class Sampler(threading.Thread):
    """`nvidia-smi memory.used` every `GPU_INTERVAL` s for the measured window."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.samples: list[int] = []
        self._stop = threading.Event()

    def run(self) -> None:
        while not self._stop.is_set():
            value = gpu_used_mib()
            if value is not None:
                self.samples.append(value)
            self._stop.wait(GPU_INTERVAL)

    def stop(self) -> list[int]:
        self._stop.set()
        self.join(timeout=5)
        return self.samples


# ---------------------------------------------------------------------------------- state (scratch)


def state_path(out_dir: str) -> str:
    return os.path.join(out_dir, "state.json")


def read_state(out_dir: str) -> dict:
    try:
        with open(state_path(out_dir), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(out_dir: str, state: dict) -> None:
    os.makedirs(out_dir, exist_ok=True)
    tmp = state_path(out_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)
    os.replace(tmp, state_path(out_dir))


def remember(out_dir: str, model: str, instance: str) -> None:
    state = read_state(out_dir)
    instances = state.get("lm_instances") or []
    if not any(entry.get("instance") == instance for entry in instances):
        instances.append({"model": model, "instance": instance})
    state["lm_instances"] = instances
    write_state(out_dir, state)


def forget(out_dir: str, instance: str) -> None:
    state = read_state(out_dir)
    state["lm_instances"] = [entry for entry in (state.get("lm_instances") or [])
                             if entry.get("instance") != instance]
    write_state(out_dir, state)


def preflight(worker_url: str, token: str, app_url: str, expect_empty: bool) -> tuple[str, list[dict[str, str]]]:
    """Idle worker + idle app + an empty LM Studio box, in that order. Returns (origin, loaded)."""
    if worker_busy(worker_url, token):
        raise CallFailed("worker_busy")
    if app_running_jobs(app_url):
        raise CallFailed("app_jobs_running")
    base = app_textmodel_base(app_url)
    origin = lm_origin(base)
    loaded = lm_loaded(origin)
    if expect_empty and loaded:
        raise CallFailed("lm_box_not_empty")
    return origin, loaded


def cleanup(worker_url: str, token: str, origin: str, out_dir: str, own: set[str],
            worker_model: str | None) -> dict:
    """`finally` path: unload only instances we created, by id; then drop a Whisper model we loaded.

    Never raises: a cleanup failure must not replace the measurement's own error.
    """
    result: dict = {"lm_unloaded": 0, "lm_foreign_left_alone": None, "worker_unload": None,
                    "lm_loaded_now": None, "worker_loaded_now": None}
    try:
        current = lm_loaded(origin)
        for entry in current:
            if entry["instance"] in own and lm_unload(origin, entry["instance"]):
                result["lm_unloaded"] += 1
                try:
                    forget(out_dir, entry["instance"])
                except OSError:
                    pass
        result["lm_foreign_left_alone"] = sum(1 for entry in current if entry["instance"] not in own)
        result["lm_loaded_now"] = len(lm_loaded(origin))
    except (Unreachable, CallFailed):
        pass
    if worker_model:
        try:
            if worker_model in worker_loaded(worker_url, token):
                result["worker_unload"] = worker_unload(worker_url, token, worker_model)
        except (Unreachable, CallFailed):
            pass
    try:
        result["worker_loaded_now"] = worker_loaded(worker_url, token)
    except (Unreachable, CallFailed):
        pass
    return result


def summarise_load_config(config: object) -> dict:
    """Only the scalars we measured with; the echoed `prompt_template` is noise (and not our business)."""
    if not isinstance(config, dict):
        return {}
    keep = ("context_length", "flash_attention", "offload_kv_cache_to_gpu", "eval_batch_size",
            "physical_batch_size", "parallel", "context_checkpoints")
    return {key: config[key] for key in keep if key in config}


def summarise(name: str, seconds: list[float], budget: tuple[float, float]) -> dict:
    if not seconds:
        return {"direction": name, "runs": 0}
    return {
        "direction": name,
        "runs": len(seconds),
        "seconds": [round(value, 3) for value in seconds],
        "p50": round(statistics.median(seconds), 3),
        "max": round(max(seconds), 3),
        "within_budget": sum(1 for value in seconds if value <= budget[1]),
        "budget_seconds": list(budget),
    }


# ------------------------------------------------------------------------------------- directions


def direction_a(args, token: str, out_dir: str) -> dict:
    origin, loaded = preflight(args.worker_url, token, args.app_url, expect_empty=True)
    own: set[str] = set()
    runs: list[dict] = []
    worker_caused: str | None = None
    try:
        if args.worker_model in worker_loaded(args.worker_url, token):
            worker_unload(args.worker_url, token, args.worker_model)
        load = lm_load(origin, args.model, echo=False)
        own.add(str(load["instance_id"]))
        remember(out_dir, args.model, str(load["instance_id"]))

        for index in range(1, args.runs + 1):
            instance = str(load["instance_id"])
            before = gpu_used_mib()
            sampler = Sampler()
            sampler.start()
            started = time.monotonic()
            if not lm_unload(origin, instance):
                raise CallFailed("lm_unload_failed")
            own.discard(instance)
            forget(out_dir, instance)
            unload_seconds = time.monotonic() - started
            after_unload = gpu_used_mib()
            worker_caused = args.worker_model  # before the call: it may cold-load Large-v3 even if it fails
            chars, worker_seconds = worker_transcribe(args.worker_url, token, args.clip, "ar", args.worker_model)
            total = time.monotonic() - started
            samples = sampler.stop()
            runs.append(
                {
                    "run": index,
                    "total_seconds": round(total, 3),
                    "unload_seconds": round(unload_seconds, 3),
                    "worker_seconds": round(worker_seconds, 3),
                    "chars": chars,
                    "gpu_before_mib": before,
                    "gpu_after_unload_mib": after_unload,
                    "gpu_peak_mib": max(samples) if samples else None,
                    "gb_freed": None if before is None or after_unload is None else round((before - after_unload) / 1024, 2),
                    "gb_large_v3": None if after_unload is None or not samples else round((max(samples) - after_unload) / 1024, 2),
                    "samples": len(samples),
                }
            )
            if index < args.runs:
                # setup for the next run (unmeasured): Large-v3 out, qwen back in.
                worker_unload(args.worker_url, token, args.worker_model)
                worker_caused = None
                load = lm_load(origin, args.model, echo=False)
                own.add(str(load["instance_id"]))
                remember(out_dir, args.model, str(load["instance_id"]))
    finally:
        cleanup_info = cleanup(args.worker_url, token, origin, out_dir, own,
                               args.worker_model if worker_caused else None)
    return {
        "mode": "dir-a",
        "model": args.model,
        "worker_model": args.worker_model,
        **summarise("A: qwen loaded → unload → Arabic /v1 cold-loads Large-v3",
                    [run["total_seconds"] for run in runs], BUDGET_SECONDS),
        "runs_detail": runs,
        "cleanup": cleanup_info,
    }


def direction_b(args, token: str, out_dir: str) -> dict:
    origin, loaded = preflight(args.worker_url, token, args.app_url, expect_empty=True)
    own: set[str] = set()
    runs: list[dict] = []
    try:
        for index in range(1, args.runs + 1):
            # setup (unmeasured): Large-v3 resident, no LM Studio model.
            if args.worker_model not in worker_loaded(args.worker_url, token):
                for entry in lm_loaded(origin):
                    if entry["instance"] in own:
                        if not lm_unload(origin, entry["instance"]):
                            # Keep the id: an unload we could not confirm must stay in `own` and in
                            # state.json, or the next step loads Large-v3 next to it and `--restore`
                            # can never find it.
                            raise CallFailed("lm_unload_failed")
                        own.discard(entry["instance"])
                        forget(out_dir, entry["instance"])
                worker_transcribe(args.worker_url, token, args.clip, "ar", args.worker_model)

            before = gpu_used_mib()
            sampler = Sampler()
            sampler.start()
            started = time.monotonic()
            unload = worker_unload(args.worker_url, token, args.worker_model)
            unload_seconds = time.monotonic() - started
            after_unload = gpu_used_mib()
            load = lm_load(origin, args.model, echo=True)
            total = time.monotonic() - started
            samples = sampler.stop()
            instance = str(load["instance_id"])
            own.add(instance)
            remember(out_dir, args.model, instance)
            runs.append(
                {
                    "run": index,
                    "total_seconds": round(total, 3),
                    "unload_seconds": round(unload_seconds, 3),
                    "lm_load_seconds": round(total - unload_seconds, 3),
                    "reported_load_time_seconds": load.get("load_time_seconds"),
                    "freed_mb": unload.get("freed_mb"),
                    "gb_freed": round(float(unload.get("freed_mb") or 0) / 1024, 2),
                    "gpu_freed_gb": None if before is None or after_unload is None else round((before - after_unload) / 1024, 2),
                    "load_config": summarise_load_config(load.get("load_config")),
                    "gpu_before_mib": before,
                    "gpu_after_unload_mib": after_unload,
                    "gpu_peak_mib": max(samples) if samples else None,
                    "gb_qwen": None if after_unload is None or not samples else round((max(samples) - after_unload) / 1024, 2),
                    "samples": len(samples),
                }
            )
    finally:
        cleanup_info = cleanup(args.worker_url, token, origin, out_dir, own, args.worker_model)
    return {
        "mode": "dir-b",
        "model": args.model,
        "worker_model": args.worker_model,
        **summarise("B: Large-v3 → unload → load qwen (echo config)",
                    [run["total_seconds"] for run in runs], BUDGET_SECONDS),
        "runs_detail": runs,
        "cleanup": cleanup_info,
    }


def probe(args, token: str) -> dict:
    origin = lm_origin(app_textmodel_base(args.app_url))
    loaded = lm_loaded(origin)
    loaded_worker = worker_loaded(args.worker_url, token)
    busy = worker_busy(args.worker_url, token)
    jobs = app_running_jobs(args.app_url)
    result = {
        "mode": "probe",
        "lm_loaded": len(loaded),
        "worker_loaded": loaded_worker,
        "worker_busy": busy,
        "app_running_jobs": jobs,
        "gpu_mib": gpu_used_mib(),
    }
    result["clean"] = not loaded and not loaded_worker and not busy and not jobs
    return result


def restore(args, token: str, out_dir: str) -> dict:
    origin = lm_origin(app_textmodel_base(args.app_url))
    state = read_state(out_dir)
    own = {str(entry.get("instance")) for entry in (state.get("lm_instances") or [])
           if entry.get("model") == args.model}
    current = lm_loaded(origin)
    unloaded = 0
    for entry in current:
        if entry["instance"] in own and lm_unload(origin, entry["instance"]):
            unloaded += 1
    foreign = [entry for entry in current if entry["instance"] not in own]
    whisper = None
    if args.worker_model in worker_loaded(args.worker_url, token):
        whisper = worker_unload(args.worker_url, token, args.worker_model)
    state["lm_instances"] = [entry for entry in (state.get("lm_instances") or [])
                             if entry.get("instance") in {item["instance"] for item in lm_loaded(origin)}]
    write_state(out_dir, state)
    return {
        "mode": "restore",
        "lm_unloaded": unloaded,
        "lm_foreign_left_alone": len(foreign),
        "worker_unload": whisper,
        "lm_loaded_now": len(lm_loaded(origin)),
        "worker_loaded_now": worker_loaded(args.worker_url, token),
    }


def clean_after(result: dict) -> bool:
    """A measurement only counts as finished when its own cleanup is verifiably clean."""
    cleanup_info = result.get("cleanup") or {}
    return cleanup_info.get("lm_loaded_now") == 0 and cleanup_info.get("worker_loaded_now") == []


def main() -> int:
    parser = argparse.ArgumentParser(description="P10 S0a Smart-swap cost (8 GB card)")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--probe", action="store_true")
    modes.add_argument("--dir-a", action="store_true")
    modes.add_argument("--dir-b", action="store_true")
    modes.add_argument("--restore", action="store_true")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--worker-model", default=DEFAULT_WORKER_MODEL)
    parser.add_argument("--clip", default=DEFAULT_CLIP)
    parser.add_argument("--app-url", default=DEFAULT_APP)
    parser.add_argument("--worker-url", default=DEFAULT_WORKER)
    parser.add_argument("--out", default=DEFAULT_OUT)
    args = parser.parse_args()

    token = os.environ.get("WORKER_TOKEN") or ""
    if not token:
        print(json.dumps({"error": "missing_worker_token"}))
        return 64
    os.makedirs(args.out, exist_ok=True)

    try:
        if args.probe:
            result = probe(args, token)
            print(json.dumps(result, sort_keys=True))
            return 0 if result["clean"] else 4
        if args.restore:
            result = restore(args, token, args.out)
            print(json.dumps(result, sort_keys=True))
            return 0 if result["lm_loaded_now"] == 0 and not result["worker_loaded_now"] else 5
        if args.dir_a:
            if not os.path.isfile(args.clip):
                print(json.dumps({"error": "clip_missing"}))
                return 64
            result = direction_a(args, token, args.out)
            print(json.dumps(result, sort_keys=True))
            return 0 if clean_after(result) else 5
        if args.dir_b:
            result = direction_b(args, token, args.out)
            print(json.dumps(result, sort_keys=True))
            return 0 if clean_after(result) else 5
        return 64
    except Unreachable:
        print(json.dumps({"error": "unreachable"}))
        return 3
    except CallFailed as exc:
        print(json.dumps({"error": str(exc)}))
        return 4 if str(exc) in {"worker_busy", "app_jobs_running", "lm_box_not_empty"} else 6


if __name__ == "__main__":
    sys.exit(main())
