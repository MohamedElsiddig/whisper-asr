"""P3.5 live transcription: overlap de-dup, language detect-then-fix, busy/offline, expiry, warm model, filters."""
import asyncio
import os

import numpy as np
import pytest

from conftest import FakeWorker
from whisper_app.live import IDLE_EXPIRE_SEC, WARM_MIN, ChannelState, trim_repeated_prefix
from whisper_app.rules import ARABIC_LEAD_IN

SR = 16000
STEP, OVERLAP = 4.0, 2.0


# ---------------------------------------------------------------- a scripted "speaker" and a worker that hears it
def timeline(n=120, gap=0.5, dur=0.4):
    """Ground truth: word i spoken at i*gap seconds for `dur` seconds."""
    return [(round(i * gap, 3), round(i * gap + dur, 3), f"w{i}") for i in range(n)]


def heard(words, t0, length, group, variant=False):
    """What a worker returns for the window [t0, t0+length): the words fully inside it, `group` per segment,
    window-relative. `variant` re-renders the overlap differently (capitals, punctuation), as Whisper does."""
    inside = [w for w in words if w[0] >= t0 - 1e-6 and w[1] <= t0 + length + 1e-6]
    segs = []
    for k in range(0, len(inside), group):
        g = inside[k:k + group]
        text = " ".join(x[2] for x in g)
        if variant and k == 0:
            text = text[:1].upper() + text[1:] + ","
        segs.append({"start": round(g[0][0] - t0, 3), "end": round(g[-1][1] - t0, 3), "text": text})
    return segs


def windows(total_sec, step=STEP, overlap=OVERLAP):
    """(t0, length) as web/src/lib/liveWindow.ts LiveWindower emits them."""
    out, t = [], step
    while t <= total_sec + 1e-9:
        length = min(step + overlap, t)
        out.append((round(t - length, 3), length))
        t += step
    return out


class ClientView:
    """The browser's merge (web/src/lib/liveWindow.ts mergeLive), reduced: finals accumulate, the tentative line
    of a speaker is replaced by each response."""

    def __init__(self):
        self.finals, self.tentative = [], {}

    def apply(self, segs):
        for sp in {s.get("speaker") for s in segs}:
            self.tentative.pop(sp, None)
        for s in segs:
            if s["final"]:
                self.finals.append(s)
            else:
                self.tentative[s.get("speaker")] = s

    def words(self):
        lines = sorted(self.finals + list(self.tentative.values()), key=lambda s: s["start"])
        return " ".join(s["text"] for s in lines).replace(",", "").lower().split()


@pytest.mark.parametrize("group", [3, 5, 7, 12])
@pytest.mark.parametrize("variant", [False, True])
def test_merge_synthetic_overlap_no_loss_no_repeat(group, variant):
    words = timeline()
    st, view = ChannelState(None), ClientView()
    wins = windows(56)
    for t0, length in wins:
        segs = [{**s, "start": s["start"] + t0, "end": s["end"] + t0} for s in heard(words, t0, length, group, variant)]
        out = st.merge(t0, segs)
        assert sum(not s["final"] for s in out) <= 1            # one trailing in-progress line
        view.apply(out)
    last_end = wins[-1][0] + wins[-1][1]
    expected = [w[2] for w in words if w[1] <= last_end + 1e-6]
    assert view.words() == expected
    starts = [s["start"] for s in view.finals]
    assert starts == sorted(starts)                             # absolute, monotonic


def test_merge_drops_segments_inside_final_time():
    st = ChannelState(None)
    st.merge(0, [{"start": 0.0, "end": 2.0, "text": "hello there"}, {"start": 2.0, "end": 3.9, "text": "how are"}])
    st.merge(4, [{"start": 4.0, "end": 6.0, "text": "you today"}, {"start": 6.0, "end": 7.0, "text": "fine"}])
    assert st.final_until == pytest.approx(6.0)
    # the next window re-hears final time ("today") and the tentative line in full ("fine ..."): the first is
    # dropped, the tentative line is replaced by the new rendering
    assert st.merge(5, [{"start": 5.0, "end": 5.9, "text": "today"}, {"start": 6.0, "end": 7.5, "text": "fine and you"}]) \
        == [{"start": 6.0, "end": 7.5, "text": "fine and you", "final": False}]
    assert st.final_until == pytest.approx(6.0)


