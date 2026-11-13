"""P4 S4b (A87): names from self-introductions. A FAKE text model answers; nothing leaves the machine."""
import asyncio
import json

from test_speakers import run, seed, sp, speakers  # noqa: F401  (`sp` is a fixture)

EN = [{"start": 0.0, "end": 4.0, "text": "Welcome everyone, I'm Sam. Joining us today is Jon."},
      {"start": 5.0, "end": 9.0, "text": "Thanks Sam, I'm Jon, glad to be here."},
      {"start": 10.0, "end": 14.0, "text": "Let's get started"},
      {"start": 15.0, "end": 19.0, "text": "then we are done"}]
AR = [{"start": 0.0, "end": 4.0, "text": "أهلا بكم في الحلقة"},
      {"start": 5.0, "end": 9.0, "text": "معكم أحمد من القاهرة"},
      {"start": 10.0, "end": 14.0, "text": "نبدأ"},
      {"start": 15.0, "end": 19.0, "text": "شكرا"}]


def model(h, answer, calls=None, source="lmstudio"):
    """Install a fake text model: `answer` = a dict (sent as JSON), a str, or an Exception to raise."""
    tm, sn = h.svc.text_models, h.svc.speaker_names
    if not hasattr(sn, "started"):                      # count the runs the speakers step queues
        sn.started, orig = [], sn.start
        sn.start = lambda j: (orig(j), sn.started.append(j))
        h.svc.speakers.on_done = sn.start

    async def generate(system, user, **kw):
        if calls is not None:
            calls.append((system, user, kw))
        a = answer.pop(0) if isinstance(answer, list) else answer      # a list = one answer per call
        if isinstance(a, Exception):
            raise a
        return a if isinstance(a, str) else json.dumps(a)

    async def begin_run(cfg, **kw):
        return {"key": None}

    async def end_run(token):
        return None

    tm.generate, tm.begin_run, tm.end_run = generate, begin_run, end_run
    tm.ready = lambda s=None: (True, None)
    tm.config = lambda s=None: {"source": source}


async def settle(h, jid):
    """Wait for the post-step the speakers step queued (it starts a moment after the step reports done)."""
    sn = h.svc.speaker_names
    for _ in range(100):
        if sn.started:
            break
        await asyncio.sleep(0.02)
    await asyncio.gather(*list(sn._tasks))
    sn.started.clear()
    return {x["key"]: x for x in await speakers(h, jid)}


def reply(*items):
    return {"speakers": [{"key": k, "name": n, "quote": q} for k, n, q in items]}


async def test_english_self_intro_is_suggested_not_applied(sp, wav):
    calls = []
    model(sp, reply(("s1", "Sam", "I'm Sam. Joining us"), ("s2", "Jon", "I'm Jon, glad to be here")), calls)
    jid = seed(sp, wav, EN)
    await run(sp, jid)
    lst = await settle(sp, jid)
    assert lst["s1"]["suggestion"] == {"name": "Sam", "quote": "Welcome everyone, I'm Sam. Joining us today is Jon."}
    assert lst["s2"]["suggestion"]["name"] == "Jon" and lst["s2"]["label"] is None and lst["s2"]["name"] == "Speaker 2"
    system, user, kw = calls[0]
    assert "[s1] Welcome everyone" in user and "[s2] Thanks Sam" in user and "NOT a self-introduction" in system
    assert kw["response_format"]["type"] == "json_schema"


async def test_arabic_self_intro(sp, wav):
    model(sp, reply(("s1", None, None), ("s2", "أحمد", "معكم أحمد")))
    jid = seed(sp, wav, AR)
    await run(sp, jid)
    lst = await settle(sp, jid)
    assert lst["s2"]["suggestion"]["name"] == "أحمد" and lst["s1"]["suggestion"] is None


async def test_a_name_said_about_someone_else_is_not_attributed(sp, wav):
    # the model credits the host (s1) with a name its own line never says (a neighbouring line's name is now
    # allowed by the +-2 rule, so the old "I'm Jon" claim for s1 moved to the lag test)
    model(sp, reply(("s1", "Alex", "Joining us today is Jon")))
    jid = seed(sp, wav, EN)
    await run(sp, jid)
    assert all(x["suggestion"] is None for x in (await settle(sp, jid)).values())


