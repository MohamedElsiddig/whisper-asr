"""MI (#64n–p): the native worker's half of "Idle unload per kind" (docs/API-CONTRACT.md), the same wire format as
the CUDA worker: `POST /config` per-kind keys + "never", the legacy alias, the transient Live floor, all-or-nothing
`400 invalid_idle`, `idle.json` persistence (`500 idle_not_saved`), and the `/health` → `idle` block.

Fake loader and a temp data folder: no weights, no GPU work, never the owner's real `idle.json`.

    ~/whisper-env/bin/python -I -B -m unittest discover -s worker
"""
import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import ThreadingHTTPServer

import test_worker as tw          # sets MODELS_ROOT / WORKER_TOKEN / WORKER_DATA_DIR before `worker` is imported

TURBO = "mlx-community/whisper-large-v3-turbo"


class IdleConfigTests(unittest.TestCase):
    req = tw.WorkerTests.req

    @classmethod
    def setUpClass(cls):
        sys.modules.setdefault("huggingface_hub", tw.FakeHub())
        cls.w = importlib.import_module("worker")
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), cls.w.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        w = self.w
        self.data = tempfile.mkdtemp(prefix="idle-", dir=tw.TMP)
        self.addCleanup(shutil.rmtree, self.data, True)
        self.addCleanup(shutil.rmtree, os.path.join(tw.TMP, "mlx-community"), True)
        for name in ("IDLE", "STATE", "TEXT_STATE"):
            self.addCleanup(setattr, w, name, getattr(w, name))
        w.IDLE = w.idletimers.IdleSettings(self.data, env=w._idle_env({})).load()
        st = w.ModelState(w.IDLE.value("whisper"))
        st._load_model = lambda path: types.SimpleNamespace(path=path)
        w.STATE = self.st = st
        w.TEXT_STATE = self.text = w.TextModelState(w.IDLE.value("text"))
        self.runtime(installed=True)

    def runtime(self, installed):
        before = self.w._RUNTIME_PROBE["caps"]
        self.w._RUNTIME_PROBE["caps"] = {"installed": installed, "version": "0.28.0" if installed else None,
                                         "error": None if installed else "ModuleNotFoundError: mlx_lm"}
        self.addCleanup(self.w._RUNTIME_PROBE.__setitem__, "caps", before)

    def idle(self):
        code, h = self.req("GET", "/health")
        self.assertEqual(code, 200, h)
        return h["idle"]

    def saved_file(self):
        path = os.path.join(self.data, "idle.json")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def load_turbo(self, idle_s):
        """A resident turbo, last used `idle_s` seconds ago (fake weights, nothing on the GPU)."""
        tw._fake_model_dir(tw.TMP, TURBO)
        self.st._model(TURBO)
        self.st.used[TURBO] = time.time() - idle_s

    # --- /health ---
    def test_health_reports_the_defaults_and_no_voice_model(self):
        idle = self.idle()
        self.assertEqual((idle["version"], idle["saved"]), (1, False))
        k = idle["kinds"]
        self.assertEqual(k["whisper"], {"supported": True, "reason": None, "minutes": 5, "default": 5, "floor": 0,
                                        "loaded": False, "busy": False, "models": [], "vram_mb": None,
                                        "last_used_at": None, "idle_for_s": None, "unloads_in_s": None})
        self.assertEqual(k["text"], {"supported": True, "reason": None, "minutes": 5, "default": 5,
                                     "loaded": False, "busy": False, "models": [], "vram_mb": None,
                                     "last_used_at": None, "idle_for_s": None, "unloads_in_s": None})
        self.assertEqual(k["tts"], {"supported": False, "reason": "not_on_this_worker"})
        h = self.req("GET", "/health")[1]
        self.assertEqual(h["idle_unload_min"], 5)            # the legacy key stays
        self.assertEqual(h["text_models"]["idle_unload_min"], 5)

    def test_a_loaded_model_counts_down_from_the_end_of_its_last_request(self):
        self.load_turbo(61)
        w = self.idle()["kinds"]["whisper"]
        self.assertEqual((w["loaded"], w["models"]), (True, [TURBO]))
        self.assertIsInstance(w["vram_mb"], int)
        self.assertEqual(w["idle_for_s"], 61)
        self.assertIn(w["unloads_in_s"], (238, 239))
        self.assertTrue(w["last_used_at"].endswith("Z"))
        self.assertTrue(self.st.busy.acquire(blocking=False))
        try:
            w = self.idle()["kinds"]["whisper"]
        finally:
            self.st.busy.release()
        self.assertIs(w["busy"], True)
        self.assertIsNone(w["unloads_in_s"])                 # never counted while a job runs

    def test_a_text_model_without_its_runtime_is_runtime_missing_but_keeps_its_timer(self):
        self.runtime(installed=False)
        self.assertEqual(self.idle()["kinds"]["text"]["reason"], "runtime_missing")
        code, body = self.req("POST", "/config", {"text_idle_unload_min": 15})
        self.assertEqual(code, 200, body)
        t = body["idle"]["kinds"]["text"]
        self.assertEqual((t["supported"], t["reason"], t["minutes"]), (False, "runtime_missing", 15))
        self.assertEqual(self.saved_file(), {"version": 1, "text": 15})

    # --- POST /config ---
    def test_per_kind_values_are_saved_applied_and_reported(self):
        code, body = self.req("POST", "/config", {"whisper_idle_unload_min": 10, "text_idle_unload_min": "never",
                                                  "colour": "blue"})
        self.assertEqual(code, 200, body)
        self.assertIs(body["ok"], True)
        self.assertEqual(body["ignored"], ["colour"])
        for key in ("idle_unload_min", "loaded_models", "max_loaded", "last_used_at"):
            self.assertIn(key, body)                         # the app's HealthMonitor stores this as its health
        self.assertEqual(body["idle"]["saved"], True)
        self.assertEqual(body["idle"]["kinds"]["whisper"]["minutes"], 10)
        self.assertEqual(body["idle"]["kinds"]["text"]["minutes"], "never")
        self.assertEqual(body["idle_unload_min"], 10)
        self.assertEqual((self.st.idle_unload_min, self.text.idle_unload_min), (10, None))
        self.assertEqual(self.saved_file(), {"version": 1, "whisper": 10, "text": "never"})
        self.assertIsNone(body["text_models"]["idle_unload_min"])
        code, body = self.req("POST", "/config", {"whisper_idle_unload_min": "never"})
        self.assertEqual(code, 200, body)
        self.assertIsNone(body["idle_unload_min"])           # legacy key null for "never"
        self.assertEqual(self.saved_file(), {"version": 1, "whisper": "never", "text": "never"})

    def test_bad_values_are_refused_and_nothing_changes(self):
        for bad in (True, False, 5.0, 0, -1, 1441, None, "5", "Never", "", [5], {"m": 5}):
            code, body = self.req("POST", "/config", {"whisper_idle_unload_min": bad})
            self.assertEqual(code, 400, bad)
            self.assertEqual((body["error"], body["field"]), ("invalid_idle", "whisper_idle_unload_min"), bad)
            self.assertTrue(body["detail"])
        # all or nothing: a good whisper next to a bad text changes neither
        code, body = self.req("POST", "/config", {"whisper_idle_unload_min": 30, "text_idle_unload_min": 0})
        self.assertEqual((code, body.get("field")), (400, "text_idle_unload_min"))
        self.assertEqual((self.st.idle_unload_min, self.text.idle_unload_min), (5, 5))
        self.assertIsNone(self.saved_file())
        self.assertIs(self.idle()["saved"], False)

    def test_a_body_without_a_known_key_is_refused(self):
        for body in ({}, {"colour": 1}, [], "x", None):
            code, out = self.req("POST", "/config", body)
            self.assertEqual(code, 400, body)
            self.assertEqual(out["error"], "invalid_idle")
            self.assertNotIn("field", out)
            self.assertIn("expected", out["detail"])
        r = tw.urllib.request.Request(self.base + "/config", data=b"{not json", method="POST",
                                      headers={"X-Worker-Token": "t" * 20})
        with self.assertRaises(tw.urllib.error.HTTPError) as e:
            tw.urllib.request.urlopen(r, timeout=10)
        self.assertEqual(e.exception.code, 400)
        self.assertEqual(json.loads(e.exception.read())["error"], "invalid_idle")
        self.assertIsNone(self.saved_file())

    def test_the_voice_timer_is_refused_on_this_worker(self):
        code, body = self.req("POST", "/config", {"tts_idle_unload_min": 30})
        self.assertEqual(code, 400)
        self.assertEqual(body, {"error": "invalid_idle", "field": "tts_idle_unload_min",
                                "detail": "not_on_this_worker"})
        code, body = self.req("POST", "/config", {"whisper_idle_unload_min": 30, "tts_idle_unload_min": "never"})
        self.assertEqual(code, 400)
        self.assertEqual(self.st.idle_unload_min, 5)
        self.assertIsNone(self.saved_file())

    def test_the_legacy_key_is_a_whisper_alias_with_its_old_range(self):
        code, body = self.req("POST", "/config", {"idle_unload_min": 0})
        self.assertEqual(code, 200, body)
        self.assertEqual(body["idle"]["kinds"]["whisper"]["minutes"], 0)    # unload after every request
        self.assertEqual(self.saved_file(), {"version": 1, "whisper": 0})
        self.assertEqual(self.st.effective_idle_min(), 0)
        code, body = self.req("POST", "/config", {"idle_unload_min": 0.5})
        self.assertEqual(code, 200, body)
        self.assertEqual(body["idle"]["kinds"]["whisper"]["minutes"], 0.5)
        self.assertEqual(body["idle_unload_min"], 0.5)
        for bad in ("never", True, -1, 1441, None):
            code, out = self.req("POST", "/config", {"idle_unload_min": bad})
            self.assertEqual((code, out.get("field")), (400, "idle_unload_min"), bad)
        code, out = self.req("POST", "/config", {"idle_unload_min": 5, "whisper_idle_unload_min": 5})
        self.assertEqual((code, out.get("field")), (400, "idle_unload_min"))
        self.assertEqual(self.st.idle_unload_min, 0.5)

    def test_the_live_floor_is_transient_and_raises_the_timer_in_force(self):
        code, body = self.req("POST", "/config", {"whisper_floor_min": 10})
        self.assertEqual(code, 200, body)
        self.assertEqual(body["idle"]["kinds"]["whisper"]["floor"], 10)
        self.assertEqual(body["idle"]["kinds"]["whisper"]["minutes"], 5)    # the setting is unchanged
        self.assertIsNone(self.saved_file())                                # never written
        self.assertIs(body["idle"]["saved"], False)
        self.load_turbo(6 * 60)                                            # idle 6 min, setting 5, floor 10
        self.assertEqual(self.idle()["kinds"]["whisper"]["unloads_in_s"], 240)
        self.st.maybe_idle_unload()
        self.assertEqual(list(self.st.cache), [TURBO])
        for bad in (-1, 1441, 2.5, True, "5", None):
            self.assertEqual(self.req("POST", "/config", {"whisper_floor_min": bad})[0], 400, bad)
        self.assertEqual(self.req("POST", "/config", {"whisper_floor_min": 0})[0], 200)
        self.assertEqual(self.st.floor_min, 0)
        self.st.maybe_idle_unload()                                        # floor cleared: 6 min > 5
        self.assertEqual(list(self.st.cache), [])

    def test_a_legacy_zero_unloads_after_the_request_unless_live_holds_a_floor(self):
        self.st.set_idle_minutes(0)
        self.st.set_floor(3)
        self.assertEqual(self.st.effective_idle_min(), 3)
        self.st.set_floor(0)
        self.assertEqual(self.st.effective_idle_min(), 0)

    def test_a_new_value_applies_against_the_time_already_idle(self):
        self.load_turbo(6 * 60)
        self.assertEqual(self.req("POST", "/config", {"whisper_idle_unload_min": "never"})[0], 200)
        self.assertIsNone(self.idle()["kinds"]["whisper"]["unloads_in_s"])
        self.st.maybe_idle_unload()
        self.assertEqual(list(self.st.cache), [TURBO])                     # never: no idle timer
        self.assertEqual(self.req("POST", "/config", {"whisper_idle_unload_min": 10})[0], 200)
        self.assertEqual(self.idle()["kinds"]["whisper"]["unloads_in_s"], 240)   # clock not reset
        self.assertEqual(self.req("POST", "/config", {"whisper_idle_unload_min": 5})[0], 200)
        self.assertEqual(self.idle()["kinds"]["whisper"]["unloads_in_s"], 0)     # due
        self.st.maybe_idle_unload()
        self.assertEqual(list(self.st.cache), [])

    def test_the_text_timer_drives_the_text_models_idle_unload(self):
        self.text.model, self.text.tokenizer = object(), object()
        self.text.used = time.time() - 120
        t = self.idle()["kinds"]["text"]
        self.assertEqual((t["loaded"], t["models"], t["idle_for_s"]), (True, [self.w.TEXT_MODEL_ID], 120))
        self.assertIn(t["unloads_in_s"], (179, 180))
        self.assertEqual(self.req("POST", "/config", {"text_idle_unload_min": "never"})[0], 200)
        self.assertIs(self.text.maybe_idle_unload(), False)
        self.assertIsNone(self.idle()["kinds"]["text"]["unloads_in_s"])
        self.assertEqual(self.req("POST", "/config", {"text_idle_unload_min": 1})[0], 200)
        self.assertIs(self.text.maybe_idle_unload(), True)
        self.assertIs(self.idle()["kinds"]["text"]["loaded"], False)

    # --- persistence ---
    def test_saved_values_beat_the_env_on_the_next_start(self):
        self.assertEqual(self.req("POST", "/config", {"whisper_idle_unload_min": 60,
                                                      "text_idle_unload_min": "never"})[0], 200)
        env = self.w._idle_env({"MODEL_IDLE_UNLOAD_MIN": "7", "TEXT_IDLE_UNLOAD_MIN": "3"})
        again = self.w.idletimers.IdleSettings(self.data, env=env).load()
        self.assertIs(again.saved, True)
        self.assertEqual((again.value("whisper"), again.value("text")), (60, None))
        self.assertEqual((again.defaults["whisper"], again.defaults["text"]), (7, 3))
        self.assertEqual(self.w.ModelState(again.value("whisper")).idle_unload_min, 60)

    def test_the_env_names_this_worker_already_uses(self):
        settings = self.w.idletimers.IdleSettings(self.data, env=self.w._idle_env(
            {"MODEL_IDLE_UNLOAD_MIN": "0", "TEXT_IDLE_UNLOAD_MIN": "0"})).load()
        self.assertEqual(settings.value("whisper"), 0)       # 0 keeps "unload after every request"
        self.assertIsNone(settings.value("text"))           # text: <= 0 means never (the contract's rule)
        settings = self.w.idletimers.IdleSettings(self.data, env=self.w._idle_env(
            {"WHISPER_IDLE_UNLOAD_MIN": "12"})).load()
        self.assertEqual(settings.value("whisper"), 12)

    def test_a_corrupt_file_is_read_as_nothing_saved(self):
        with open(os.path.join(self.data, "idle.json"), "w") as fh:
            fh.write("{broken")
        self.w.IDLE = self.w.idletimers.IdleSettings(self.data, env=self.w._idle_env({})).load()
        idle = self.idle()
        self.assertIs(idle["saved"], False)
        self.assertEqual(idle["kinds"]["whisper"]["minutes"], 5)

    def test_a_write_failure_is_500_and_nothing_changes(self):
        blocker = os.path.join(self.data, "a-file")
        open(blocker, "w").close()
        self.w.IDLE = self.w.idletimers.IdleSettings(os.path.join(blocker, "sub"), env=self.w._idle_env({})).load()
        code, body = self.req("POST", "/config", {"whisper_idle_unload_min": 30})
        self.assertEqual(code, 500)
        self.assertEqual(body["error"], "idle_not_saved")
        self.assertTrue(body["detail"])
        self.assertEqual(self.st.idle_unload_min, 5)
        # a floor-only request writes nothing, so it still works
        self.assertEqual(self.req("POST", "/config", {"whisper_floor_min": 3})[0], 200)

    def test_health_survives_a_broken_idle_block(self):
        self.addCleanup(setattr, self.st, "idle_state", self.st.idle_state)
        self.st.idle_state = lambda: 1 / 0
        with self.assertLogs("worker", level="ERROR"):
            code, h = self.req("GET", "/health")
        self.assertEqual(code, 200)
        self.assertIsNone(h["idle"])


