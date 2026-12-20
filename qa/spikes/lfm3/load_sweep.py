#!/usr/bin/env python3
"""P10 S0b (L1b) load sweep: what `lfm3-audio-2b` costs on the 8 GB card at two contexts.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L1b. The owner saw ~3.3 GB at 20k context in the LM Studio UI; this
sweep says which load option that number actually came from, by loading the model with every
documented knob and reading `nvidia-smi` after each load.

Order:

1. **Learn the accepted keys** — one load with `{"model": …, "echo_load_config": true}`. LM Studio
   echoes back the config it actually applied, which is the only honest way to know whether
   `flash_attention`, `offload_kv_cache_to_gpu` or `eval_batch_size` were accepted rather than
   ignored. Unload by instance id.
2. **Ten loads** — `context_length ∈ {8192, 20480}` × {bare, `flash_attention: true`,
   `offload_kv_cache_to_gpu: true`, `eval_batch_size: 512`, all three}, each unloaded between
   loads. Per run: the echoed `load_config`, `load_time_seconds`, and the VRAM delta measured as
   the peak `nvidia-smi memory.used` in the ~3 s after the load minus the idle baseline.
3. **The heuristic** — 20480 must be heavier than 8192. If it is not (within 64 MiB per variant),
   the sweep stops with `needs_owner: true` and exit **7**: the owner's ~3.3 GB then came from a
   UI option that is not context length, and guessing further is his call, not ours.

Residency rules, unchanged from `route_probe.py`: load only when the box is empty, keep the
returned `instance_id`, unload **by that id** in a `finally`, never by model name, never an
instance we did not load. Before every load and after every unload, the only loaded instance must
be the box's zero state; a foreign instance or a job starting is `stopped` + exit 5 after our own
instance is unloaded.

stdout is exactly one JSON object (`echo`, `runs`, `context`, `needs_owner`). Numbers, enum-ish
keys and booleans only — no base URL, no token, no transcript. Progress goes to stderr.

Exit: 0 swept, 4 the box was not empty, 5 foreign activity, 6 a load failed, 7 stop and ask.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time

# `python3 -I` (isolated, no script dir on sys.path) is how these run, so the sibling modules are
# resolved explicitly instead of relying on cwd.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guard  # noqa: E402
import route_probe  # noqa: E402

DEFAULT_MODEL = "lfm3-audio-2b"
VARIANTS: tuple[tuple[str, dict], ...] = (
    ("bare", {}),
    ("flash_attention", {"flash_attention": True}),
    ("offload_kv_cache_to_gpu", {"offload_kv_cache_to_gpu": True}),
    ("eval_batch_size", {"eval_batch_size": 512}),
    ("all_three", {"flash_attention": True, "offload_kv_cache_to_gpu": True,
                   "eval_batch_size": 512}),
)
CONTEXTS = (8192, 20480)
SAMPLE_SECONDS = 3.0
HEAVY_SLACK_MIB = 64


def peak_mib(seconds: float = SAMPLE_SECONDS) -> tuple[int | None, int]:
    """Peak `memory.used` over `seconds`, plus how many samples were usable."""
    deadline = time.monotonic() + seconds
    best: int | None = None
    samples = 0
    while True:
        mib = guard.gpu_used_mib()
        if mib is not None:
            samples += 1
            best = mib if best is None else max(best, mib)
        if time.monotonic() >= deadline:
            break
        time.sleep(0.25)
    return best, samples


def echoed_config(payload: dict) -> dict:
    """The config the box says it applied, from any of the shapes LM Studio has used."""
    for key in ("load_config", "config", "instance"):
        value = payload.get(key)
        if isinstance(value, dict):
            return value
    loaded = payload.get("model_info")
    if isinstance(loaded, dict) and isinstance(loaded.get("load_config"), dict):
        return loaded["load_config"]
    return {}


def compact(config: dict) -> dict:
    """The echoed config without the (huge) chat template, whose three facts are reported instead."""
    kept = {key: value for key, value in config.items() if key != "prompt_template"}
    template = config.get("prompt_template")
    if isinstance(template, dict):
        body = str(template.get("template") or "")
        kept["prompt_template"] = {
            "chars": len(body),
            "sha": hashlib.sha256(body.encode()).hexdigest()[:12],
            "mentions_audio": any(token in body for token in ('"audio"', '"input_audio"', '"audio_url"')),
            "mentions_image": '"image"' in body,
        }
    return kept


def one_load(model: str, extra: dict, idle_mib: int | None) -> dict:
    """Load, sample, unload. Returns the per-run record; raises RuntimeError on a bad load."""
    # `echo_load_config` on every load: without it the box does not say which knobs it applied, so
    # an unchanged VRAM number could mean "the option costs nothing" or "the option was ignored".
    payload = route_probe.load_model(model, {**extra, "echo_load_config": True})
    instance = payload.get("instance_id") or payload.get("id")
    record: dict = {
        "load_seconds": payload.get("load_time_seconds"),
        "load_config": {},
        "load_config_keys": [],
        "vram_mib": None,
        "vram_delta_mib": None,
        "samples": 0,
        "idle_mib": idle_mib,
    }
    try:
        # Inside the `try`: anything that raises here must still unload by id in the `finally`.
        applied = compact(echoed_config(payload))
        record["load_config"] = applied
        record["load_config_keys"] = sorted(applied.keys())
        mib, samples = peak_mib()
        record["vram_mib"] = mib
        record["samples"] = samples
        if mib is not None and idle_mib is not None:
            record["vram_delta_mib"] = mib - idle_mib
    finally:
        record["unloaded"] = route_probe.unload_model(instance)
        record["settle_ms"] = settle()
        record["box_loaded_after"] = len(route_probe.loaded())
    return record


def settle(timeout: float = 15.0) -> int:
    """Wait until the box reports no loaded instances; return how long that took in ms."""
    started = time.monotonic()
    while True:
        try:
            if not route_probe.loaded():
                return round((time.monotonic() - started) * 1000)
        except RuntimeError:
            pass
        if time.monotonic() - started >= timeout:
            return -1
        time.sleep(0.25)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="LFM3-Audio load sweep (L1b)")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--contexts", nargs="*", type=int, default=list(CONTEXTS))
    parser.add_argument("--max-mib", type=int, default=guard.DEFAULT_MAX_MIB)
    args = parser.parse_args(argv)

    pre = guard.check(expect_model=args.model, max_mib=args.max_mib)
    if not pre["ok"]:
        print(json.dumps({"error": "precondition", "violations": pre["violations"],
                          "box_loaded": pre["box_loaded"]}, sort_keys=True))
        return 4
    baseline = pre["gpu_mib"]

    report: dict = {
        "model": args.model,
        "baseline_mib": baseline,
        "echo": {},
        "runs": [],
        "context": {},
        "needs_owner": False,
    }

    # 1. learn the accepted keys
    try:
        echo_payload = route_probe.load_model(args.model, {"echo_load_config": True})
    except RuntimeError as error:
        print(json.dumps({"error": "echo_load_failed", "detail": _short(error)}, sort_keys=True))
        return 6
    echo_instance = echo_payload.get("instance_id") or echo_payload.get("id")
    try:
        echo_config = compact(echoed_config(echo_payload))
        report["echo"] = {
            "response_keys": sorted(echo_payload.keys()),
            "load_config": echo_config,
            "load_config_keys": sorted(echo_config.keys()),
            "load_seconds": echo_payload.get("load_time_seconds"),
            "reported_model": str(echo_payload.get("model") or ""),
        }
    finally:
        report["echo"]["unloaded"] = route_probe.unload_model(echo_instance)
        report["echo"]["box_loaded_after"] = len(route_probe.loaded())

    status = 0
    by_context: dict[int, list[int]] = {context: [] for context in args.contexts}
    for context in args.contexts:
        for name, extra in VARIANTS:
            if route_probe.loaded():
                report["stopped"] = "box_not_empty"
                status = 5
                break
            if route_probe.worker_busy():
                report["stopped"] = "worker_busy"
                status = 5
                break
            options = {"context_length": context, **extra}
            try:
                idle_now = guard.gpu_used_mib()
                record = one_load(args.model, options,
                                  idle_now if idle_now is not None else baseline)
            except RuntimeError as error:
                report["runs"].append({"context": context, "variant": name,
                                       "error": _short(error)})
                report["stopped"] = "load_failed"
                status = 6
                break
            record.update({"context": context, "variant": name, "options": sorted(options)})
            report["runs"].append(record)
            if record["vram_delta_mib"] is not None:
                by_context[context].append(record["vram_delta_mib"])
        if status:
            break

    for context, samples in by_context.items():
        report["context"][str(context)] = {
            "runs": len(samples),
            "mean_delta_mib": round(sum(samples) / len(samples), 1) if samples else None,
            "max_delta_mib": max(samples) if samples else None,
        }

    if status == 0 and len(args.contexts) >= 2:
        small, large = args.contexts[0], args.contexts[-1]
        small_mean = report["context"][str(small)]["mean_delta_mib"]
        large_mean = report["context"][str(large)]["mean_delta_mib"]
        if small_mean is not None and large_mean is not None:
            report["heavier_mib"] = round(large_mean - small_mean, 1)
            report["context_heavier"] = large_mean - small_mean > HEAVY_SLACK_MIB
            if not report["context_heavier"]:
                report["needs_owner"] = True
                status = 7

    print(json.dumps(report, sort_keys=True))
    return status


def _short(error: Exception) -> str:
    """A load error's class, redacted and truncated — never the request payload."""
    return route_probe.redact(str(error), limit=120)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