def test_trim_repeated_prefix_engine_switch_wording():
    # Arabic forms the two engines disagree on: ta marbuta/ha, alef maqsura/ya, harakat, alef hamza
    assert trim_repeated_prefix("شغل أضواء غرفة المعيشة الآن", "غرفه المعيشه الان في المكتب") == ("في المكتب", True)
    assert trim_repeated_prefix("ذهب علَى الطريق السريع", "على الطريق السريع ثم") == ("ثم", True)
    # a near spelling inside the overlap (Turbo "colour" / Cohere "color" style)
    assert trim_repeated_prefix("we mailed the colour proofs", "the color proofs on Friday") == ("on Friday", True)
    # genuine new speech that merely looks alike is not trimmed
    assert trim_repeated_prefix("we ship the release", "the relays go on Friday") == ("the relays go on Friday", False)
    assert trim_repeated_prefix("شغل المروحة", "اطفئ الضوء") == ("اطفئ الضوء", False)


def test_trim_repeated_prefix_digits_never_fuzzy():
    assert trim_repeated_prefix("see you at 10:30 sharp", "10:35 sharp then") == ("10:35 sharp then", False)
    assert trim_repeated_prefix("code 12345 ok", "12346 ok done") == ("12346 ok done", False)


def test_trim_repeated_prefix_fuzzy_no_false_trim():
    # QA adversarial: look-alikes that must stay (single fuzzy/short matches, below the 2-word run)
    for prev, new in [("we need the form", "from the office today"), ("send the form to him", "from him to them"),
                      ("اشتريت كتابا جديدا", "كتب جديدة كثيرة"), ("اكتب الرسالة", "كتاب الرسالة"),
                      ("I will see the data", "the date is set"), ("pay 1500 riyals", "pay 1501 riyals"),
                      ("هذا جيد جدا", "جدا جدا جدا"), ("افتح الباب الان", "افتح النافذه")]:
        assert trim_repeated_prefix(prev, new) == (new, False), (prev, new)
    # a real overlap with English/Arabic mixed is still trimmed
    assert trim_repeated_prefix("شغل the lights الان", "the light الان في المطبخ") == ("في المطبخ", True)


def test_trim_repeated_prefix_numbers_differing_one_digit():
    assert "0501234568 ok" in trim_repeated_prefix("the number is 0501234567", "is 0501234568 ok")[0]
    assert trim_repeated_prefix("total 10000 dollars", "total 10001 dollars")[0] != ""


def test_trim_repeated_prefix():
    assert trim_repeated_prefix("we will ship the release", "the release on Friday") == ("on Friday", True)
    assert trim_repeated_prefix("we will ship the release.", "The release, on Friday.") == ("on Friday.", True)
    assert trim_repeated_prefix("alpha beta gamma", "delta epsilon") == ("delta epsilon", False)
    # a match in the middle of the old text is not an overlap
    assert trim_repeated_prefix("the release was late and then we", "the release on Friday")[1] is False
    assert trim_repeated_prefix("سوف نطلق النسخة يوم", "النسخة يوم الجمعة") == ("الجمعة", True)
    # Turbo -> Cohere between windows: Cohere capitalises and punctuates, the overlap is still found
    assert trim_repeated_prefix("the quick brown fox jumps over the lazy dog",
                                "Fox jumps over the lazy dog. Next sentence here.") == ("Next sentence here.", True)


# ---------------------------------------------------------------- the API
class LiveFake(FakeWorker):
    """Decodes the window's t0 from its first sample (the tests put t0/1000 there) and answers from a timeline."""

    def __init__(self, words=None, group=5):
        super().__init__()
        self.words, self.group = words or timeline(), group
        self.reply = None                                      # fixed segments instead of the timeline

    async def transcribe(self, pcm_path, language, prompt, audio_sec, start_byte=0, length=None, model=None,
                         task="transcribe", words=False):
        await super().transcribe(pcm_path, language, prompt, audio_sec, start_byte, length, model, task)
        if self.reply is not None:
            return {"language": language or self.detected, "segments": self.reply}
        first = np.fromfile(pcm_path, dtype="<f4", count=1)[0]
        return {"language": language or self.detected, "segments": heard(self.words, round(float(first) * 1000, 3),
                                                                         audio_sec, self.group)}