class IdleQaTests(IdleConfigTests):
    """QA additions (independent verification, 1 Nov): the request paths end to end, restart from disk through a
    fresh import of the worker module, and the refusals the first suite does not pin."""

    def fake_mlx_whisper(self, sleep_s=0.0):
        import mlx_whisper
        real = mlx_whisper.transcribe
        ends = []

        def fake(pcm, *, path_or_hf_repo, **kw):
            time.sleep(sleep_s)
            ends.append(time.time())
            return {"language": "en", "segments": [{"start": 0, "end": 1, "text": "hi"}]}
        mlx_whisper.transcribe = fake
        self.addCleanup(setattr, mlx_whisper, "transcribe", real)
        tw._fake_model_dir(tw.TMP, TURBO)
        return ends

    def post_pcm(self, seconds=0.1):
        pcm = b"\0" * (4 * int(16000 * seconds))
        r = tw.urllib.request.Request(self.base + "/transcribe", data=pcm, method="POST",
                                      headers={"X-Worker-Token": "t" * 20, "X-Options": '{"language": "en"}'})
        with tw.urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read())

    def test_config_needs_the_worker_token(self):
        r = tw.urllib.request.Request(self.base + "/config", data=b'{"whisper_idle_unload_min": 5}',
                                      method="POST")
        with self.assertRaises(tw.urllib.error.HTTPError) as e:
            tw.urllib.request.urlopen(r, timeout=10)
        self.assertEqual(e.exception.code, 401)
        e.exception.close()
        self.assertIsNone(self.saved_file())

    def test_the_voice_key_is_refused_as_not_here_whatever_its_value(self):
        for value in ("bogus", None, 0, 30, "never"):
            code, body = self.req("POST", "/config", {"tts_idle_unload_min": value})
            self.assertEqual((code, body.get("field"), body.get("detail")),
                             (400, "tts_idle_unload_min", "not_on_this_worker"), value)
        # a floor next to the refused key is not applied either (all or nothing)
        code, _ = self.req("POST", "/config", {"whisper_floor_min": 3, "tts_idle_unload_min": 5})
        self.assertEqual((code, self.st.floor_min), (400, 0))

    def test_a_floor_only_request_keeps_saved_false_and_the_file_absent(self):
        self.assertEqual(self.req("POST", "/config", {"whisper_floor_min": 3})[0], 200)
        self.assertIsNone(self.saved_file())
        self.assertEqual(self.req("POST", "/config", {"whisper_idle_unload_min": 2})[0], 200)
        self.assertEqual(self.saved_file(), {"version": 1, "whisper": 2})      # the floor is never written
        self.assertEqual(self.st.effective_idle_min(), 3)                       # max(floor 3, setting 2)

    def test_legacy_zero_unloads_after_a_real_request_unless_live_holds_a_floor(self):
        self.fake_mlx_whisper()
        self.assertEqual(self.req("POST", "/config", {"idle_unload_min": 0})[0], 200)
        code, out = self.post_pcm()
        self.assertEqual(code, 200, out)
        self.assertEqual(list(self.st.cache), [])                               # unloaded after the request
        self.assertEqual(self.req("POST", "/config", {"whisper_floor_min": 3})[0], 200)
        self.assertEqual(self.post_pcm()[0], 200)
        self.assertEqual(list(self.st.cache), [TURBO])                          # Live keeps it warm
        w = self.idle()["kinds"]["whisper"]
        self.assertEqual((w["minutes"], w["floor"]), (0, 3))
        self.assertIn(w["unloads_in_s"], (179, 180))

    def test_never_keeps_the_model_after_a_request_and_the_idle_loop(self):
        self.fake_mlx_whisper()
        self.assertEqual(self.req("POST", "/config", {"whisper_idle_unload_min": "never"})[0], 200)
        self.assertEqual(self.post_pcm()[0], 200)
        self.st.used[TURBO] -= 1440 * 60 + 1
        self.st.maybe_idle_unload()
        self.assertEqual(list(self.st.cache), [TURBO])
        w = self.idle()["kinds"]["whisper"]
        self.assertEqual((w["minutes"], w["unloads_in_s"]), ("never", None))
        self.assertIsNone(self.req("GET", "/health")[1]["idle_unload_min"])

    def test_the_whisper_clock_starts_at_the_end_of_the_request(self):
        ends = self.fake_mlx_whisper(sleep_s=0.3)
        started = time.time()
        self.assertEqual(self.post_pcm()[0], 200)
        self.assertGreaterEqual(self.st.used[TURBO], ends[-1])
        self.assertGreaterEqual(self.st.used[TURBO] - started, 0.3)

    def test_the_text_clock_starts_at_the_end_even_when_generation_fails(self):
        fake = types.ModuleType("mlx_lm")
        calls = {"fail": False}

        def gen(model, tokenizer, prompt, max_tokens, verbose):
            time.sleep(0.2)
            if calls["fail"]:
                raise RuntimeError("boom")
            return "ok"
        fake.generate = gen
        fake.load = lambda path: (object(), types.SimpleNamespace(
            apply_chat_template=lambda m, add_generation_prompt, tokenize: "p"))
        self.addCleanup(sys.modules.pop, "mlx_lm", None)
        if "mlx_lm" in sys.modules:
            self.addCleanup(sys.modules.__setitem__, "mlx_lm", sys.modules["mlx_lm"])
        sys.modules["mlx_lm"] = fake
        self.addCleanup(setattr, self.w, "text_model_present", self.w.text_model_present)
        self.w.text_model_present = lambda *a: True
        t0 = time.time()
        self.text.generate("s", "u", 8)
        self.assertGreaterEqual(self.text.used - t0, 0.2)
        calls["fail"] = True
        t1 = time.time()
        with self.assertRaises(self.w.HttpError):
            self.text.generate("s", "u", 8)
        self.assertGreaterEqual(self.text.used - t1, 0.2)                      # a failed request counts too
        self.assertTrue(self.text.loaded)

    def test_a_restart_reads_the_saved_values_and_drops_the_floor(self):
        """A fresh import of worker.py (what a restart does) with the same WORKER_DATA_DIR and a different env."""
        self.assertEqual(self.req("POST", "/config", {"idle_unload_min": 0.5})[0], 200)
        self.assertEqual(self.req("POST", "/config", {"text_idle_unload_min": "never",
                                                      "whisper_floor_min": 10})[0], 200)
        self.assertEqual(self.saved_file(), {"version": 1, "whisper": 0.5, "text": "never"})
        import importlib.util
        keep = {k: os.environ.get(k) for k in ("WORKER_DATA_DIR", "MODEL_IDLE_UNLOAD_MIN", "TEXT_IDLE_UNLOAD_MIN")}

        def restore():
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)
        os.environ.update(WORKER_DATA_DIR=self.data, MODEL_IDLE_UNLOAD_MIN="7", TEXT_IDLE_UNLOAD_MIN="3")
        spec = importlib.util.spec_from_file_location("worker_restarted", self.w.__file__)
        fresh = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fresh)
        self.assertEqual(fresh.IDLE.path, os.path.join(self.data, "idle.json"))
        self.assertIs(fresh.IDLE.saved, True)
        self.assertEqual((fresh.IDLE.value("whisper"), fresh.IDLE.value("text")), (0.5, None))
        self.assertEqual((fresh.IDLE.defaults["whisper"], fresh.IDLE.defaults["text"]), (7, 3))
        st = fresh.ModelState(fresh.IDLE.value("whisper"))                      # what main() builds
        self.assertEqual((st.idle_unload_min, st.floor_min), (0.5, 0))
        self.assertIsNone(fresh.TextModelState(fresh.IDLE.value("text")).idle_unload_min)

    def test_whisper_and_text_rows_have_the_cuda_workers_keys_in_order(self):
        """Field by field: the rows come from the CUDA worker's own `kind_view`, so the key order matches too."""
        cuda_whisper = list(self.w.idletimers.kind_view(
            supported=True, reason=None, minutes=5, default=5, floor=0, loaded=False, busy=False, models=[],
            vram_mb=None, last_used_at=None, idle_for_s=None, effective_min=5))
        cuda_text = [k for k in cuda_whisper if k != "floor"]
        k = self.idle()["kinds"]
        self.assertEqual(list(k["whisper"]), cuda_whisper)
        self.assertEqual(list(k["text"]), cuda_text)



for _name in [n for n in vars(IdleConfigTests) if n.startswith("test_")]:
    setattr(IdleQaTests, _name, None)     # reuse the fixture only: the first suite's tests run once, not twice

if __name__ == "__main__":
    unittest.main()
