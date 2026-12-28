"""History page data (#72 on Linux, mini-gtk4-history): the rows and the one opened take, pure and testable.

Source: with a password / loopback / open server (`can_change_settings`) the console route `/api/dictations` (search
on the server, 50 rows, and the actions Re-transcribe…, Re-run Clean-up, Delete). With a paired key — which never opens
`/api` — `GET /v1/dictations?limit=20` and the search runs here; the actions say "Open in the console" instead.
The mode filter always runs here (edit / assistant entries exist on every server version that has them).
Texts are shown, copied and searched in memory only: never logged.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

import dictate_core as core

API_PATH = "/api/dictations"
V1_PATH = "/v1/dictations"
API_LIMIT = 50
V1_LIMIT = 20
LINE_CHARS = 120

MODE_ITEMS = (("all", "All modes"), ("dictate", "Dictate"), ("translate", "Translate"), ("edit", "Edit"),
              ("assistant", "Assistant"))
MODE_ICONS = {"dictate": "audio-input-microphone-symbolic", "translate": "wd-translate-symbolic",
              "edit": "document-edit-symbolic", "assistant": "dialog-question-symbolic"}
FAILED_ICON = "dialog-error-symbolic"
STATUS_WORDS = {"pasted": "Pasted", "copied": "Copied", "denied": "Not pasted", "failed": "Not pasted"}
EMPTY_TITLE = "No Dictations Yet"
EMPTY_BODY = "Press {chord} and speak — every take shows up here."
OFF_TITLE = "Dictation History Is Off"
OFF_BODY = "Turn on “Keep dictation history” in the console (System → Dictation)."
NO_MATCH_TITLE = "No Matches"
NO_MATCH_BODY = "No dictation has those words."
ERROR_TITLE = "Can't Load History"


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _time(stamp, tz=None) -> str:
    parsed = core._parse_iso(stamp) if isinstance(stamp, str) else None   # noqa: SLF001 — the core's own ISO reader
    if parsed is None:
        return "--:--"
    return parsed.astimezone(tz).strftime("%H:%M")


def target_name(code) -> str:
    return core.translate_target_display_name(code) if code else ""


def reason_words(code) -> str:
    text = str(code or "").replace("_", " ").strip()
    known = {"worker offline": "Can't reach the worker", "unreachable": "Can't reach the app",
             "timeout": "Took too long"}
    return known.get(text, text[:1].upper() + text[1:] if text else "Failed")


def row(item: dict, tz=None) -> dict:
    """One list row: {id, icon, title, meta, failed, running, rtl, mode, retry, copy}."""
    text = item.get("text") if isinstance(item.get("text"), dict) else {}
    steps = item.get("steps") if isinstance(item.get("steps"), dict) else {}
    mode = item.get("mode") if item.get("mode") in MODE_ICONS else "dictate"
    status = item.get("status")
    app = item.get("app") if isinstance(item.get("app"), dict) else {}
    app_name = core.strip_bidi(_text(app.get("name"))) or _text(item.get("device")) or (
        "Linux" if item.get("client") == "linux" else "")
    copy = _text(text.get("copy"))
    failed = status == "failed" or (not copy and status != "running")
    running = status == "running"
    when = _time(item.get("created_at"), tz)
    meta = [when]
    if app_name:
        meta.append(app_name)
    if failed:
        transcribe = steps.get("transcribe") if isinstance(steps.get("transcribe"), dict) else {}
        reason = reason_words(transcribe.get("code") or transcribe.get("error"))
        audio = item.get("audio_sec")
        if item.get("audio_available") and isinstance(audio, (int, float)):
            meta.append(f"{round(audio)} s of audio kept")
        return {"id": item.get("id"), "icon": FAILED_ICON, "title": f"Failed · {reason}",
                "meta": " · ".join(meta), "failed": True, "running": False, "rtl": False, "mode": mode,
                "retry": bool(item.get("audio_available", True)), "copy": ""}
    if running:
        title = "Transcribing…"
    elif mode == "assistant":
        title = core.one_line(_text(text.get("answer")) or copy, LINE_CHARS)
    else:
        title = core.one_line(copy, LINE_CHARS)
    if mode == "translate":
        meta.append(f"Translated → {target_name(item.get('target'))}")
    elif mode == "edit":
        instruction = _text(text.get("instruction")) or _text(text.get("spoken"))
        if instruction:
            meta.append(f"✎ “{core.one_line(instruction, 40)}”")
    elif mode == "assistant":
        command = _text(text.get("command")) or _text(text.get("spoken"))
        if command:
            meta.append(f"? “{core.one_line(command, 40)}”")
    meta.append(status_word(item))
    style = (steps.get("cleanup") or {}).get("style") if isinstance(steps.get("cleanup"), dict) else None
    if style and (steps.get("cleanup") or {}).get("status") == "ok":
        meta.append(core.CLEANUP_STYLE_TITLES.get(style, style.title()))
    return {"id": item.get("id"), "icon": MODE_ICONS[mode], "title": title, "meta": " · ".join(m for m in meta if m),
            "failed": False, "running": running, "rtl": core.is_rtl_start(title), "mode": mode, "retry": False,
            "copy": copy}


def status_word(item: dict) -> str:
    """One word (72-3): Pasted · Copied · Pasted as spoken · Not pasted · Failed · Re-transcribing · Replaced …"""
    steps = item.get("steps") if isinstance(item.get("steps"), dict) else {}
    text = item.get("text") if isinstance(item.get("text"), dict) else {}
    if isinstance(steps.get("retranscribe"), dict) and steps["retranscribe"].get("status") == "running":
        return "Re-transcribing"
    if item.get("status") == "running":
        return "Transcribing"
    mode = item.get("mode")
    if mode == "assistant":
        st = (steps.get("assistant") or {}).get("status") if isinstance(steps.get("assistant"), dict) else None
        return "Answered" if st == "ok" else "Not answered"
    paste = steps.get("paste") if isinstance(steps.get("paste"), dict) else {}
    word = STATUS_WORDS.get(paste.get("status"), "")
    if mode == "edit":
        edit = steps.get("edit") if isinstance(steps.get("edit"), dict) else {}
        if edit.get("status") != "ok":
            return "Not changed"
        return "Replaced" if paste.get("status") == "pasted" else ("Copied" if word else "Edited")
    if word == "Pasted" and text.get("delivered") == "spoken" and isinstance(steps.get("cleanup"), dict) \
            and steps["cleanup"].get("status") in ("failed", "client-timeout", "as-spoken"):
        return "Pasted as spoken"
    return word or "Not pasted"


def matches(item: dict, query: str) -> bool:
    """The local search (key mode): spoken, translated, cleaned, edit and answer texts, and the app name."""
    words = [w for w in str(query or "").casefold().split() if w]
    if not words:
        return True
    text = item.get("text") if isinstance(item.get("text"), dict) else {}
    app = item.get("app") if isinstance(item.get("app"), dict) else {}
    hay = " ".join(_text(v) for v in (text.get("spoken"), text.get("translated"), text.get("cleaned"),
                                       text.get("original"), text.get("edited"), text.get("answer"),
                                       text.get("command"), app.get("name"))).casefold()
    return all(w in hay for w in words)


def filter_items(items, query: str = "", mode: str = "all", *, local_search: bool = True) -> list:
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        if mode != "all" and (item.get("mode") or "dictate") != mode:
            continue
        if local_search and not matches(item, query):
            continue
        out.append(item)
    return out


def step_line(item: dict) -> str:
    """`✓ Transcribed 1.2 s · large-v3-turbo  ✓ Cleaned up Light 0.8 s  ✓ Pasted · Ctrl+V` — no text, ever."""
    steps = item.get("steps") if isinstance(item.get("steps"), dict) else {}
    parts = []
    tr = steps.get("transcribe") if isinstance(steps.get("transcribe"), dict) else None
    if tr:
        mark = "✓" if tr.get("status") == "ok" else ("…" if tr.get("status") == "running" else "✗")
        sec = f" {tr['sec']:.1f} s" if isinstance(tr.get("sec"), (int, float)) else ""
        model = f" · {tr['model']}" if tr.get("model") else (f" · {item['model']}" if item.get("model") else "")
        parts.append(f"{mark} Transcribed{sec}{model}")
    tl = steps.get("translate") if isinstance(steps.get("translate"), dict) else None
    if tl:
        mark = "✓" if tl.get("status") in ("ok", "skipped") else "✗"
        parts.append(f"{mark} Translated → {target_name(item.get('target'))}")
    cu = steps.get("cleanup") if isinstance(steps.get("cleanup"), dict) else None
    if cu:
        st = cu.get("status")
        style = core.CLEANUP_STYLE_TITLES.get(cu.get("style") or "", "")
        sec = f" {cu['sec']:.1f} s" if isinstance(cu.get("sec"), (int, float)) else ""
        if st == "ok":
            parts.append(f"✓ Cleaned up{' ' + style if style else ''}{sec}")
        elif st == "refused":
            parts.append("– Kept as spoken")
        elif st == "as-spoken":
            parts.append("– Pasted as spoken")
        else:
            parts.append("✗ Clean-up didn't finish")
    ed = steps.get("edit") if isinstance(steps.get("edit"), dict) else None
    if ed:
        parts.append("✓ Edited" if ed.get("status") == "ok" else "✗ Not changed")
    pa = steps.get("paste") if isinstance(steps.get("paste"), dict) else None
    if pa:
        via = {"ctrl-v": "Ctrl+V", "portal": "Ctrl+V", "typed": "typed", "clipboard": "clipboard",
               "cmd-v": "⌘V"}.get(pa.get("via") or "", "")
        word = {"pasted": "✓ Pasted", "copied": "✓ Copied", "denied": "✗ Paste not allowed",
                "failed": "✗ Not pasted"}.get(pa.get("status"), "")
        if word:
            parts.append(word + (f" · {via}" if via and pa.get("status") == "pasted" else ""))
    return "  ".join(parts)


def detail(item: dict) -> dict:
    """The opened take: the text blocks to show (each with Copy), the step line and which actions apply."""
    text = item.get("text") if isinstance(item.get("text"), dict) else {}
    mode = item.get("mode") or "dictate"
    blocks = []
    delivered = text.get("delivered")
    if mode == "edit":
        for label, key in (("Result", "edited"), ("Original", "original")):
            if _text(text.get(key)):
                blocks.append({"label": label, "text": text[key]})
    elif mode == "assistant":
        for label, key in (("Answer", "answer"), ("You asked", "command")):
            if _text(text.get(key)):
                blocks.append({"label": label, "text": text[key]})
    else:
        if _text(text.get("cleaned")):
            blocks.append({"label": "Cleaned (pasted)" if delivered == "cleaned" else "Cleaned", "text": text["cleaned"]})
        if _text(text.get("translated")):
            label = f"Translated → {target_name(item.get('target'))}"
            blocks.append({"label": label + (" (pasted)" if delivered == "translated" else ""),
                           "text": text["translated"]})
        if _text(text.get("spoken")):
            blocks.append({"label": "Spoken" + (" (pasted)" if delivered == "spoken" else ""), "text": text["spoken"]})
    for block in blocks:
        block["rtl"] = core.is_rtl_start(block["text"])
    running = item.get("status") == "running"
    return {"blocks": blocks, "steps": step_line(item),
            "can_retranscribe": bool(item.get("audio_available")) and not running,
            "can_reclean": mode in ("dictate", "translate") and bool(text.get("spoken") or text.get("translated"))
            and not running,
            "can_delete": not running}


# --------------------------------------------------------------------------- the calls (blocking: worker threads)
def _call(config, method: str, path: str, body=None, timeout: float = 10):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(config.app_url + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, payload = int(response.status), response.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read(64 * 1024)
        except OSError:
            payload = b""
        exc.close()
        status = int(exc.code)
    except (urllib.error.URLError, OSError):
        return 0, None
    try:
        return status, json.loads(payload.decode("utf-8", "replace")) if payload else None
    except ValueError:
        return status, None


def list_path(console: bool, query: str = "") -> str:
    if console:
        params = {"limit": str(API_LIMIT)}
        if query.strip():
            params["q"] = query.strip()[:200]
        return API_PATH + "?" + urllib.parse.urlencode(params)
    return V1_PATH + "?" + urllib.parse.urlencode({"limit": str(V1_LIMIT)})


def fetch(config, *, console: bool, query: str = "") -> dict:
    """{state: ok|off|error, items, message, console}. Falls back to /v1 when /api refuses this credential."""
    status, data = _call(config, "GET", list_path(console, query))
    if console and status in (401, 403):
        console = False
        status, data = _call(config, "GET", list_path(False))
    if status == 0:
        return {"state": "error", "message": f"Can't reach {config.app_url}", "items": [], "console": console}
    if status == 401:
        return {"state": "error", "message": "Sign-in refused — pair again or check the password.", "items": [],
                "console": console}
    if status != 200 or not isinstance(data, dict):
        return {"state": "error", "message": f"The server answered HTTP {status}.", "items": [], "console": console}
    items = [i for i in data.get("items") or [] if isinstance(i, dict)]
    if not items and data.get("keep_history") is False:
        return {"state": "off", "items": [], "console": console, "message": ""}
    return {"state": "ok", "items": items, "console": console, "message": ""}


def installed_models(config):
    """The model ids on disk on any enabled worker; None when the lookup failed."""
    status, data = _call(config, "GET", "/api/workers")
    workers = data.get("workers") if status == 200 and isinstance(data, dict) else None
    if workers is None:
        return None
    return {m.get("id") for w in workers if isinstance(w, dict) and w.get("enabled")
            for m in w.get("models") or [] if isinstance(m, dict) and m.get("present")}


def retranscribe_choices(models, audio_sec) -> list:
    """(key, label) for Re-transcribe, the default first: Cohere when installed and the take is 4 s or longer.
    The default's key is None: no model is sent, so the app picks it and can fall back to Turbo."""
    if models is None:
        return [(None, "Default")]  # the server's default is unknown: name no model
    choices = [("turbo", "Large-v3 Turbo")]
    # the app's COHERE_MIN_SEC: Cohere needs 4 s of audio
    if "cohere-transcribe-2" in models and not (isinstance(audio_sec, (int, float)) and audio_sec < 4):
        choices.insert(0, ("cohere", "Cohere Transcribe 2"))
    if "large-v3-turbo-ar" in models:
        choices.append(("turbo-ar", "Turbo · Arabic dialects (Arabic only)"))
    choices[0] = (None, f"{choices[0][1]} (default)")
    return choices


