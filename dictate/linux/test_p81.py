#!/usr/bin/env python3
"""P8.1 on Linux — dictation history, tone per app, edit by voice, the assistant key, the streaming preview.

    python3 -I dictate/linux/test_p81.py           (in Docker: make dictate-linux-test runs it too)

The pure rules are checked against the shared vectors in dictate/testdata/ (the Mac suite reads the same files), and
the engine against a small fake app on 127.0.0.1 (`RouteApp`) — no display, no microphone, no real app, no network.
Every test runs in its own HOME/XDG sandbox with a fake `pw-record`. The desktop pieces (KWin script, wl-paste,
xprop, the GTK pill and card) are tested only as far as their pure parts go; docs/plans/LINUX-P8.1-HANDOFF.md has the
LAPTOP-B checklist for the rest.
"""
import contextlib
import datetime
import http.server
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "testdata")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import dictate_core as core                                             # noqa: E402


def vectors(name: str):
    with open(os.path.join(DATA, name), encoding="utf-8") as handle:
        return json.load(handle)


DICTATION = vectors("dictation.json")
SAMPLE_ID = "3f2b8c1e-9d4a-4b7e-8c21-5a6f0e9d1b23"

_STUB_PW_RECORD = """#!/usr/bin/env python3
import signal, struct, sys, time
path = sys.argv[-1]
data = b"\\x10\\x00" * 16000
header = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000,
          32000, 2, 16) + b"data" + struct.pack("<I", len(data)))
with open(path, "wb") as f:
    f.write(header + data)
signal.signal(signal.SIGINT, lambda *a: sys.exit(0))
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
while True:
    time.sleep(0.05)
"""


class RouteApp:
    """A fake app whose answers are set per route: `routes[(method, path)] = fn(request) -> (code, body, headers)`.

    `history=True` echoes the request's `X-Dictation-Id` on the audio routes (the server's "entry created"), and
    `replace_id` answers with another id instead (the server refused ours). Every request is recorded.
    """

    def __init__(self, *, text: str = "hello from dictation", history: bool = True, replace_id: str = "",
                 audio_code: int = 200):
        self.text = text
        self.history = history
        self.replace_id = replace_id
        self.audio_code = audio_code
        self.routes: dict = {}
        self.requests: list = []
        self.url = ""
        self._server = None

    def start(self) -> str:
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def _handle(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                request = {"method": self.command, "path": self.path, "body": body,
                           "headers": {k.lower(): v for k, v in self.headers.items()}}
                outer.requests.append(request)
                code, payload, headers = outer.answer(request)
                raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(raw)

            do_GET = do_POST = do_DELETE = do_PUT = _handle      # noqa: N815

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        return self.url

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_exc):
        self.stop()

    def answer(self, request):
        path = request["path"].split("?", 1)[0]
        route = self.routes.get((request["method"], path))
        if route is None:
            for (method, prefix), fn in self.routes.items():
                if method == request["method"] and prefix.endswith("*") and path.startswith(prefix[:-1]):
                    route = fn
                    break
        if route is not None:
            answer = route(request)
            return answer if len(answer) == 3 else (answer[0], answer[1], {})
        if path == "/api/vocabulary":
            return 200, {"on": True, "budget": 550, "terms": []}, {}
        if path.startswith("/v1/audio/"):
            headers = {}
            sent = request["headers"].get("x-dictation-id")
            if self.history and sent:
                headers["X-Dictation-Id"] = self.replace_id or sent
            if self.audio_code != 200:
                return self.audio_code, {"error": {"message": "fake failure"}}, headers
            return 200, {"text": self.text}, headers
        if path.endswith("/report"):
            return 200, {"id": path.split("/")[3]}, {}
        if path.endswith("/text/cleanup"):
            data = json.loads(request["body"] or b"{}")
            return 200, {"text": f"[cleaned] {data.get('text', '')}", "cleaned": True, "style": data.get("style"),
                         "model": "fake-text-2b"}, {}
        if path.endswith("/text/translate"):
            data = json.loads(request["body"] or b"{}")
            return 200, {"text": f"[translated] {data.get('text', '')}", "skipped": False}, {}
        return 404, {"detail": "Not Found"}, {}

    def find(self, method: str, prefix: str) -> list:
        return [r for r in self.requests if r["method"] == method and r["path"].startswith(prefix)]


class Sandbox(unittest.TestCase):
    """A temp HOME/XDG tree, a fake pw-record on PATH, and the log in the sandbox."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="wd-p81-")
        self.env = mock.patch.dict(os.environ, {
            "HOME": self.tmp, "XDG_RUNTIME_DIR": os.path.join(self.tmp, "run"),
            "XDG_CONFIG_HOME": os.path.join(self.tmp, "config"), "XDG_STATE_HOME": os.path.join(self.tmp, "state"),
            "XDG_DATA_HOME": os.path.join(self.tmp, "data"),
            "PATH": os.path.join(self.tmp, "bin") + os.pathsep + os.environ.get("PATH", ""),
        })
        self.env.start()
        os.makedirs(os.path.join(self.tmp, "run"), mode=0o700)
        bindir = os.path.join(self.tmp, "bin")
        os.makedirs(bindir)
        recorder = os.path.join(bindir, "pw-record")
        with open(recorder, "w", encoding="utf-8") as handle:
            handle.write(_STUB_PW_RECORD.replace("#!/usr/bin/env python3", "#!" + sys.executable, 1))
        os.chmod(recorder, 0o755)
        self.lines: list = []

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def logger(self, message, **_kw):
        self.lines.append(str(message))

    def config(self, url: str, **changes) -> core.Config:
        values = dict(app_url=url, exists=True)
        values.update(changes)
        return core.Config(**values).validate()

    def engine(self, url: str, *, mode: str = "dictate", reports=None, **config) -> core.TakeEngine:
        sink = reports if reports is not None else []
        return core.TakeEngine(self.config(url, **config), mode=mode, logger=self.logger, notifier=lambda *a, **k: True,
                               reporter=lambda cfg, rid, body: sink.append((rid, body)))

    def take(self, engine: core.TakeEngine) -> core.Result:
        self.assertIsNone(engine.start())
        time.sleep(0.15)
        return engine.finish()


# =========================================================================== review W2: private runtime files
class PrivateFiles(Sandbox):
    def test_fallback_dirs_are_per_user(self):
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": ""}):
            self.assertEqual(core.app_runtime_dir(), f"/tmp/whisper-asr-{os.getuid()}")
            self.assertEqual(core.runtime_dir(), f"/tmp/whisper-asr-dictate-{os.getuid()}")
        self.assertEqual(core.app_runtime_dir(), os.path.join(self.tmp, "run", "whisper-asr"))

    def test_private_dir_tightens_ours_and_refuses_linked_or_foreign_dirs(self):
        good = core.private_dir(os.path.join(self.tmp, "run", "new"))
        self.assertEqual(stat.S_IMODE(os.stat(good).st_mode), 0o700)
        loose = os.path.join(self.tmp, "loose")
        os.makedirs(loose)
        os.chmod(loose, 0o755)
        core.private_dir(loose)                                                 # our own dir: made 0700
        self.assertEqual(stat.S_IMODE(os.stat(loose).st_mode), 0o700)
        link = os.path.join(self.tmp, "link")
        os.symlink(good, link)
        with self.assertRaises(OSError):
            core.private_dir(link)
        with mock.patch.object(core.os, "getuid", return_value=os.getuid() + 1):
            with self.assertRaises(OSError):
                core.private_dir(good)                                          # someone else's directory

    def test_private_files_are_new_random_and_0600(self):
        directory = os.path.join(self.tmp, "run", "whisper-asr")
        first = core.write_private_file(directory, "answer-", ".wav", b"RIFF1")
        second = core.write_private_file(directory, "answer-", ".wav", b"RIFF2")
        self.assertNotEqual(first, second)
        self.assertTrue(os.path.basename(first).startswith("answer-") and first.endswith(".wav"))
        self.assertEqual(stat.S_IMODE(os.stat(first).st_mode), 0o600)
        with open(first, "rb") as handle:
            self.assertEqual(handle.read(), b"RIFF1")
        with mock.patch.object(core.uuid, "uuid4", return_value=mock.Mock(hex="fixed")):
            os.symlink("/etc/passwd", os.path.join(directory, "answer-fixed.wav"))
            with self.assertRaises(OSError):                                    # O_EXCL | O_NOFOLLOW
                core.write_private_file(directory, "answer-", ".wav", b"x")
        open_dir = os.path.join(self.tmp, "open")
        os.makedirs(open_dir)
        os.chmod(open_dir, 0o777)
        core.write_private_file(open_dir, "a", ".wav", b"x")                    # tightened first, then written
        self.assertEqual(stat.S_IMODE(os.stat(open_dir).st_mode), 0o700)
        linked = os.path.join(self.tmp, "linked")
        os.symlink(directory, linked)
        with self.assertRaises(OSError):
            core.write_private_file(linked, "a", ".wav", b"x")

    def test_the_take_lock_pid_and_socket_use_private_dirs(self):
        """Review: the take folder, the lock, the pid file and the command socket are refused in a symlinked
        folder and tightened in a loose one of ours."""
        real = os.path.join(self.tmp, "real")
        os.makedirs(real)
        link = os.path.join(self.tmp, "run", "link")
        os.symlink(real, link)
        self.assertFalse(core.TakeLock(os.path.join(link, "lock"), logger=self.logger).acquire())
        self.assertTrue(any("cannot take the lock" in line for line in self.lines))
        with self.assertRaises(core.RecorderError):
            core.Recorder(os.path.join(link, "rec.wav"), logger=self.logger).start()
        with self.assertRaises(OSError):
            core.write_pid(os.path.join(link, "dictate.pid"))
        with self.assertRaises(OSError):
            core.bind_command_socket(os.path.join(link, "s.sock"), logger=self.logger)
        loose = os.path.join(self.tmp, "run", "loose")
        os.makedirs(loose)
        os.chmod(loose, 0o755)
        lock = core.TakeLock(os.path.join(loose, "lock"), logger=self.logger)
        self.assertTrue(lock.acquire())
        lock.release()
        self.assertEqual(stat.S_IMODE(os.stat(loose).st_mode), 0o700)
        core.write_pid(os.path.join(loose, "dictate.pid"))
        sock, _how = core.bind_command_socket(os.path.join(loose, "s.sock"), logger=self.logger)
        sock.close()


# =========================================================================== item 1 — dictation history
class HistoryVectors(unittest.TestCase):
    """dictate/testdata/dictation.json, the Linux half."""

    def test_ids(self):
        for value in DICTATION["ids"]["valid"]:
            self.assertTrue(core.is_dictation_id(value), value)
        for value in DICTATION["ids"]["invalid"]:
            self.assertFalse(core.is_dictation_id(value), value)
        made = core.new_dictation_id()
        self.assertTrue(core.is_dictation_id(made))
        self.assertEqual(made, made.lower())
        self.assertEqual(len(made), 36)

    def test_client_versions(self):
        for case in DICTATION["client_versions"]:
            self.assertEqual(core.client_header(case["in"]), case["out"].replace("mac/", "linux/"), case)
        self.assertEqual(core.client_header(core.VERSION), f"linux/{core.VERSION}")

    def test_app_labels(self):
        for case in DICTATION["app_labels"]:
            self.assertEqual(core.label_header(case["in"], case["limit"]), case["out"], case["in"][:20])

    def test_reports(self):
        """The Mac phases mapped onto the Linux outcomes give the same bodies (`ctrl-v` where the Mac says cmd-v)."""
        for case in DICTATION["reports"]:
            outcome = case["phase"]
            typed_via = {"done-pasted": "pasted", "done-pasted-raw": "pasted"}.get(outcome, "copied")
            body = core.delivery_report(
                outcome, typed_via, delivered=case.get("delivered", "spoken"), error=case.get("error", ""),
                as_spoken=bool(case.get("as_spoken")), cleanup_timeout=bool(case.get("client_timeout")),
                cleanup_sec=case.get("cleanup_sec"), total_sec=case.get("total_sec"))
            expect = case["body"]
            if expect is not None:
                expect = json.loads(json.dumps(expect).replace('"cmd-v"', '"ctrl-v"'))
            self.assertEqual(body, expect, case["name"])

    def test_linux_vias(self):
        """typed → typed · the portal → portal · the portal said no → denied/portal (contract Linux task 3)."""
        self.assertEqual(core.delivery_report("done-typed", "typed")["paste"], {"status": "pasted", "via": "typed"})
        self.assertEqual(core.delivery_report("done-pasted", "portal")["paste"],
                         {"status": "pasted", "via": "portal"})
        self.assertEqual(core.delivery_report("paste-denied", "copied")["paste"],
                         {"status": "denied", "via": "portal"})
        self.assertEqual(core.delivery_report("done-typed-raw", "typed", delivered="spoken", cleanup_timeout=True,
                                              cleanup_sec=17.04)["cleanup"],
                         {"status": "client-timeout", "sec": 17.0})
        for outcome in ("nothing-heard", "app-unreachable", "worker-offline", "dictionary-echo", "translate-failed"):
            self.assertIsNone(core.delivery_report(outcome, ""), outcome)

    def test_list_rows(self):
        state = core.classify_dictations(200, DICTATION["list"]["answer"])
        self.assertEqual(state["kind"], "list")
        utc = datetime.timezone.utc
        rows = [core.recent_row(item, utc) for item in state["items"]]
        by_id = {row["id"]: row for row in rows}
        for expect in DICTATION["list"]["rows"]:
            self.assertEqual(by_id[expect["id"]], expect, expect["id"])
        running = DICTATION["list"]["running"]
        self.assertEqual(core.recent_row(core.recent_item(running["item"]), utc), running["row"])

    def test_tray_labels_carry_no_words(self):
        """W5: the dbusmenu is readable by every process in the session — a row's label never has the text."""
        state = core.classify_dictations(200, DICTATION["list"]["answer"])
        for entry in core.recent_menu(state, datetime.timezone.utc):
            if entry[0] != "row":
                continue
            label = core.recent_tray_label(entry[1])
            item = next(i for i in state["items"] if i["id"] == entry[1]["id"])
            if item["copy"]:
                for word in item["copy"].split()[:3]:
                    if len(word) > 3:
                        self.assertNotIn(word, label)
        self.assertEqual(core.recent_tray_label({"time": "13:21", "app": "Mail", "failed": False, "running": False,
                                                 "line": "x"}), "13:21 · Mail · Copy")
        self.assertEqual(core.recent_tray_label({"time": "12:37", "app": "Notes", "failed": True, "running": False,
                                                 "line": "No text — worker offline"}),
                         "12:37 · Failed — worker offline")

    def test_menu_states(self):
        self.assertEqual(core.recent_menu(None)[0], ("note", "Loading…", False))
        self.assertEqual(core.recent_menu({"kind": "unreachable"})[0], ("note", "Can't reach Whisper ASR", True))
        self.assertEqual(core.recent_menu({"kind": "failed", "message": "x"})[0],
                         ("note", "Couldn't load dictations", True))
        off = core.recent_menu({"kind": "list", "items": [], "keep_history": False})
        self.assertEqual(off, [("note", "Dictation history is off", False),
                               ("action", "turn-on", "Turn On in Whisper ASR…")])
        empty = core.recent_menu({"kind": "list", "items": [], "keep_history": True})
        self.assertEqual(empty[0], ("note", "No dictations yet", False))
        self.assertEqual(empty[-1], ("action", "history", "Open Dictation History…"))

    def test_classify_errors(self):
        self.assertEqual(core.classify_dictations(0, None), {"kind": "unreachable"})
        self.assertEqual(core.classify_dictations(401, None)["message"], "wrong password")
        self.assertIn("no dictation history", core.classify_dictations(404, None)["message"])
        self.assertEqual(core.classify_dictations(200, {"nope": 1})["kind"], "failed")

    def test_copied_pill(self):
        self.assertEqual(core.recent_copy_pill({"app": "Mail", "time": "13:21"}), "Copied · Mail 13:21")

    def test_answered_id(self):
        self.assertEqual(core.answered_dictation_id({"x-dictation-id": SAMPLE_ID}), SAMPLE_ID)
        self.assertEqual(core.answered_dictation_id({"X-Dictation-Id": f" {SAMPLE_ID} "}), SAMPLE_ID)
        self.assertIsNone(core.answered_dictation_id({"X-Dictation-Id": "bad id"}))
        self.assertIsNone(core.answered_dictation_id({}))
        self.assertIsNone(core.answered_dictation_id(None))

    def test_round_half_up(self):
        self.assertEqual(core.report_body(total_sec=3.45)["total_sec"], 3.5)
        self.assertEqual(core.report_body(total_sec=-1)["total_sec"], 0.0)

    def test_headers(self):
        h = core.audio_headers(SAMPLE_ID, "translate", "ar")
        self.assertEqual(h, {"X-Dictation-Id": SAMPLE_ID, "X-Dictation-Client": f"linux/{core.VERSION}",
                             "X-Dictation-Mode": "translate", "X-Dictation-Target": "ar"})
        self.assertNotIn("X-Dictation-Target", core.audio_headers(SAMPLE_ID, "dictate", "ar"))
        self.assertEqual(core.audio_headers("bad", "dictate"), {})
        self.assertEqual(core.text_headers(SAMPLE_ID), {"X-Dictation-Id": SAMPLE_ID})
        self.assertEqual(core.text_headers(None), {})