async def test_owner_named_dismissed_and_pending_are_skipped(sp, wav):
    calls = []
    model(sp, reply(("s1", "Sam", "I'm Sam. Joining us"), ("s2", "Jon", "I'm Jon, glad")), calls)
    jid = seed(sp, wav, EN)
    sp.svc.speakers.on_done = None                      # set the state by hand first
    await run(sp, jid)
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "Boss"})
    sp.svc.speakers.set_suggestion(jid, "s2", "Jonny", "x")
    await sp.client.post(f"/api/jobs/{jid}/speakers/s2/suggestion/dismiss")
    sp.svc.speaker_names.start(jid)
    lst = await settle(sp, jid)
    assert calls == []                                  # nobody left to ask about
    assert lst["s1"]["name"] == "Boss" and lst["s1"]["suggestion"] is None and lst["s2"]["suggestion"] is None
    await run(sp, jid)                                  # a re-run does not bring the dismissed one back
    assert (await settle(sp, jid))["s2"]["suggestion"] is None


async def test_failure_or_garbage_stores_nothing(sp, wav):
    jid = seed(sp, wav, EN)
    for bad in (RuntimeError("boom"), "not json", {"speakers": "x"}, reply(("s9", "Jon", "I'm Jon, glad"))):
        model(sp, bad)
        await run(sp, jid)
        assert all(x["suggestion"] is None for x in (await settle(sp, jid)).values())
        assert (await speakers(sp, jid))                # the speakers step itself is unaffected


async def test_cloud_is_used_only_when_ready_and_unready_is_never_called(sp, wav):
    calls = []
    model(sp, reply(("s2", "Jon", "I'm Jon, glad")), calls)
    sp.svc.text_models.ready = lambda s=None: (False, "cloud not allowed")
    jid = seed(sp, wav, EN)
    await run(sp, jid)
    await settle(sp, jid)
    assert calls == []
    model(sp, reply(("s2", "Jon", "I'm Jon, glad")), calls, source="cloud")   # cloud allowed -> ready -> used
    await run(sp, jid)
    await settle(sp, jid)
    assert len(calls) == 1


async def test_guards_gpu_hand_over_and_rename_race(sp, wav):
    from whisper_app.speaker_names import parse_reply
    own = {"s1": ["Welcome, I'm Sam, and this is Jonathan's show", "I'm Al here"]}

    def ok(k, n, q):
        return parse_reply(json.dumps(reply((k, n, q))), own)
    assert ok("s1", "Sam", "I'm Sam, and this is") == {"s1": ("Sam", own["s1"][0])}
    assert ok("s1", "Jon", "this is Jonathan's show") == {}        # whole word only
    assert ok("s1", "Al", "I'm Al") == {}                         # quote under 8 characters
    assert ok("s1", "A", "Welcome, I'm Sam, and this") == {}      # name under 2 characters
    assert parse_reply(json.dumps({"speakers": [{"key": 1, "name": "Sam", "quote": "I'm Sam, and this"}]}), own) == {}
    held = []
    model(sp, reply(("s2", "Jon", "I'm Jon, glad to be here")))

    async def begin_run(cfg, **kw):
        held.append(kw["task"])
        return {"key": None}
    sp.svc.text_models.begin_run = begin_run
    jid = seed(sp, wav, EN)
    await run(sp, jid)
    assert (await settle(sp, jid))["s2"]["suggestion"]["name"] == "Jon" and held == ["speaker-names"]
    await sp.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"label": "Boss"})   # renamed while the model ran
    sp.svc.speakers.set_suggestion(jid, "s1", "Sam", "I'm Sam, and this")
    assert (await speakers(sp, jid))[0]["suggestion"] is None


def test_credit_lag_near_lines_and_duplicates():
    from whisper_app.speaker_names import build_prompt, parse_reply, split_windows
    seg = [("s1", "Hi all, I'm Chris and welcome."), ("s1", "Today we talk shop."), ("s1", "And my name is Brent."),
           ("s2", "Great to be here."), ("s2", "Let us start."), ("s2", "First topic today."), ("s1", "Okay.")]
    lines = [{"speaker_key": k, "start": float(i), "text": t} for i, (k, t) in enumerate(seg)]
    (order,) = split_windows(lines)
    _, own = build_prompt(order)

    def ask(*items):
        return parse_reply(json.dumps(reply(*items)), own, order)
    got = ask(("s1", "Chris", "I'm Chris and welcome"), ("s2", "Brent", "And my name is Brent."))
    assert got == {"s1": ("Chris", seg[0][1]), "s2": ("Brent", "And my name is Brent.")}   # s2's line is 1 away
    assert ask(("s2", "Chris", "I'm Chris and welcome")) == {}      # 3 lines from s2's nearest line: refused
    assert ask(("s1", "Brent", "And my name is Brent."), ("s2", "Brent", "And my name is Brent.")) == {}  # duplicate
    assert ask(("s2", "Brent", "And my name is Brent."), ("s2", "Chris", "I'm Chris and welcome")) == \
        {"s2": ("Brent", "And my name is Brent.")}                  # one name per speaker, first wins


