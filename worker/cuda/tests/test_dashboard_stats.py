#!/usr/bin/env python3
"""Tests for the dashboard's live numbers in `/api/stats` and the access-log filter (no GPU, no network).

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

Two things are checked here that a browser cannot: the in-flight snapshot `_active` is published and
**always** cleared (including when the consumer goes away), and the 2 Hz polling cannot flood
`uvicorn.access` while errors still log.
"""
import asyncio
import json
import logging
import os
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import models
import server

TOKEN = "s3cret-token-0123456789"

# What `/api/system` reports via `_sys()`; `/api/stats` must forward exactly this block, unchanged.
GPU = {
    "gpu": "NVIDIA GeForce RTX 4070 Laptop GPU",
    "vram_used_mb": 2100,
    "vram_total_mb": 8188,
    "vram_free_mb": 6088,
    "util_pct": 87,
    "temp_c": 71,
}


class Seg:
    """A faster-whisper segment: `_track` only reads `.end`, the comprehension reads the rest."""

    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text


class Meta:
    """The snapshot fields every GPU path publishes (order-independent on purpose)."""

    def __init__(self, **over):
        self.fields = {
            "job_id": "abc123", "source": "job", "model": "large-v3-turbo", "task": "transcribe",
            "t0": time.time(), "started_at": "2026-10-27T12:00:00+00:00",
        }
        self.fields.update(over)


class Info:
    duration = 2.0
    language = "ar"
    language_probability = 0.99


class GatedWhisper:
    """A model whose load and whose segment stream both stop until the test lets them through.

    That is what lets a test read the snapshot *while* a model loads and *while* a segment stream is
    open — the two states the dashboard tile must never guess at.
    """

    def __init__(self, load_gate, stream_gate):
        self.load_gate = load_gate
        self.stream_gate = stream_gate

    def transcribe(self, path, **kwargs):
        return self._segments(), Info()

    def _segments(self):
        yield Seg(0.0, 1.0, " one")
        self.stream_gate.wait(5)               # hold the stream open mid-job
        yield Seg(1.0, 2.0, " two")


class GatedCache:
    """Just the things `_acquire` and the GPU paths use from `ModelCache`."""

    idle_unload_min = 5.0

    def __init__(self, load_gate, whisper):
        self.load_gate = load_gate
        self.whisper = whisper

    def acquire(self, model_id, audio_s=None):
        self.load_gate.wait(5)
        return self.whisper

    def loaded_ids(self):
        return ["large-v3-turbo"]

    def touch(self, model_id):                    # MI: the request path stamps the end of a request
        pass

    def effective_idle_min(self):
        return self.idle_unload_min

    def stats(self):
        return {"loaded_models": ["large-v3-turbo"], "max_loaded": 1, "idle_unload_min": 5.0}


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


def add_job(job_id, status="done", speed=1.0, created_at="2026-10-27T10:00:00+00:00", duration_s=1.5):
    """Append a job record exactly the way the store does (newest first in `_order`)."""
    with server._store_lock:
        server._jobs[job_id] = {
            "id": job_id, "filename": f"{job_id}.wav", "status": status, "speed": speed,
            "created_at": created_at, "duration_s": duration_s, "text": None,
        }
        server._order.insert(0, job_id)


class QueueCache:
    """One pre-built model per `acquire`, in order, each optionally gated (that is the model-load window).

    A job holds `_model_lock` for the whole of its `with` block, so the order of `acquire` calls is the order
    of the jobs: entry 0 is the first job to reach the GPU.
    """

    idle_unload_min = 5.0

    def __init__(self, entries):
        self.entries = list(entries)               # [(load_gate | None, whisper), ...]
        self.calls = 0

    def acquire(self, model_id, audio_s=None):
        self.calls += 1
        gate, whisper = self.entries.pop(0)
        if gate is not None and not gate.wait(5):
            raise AssertionError("the test never opened the model-load gate")
        return whisper

    def touch(self, model_id):                    # MI: the request path stamps the end of a request
        pass

    def effective_idle_min(self):
        return self.idle_unload_min

    def stats(self):
        return {"loaded_models": ["large-v3-turbo"], "max_loaded": 1, "idle_unload_min": 5.0}


