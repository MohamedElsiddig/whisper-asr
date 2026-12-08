"""What the server says about this client: `GET /v1/dictate/state` (item 6), with the older `/api/health` fallback.

One cheap call drives the sidebar status line (`● Connected · 42 ms`), the tray header, the read-only Clean Up rows for a
paired key (77-13) and whether History may offer the console actions (`can_change_settings`).
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import dictate_core as core

from . import server_url, tls

STATE_PATH = "/v1/dictate/state"
TIMEOUT = 5


def _get(config, path: str, timeout: float = TIMEOUT, *, opener=None) -> tuple[int, object, BaseException | None]:
    request = urllib.request.Request(config.app_url + path)
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    open_ = opener.open if opener is not None else urllib.request.urlopen
    try:
        with open_(request, timeout=timeout) as response:
            status, payload = int(response.status), response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        exc.close()
        return int(exc.code), None, None
    except (urllib.error.URLError, OSError) as exc:
        return 0, None, exc
    try:
        return status, json.loads(payload.decode("utf-8", "replace")), None
    except ValueError:
        return status, None, None


def classify(status: int, data, ms: int, error=None, *, fallback=None) -> dict:
    """The one dict the UI reads: {state, line, ms, model, can_change_settings, via, key, history, assistant, preview,
    jobs_cloud, text_model, gpu_policy, issue}. state ∈ connected | password | unreachable | certificate | http."""
    issue = tls.issue_from_error(error) if error is not None else None
    if issue is not None:
        word = "Certificate changed" if issue.kind == "changed" else "Certificate not trusted yet"
        return {"state": "certificate", "line": word, "issue": issue, "ms": None}
    if status == 0:
        return {"state": "unreachable", "line": "Can't reach the server", "ms": None}
    if status == 401:
        err = data.get("error") if isinstance(data, dict) else None
        revoked = isinstance(err, dict) and err.get("code") == "key_revoked"     # a revoked key, not a wrong password
        return {"state": "password", "line": "Sign-in refused — pair again" if revoked else "Sign-in refused", "ms": None}
    if status in (404, 405) and fallback is not None:
        return fallback
    if status != 200 or not isinstance(data, dict):
        return {"state": "http", "line": f"The server answered HTTP {status}", "ms": None}
    auth = data.get("auth") if isinstance(data.get("auth"), dict) else {}
    worker = data.get("worker") if isinstance(data.get("worker"), dict) else {}
    text_model = data.get("text_model") if isinstance(data.get("text_model"), dict) else None
    model = worker.get("loaded_model") or worker.get("model")
    online = worker.get("online", True)
    jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) else {}
    default_worker = jobs.get("default_worker") if isinstance(jobs.get("default_worker"), dict) else {}

    def flag(name):
        block = data.get(name)
        return bool(block.get("enabled")) if isinstance(block, dict) else None

    line = f"Connected · {ms} ms" if online else "Connected · worker offline"
    return {"state": "connected", "line": line, "ms": ms, "model": model, "worker_online": bool(online),
            "can_change_settings": bool(auth.get("can_change_settings", True)),
            "via": str(auth.get("via") or ""), "key": auth.get("key") if isinstance(auth.get("key"), dict) else None,
            "history": flag("history"), "assistant": flag("assistant"), "preview": flag("preview"),
            # P5 S10: the cloud worker calls go to (the prompt says so), else None
            "jobs_cloud": (str(default_worker.get("name") or "a cloud worker") if default_worker.get("cloud") else None),
            "text_model": core.text_model_status_from(text_model) if text_model is not None else None,
            "gpu_policy": (data.get("gpu_share") or {}).get("policy") if isinstance(data.get("gpu_share"), dict)
            else None}


def fetch(config, *, opener=None, clock=time.monotonic) -> dict:
    """Blocking; call it off the GTK thread."""
    started = clock()
    status, data, error = _get(config, STATE_PATH, opener=opener)
    ms = int((clock() - started) * 1000)
    fallback = None
    if status in (404, 405):
        health = core.test_connection(config)
        if health.get("ok"):
            fallback = {"state": "connected", "line": f"Connected · {health.get('ms')} ms", "ms": health.get("ms"),
                        "model": health.get("model"), "worker_online": True, "can_change_settings": True,
                        "via": "", "key": None, "history": None, "assistant": None, "preview": None,
                        "jobs_cloud": None, "text_model": None, "gpu_policy": None}
        else:
            fallback = {"state": health.get("reason") or "unreachable", "line": health.get("message") or "",
                        "ms": None}
    return classify(status, data, ms, error, fallback=fallback)


def tray_header(state: dict | None, app_url: str, app_state: str = "idle") -> str:
    """`Whisper Dictate · Ready · gpu-laptop.local` (mini-gtk4-tray) — text-free: never a transcript (W5)."""
    host = server_url.display_host(app_url)
    words = {"listening": "Recording", "transcribing": "Transcribing", "cleaning-up": "Cleaning up",
             "editing": "Editing", "limit-reached": "Transcribing", "first-run": "Set up"}
    if app_state in words:
        return f"Whisper Dictate · {words[app_state]}"
    st = (state or {}).get("state")
    if st == "certificate":
        return f"Whisper Dictate · {state.get('line')} · {host}"
    if st in ("unreachable", "http"):
        return f"Whisper Dictate · Can't reach {host}"
    if st == "password":
        return "Whisper Dictate · Sign-in refused"
    return f"Whisper Dictate · Ready · {host}" if host else "Whisper Dictate · Ready"