def pcm(t0, length, level=0.1):
    a = np.full(int(round(length * SR)), level, dtype="<f4")
    a[0] = t0 / 1000
    return a.tobytes()


@pytest.fixture
async def lh(make_harness):
    return await make_harness(worker=LiveFake())


async def new_session(h, **body):
    r = await h.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": "", **body})
    assert r.status_code == 201, r.text
    return r.json()["session_id"]


async def send(h, sid, t0, body, channel="L"):
    return await h.client.post(f"/api/live/sessions/{sid}/audio?channel={channel}&t0={t0}", content=body,
                               headers={"Content-Type": "application/octet-stream"})


async def test_api_dedup_across_overlapping_windows(lh):
    sid = await new_session(lh)
    view = ClientView()
    wins = windows(40)
    for t0, length in wins:
        r = await send(lh, sid, t0, pcm(t0, length))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["language"] == "en" and all(s["speaker"] is None for s in body["segments"])
        assert [s["final"] for s in body["segments"]].count(False) <= 1
        view.apply(body["segments"])
    last_end = wins[-1][0] + wins[-1][1]
    assert view.words() == [w[2] for w in lh.worker.words if w[1] <= last_end + 1e-6]
    assert len(lh.worker.calls) == len(wins)
    assert (await lh.client.delete(f"/api/live/sessions/{sid}")).status_code == 204
    assert (await lh.client.delete(f"/api/live/sessions/{sid}")).status_code == 404
    assert not [f for f in os.listdir(lh.svc.tmp) if f.startswith("live-")]


async def test_language_detected_once_then_fixed(lh):
    w = lh.worker
    w.reply = [{"start": 0.0, "end": 1.0, "text": "مرحبا"}]
    sid = await new_session(lh, language="auto", prompt="GoDaddy, Sami")
    # 1.5 s of speech: too little to detect -> no language, and the Latin-only prompt is held back (decision 2a)
    r = (await send(lh, sid, 0, pcm(0, 1.5))).json()
    assert w.detect_calls == [] and w.calls[-1]["language"] is None and w.calls[-1]["prompt"] == ""
    assert r["language"] is None
    # 6 s window (4.5 s new): provisional detection on the speech so far, used with the Arabic lead-in
    r = (await send(lh, sid, 0, pcm(0, 6))).json()
    assert len(w.detect_calls) == 1 and r["language"] == "ar"
    assert w.calls[-1]["language"] == "ar" and w.calls[-1]["prompt"] == ARABIC_LEAD_IN + "GoDaddy, Sami"
    # 10 s of speech reached -> detect once more and fix; later windows never detect again
    await send(lh, sid, 4, pcm(4, 6))
    assert len(w.detect_calls) == 2 and w.detect_calls[-1]["bytes"] == 10 * SR * 4
    w.detected = "en"                                           # would flip if it were asked again
    for t0 in (8, 12, 16):
        r = (await send(lh, sid, t0, pcm(t0, 6))).json()
    assert len(w.detect_calls) == 2 and r["language"] == "ar"
    assert {c["language"] for c in w.calls[-3:]} == {"ar"}
    assert all(c["prompt"].startswith(ARABIC_LEAD_IN) for c in w.calls[-3:])


async def test_language_unsure_still_fixes_the_better_of_ar_en(lh):
    w = lh.worker
    w.detect_prob = 0.3
    w.reply = []
    sid = await new_session(lh, language="auto", prompt="GoDaddy")
    for t0, length in windows(34):
        await send(lh, sid, t0, pcm(t0, length))
    n = len(w.detect_calls)
    await send(lh, sid, 34, pcm(34, 6))
    assert len(w.detect_calls) == n                              # stopped asking after 30 s of speech (QA round 6)
    assert w.calls[-1]["language"] == "ar" and w.calls[-1]["prompt"].endswith("GoDaddy")   # unsure: ar/en only


async def test_chosen_language_never_detects(lh):
    sid = await new_session(lh, language="ar", prompt="GoDaddy")
    await send(lh, sid, 0, pcm(0, 6))
    assert lh.worker.detect_calls == [] and lh.worker.calls[-1]["prompt"] == ARABIC_LEAD_IN + "GoDaddy"


