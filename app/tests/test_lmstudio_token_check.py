"""A65: the LM Studio token checked as you type (`POST /api/textmodel/lmstudio-token/check`).
A fake LM Studio only (httpx.MockTransport): no network, no real token, nothing saved."""
import logging

import httpx
import pytest

from whisper_app.text_models import TOKEN_BAD, TOKEN_SETTING, TextModelError

from test_lmstudio_token import TOKEN, fake_lmstudio, lm
from test_text_models import FakeSettings, service


async def test_an_accepted_token_answers_ok_and_saves_nothing(tmp_path):
    svc, s, seen = lm(tmp_path, server_token=TOKEN)
    out = await svc.check_lmstudio_token(f"  {TOKEN}  ")
    assert out == {"ok": True, "code": "accepted", "message": "LM Studio accepted this token."}
    assert seen == [("/v1/models", f"Bearer {TOKEN}")]
    assert TOKEN_SETTING not in s.data                                           # nothing saved


async def test_a_refused_token_says_so(tmp_path):
    svc, s, seen = lm(tmp_path, server_token=TOKEN)
    out = await svc.check_lmstudio_token("sk-lm-wrong-0123456789")
    assert out == {"ok": False, "code": "refused", "message": "LM Studio refused this token."}


async def test_the_draft_wins_over_a_saved_token_and_leaves_it_alone(tmp_path):
    svc, s, seen = lm(tmp_path, token_saved="sk-lm-saved-0123456789", server_token=TOKEN)
    assert (await svc.check_lmstudio_token(TOKEN))["ok"] is True
    assert seen[-1][1] == f"Bearer {TOKEN}"
    assert s.data[TOKEN_SETTING] == "sk-lm-saved-0123456789"                      # still the saved one


async def test_unreachable_and_other_errors(tmp_path):
    def boom(request):
        raise httpx.ConnectError("down")

    svc, *_ = service(tmp_path, settings=FakeSettings(), transport=httpx.MockTransport(boom))
    out = await svc.check_lmstudio_token(TOKEN)
    assert out["ok"] is False and out["code"] == "unreachable" and TOKEN not in str(out)
    svc, *_ = service(tmp_path, settings=FakeSettings(), transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert (await svc.check_lmstudio_token(TOKEN))["code"] == "unexpected"


@pytest.mark.parametrize("bad", ["", None, "two words", "a" * 600, 5, ["x"], "line\nbreak"])
async def test_a_malformed_token_is_a_422_that_never_repeats_it(tmp_path, bad):
    svc, _s, seen = lm(tmp_path)
    with pytest.raises(TextModelError) as e:
        await svc.check_lmstudio_token(bad)
    assert e.value.status == 422 and str(e.value) == TOKEN_BAD
    assert seen == []                                                             # nothing was sent anywhere


async def test_the_route_checks_limits_and_never_logs_the_token(make_harness, caplog):
    caplog.set_level(logging.DEBUG)
    transport, seen = fake_lmstudio(TOKEN)
    h = await make_harness(text_transport=transport)
    r = await h.client.post("/api/textmodel/lmstudio-token/check", json={"token": TOKEN})
    assert r.status_code == 200 and r.json()["ok"] is True and TOKEN not in r.text
    r = await h.client.post("/api/textmodel/lmstudio-token/check", json={"token": "bad token"})
    assert r.status_code == 422 and "bad token" not in r.text
    assert TOKEN not in caplog.text
    r = await h.client.post("/api/textmodel/lmstudio-token/check", json={"token": TOKEN},
                            headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    for _ in range(12):
        r = await h.client.post("/api/textmodel/lmstudio-token/check", json={"token": TOKEN})
    assert r.status_code == 429
