"""Laptop-filed translate defects (30 Oct): BUG-1 (an Arabic take detected `en` came back as Latin transliteration,
"already English") and BUG-2 (the text model never loaded on the 8 GB card: LM Studio `model_load_failed … failed
to allocate buffer for kv cache` while Whisper stayed resident, and the note just said "unavailable").

Fakes only: the conftest worker, a MockTransport LM Studio, the gpu-share unit fakes. No LLM calls, no keys.
"""
import asyncio
import json

import httpx
import pytest

from whisper_app.audio_translate import looks_english, note_whisper
from whisper_app.gpu_share import GpuShare, load_failed, load_reason
from whisper_app.models import MODELS

from test_gpu_share import LM_URL, FakeCuda, Pool, Settings, Workers

TURBO, LARGE = MODELS["turbo"], MODELS["large-v3"]
TRANSLIT = "Ana bidi aruh al souq bukra inshallah"            # what Turbo wrote for Arabic speech, labelled en
ENGLISH = "I want to go to the market tomorrow, God willing"
KV_ERROR = "model_load_failed: Failed to initialize the context: failed to allocate buffer for kv cache"
LAPTOP_LM = "http://gpu-laptop:1234/v1"                       # not provably the worker's machine (BUG-2's case)


async def _post(h, wav, **data):
    with open(wav, "rb") as f:
        return await h.client.post("/v1/audio/translations", files={"file": ("a.wav", f, "audio/wav")}, data=data)


def _seq(h):
    return [(c["model"], c["task"], c["language"]) for c in h.worker.calls]


async def fake_generate(h, monkeypatch, reply):
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})
    calls = []

    async def generate(system, user, max_tokens=None, timeout=None):
        calls.append(user)
        return reply(user) if callable(reply) else reply
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    return calls


# ------------------------------------------------------------------ BUG-1: the "en" detection is not trusted alone
@pytest.mark.parametrize("text,english", [
    ("Please send the report to Ahmed by Friday.", True),
    ("Thank you.", True),
    ("مرحبا access to GoDaddy", True),                       # names may stay in Arabic (the guard's rule)
    ("", True),
    (TRANSLIT, False),
    ("Yalla habibi shu akhbarak", False),
    ("مرحبا بالجميع هنا اليوم", False),
    ("GoDaddy DNS settings update", True),                   # terse English: no Arabizi evidence -> English
    ("Open Spotify", True),
    ("I’m on my way", True),                                 # typographic apostrophe (review S2)
    ("Wait 5 min", True),                                    # one weak Arabizi-looking word is not evidence
    ("Meet at 3pm, room 7", True),
    ("3ala tool, ma3a el shabab", False),                    # 3/7 used as Arabic letters
    ("rayeh al-souq", False),                                # al- prefix
])
def test_looks_english(text, english):
    assert looks_english(text) is english


async def test_an_en_detection_whose_text_is_transliteration_is_translated_by_the_text_model(h, wav, monkeypatch):
    calls = await fake_generate(h, monkeypatch, ENGLISH)
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": TRANSLIT}]
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": ENGLISH, "served_by_note": "transcribed, then translated by qwen-4b"}
    assert calls == [TRANSLIT]
    assert {(m, t) for m, t, _ in _seq(h)} == {(TURBO, "transcribe")}        # no Large-v3


WEAK = "yalla go now"                    # one strong Arabizi word only: a text model's echo may be believed


async def test_a_suspect_en_take_the_text_model_echoes_is_english_after_all(h, wav, monkeypatch):
    """Round 2 (QA-1), narrowed in round 3 (W1): with WEAK evidence, the text model handing the Latin text back
    unchanged = it is English."""
    calls = await fake_generate(h, monkeypatch, lambda user: user)
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": WEAK}]
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": WEAK, "served_by_note": "already English"} and calls == [WEAK]
    assert {(m, t) for m, t, _ in _seq(h)} == {(TURBO, "transcribe")}


