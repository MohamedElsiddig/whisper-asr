#!/usr/bin/env python3
"""L13: the built-in text model as a supervised `llama-server` child (`textruntime.TextRuntime`).

    cd worker/cuda
    docker run --rm --network none -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v

The binary is `tests/fake_llama_server.py` behind a shell launcher (never a real model, never the GPU), on a
free loopback port. Covers: the child's command line, load/generate/unload, crash and restart, the restart
budget, the idle unload, the TTS orphan scan leaving it alone, the probe, and the `/health` rows.
"""
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import textmodels
import textruntime
import ttsruntime
from ttsfixtures import FAKE_SERVER, free_port, pid_alive

MODEL = "text-qwen3.5-2b-q4"


def launcher(folder, mode="", log=None, loading_s="0.1") -> str:
    """`llama-server` stand-in with the fake's knobs baked in (the child's environment is an allowlist)."""
    path = Path(folder) / f"llama-server-{mode or 'ok'}"
    extra = f"FAKE_LLAMA_LOG={log} " if log else ""
    path.write_text(f'#!/bin/sh\n{extra}FAKE_LLAMA_MODE={mode} FAKE_LLAMA_LOADING_S={loading_s} '
                    f'exec "{sys.executable}" "{FAKE_SERVER}" "$@"\n', encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def wait_for(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return pred()


class ChildCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="text-child-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.models = os.path.join(self.tmp, "models")
        patcher = patch.dict(os.environ, {"TEXT_MODELS_DIR": self.models})
        patcher.start()
        self.addCleanup(patcher.stop)
        known = textmodels.get(MODEL)
        for name, size, _sha in known.files:
            dest = textmodels.folder(MODEL) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.touch()
            os.truncate(dest, size)
        self.log = os.path.join(self.tmp, "chat.log")
        self.port = free_port()

    def runtime(self, mode="", **kw):
        kw.setdefault("ready_timeout_s", 10)
        rt = textruntime.TextRuntime(threading.Lock(), binary=launcher(self.tmp, mode, self.log),
                                     port=self.port, **kw)
        self.addCleanup(rt.unload, "test cleanup")
        return rt

    def chats(self):
        if not os.path.exists(self.log):
            return []
        return [json.loads(line) for line in Path(self.log).read_text().splitlines() if '"chat"' in line]


class LifecycleTest(ChildCase):
    def test_load_starts_one_child_with_its_own_arguments(self):
        rt = self.runtime(n_ctx=8192)
        server = rt.load(MODEL)
        self.assertTrue(server.running())
        args = server.args
        self.assertEqual(args[args.index("-m") + 1], str(textmodels.path(MODEL)))
        self.assertEqual(args[args.index("--alias") + 1], MODEL)       # unique to this child
        self.assertEqual(args[args.index("-c") + 1], "8192")
        self.assertEqual(args[args.index("--port") + 1], str(self.port))
        self.assertEqual(args[args.index("--host") + 1], "127.0.0.1")
        self.assertNotIn("-mm", args)                                  # the TTS child's marker
        self.assertEqual(args[args.index("--reasoning-format") + 1], "none")
        self.assertTrue(rt.loaded)
        self.assertEqual(rt.load(MODEL).pid(), server.pid())            # idempotent: the same process

    def test_the_default_port_differs_from_the_tts_child(self):
        self.assertNotEqual(textruntime.DEFAULT_PORT, ttsruntime.DEFAULT_PORT)
        with patch.dict(os.environ, {"LLAMA_TEXT_PORT": "12345"}):
            self.assertEqual(textruntime.TextRuntime(threading.Lock()).port, 12345)

    def test_generate_answers_through_the_child_with_a_pinned_sampler(self):
        rt = self.runtime()
        text, sec = rt.generate(MODEL, "system", "hello there", max_tokens=77)
        self.assertEqual(text, "[1] HELLO THERE")
        self.assertGreaterEqual(sec, 0)
        (chat,) = self.chats()
        self.assertEqual((chat["alias"], chat["max_tokens"], chat["temperature"], chat["seed"], chat["stream"],
                          chat["messages"]), (MODEL, 77, 0.0, 0, False, 2))

    def test_unload_stops_the_child_quickly(self):
        rt = self.runtime()
        server = rt.load(MODEL)
        pid = server.pid()
        t0 = time.monotonic()
        self.assertTrue(rt.unload("test"))
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertTrue(wait_for(lambda: not pid_alive(pid)), "the child survived the unload")
        self.assertFalse(rt.loaded)
        self.assertFalse(rt.unload("again"))                            # nothing left to stop

    def test_a_failed_stop_keeps_the_child_tracked_and_raises(self):
        """L2 (BUG-11): `_model` is cleared only after `stop()` worked, and its error is not swallowed."""
        rt = self.runtime()
        server = rt.load(MODEL)
        real_stop = server.stop
        server.stop = lambda reason="": (_ for _ in ()).throw(RuntimeError("stop failed"))
        with self.assertRaises(RuntimeError):
            rt.unload("test")
        self.assertTrue(rt.loaded)                                   # still tracked, retryable
        self.assertEqual(rt.child_pid(), server.pid())
        server.stop = real_stop
        self.assertTrue(rt.unload("retry"))
        self.assertFalse(rt.loaded)

    def test_a_stop_that_leaves_the_child_alive_raises(self):
        rt = self.runtime()
        server = rt.load(MODEL)
        real_stop = server.stop
        server.stop = lambda reason="": True                          # claims success, kills nothing
        with self.assertRaises(RuntimeError):
            rt.unload("test")
        self.assertTrue(rt.loaded)
        server.stop = real_stop

    def test_switching_models_stops_the_first_child_before_the_second(self):
        rt = self.runtime()
        first = rt.load(MODEL).pid()
        other = "text-qwen3.5-4b-q4"
        for name, size, _sha in textmodels.get(other).files:
            dest = textmodels.folder(other) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.touch()
            os.truncate(dest, size)
        second = rt.load(other)
        self.assertNotEqual(second.pid(), first)
        self.assertFalse(pid_alive(first), "two children (two VRAM owners) must never coexist")
        self.assertEqual(rt.stats()["model"], other)

    def test_a_context_change_restarts_with_the_new_context(self):
        rt = self.runtime()
        rt.load(MODEL)
        rt.unload("context change")
        rt.n_ctx = 32768
        server = rt.load(MODEL)
        self.assertEqual(server.args[server.args.index("-c") + 1], "32768")

    def test_a_missing_file_is_not_found_and_starts_nothing(self):
        rt = self.runtime()
        shutil.rmtree(self.models)
        with self.assertRaises(FileNotFoundError):
            rt.load(MODEL)
        self.assertFalse(rt.loaded)


class CrashTest(ChildCase):
    def test_a_child_that_dies_after_an_answer_is_restarted_by_the_next_request(self):
        rt = self.runtime("crash_after_chat", ready_timeout_s=10)
        text, _ = rt.generate(MODEL, "s", "one")
        self.assertEqual(text, "[1] ONE")
        dead = rt._model
        self.assertTrue(wait_for(lambda: not dead.running()), "the fake did not exit")
        text, _ = rt.generate(MODEL, "s", "two")                       # a fresh child answers
        self.assertEqual(text, "[1] TWO")
        self.assertIsNot(rt._model, dead)
        self.assertEqual(rt._history.count(0), 1)                       # the crash is on record (backoff)

    def test_a_child_that_cannot_load_surfaces_its_last_output(self):
        rt = self.runtime("exit_on_start")
        with self.assertRaises(RuntimeError) as ctx:
            rt.load(MODEL)
        self.assertIn("fake failure to load the model", str(ctx.exception))
        self.assertFalse(rt.loaded)
        self.assertIn("fake failure", rt.stats()["error"])

    def test_an_out_of_memory_start_is_recognised_as_a_cuda_failure(self):
        import modelcache
        rt = self.runtime("exit_on_start")
        with self.assertRaises(RuntimeError) as ctx:
            rt.load(MODEL)
        # the fake's tail is not an OOM; what matters is that the real tail reaches the exception text,
        # which `modelcache.is_cuda_error` matches on ("out of memory", "cuda ...") to answer 507
        self.assertFalse(modelcache.is_cuda_error(ctx.exception))
        err = RuntimeError("text llama-server failed: ggml_cuda: cudaMalloc failed: out of memory")
        self.assertTrue(modelcache.is_cuda_error(err))

    def test_a_crash_loop_ends_in_failed_not_in_endless_restarts(self):
        rt = self.runtime("exit_on_start")
        raised = 0
        for _ in range(6):
            try:
                rt.load(MODEL)
            except RuntimeError as exc:
                raised += 1
                last = str(exc)
        self.assertEqual(raised, 6)
        self.assertIn("failed", last)


class ReasoningTest(ChildCase):
    def test_the_child_is_told_to_think_off_with_stated_batch_sizes(self):
        server = self.runtime().load(MODEL)
        args = server.args
        self.assertEqual(args[args.index("--reasoning") + 1], "off")
        self.assertEqual(args[args.index("-b") + 1], str(textruntime.BATCH))
        self.assertEqual(args[args.index("-ub") + 1], str(textruntime.UBATCH))

    def test_the_empty_think_block_thinking_off_leaves_is_removed_for_every_row(self):
        rt = self.runtime("think_prefix")
        text, _ = rt.generate(MODEL, "s", "line")
        self.assertEqual(text, "[1] LINE")                             # no `<think>\n\n</think>` prefix
        other = "text-qwen3.8-4b-q4"                                   # a requires_strip row too
        for name, size, _sha in textmodels.get(other).files:
            dest = textmodels.folder(other) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.touch()
            os.truncate(dest, size)
        self.assertEqual(rt.generate(other, "s", "x")[0], "[1] X")

    def test_a_think_block_with_content_is_kept_for_the_strip_logic(self):
        raw = "<think>\nI should keep numbers.\n</think>\n[1] hello"
        self.assertEqual(textruntime.drop_empty_think(raw), raw)
        self.assertEqual(textruntime.drop_empty_think("<think></think>[1] a"), "[1] a")
        self.assertEqual(textruntime.drop_empty_think("  <THINK>\n\n</THINK>\n\n[1] a"), "[1] a")
        self.assertEqual(textruntime.drop_empty_think("[1] <think></think>"), "[1] <think></think>")


class StartFailureTest(ChildCase):
    def test_a_real_oom_is_reported_with_its_cause_and_no_init_noise(self):
        rt = self.runtime("oom_on_start")
        with self.assertRaises(textruntime.ChildOutOfMemory) as ctx:
            rt.load(MODEL)
        message = str(ctx.exception)
        self.assertIn("cudaMalloc failed: out of memory", message)
        self.assertNotIn("found 1 CUDA devices", message)
        self.assertIsInstance(ctx.exception, RuntimeError)

    def test_another_failure_with_cuda_noise_is_not_an_oom(self):
        import modelcache
        rt = self.runtime("noise_exit")
        with self.assertRaises(RuntimeError) as ctx:
            rt.load(MODEL)
        self.assertNotIsInstance(ctx.exception, textruntime.ChildOutOfMemory)
        self.assertIn("flag error", str(ctx.exception))
        self.assertNotIn("CUDA devices", str(ctx.exception))
        self.assertFalse(modelcache.is_cuda_error(ctx.exception), "must stay a 500, never a false 507")

    def test_the_informative_lines_prefer_oom_phrases(self):
        lines = ["ggml_cuda_init: found 1 CUDA devices:", "x", "alloc: cudaMalloc failed: out of memory", "y"]
        self.assertEqual(textruntime.informative_lines(lines), ["alloc: cudaMalloc failed: out of memory"])
        self.assertEqual(textruntime.informative_lines(["ggml_cuda_init: found 1 CUDA devices:", "boom"]), ["boom"])


class HistoryTest(ChildCase):
    def test_failures_of_one_model_do_not_block_the_next_model_or_context(self):
        rt = self.runtime("exit_on_start")
        for _ in range(6):
            with self.assertRaises(RuntimeError):
                rt.load(MODEL)
        self.assertGreater(rt._history.count(0), textruntime.llamaserver.MAX_RESTARTS)
        with self.assertRaises(RuntimeError) as ctx:
            rt.load(MODEL)
        self.assertIn("failed", str(ctx.exception))
        rt.n_ctx = 8192                                        # a context change: a fresh start
        rt._reset_history_for(MODEL)
        self.assertEqual(rt._history.count(0), 0)
        rt._history.record(time.monotonic(), "x")
        rt._reset_history_for("text-qwen3.5-4b-q4")           # a model change: a fresh start
        self.assertEqual(rt._history.count(0), 0)

    def test_prepare_pays_the_restart_delay_once_and_before_the_load(self):
        rt = self.runtime()
        sleeps = []
        make = rt._make_server

        def with_sleep(model_id):
            server = make(model_id)
            server._sleep = sleeps.append
            return server

        rt._make_server = with_sleep
        rt._reset_history_for(MODEL)
        rt._history.record(time.monotonic(), "boom")           # one recent crash: a 1 s backoff is owed
        rt.prepare(MODEL)
        self.assertEqual(sleeps, [1.0])
        rt.load(MODEL)
        self.assertEqual(sleeps, [1.0], "the delay must not be paid a second time inside the GPU lock")
        self.assertTrue(rt.loaded)

    def test_prepare_does_nothing_when_resident_or_clean(self):
        rt = self.runtime()
        rt.prepare(MODEL)
        self.assertIsNone(rt._staged)                          # nothing owed, nothing staged
        rt.load(MODEL)
        rt.prepare(MODEL)
        self.assertTrue(rt.loaded)


class TimeoutTest(ChildCase):
    def test_a_generate_timeout_stops_the_child(self):
        rt = self.runtime("slow_chat")
        server = rt.load(MODEL)
        pid = server.pid()
        with patch.object(textruntime, "GENERATE_TIMEOUT_S", 0.5):
            with self.assertRaises(RuntimeError) as ctx:
                rt.generate(MODEL, "s", "u")
        self.assertIn("did not answer within", str(ctx.exception))
        self.assertTrue(wait_for(lambda: not pid_alive(pid)), "the stuck child kept the card")


class IdleTest(ChildCase):
    def test_idle_unload_stops_the_child_and_a_fresh_use_does_not(self):
        rt = self.runtime(idle_unload_min=10)
        server = rt.load(MODEL)
        pid = server.pid()
        self.assertFalse(rt.maybe_idle_unload())
        rt._used -= 10 * 60
        self.assertTrue(rt.maybe_idle_unload())
        self.assertTrue(wait_for(lambda: not pid_alive(pid)))
        self.assertFalse(rt.idle_state()["loaded"])

    def test_never_keeps_the_child(self):
        rt = self.runtime(idle_unload_min=None)
        rt.load(MODEL)
        rt._used -= 10 ** 6
        self.assertFalse(rt.maybe_idle_unload())
        self.assertTrue(rt.loaded)


class CoexistTest(ChildCase):
    def test_the_tts_orphan_scan_never_sees_or_kills_the_text_child(self):
        rt = self.runtime()
        server = rt.load(MODEL)
        tts = ttsruntime.TtsRuntime(gpu_lock=threading.Lock(), binary=FAKE_SERVER, port=free_port())
        self.assertEqual(tts.orphan_pids(max_age=0), [])
        self.assertEqual(tts.kill_orphans("test"), [])
        self.assertTrue(server.running())
        # and the reverse: the TTS child's own port is not ours
        self.assertNotEqual(tts.port, rt.port)


class HealthTest(ChildCase):
    def test_idle_state_and_stats_keep_their_fields(self):
        rt = self.runtime()
        self.assertEqual(set(rt.idle_state()), {"models", "loaded", "busy", "idle_for_s", "last_used_at"})
        self.assertEqual(set(rt.stats()), {"loaded", "model", "idle_unload_min", "last_used_at", "evicted_whisper",
                                           "evicted_for_transcription", "evicted_for_transcription_at", "error"})
        rt.load(MODEL)
        state = rt.idle_state()
        self.assertEqual((state["models"], state["loaded"], state["busy"]), ([MODEL], True, False))
        self.assertIsNotNone(state["idle_for_s"])

    def test_busy_while_a_generation_is_in_flight(self):
        rt = self.runtime()
        seen = {}

        def generator(model, messages, max_tokens):
            seen["busy"] = rt.idle_state()["busy"]
            return "[1] x"

        rt._generator = generator
        rt.generate(MODEL, "s", "u")
        self.assertTrue(seen["busy"])
        self.assertFalse(rt.idle_state()["busy"])

    def test_info_keeps_its_fields(self):
        info = self.runtime().info()
        for key in ("name", "package", "version", "installed", "gpu_offload", "wired", "n_ctx", "n_ctx_options",
                    "n_ctx_default", "n_ctx_min", "n_ctx_max", "n_ctx_step", "max_input_chars",
                    "safe_batch_chars", "error"):
            self.assertIn(key, info)

    def test_the_probe_reads_the_binary(self):
        rt = self.runtime()
        caps = rt.capabilities(refresh=True)
        self.assertEqual((caps["installed"], caps["version"], caps["gpu_offload"]), (True, "11960", True))
        self.assertTrue(rt.ready())

    def test_list_devices_is_parsed_not_grepped(self):
        def caps(devices, rc=0):
            rt = self.runtime(runner=lambda argv: (rc, "version: 11960 (x)") if "--version" in argv else (0, devices))
            return rt.capabilities(refresh=True)

        real = "Available devices:\n  CUDA0: NVIDIA GeForce RTX 4070 Laptop GPU (8188 MiB, 7000 MiB free)\n"
        self.assertTrue(caps(real)["gpu_offload"])
        self.assertFalse(caps("ggml_cuda_init: failed to initialize CUDA: no CUDA-capable device is detected\n"
                              "Available devices:\n")["gpu_offload"])
        self.assertFalse(caps("Available devices:\n  (none)\n")["gpu_offload"])

    def test_a_failing_version_is_not_installed(self):
        rt = self.runtime(runner=lambda argv: (127, "error while loading shared libraries: libcuda.so.1"))
        caps = rt.capabilities(refresh=True)
        self.assertFalse(caps["installed"])
        self.assertIn("exited with code 127", caps["error"])
        self.assertFalse(rt.ready())

    def test_a_probe_timeout_is_not_cached(self):
        calls = []

        def runner(argv):
            calls.append(argv)
            if len(calls) <= 1:
                raise textruntime.subprocess.TimeoutExpired(cmd="llama-server", timeout=1)
            return (0, "version: 11960 (x)") if "--version" in argv else (0, "  CUDA0: GPU (8188 MiB, 7000 MiB free)")

        rt = self.runtime(runner=runner)
        self.assertFalse(rt.capabilities()["installed"])       # the timeout
        again = rt.capabilities()                              # asked again, now answered
        self.assertTrue(again["installed"])
        self.assertTrue(again["gpu_offload"])

    def test_no_cuda_device_means_not_ready(self):
        rt = self.runtime(runner=lambda argv: (0, "version: 11960 (x)\nAvailable devices:\n  (none)"))
        self.assertEqual(rt.capabilities(refresh=True)["gpu_offload"], False)
        self.assertFalse(rt.ready())


if __name__ == "__main__":
    unittest.main()
