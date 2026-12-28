#!/usr/bin/env python3
"""Idle unload per kind (MI, design #64n–p): `idletimers`, the runtimes' timers, `/config`, `/health` → `idle`
and `/tts/unload?if_idle=1`. No GPU, no network, no real `llama-server`.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest tests.test_idle_timers -v      # or: discover -s tests

Owner Q1 = A (2026-10-31): "never" only switches the idle timer off; memory pressure still unloads an idle model.
Time is a fake clock wherever a timer is checked, so nothing here sleeps for minutes.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import idletimers
import modelcache
import models
import server
import textruntime
import ttsmodels
import ttsruntime
from test_server import SMALL, FakeRequest, FakeWhisper, Upload, make_model

WORKER_DIR = str(Path(__file__).resolve().parent.parent)
NOT_A_BINARY = "/nonexistent/idle-test-llama-server"     # no TTS binary: also keeps the orphan scan inert


class Clock:
    """A monotonic stand-in the test moves by hand."""

    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeChild:
    """Just what `TtsRuntime` asks of a running `LlamaServer`."""

    def __init__(self):
        self.stopped = False

    def running(self):
        return not self.stopped

    def stop(self, reason):
        was = not self.stopped
        self.stopped = True
        return was

    def pid(self):
        return None

    def note_crash(self):
        pass


def cache_with(clock, idle=5.0, loaded=("large-v3-turbo",), free_mb=20000):
    cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=2, idle_unload_min=idle,
                                  loader=lambda path: FakeWhisper(path), free_mb=lambda: free_mb)
    cache._clock = clock
    for mid in loaded:
        cache.acquire(mid)
    return cache


def text_runtime_with(clock, idle=5.0):
    rt = textruntime.TextRuntime(threading.Lock(), idle_unload_min=idle, loader=lambda mid: object(),
                                 generator=lambda model, messages, max_tokens: "[1] ok")
    rt._clock = clock
    return rt


def load_text(rt, model_id=None):
    """Make `rt` hold a model without touching the registry's files."""
    model_id = model_id or textruntime.textmodels.default_id()
    with rt._meta:
        rt._model, rt._model_id = object(), model_id
        rt._stamp()
    return model_id


def tts_runtime_with(clock, idle=30.0):
    rt = ttsruntime.TtsRuntime(threading.Lock(), idle_unload_min=idle, binary=NOT_A_BINARY, port=1)
    rt._clock = clock
    return rt


def start_child(rt):
    child = FakeChild()
    with rt._meta:
        rt._server, rt._model_id = child, ttsmodels.DEFAULT_ID
        rt._stamp()
    return child


# ====================================================================== pure: idletimers


