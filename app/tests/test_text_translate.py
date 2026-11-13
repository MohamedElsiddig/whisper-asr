"""P8 (2026-10-24, owner request): POST /v1/text/translate and /openai/v1/text/translate.

Dictation into a chosen target language: English targets use Whisper's translate task
(`/v1/audio/translations`); every other target is transcribed first and translated by the selected text model
through this route. The text model is always a fake `generate()` here — no test reaches LM Studio, Ollama, the
Mac worker or a paid provider.
"""
import json

import httpx
import pytest

from whisper_app.text_models import TextModelError
from whisper_app.translate import (MAX_TEXT_CHARS, TERM_PREFIX, check, clean_reply, max_tokens_for, system_prompt,
                                   terms_line)

PASSWORD = "dictate-pass-42"
TEXT = "Good morning, the budget is ready."
ARABIC = "صباح الخير، الميزانية جاهزة."


async def configure(h, monkeypatch, reply="Bonjour", *, source="lmstudio", model="qwen2.5-7b-instruct"):
    """Save a text model on the harness and replace its generate() with `reply`.

    `reply` is the answer, a callable(system, user) -> answer, or an exception instance to raise. Returns the
    list of calls (each {system, user, max_tokens, timeout}) so a test can assert what the model was sent and
    how many times.
    """
    r = await h.client.put("/api/textmodel", json={"source": source, "model": model})
    assert r.status_code == 200, r.text
    calls: list[dict] = []

    async def generate(system, user, max_tokens=None, timeout=None):
        calls.append({"system": system, "user": user, "max_tokens": max_tokens, "timeout": timeout})
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return reply(system, user)
        return reply

    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    return calls


async def translate(h, **body):
    return await h.client.post("/v1/text/translate", json=body)


# ---------------------------------------------------------------- the happy path
async def test_translates_into_arabic_and_pins_the_vocabulary(h, monkeypatch):
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy", "kind": "org"})).status_code == 201
    calls = await configure(h, monkeypatch, reply=ARABIC)

    r = await translate(h, text=f"  {TEXT}  ", target="ar", source="en")
    assert r.status_code == 200, r.text
    assert r.json() == {"text": ARABIC, "target": "ar", "source": "en", "model": "qwen2.5-7b-instruct",
                        "engine": "local", "skipped": False}

    assert len(calls) == 1
    call = calls[0]
    assert call["user"] == TEXT                                # stripped, and nothing else is sent
    assert call["system"].startswith("Translate the user's text into Arabic (ar).")
    assert "no notes, no quotes, no preamble" in call["system"]
    assert f"{TERM_PREFIX}GoDaddy" in call["system"]
    assert 0 < call["max_tokens"] <= 8192 and call["timeout"] == 120.0


async def test_no_vocabulary_line_when_the_terms_are_empty_or_off(h, monkeypatch):
    calls = await configure(h, monkeypatch)
    assert (await translate(h, text=TEXT, target="fr", source="en")).status_code == 200
    assert "Keep these terms" not in calls[0]["system"]

    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    assert (await h.client.put("/api/settings", json={"vocabulary_on": False})).status_code == 200
    assert (await translate(h, text=TEXT, target="fr", source="en")).status_code == 200
    assert "Keep these terms" not in calls[1]["system"]


async def test_a_disabled_term_is_not_pinned(h, monkeypatch):
    row = (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).json()
    assert (await h.client.patch(f"/api/vocabulary/{row['id']}", json={"enabled": False})).status_code == 200
    calls = await configure(h, monkeypatch)
    assert (await translate(h, text=TEXT, target="fr")).status_code == 200
    assert "GoDaddy" not in calls[0]["system"]