async def test_busy_while_batch_chunk_runs_is_409_then_resumes(lh):
    sid = await new_session(lh)
    gate = lh.svc.pool.gate(lh.svc.workers.default()["id"])
    await gate.acquire_batch()                                 # a batch chunk is in flight
    try:
        r = await send(lh, sid, 0, pcm(0, 4))
        assert r.status_code == 409 and r.json()["reason"] == "busy"
        assert lh.worker.calls == []
    finally:
        gate.release()
    r = await send(lh, sid, 2, pcm(2, 6))
    assert r.status_code == 200 and r.json()["segments"]


async def test_live_slice_goes_before_the_next_batch_chunk(lh):
    """Live has priority over the *next* batch call: a batch call waiting for the gate yields to it."""
    sid = await new_session(lh)
    gate = lh.svc.pool.gate(lh.svc.workers.default()["id"])
    await gate.acquire_live()                                  # another live slice is on the worker
    order = []

    async def batch():
        await gate.acquire_batch()
        order.append(("batch", len(lh.worker.calls)))          # how many live calls ran before batch got the worker
        gate.release()

    tb = asyncio.create_task(batch())
    await asyncio.sleep(0.01)                                  # batch is waiting first
    tl = asyncio.create_task(send(lh, sid, 0, pcm(0, 4)))
    # Wait until the live slice is really queued on the gate, not a fixed 50 ms: under a full-suite load the
    # request had sometimes not reached the gate yet when it was released, so the batch ran first (a flake, not
    # a priority failure). `live_waiting` is exactly "a live slice is waiting for the worker".
    for _ in range(400):
        if gate.live_waiting:
            break
        await asyncio.sleep(0.005)
    assert gate.live_waiting == 1, "the live request never reached the gate"
    gate.release()
    _, r = await asyncio.gather(tb, tl)
    assert r.status_code == 200 and order == [("batch", 1)]


async def test_worker_busy_409_and_offline_503(lh):
    sid = await new_session(lh)
    lh.worker.busy_times = 1                                   # the worker itself says 409
    r = await send(lh, sid, 0, pcm(0, 4))
    assert r.status_code == 409 and r.json()["reason"] == "busy"
    lh.worker.online = False
    r = await send(lh, sid, 0, pcm(0, 4))
    assert r.status_code == 503 and r.json()["reason"] == "offline"
    await asyncio.sleep(0.06)                                  # probe cache (ttl 0.05 s in tests)
    r = await lh.client.post("/api/live/sessions", json={"channels": 1})
    assert r.status_code == 503 and r.json()["reason"] == "offline"


async def test_session_expiry_after_idle(lh):
    live = lh.svc.live
    now = [1000.0]
    live.clock = lambda: now[0]
    sid = await new_session(lh)
    assert (await send(lh, sid, 0, pcm(0, 4))).status_code == 200
    assert any(f.startswith(f"live-{sid}") for f in os.listdir(lh.svc.tmp))
    now[0] += IDLE_EXPIRE_SEC - 1
    assert live.sweep() == [] and (await send(lh, sid, 2, pcm(2, 6))).status_code == 200   # activity resets it
    now[0] += IDLE_EXPIRE_SEC + 1
    r = await send(lh, sid, 6, pcm(6, 6))
    assert r.status_code == 404 and r.json()["reason"] == "not_found"
    assert live.sweep() == [sid]
    await asyncio.sleep(0.01)
    assert not [f for f in os.listdir(lh.svc.tmp) if f.startswith("live-")]
    assert sid not in live.sessions


async def test_model_kept_warm_while_a_session_is_open(lh):
    w = lh.worker
    await lh.client.put("/api/settings", json={"model_idle_unload_min": 0})
    assert w.idle == 0
    a = await new_session(lh)
    assert w.idle == WARM_MIN
    await lh.svc.health.sync_idle_setting()                    # the health loop keeps the floor
    assert w.idle == WARM_MIN
    b = await new_session(lh)
    await lh.client.delete(f"/api/live/sessions/{a}")
    assert w.idle == WARM_MIN                                  # b still open
    await lh.client.delete(f"/api/live/sessions/{b}")
    assert w.idle == 0                                         # back to the setting
    await lh.client.put("/api/settings", json={"model_idle_unload_min": 10})
    await new_session(lh)
    assert w.idle == 10                                        # a longer setting is respected