class HistoryEngine(Sandbox):
    """The take's id, the headers on each call, the report, the failed take on disk."""

    def test_headers_on_the_upload_and_the_report(self):
        reports = []
        with RouteApp() as app:
            engine = self.engine(app.url, reports=reports)
            result = self.take(engine)
            self.assertEqual(result.outcome, "text")
            upload = app.find("POST", "/v1/audio/transcriptions")[0]["headers"]
            self.assertTrue(core.is_dictation_id(upload["x-dictation-id"]))
            self.assertEqual(upload["x-dictation-client"], f"linux/{core.VERSION}")
            self.assertEqual(upload["x-dictation-mode"], "dictate")
            self.assertNotIn("x-dictation-target", upload)
            self.assertNotIn("x-dictation-app-id", upload)
            done = engine.complete_delivery(result, "typed")
            self.assertEqual(done.outcome, "done-typed")
        self.assertEqual(len(reports), 1)
        rid, body = reports[0]
        self.assertEqual(rid, upload["x-dictation-id"])
        self.assertEqual(body["paste"], {"status": "pasted", "via": "typed"})
        self.assertEqual(body["delivered"], "spoken")
        self.assertIn("total_sec", body)

    def test_no_id_in_the_answer_means_no_report(self):
        reports = []
        with RouteApp(history=False) as app:
            engine = self.engine(app.url, reports=reports)
            result = self.take(engine)
            engine.complete_delivery(result, "pasted")
        self.assertEqual(reports, [])
        self.assertEqual(engine.answered_id, "")

    def test_the_server_replaced_id_is_used_after_the_upload(self):
        reports = []
        replaced = "01JC0000000000000000000000"
        with RouteApp(replace_id=replaced) as app:
            engine = self.engine(app.url, reports=reports, cleanup="on")
            result = self.take(engine)
            cleanup = app.find("POST", "/v1/text/cleanup")[0]["headers"]
            engine.complete_delivery(result, "portal-pasted")
        self.assertEqual(cleanup["x-dictation-id"], replaced)
        self.assertEqual(reports[0][0], replaced)
        self.assertEqual(reports[0][1]["paste"], {"status": "pasted", "via": "portal"})
        self.assertEqual(reports[0][1]["delivered"], "cleaned")

    def test_translate_headers_and_text_call(self):
        reports = []
        with RouteApp() as app:
            engine = self.engine(app.url, mode="translate", reports=reports, translate_target="ar")
            result = self.take(engine)
            upload = app.find("POST", "/v1/audio/transcriptions")[0]["headers"]
            translate = app.find("POST", "/v1/text/translate")[0]["headers"]
            engine.complete_delivery(result, "copied")
        self.assertEqual((upload["x-dictation-mode"], upload["x-dictation-target"]), ("translate", "ar"))
        self.assertEqual(translate["x-dictation-id"], upload["x-dictation-id"])
        self.assertNotIn("x-dictation-client", translate)
        self.assertEqual(reports[0][1]["paste"], {"status": "copied", "via": "clipboard", "reason": "access"})
        self.assertEqual(reports[0][1]["delivered"], "translated")

    def test_as_spoken_is_reported(self):
        reports = []
        with RouteApp() as app:
            def slow(_request):
                time.sleep(1.0)
                return 200, {"text": "late", "cleaned": True}
            app.routes[("POST", "/v1/text/cleanup")] = slow
            engine = self.engine(app.url, reports=reports, cleanup="on")
            self.assertIsNone(engine.start())
            time.sleep(0.15)
            threading.Timer(0.3, engine.paste_as_spoken).start()
            result = engine.finish()
            engine.complete_delivery(result, "typed")
        self.assertEqual(reports[0][1]["cleanup"], {"status": "as-spoken"})

    def test_client_timeout_is_reported(self):
        reports = []
        with RouteApp() as app:
            def slow(_request):
                time.sleep(1.5)
                return 200, {"text": "late", "cleaned": True}
            app.routes[("POST", "/v1/text/cleanup")] = slow
            engine = self.engine(app.url, reports=reports, cleanup="on")
            engine.cleanup_deadline = 0.4
            result = self.take(engine)
            self.assertEqual(result.fallback, "too-slow")
            done = engine.complete_delivery(result, "typed")
        self.assertEqual(done.outcome, "done-typed-raw")
        body = reports[0][1]
        self.assertEqual(body["cleanup"]["status"], "client-timeout")
        self.assertEqual(body["delivered"], "spoken")

    def test_a_failing_reporter_never_changes_the_take(self):
        with RouteApp() as app:
            engine = core.TakeEngine(self.config(app.url), logger=self.logger, notifier=lambda *a, **k: True,
                                     reporter=lambda *a: 1 / 0)
            result = self.take(engine)
            done = engine.complete_delivery(result, "typed")
        self.assertEqual(done.outcome, "done-typed")
        self.assertTrue(any("report: skipped" in line for line in self.lines))

    def test_the_failed_take_keeps_its_id_on_disk(self):
        with RouteApp(audio_code=503) as app:
            engine = self.engine(app.url)
            result = self.take(engine)
            self.assertEqual(result.outcome, "worker-offline")
            first = app.find("POST", "/v1/audio/")[0]["headers"]["x-dictation-id"]
        kept = core.load_failed_take()
        self.assertEqual(kept["id"], first)
        self.assertEqual(kept["mode"], "dictate")
        for path in (core.failed_wav_path(), core.failed_meta_path()):
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, path)
        # Retry (same run) and Retry after a restart both re-send the SAME id.
        with RouteApp() as app:
            engine.refresh_connection(self.config(app.url))
            retried = engine.retry()
            self.assertEqual(retried.outcome, "text")
            self.assertEqual(app.find("POST", "/v1/audio/")[0]["headers"]["x-dictation-id"], first)
        self.assertIsNone(core.load_failed_take())          # delivered: the kept take and its id are gone

    def test_retry_after_a_restart_reuses_the_id(self):
        with RouteApp(audio_code=503) as app:
            self.take(self.engine(app.url, mode="translate"))
            first = app.find("POST", "/v1/audio/")[0]["headers"]["x-dictation-id"]
        reports = []
        with RouteApp() as app:
            fresh = self.engine(app.url, reports=reports)       # a new run: nothing in memory
            self.assertFalse(fresh.can_retry)
            self.assertTrue(fresh.adopt_failed_take())
            self.assertTrue(fresh.can_retry)
            result = fresh.retry()
            sent = app.find("POST", "/v1/audio/")[0]["headers"]
            fresh.complete_delivery(result, "typed")
        self.assertEqual(sent["x-dictation-id"], first)
        self.assertEqual(sent["x-dictation-mode"], "translate")
        self.assertEqual(reports[0][0], first)

    def test_a_new_failure_replaces_the_old_id(self):
        with RouteApp(audio_code=503) as app:
            self.take(self.engine(app.url))
            self.take(self.engine(app.url))
            second = app.find("POST", "/v1/audio/")[1]["headers"]["x-dictation-id"]
        self.assertEqual(core.load_failed_take()["id"], second)

    def test_edit_and_assistant_takes_are_not_adopted(self):
        os.makedirs(core.state_dir(), exist_ok=True)
        with open(core.failed_wav_path(), "wb") as handle:
            handle.write(b"\0" * 400)
        core.save_failed_meta(SAMPLE_ID, "edit")
        self.assertFalse(core.TakeEngine(core.Config(), logger=self.logger).adopt_failed_take())

    def test_mismatched_files_are_not_a_take(self):
        core.save_failed_meta(SAMPLE_ID, "dictate")
        self.assertIsNone(core.load_failed_take())          # no wav
        os.makedirs(core.state_dir(), exist_ok=True)
        with open(core.failed_meta_path(), "w", encoding="utf-8") as handle:
            handle.write('{"id": "bad"}')
        self.assertIsNone(core.load_failed_take())

    def test_the_log_never_carries_the_text(self):
        with RouteApp(text="the secret sentence") as app:
            engine = core.TakeEngine(self.config(app.url), logger=self.logger, notifier=lambda *a, **k: True)
            result = self.take(engine)
            engine.complete_delivery(result, "typed")
            time.sleep(0.3)                                    # the real fire-and-forget report
            reported = app.find("POST", "/v1/dictations/")
        self.assertEqual(len(reported), 1)
        self.assertNotIn("secret", " ".join(self.lines))
        self.assertNotIn(b"secret", reported[0]["body"])

    def test_recent_fetch(self):
        with RouteApp() as app:
            app.routes[("GET", "/v1/dictations")] = lambda r: (200, DICTATION["list"]["answer"])
            state = core.fetch_recent_dictations(self.config(app.url))
            self.assertEqual(app.requests[-1]["path"], "/v1/dictations?limit=5")
        self.assertEqual(state["kind"], "list")
        self.assertEqual(len(state["items"]), 6)
        self.assertEqual(core.fetch_recent_dictations(self.config(core.closed_port_url())), {"kind": "unreachable"})


# =========================================================================== item 2 — tone per app
TONES = vectors("tones.json")