@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_both_prefixes_answer(h, monkeypatch, prefix):
    """One handler on both routers (Groq layout included): the Mac/Groq clients use /openai/v1."""
    calls = await configure(h, monkeypatch, reply="Bonjour le monde")
    r = await h.client.post(f"{prefix}/text/translate", json={"text": "Hello world", "target": "fr", "source": "en"})
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "Bonjour le monde" and r.json()["target"] == "fr"
    assert len(calls) == 1


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("body,status,error", [
    ({"text": "", "target": "ar"}, 422, "text is required"),
    ({"text": "   \n ", "target": "ar"}, 422, "text is required"),
    ({"text": "x" * (MAX_TEXT_CHARS + 1), "target": "ar"}, 413,
     f"text is too long (max {MAX_TEXT_CHARS} characters)"),
    ({"text": "hello", "target": "xx"}, 422, "unsupported target language: xx"),
    ({"text": "hello", "target": "ar", "source": "klingon"}, 422, "unsupported source language: klingon"),
])
async def test_validation_errors(h, body, status, error):
    r = await translate(h, **body)
    assert r.status_code == status, r.text
    assert r.json()["error"] == error
    assert r.json()["detail"]


async def test_an_unknown_field_is_refused(h):
    r = await translate(h, text="hello", target="ar", tone="formal")
    assert r.status_code == 422


async def test_the_length_limit_is_inclusive(h, monkeypatch):
    calls = await configure(h, monkeypatch)
    exact = "x" * MAX_TEXT_CHARS
    assert (await translate(h, text=exact, target="ar")).status_code == 200
    assert calls[0]["user"] == exact


# ---------------------------------------------------------------- no model / model failures
async def test_no_text_model_is_a_409_with_the_exact_copy(h):
    r = await translate(h, text="hello", target="ar")
    assert r.status_code == 409
    assert r.json()["error"] == "No text model is configured — pick one in System → Text model"
    assert r.json()["detail"] == "No model selected."


async def test_a_model_failure_is_a_502_with_its_reason(h, monkeypatch):
    reason = "No answer from host.docker.internal:1234 — is the local server on?"
    await configure(h, monkeypatch, reply=TextModelError(502, reason))
    r = await translate(h, text=TEXT, target="ar")
    assert r.status_code == 502
    assert r.json()["error"] == f"Couldn't translate — {reason}"
    assert r.json()["detail"] == reason


@pytest.mark.parametrize("status", [409, 502, 504])
async def test_any_model_error_status_becomes_a_502(h, monkeypatch, status):
    """`ready()` already said yes, so a later refusal (the Mac is busy) or a timeout is a failed translation,
    not a configuration 409: the client gets the model's reason behind the fixed 502 prefix."""
    await configure(h, monkeypatch, reply=TextModelError(status, "the Mac is transcribing right now"))
    r = await translate(h, text=TEXT, target="ar")
    assert r.status_code == 502
    assert r.json()["error"] == "Couldn't translate — the Mac is transcribing right now"


async def test_a_failure_never_echoes_credentials(h, monkeypatch):
    """The dictation app shows `error` verbatim: a Base URL with user:pass must not travel with it."""
    await configure(h, monkeypatch, reply=TextModelError(502, "http://bob:hunter2@lm:1234/v1 returned 500"))
    r = await translate(h, text=TEXT, target="ar")
    assert r.status_code == 502
    assert "hunter2" not in r.text
    assert r.json()["error"] == "Couldn't translate — http://lm:1234/v1 returned 500"


@pytest.mark.parametrize("reply", ["", "   \n ", '""'])
async def test_an_empty_answer_is_a_502(h, monkeypatch, reply):
    await configure(h, monkeypatch, reply=reply)
    r = await translate(h, text=TEXT, target="ar")
    assert r.status_code == 502
    assert r.json()["error"] == "Couldn't translate — the model returned no text"


async def test_an_unexpected_crash_is_a_502_not_a_500(h, monkeypatch):
    await configure(h, monkeypatch, reply=RuntimeError("boom"))
    r = await translate(h, text=TEXT, target="ar")
    assert r.status_code == 502
    assert r.json()["error"] == "Couldn't translate — the text model failed (RuntimeError)"


# ---------------------------------------------------------------- the same-language shortcut
async def test_same_source_and_target_skips_the_model(h, monkeypatch):
    calls = await configure(h, monkeypatch, reply="must not be used")
    r = await translate(h, text="  مرحبا  ", target="ar", source="ar")
    assert r.status_code == 200
    assert r.json() == {"text": "مرحبا", "target": "ar", "source": "ar", "model": "qwen2.5-7b-instruct",
                        "engine": "local", "skipped": True}
    assert calls == []