async def test_call_session_mic_gate_on_L_and_silence_gate_on_R(lh):
    w = lh.worker
    w.reply = [{"start": 0.0, "end": 1.0, "text": "I agree"}]
    sid = await new_session(lh, channels=2)
    quiet = np.full(8 * SR, 0.0002, dtype="<f4")
    voiced = quiet.copy()
    voiced[3 * SR:4 * SR] = 0.05                               # 1 s of speech at 3-4 s
    r = (await send(lh, sid, 0, voiced.tobytes(), "L")).json()
    assert len(w.calls) == 1
    assert w.calls[0]["start_byte"] == int(2.5 * SR) * 4 and w.calls[0]["bytes"] == int(2.0 * SR) * 4   # island + pad
    assert r["segments"] == [{"start": 2.5, "end": 3.5, "text": "I agree", "speaker": "you", "final": False}]
    r = (await send(lh, sid, 0, quiet.tobytes(), "R")).json()
    assert len(w.calls) == 1 and r["segments"] == []           # silent R: Whisper is not called
    r = (await send(lh, sid, 0, pcm(0, 6, 0.05), "R")).json()
    assert r["segments"][0]["speaker"] == "others"
    assert (await send(lh, sid, 0, pcm(0, 2), "X")).status_code == 422


async def test_silent_mono_window_is_not_sent(lh):
    sid = await new_session(lh)
    r = await send(lh, sid, 0, np.zeros(4 * SR, dtype="<f4").tobytes())
    assert r.status_code == 200 and r.json()["segments"] == [] and lh.worker.calls == []


async def test_filler_filter_applies_to_live(lh):
    w = lh.worker
    w.reply = [{"start": 0.0, "end": 2.0, "text": "We ship on Friday"},
               {"start": 2.5, "end": 4.0, "text": "ترجمة نانسي قنقر"}]
    sid = await new_session(lh)
    body = pcm(0, 6, 0.008)                                    # quiet but above the silence gate
    texts = [s["text"] for s in (await send(lh, sid, 0, body)).json()["segments"]]
    assert texts == ["We ship on Friday"]
    await lh.client.put("/api/settings", json={"filler_filter": False})
    sid2 = await new_session(lh)
    texts = [s["text"] for s in (await send(lh, sid2, 0, body)).json()["segments"]]
    assert texts == ["We ship on Friday", "ترجمة نانسي قنقر"]


async def test_live_validation(lh):
    c = lh.client
    assert (await c.post("/api/live/sessions", json={"channels": 3})).status_code == 422
    assert (await c.post("/api/live/sessions", json={"language": "xx"})).status_code == 422
    assert (await c.post("/api/live/sessions", json={"worker_id": "nope"})).status_code == 422
    assert (await c.post("/api/live/sessions", json={"prompt": "x" * 2001})).status_code == 422
    sid = await new_session(lh)
    assert (await send(lh, sid, 0, pcm(0, 2), "R")).status_code == 422          # mono session
    assert (await send(lh, sid, 0, b"abc")).status_code == 422
    assert (await c.post(f"/api/live/sessions/{sid}/audio?channel=L", content=pcm(0, 2))).status_code == 422  # t0
    assert (await send(lh, sid, -1, pcm(0, 2))).status_code == 422
    assert (await send(lh, sid, 0, np.zeros(31 * SR, dtype="<f4").tobytes())).status_code == 413
    assert (await send(lh, "nope", 0, pcm(0, 2))).status_code == 404


async def test_settings_live_defaults(h):
    s = (await h.client.get("/api/settings")).json()
    assert s["live_default"] is False and s["live_latency"] == "balanced"
    r = await h.client.put("/api/settings", json={"live_default": True, "live_latency": "accurate"})
    assert r.status_code == 200 and r.json()["live_default"] is True and r.json()["live_latency"] == "accurate"
    assert (await h.client.get("/api/settings")).json()["live_latency"] == "accurate"
    assert (await h.client.put("/api/settings", json={"live_latency": "fastest"})).status_code == 422
    assert (await h.client.put("/api/settings", json={"live_default": None})).status_code == 422
    assert (await h.client.put("/api/settings", json={"live_latency": None})).status_code == 422