async def test_a_strong_arabizi_take_the_text_model_echoes_goes_to_large_v3_with_arabic(h, wav, monkeypatch):
    """Round 3 W1: strong evidence (many Arabizi words) echoed back is not English — Large-v3, source ar."""
    await fake_generate(h, monkeypatch, lambda user: user)
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": TRANSLIT}]
    h.worker.segments_fn = lambda sec, model: ([{"start": 0.0, "end": 2.9, "text": ENGLISH}]
                                               if model == LARGE else h.worker.segments)
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": ENGLISH, "served_by_note": "translated by Whisper large-v3 (text model unavailable)"}
    assert _seq(h)[-1] == (LARGE, "translate", "ar")


async def test_an_arabic_script_echo_is_never_already_english(h, wav, monkeypatch):
    """The echo rule is for Latin text only: an `ar` take echoed back still goes to Large-v3."""
    await fake_generate(h, monkeypatch, lambda user: user)
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "مرحبا بالجميع هنا اليوم"}]
    h.worker.segments_fn = lambda sec, model: ([{"start": 0.0, "end": 2.9, "text": "Hello everyone here today"}]
                                               if model == LARGE else h.worker.segments)
    r = await _post(h, wav)
    assert r.status_code == 200 and r.json()["text"] == "Hello everyone here today"
    assert _seq(h)[-1][:2] == (LARGE, "translate")


async def test_a_suspect_en_take_with_no_text_model_uses_large_v3_with_arabic_fixed(h, wav):
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": TRANSLIT}]
    r = await _post(h, wav)
    assert r.status_code == 200 and _seq(h)[-1] == (LARGE, "translate", "ar")


async def test_a_real_english_take_stays_a_cheap_pass_through(h, wav, monkeypatch):
    calls = await fake_generate(h, monkeypatch, ENGLISH)
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "Please send the report to Ahmed by Friday."}]
    r = await _post(h, wav)
    assert r.json() == {"text": "Please send the report to Ahmed by Friday.", "served_by_note": "already English"}
    assert calls == [] and {(m, t) for m, t, _ in _seq(h)} == {(TURBO, "transcribe")}


async def test_an_arabic_detection_keeps_its_own_language_for_the_backup(h, wav):
    """Only a suspect `en` take is fixed to Arabic; an `ar` take keeps the detected language (unchanged)."""
    r = await _post(h, wav)
    assert r.status_code == 200 and _seq(h)[-1] == (LARGE, "translate", "ar")


# ------------------------------------------------------------------ BUG-2: free Whisper when the load is refused
def lm_studio(h, *, fail_until_unloaded=True, always_fail=False):
    """LM Studio on a full 8 GB card: `/models/load` is refused for the KV cache while Whisper is resident."""
    state = {"loaded": [], "log": []}

    async def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "type": "llm", "size_bytes": 3_400_000_000,
                 "loaded_instances": [{"id": i, "config": {}} for i in state["loaded"]]}]})
        if path.endswith("/api/v1/models/load"):
            state["log"].append(("load", h.worker.unloads))
            if always_fail or (fail_until_unloaded and h.worker.unloads == 0):
                return httpx.Response(500, json={"error": KV_ERROR})
            state["loaded"].append("new-lfm")
            return httpx.Response(200, json={"instance_id": "new-lfm"})
        if path.endswith("/api/v1/models/unload"):
            state["log"].append(("unload", json.loads(request.content)["instance_id"]))
            state["loaded"].clear()
            return httpx.Response(200, json={})
        if path.endswith("/chat/completions"):
            state["log"].append(("chat",))
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": ENGLISH}}]})
        return httpx.Response(404, json={"error": "not found"})
    return httpx.MockTransport(handler), state


async def use_laptop_lm(h, monkeypatch, policy="always", **kw):
    transport, state = lm_studio(h, **kw)
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    r = await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "lfm3-1.7b", "base_url": LAPTOP_LM})
    assert r.status_code == 200, r.text
    assert (await h.client.put("/api/gpu-share", json={"policy": policy})).status_code == 200
    return state