async def test_same_language_needs_no_text_model_at_all(h):
    r = await translate(h, text="hello", target="en", source="en")
    assert r.status_code == 200
    assert r.json()["skipped"] is True and r.json()["text"] == "hello"
    assert r.json()["model"] is None
    assert r.json()["engine"] == "local"          # the configured source (LM Studio is the default)


async def test_a_null_source_is_never_skipped(h, monkeypatch):
    calls = await configure(h, monkeypatch)
    assert (await translate(h, text="hello", target="en", source=None)).status_code == 200
    assert len(calls) == 1                        # no source hint: nothing says it already is English
    assert (await translate(h, text="hello", target="en", source="auto")).status_code == 200
    assert len(calls) == 2


# ---------------------------------------------------------------- auth (the app-wide gate + API_KEY)
async def test_the_access_password_gates_the_route(settings, make_harness, monkeypatch):
    settings.auth_pbkdf2_iterations = 1000
    settings.auth_trust_loopback = False
    h = await make_harness()
    calls = await configure(h, monkeypatch, reply="Bonjour")
    h.svc.auth.set_password(PASSWORD)

    r = await h.client.post("/v1/text/translate", json={"text": "hello", "target": "fr", "source": "en"})
    assert r.status_code == 401
    assert r.json()["error"]["type"] == "authentication_error"
    assert calls == []                            # the model is never reached

    ok = await h.client.post("/v1/text/translate", json={"text": "hello", "target": "fr", "source": "en"},
                             headers={"authorization": f"Bearer {PASSWORD}"})
    assert ok.status_code == 200 and ok.json()["text"] == "Bonjour"


API_KEY = "legacy-key-123"


async def test_api_key_gates_the_route_like_the_audio_routes(settings, make_harness, monkeypatch):
    """Code review W1: with API_KEY set (and no access password) /v1 is gated by `_authorized` alone, so this
    route must make the audio routes' check — otherwise a LAN client could spend the owner's provider key."""
    settings.api_key = API_KEY
    h = await make_harness()
    calls = await configure(h, monkeypatch, reply="Bonjour")
    body = {"text": "hello", "target": "fr", "source": "en"}

    missing = await h.client.post("/v1/text/translate", json=body)
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "invalid_api_key"
    assert missing.json()["error"]["type"] == "authentication_error"
    assert calls == []                            # the model is never reached

    wrong = await h.client.post("/v1/text/translate", json=body, headers={"authorization": "Bearer nope"})
    assert wrong.status_code == 401 and calls == []

    ok = await h.client.post("/v1/text/translate", json=body, headers={"authorization": f"Bearer {API_KEY}"})
    assert ok.status_code == 200 and ok.json()["text"] == "Bonjour"
    assert len(calls) == 1


async def test_open_without_an_api_key(h, monkeypatch):
    """No API_KEY in .env: exactly the old behaviour, no Authorization header needed."""
    calls = await configure(h, monkeypatch, reply="Bonjour")
    r = await translate(h, text="hello", target="fr", source="en")
    assert r.status_code == 200 and r.json()["text"] == "Bonjour" and len(calls) == 1


async def test_api_key_and_access_password_together(settings, make_harness, monkeypatch):
    """Both gates on: either credential is accepted on /v1 (the middleware's API_KEY union + `_authorized`)."""
    settings.auth_pbkdf2_iterations = 1000
    settings.auth_trust_loopback = False
    settings.api_key = API_KEY
    h = await make_harness()
    await configure(h, monkeypatch, reply="Bonjour")
    h.svc.auth.set_password(PASSWORD)
    body = {"text": "hello", "target": "fr", "source": "en"}

    assert (await h.client.post("/v1/text/translate", json=body)).status_code == 401
    for header in (f"Bearer {PASSWORD}", f"Bearer {API_KEY}"):
        r = await h.client.post("/v1/text/translate", json=body, headers={"authorization": header})
        assert r.status_code == 200, (header, r.text)