def test_merge_trims_repeat_when_next_line_starts_at_the_final_boundary():
    """QA round 6 (NR1 live, 27.4 s): the next window's line started exactly at the final boundary (within TOL),
    so de-dup returned it unchanged and the re-heard words 'مبارك ماشي' appeared twice."""
    st = ChannelState(None)
    st.merge(0, [{"start": 23.275, "end": 27.395, "text": "ولا أنا عاوز داتا والابروفر تاعي محمد مبارك ماشي"}])
    out = st.merge(26.0, [{"start": 27.395, "end": 30.3, "text": "مبارك ماشي لانه قد يكون غير غلط"},
                          {"start": 30.3, "end": 31.0, "text": "محمد"}])
    finals = [s for s in out if s["final"]]
    texts = " ".join(s["text"] for s in out)
    assert texts.count("مبارك ماشي") == 1                       # committed once, not repeated
    assert "لانه قد يكون غير غلط" in texts                     # nothing new lost
    assert finals and finals[0]["text"].endswith("مبارك ماشي")


def test_boundary_trim_keeps_a_single_repeated_word():
    """Only a run of >= 2 words is trimmed near the boundary, so a real one-word repeat ('yes yes') stays."""
    st = ChannelState(None)
    st.merge(0, [{"start": 0.0, "end": 2.0, "text": "did you send it yes"}])
    out = st.merge(1.0, [{"start": 2.0, "end": 3.0, "text": "yes I did"}, {"start": 3.0, "end": 3.5, "text": "ok"}])
    assert any(s["text"] == "yes I did" for s in out)



async def test_unsure_early_detection_is_not_fixed_or_forced(lh):
    """QA round 6: NR2 (Arabic with English terms) + an English names prompt was fixed to "en" at p=0.68 on 10 s
    of speech, so every later window was decoded as English (a translation). Now: below p=0.8 nothing is fixed or
    forced (Whisper auto per window, prompt held back) until more speech settles it."""
    w = lh.worker
    w.reply = [{"start": 0.0, "end": 1.0, "text": "مرحبا"}]
    w.detected, w.detect_prob = "en", 0.68
    sid = await new_session(lh, language="auto", prompt="Omar, Hassan, approver")
    for t0, length in windows(12):
        r = (await send(lh, sid, t0, pcm(t0, length))).json()
    assert r["language"] is None                                 # not fixed at 10 s
    assert w.calls[-1]["language"] is None and w.calls[-1]["prompt"] == ""   # not forced; prompt held back
    w.detected, w.detect_prob = "ar", 0.9                         # more speech: confident Arabic
    r = (await send(lh, sid, 12, pcm(12, 6))).json()
    assert r["language"] == "ar"
    assert w.calls[-1]["language"] == "ar" and w.calls[-1]["prompt"].startswith(ARABIC_LEAD_IN)


# ---------------------------------------------------------------- Cohere as the Live model (owner, 11 Dec)
from test_cohere_jobs import CO, CoSTT, co_calls, rig  # noqa: E402
from test_parakeet_routing import TURBO_ID  # noqa: E402
from test_workers import add_remote  # noqa: E402
import httpx  # noqa: E402


async def co_session(make_harness, **kw):
    h, stt, w = await rig(make_harness, **{k: kw.pop(k) for k in ("probs", "co_present") if k in kw})
    sid = await new_session(h, model="cohere", worker_id=w["id"], **kw)
    return h, stt, w, sid


def non_co(stt):
    return [(m, f) for m, f in stt.seq if m != CO]


async def test_live_model_setting_accepts_cohere(make_harness):
    h, _, _ = await rig(make_harness)
    assert (await h.client.put("/api/settings", json={"live_model": "cohere"})).status_code == 200
    assert (await h.client.get("/api/settings")).json()["live_model"] == "cohere"


async def test_cohere_live_long_window_uses_cohere_with_language_and_no_prompt(make_harness):
    h, stt, _, sid = await co_session(make_harness, prompt="GoDaddy")
    assert (await send(h, sid, 0, pcm(0, 6))).status_code == 200
    [(m, f)] = stt.seq
    assert m == CO and f["language"] == "en" and not f.get("prompt")