class ToneVectors(Sandbox):
    """dictate/testdata/tones.json, the Linux half."""

    def test_styles_and_titles(self):
        self.assertEqual(list(core.CLEANUP_STYLES), sorted(TONES["config"]["styles"], key=core.CLEANUP_STYLES.index))
        self.assertEqual(set(core.CLEANUP_STYLES), set(TONES["config"]["styles"]))
        self.assertEqual(core.CLEANUP_STYLE_TITLES, TONES["config"]["titles"])
        for style, title in TONES["config"]["titles"].items():
            self.assertEqual(core.cleanup_style_title(style), title)

    def test_config_files(self):
        for case in TONES["config"]["files"]:
            os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
            with open(core.config_path(), "w", encoding="utf-8") as handle:
                handle.write("APP_URL=http://127.0.0.1:8010\n" + case["text"])
            os.chmod(core.config_path(), 0o600)
            self.assertEqual(core.Config.load().cleanup_style, case["expect"], case["name"])

    def test_new_setup_is_per_app(self):
        self.assertFalse(os.path.exists(core.config_path()))
        self.assertEqual(core.Config.load().cleanup_style, TONES["config"]["new_setup"]["CLEANUP_STYLE"])
        self.assertEqual(core.Config().cleanup_style, "light")     # cleanup.json's own defaults stay light

    def test_sites_are_the_app_list(self):
        self.assertEqual([s["key"] for s in core.SITES], [s["key"] for s in TONES["sites"]])
        for mine, theirs in zip(core.SITES, TONES["sites"]):
            self.assertEqual((mine["name"], mine["category"], list(mine["tails"]), mine["tail_prefix"],
                              mine["bar_head"]),
                             (theirs["name"], theirs["category"], theirs["tails"], theirs.get("tail_prefix"),
                              bool(theirs.get("bar_head"))))

    def test_titles(self):
        for case in TONES["titles"]:
            self.assertEqual(core.site_from_title(case["title"]), case["site"], case["title"])

    def test_linux_browsers(self):
        self.assertEqual(list(core.LINUX_BROWSERS), TONES["browsers"]["linux"])
        self.assertTrue(core.is_linux_browser("Firefox"))
        self.assertTrue(core.is_linux_browser("org.mozilla.firefox"))
        self.assertFalse(core.is_linux_browser("org.kde.konsole"))
        self.assertFalse(core.is_linux_browser(None))

    def test_only_browsers_get_a_site(self):
        """tones.json `apps`, with the Linux ids: a non-browser never gets a site, whatever its title says."""
        linux_id = {"com.google.Chrome": "google-chrome", "com.apple.safari": "firefox",
                    "com.microsoft.edgemac": "microsoft-edge", "com.apple.mail": "org.kde.kmail2",
                    "com.tinyspeck.slackmacgap": "slack"}
        for case in TONES["apps"]:
            app_id = linux_id.get(case["app_id"]) if case["app_id"] else None
            self.assertEqual(core.site_for_window(app_id, "", case["title"]), case["site"], case)

    def test_category_is_sent_raw(self):
        """QA B1: the server matches the `;` tokens of the raw string — Linux never percent-encodes the category."""
        self.assertEqual(core.category_header("Development;IDE;"), "Development;IDE;")
        self.assertEqual(core.category_header("  Office;Email;\n"), "Office;Email;")
        self.assertEqual(core.category_header("Qt;KDE;Utility;Text\u00e9Editor;<x>"), "Qt;KDE;Utility;TextEditor;x")
        self.assertEqual(core.category_header("x" * 90), "x" * 80)
        for bad in ("", "   ", "\u00e9\u00e9", None, 3):
            self.assertIsNone(core.category_header(bad), bad)

    def test_categories(self):
        for case in TONES["categories"]["cases"]:
            info = case["info"]
            value = info.get("LSApplicationCategoryType") if isinstance(info, dict) else None
            self.assertEqual(core.label_header(value, core.APP_CATEGORY_LIMIT), case["header"], case)

    def test_answers(self):
        app = gui()
        for case in TONES["answers"]:
            result = core.classify_cleanup(case["status"], json.dumps(case["body"]).encode())
            self.assertEqual(result.text, case["pasted"], case["name"])
            self.assertIn(result.kind, ("cleaned", "guarded"), case["name"])
            if app is not None:
                pill = app.pill_model("done-pasted", text=result.text, cleaned=result.kind == "cleaned")
                self.assertEqual(pill.line1, case["pill"], case["name"])

    def test_app_headers(self):
        app = core.DictationApp(id="org.kde.konsole", name="Konsole", category="System;TerminalEmulator;",
                                site="nope")
        self.assertEqual(core.app_headers(app), {"X-Dictation-App-Id": "org.kde.konsole",
                                                 "X-Dictation-App-Name": "Konsole",
                                                 "X-Dictation-App-Category": "System;TerminalEmulator;"})
        self.assertEqual(core.app_headers(core.DictationApp(id="firefox", site="gmail"))["X-Dictation-Site"], "gmail")
        self.assertEqual(core.app_headers(None), {})