# ---------------------------------------------------------------- one call per request
async def test_the_model_is_called_exactly_once_per_request(h, monkeypatch):
    """The reply is returned as it is — it is never fed back to the model (no double translation)."""
    calls = await configure(h, monkeypatch, reply="Bonjour")
    for _ in range(2):
        r = await translate(h, text="hello", target="fr", source="en")
        assert r.status_code == 200 and r.json()["text"] == "Bonjour"
    assert [c["user"] for c in calls] == ["hello", "hello"]


# ---------------------------------------------------------------- the pieces
def test_clean_reply_strips_a_fence_and_one_quoting_layer_only():
    assert clean_reply("  Bonjour  ") == "Bonjour"
    assert clean_reply("```\nBonjour\n```") == "Bonjour"
    assert clean_reply("```text\nBonjour\n```") == "Bonjour"
    assert clean_reply('"Bonjour"') == "Bonjour"
    assert clean_reply("«Bonjour»") == "Bonjour"
    assert clean_reply('He said "Bonjour"') == 'He said "Bonjour"'     # only a fully-quoted reply
    assert clean_reply('"Bonjour') == '"Bonjour'
    assert clean_reply(None) == "" and clean_reply("   ") == ""


def test_terms_line_is_whole_and_bounded():
    assert terms_line(["GoDaddy", "نواف"]) == f"{TERM_PREFIX}GoDaddy, نواف"
    assert terms_line([]) == "" and terms_line(["  ", None]) == ""
    long_line = terms_line([f"term-{i:03d}" for i in range(200)])
    assert len(long_line) <= 550 and not long_line.endswith(",")
    assert long_line.startswith(f"{TERM_PREFIX}term-000, term-001")
    # the count bound on top of the character budget
    assert terms_line([f"t{i}" for i in range(60)], budget=100_000).count(",") == 49


def test_system_prompt_names_the_target_and_keeps_the_vocabulary_optional():
    plain = system_prompt("ja")
    assert plain.startswith("Translate the user's text into Japanese (ja).")
    assert "Keep these terms" not in plain
    pinned = system_prompt("ja", ["SABIC"])
    assert pinned == f"{plain}\n{TERM_PREFIX}SABIC"


def test_check_strips_and_maps_auto_to_none():
    assert check("  hello  ", "AR", "auto") == ("hello", "ar", None)
    assert check("hello", "ar", "") == ("hello", "ar", None)
    assert check("hello", "ar", "EN") == ("hello", "ar", "en")


def test_max_tokens_grows_with_the_text_and_is_capped():
    assert max_tokens_for("") == 512
    assert max_tokens_for("x" * 200) == 612
    assert max_tokens_for("x" * MAX_TEXT_CHARS) == 8192


# ---------------------------------------------------------------- #54: a translation is a residency scope
def lm_studio(models=("qwen2.5-7b-instruct",), *, loaded=(), events=None):
    """LM Studio's own `/api/v1` API for a translation (#54): the model list, `load` and `unload`.

    Appends `("load" | "unload", payload)` to `events` (shared with a monkeypatched `Worker.unload`, so a test can
    assert what happened first). `generate()` is still a fake here — this is about the scope around the call.
    """
    state = {"loaded": {k: [f"inst-{k}"] for k in loaded}}

    def handler(request):
        path = request.url.path
        if not path.startswith("/api/"):
            raise AssertionError(f"a translation must not call {path}")
        if path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [
                {"key": k, "loaded_instances": [{"id": i} for i in state["loaded"].get(k, [])]} for k in models]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            events.append(("load", body))
            state["loaded"].setdefault(body["model"], []).append(f"new-{body['model']}")
            return httpx.Response(200, json={"instance_id": f"new-{body['model']}", "status": "loaded"})
        events.append(("unload", body))
        return httpx.Response(200, json={"instance_id": body.get("instance_id")})

    return httpx.MockTransport(handler)


