#!/usr/bin/env python3
"""P10 S0b (L1b) latency matrix — built here, run by the independent QA pass, not by L1b.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L1b. The spike's own numbers are the *route*, the control results
and the load sweep; the 3/5/10 s p50/p95 matrix (cold + warm) is a separate, repeatable
measurement, so it lives in its own phase and is deliberately not part of the discovery run: a
cold start and a warm median measured while the same box is also answering someone else would be
worse than no number at all.

Method:

* guard, then one explicit load (`--model`) — the box must be empty, and the instance is unloaded
  by id in a `finally`;
* **cold**: one request on the largest clip as the first request of the process, so the reported
  `cold_ms` is a real first-token-at-cold cost, not a warm cache;
* **warm**: `--repeats` requests per clip in rotation over `--clips` (default 3 s, 5 s, 10 s),
  each with `ttl: 300`;
* per clip: `n`, `p50_ms`, `p95_ms`, `min_ms`, `max_ms`, `chars`, `speed_x` (audio seconds per
  wall second, so bigger is faster). p95 is the nearest-rank value, not an interpolation.

stdout is one JSON object of numbers and clip ids — no text, no file names, no base URL.
Exit: 0 measured, 2 a clip is missing, 4 the box was not empty, 5 foreign activity, 6 no usable
text from the route, 3 LM Studio unusable.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

# `python3 -I` (isolated, no script dir on sys.path) is how these run, so the sibling modules are
# resolved explicitly instead of relying on cwd.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guard  # noqa: E402
import route_probe  # noqa: E402

DEFAULT_SECONDS = {"clip-01": 3.0, "clip-02": 5.0, "clip-03": 10.0}


def percentile(values: list[int], fraction: float) -> int | None:
    """Nearest-rank percentile over an unsorted list."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(fraction * len(ordered) + 0.5)) - 1))
    return ordered[index]


def summarise(seconds: float, latencies: list[int], chars: list[int]) -> dict:
    best = min(latencies) if latencies else None
    return {
        "audio_s": seconds,
        "n": len(latencies),
        "p50_ms": percentile(latencies, 0.50),
        "p95_ms": percentile(latencies, 0.95),
        "min_ms": best,
        "max_ms": max(latencies) if latencies else None,
        "chars": chars[0] if chars else None,
        "speed_x": round(seconds / (best / 1000.0), 2) if best else None,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="LFM3-Audio latency matrix (L1b, QA phase)")
    parser.add_argument("--attempt", default="", help="the winning attempt id from discovery")
    parser.add_argument("--clips", nargs="*", help="3/5/10 s clips, in that order")
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--model", default=route_probe.DEFAULT_MODEL)
    parser.add_argument("--max-mib", type=int, default=guard.DEFAULT_MAX_MIB)
    parser.add_argument("--out", default="", help="dir for the request body files")
    args = parser.parse_args(argv)

    if not args.attempt or args.attempt not in route_probe.ATTEMPTS:
        parser.error("--attempt must be one of " + ", ".join(route_probe.ATTEMPTS))
    clips = args.clips or sorted(glob.glob(os.path.expanduser("~/lfm3-spike/clips/clip-0[123].wav")))
    if not clips:
        print(json.dumps({"error": "clip_missing"}))
        return 2
    for clip in clips:
        if not os.path.isfile(clip):
            print(json.dumps({"error": "clip_missing", "clip": os.path.basename(clip)}))
            return 2

    out_dir = os.path.expanduser(args.out) if args.out else os.path.expanduser("~/lfm3-spike/bodies")
    os.makedirs(out_dir, exist_ok=True)

    pre = guard.check(expect_model=args.model, max_mib=args.max_mib)
    if not pre["ok"]:
        print(json.dumps({"error": "precondition", "violations": pre["violations"]}, sort_keys=True))
        return 4

    try:
        load = route_probe.load_model(args.model)
    except RuntimeError as error:
        print(json.dumps({"error": "load_failed", "detail": route_probe.redact(str(error), 120)}))
        return 3
    instance = load.get("instance_id") or load.get("id")

    report: dict = {"attempt": args.attempt, "model": args.model,
                    "load_seconds": load.get("load_time_seconds"), "clips": {}, "cold": None}
    status = 0
    try:
        cold = route_probe.call_attempt(args.attempt, clips[-1], args.model, out_dir)
        report["cold"] = {"clip": os.path.splitext(os.path.basename(clips[-1]))[0],
                          "ms": cold["latency_ms"], "looks": cold["looks"]}
        if cold["looks"] != "transcript":
            report["stopped"] = "cold_not_transcript"
            status = 6

        if status == 0:
            latencies: dict[str, list[int]] = {clip: [] for clip in clips}
            chars: dict[str, list[int]] = {clip: [] for clip in clips}
            for index in range(args.repeats):
                clip = clips[index % len(clips)]
                if route_probe.worker_busy():
                    report["stopped"] = "worker_busy"
                    status = 5
                    break
                if route_probe.foreign_instance(instance):
                    report["stopped"] = "foreign_instance"
                    status = 5
                    break
                result = route_probe.call_attempt(args.attempt, clip, args.model, out_dir)
                label = os.path.splitext(os.path.basename(clip))[0]
                if result["looks"] != "transcript":
                    report["clips"][label] = {"looks": result["looks"], "skipped": True}
                    continue
                latencies[clip].append(result["latency_ms"])
                chars[clip].append(result["chars"])
            for clip in clips:
                label = os.path.splitext(os.path.basename(clip))[0]
                if latencies[clip]:
                    report["clips"][label] = summarise(
                        DEFAULT_SECONDS.get(label, 0.0), latencies[clip], chars[clip])
    finally:
        report["unloaded"] = route_probe.unload_model(instance)
        report["box_loaded_after"] = len(route_probe.loaded())

    print(json.dumps(report, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