def test_near_path_needs_a_first_person_intro_and_an_unnamed_owner():
    from whisper_app.speaker_names import parse_reply

    def ask(rows, own, *item):
        return parse_reply(json.dumps(reply(item)), own, rows)
    rows = [("s1", "Joining us today is Jon."), ("s2", "Thanks for having me."), ("s2", "Glad to be here.")]
    assert ask(rows, {"s1": [rows[0][1]], "s2": [rows[1][1], rows[2][1]]}, "s2", "Jon", "Joining us today is Jon.") == {}
    rows = [("s1", "I'm Sam and I host."), ("s2", "Thanks Sam for that."), ("s2", "Glad to be here.")]
    both = {"s1": [rows[0][1]], "s2": [rows[1][1], rows[2][1]]}
    assert ask(rows, both, "s1", "Sam", "Thanks Sam for that.") == {}      # said by s2 about Sam: no intro phrase
    assert ask(rows, {"s2": both["s2"]}, "s2", "Sam", "I'm Sam and I host.") == {}   # s1 is named: not moved to s2
    assert ask(rows, both, "s2", "Sam", "I'm Sam and I host.") == {"s2": ("Sam", "I'm Sam and I host.")}  # unnamed owner
    for host in ("I'm here with Jon today.", "I'm glad, thanks Jon.", "This is Jon, our guest."):   # about someone else
        rows = [("s1", host), ("s2", "Thanks for having me."), ("s2", "Glad to be here.")]
        assert ask(rows, {"s1": [host], "s2": [rows[1][1], rows[2][1]]}, "s2", "Jon", host) == {}


async def windowed(monkeypatch, sp, wav, texts):
    """A job whose 12 lines (s1: 0-5, s2: 6-11) are read in 6-line windows (rows 0-5, 4-9, 8-11)."""
    from whisper_app import speaker_names
    monkeypatch.setattr(speaker_names, "MAX_CHARS", 130)
    jid = seed(sp, wav, EN)
    sp.svc.speakers.on_done = None
    await run(sp, jid)                                  # the real speakers step first, then the lines are swapped
    lines = [{"speaker_key": "s1" if i < 6 else "s2", "start": float(i), "text": texts.get(i, f"Line {i:02d} filler words")}
             for i in range(12)]
    sp.svc.store.segments = lambda j: lines
    return jid


async def test_windows_find_a_late_intro_and_stop_early(sp, wav, monkeypatch):
    calls = []
    jid = await windowed(monkeypatch, sp, wav, {0: "I'm Sam and I host.", 9: "My name is Jon here."})
    model(sp, [reply(("s1", "Sam", "I'm Sam and I host."), ("s2", None, None)),
               reply(("s2", "Jon", "My name is Jon here.")), reply()], calls)
    sp.svc.speaker_names.start(jid)
    lst = await settle(sp, jid)
    assert lst["s1"]["suggestion"]["name"] == "Sam" and lst["s2"]["suggestion"]["name"] == "Jon"
    assert len(calls) == 2                              # the third window is never read
    assert "[s1] Line 05" in calls[1][1] and "[s1] Line 03" not in calls[1][1]   # 2-row overlap: rows 4-9


async def test_windows_conflicting_names_are_dropped_and_one_hand_over(sp, wav, monkeypatch):
    calls, held = [], []
    jid = await windowed(monkeypatch, sp, wav, {0: "I'm Sam and I host.", 5: "My name is Pat here."})
    model(sp, [reply(("s1", "Sam", "I'm Sam and I host.")), reply(("s1", "Pat", "My name is Pat here.")),
               reply()], calls)

    async def begin_run(cfg, **kw):
        held.append(kw["task"])
        return {"key": None}
    sp.svc.text_models.begin_run = begin_run
    sp.svc.speaker_names.start(jid)
    lst = await settle(sp, jid)
    assert lst["s1"]["suggestion"] is None and lst["s2"]["suggestion"] is None
    # s2 stays unnamed so windows keep coming, but window 3 has no intro-looking line: no call. One hand-over.
    assert len(calls) == 2 and held == ["speaker-names"]


async def test_a_failing_later_window_keeps_earlier_findings(sp, wav, monkeypatch):
    jid = await windowed(monkeypatch, sp, wav, {0: "I'm Sam and I host.", 5: "My name is Pat here."})
    model(sp, [reply(("s1", "Sam", "I'm Sam and I host.")), RuntimeError("timeout")])
    sp.svc.speaker_names.start(jid)
    assert (await settle(sp, jid))["s1"]["suggestion"]["name"] == "Sam"