async def test_cohere_live_short_window_runs_on_turbo(make_harness):
    h, stt, _, sid = await co_session(make_harness)
    assert (await send(h, sid, 0, pcm(0, 3))).status_code == 200
    [(m, f)] = stt.seq
    assert m == TURBO_ID and f["language"] == "en"


async def test_cohere_live_auto_detects_on_turbo_then_cohere_once_sure(make_harness):
    h, stt, _, sid = await co_session(make_harness, language="auto", probs={"ar": 0.98, "en": 0.02})
    await send(h, sid, 0, pcm(0, 1.5))                          # too little speech: no language yet -> Turbo
    assert co_calls(stt) == []
    await send(h, sid, 0, pcm(0, 6))                            # provisional sure ar -> Cohere
    assert all(m == TURBO_ID for m, _ in non_co(stt)) and len(non_co(stt)) >= 2    # call + detection, both Turbo
    assert [f["language"] for f in co_calls(stt)] == ["ar"] and not co_calls(stt)[0].get("prompt")


async def test_cohere_live_auto_without_ar_en_evidence_stays_on_turbo(make_harness):
    h, stt, _, sid = await co_session(make_harness, language="auto", probs={"fr": 0.9, "de": 0.1})
    for t0, length in windows(12):
        assert (await send(h, sid, t0, pcm(t0, length))).status_code == 200
    assert co_calls(stt) == [] and stt.seq


async def test_cohere_live_call_short_left_islands_on_turbo_long_right_on_cohere(make_harness):
    h, stt, _, sid = await co_session(make_harness, channels=2)
    quiet = np.full(8 * SR, 0.0002, dtype="<f4")
    voiced = quiet.copy()
    voiced[3 * SR:4 * SR] = 0.05                                # a 2 s island on L
    await send(h, sid, 0, voiced.tobytes(), "L")
    assert co_calls(stt) == [] and [m for m, _ in stt.seq] == [TURBO_ID]
    await send(h, sid, 0, pcm(0, 6, 0.05), "R")
    assert [f["language"] for f in co_calls(stt)] == ["en"]


async def test_cohere_live_refusals_are_409(make_harness):
    body = {"channels": 1, "language": "en", "model": "cohere"}
    h = await make_harness()                                    # the built-in native worker has no Cohere
    assert (await h.client.post("/api/live/sessions", json=body)).status_code == 409
    h, stt, w = await rig(make_harness, co_present=False)       # listed but not downloaded
    r = await h.client.post("/api/live/sessions", json={**body, "worker_id": w["id"]})
    assert r.status_code == 409 and "Cohere" in r.text
    stt = CoSTT()
    next(m for m in stt.models if m["id"] == TURBO_ID)["present"] = False     # Turbo must be there too
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    r = await h.client.post("/api/live/sessions", json={**body, "worker_id": w["id"]})
    assert r.status_code == 409 and "download" in r.text


async def test_dictation_preview_never_runs_on_cohere(make_harness):
    h, stt, w = await rig(make_harness)
    await h.client.put("/api/settings", json={"live_model": "cohere", "final_model": "cohere"})
    # "cohere" is not a preview model: the name falls back to the Turbo default (job_default), so it opens on Turbo
    r = await h.client.post("/v1/dictations/take0001/preview", json={"model": "cohere", "language": "en"})
    assert r.status_code == 201 and r.json()["model"] != "cohere-transcribe-2", r.text
    r = await h.client.post("/v1/dictations/take0001/preview/audio?offset=0", content=b"\x10\x00" * 6400,
                            headers={"content-type": "audio/L16; rate=16000"})
    assert r.status_code == 200, r.text
    assert co_calls(stt) == []


async def test_cohere_live_long_left_island_in_a_call_goes_to_cohere(make_harness):
    h, stt, _, sid = await co_session(make_harness, channels=2)
    voiced = np.full(8 * SR, 0.0002, dtype="<f4")
    voiced[1 * SR:6 * SR] = 0.05                                # a 5 s island on L
    assert (await send(h, sid, 0, voiced.tobytes(), "L")).status_code == 200
    assert [f["language"] for f in co_calls(stt)] == ["en"]