class ActiveWindowPure(Sandbox):
    def test_backend(self):
        for env, expect in (
                ({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE"}, "kwin"),
                ({"XDG_SESSION_TYPE": "wayland", "DESKTOP_SESSION": "plasmawayland"}, "kwin"),
                ({"XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "GNOME", "DISPLAY": ":0"}, "none"),
                ({"WAYLAND_DISPLAY": "wayland-0", "XDG_CURRENT_DESKTOP": "KDE"}, "kwin"),
                ({"XDG_SESSION_TYPE": "x11", "XDG_CURRENT_DESKTOP": "KDE"}, "x11"),
                ({"DISPLAY": ":0"}, "x11"),
                ({}, "none")):
            self.assertEqual(core.active_window_backend(env), expect, env)

    def test_kwin_script_escapes_and_asks_for_a_caption_only_from_browsers(self):
        script = core.kwin_active_window_script(':1.42"); evil(', 'tok"en')
        self.assertIn(json.dumps(':1.42"); evil('), script)
        self.assertIn(json.dumps('tok"en'), script)
        self.assertIn("workspace.activeWindow", script)
        self.assertIn("workspace.activeClient", script)                  # Plasma 5
        self.assertIn("var caption = (w && browser) ? String(w.caption || '') : '';", script)
        self.assertIn(json.dumps(core.KWIN_REPORT_PATH), script)
        self.assertIn('"firefox"', script)

    def write_desktop(self, name, text, base=None):
        base = base or os.path.join(self.tmp, "data", "applications")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, name), "w", encoding="utf-8") as handle:
            handle.write(text)
        return base

    def test_desktop_entry(self):
        text = ("[Desktop Entry]\nName=Konsole\nName[de]=Konsole DE\nCategories=Qt;KDE;System;TerminalEmulator;\n"
                "StartupWMClass=konsole\n\n[Desktop Action New]\nName=New Window\n")
        self.assertEqual(core.parse_desktop_entry(text), {"Name": "Konsole",
                                                          "Categories": "Qt;KDE;System;TerminalEmulator;",
                                                          "StartupWMClass": "konsole"})

    def test_window_app_by_desktop_name_class_and_wmclass(self):
        apps = self.write_desktop("org.kde.konsole.desktop",
                                  "[Desktop Entry]\nName=Konsole\nCategories=Qt;KDE;System;TerminalEmulator;\n")
        self.write_desktop("code.desktop", "[Desktop Entry]\nName=Visual Studio Code\nCategories=Development;IDE;\n"
                                           "StartupWMClass=Code\n")
        dirs = [apps]
        konsole = core.window_app("konsole", "org.kde.konsole", "user@host: ~", dirs)
        self.assertEqual(konsole, core.DictationApp("org.kde.konsole", "Konsole", "Qt;KDE;System;TerminalEmulator;",
                                                    None))
        code = core.window_app("Code", "", "", dirs)                 # X11: only the class, found by StartupWMClass
        self.assertEqual((code.id, code.name, code.category), ("code", "Visual Studio Code", "Development;IDE;"))
        bare = core.window_app("someapp", "", "", dirs)
        self.assertEqual(bare, core.DictationApp("someapp", None, None, None))
        self.assertIsNone(core.window_app("", "", "Inbox - Gmail", dirs))

    def test_window_app_ids_ending_in_desktop_and_reverse_dns(self):
        apps = self.write_desktop("org.telegram.desktop.desktop",
                                  "[Desktop Entry]\nName=Telegram\nCategories=Chat;Network;InstantMessaging;\n")
        self.write_desktop("lmstudio.desktop", "[Desktop Entry]\nName=LM Studio\n"
                                               "Categories=Development;ArtificialIntelligence;\nStartupWMClass=LM-Studio\n")
        self.write_desktop("org.kde.kate.desktop", "[Desktop Entry]\nName=Kate\nCategories=Qt;KDE;Development;\n")
        dirs = [apps]
        tg = core.window_app("org.telegram.desktop", "org.telegram.desktop", "", dirs)
        self.assertEqual((tg.id, tg.name), ("org.telegram.desktop", "Telegram"))
        lm = core.window_app("ai.elementlabs.lmstudio", "ai.elementlabs.lmstudio", "", dirs)
        self.assertEqual((lm.id, lm.name, lm.category),
                         ("ai.elementlabs.lmstudio", "LM Studio", "Development;ArtificialIntelligence;"))
        x11 = core.window_app("LM-Studio", "", "", dirs)            # X11: the class, by StartupWMClass
        self.assertEqual(x11.name, "LM Studio")
        kate = core.window_app("org.kde.kate", "org.kde.kate.desktop", "", dirs)   # a suffix on the name still works
        self.assertEqual((kate.id, kate.name), ("org.kde.kate", "Kate"))
        self.assertIsNone(core.window_app("com.example.nothing", "", "", dirs).name)
        self.assertIsNone(core.window_app("two.parts", "", "", dirs).name)   # no short-name guess for x.y

    def test_a_browser_window_gets_only_the_site_key(self):
        apps = self.write_desktop("firefox.desktop", "[Desktop Entry]\nName=Firefox\nCategories=Network;WebBrowser;\n")
        app = core.window_app("firefox", "firefox", "Inbox (3) - someone@example.com - Gmail — Mozilla Firefox",
                              [apps])
        self.assertEqual(app.site, "gmail")
        headers = core.app_headers(app)
        self.assertEqual(headers["X-Dictation-Site"], "gmail")
        self.assertNotIn("someone", json.dumps(headers))

    def test_xprop_parsing(self):
        self.assertEqual(core.parse_xprop_active("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007"), "0x3a00007")
        self.assertIsNone(core.parse_xprop_active("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0"))
        self.assertIsNone(core.parse_xprop_active(""))
        props = ('WM_CLASS(STRING) = "Navigator", "firefox"\n'
                 '_NET_WM_NAME(UTF8_STRING) = "Inbox \\"x\\" - Gmail"\n')
        self.assertEqual(core.parse_xprop_window(props), ("firefox", 'Inbox "x" - Gmail'))

    def test_x11_lookup_with_fake_tools(self):
        from types import SimpleNamespace
        answers = {("xprop", "-root"): b"_NET_ACTIVE_WINDOW(WINDOW): window id # 0x1c00004\n",
                   ("xprop", "-id"): b'WM_CLASS(STRING) = "konsole", "konsole"\n_NET_WM_NAME(UTF8_STRING) = "t"\n'}

        def run(argv, **_kw):
            return SimpleNamespace(returncode=0, stdout=answers[(argv[0], argv[1])])
        self.assertEqual(core.x11_active_window(run=run, which=lambda name: name == "xprop"), ("konsole", "t"))

        def xdotool(argv, **_kw):
            return SimpleNamespace(returncode=0, stdout=b"Code\n")
        self.assertEqual(core.x11_active_window(run=xdotool, which=lambda name: name == "xdotool"), ("Code", ""))
        self.assertIsNone(core.x11_active_window(run=run, which=lambda name: False))


class ToneEngine(Sandbox):
    def test_auto_sends_the_app_on_the_text_calls(self):
        app = core.DictationApp(id="org.kde.kmail2", name="KMail", category="Office;Email;")
        with RouteApp() as fake:
            engine = self.engine(fake.url, cleanup="on", cleanup_style="auto")
            engine.app = app
            result = self.take(engine)
            upload = fake.find("POST", "/v1/audio/")[0]["headers"]
            cleanup = fake.find("POST", "/v1/text/cleanup")[0]
        self.assertEqual(result.text, "[cleaned] hello from dictation")
        for headers in (upload, cleanup["headers"]):
            self.assertEqual(headers["x-dictation-app-id"], "org.kde.kmail2")
            self.assertEqual(headers["x-dictation-app-name"], "KMail")
            self.assertEqual(headers["x-dictation-app-category"], "Office;Email;")     # unencoded on the wire
        self.assertEqual(json.loads(cleanup["body"])["style"], "auto")

    def test_an_explicit_style_sends_no_app_on_the_text_call(self):
        with RouteApp() as fake:
            engine = self.engine(fake.url, cleanup="on", cleanup_style="formal")
            engine.app = core.DictationApp(id="org.kde.kmail2")
            self.take(engine)
            cleanup = fake.find("POST", "/v1/text/cleanup")[0]["headers"]
            upload = fake.find("POST", "/v1/audio/")[0]["headers"]
        self.assertNotIn("x-dictation-app-id", cleanup)
        self.assertEqual(upload["x-dictation-app-id"], "org.kde.kmail2")     # the upload always labels the take

    def test_tone_off_pastes_the_words_silently(self):
        body = TONES["answers"][0]["body"]
        with RouteApp(text=body["text"]) as fake:
            fake.routes[("POST", "/v1/text/cleanup")] = lambda r: (200, body)
            result = self.take(self.engine(fake.url, cleanup="on", cleanup_style="auto"))
        self.assertEqual((result.outcome, result.text, result.fallback, result.cleaned),
                         ("text", body["text"], "", False))

    def test_an_older_app_refusing_auto_gets_light_once(self):
        styles = []
        with RouteApp() as fake:
            def cleanup(request):
                style = json.loads(request["body"])["style"]
                styles.append(style)
                if style == "auto":
                    return 422, {"error": "bad style", "code": "bad_style", "detail": "style must be light…"}
                return 200, {"text": "Cleaned.", "cleaned": True, "model": "m"}
            fake.routes[("POST", "/v1/text/cleanup")] = cleanup
            result = self.take(self.engine(fake.url, cleanup="on", cleanup_style="auto"))
        self.assertEqual(styles, ["auto", "light"])
        self.assertEqual((result.text, result.cleaned), ("Cleaned.", True))
        self.assertTrue(any("no Per app style" in line for line in self.lines))

    def test_translate_with_auto(self):
        with RouteApp() as fake:
            sent = []

            def translate(request):
                sent.append(request)
                return 200, {"text": "مرحبا", "skipped": False, "style": "casual"}
            fake.routes[("POST", "/v1/text/translate")] = translate
            engine = self.engine(fake.url, mode="translate", cleanup="on", cleanup_style="auto",
                                 translate_target="ar")
            engine.app = core.DictationApp(id="slack")
            self.take(engine)
        self.assertEqual(json.loads(sent[0]["body"])["style"], "auto")
        self.assertEqual(sent[0]["headers"]["x-dictation-app-id"], "slack")


# =========================================================================== item 3 — edit by voice
EDIT = vectors("edit.json")
SELECTED = "hey can u send me the file by tmrw thx"


def strip_via(body):
    """The Mac's report bodies carry `edit.via` (ax | copy); Linux reads the primary selection and sends none."""
    if body is None:
        return None
    body = json.loads(json.dumps(body).replace('"cmd-v"', '"ctrl-v"'))
    edit = body.get("edit")
    if isinstance(edit, dict):
        edit.pop("via", None)
        if not edit:
            del body["edit"]
    return body or None


class EditVectors(unittest.TestCase):
    def test_defaults_and_limits(self):
        self.assertEqual(core.ACTION_DEFAULTS["edit"], EDIT["defaults"]["linux"])
        limits = EDIT["limits"]
        self.assertEqual((core.EDIT_MAX_TEXT_CHARS, core.EDIT_TIMEOUT_DEFAULT, core.EDIT_TIMEOUT_RANGE,
                          core.EDIT_CLIENT_SLACK, core.EDIT_PREVIEW_CHARS, core.EDIT_MAX_INSTRUCTION_CHARS),
                         (limits["max_text_chars"], limits["timeout_default"],
                          (limits["timeout_min"], limits["timeout_max"]), limits["client_slack_sec"],
                          limits["preview_chars"], limits["max_instruction_chars"]))

    def test_timeout_conf(self):
        for case in EDIT["timeout_conf"]:
            self.assertEqual(core.parse_edit_timeout(case["raw"]), case["seconds"], case)

    def test_copy_only(self):
        self.assertEqual(list(core.EDIT_COPY_ONLY), EDIT["copy_only"]["linux"])
        for app_id in EDIT["copy_only"]["linux"]:
            self.assertTrue(core.is_copy_only_app(app_id), app_id)
            self.assertTrue(core.is_copy_only_app(app_id.upper()), app_id)
        for app_id in EDIT["copy_only"]["not"]:
            self.assertFalse(core.is_copy_only_app(app_id), app_id)

    def test_previews(self):
        for case in EDIT["previews"]:
            self.assertEqual(core.selection_preview(case["text"]), case["pill"], case)

    def test_instruction_cap(self):
        for case in EDIT["instruction_cap"]:
            self.assertEqual(core.shorten_instruction(case["say"]), case["sent"], case["say"][:30])

    def test_answers(self):
        for case in EDIT["answers"]:
            result = core.classify_edit(case["status"], json.dumps(case["body"]).encode())
            kind = case["kind"].replace("too_slow", "too_slow")
            self.assertEqual(result.kind, kind, case["name"])
            for key in ("text", "op", "reason", "code"):
                if key in case:
                    self.assertEqual(getattr(result, key), case[key], (case["name"], key))
            if "rejected" in case:
                self.assertEqual(result.rejected, case["rejected"], case["name"])

    def test_reasons(self):
        for case in EDIT["reasons"]:
            self.assertEqual(core.edit_reason_words(case["reason"], case["op"]), case["words"], case)

    def test_reports(self):
        """edit.json `reports` through the Linux mapping (no `edit.via`: the primary selection is neither ax nor
        copy). A take whose only news is `via` sends nothing on Linux."""
        for case in EDIT["reports"]:
            outcome = case["outcome"]
            if outcome == "edit-timeout":
                body = core.report_body(delivered="none", edit="client-timeout")
            elif outcome == "edit-unchanged":
                body = None
            elif outcome == "done-copied":
                body = core.delivery_report("done-copied", "copied", delivered="spoken")
            else:
                reason = core.EDIT_COPY_REASONS.get(case.get("copy_reason", "access"), "access")
                kept = "kept-original" if outcome == "done-edit-copied" and reason != "access" else None
                body = core.delivery_report(outcome, "pasted" if outcome == "done-edited" else "copied",
                                            delivered="edited", copy_reason=reason, edit_status=kept)
            self.assertEqual(body, strip_via(case["body"]), case["name"])

    def test_via_is_primary(self):
        self.assertEqual(core.EDIT_VIA, "primary")

    def test_body(self):
        self.assertEqual(json.loads(core.edit_body(" a\n", "make it formal", 500)),
                         {"text": " a\n", "instruction": "make it formal", "timeout_sec": 120})

    def test_extra_entry(self):
        text = core.extra_entry_text("edit", "/home/you/.local/bin/whisper-dictate", "Meta+Alt+E")
        self.assertIn('Exec="/home/you/.local/bin/whisper-dictate" --edit', text)
        self.assertIn("X-KDE-Shortcuts=Meta+Alt+E", text)
        self.assertIn("NoDisplay=true", text)
        self.assertNotIn("X-KDE-Shortcuts", core.extra_entry_text("edit", "/x", "RightCtrl"))
        self.assertNotIn("X-KDE-Shortcuts", core.extra_entry_text("edit", "/x", "not a chord!"))


class SelectionReading(unittest.TestCase):
    @staticmethod
    def runner(answers):
        from types import SimpleNamespace
        calls = []

        def run(argv, **_kw):
            calls.append(argv)
            key = " ".join(argv[:3]) if argv[0] == "wl-paste" else " ".join(argv[:5])
            code, out = answers.get(key, (1, b""))
            return SimpleNamespace(returncode=code, stdout=out)
        return run, calls

    def test_wayland(self):
        run, calls = self.runner({"wl-paste --primary --list-types": (0, b"text/plain\nUTF8_STRING\n"),
                                  "wl-paste --primary --no-newline": (0, SELECTED.encode())})
        read = core.read_primary_selection({"WAYLAND_DISPLAY": "wayland-0"}, run, lambda n: n == "wl-paste")
        self.assertEqual((read.kind, read.text), ("found", SELECTED))
        self.assertIn(["wl-paste", "--primary", "--no-newline", "--type", "text"], calls)

    def test_a_password_managers_entry_is_never_read(self):
        run, calls = self.runner({"wl-paste --primary --list-types": (0, b"text/plain\nx-kde-passwordManagerHint\n")})
        read = core.read_primary_selection({"WAYLAND_DISPLAY": "wayland-0"}, run, lambda n: True)
        self.assertEqual(read.kind, "secure")
        self.assertEqual(len(calls), 1)

    def test_empty_long_and_missing(self):
        run, _ = self.runner({"wl-paste --primary --list-types": (1, b"")})
        self.assertEqual(core.read_primary_selection({"WAYLAND_DISPLAY": "w"}, run, lambda n: True).kind, "empty")
        run, _ = self.runner({"wl-paste --primary --no-newline": (0, b"   \n")})
        self.assertEqual(core.read_primary_selection({"WAYLAND_DISPLAY": "w"}, run, lambda n: True).kind, "empty")
        run, _ = self.runner({"wl-paste --primary --no-newline": (0, b"x" * 20001)})
        self.assertEqual(core.read_primary_selection({"WAYLAND_DISPLAY": "w"}, run, lambda n: True).kind, "too-long")
        self.assertEqual(core.read_primary_selection({}, run, lambda n: True).kind, "unavailable")
        self.assertEqual(core.read_primary_selection({"WAYLAND_DISPLAY": "w"}, run, lambda n: False).kind,
                         "unavailable")

    def test_x11(self):
        run, calls = self.runner({"xclip -selection primary -o -t": (0, b"UTF8_STRING\n"),
                                  "xclip -selection primary -o": (0, "مرحبا كيف الحال".encode())})
        read = core.read_primary_selection({"DISPLAY": ":0"}, run, lambda n: n == "xclip")
        self.assertEqual((read.kind, read.text), ("found", "مرحبا كيف الحال"))


class EditEngine(Sandbox):
    def edit_app(self, fake, answer=None):
        sent = []

        def route(request):
            sent.append(request)
            return answer(request) if answer else (200, {"text": "Could you send me the file by tomorrow? Thanks.",
                                                         "edited": True, "op": "formal", "model": "m"})
        fake.routes[("POST", "/v1/text/edit")] = route
        return sent

    def edit_take(self, fake, *, selection=SELECTED, reports=None, verifier=None, app=None, **config):
        engine = self.engine(fake.url, mode="edit", reports=reports, **config)
        engine.app = app
        engine.edit_verifier = verifier
        self.assertIsNone(engine.start())
        engine.set_selection(core.SelectionRead("found", selection) if selection else core.SelectionRead("empty"))
        time.sleep(0.15)
        return engine, engine.finish()

    def test_pasted_over_the_selection(self):
        reports = []
        app = core.DictationApp(id="org.kde.kate", name="Kate")
        with RouteApp(text="make it formal") as fake:
            sent = self.edit_app(fake)
            engine, result = self.edit_take(fake, reports=reports, app=app, verifier=lambda s, a: "", cleanup="on")
            upload = fake.find("POST", "/v1/audio/")[0]["headers"]
            self.assertFalse(fake.find("POST", "/v1/text/cleanup"))       # an edit is never cleaned up
        self.assertEqual(upload["x-dictation-mode"], "edit")
        body = json.loads(sent[0]["body"])
        self.assertEqual(body, {"text": SELECTED, "instruction": "make it formal", "timeout_sec": 30})
        self.assertEqual(sent[0]["headers"]["x-dictation-id"], upload["x-dictation-id"])
        self.assertEqual(sent[0]["headers"]["x-dictation-app-id"], "org.kde.kate")
        self.assertEqual((result.outcome, result.edit, result.copy_reason, result.transcript),
                         ("text", True, "", SELECTED))
        done = engine.complete_delivery(result, "portal-pasted")
        self.assertEqual((done.outcome, engine.state), ("done-edited", "done-edited"))
        self.assertEqual(reports[-1][1], {"paste": {"status": "pasted", "via": "portal"}, "delivered": "edited",
                                          "edit": {"via": "primary"}, "total_sec": reports[-1][1]["total_sec"]})

    def test_a_terminal_gets_a_copy(self):
        reports = []
        with RouteApp(text="shorter") as fake:
            self.edit_app(fake)
            engine, result = self.edit_take(fake, reports=reports, app=core.DictationApp(id="org.kde.konsole"))
        self.assertEqual(result.copy_reason, "terminal")         # no verifier: the copy-only list still applies
        done = engine.complete_edit_copy(result, True)
        self.assertEqual(done.outcome, "done-edit-copied")
        body = reports[-1][1]
        self.assertEqual(body["paste"], {"status": "copied", "via": "clipboard", "reason": "terminal"})
        self.assertEqual(body["edit"], {"status": "kept-original", "via": "primary"})
        self.assertEqual(body["delivered"], "edited")

    def test_a_moved_selection_gets_a_copy(self):
        with RouteApp(text="shorter") as fake:
            self.edit_app(fake)
            engine, result = self.edit_take(fake, verifier=lambda s, a: "moved")
        self.assertEqual(result.copy_reason, "moved")
        self.assertEqual(engine.complete_edit_copy(result, False).outcome, "typing-failed")

    def test_no_selection_sends_nothing(self):
        with RouteApp() as fake:
            sent = self.edit_app(fake)
            _engine, result = self.edit_take(fake, selection="")
            self.assertFalse(fake.find("POST", "/v1/audio/"))
        self.assertEqual(result.outcome, "edit-no-selection")
        self.assertEqual(sent, [])

    def test_a_refusal_at_the_press_stops_the_recording(self):
        with RouteApp() as fake:
            engine = self.engine(fake.url, mode="edit")
            self.assertIsNone(engine.start())
            engine.set_selection(core.SelectionRead("secure"))
            result = engine.abort_edit()
        self.assertEqual((result.outcome, engine.state), ("edit-secure", "edit-secure"))
        self.assertFalse(engine._lock.held)
        self.assertFalse(os.path.exists(engine.wav_path))

    def test_unchanged_offers_the_refused_rewrite_and_reports_only_the_via(self):
        reports = []
        with RouteApp(text="casual") as fake:
            self.edit_app(fake, lambda r: (200, {"text": SELECTED, "edited": False, "reason": "guard:language",
                                                 "op": "casual", "rejected_text": "le texte"}))
            engine, result = self.edit_take(fake, reports=reports)
        self.assertEqual((result.outcome, result.rejected, result.fallback_reason, result.message),
                         ("edit-unchanged", "le texte", "guard:language", "Changed the language"))
        self.assertEqual([body for _id, body in reports], [{"edit": {"via": "primary"}}])
        self.assertFalse(engine._lock.held)

    def test_not_an_edit_and_no_text_model(self):
        with RouteApp(text="what time is it") as fake:
            self.edit_app(fake, lambda r: (422, {"error": "x", "code": "not_an_edit", "detail": "x"}))
            _e, result = self.edit_take(fake)
        self.assertEqual(result.outcome, "edit-not-an-edit")
        with RouteApp(text="formal") as fake:
            self.edit_app(fake, lambda r: (409, {"error": "No text model", "code": "no_text_model"}))
            _e, result = self.edit_take(fake)
        self.assertEqual((result.outcome, result.code), ("edit-failed", "no_text_model"))

    def test_the_client_gives_up_then_retry_reuses_selection_and_instruction(self):
        reports = []
        with RouteApp(text="make it shorter") as fake:
            def slow(_request):
                time.sleep(1.2)
                return 200, {"text": "late", "edited": True}
            sent = self.edit_app(fake, slow)
            engine = self.engine(fake.url, mode="edit", reports=reports)
            engine.edit_deadline = 0.3
            self.assertIsNone(engine.start())
            engine.set_selection(core.SelectionRead("found", SELECTED))
            time.sleep(0.15)
            result = engine.finish()
            self.assertEqual(result.outcome, "edit-timeout")
            self.assertEqual(reports[-1][1], {"delivered": "none", "edit": {"status": "client-timeout",
                                                                            "via": "primary"}})
            self.assertTrue(engine.can_retry)
            fake.routes[("POST", "/v1/text/edit")] = lambda r: (sent.append(r) or 200,
                                                                {"text": "Short.", "edited": True})
            engine.edit_deadline = None
            again = engine.retry_edit()
        self.assertEqual((again.outcome, again.text), ("text", "Short."))
        self.assertEqual(json.loads(sent[-1]["body"])["instruction"], "make it shorter")
        self.assertEqual(len(fake.find("POST", "/v1/audio/")), 1)        # never re-recorded or re-sent

    def test_edit_timeout_from_the_conf(self):
        with RouteApp(text="formal") as fake:
            sent = self.edit_app(fake)
            self.edit_take(fake, edit_timeout_sec=45)
        self.assertEqual(json.loads(sent[0]["body"])["timeout_sec"], 45)

    def test_conf_key(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as handle:
            handle.write("APP_URL=http://127.0.0.1:8010\nEDIT_TIMEOUT_SEC=12.5\n")
        os.chmod(core.config_path(), 0o600)
        self.assertEqual(core.Config.load().edit_timeout_sec, 12)
        core.Config.load().save()
        with open(core.config_path(), encoding="utf-8") as handle:
            self.assertIn("EDIT_TIMEOUT_SEC=12.5", handle.read())         # Config.save leaves the platform key

    def test_the_selection_never_reaches_the_log(self):
        with RouteApp(text="make it formal") as fake:
            self.edit_app(fake)
            engine, result = self.edit_take(fake, selection="top secret plans for friday")
            engine.complete_delivery(result, "typed")
        self.assertNotIn("secret", " ".join(self.lines))
        self.assertNotIn("Could you send", " ".join(self.lines))


class EditShortcuts(Sandbox):
    def write_state(self, data):
        os.makedirs(core.state_dir(), exist_ok=True)
        with open(core.shortcuts_state_path(), "w", encoding="utf-8") as handle:
            json.dump(data, handle)

    def test_action_chords(self):
        self.assertEqual(core.action_chords({}), {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T",
                                                  "edit": "Meta+Alt+E", "assistant": "Meta+Alt+A"})
        chords = core.action_chords({"chords": {"dictate": "Meta+Alt+E"}})
        self.assertNotIn("edit", chords)                                  # one key is never two actions
        self.write_state({"mode": "hold", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T",
                                                     "edit": "Ctrl+Alt+R"}})
        self.assertEqual(core.action_chords(core.read_shortcuts_state())["edit"], "Ctrl+Alt+R")

    def test_a_refused_edit_chord_falls_back_to_its_default(self):
        self.write_state({"mode": "hold", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T",
                                                     "edit": "Meta+V"}})
        self.assertEqual(core.read_shortcuts_state()["chords"]["edit"], "Meta+Alt+E")


# =========================================================================== item 4 — the assistant key
PREVIEW = vectors("preview.json")
REPLY_DONE = {
    "id": "task-0001", "status": "done", "intent": "summarise", "args": {"target": "last"}, "source": "pattern",
    "understood": "Summarise “Weekly sync” (10 Nov, 42 min)",
    "answer": {"text": "[sample] Three decisions were made.", "lang": "en", "truncated": False},
    "sources": [{"job_id": "j1", "title": "Weekly sync", "t": 812.4, "path": "/#/job/j1?t=812"},
                {"job_id": "j2", "title": "Planning", "path": "/#/job/j2"}],
    "actions": [{"kind": "copy", "label": "Copy", "text": "[sample] Three decisions were made."},
                {"kind": "open", "label": "Open recording", "path": "/#/job/j1"},
                {"kind": "speak", "label": "Read aloud"}, {"kind": "launch-rockets", "label": "No"}],
    "progress": None, "confirm": None, "choices": None,
    "speech": {"available": True, "model": "paradee", "voice": "anna", "reason": None}, "speak": False,
    "error": None, "model": "sample-7b-instruct", "engine": "local", "cloud": False, "provider": "LM Studio",
    "sec": 3.2}


class AssistantVectors(unittest.TestCase):
    def test_direction(self):
        for case in PREVIEW["direction"]:
            self.assertEqual(core.text_direction(case["text"]), case["dir"], case["text"])

    def test_open_url(self):
        base = "http://127.0.0.1:8010"
        self.assertEqual(core.assistant_open_url(base, "/#/job/j1?t=812"), "http://127.0.0.1:8010/#/job/j1?t=812")
        self.assertEqual(core.assistant_open_url(base + "/", "/#/system?tab=text"),
                         "http://127.0.0.1:8010/#/system?tab=text")
        for path in ("/job/j1", "https://evil.example/#/x", "/#//evil.example", "/#/../etc", "/#/a\\b", "/#/a b",
                     "/#/a\nb", "/#/" + "x" * 600, None, 3):
            self.assertIsNone(core.assistant_open_url(base, path), path)
        for app_url in ("", "ftp://h/", "not a url", "http://"):
            self.assertIsNone(core.assistant_open_url(app_url, "/#/job/j1"), app_url)

    def test_parse(self):
        reply = core.parse_assistant_reply(REPLY_DONE)
        self.assertEqual((reply.id, reply.status, reply.intent, reply.source), ("task-0001", "done", "summarise",
                                                                                "pattern"))
        self.assertEqual([a["kind"] for a in reply.actions], ["copy", "open", "speak"])     # unknown kinds dropped
        self.assertEqual(reply.copy_text, "[sample] Three decisions were made.")
        self.assertEqual(reply.open_action["path"], "/#/job/j1")
        self.assertTrue(reply.has_speak)
        self.assertEqual(reply.sources[0], {"title": "Weekly sync", "t": 812.4, "path": "/#/job/j1?t=812"})
        self.assertEqual((reply.model, reply.cloud, reply.sec), ("sample-7b-instruct", False, 3.2))
        self.assertFalse(reply.rtl)
        cloud = core.parse_assistant_reply(dict(REPLY_DONE, engine="cloud", cloud=False,
                                                answer={"text": "مرحبا", "lang": "ar"}))
        self.assertTrue(cloud.cloud and cloud.rtl)
        many = core.parse_assistant_reply({"id": "t", "status": "choose",
                                           "choices": [{"token": f"k{i}", "label": f"R{i}"} for i in range(5)]})
        self.assertEqual(len(many.choices), 3)
        self.assertIsNone(many.copy_text)
        for bad in ({}, {"id": "t"}, {"id": "t", "status": "weird"}, {"id": "", "status": "done"}, None):
            self.assertIsNone(core.parse_assistant_reply(bad), bad)

    def test_classify(self):
        self.assertEqual(core.classify_assistant(202, dict(REPLY_DONE, status="running"))["reply"].status, "running")
        self.assertEqual(core.classify_assistant(200, {"x": 1})["code"], "bad_reply")
        self.assertEqual(core.classify_assistant(401, None)["code"], "unauthorized")
        self.assertEqual(core.classify_assistant(404, {"detail": "Not Found"})["code"], "no_assistant_endpoint")
        self.assertEqual(core.classify_assistant(409, {"error": "x", "code": "no_text_model", "detail": "d"})["code"],
                         "no_text_model")
        self.assertEqual(core.classify_assistant(410, {"error": "x", "code": "expired"})["code"], "expired")
        self.assertEqual(core.classify_assistant(0, None, "timeout"),
                         {"kind": "failed", "code": "timeout", "detail": "the app didn't answer", "answered": False})

    def test_command_and_body(self):
        self.assertEqual(core.assistant_command("  summarise\n my   last recording "), "summarise my last recording")
        self.assertLessEqual(len(core.assistant_command("word " * 300)), 500)
        self.assertEqual(core.assistant_body("q"), {"text": "q", "speak": False, "wait_sec": 20.0,
                                                    "timeout_sec": 120.0})
        self.assertEqual(core.assistant_body("q", language="ar")["language"], "ar")
        self.assertNotIn("language", core.assistant_body("q", language="fr"))
        self.assertTrue(core.assistant_task_ok("task-0001"))
        self.assertFalse(core.assistant_task_ok("../x"))
        self.assertFalse(core.assistant_task_ok(""))


class AssistantSessionTests(unittest.TestCase):
    def run_session(self, answers, **kw):
        calls, updates, done = [], [], threading.Event()

        def call(method, path, body, timeout):
            calls.append((method, path, body))
            answer = answers.pop(0) if answers else {"kind": "failed", "code": "x", "detail": "", "answered": True}
            return answer

        def on_update(update):
            updates.append(update)
            if update["kind"] == "failed" or update["reply"].status != "running":
                done.set()
        session = core.AssistantSession(core.Config(), SAMPLE_ID, on_update=on_update, call=call, poll_sec=0.01,
                                        logger=lambda *_a, **_k: None, **kw)
        return session, calls, updates, done

    @staticmethod
    def reply(status, **extra):
        return {"kind": "reply", "reply": core.parse_assistant_reply(dict(REPLY_DONE, status=status, **extra))}

    def test_running_is_polled_until_done(self):
        answers = [self.reply("running", progress={"step": "summarising part 1 of 2", "done": 1, "total": 2}),
                   self.reply("running"), self.reply("done")]
        session, calls, updates, done = self.run_session(answers)
        session.ask("summarise my last recording")
        self.assertTrue(done.wait(3))
        self.assertEqual([c[:2] for c in calls], [("POST", "/v1/assistant"), ("GET", "/v1/assistant/task-0001"),
                                                  ("GET", "/v1/assistant/task-0001")])
        self.assertEqual(calls[0][2]["text"], "summarise my last recording")
        self.assertEqual([u["reply"].status for u in updates], ["running", "running", "done"])

    def test_the_client_deadline(self):
        answers = [self.reply("running")] * 200
        session, _calls, updates, done = self.run_session(list(answers), deadline=0.15)
        session.ask("q")
        self.assertTrue(done.wait(3))
        self.assertEqual(updates[-1]["code"], "client_timeout")

    def test_a_closed_session_reports_nothing_more(self):
        gate = threading.Event()
        updates = []

        def call(method, path, body, timeout):
            gate.wait(2)
            return self.reply("done")
        session = core.AssistantSession(core.Config(), SAMPLE_ID, on_update=updates.append, call=call,
                                        logger=lambda *a, **k: None)
        session.ask("q")
        session.close()
        gate.set()
        time.sleep(0.2)
        self.assertEqual(updates, [])

    def test_confirm_choose_and_cancel(self):
        answers = [self.reply("confirm", confirm={"token": "tok-1", "prompt": "Generate?", "expires_sec": 120}),
                   self.reply("done"), {"kind": "reply", "reply": core.AssistantReply("task-0001", "cancelled")}]
        session, calls, updates, done = self.run_session(answers)
        session.ask("make documents")
        self.assertTrue(done.wait(2))
        self.assertEqual(updates[-1]["reply"].confirm["token"], "tok-1")
        done.clear()
        session.answer("tok-1", True)
        self.assertTrue(done.wait(2))
        self.assertEqual(calls[1], ("POST", "/v1/assistant/confirm", {"token": "tok-1", "accept": True,
                                                                       "wait_sec": 20.0}))
        self.assertTrue(session.cancel())
        time.sleep(0.1)
        self.assertEqual(calls[-1][:2], ("POST", "/v1/assistant/task-0001/cancel"))


class AssistantEngine(Sandbox):
    def test_the_command_is_transcribed_and_never_pasted(self):
        reports = []
        with RouteApp(text="  summarise my\nlast recording ") as fake:
            engine = self.engine(fake.url, mode="assistant", reports=reports, language="ar", cleanup="on")
            engine.app = core.DictationApp(id="org.kde.dolphin")
            result = self.take(engine)
            upload = fake.find("POST", "/v1/audio/")[0]
            self.assertFalse(fake.find("POST", "/v1/text/"))
        self.assertEqual((result.outcome, result.text), ("assistant", "summarise my last recording"))
        self.assertEqual(upload["headers"]["x-dictation-mode"], "assistant")
        self.assertNotIn(b'name="language"', upload["body"])                 # language auto
        self.assertFalse(engine._lock.held)                                   # the take is over; the question isn't
        self.assertEqual(engine.state, "thinking")
        engine.report_assistant("copied")
        self.assertEqual(reports[-1][1], {"delivered": "answered", "assistant": {"outcome": "copied"}})
        self.assertFalse(engine.report_assistant("pasted"))

    def test_the_session_over_http_sends_the_take_id(self):
        with RouteApp() as fake:
            fake.routes[("POST", "/v1/assistant")] = lambda r: (200, REPLY_DONE)
            updates, done = [], threading.Event()
            session = core.AssistantSession(self.config(fake.url), SAMPLE_ID, core.DictationApp(id="kate"),
                                            on_update=lambda u: (updates.append(u), done.set()),
                                            logger=self.logger)
            session.ask("summarise my last recording")
            self.assertTrue(done.wait(3))
            sent = fake.find("POST", "/v1/assistant")[0]
        self.assertEqual(sent["headers"]["x-dictation-id"], SAMPLE_ID)
        self.assertEqual(sent["headers"]["x-dictation-app-id"], "kate")
        self.assertEqual(json.loads(sent["body"])["language"], "auto")
        self.assertEqual(updates[0]["reply"].status, "done")
        self.assertNotIn("decisions", " ".join(self.lines))                  # the answer is never logged
        self.assertNotIn("summarise my last", " ".join(self.lines))

    def test_speech(self):
        with RouteApp() as fake:
            fake.routes[("POST", "/v1/audio/speech")] = lambda r: (200, b"RIFF" + b"\0" * 100)
            self.assertTrue(core.fetch_speech(self.config(fake.url), "hi", "paradee", "anna").startswith(b"RIFF"))
            body = json.loads(fake.find("POST", "/v1/audio/speech")[0]["body"])
            fake.routes[("POST", "/v1/audio/speech")] = lambda r: (409, {"code": "no_voice"})
            self.assertIsNone(core.fetch_speech(self.config(fake.url), "hi", "paradee"))
        self.assertEqual(body, {"model": "paradee", "input": "hi", "voice": "anna", "response_format": "wav"})


# =========================================================================== item 5 — the streaming preview
def wav_header(extra: bytes = b"", data_size: int = 0) -> bytes:
    fmt = b"fmt " + (16).to_bytes(4, "little") + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + \
        (16000).to_bytes(4, "little") + (32000).to_bytes(4, "little") + (2).to_bytes(2, "little") + \
        (16).to_bytes(2, "little")
    return b"RIFF" + (0).to_bytes(4, "little") + b"WAVE" + fmt + extra + b"data" + data_size.to_bytes(4, "little")


class PreviewVectors(unittest.TestCase):
    def test_tail(self):
        for case in PREVIEW["tail"]:
            self.assertEqual(core.preview_tail(case["text"], case["max"]), case["shown"], case)

    def test_seq(self):
        for case in PREVIEW["seq"]:
            self.assertEqual(core.preview_should_apply(case["shown"], case["answer"]), case["apply"], case)

    def test_split(self):
        self.assertEqual(core.preview_split("Hi Sam, the report", "is ready", 72), ("Hi Sam, the report", "is ready"))
        self.assertEqual(core.preview_split("one two three four five six seven", "eight", 20),
                         ("…six seven", "eight"))
        self.assertEqual(core.preview_split("", "only changing", 72), ("", "only changing"))   # the Mac's rule
        self.assertEqual(core.preview_split("", "", 72), ("", ""))

    def test_tracker(self):
        tracker = core.PreviewTracker()
        self.assertEqual(tracker.snapshot()["state"], "waiting")
        self.assertTrue(tracker.answer({"seq": 2, "stable": "Hi", "tentative": "Sam"}, 0.0))
        self.assertEqual(tracker.state, "live")
        self.assertFalse(tracker.answer({"seq": 1, "stable": "old", "tentative": ""}, 0.1))   # older seq dropped
        self.assertEqual(tracker.stable, "Hi")
        tracker.answer({"seq": 2, "busy": True}, 1.0)
        self.assertEqual(tracker.state, "live")                                  # busy is not an error
        tracker.answer({"seq": 2, "busy": True}, 6.1)
        self.assertEqual(tracker.state, "paused")                                # 5 s of busy
        tracker.answer({"seq": 3, "stable": "Hi Sam", "tentative": "", "busy": False}, 6.5)
        self.assertEqual(tracker.state, "live")
        self.assertTrue(tracker.fail("worker_failed"))
        self.assertEqual(tracker.snapshot(), {"state": "failed", "reason": "worker_failed", "stable": "",
                                              "tentative": "", "seq": 3})
        self.assertFalse(tracker.answer({"seq": 9, "stable": "x"}, 7.0))         # stopped for good
        off = core.PreviewTracker()
        self.assertTrue(off.off())
        self.assertFalse(off.fail("x"))

    def test_wav_offsets(self):
        self.assertEqual(core.wav_data_offset(wav_header()), 44)
        listed = wav_header(b"LIST" + (4).to_bytes(4, "little") + b"INFO")
        self.assertEqual(core.wav_data_offset(listed), 56)
        self.assertIsNone(core.wav_data_offset(b"RIFF\0\0\0\0WAVE"))
        self.assertIsNone(core.wav_data_offset(b""))
        self.assertIsNone(core.wav_data_offset(b"not a wav at all, really"))

    def test_classify(self):
        self.assertEqual(core.classify_preview_open(201, {"preview": "on", "push_ms": 400}), ("opened", 400))
        self.assertEqual(core.classify_preview_open(200, {"preview": "on"}), ("opened", None))
        self.assertEqual(core.classify_preview_open(409, {"error": {"code": "preview_unavailable",
                                                                    "reason": "preview_off"}}), ("off",))
        self.assertEqual(core.classify_preview_open(404, {"detail": "Not Found"}), ("off",))
        self.assertEqual(core.classify_preview_open(409, {"error": {"code": "preview_unavailable"}, "reason": "cloud"}),
                         ("refused", "cloud"))
        self.assertEqual(core.classify_preview_open(503, {}), ("refused", "offline"))
        self.assertEqual(core.classify_preview_open(0, None), ("refused", "unreachable"))
        answer = {"seq": 7, "stable": "Hi", "tentative": "Sam", "language": "en", "busy": False, "audio_sec": 4.4}
        self.assertEqual(core.classify_preview_push(200, answer)[1]["seq"], 7)
        self.assertEqual(core.classify_preview_push(200, {"seq": True}), ("failed", "bad_answer"))
        self.assertEqual(core.classify_preview_push(404, {"error": {"code": "preview_not_found"}}),
                         ("failed", "preview_not_found"))
        self.assertEqual(core.classify_preview_push(0, None), ("failed", "unreachable"))

    def test_open_body(self):
        self.assertEqual(core.preview_open_body("large-v3-turbo", "fr", "Names and terms: X", "edit"),
                         {"model": "large-v3-turbo", "language": "auto", "mode": "edit",
                          "prompt": "Names and terms: X"})
        self.assertNotIn("prompt", core.preview_open_body("m", "ar", "x" * 2001, "dictate"))


class PreviewStreaming(Sandbox):
    def wav(self, samples: int) -> str:
        path = os.path.join(self.tmp, "rec.wav")
        with open(path, "wb") as handle:
            handle.write(wav_header() + (b"\x01\x00" * samples))
        return path

    def test_samples_since_a_growing_file(self):
        path = self.wav(10)
        self.assertEqual(core.wav_samples_since(path, 0), (0, b"\x01\x00" * 10))
        self.assertEqual(core.wav_samples_since(path, 10), (10, b""))
        with open(path, "ab") as handle:
            handle.write(b"\x02\x00" * 5 + b"\x03")                                  # half a sample at the end
        self.assertEqual(core.wav_samples_since(path, 10), (10, b"\x02\x00" * 5))
        self.assertEqual(core.wav_samples_since(path, 0, limit=3), (0, b"\x01\x00" * 3))
        os.unlink(path)
        self.assertIsNone(core.wav_samples_since(path, 0))

    def streamer(self, answers, samples=None, **kw):
        calls, snapshots = [], []
        feed = list(samples or [])

        def call(method, path, json_body, data, timeout):
            calls.append((method, path, json_body, data))
            if method == "DELETE":
                return 204, None
            return answers.pop(0) if answers else (200, {"seq": 0})

        def source(offset):
            if not feed:
                return None
            return offset, feed.pop(0)
        streamer = core.PreviewStreamer(self.config("http://127.0.0.1:9"), SAMPLE_ID, source=source,
                                        on_update=snapshots.append, call=call, logger=self.logger, interval=0.01,
                                        prompt_loader=lambda: "Names and terms: Zubeida", **kw)
        return streamer, calls, snapshots

    def test_open_push_and_close(self):
        answers = [(201, {"preview": "on", "push_ms": 400}),
                   (200, {"seq": 1, "stable": "", "tentative": "Hi", "busy": False}),
                   (200, {"seq": 2, "stable": "Hi Sam", "tentative": "the", "busy": False})]
        streamer, calls, snapshots = self.streamer(answers, [b"\x01\x00" * 4, b"", b"\x02\x00" * 3],
                                                   use_server_interval=False)
        self.assertTrue(streamer.start())
        streamer.join()
        self.assertEqual(calls[0][:3], ("POST", f"/v1/dictations/{SAMPLE_ID}/preview",
                                        {"model": "large-v3-turbo", "language": "auto", "mode": "dictate",
                                         "prompt": "Names and terms: Zubeida"}))
        self.assertEqual([c[1] for c in calls[1:3]], [f"/v1/dictations/{SAMPLE_ID}/preview/audio?offset=0",
                                                       f"/v1/dictations/{SAMPLE_ID}/preview/audio?offset=4"])
        self.assertEqual(calls[2][3], b"\x02\x00" * 3)
        self.assertEqual(calls[-1][:2], ("DELETE", f"/v1/dictations/{SAMPLE_ID}/preview"))
        self.assertEqual(snapshots[-1]["stable"], "Hi Sam")
        self.assertEqual(streamer.pushes, 2)
        self.assertFalse(any("Hi Sam" in line for line in self.lines))

    def test_the_first_error_stops_it(self):
        answers = [(201, {"preview": "on"}), (502, {"error": {"code": "worker_failed"}})]
        streamer, calls, snapshots = self.streamer(answers, [b"\x01\x00", b"\x01\x00", b"\x01\x00"])
        streamer.start()
        streamer.join()
        self.assertEqual(snapshots[-1]["state"], "failed")
        self.assertEqual(len([c for c in calls if c[1].endswith("/audio?offset=0")]), 1)
        self.assertEqual(calls[-1][0], "DELETE")

    def test_preview_off_and_refused(self):
        streamer, calls, snapshots = self.streamer([(409, {"error": {"reason": "preview_off"}})], [b"x\x00"])
        streamer.start()
        streamer.join()
        self.assertEqual(snapshots[-1]["state"], "off")
        self.assertEqual([c[0] for c in calls], ["POST"])                       # no session: no DELETE
        streamer, calls, snapshots = self.streamer([(409, {"reason": "cloud"})], [b"x\x00"])
        streamer.start()
        streamer.join()
        self.assertEqual((snapshots[-1]["state"], snapshots[-1]["reason"]), ("failed", "cloud"))

    def test_stop_ends_it_at_once_and_closes(self):
        gate = threading.Event()
        calls = []

        def call(method, path, json_body, data, timeout):
            calls.append(method)
            if method == "POST" and "audio" not in path:
                return 201, {"preview": "on"}
            gate.wait(1)
            return 200, {"seq": 1, "stable": "x", "tentative": ""}
        streamer = core.PreviewStreamer(self.config("http://127.0.0.1:9"), SAMPLE_ID,
                                        source=lambda offset: (offset, b"\x01\x00"), call=call, logger=self.logger,
                                        interval=0.01, prompt_loader=lambda: "")
        streamer.start()
        time.sleep(0.1)
        started = time.monotonic()
        streamer.stop()
        self.assertLess(time.monotonic() - started, 0.1)                        # never waits
        gate.set()
        streamer.join()
        self.assertEqual(calls.count("DELETE"), 1)


class PreviewEngine(Sandbox):
    def preview_routes(self, fake, *, open_answer=(201, {"preview": "on", "push_ms": 100}), push=None):
        fake.routes[("POST", f"/v1/dictations/*")] = lambda r: (
            (push or (lambda req: (200, {"seq": 1, "stable": "hello", "tentative": "from", "busy": False})))(r)
            if "/preview/audio" in r["path"] else open_answer)
        fake.routes[("DELETE", "/v1/dictations/*")] = lambda r: (204, b"")

    def take_with(self, fake, preview: bool, snapshots=None):
        engine = self.engine(fake.url, preview=preview)
        self.assertIsNone(engine.start())
        engine.set_app(None)                                    # the press's app lookup is done (none found)
        engine.start_preview(on_update=(snapshots.append if snapshots is not None else None))
        time.sleep(0.6)
        result = engine.finish()
        if engine.preview is not None:
            engine.preview.join()
        if result.outcome == "text":
            engine.complete_delivery(result, "typed")           # the take's lock goes with its delivery
        return engine, result

    @staticmethod
    def upload_body(fake):
        upload = fake.find("POST", "/v1/audio/")[0]
        boundary = upload["headers"]["content-type"].split("boundary=", 1)[1]
        return upload["body"].replace(boundary.encode(), b"BOUNDARY"), upload["headers"]

    def test_the_final_upload_is_byte_identical(self):
        bodies = []
        for preview in (True, False):
            with RouteApp() as fake:
                self.preview_routes(fake)
                snapshots = []
                _engine, result = self.take_with(fake, preview, snapshots)
                self.assertEqual(result.text, "hello from dictation")
                body, headers = self.upload_body(fake)
                bodies.append(body)
                pushed = [r for r in fake.requests if "/preview/audio" in r["path"]]
                if preview:
                    self.assertTrue(pushed, "the preview never pushed")
                    self.assertEqual(pushed[0]["headers"]["content-type"], "audio/L16; rate=16000")
                    self.assertTrue(fake.find("DELETE", "/v1/dictations/"))
                    self.assertEqual(snapshots[-1]["stable"], "hello")
                else:
                    self.assertEqual(pushed, [])
                    self.assertFalse(fake.find("POST", "/v1/dictations/"))
        self.assertEqual(bodies[0], bodies[1])

    def test_a_failing_preview_still_uploads(self):
        with RouteApp() as fake:
            self.preview_routes(fake, push=lambda r: (500, {"error": {"code": "worker_failed"}}))
            snapshots = []
            _engine, result = self.take_with(fake, True, snapshots)
        self.assertEqual(result.outcome, "text")
        self.assertEqual(snapshots[-1]["state"], "failed")

    def test_the_console_switch_off(self):
        with RouteApp() as fake:
            self.preview_routes(fake, open_answer=(409, {"error": {"code": "preview_unavailable",
                                                                   "reason": "preview_off"}}))
            snapshots = []
            _engine, result = self.take_with(fake, True, snapshots)
            self.assertFalse([r for r in fake.requests if "/preview/audio" in r["path"]])
        self.assertEqual(result.outcome, "text")
        self.assertEqual(snapshots[-1]["state"], "off")

    def test_the_open_carries_the_app_found_after_the_press(self):
        """Review W1: the lookup finishes after the preview thread starts; the open still has the app labels."""
        with RouteApp() as fake:
            self.preview_routes(fake)
            engine = self.engine(fake.url, preview=True)
            self.assertIsNone(engine.start())
            engine.start_preview()
            threading.Timer(0.15, lambda: engine.set_app(core.DictationApp(id="org.kde.kate", name="Kate",
                                                                            category="Utility;TextEditor;"))).start()
            time.sleep(0.6)
            result = engine.finish()
            engine.preview.join()
            engine.complete_delivery(result, "typed")
            opened = [r for r in fake.requests if r["method"] == "POST" and r["path"].endswith("/preview")]
        self.assertEqual(opened[0]["headers"]["x-dictation-app-id"], "org.kde.kate")
        self.assertEqual(opened[0]["headers"]["x-dictation-app-category"], "Utility;TextEditor;")

    def test_the_open_waits_only_briefly_for_the_app(self):
        with RouteApp() as fake:
            self.preview_routes(fake)
            engine = self.engine(fake.url, preview=True)
            self.assertIsNone(engine.start())
            started = time.monotonic()
            engine.start_preview(app_wait=0.2)
            deadline = time.monotonic() + 3
            while not [r for r in fake.requests if r["path"].endswith("/preview")] and time.monotonic() < deadline:
                time.sleep(0.02)
            waited = time.monotonic() - started
            opened = [r for r in fake.requests if r["path"].endswith("/preview")]
            engine.cancel()
        self.assertTrue(opened)
        self.assertLess(waited, 1.5)
        self.assertNotIn("x-dictation-app-id", opened[0]["headers"])
        self.assertTrue(any("app lookup did not finish in time" in line for line in self.lines))

    def test_no_preview_for_the_assistant(self):
        with RouteApp() as fake:
            engine = self.engine(fake.url, mode="assistant")
            self.assertIsNone(engine.start())
            self.assertFalse(engine.start_preview())
            engine.cancel()

    def test_master_status(self):
        with RouteApp() as fake:
            fake.routes[("GET", "/v1/dictations/preview/status")] = lambda r: (200, {"enabled": False,
                                                                                    "push_ms": 400})
            self.assertEqual(core.preview_master(self.config(fake.url)), {"enabled": False, "push_ms": 400})
        self.assertIsNone(core.preview_master(self.config(core.closed_port_url())))

    def test_conf_key(self):
        os.makedirs(os.path.dirname(core.config_path()), exist_ok=True)
        with open(core.config_path(), "w", encoding="utf-8") as handle:
            handle.write("APP_URL=http://127.0.0.1:8010\nPREVIEW=off\n")
        os.chmod(core.config_path(), 0o600)
        self.assertFalse(core.Config.load().preview)
        self.assertIn("PREVIEW", core.PLATFORM_KEYS)
        with open(core.config_path(), "w", encoding="utf-8") as handle:
            handle.write("APP_URL=http://127.0.0.1:8010\n")
        self.assertTrue(core.Config.load().preview)                              # default on


# =========================================================================== the GTK app's pure parts
_APP = None
_APP_ERROR = ""


def gui():
    """The app module (`whisper-dictate`), loaded once; None when PyGObject/GTK is not importable here."""
    global _APP, _APP_ERROR
    if _APP is None and not _APP_ERROR:
        import importlib.machinery
        import importlib.util
        try:
            loader = importlib.machinery.SourceFileLoader("whisper_dictate_p81", os.path.join(HERE, "whisper-dictate"))
            spec = importlib.util.spec_from_loader("whisper_dictate_p81", loader)
            module = importlib.util.module_from_spec(spec)
            loader.exec_module(module)
            _APP = module
        except Exception as exc:                 # noqa: BLE001 — no GTK typelibs: the GUI checks skip
            _APP_ERROR = f"{exc.__class__.__name__}: {exc}"
    return _APP


class GuiCase(Sandbox):
    def setUp(self):
        super().setUp()
        self.app = gui()
        if self.app is None:
            self.skipTest(f"the GTK app module could not be loaded ({_APP_ERROR})")


class HistoryGui(GuiCase):
    def test_copied_pill(self):
        model = self.app.pill_model("recent-copied", message="Copied · Mail 13:21")
        self.assertEqual((model.line1, model.line2, model.action), ("Copied · Mail 13:21", "Press Ctrl+V to paste",
                                                                     None))
        self.assertEqual(model.drain, self.app.RECENT_COPIED_HIDE)

    def test_tray_has_recent(self):
        self.assertTrue(self.app.tray_menu_items("idle")["recent_visible"])

    def host(self):
        from types import SimpleNamespace
        calls = []
        host = SimpleNamespace(
            state="idle", calls=calls, _recent_rows={}, _message="", _recent_busy=False, _recent_state=None,
            _recent_at=0.0, keeper=SimpleNamespace(cancel=lambda: calls.append("cancel")),
            _clipboard_set=lambda text: calls.append(("copy", text)) or True, _log=self.logger,
            _notify=lambda *a, **k: calls.append(("notify",) + a), _show_pill=lambda: calls.append("show"),
            _refresh_pill=lambda: None, _pill_visible=lambda: True, _arm_hide=lambda s: calls.append(("hide", s)),
            _settle_result=lambda: calls.append("settle"), _rebuild_recent_menu=lambda: calls.append("menu"))
        host.pill_model = lambda: self.app.pill_model(host.state, message=host._message)
        return host

    def test_loaded_rows_keep_the_text_in_memory_only(self):
        host = self.host()
        state = core.classify_dictations(200, DICTATION["list"]["answer"])
        self.app.DictateApp._recent_loaded(host, state)
        self.assertEqual(sorted(host._recent_rows), ["d-0001-aaaa", "d-0002-bbbb", "d-0004-dddd", "d-0005-eeee"])
        self.assertIn("menu", host.calls)
        self.assertGreater(host._recent_at, 0)

    def test_a_click_copies_and_never_pastes(self):
        host = self.host()
        self.app.DictateApp._recent_loaded(host, core.classify_dictations(200, DICTATION["list"]["answer"]))
        self.assertTrue(self.app.DictateApp.copy_recent(host, "d-0001-aaaa"))
        copied = ("copy", DICTATION["list"]["answer"]["items"][0]["text"]["copy"])
        self.assertIn(copied, host.calls)
        self.assertLess(host.calls.index("cancel"), host.calls.index(copied))     # no pending restore over it
        self.assertEqual(host.state, "recent-copied")
        self.assertTrue(host._message.startswith("Copied · Mail "))
        self.assertIn(("hide", self.app.RECENT_COPIED_HIDE), host.calls)
        self.assertFalse(self.app.DictateApp.copy_recent(host, "d-0003-cccc"))     # a failed take has no text

    def test_a_click_during_a_take_only_notifies(self):
        host = self.host()
        host.state = "listening"
        self.app.DictateApp._recent_loaded(host, core.classify_dictations(200, DICTATION["list"]["answer"]))
        self.assertTrue(self.app.DictateApp.copy_recent(host, "d-0004-dddd"))
        self.assertEqual(host.state, "listening")

    def test_history_off_keeps_nothing(self):
        host = self.host()
        self.app.DictateApp._recent_loaded(host, {"kind": "list", "items": [], "keep_history": False})
        self.assertEqual(host._recent_rows, {})

    def test_adopt_a_failed_take_at_start(self):
        from types import SimpleNamespace
        os.makedirs(core.state_dir(), exist_ok=True)
        with open(core.failed_wav_path(), "wb") as handle:
            handle.write(b"\0" * 400)
        core.save_failed_meta(SAMPLE_ID, "translate", "ar")
        made = []

        def new_engine(mode):
            engine = core.TakeEngine(core.Config(exists=True), mode=mode, logger=self.logger)
            made.append(engine)
            return engine
        host = SimpleNamespace(engine=None, config=core.Config(exists=True), last_mode="dictate",
                               _new_engine=new_engine, _refresh_tray=lambda: None)
        self.assertTrue(self.app.DictateApp._adopt_failed_take(host))
        self.assertIs(host.engine, made[0])
        self.assertEqual((host.last_mode, host.engine.dictation_id, host.engine.target), ("translate", SAMPLE_ID, "ar"))
        self.assertTrue(host.engine.can_retry)


class ToneGui(GuiCase):
    def test_style_items_follow_the_mac_popup(self):
        self.assertEqual([v for v, _ in self.app.CLEANUP_STYLE_ITEMS],
                         ["auto", "light", "standard", "formal", "casual", "plain"])
        self.assertEqual(dict(self.app.CLEANUP_STYLE_ITEMS), core.CLEANUP_STYLE_TITLES)
        for style in core.CLEANUP_STYLES:
            hint, example = self.app.cleanup_style_text(style)
            self.assertTrue(hint and example, style)
        self.assertEqual(self.app.cleanup_chip_text("on", "auto"), "Clean up · Per app")
        self.assertEqual(self.app.cleanup_chip_text("translate-only", "plain"), "Clean up · Translate · Plain")

    def test_the_lookup_sets_the_takes_app_off_the_gtk_thread(self):
        from types import SimpleNamespace
        apps = os.path.join(self.tmp, "data", "applications")
        os.makedirs(apps)
        with open(os.path.join(apps, "org.kde.kate.desktop"), "w", encoding="utf-8") as handle:
            handle.write("[Desktop Entry]\nName=Kate\nCategories=Qt;KDE;Utility;TextEditor;\n")
        finder = SimpleNamespace(backend="kwin", lookup=lambda: {"class": "kate", "desktop": "org.kde.kate",
                                                                 "title": "secret.txt — Kate"})
        engine = core.TakeEngine(core.Config(), logger=self.logger)
        host = SimpleNamespace(active_window=finder, _log=self.logger)
        self.assertTrue(self.app.DictateApp._lookup_take_app(host, engine))
        deadline = time.monotonic() + 3
        while engine.app is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertEqual(engine.app, core.DictationApp("org.kde.kate", "Kate", "Qt;KDE;Utility;TextEditor;", None))
        time.sleep(0.05)
        self.assertNotIn("secret", " ".join(self.lines))
        self.assertTrue(any("app lookup (kwin): an app" in line for line in self.lines))

    def test_no_backend_no_lookup(self):
        from types import SimpleNamespace
        seen = []
        host = SimpleNamespace(active_window=SimpleNamespace(backend="none"), _log=self.logger)
        self.assertFalse(self.app.DictateApp._lookup_take_app(host, SimpleNamespace(app=None), then=seen.append))
        self.assertEqual(seen, [None])

    def test_the_kwin_answer_is_matched_by_token_and_sender(self):
        """Review S1: only KWin's own bus name with a pending token answers; the slot is taken once, under the lock."""
        from types import SimpleNamespace
        finder = self.app.ActiveWindow(self.logger, environ={"XDG_SESSION_TYPE": "wayland",
                                                             "XDG_CURRENT_DESKTOP": "KDE"})
        self.assertEqual(finder.backend, "kwin")
        slot = {"event": threading.Event(), "found": None, "owner": ":1.7"}
        finder._pending["tok"] = slot
        replies = []
        invocation = SimpleNamespace(return_value=replies.append,
                                     return_dbus_error=lambda name, _msg: replies.append(name))

        def report(sender, token):
            params = SimpleNamespace(unpack=lambda: (token, "firefox", "firefox", "Inbox - Gmail"))
            finder._on_call(None, sender, core.KWIN_REPORT_PATH, core.KWIN_REPORT_IFACE, "Report", params, invocation)
        report(":1.7", "other")                                                  # a token nobody waits for
        report(":1.99", "tok")                                                   # the right token, not KWin
        self.assertFalse(slot["event"].is_set())
        self.assertIn("tok", finder._pending)
        report(":1.7", "tok")
        self.assertTrue(slot["event"].is_set())
        self.assertEqual(slot["found"], {"class": "firefox", "desktop": "firefox", "title": "Inbox - Gmail"})
        self.assertNotIn("tok", finder._pending)                                 # popped under the lock
        report(":1.7", "tok")                                                    # a second answer is refused
        denied = "org.freedesktop.DBus.Error.AccessDenied"
        self.assertEqual(replies, [denied, denied, None, denied])

    def test_a_silent_kwin_counts_as_a_failure(self):
        """Review S7: no Report within the budget is a failure; after three the lookup stops asking KWin."""
        from types import SimpleNamespace
        calls = []

        class Connection:
            def get_unique_name(self):
                return ":1.42"

            def call_sync(self, bus, path, iface, method, *_rest):
                calls.append(method)
                if method == "GetNameOwner":
                    return SimpleNamespace(unpack=lambda: (":1.7",))
                if method == "loadScript":
                    return SimpleNamespace(unpack=lambda: (3,))
                return None
        finder = self.app.ActiveWindow(self.logger, environ={"XDG_SESSION_TYPE": "wayland",
                                                             "XDG_CURRENT_DESKTOP": "KDE"})
        finder.connection = Connection()
        with mock.patch.object(core, "ACTIVE_WINDOW_TIMEOUT", 0.05):
            for _ in range(3):
                self.assertIsNone(finder.lookup())
            self.assertEqual(finder._failures, 3)
            before = len(calls)
            self.assertIsNone(finder.lookup())
            self.assertEqual(len(calls), before)                                 # resting: no KWin round trip
            finder._retry_at = time.monotonic() - 1                              # the cooldown (60 s) is over
            self.assertIsNone(finder.lookup())
            self.assertGreater(len(calls), before)                               # KWin is asked again
            self.assertEqual(finder._failures, 4)
            self.assertGreater(finder._retry_at, time.monotonic() + 50)          # and rests again
        self.assertEqual(self.app.KWIN_COOLDOWN, 60.0)
        self.assertEqual(calls[:4], ["GetNameOwner", "loadScript", "run", "unloadScript"])
        self.assertEqual(finder._pending, {})
        self.assertFalse([n for n in os.listdir(core.app_runtime_dir()) if n.endswith(".js")])   # script removed
        self.assertTrue(any("did not answer in time" in line for line in self.lines))


class EditGui(GuiCase):
    PILLS = {"unchanged": "edit-unchanged", "not_an_edit": "edit-not-an-edit", "too_slow": "edit-timeout",
             "failed": "edit-failed"}

    def test_answer_pills(self):
        """edit.json `answers[].pill` through the GTK pill."""
        for case in EDIT["answers"]:
            if "pill" not in case:
                continue
            result = core.classify_edit(case["status"], json.dumps(case["body"]).encode())
            state = self.PILLS[result.kind]
            model = self.app.edit_pill(state, reason=result.reason, rejected=bool(result.rejected), op=result.op,
                                       code=result.code, message=result.detail)
            self.assertEqual((model.line1, model.line2), (case["pill"]["title"], case["pill"]["subtitle"]),
                             case["name"])
            if case["pill"].get("action") == "Result":
                self.assertEqual(model.action, "Result")

    def test_states(self):
        done = self.app.edit_pill("done-edited", text="Could you send it?")
        self.assertEqual((done.line1, done.action, done.action2), ("Replaced · Ctrl+Z to undo", "Original", "Result"))
        copied = self.app.edit_pill("done-edit-copied", copy_reason="terminal")
        self.assertEqual((copied.line1, copied.line2), ("Edited text copied", "Terminal · press Ctrl+Shift+V"))
        self.assertEqual(self.app.edit_pill("edit-no-selection", edit_key="Meta+Alt+E").line2,
                         "Then press Meta+Alt+E and say the change")
        self.assertEqual(self.app.edit_pill("edit-secure").line1, "Can't edit a password field")
        self.assertIsNone(self.app.edit_pill("done-typed"))
        editing = self.app.edit_pill("editing", phase_seconds=3, instruction="make it formal")
        self.assertEqual((editing.line1, editing.spinner, editing.cancel), ("Editing…", True, True))

    def test_listening_shows_the_first_words(self):
        model = self.app.pill_model("listening", mode="edit", elapsed=3,
                                    edit={"preview": core.selection_preview(SELECTED)})
        self.assertEqual(model.line2, "Edit · “hey can u send me the file by…”")
        self.assertEqual(self.app.pill_model("listening", mode="edit").line2, "Edit · reading the selection…")

    def test_original_and_result_copy_never_paste(self):
        from types import SimpleNamespace
        calls = []
        host = SimpleNamespace(
            _last_result=core.Result("done-edited", text="New.", transcript="old", edit=True),
            keeper=SimpleNamespace(cancel=lambda: calls.append("cancel")), _pinned=False, _hide_at=5.0,
            _clipboard_set=lambda t: calls.append(("copy", t)), _notify=lambda *a, **k: None, _log=self.logger)
        self.assertTrue(self.app.DictateApp.copy_edit_part(host, "Original"))
        self.assertTrue(self.app.DictateApp.copy_edit_part(host, "Result"))
        self.assertEqual(calls, ["cancel", ("copy", "old"), "cancel", ("copy", "New.")])
        host._last_result = core.Result("edit-unchanged", transcript="old", edit=True, rejected="refused")
        self.app.DictateApp.copy_edit_part(host, "Result")
        self.assertEqual(calls[-1], ("copy", "refused"))

    def test_args_and_tray(self):
        self.assertEqual(self.app.parse_args(["--edit"]).verbs, ["edit"])
        self.assertEqual(self.app.parse_args(["--register-keys"]).register_keys, "register")
        self.assertEqual(self.app.parse_args(["--unregister-keys"]).register_keys, "unregister")
        self.assertIn("edit", core.VERBS)
        items = self.app.tray_menu_items("idle")
        self.assertEqual((items["edit"], items["edit_enabled"]), ("Edit Selection by Voice", True))
        self.assertFalse(self.app.tray_menu_items("listening")["edit_enabled"])

    def test_listener_owns_the_edit_chord_in_hold_mode_only(self):
        hold, _ = self.app.listener_bindings({"mode": "hold", "chords": {"dictate": "Meta+Alt+D",
                                                                         "translate": "Meta+Alt+T"}})
        self.assertEqual(hold["edit"], ("Meta", "Alt", "E"))
        press, _ = self.app.listener_bindings({"mode": "toggle", "chords": {"dictate": "Meta+Alt+D"}})
        self.assertNotIn("edit", press)

    def test_settings_row_hint(self):
        self.assertIn("--register-keys", self.app.action_row_hint("edit", {"mode": "toggle"}))
        self.assertIn("this app reads the key", self.app.action_row_hint("edit", {"mode": "hold"}))

    def test_register_keys_writes_the_hidden_entry_and_hold_mode_steps_aside(self):
        import io
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.app.register_extra_keys(binary="/x/whisper-dictate", run=lambda *a, **k: None), 0)
        path = core.extra_entry_path("edit")
        with open(path, encoding="utf-8") as handle:
            self.assertIn("X-KDE-Shortcuts=Meta+Alt+E", handle.read())
        hold, _ = self.app.listener_bindings({"mode": "hold", "chords": {"dictate": "Meta+Alt+D"}})
        self.assertNotIn("edit", hold)                                    # KDE runs it: never two takes
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.app.register_extra_keys(remove=True, run=lambda *a, **k: None)
        self.assertFalse(os.path.exists(path))