class ParseTest(unittest.TestCase):
    def test_idle_value_accepts_whole_minutes_and_never(self):
        self.assertEqual(idletimers.parse_idle(1), 1)
        self.assertEqual(idletimers.parse_idle(1440), 1440)
        self.assertIsNone(idletimers.parse_idle("never"))

    def test_idle_value_refuses_bools_floats_zero_null_and_out_of_range(self):
        for bad in (True, False, 5.0, 2.5, 0, -1, 1441, None, "5", "Never", "", [], {}, float("inf"),
                    float("nan")):
            with self.subTest(value=bad), self.assertRaises(idletimers.InvalidIdle):
                idletimers.parse_idle(bad, "text_idle_unload_min")

    def test_floor_is_an_integer_from_0(self):
        self.assertEqual(idletimers.parse_floor(0), 0)
        self.assertEqual(idletimers.parse_floor(3), 3)
        for bad in (True, 3.0, -1, 1441, None, "never"):
            with self.subTest(value=bad), self.assertRaises(idletimers.InvalidIdle):
                idletimers.parse_floor(bad)

    def test_legacy_keeps_its_old_range_including_0_and_fractions_but_no_never(self):
        self.assertEqual(idletimers.parse_legacy(0), 0)
        self.assertEqual(idletimers.parse_legacy(2.5), 2.5)
        self.assertEqual(idletimers.parse_legacy(1440), 1440)
        for bad in (True, -1, 1441, None, "never", "5", float("inf"), float("nan")):
            with self.subTest(value=bad), self.assertRaises(idletimers.InvalidIdle):
                idletimers.parse_legacy(bad)

    def test_parse_config_is_all_or_nothing_and_names_the_bad_field(self):
        with self.assertRaises(idletimers.InvalidIdle) as ctx:
            idletimers.parse_config({"whisper_idle_unload_min": 10, "text_idle_unload_min": 0})
        self.assertEqual(ctx.exception.payload(),
                         {"error": "invalid_idle", "field": "text_idle_unload_min",
                          "detail": ctx.exception.detail})

    def test_parse_config_needs_a_known_key_and_an_object(self):
        for body in ({}, {"foo": 1}, None, [], "never"):
            with self.subTest(body=body), self.assertRaises(idletimers.InvalidIdle) as ctx:
                idletimers.parse_config(body)
            self.assertNotIn("field", ctx.exception.payload())
            self.assertIn("expected", ctx.exception.detail)

    def test_parse_config_ignores_unknown_keys_and_refuses_both_whisper_forms(self):
        changes, floor, ignored = idletimers.parse_config({"tts_idle_unload_min": "never", "foo": 1,
                                                           "whisper_floor_min": 3})
        self.assertEqual((changes, floor, ignored), ({"tts": None}, 3, ["foo"]))
        with self.assertRaises(idletimers.InvalidIdle) as ctx:
            idletimers.parse_config({"idle_unload_min": 5, "whisper_idle_unload_min": 5})
        self.assertEqual(ctx.exception.field, "idle_unload_min")

    def test_a_kind_not_on_this_worker_refuses_its_key_but_runtime_missing_keeps_it(self):
        with self.assertRaises(idletimers.InvalidIdle) as ctx:
            idletimers.parse_config({"tts_idle_unload_min": 30}, unsupported={"tts": "not_on_this_worker"})
        self.assertEqual((ctx.exception.field, ctx.exception.detail), ("tts_idle_unload_min", "not_on_this_worker"))
        changes, _f, _i = idletimers.parse_config({"tts_idle_unload_min": 30}, unsupported={"tts": "runtime_missing"})
        self.assertEqual(changes, {"tts": 30})

    def test_effective_is_max_of_floor_and_setting_and_never_ignores_the_floor(self):
        self.assertEqual(idletimers.effective(5, 0), 5)
        self.assertEqual(idletimers.effective(1, 3), 3)
        self.assertEqual(idletimers.effective(10, 3), 10)
        self.assertEqual(idletimers.effective(0, 3), 3)           # legacy 0 + Live floor: kept warm
        self.assertIsNone(idletimers.effective(None, 3))


class EnvDefaultsTest(unittest.TestCase):
    def test_code_defaults_are_5_5_30(self):
        self.assertEqual({k: idletimers.env_default(k, {}) for k in idletimers.KINDS},
                         {"whisper": 5, "text": 5, "tts": 30})

    def test_env_values_and_the_old_never_rule_for_text_and_tts(self):
        env = {"WHISPER_IDLE_UNLOAD_MIN": "0", "TEXT_IDLE_UNLOAD_MIN": "0", "TTS_IDLE_UNLOAD_MIN": "-1"}
        self.assertEqual(idletimers.env_default("whisper", env), 0)       # legacy: unload after every request
        self.assertIsNone(idletimers.env_default("text", env))           # <= 0 was "never" in the runtimes
        self.assertIsNone(idletimers.env_default("tts", env))

    def test_garbage_env_falls_back_to_the_code_default(self):
        env = {"WHISPER_IDLE_UNLOAD_MIN": "soon", "TEXT_IDLE_UNLOAD_MIN": "99999", "TTS_IDLE_UNLOAD_MIN": "inf"}
        self.assertEqual([idletimers.env_default(k, env) for k in idletimers.KINDS], [5, 5, 30])


class PersistenceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="idle-data-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.path = os.path.join(self.dir, idletimers.FILE_NAME)

    def test_nothing_saved_is_saved_false_and_the_defaults(self):
        s = idletimers.IdleSettings(self.dir, env={}).load()
        self.assertFalse(s.saved)
        self.assertEqual([s.value(k) for k in idletimers.KINDS], [5, 5, 30])

    def test_save_is_atomic_json_and_only_the_kinds_that_were_set(self):
        s = idletimers.IdleSettings(self.dir, env={}).load()
        s.save({"text": None})
        s.save({"whisper": 60})
        doc = json.loads(Path(self.path).read_text())
        self.assertEqual(doc, {"version": 1, "whisper": 60, "text": "never"})
        self.assertEqual([p.name for p in Path(self.dir).iterdir()], [idletimers.FILE_NAME])   # no temp left
        again = idletimers.IdleSettings(self.dir, env={}).load()
        self.assertTrue(again.saved)
        self.assertEqual([again.value(k) for k in idletimers.KINDS], [60, None, 30])   # tts still the default

    def test_the_saved_file_is_0644_like_the_rest_of_data(self):
        s = idletimers.IdleSettings(self.dir, env={}).load()
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        s.save({"tts": 10})
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o644)       # mkstemp alone would give 0600

    def test_saved_beats_env_and_the_default_still_reports_env(self):
        idletimers.IdleSettings(self.dir, env={}).save({"text": 60})
        s = idletimers.IdleSettings(self.dir, env={"TEXT_IDLE_UNLOAD_MIN": "7"}).load()
        self.assertEqual((s.value("text"), s.defaults["text"]), (60, 7))

    def test_a_corrupt_file_is_logged_and_read_as_nothing_saved(self):
        for content in ("{not json", "[1, 2]", "", "\x00\x01"):
            with self.subTest(content=content):
                Path(self.path).write_text(content)
                with self.assertLogs("asr-api.idle", "WARNING"):
                    s = idletimers.IdleSettings(self.dir, env={}).load()
                self.assertFalse(s.saved)
                self.assertEqual(s.value("whisper"), 5)

    def test_one_bad_value_falls_back_to_that_kinds_default(self):
        Path(self.path).write_text(json.dumps({"version": 1, "whisper": "never", "text": 0, "tts": True}))
        with self.assertLogs("asr-api.idle", "WARNING"):
            s = idletimers.IdleSettings(self.dir, env={}).load()
        self.assertTrue(s.saved)
        self.assertEqual([s.value(k) for k in idletimers.KINDS], [None, 5, 30])

    def test_a_legacy_whisper_value_round_trips(self):
        s = idletimers.IdleSettings(self.dir, env={})
        s.save({"whisper": 0})
        s.save({"tts": 15})
        s2 = idletimers.IdleSettings(self.dir, env={}).load()
        self.assertEqual((s2.value("whisper"), s2.value("tts")), (0, 15))
        s.save({"whisper": 2.5})
        self.assertEqual(idletimers.IdleSettings(self.dir, env={}).load().value("whisper"), 2.5)

    def test_a_failed_write_raises_not_saved_and_changes_nothing(self):
        s = idletimers.IdleSettings(self.dir, env={})
        s.save({"text": 10})
        with patch.object(idletimers.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(idletimers.NotSaved):
                s.save({"text": 20})
        self.assertEqual(s.value("text"), 10)
        self.assertEqual(json.loads(Path(self.path).read_text())["text"], 10)
        self.assertEqual([p.name for p in Path(self.dir).iterdir()], [idletimers.FILE_NAME])   # temp removed

    def test_the_saved_file_is_read_by_a_new_worker_process_before_the_runtimes_exist(self):
        """A real second process: `import server` with this DATA_DIR builds the runtimes from the file."""
        Path(self.path).write_text(json.dumps({"version": 1, "whisper": "never", "text": 60, "tts": 2}))
        code = ("import json, server; print(json.dumps([server.CACHE.idle_unload_min, "
                "server.TEXT_RUNTIME.idle_unload_min, server.TTS_RUNTIME.idle_unload_min, server.IDLE.saved]))")
        env = dict(os.environ, DATA_DIR=self.dir, WHISPER_PRELOAD="0", TTS_IDLE_UNLOAD_MIN="45")
        out = subprocess.run([sys.executable, "-c", code], cwd=WORKER_DIR, env=env, capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        self.assertEqual(json.loads(out.stdout.strip().splitlines()[-1]), [None, 60, 2, True])


class KindViewTest(unittest.TestCase):
    def view(self, **kw):
        base = dict(supported=True, reason=None, minutes=5, default=5, loaded=True, busy=False,
                    models=["m"], vram_mb=2200, last_used_at="2026-10-31T10:00:00Z", idle_for_s=61.4,
                    effective_min=5)
        base.update(kw)
        return idletimers.kind_view(**base)

    def test_countdown_is_relative_whole_seconds(self):
        row = self.view()
        self.assertEqual((row["idle_for_s"], row["unloads_in_s"]), (61, 239))

    def test_countdown_is_null_when_busy_never_or_not_loaded_and_0_when_due(self):
        self.assertIsNone(self.view(busy=True)["unloads_in_s"])
        self.assertIsNone(self.view(minutes=None, effective_min=None)["unloads_in_s"])
        row = self.view(loaded=False)
        self.assertEqual((row["unloads_in_s"], row["idle_for_s"], row["vram_mb"], row["last_used_at"]),
                         (None, None, None, None))
        self.assertEqual(self.view(idle_for_s=9999)["unloads_in_s"], 0)

    def test_never_is_a_string_and_the_floor_is_whisper_only(self):
        row = self.view(minutes=None, default=None, effective_min=None)
        self.assertEqual((row["minutes"], row["default"]), ("never", "never"))
        self.assertNotIn("floor", row)
        self.assertEqual(self.view(floor=3)["floor"], 3)
        json.dumps(row, allow_nan=False)


# ====================================================================== runtimes


class WhisperTimerTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="idle-models-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for p in (patch.object(models, "MODELS_ROOT", self.root), patch.object(models, "KNOWN", dict(SMALL))):
            p.start()
            self.addCleanup(p.stop)
        make_model(self.root, "large-v3-turbo", SMALL)
        make_model(self.root, "large-v3-turbo-ar", SMALL)
        self.clock = Clock()

    def test_never_keeps_the_model_however_long_it_is_idle(self):
        cache = cache_with(self.clock, idle=None)
        self.clock.advance(10 * 24 * 3600)
        self.assertEqual(cache.maybe_idle_unload(), [])
        self.assertTrue(cache.is_loaded("large-v3-turbo"))
        self.assertIsNone(cache.stats()["idle_unload_min"])         # legacy key: null, not inf

    def test_never_does_not_protect_from_memory_pressure(self):
        """Owner Q1 = A: the VRAM pre-flight still drops an idle model when another needs the room."""
        free = {"mb": 0}
        cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=2, idle_unload_min=None,
                                      loader=lambda path: FakeWhisper(path), free_mb=lambda: free["mb"] or 99999)
        cache.acquire("large-v3-turbo")
        free["mb"] = 10                                             # now the card is full
        orig = cache.unload

        def unload(mid=None, reason=""):
            free["mb"] = 0                                          # dropping it frees the card
            return orig(mid, reason)

        cache.unload = unload
        cache.acquire("large-v3-turbo-ar")
        self.assertEqual(cache.loaded_ids(), ["large-v3-turbo-ar"])

    def test_a_timer_counts_and_a_new_value_applies_without_resetting_the_clock(self):
        cache = cache_with(self.clock, idle=60)
        self.clock.advance(6 * 60)
        self.assertEqual(cache.maybe_idle_unload(), [])
        cache.set_idle_minutes(5)                                   # lower it: already 6 min idle → due now
        self.assertEqual(cache.maybe_idle_unload(), ["large-v3-turbo"])

    def test_the_floor_holds_the_model_and_is_cleared_by_0(self):
        cache = cache_with(self.clock, idle=1)
        cache.set_floor(3)
        self.assertEqual(cache.effective_idle_min(), 3)
        self.clock.advance(2 * 60)
        self.assertEqual(cache.maybe_idle_unload(), [])
        cache.set_floor(0)
        self.assertEqual(cache.maybe_idle_unload(), ["large-v3-turbo"])

    def test_the_floor_has_no_effect_on_never(self):
        cache = cache_with(self.clock, idle=None)
        cache.set_floor(3)
        self.assertIsNone(cache.effective_idle_min())

    def test_a_held_lock_skips_the_unload(self):
        cache = cache_with(self.clock, idle=5)
        self.clock.advance(10 * 60)
        with cache.gpu:
            self.assertEqual(cache.maybe_idle_unload(), [])
        self.assertEqual(cache.maybe_idle_unload(), ["large-v3-turbo"])

    def test_touch_restarts_the_idle_time_at_the_end_of_a_request(self):
        cache = cache_with(self.clock, idle=5)
        self.clock.advance(20 * 60)                                 # a 20-minute file is being transcribed
        cache.touch("large-v3-turbo")                               # … and just finished
        self.assertEqual(cache.maybe_idle_unload(), [])
        self.assertEqual(round(cache.idle_state()["idle_for_s"]), 0)
        cache.touch("large-v3-turbo-ar")                                     # not resident: ignored
        self.assertEqual(cache.loaded_ids(), ["large-v3-turbo"])

    def test_idle_state_reports_the_models_vram_and_the_most_recent_use(self):
        cache = cache_with(self.clock, idle=5, loaded=("large-v3-turbo", "large-v3-turbo-ar"))
        self.clock.advance(30)
        cache.touch("large-v3-turbo-ar")
        self.clock.advance(31)
        st = cache.idle_state()
        self.assertEqual(st["models"], ["large-v3-turbo", "large-v3-turbo-ar"])
        self.assertEqual(round(st["idle_for_s"]), 31)
        self.assertEqual(st["vram_mb"], cache.need_mb("large-v3-turbo") + cache.need_mb("large-v3-turbo-ar"))
        self.assertRegex(st["last_used_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class TextTimerTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def test_never_keeps_it_and_a_timer_unloads_it(self):
        rt = text_runtime_with(self.clock, idle=None)
        load_text(rt)
        self.clock.advance(10 * 24 * 3600)
        self.assertFalse(rt.maybe_idle_unload())
        rt.set_idle_minutes(5)                                      # clock not reset: due at once
        self.assertTrue(rt.maybe_idle_unload())
        self.assertIsNone(text_runtime_with(self.clock, idle=0).idle_unload_min)   # old rule: <= 0 is never

    def test_a_held_gpu_lock_skips_the_unload(self):
        rt = text_runtime_with(self.clock, idle=5)
        load_text(rt)
        self.clock.advance(6 * 60)
        with rt.gpu:
            self.assertFalse(rt.maybe_idle_unload())
        self.assertTrue(rt.maybe_idle_unload())

    def test_a_generation_stamps_its_end_and_is_busy_while_it_runs(self):
        seen = {}
        rt = text_runtime_with(self.clock, idle=5)
        model_id = load_text(rt)

        def generator(model, messages, max_tokens):
            seen["busy"] = rt.idle_state()["busy"]
            self.clock.advance(10 * 60)                             # a long batch
            return "[1] ok"

        rt._generator = generator
        rt.generate(model_id, "s", "u")
        self.assertTrue(seen["busy"])
        st = rt.idle_state()
        self.assertEqual((st["busy"], round(st["idle_for_s"]), st["models"]), (False, 0, [model_id]))
        self.assertFalse(rt.maybe_idle_unload())
        rt.set_idle_minutes(None)
        self.assertIsNone(rt.stats()["idle_unload_min"])            # legacy key: null for never, not inf


class TtsTimerTest(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()

    def test_never_keeps_the_child_but_pressure_still_stops_an_idle_one(self):
        rt = tts_runtime_with(self.clock, idle=None)
        child = start_child(rt)
        self.clock.advance(10 * 24 * 3600)
        self.assertFalse(rt.maybe_idle_unload())
        self.assertFalse(child.stopped)
        self.assertTrue(rt.evict_if_idle("whisper needs the card"))    # Q1 = A
        self.assertTrue(child.stopped)

    def test_a_speaking_slot_is_never_stopped_by_the_timer_or_pressure(self):
        rt = tts_runtime_with(self.clock, idle=30)
        child = start_child(rt)
        self.clock.advance(31 * 60)
        with rt._speak:
            self.assertFalse(rt.maybe_idle_unload())
            self.assertFalse(rt.evict_if_idle("pressure"))
            self.assertIsNone(rt.unload_if_idle("if_idle"))
            self.assertTrue(rt.idle_state()["busy"])
        self.assertFalse(child.stopped)
        self.assertTrue(rt.maybe_idle_unload())

    def test_the_end_of_a_sentence_restarts_the_idle_time(self):
        rt = tts_runtime_with(self.clock, idle=30)
        start_child(rt)
        rt._speak.acquire()
        rt.speaking = True
        self.clock.advance(40 * 60)                                 # a long sentence
        with rt._meta:
            rt._stamp()                                             # what `speak()`'s done() does
        rt.speaking = False
        rt._speak.release()
        self.assertFalse(rt.maybe_idle_unload())
        self.assertEqual(round(rt.idle_state()["idle_for_s"]), 0)

    def test_env_construction_and_never(self):
        with patch.dict(os.environ, {"TTS_IDLE_UNLOAD_MIN": "0"}):
            self.assertIsNone(ttsruntime.TtsRuntime(threading.Lock(), binary=NOT_A_BINARY).idle_unload_min)
        self.assertIsNone(ttsruntime.TtsRuntime(threading.Lock(), idle_unload_min=None,
                                                binary=NOT_A_BINARY).idle_unload_min)
        rt = tts_runtime_with(self.clock, idle=30)
        rt.set_idle_minutes(None)
        self.assertIsNone(rt.stats()["idle_unload_min"])


# ====================================================================== routes


class RouteTest(unittest.TestCase):
    """`/config`, `/health` → `idle`, `/tts/unload?if_idle=1` against real runtimes with fake clocks."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="idle-route-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.data)
        self.clock = Clock()
        self.idle = idletimers.IdleSettings(self.data, env={})
        make_model(self.root, "large-v3-turbo", SMALL)
        self.patches = [
            patch.object(models, "MODELS_ROOT", self.root),
            patch.object(models, "KNOWN", dict(SMALL)),
            patch.object(server, "WORKER_TOKEN", ""),
            patch.object(server, "IDLE", self.idle),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.cache = cache_with(self.clock, idle=5, loaded=())
        self.text = text_runtime_with(self.clock, idle=5)
        self.tts = tts_runtime_with(self.clock, idle=30)
        for name, obj in (("CACHE", self.cache), ("TEXT_RUNTIME", self.text), ("TTS_RUNTIME", self.tts)):
            p = patch.object(server, name, obj)
            p.start()
            self.addCleanup(p.stop)
        server._active = None

    @staticmethod
    def body(res):
        if hasattr(res, "status_code"):
            return res.status_code, json.loads(res.body)
        return 200, res

    def config(self, body):
        return self.body(server.set_config(body))

    def file(self):
        path = os.path.join(self.data, idletimers.FILE_NAME)
        return json.loads(Path(path).read_text()) if os.path.exists(path) else None

    # ---------------------------------------------------------------- /config
    def test_per_kind_values_are_applied_persisted_and_echoed(self):
        status, out = self.config({"whisper_idle_unload_min": 60, "text_idle_unload_min": "never",
                                   "tts_idle_unload_min": 10, "colour": "blue"})
        self.assertEqual(status, 200)
        self.assertEqual((self.cache.idle_unload_min, self.text.idle_unload_min, self.tts.idle_unload_min),
                         (60, None, 10))
        self.assertEqual(self.file(), {"version": 1, "whisper": 60, "text": "never", "tts": 10})
        self.assertEqual(out["ignored"], ["colour"])
        self.assertEqual(out["idle_unload_min"], 60)
        self.assertTrue(out["idle"]["saved"])
        self.assertEqual({k: v["minutes"] for k, v in out["idle"]["kinds"].items()},
                         {"whisper": 60, "text": "never", "tts": 10})
        for key in ("loaded_models", "max_loaded", "loaded_bytes", "last_used_at"):  # HealthMonitor stores this
            self.assertIn(key, out)

    def test_one_bad_key_changes_nothing(self):
        for bad in (True, 5.0, 0, None, -3, 1441, "Never"):
            with self.subTest(value=bad):
                status, out = self.config({"whisper_idle_unload_min": 60, "tts_idle_unload_min": bad})
                self.assertEqual(status, 400)
                self.assertEqual((out["error"], out["field"]), ("invalid_idle", "tts_idle_unload_min"))
                self.assertEqual(self.cache.idle_unload_min, 5)
                self.assertIsNone(self.file())

    def test_no_known_key_is_400_without_a_field(self):
        for body in ({}, {"foo": 1}, None):
            with self.subTest(body=body):
                status, out = self.config(body)
                self.assertEqual(status, 400)
                self.assertEqual(out["error"], "invalid_idle")
                self.assertNotIn("field", out)

    @staticmethod
    def post_raw(raw: bytes):
        """POST /config through the real ASGI app, so FastAPI's own body parsing runs (no httpx in the image)."""
        out = {"body": bytearray()}

        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                out["status"] = message["status"]
            elif message["type"] == "http.response.body":
                out["body"].extend(message.get("body", b""))

        scope = {
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
            "method": "POST", "scheme": "http", "path": "/config", "raw_path": b"/config", "query_string": b"",
            "root_path": "", "client": ("127.0.0.1", 4242), "server": ("worker", 9000), "app": server.app,
            "headers": [(b"host", b"worker"), (b"content-type", b"application/json"),
                        (b"content-length", str(len(raw)).encode())],
        }
        asyncio.run(server.app(scope, receive, send))
        return out["status"], json.loads(bytes(out["body"]))

    def test_a_non_object_body_is_400_invalid_idle_not_422(self):
        for raw in (b"[1]", b'"x"', b"null"):
            with self.subTest(body=raw):
                status, out = self.post_raw(raw)
                self.assertEqual(status, 400, out)
                self.assertEqual(out["error"], "invalid_idle")
                self.assertNotIn("field", out)
        self.assertEqual(self.cache.idle_unload_min, 5)
        self.assertIsNone(self.file())
        status, out = self.post_raw(b'{"tts_idle_unload_min": 10}')      # an object still works end to end
        self.assertEqual((status, self.tts.idle_unload_min), (200, 10))

    def test_a_failed_save_is_500_and_changes_nothing(self):
        with patch.object(idletimers.os, "replace", side_effect=OSError("read-only file system")):
            status, out = self.config({"text_idle_unload_min": 15, "whisper_floor_min": 3})
        self.assertEqual((status, out["error"]), (500, "idle_not_saved"))
        self.assertEqual((self.text.idle_unload_min, self.cache.floor_min), (5, 0))
        self.assertIsNone(self.file())

    def test_the_floor_is_applied_but_never_persisted(self):
        status, out = self.config({"whisper_floor_min": 3})
        self.assertEqual(status, 200)
        self.assertIsNone(self.file())
        self.assertFalse(out["idle"]["saved"])
        self.assertEqual(out["idle"]["kinds"]["whisper"]["floor"], 3)
        self.assertEqual(self.cache.effective_idle_min(), 5)
        self.config({"whisper_idle_unload_min": 1})
        self.assertEqual(self.cache.effective_idle_min(), 3)
        self.assertEqual(self.file(), {"version": 1, "whisper": 1})          # the floor is not in the file
        self.config({"whisper_floor_min": 0})
        self.assertEqual(self.cache.effective_idle_min(), 1)

    def test_legacy_alias_keeps_0_and_fractions_and_refuses_never(self):
        status, out = self.config({"idle_unload_min": 0})
        self.assertEqual((status, out["idle_unload_min"], self.cache.idle_unload_min), (200, 0, 0))
        self.assertEqual(self.file(), {"version": 1, "whisper": 0})
        self.assertEqual(self.config({"idle_unload_min": 2.5})[1]["idle"]["kinds"]["whisper"]["minutes"], 2.5)
        self.assertEqual(self.config({"idle_unload_min": "never"})[0], 400)
        self.assertEqual(self.config({"idle_unload_min": 5, "whisper_idle_unload_min": 5})[0], 400)
        self.assertEqual(self.cache.idle_unload_min, 2.5)

    def test_legacy_0_still_unloads_after_the_request_and_the_floor_keeps_it(self):
        self.config({"idle_unload_min": 0})
        self.config({"whisper_floor_min": 3})
        self.assertEqual(self.cache.effective_idle_min(), 3)
        self.config({"whisper_floor_min": 0})
        self.assertEqual(self.cache.effective_idle_min(), 0)

    def test_never_for_whisper_makes_the_legacy_keys_null(self):
        self.config({"whisper_idle_unload_min": "never"})
        health = server.health()
        self.assertIsNone(health["idle_unload_min"])
        self.assertIn("Never", server._remove_in_use_reason())

    # ---------------------------------------------------------------- /health → idle
    def test_health_idle_block_is_plain_json_with_never_everywhere(self):
        self.config({"whisper_idle_unload_min": "never", "text_idle_unload_min": "never",
                     "tts_idle_unload_min": "never"})
        self.cache.acquire("large-v3-turbo")
        load_text(self.text)
        start_child(self.tts)
        block = server.health()["idle"]
        json.dumps(block, allow_nan=False)                          # no inf / NaN anywhere
        self.assertEqual(set(block), {"version", "saved", "kinds"})
        self.assertEqual(set(block["kinds"]), {"whisper", "text", "tts"})
        for kind, row in block["kinds"].items():
            with self.subTest(kind=kind):
                self.assertEqual(row["minutes"], "never")
                self.assertTrue(row["loaded"])
                self.assertIsNone(row["unloads_in_s"])

    def test_health_idle_countdown_and_defaults(self):
        self.cache.acquire("large-v3-turbo")
        self.clock.advance(61)
        block = server.health()["idle"]
        w = block["kinds"]["whisper"]
        self.assertFalse(block["saved"])
        self.assertEqual((w["minutes"], w["default"], w["floor"]), (5, 5, 0))
        self.assertEqual((w["loaded"], w["busy"], w["models"]), (True, False, ["large-v3-turbo"]))
        self.assertEqual((w["idle_for_s"], w["unloads_in_s"]), (61, 239))
        self.assertEqual(w["vram_mb"], self.cache.need_mb("large-v3-turbo"))
        t, s = block["kinds"]["text"], block["kinds"]["tts"]
        self.assertEqual((t["loaded"], t["unloads_in_s"], s["default"], s["minutes"]), (False, None, 30, 30))
        # this test image has neither a usable llama.cpp wheel (no libcuda) nor our fake binary path
        self.assertEqual((s["supported"], s["reason"]), (False, "runtime_missing"))

    def test_health_whisper_is_busy_while_a_transcription_runs(self):
        self.cache.acquire("large-v3-turbo")
        server._active = {"phase": "transcribing"}
        try:
            w = server.health()["idle"]["kinds"]["whisper"]
        finally:
            server._active = None
        self.assertEqual((w["busy"], w["unloads_in_s"]), (True, None))

    def test_health_tts_reports_speaking(self):
        start_child(self.tts)
        self.tts.speaking = True
        try:
            self.assertTrue(server.health()["tts"]["speaking"])
        finally:
            self.tts.speaking = False
        self.assertFalse(server.health()["tts"]["speaking"])

    def test_health_survives_a_text_model_no_longer_in_the_registry(self):
        load_text(self.text, "gone-custom-model")
        row = server.health()["idle"]["kinds"]["text"]
        self.assertEqual((row["loaded"], row["vram_mb"]), (True, None))

    # ---------------------------------------------------------------- /tts/unload?if_idle=1
    def test_if_idle_409_while_speaking_and_stops_an_idle_child(self):
        child = start_child(self.tts)
        with self.tts._speak:
            status, out = self.body(server.tts_unload(if_idle="1"))
        self.assertEqual((status, out["error"]), (409, "speaking"))
        self.assertFalse(child.stopped)
        status, out = self.body(server.tts_unload(if_idle="1"))
        self.assertEqual((status, out), (200, {"ok": True, "loaded": False, "was_loaded": True}))
        self.assertTrue(child.stopped)
        self.assertEqual(self.body(server.tts_unload(if_idle="1"))[1]["was_loaded"], False)

    def test_if_idle_never_waits(self):
        start_child(self.tts)
        self.tts._speak.acquire()
        try:
            done = threading.Event()
            threading.Thread(target=lambda: (server.tts_unload(if_idle="1"), done.set()), daemon=True).start()
            self.assertTrue(done.wait(1.0), "if_idle waited for the speaking slot")
        finally:
            self.tts._speak.release()


class RequestEndTouchTest(unittest.TestCase):
    """The OpenAI path stamps the model at the **end** of the request (the last-used fix)."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="idle-touch-")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        make_model(self.root, "large-v3-turbo", SMALL)
        self.clock = Clock()
        clock = self.clock

        self.fail = False
        test = self

        class SlowWhisper(FakeWhisper):
            def transcribe(self, path, **kwargs):
                clock.advance(20 * 60)                              # a 20-minute file
                if test.fail:
                    raise RuntimeError("decoder blew up at the end of a long file")
                return super().transcribe(path, **kwargs)

        self.cache = modelcache.ModelCache(threading.Lock(), "cuda", "float16", max_loaded=1, idle_unload_min=5,
                                           loader=lambda path: SlowWhisper(path), free_mb=lambda: 20000)
        self.cache._clock = clock
        for p in (patch.object(models, "MODELS_ROOT", self.root), patch.object(models, "KNOWN", dict(SMALL)),
                  patch.object(server, "JOBS_FILE", os.path.join(self.root, "jobs.jsonl")),
                  patch.object(server, "DATA_DIR", self.root), patch.object(server, "WORKER_TOKEN", ""),
                  patch.object(server, "CACHE", self.cache)):
            p.start()
            self.addCleanup(p.stop)
        server._waiting = 0

    def test_a_long_request_is_not_idle_the_moment_it_ends(self):
        res = asyncio.run(server.transcribe(FakeRequest(), file=Upload(), model="large-v3-turbo", language="",
                                            prompt="", response_format="json", temperature="",
                                            task="transcribe"))
        self.assertEqual(getattr(res, "status_code", 200), 200)
        self.assertEqual(round(self.cache.idle_state()["idle_for_s"]), 0)
        self.assertEqual(self.cache.maybe_idle_unload(), [])           # stamped at the start it would go now
        self.clock.advance(5 * 60)
        self.assertEqual(self.cache.maybe_idle_unload(), ["large-v3-turbo"])


    def assert_stamped_at_the_end(self):
        self.assertEqual(round(self.cache.idle_state()["idle_for_s"]), 0)
        self.assertEqual(self.cache.maybe_idle_unload(), [])           # stamped at the start it would go now
        self.clock.advance(5 * 60)
        self.assertEqual(self.cache.maybe_idle_unload(), ["large-v3-turbo"])

    def test_a_long_request_that_raises_still_counts_from_its_end(self):
        self.fail = True
        res = asyncio.run(server.transcribe(FakeRequest(), file=Upload(), model="large-v3-turbo", language="",
                                            prompt="", response_format="json", temperature="",
                                            task="transcribe"))
        self.assertEqual(res.status_code, 500)
        self.assert_stamped_at_the_end()

    def test_a_long_job_that_raises_still_counts_from_its_end(self):
        self.fail = True
        jobs, order = dict(server._jobs), list(server._order)
        self.addCleanup(lambda: (server._jobs.clear(), server._jobs.update(jobs),
                                 server._order.clear(), server._order.extend(order)))
        jid = "job-idle-raise"
        server._append_job({"id": jid, "status": "queued", "created_at": server._now()})
        path = os.path.join(self.root, "in.wav")
        Path(path).write_bytes(b"RIFF")
        server._waiting = 0
        with patch.object(server, "DEFAULT_MODEL", "large-v3-turbo"):
            server._run(jid, path, "", "", "")
        self.assertEqual(server._jobs[jid]["status"], "failed")
        self.assert_stamped_at_the_end()


if __name__ == "__main__":
    unittest.main()