@pytest.mark.parametrize("policy", ["always", "smart"])
async def test_a_refused_load_frees_whisper_and_the_retry_translates(h, wav, monkeypatch, policy):
    state = await use_laptop_lm(h, monkeypatch, policy)
    assert (await h.client.get("/api/gpu-share")).json()["domain"]["shared"] is False   # the laptop's view
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": ENGLISH, "served_by_note": "transcribed, then translated by lfm3-1.7b"}
    assert h.worker.unloads == 1
    loads = [e for e in state["log"] if e[0] == "load"]
    assert loads == [("load", 0), ("load", 1)]                    # refused, Whisper freed, loaded
    assert state["log"][-1] == ("unload", "new-lfm")              # our instance goes at the end (#54)
    ev = h.svc.gpu_share.events()[0]
    assert ev["retry"] is True and ev["task"] == "translate" and ev["outcome"] == "freed"
    assert "couldn't load lfm3-1.7b" in ev["reason"]
    assert {(m, t) for m, t, _ in _seq(h)} == {(TURBO, "transcribe")}        # no Large-v3


async def test_a_load_that_still_fails_says_why_in_the_note(h, wav, monkeypatch):
    state = await use_laptop_lm(h, monkeypatch, always_fail=True)
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    note = r.json()["served_by_note"]
    assert note == ("text model couldn't load: model_load_failed: Failed to initialize the context: failed to "
                    "allocate buffer for kv cache — translated by Whisper large-v3")
    assert h.worker.unloads == 1 and len([e for e in state["log"] if e[0] == "load"]) == 2
    assert _seq(h)[-1][:2] == (LARGE, "translate")


async def test_policy_off_never_frees_whisper_but_still_names_the_reason(h, wav, monkeypatch):
    state = await use_laptop_lm(h, monkeypatch, policy="off")
    r = await _post(h, wav)
    assert r.json()["served_by_note"].startswith("text model couldn't load: model_load_failed")
    assert h.worker.unloads == 0 and len([e for e in state["log"] if e[0] == "load"]) == 1


async def test_a_non_load_error_is_not_retried(h, wav, monkeypatch):
    from whisper_app.text_models import TextModelError
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})
    seen = []

    async def generate(system, user, max_tokens=None, timeout=None):
        seen.append(1)
        raise TextModelError(502, "LM Studio answered 500")
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    r = await _post(h, wav)
    assert r.json()["served_by_note"] == "translated by Whisper large-v3 (text model unavailable)"
    assert seen == [1] and h.worker.unloads == 0


# ------------------------------------------------------------------ the pure helpers + the gpu_share method
def test_load_failed_and_its_reason():
    msg = f"LM Studio at host.docker.internal:1234 could not load lfm3-1.7b: {KV_ERROR}"
    assert load_failed(msg) and load_reason(msg) == KV_ERROR
    assert load_failed("CUDA out of memory") and load_reason("CUDA out of memory") == "out of GPU memory"
    assert not load_failed("LM Studio answered 500") and not load_failed("No answer from x — is LM Studio running?")
    assert len(load_reason("could not load m: " + "x" * 500)) <= 121
    assert note_whisper("large-v3", "out of GPU memory") == \
        "text model couldn't load: out of GPU memory — translated by Whisper large-v3"
    assert note_whisper("large-v3") == "translated by Whisper large-v3 (text model unavailable)"


def _share(worker, *, policy="always", workers=None, **settings):
    st = Settings(gpu_share_policy=policy, **settings)
    return GpuShare(read_setting=st.read, write_setting=st.write, workers=workers or Workers(),
                    pool=Pool(worker), clock=lambda: 100.0)


CFG = {"source": "lmstudio", "model": "lfm3-1.7b", "base_url": LM_URL}