class AssistantGui(GuiCase):
    def reply(self, **changes):
        return core.parse_assistant_reply(dict(REPLY_DONE, **changes))

    def test_pills(self):
        app = self.app
        self.assertEqual(app.pill_model("listening", mode="assistant", elapsed=2).line2, app.ASSISTANT_LINE)
        thinking = app.assistant_pill("thinking", command="summarise my last recording")
        self.assertEqual((thinking.line1, thinking.spinner, thinking.cancel), ("Thinking…", True, True))
        running = app.assistant_pill("thinking", reply=self.reply(
            status="running", progress={"step": "summarising part 2 of 4", "done": 1, "total": 4}))
        self.assertEqual(running.line1, "Summarising… part 2 of 4")
        self.assertEqual(app.assistant_step_title(""), "Working…")
        refused = app.assistant_pill("assistant-notice", reply=self.reply(status="refused",
                                                                          error={"code": "unsupported"}))
        self.assertEqual(refused.line1, "I can't do that")
        no_match = app.assistant_pill("assistant-notice", reply=self.reply(status="refused",
                                                                           error={"code": "no_match"}, answer=None))
        self.assertEqual((no_match.line1, no_match.line2), ("Couldn't find it", "No recording has that name"))
        for code, title in (("no_text_model", "Needs a text model"), ("assistant_off", "The assistant is off"),
                            ("not_found", "That question expired"), ("client_timeout", "The answer took too long"),
                            ("whatever", "The assistant failed")):
            self.assertEqual(app.assistant_pill("assistant-notice", failure={"code": code, "detail": ""}).line1,
                             title, code)
        failed = app.assistant_pill("assistant-notice", reply=self.reply(status="failed",
                                                                         error={"code": "model_failed"},
                                                                         answer=None), can_retry=True)
        self.assertEqual((failed.line1, failed.action), ("The text model failed", "Retry"))
        self.assertIsNone(app.assistant_pill("done-pasted"))

    def test_answer_card(self):
        card = self.app.answer_card(self.reply(), can_speak=True)
        self.assertEqual(card["kind"], "answer")
        self.assertEqual([b[0] for b in card["buttons"]], ["speak", "open", "copy"])
        self.assertTrue(card["buttons"][2][3])                                 # Copy is the default (Return)
        self.assertEqual(card["sources"][0], ("[1] Weekly sync 13:32", "/#/job/j1?t=812"))
        self.assertEqual(card["sources_label"], "Sources")
        self.assertIsNone(card["cloud"])
        silent = self.app.answer_card(self.reply(speech={"available": False, "reason": "no_voice"}), can_speak=False)
        self.assertEqual(silent["buttons"][0][2:], (False, False, self.app.NO_VOICE_HELP))
        cloud = self.app.answer_card(self.reply(cloud=True, provider="OpenCode Go"))
        self.assertIn("OpenCode Go (cloud)", cloud["cloud"])
        self.assertIn("OpenCode Go", cloud["meta"])

    def test_confirm_and_choose_cards(self):
        documents = self.app.answer_card(self.reply(status="confirm", intent="documents",
                                                    confirm={"token": "t1", "prompt": "Generate with Claude?",
                                                             "expires_sec": 120}))
        self.assertEqual((documents["title"], documents["token"], documents["guarded"]),
                         ("Generate documents?", "t1", True))
        self.assertEqual([b[0] for b in documents["buttons"]], ["cancel", "go"])
        self.assertFalse(documents["buttons"][1][3])                           # never the plain Return
        self.assertIsNone(self.app.card_return_action(documents, 5.0))
        self.assertEqual(self.app.card_return_action(documents, 5.0, control=True), "go")
        summary = self.app.answer_card(self.reply(status="confirm", intent="summarise", cloud=False,
                                                  confirm={"token": "t2", "prompt": "It is 95 min.",
                                                           "expires_sec": 120}), shown_for=30)
        self.assertIn("expires in 1:30", summary["meta"])
        self.assertIsNone(self.app.card_return_action(summary, 0.2))          # the stray-key guard
        self.assertEqual(self.app.card_return_action(summary, 1.0), "go")
        choose = self.app.answer_card(self.reply(status="choose", answer={"text": "Which sync?"},
                                                 choices=[{"token": "a", "label": "Weekly sync · 10 Nov"},
                                                          {"token": "b", "label": "Daily sync · 9 Nov"}]))
        self.assertEqual(choose["choices"][0], (1, "Weekly sync", "10 Nov", "a"))
        self.assertEqual((choose["title"], choose["footer"]), ("Which sync?", "Press 1–2"))

    def host(self, reply):
        from types import SimpleNamespace
        calls = []
        engine = SimpleNamespace(report_assistant=lambda outcome, answered=True: calls.append(("report", outcome)))
        host = SimpleNamespace(
            _assistant_reply=reply, _assistant_engine=engine, _card_model=self.app.answer_card(reply),
            config=core.Config(app_url="http://127.0.0.1:8010"), _log=self.logger, _speaking=None,
            keeper=SimpleNamespace(cancel=lambda: calls.append("cancel")),
            _clipboard_set=lambda t: calls.append(("copy", t)), _notify=lambda *a, **k: None,
            _hide_card=lambda: calls.append("hide"), stop_speaking=lambda: None, _assistant=None,
            _answer_card=lambda token, accept, outcome: calls.append(("answer", token, accept, outcome)))
        host._open_assistant_path = lambda path: self.app.DictateApp._open_assistant_path(host, path)
        return host, calls

    def test_card_actions(self):
        host, calls = self.host(self.reply())
        self.app.DictateApp.card_action(host, "copy")
        self.assertEqual(calls[:3], ["cancel", ("copy", "[sample] Three decisions were made."), ("report", "copied")])
        with mock.patch.object(self.app.Gio.AppInfo, "launch_default_for_uri") as launch:
            self.app.DictateApp.card_action(host, "open")
            self.app.DictateApp.card_action(host, "link", "https://evil.example/")
        launch.assert_called_once_with("http://127.0.0.1:8010/#/job/j1", None)
        self.assertIn(("report", "opened"), calls)
        self.app.DictateApp.card_action(host, "dismiss")
        self.assertIn(("report", "dismissed"), calls)
        confirm = self.reply(status="confirm", intent="ask", confirm={"token": "t9", "prompt": "Go?"})
        host, calls = self.host(confirm)
        self.app.DictateApp.card_action(host, "go")
        self.assertEqual(calls, [("answer", "t9", True, "confirmed")])
        host, calls = self.host(confirm)
        self.app.DictateApp.card_action(host, "dismiss")
        self.assertEqual(calls, [("answer", "t9", False, "declined")])

    def test_a_player_that_cannot_start_leaves_no_answer_file(self):
        """Review: Popen failing removes the new WAV; an earlier answer's WAV goes before a new one is written."""
        from types import SimpleNamespace
        directory = core.private_dir(core.app_runtime_dir())
        old = core.write_private_file(directory, "answer-", ".wav", b"RIFFold")
        host = SimpleNamespace(_speaking={"voice": "anna"}, _speaker=None, _speech_path=old, _card=None,
                               _log=self.logger, _notify=lambda *a, **k: None)
        host._drop_speech_file = lambda: self.app.DictateApp._drop_speech_file(host)
        result = self.app.DictateApp._speech_ready(host, b"RIFF" + b"\0" * 64, "/nonexistent/pw-play", None)
        self.assertFalse(result)
        self.assertFalse(os.path.exists(old))
        self.assertEqual([n for n in os.listdir(directory) if n.startswith("answer-")], [])
        self.assertEqual((host._speech_path, host._speaker, host._speaking), ("", None, None))

    def test_a_stale_session_is_ignored(self):
        from types import SimpleNamespace
        host = SimpleNamespace(_assistant="current")
        self.assertFalse(self.app.DictateApp._assistant_update(host, "old", {"kind": "reply",
                                                                             "reply": self.reply()}))

    def test_args_and_tray(self):
        self.assertEqual(self.app.parse_args(["--assistant"]).verbs, ["assistant"])
        self.assertIn("assistant", core.VERBS)
        items = self.app.tray_menu_items("idle", has_last_answer=True)
        self.assertEqual((items["assistant"], items["last_answer_visible"]), ("Ask Assistant", True))
        self.assertFalse(self.app.tray_menu_items("idle")["last_answer_visible"])
        hold, _ = self.app.listener_bindings({"mode": "hold", "chords": {"dictate": "Meta+Alt+D"}})
        self.assertEqual(hold["assistant"], ("Meta", "Alt", "A"))
        self.assertEqual(core.ACTION_DEFAULTS["assistant"], "Meta+Alt+A")