async def test_a_translation_releases_whisper_then_loads_and_unloads_the_model(h, monkeypatch):
    events = []

    async def release():
        events.append(("whisper", None))
        return {}

    monkeypatch.setattr(h.worker, "unload", release)
    await h.client.put("/api/textmodel", json={"unload_whisper": True})
    calls = await configure(h, monkeypatch, reply="Bonjour")
    monkeypatch.setattr(h.svc.text_models, "http_transport", lm_studio(events=events))

    r = await translate(h, text=TEXT, target="fr", source="en")
    assert r.status_code == 200 and r.json()["text"] == "Bonjour"
    assert [e[0] for e in events] == ["whisper", "load", "unload"]     # released **before** the load
    assert events[1][1] == {"model": "qwen2.5-7b-instruct"}
    assert events[2][1] == {"instance_id": "new-qwen2.5-7b-instruct"}
    assert len(calls) == 1                                            # the one translation


async def test_the_switch_off_keeps_whisper_warm_and_still_manages_the_model(h, monkeypatch):
    events = []

    async def release():
        events.append(("whisper", None))
        return {}

    monkeypatch.setattr(h.worker, "unload", release)
    await configure(h, monkeypatch, reply="Bonjour")
    monkeypatch.setattr(h.svc.text_models, "http_transport", lm_studio(events=events))

    assert (await translate(h, text=TEXT, target="fr", source="en")).status_code == 200
    assert [e[0] for e in events] == ["load", "unload"]               # the model still comes and goes
    assert h.worker.unloads == 0                                      # None is the built-in's default: not "on"


async def test_a_model_the_owner_loaded_is_left_alone_by_a_translation(h, monkeypatch):
    events = []
    await h.client.put("/api/textmodel", json={"unload_whisper": True})
    await configure(h, monkeypatch, reply="Bonjour")
    monkeypatch.setattr(h.svc.text_models, "http_transport",
                        lm_studio(loaded=("qwen2.5-7b-instruct",), events=events))

    assert (await translate(h, text=TEXT, target="fr", source="en")).status_code == 200
    assert events == []                                               # no load, no unload, nothing else


async def test_a_translation_on_builtin_touches_no_lm_studio_api(h, monkeypatch):
    async def release():
        raise AssertionError("a built-in translation must not release Whisper")

    monkeypatch.setattr(h.worker, "unload", release)
    await h.client.put("/api/textmodel", json={"unload_whisper": True})
    calls = await configure(h, monkeypatch, reply="Bonjour", source="builtin", model="")

    def boom(request):
        raise AssertionError("a built-in translation must not call LM Studio")

    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(boom))
    r = await translate(h, text=TEXT, target="fr", source="en")
    assert r.status_code == 200 and r.json()["engine"] == "builtin"
    assert len(calls) == 1


async def test_a_translation_on_cloud_touches_no_lm_studio_api(h, monkeypatch):
    async def release():
        raise AssertionError("a cloud translation must not release Whisper")

    monkeypatch.setattr(h.worker, "unload", release)
    h.svc.providers.create(kind="openai_compatible", base_url="http://p.local/v1", model="deepseek", api_key="k")
    await h.client.put("/api/textmodel", json={"cloud_allowed": True, "unload_whisper": True})
    calls = await configure(h, monkeypatch, reply="Bonjour", source="cloud", model="deepseek")

    def boom(request):
        raise AssertionError("a cloud translation must not call LM Studio")

    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(boom))
    r = await translate(h, text=TEXT, target="fr", source="en")
    assert r.status_code == 200 and r.json()["engine"] == "cloud"
    assert len(calls) == 1


async def test_a_translation_whose_model_will_not_load_is_the_contract_502(h, monkeypatch):
    def handler(request):
        if request.url.path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [{"key": "qwen2.5-7b-instruct", "loaded_instances": []}]})
        return httpx.Response(500, json={"error": "failed to load model"})

    calls = await configure(h, monkeypatch, reply="Bonjour")
    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(handler))
    r = await translate(h, text=TEXT, target="fr", source="en")
    assert r.status_code == 502
    assert r.json()["error"].startswith("Couldn't translate — LM Studio at host.docker.internal:1234 could not load")
    assert calls == []                                                # no translation was ever sent