async def test_free_whisper_after_a_failed_load_on_a_lan_worker():
    """The laptop: the worker registered by its LAN address, LM Studio by host.docker.internal — the URLs prove
    nothing, so the first decision did nothing; the refused load does."""
    cuda = FakeCuda(free=(900, 4800), loaded=("large-v3",))
    share = _share(cuda, workers=Workers(url="http://192.168.1.50:9000/v1"))
    assert share.domain_for(None, LM_URL).shared is False
    ev = await share.free_whisper_after_failed_load(CFG, task="translate", reason="out of GPU memory")
    assert cuda.unloads == ["large-v3"] and ev["retry"] and ev["outcome"] == "freed"
    assert share.events()[0] is ev and ev["line"].startswith("freed Whisper large-v3")


@pytest.mark.parametrize("case", ["off", "no-worker", "busy", "nothing-loaded", "cloud"])
async def test_free_whisper_after_a_failed_load_refuses(case):
    cuda = FakeCuda(loaded=() if case == "nothing-loaded" else ("large-v3",), busy=case == "busy")
    share = _share(cuda, policy="off" if case == "off" else "always",
                   **({"gpu_share_worker": "none"} if case == "no-worker" else {}))
    cfg = {**CFG, "source": "cloud"} if case == "cloud" else CFG
    assert await share.free_whisper_after_failed_load(cfg, task="translate", reason="x") is None
    assert cuda.unloads == []


# ------------------------------------------------------------------ round 2: review W1/W2/S1 + the same-machine fix
def test_load_reason_never_carries_an_address():
    msg = "LM Studio at 192.168.1.50:1234 answered 500: see http://192.168.1.50:1234/logs for out of memory"
    reason = load_reason(msg)
    assert "192.168" not in reason and "http" not in reason and reason == "out of GPU memory"
    detail = load_reason("LM Studio at app.local:1234 could not load m: LM Studio at app.local:1234 said kv cache")
    assert "app.local" not in detail and "kv cache" in detail


async def test_a_load_refused_for_another_reason_frees_nothing(h, wav, monkeypatch):
    """Review W2: only a memory refusal frees Whisper; "model not found" goes straight to the note."""
    transport, state = lm_studio(h, always_fail=True)

    async def handler(request):
        if request.url.path.endswith("/api/v1/models/load"):
            state["log"].append(("load", h.worker.unloads))
            return httpx.Response(404, json={"error": "model_not_found: lfm3-1.7b"})
        return await transport.handle_async_request(request)
    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(handler))
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "lfm3-1.7b", "base_url": LAPTOP_LM})
    await h.client.put("/api/gpu-share", json={"policy": "always"})
    r = await _post(h, wav)
    assert r.json()["served_by_note"] == \
        "text model couldn't load: model_not_found: lfm3-1.7b — translated by Whisper large-v3"
    assert h.worker.unloads == 0 and state["log"] == [("load", 0)]


async def test_freeing_that_did_not_help_is_not_repeated_until_a_settings_change(h, wav, monkeypatch):
    """Review W1: LM Studio really is elsewhere — the second take does not unload Whisper again."""
    state = await use_laptop_lm(h, monkeypatch, always_fail=True)
    await _post(h, wav)
    assert h.worker.unloads == 1
    await _post(h, wav)
    assert h.worker.unloads == 1 and len([e for e in state["log"] if e[0] == "load"]) == 3
    await h.client.put("/api/gpu-share", json={"margin_mb": 700})          # a settings change re-opens it
    await _post(h, wav)
    assert h.worker.unloads == 2


async def test_freeing_that_helped_makes_the_domain_shared(h, wav, monkeypatch):
    """Review W1: once a free let LM Studio load, the domain shares one memory: the next take's policy (Always)
    frees Whisper **before** the load, so LM Studio is never refused again."""
    state = await use_laptop_lm(h, monkeypatch)
    await _post(h, wav)
    domain = (await h.client.get("/api/gpu-share")).json()["domain"]
    assert domain["shared"] is True and "freeing Whisper let LM Studio load" in domain["why"]
    before = len(state["log"])
    h.worker.unloads = 0                                         # the fake refuses while no unload was counted
    r = await _post(h, wav)
    assert r.json()["served_by_note"] == "transcribed, then translated by lfm3-1.7b"
    assert [e for e in state["log"][before:] if e[0] == "load"] == [("load", 1)]   # freed first, loaded once