class ServerCase(unittest.TestCase):
    """Temp paths, no auth, a counted GPU stub, an empty store — shared by both test classes."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="whisper-stats-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        # `/api/stats` must never sample the GPU itself, so `_gpu` is counted: the only allowed caller is
        # the explicit `/api/system`-style fill in a test (F2).
        self.gpu_calls = 0

        def counted_gpu():
            self.gpu_calls += 1
            return dict(GPU)

        self._patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
            patch.object(server, "DATA_DIR", self.root),
            patch.object(server, "WORKER_TOKEN", ""),      # deterministic auth mode, like test_server
            patch.object(server, "_gpu", counted_gpu),      # no nvidia-smi on any host, ever
            # a cold GPU cache, restored afterwards: no other module's fill may leak in
            patch.dict(server._sys_cache, {"at": 0.0, "data": {}}, clear=False),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

        with server._store_lock:
            server._jobs.clear()
            server._order.clear()
        server._waiting = 0
        server._clear_active()
        self.addCleanup(server._clear_active)

    # ---------------------------------------------------------------- helpers
    def add_job(self, job_id, status="done", speed=1.0, created_at="2026-10-27T10:00:00+00:00",
                duration_s=1.5):
        """Append a job record exactly the way the store does (newest first in `_order`)."""
        add_job(job_id, status=status, speed=speed, created_at=created_at, duration_s=duration_s)

    async def asgi_get(self, path, headers=None):
        """One real request through the ASGI app (the middleware included), no network."""
        status, body = {}, bytearray()

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            elif message["type"] == "http.response.body":
                body.extend(message.get("body", b""))

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1", "method": "GET", "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
            "headers": [(b"host", b"worker")] + [(k.lower().encode("latin-1"), v.encode("latin-1"))
                                                  for k, v in (headers or {}).items()],
            "client": ("127.0.0.1", 4242),
            "server": ("worker", 9000), "app": server.app,
        }
        await server.app(scope, receive, send)
        return status.get("code"), bytes(body)

    def stats(self):
        status, body = asyncio.run(self.asgi_get("/api/stats"))
        self.assertEqual(status, 200)
        return json.loads(body)


class DashboardStatsTest(ServerCase):
    # ---------------------------------------------------------------- 1. idle
    def test_idle_stats_keep_every_old_key_and_report_no_active_job(self):
        payload = self.stats()
        for key in ("jobs_today", "audio_s_today", "failed_today", "median_speed", "peak_speed",
                    "jobs_total", "series"):
            self.assertIn(key, payload, f"{key} disappeared from /api/stats")
        self.assertIsNone(payload["active"])
        self.assertEqual(payload["series"], [])
        self.assertEqual(payload["queue"], 0)
        self.assertGreaterEqual(payload["uptime_s"], 0)
        self.assertLess(payload["uptime_s"], time.time() + 1)

    def test_stats_only_ever_serves_the_cached_gpu_block(self):
        """F2: 2 Hz polling must never spawn `nvidia-smi` — not even to refresh a stale cache."""
        for _ in range(3):
            self.assertIsNone(self.stats()["gpu"], "a cold cache is null, not a subprocess")
        self.assertEqual(self.gpu_calls, 0)

        server._sys()                          # what `/api/system` does on its 10 s poll
        self.assertEqual(self.gpu_calls, 1)

        server._sys_cache["at"] = 0.0          # stale, as it is for most of every 3 s window
        for _ in range(5):
            payload = self.stats()
            self.assertEqual(payload["gpu"], GPU)
            self.assertEqual(set(payload["gpu"]),
                             {"gpu", "vram_used_mb", "vram_total_mb", "vram_free_mb", "util_pct",
                              "temp_c"})
            self.assertIsInstance(payload["loaded_models"], list)
        self.assertEqual(self.gpu_calls, 1, "/api/stats must never call _sys()/_gpu()")

    def test_stats_still_works_when_the_gpu_block_has_never_been_sampled(self):
        with patch.object(server, "_gpu", side_effect=AssertionError("nvidia-smi must not run")):
            payload = self.stats()
        self.assertIsNone(payload["gpu"])
        self.assertIsNone(payload["gpu_sampled_at"])
        self.assertEqual(payload["queue"], 0)
        self.assertEqual(self.gpu_calls, 0)

    def test_gpu_sampled_at_reports_the_cached_sample_and_never_moves(self):
        """Q1: the VRAM/temperature tile must be able to show its own age — and a 2 Hz poll must not fake it."""
        self.assertIsNone(self.stats()["gpu_sampled_at"], "no cached block means no sample time")

        server._sys()                          # any refiller: /api/system, /health, /text/*
        sampled = server._sys_cache["at"]
        payload = self.stats()
        self.assertEqual(payload["gpu"], GPU)
        self.assertEqual(payload["gpu_sampled_at"], sampled)

        for _ in range(5):
            self.assertEqual(self.stats()["gpu_sampled_at"], sampled,
                             "/api/stats refreshed the GPU sample or moved its timestamp")
        self.assertEqual(self.gpu_calls, 1, "only the explicit fill may sample the GPU")

    # ---------------------------------------------------------------- 2. in flight
    def test_a_published_snapshot_is_reported_with_a_consistent_speed(self):
        self.add_job("done-1", speed=6.4)
        before = self.stats()

        server._publish_active(None, phase="transcribing", audio_s=120.0, done_s=20.0,
                               sampled_at=round(time.time(), 3), **Meta(t0=time.time() - 4.0).fields)
        payload = self.stats()
        active = payload["active"]

        self.assertEqual(set(active),
                         {"job_id", "source", "model", "task", "phase", "started_at", "audio_s",
                          "done_s", "elapsed_s", "speed", "sampled_at"})
        self.assertEqual(active["job_id"], "abc123")
        self.assertEqual(active["source"], "job")
        self.assertEqual(active["model"], "large-v3-turbo")
        self.assertEqual(active["task"], "transcribe")
        self.assertEqual(active["phase"], "transcribing")
        self.assertEqual(active["started_at"], "2026-10-27T12:00:00+00:00")
        self.assertEqual(active["audio_s"], 120.0)
        self.assertEqual(active["done_s"], 20.0)
        self.assertAlmostEqual(active["elapsed_s"], 4.0, delta=1.0)
        self.assertAlmostEqual(active["speed"], round(20.0 / active["elapsed_s"], 2), places=2)
        self.assertIsNotNone(active["sampled_at"])
        # the live reading changes nothing about the finished-jobs payload
        for key in ("jobs_today", "audio_s_today", "failed_today", "median_speed", "peak_speed",
                    "jobs_total", "series"):
            self.assertEqual(payload[key], before[key], key)

    def test_loading_has_no_fake_rate_and_no_audio_length_yet(self):
        server._in_flight(**Meta().fields)
        active = self.stats()["active"]
        self.assertEqual(active["phase"], "loading")
        self.assertIsNone(active["audio_s"])
        self.assertIsNone(active["speed"])          # done_s is 0 while the weights load
        self.assertEqual(active["done_s"], 0.0)

    def test_the_queue_key_counts_the_requests_waiting_for_the_gpu(self):
        server._waiting = 2
        self.assertEqual(self.stats()["queue"], 2)

    # ---------------------------------------------------------------- 3. _track
    def test_track_publishes_progress_and_clears_when_the_stream_ends(self):
        segs = [Seg(0.0, 1.0, " one"), Seg(1.0, 2.5, " two")]
        tracked = server._track(iter(segs), audio_s=2.5, **Meta().fields)

        first = next(tracked)
        self.assertIs(first, segs[0])              # passed through untouched, not copied or rewrapped
        active = server._active_public()
        self.assertEqual(active["phase"], "transcribing")
        self.assertEqual(active["audio_s"], 2.5)
        self.assertEqual(active["done_s"], 1.0)
        self.assertIsNotNone(active["sampled_at"])

        self.assertIs(next(tracked), segs[1])
        self.assertEqual(server._active_public()["done_s"], 2.5)

        self.assertRaises(StopIteration, next, tracked)
        self.assertIsNone(server._active, "a finished stream must leave no snapshot behind")

    def test_track_never_lets_done_s_go_backwards(self):
        tracked = server._track(iter([Seg(0.0, 3.0, " a"), Seg(3.0, 1.0, " b")]),
                                audio_s=3.0, **Meta().fields)
        next(tracked)
        next(tracked)                              # a segment that ends before the previous one
        self.assertEqual(server._active_public()["done_s"], 3.0)
        tracked.close()

    def test_track_clears_when_the_consumer_goes_away(self):
        tracked = server._track(iter([Seg(0.0, 1.0, " a")]), audio_s=1.0, **Meta().fields)
        next(tracked)
        self.assertIsNotNone(server._active)
        tracked.close()                            # a disconnect: the generator is closed, finally runs
        self.assertIsNone(server._active)

    def test_track_clears_when_the_model_raises(self):
        def boom():
            yield Seg(0.0, 1.0, " a")
            raise RuntimeError("ctranslate2 died")

        tracked = server._track(boom(), audio_s=1.0, **Meta().fields)
        next(tracked)
        self.assertRaises(RuntimeError, next, tracked)
        self.assertIsNone(server._active)

    # ---------------------------------------------------------------- 4. series window
    def test_the_series_window_is_thirty_finished_jobs_oldest_first(self):
        for i in range(35):                        # j0 is the oldest, inserted last below
            created = f"2026-10-27T10:{i:02d}:00+00:00"
            self.add_job(f"j{i}", speed=float(i), created_at=created)
        for i in range(35):
            self.add_job(f"x{i}", status="failed")              # failed jobs never enter the series

        series = self.stats()["series"]
        self.assertEqual(len(series), 30)
        speeds = [row["speed"] for row in series]
        self.assertEqual(speeds, sorted(speeds), "series must be oldest → newest")
        self.assertEqual(speeds[0], 5.0)                        # j5: the 30th newest done job
        self.assertEqual(speeds[-1], 34.0)                      # j34: the newest
        self.assertEqual(len({row["t"] for row in series}), 30)

    # ---------------------------------------------------------------- 5. auth unchanged
    def test_stats_still_needs_the_token(self):
        with patch.object(server, "WORKER_TOKEN", TOKEN):
            self.assertEqual(asyncio.run(self.asgi_get("/api/stats"))[0], 401)
            for headers in ({"X-Worker-Token": TOKEN}, {"Authorization": f"Bearer {TOKEN}"}):
                status, body = asyncio.run(self.asgi_get("/api/stats", headers))
                self.assertEqual(status, 200, headers)
                self.assertIn("active", json.loads(body))

    # ---------------------------------------------------------------- 6. access log
    @staticmethod
    def record(method, path, status, args=None):
        return logging.LogRecord(
            "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
            args if args is not None else ("127.0.0.1:5000", method, path, "1.1", status), None,
        )

    def test_the_filter_drops_only_successful_poll_reads(self):
        keep = server._QuietPolls()
        for method, path, status in (
            ("GET", "/api/stats", 200),            # 2 Hz: dropped, or it floods the log
            ("GET", "/api/system", 200),           # 1.5 s: dropped too
            ("GET", "/api/stats?limit=1", 200),    # the path is judged without its query string
        ):
            self.assertFalse(keep.filter(self.record(method, path, status)), f"{method} {path} {status}")
        for method, path, status in (
            ("GET", "/api/stats", 401),            # a wrong/missing token must still be visible
            ("GET", "/api/stats", 500),
            ("GET", "/api/system", 401),
            ("POST", "/api/stats", 200),           # only GET polls are noise
            ("GET", "/health", 200),
            ("GET", "/v1/models", 200),
            ("POST", "/api/jobs", 202),
            ("GET", "/api/jobs", 200),
        ):
            self.assertTrue(keep.filter(self.record(method, path, status)), f"{method} {path} {status}")

    def test_the_filter_ignores_a_changed_args_shape(self):
        keep = server._QuietPolls()
        self.assertTrue(keep.filter(self.record("GET", "/api/stats", 200, args=("only-one",))))
        # args=None is what a logger without parameters leaves behind: keep the line, never raise
        self.assertTrue(keep.filter(logging.LogRecord(
            "uvicorn.access", logging.INFO, __file__, 1, "a line without args", None, None)))
        self.assertTrue(keep.filter(self.record("GET", "/api/stats", 200,
                                                args=("client", "GET", "/api/stats", "1.1", "not-a-code"))))

    def test_installing_the_filter_is_idempotent(self):
        access = logging.getLogger("uvicorn.access")
        before = list(access.filters)
        self.addCleanup(lambda: [access.removeFilter(f) for f in access.filters if f not in before])
        server._quiet_poll_logs()
        server._quiet_poll_logs()
        installed = [f for f in access.filters if isinstance(f, server._QuietPolls)]
        self.assertEqual(len(installed), 1)


class InFlightWiringTest(ServerCase):
    """Both GPU paths must publish the snapshot and clear it — the tile is only honest if they do."""

    def setUp(self):
        super().setUp()

        self.load_gate = threading.Event()
        self.stream_gate = threading.Event()
        cache = GatedCache(self.load_gate, GatedWhisper(self.load_gate, self.stream_gate))
        p = patch.object(server, "CACHE", cache)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.stream_gate.set)       # never leave a worker thread waiting
        self.addCleanup(self.load_gate.set)

        self.path = os.path.join(self.root, "in.wav")
        with open(self.path, "wb") as fh:
            fh.write(b"RIFF")

    def assert_live_within_the_job(self, expected):
        """Read the snapshot mid-job: "loading" first, then real segment progress."""
        self.assertTrue(wait_for(lambda: (server._active or {}).get("phase") == "loading"),
                        "the loading phase was never published")
        loading = server._active_public()
        self.assertIsNone(loading["audio_s"])
        self.assertIsNone(loading["speed"])
        for key, value in expected.items():
            self.assertEqual(loading[key], value, key)

        self.load_gate.set()
        self.assertTrue(wait_for(lambda: (server._active or {}).get("done_s") == 1.0),
                        "the first finished segment was never published")
        live = server._active_public()
        self.assertEqual(live["phase"], "transcribing")
        self.assertEqual(live["audio_s"], 2.0)
        self.assertEqual(live["done_s"], 1.0)
        self.assertIsNotNone(live["sampled_at"])

    def test_the_dashboard_job_path_publishes_and_clears(self):
        with server._store_lock:
            server._jobs["job-1"] = {"id": "job-1", "filename": "in.wav", "status": "queued",
                                     "created_at": "2026-10-27T10:00:00+00:00", "speed": None}
            server._order.insert(0, "job-1")
        worker = threading.Thread(target=server._run, args=("job-1", self.path, "", "transcribe", "", ""))
        worker.start()
        try:
            self.assert_live_within_the_job({"source": "job", "job_id": "job-1",
                                             "model": server.DEFAULT_MODEL, "task": "transcribe"})
        finally:
            self.stream_gate.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(server._active, "a finished job must leave no live snapshot")
        self.assertEqual(server._jobs["job-1"]["status"], "done")
        self.assertEqual(server._jobs["job-1"]["segments"][1]["text"], "two")

    def test_the_openai_path_publishes_and_clears(self):
        result = {}
        worker = threading.Thread(
            target=lambda: result.update(r=server._infer("large-v3-turbo", self.path, "", "translate",
                                                         "", None, "job-api")))
        worker.start()
        try:
            self.assert_live_within_the_job({"source": "api", "job_id": "job-api",
                                             "model": "large-v3-turbo", "task": "translate"})
        finally:
            self.stream_gate.set()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(server._active)
        segments, info, elapsed, evicted = result["r"]
        self.assertEqual([s.text for s in segments], [" one", " two"])
        self.assertEqual(info.duration, 2.0)
        self.assertGreaterEqual(elapsed, 0)
        self.assertFalse(evicted)
        self.assertFalse(os.path.exists(self.path), "the upload is still removed")

    def test_a_finishing_job_does_not_wipe_the_next_jobs_loading_snapshot(self):
        """F1: ownership of `_active` moves when `_model_lock` is released, not when the job record is written.

        Job A leaves the lock, job B wakes and publishes `loading`, and only then does A write its record and
        run its `finally`. That clear must not blank B for the whole of B's model load — which is exactly the
        window the dashboard would draw as an idle GPU.
        """
        a_stream, b_load, b_stream = threading.Event(), threading.Event(), threading.Event()
        b_stream.set()                              # B is ready to finish as soon as it is loaded
        cache = QueueCache([
            (None, GatedWhisper(threading.Event(), a_stream)),
            (b_load, GatedWhisper(threading.Event(), b_stream)),
        ])
        patcher = patch.object(server, "CACHE", cache)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(a_stream.set)               # never leave a worker thread waiting
        self.addCleanup(b_load.set)

        paths = {}
        for job_id in ("A", "B"):
            add_job(job_id, status="queued", speed=None)
            paths[job_id] = os.path.join(self.root, f"{job_id}.wav")
            with open(paths[job_id], "wb") as fh:
                fh.write(b"RIFF")

        real_update = server._update_job            # captured before the patch below replaces the name
        seen = {}

        def update(job_id, **fields):
            # A's "done" write happens after it left the lock and before its `finally`: the F1 window.
            if job_id == "A" and fields.get("status") == "done" and "b_loading" not in seen:
                seen["b_loading"] = wait_for(lambda: (server._active or {}).get("job_id") == "B")
            return real_update(job_id, **fields)

        a = b = None
        with patch.object(server, "_update_job", update):
            a = threading.Thread(target=server._run, args=("A", paths["A"], "", "transcribe", "", ""))
            a.start()
            self.assertTrue(wait_for(lambda: server._active is not None), "A never published a snapshot")
            b = threading.Thread(target=server._run, args=("B", paths["B"], "", "transcribe", "", ""))
            b.start()
            self.assertTrue(wait_for(lambda: server._waiting == 1), "B never queued behind A")
            a_stream.set()                          # A finishes its segments, then leaves the lock
            a.join(10)
            self.assertTrue(seen.get("b_loading"), "B never published while A was finishing")
            self.assertFalse(a.is_alive())

            live = server._active_public()          # B is still loading: A's finally has already run
            self.assertIsNotNone(live, "the finishing job wiped the next job's snapshot (F1)")
            self.assertEqual(live["job_id"], "B")
            self.assertEqual(live["phase"], "loading")
            self.assertIsNone(live["audio_s"])

            b_load.set()
            b.join(10)
        self.assertFalse(b.is_alive())
        self.assertIsNone(server._active, "the last job must still leave no snapshot")
        self.assertEqual(server._jobs["A"]["status"], "done")
        self.assertEqual(server._jobs["B"]["status"], "done")
        self.assertEqual(server._jobs["B"]["segments"][1]["text"], "two")


if __name__ == "__main__":
    unittest.main()