class PreviewGui(GuiCase):
    def test_markup(self):
        live = {"state": "live", "stable": "Hi Sam, <the> report", "tentative": "is ready"}
        markup, rtl = self.app.preview_markup(live)
        self.assertEqual(markup, 'Hi Sam, &lt;the&gt; report <span alpha="55%">is ready</span>')
        self.assertFalse(rtl)
        dim, _ = self.app.preview_markup(live, dim_all=True)
        self.assertTrue(dim.startswith('<span alpha="55%">Hi Sam'))
        arabic = self.app.preview_markup({"state": "live", "stable": "مرحبا بك", "tentative": "في"})
        self.assertTrue(arabic[1])
        self.assertIsNone(self.app.preview_markup({"state": "waiting", "stable": "", "tentative": ""}))
        self.assertIsNone(self.app.preview_markup({"state": "failed", "stable": "x", "tentative": ""}))
        self.assertIsNone(self.app.preview_markup(None))

    def test_notes_and_states(self):
        self.assertEqual(self.app.preview_note({"state": "failed"}), "no preview")
        self.assertEqual(self.app.preview_note({"state": "paused"}), "preview paused")
        self.assertEqual(self.app.preview_note({"state": "off"}), "")
        listening = self.app.pill_model("listening", elapsed=3, preview={"state": "failed", "reason": "cloud",
                                                                         "stable": "", "tentative": ""})
        self.assertEqual(listening.line2, "Dictate · no preview")
        self.assertIsNone(listening.preview)
        live = {"state": "live", "stable": "hello", "tentative": "world"}
        self.assertEqual(self.app.pill_model("listening", preview=live).preview, ('hello <span alpha="55%">world'
                                                                                  '</span>', False))
        after = self.app.pill_model("transcribing", preview=live, duration=2)
        self.assertTrue(after.preview[0].startswith('<span alpha="55%">hello'))      # dimmed after release
        self.assertIsNone(self.app.pill_model("done-pasted", text="x", preview=live).preview)
        quiet = self.app.pill_model("listening", preview={"state": "failed"}, quiet=1.2)
        self.assertEqual(quiet.line2, "Dictate · quiet 1.2 s")

    def test_a_stale_take_is_ignored(self):
        from types import SimpleNamespace
        host = SimpleNamespace(engine="current", state="listening", _preview=None, pill=None)
        self.app.DictateApp._preview_update(host, "old", {"state": "live"})
        self.assertIsNone(host._preview)
        self.app.DictateApp._preview_update(host, "current", {"state": "live", "stable": "x", "tentative": ""})
        self.assertEqual(host._preview["stable"], "x")
        host.state = "done-pasted"
        self.app.DictateApp._preview_update(host, "current", {"state": "live", "stable": "late", "tentative": ""})
        self.assertEqual(host._preview["stable"], "x")



class WlCopyDoesNotWait(unittest.TestCase):
    """wl-copy forks a child that keeps the selection (and its stdout) alive: the copy must not wait for it."""

    def test_a_forking_wl_copy_returns_at_once(self):
        tmp = tempfile.mkdtemp()
        tool = os.path.join(tmp, "wl-copy")
        with open(tool, "w", encoding="utf-8") as handle:
            handle.write("#!/bin/sh\ncat > /dev/null\n( sleep 5 ) &\nexit 0\n")
        os.chmod(tool, 0o755)
        started = time.monotonic()
        with mock.patch.object(core.shutil, "which", lambda name: tool if name == "wl-copy" else None):
            got = core._set_clipboard("hello", None, lambda *a, **k: None)
        self.assertEqual(got, "wl-copy")
        self.assertLess(time.monotonic() - started, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