async def test_a_worker_on_this_hosts_lan_address_is_the_same_machine():
    """BUG-2's root cause: the worker by its LAN name/IP, LM Studio by host.docker.internal. The host helper's
    `hostname` / `addresses` (host.json) make them one machine — for clean-up and translate alike. A name that
    must be resolved is resolved off the loop (`prime`); `domain_for` only reads the cache (round 3 W2)."""
    info = {"hostname": "gpu-laptop", "addresses": ["192.168.1.50", "172.17.0.1"]}
    resolved = []

    def resolve(host):
        resolved.append(host)
        return {"192.168.1.50"} if host == "gpu-laptop.lan" else set()

    def share_for(url):
        return GpuShare(read_setting=Settings().read, write_setting=Settings().write, workers=Workers(url=url),
                        pool=Pool(FakeCuda()), host_info=lambda: info, resolve=resolve)
    for url in ("http://192.168.1.50:9000/v1", "http://gpu-laptop:9000/v1", "http://gpu-laptop.local:9000/v1"):
        d = share_for(url).domain_for(None, LM_URL)
        assert (d.shared, d.why) == (True, "same machine (this host's own address)"), url
    assert resolved == []                                        # direct matches need no lookup
    lan = share_for("http://gpu-laptop.lan:9000/v1")
    await lan.prime(None, LM_URL)
    d = lan.domain_for(None, LM_URL)
    assert (d.shared, d.why) == (True, "same machine (this host's own address)")
    assert resolved == ["gpu-laptop.lan"]                        # names only; an IP literal is never resolved
    assert share_for("http://192.168.1.60:9000/v1").domain_for(None, LM_URL).shared is False   # another machine
    no_helper = GpuShare(read_setting=Settings().read, write_setting=Settings().write,
                         workers=Workers(url="http://192.168.1.50:9000/v1"), pool=Pool(FakeCuda()))
    assert no_helper.domain_for(None, LM_URL).shared is False    # no helper: as before


async def test_a_slow_resolver_never_blocks_the_event_loop(monkeypatch):
    """Round 3 W2: `domain_for` never resolves on the loop; a miss is "not this host" while a bounded lookup runs
    in a thread; a timeout is cached (5 min) like an answer, so the resolver is not hammered."""
    import time as _time
    from whisper_app import gpu_share as gs
    monkeypatch.setattr(gs, "RESOLVE_TIMEOUT_SEC", 0.2)
    info = {"hostname": "gpu-laptop", "addresses": ["192.168.1.50"]}
    calls = []

    def slow(host):
        calls.append(host)
        _time.sleep(1.0)                                         # a DNS server that does not answer in time
        return {"192.168.1.50"}
    share = GpuShare(read_setting=Settings().read, write_setting=Settings().write,
                     workers=Workers(url="http://gpu-laptop.lan:9000/v1"), pool=Pool(FakeCuda()),
                     host_info=lambda: info, resolve=slow)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    assert share.domain_for(None, LM_URL).shared is False        # a miss: not this host (yet), no wait
    assert loop.time() - t0 < 0.1
    await asyncio.sleep(0.4)                                     # the loop keeps running meanwhile
    assert share.domain_for(None, LM_URL).shared is False        # the lookup timed out: cached as no addresses
    await share.prime(None, LM_URL)                              # cached: no second lookup
    assert calls == ["gpu-laptop.lan"]


async def test_nothing_to_free_is_worded_honestly():
    """QA (a) / review S4: no "freed Whisper" in the event when nothing was freed."""
    cuda = FakeCuda(loaded=())
    share = _share(cuda)
    assert await share.free_whisper_after_failed_load(CFG, task="translate", reason="out of GPU memory") is None
    ev = share.events()[0]
    assert ev["outcome"] == "nothing-to-free" and "freed" not in ev["reason"] and ev["line"] is None