ACTION_ERRORS = {"running": "It's still running — try again in a moment.",
                 "audio_gone": "The audio was deleted by retention — it can't be re-transcribed.",
                 "no_text_model": "No text model — choose one in Clean Up.",
                 "no_text": "This take has no text to clean up.",
                 "model_failed": "The text model failed. Try again.",
                 "timeout": "The text model took too long.",
                 "model_not_installed": "That model isn't downloaded on the worker.",
                 "dictionary_echo": "That's your dictionary list — nothing to clean up.",
                 "not_found": "It was already deleted."}


def action_message(status: int, data) -> str:
    """'' on success, else the sentence for a toast. Never repeats a text."""
    if status in (200, 202, 204):
        return ""
    if status == 0:
        return "Can't reach the server."
    if status in (401, 403):
        return "This needs the console password — open it in the console."
    code = ""
    if isinstance(data, dict):
        code = str(data.get("code") or ((data.get("error") or {}).get("code") if isinstance(data.get("error"), dict)
                                        else "") or "")
    return ACTION_ERRORS.get(code, f"The server answered HTTP {status}.")


def retranscribe(config, dictation_id: str, model: str | None = None, cleanup: bool = True) -> tuple[int, object]:
    return _call(config, "POST", f"{API_PATH}/{urllib.parse.quote(dictation_id)}/retranscribe",
                 {**({"model": model} if model else {}), "cleanup": bool(cleanup)})


def reclean(config, dictation_id: str) -> tuple[int, object]:
    return _call(config, "POST", f"{API_PATH}/{urllib.parse.quote(dictation_id)}/cleanup", {}, timeout=40)


def delete(config, dictation_id: str) -> tuple[int, object]:
    return _call(config, "DELETE", f"{API_PATH}/{urllib.parse.quote(dictation_id)}")

