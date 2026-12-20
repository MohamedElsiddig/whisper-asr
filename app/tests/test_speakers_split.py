"""P4 overlap split (docs/plans/P4-OVERLAP-SPLIT-PLAN.md, S1): a line is cut where the speaker changes. Fake engine, no model."""
import copy

from speaker_fakes import FakeEngine
from test_speakers import run, seed, segs, sp, stereo  # noqa: F401 - fixtures
from whisper_app.speakers import split_line

LINE = "yes we should start with the budget, and then Sam explains the plan for next quarter today"
HEAD = "yes we should start with the budget,"


def seg(text=LINE, a=0.0, b=8.0):
    return {"start": a, "end": b, "text": text}


# ---------------------------------------------------------------- pure
def test_cut_at_the_comma_when_b_cuts_in():
    out = split_line(seg(), [(0.0, 4.0, "A"), (4.0, 8.0, "B")])
    assert [(p[0], p[1], p[3]) for p in out] == [(0.0, 4.0, "A"), (4.0, 8.0, "B")]
    assert out[0][2] == HEAD and " ".join(p[2] for p in out) == LINE


def test_arabic_cuts_at_arabic_punctuation():
    text = "هل راجعت الميزانية يا أحمد؟ نعم راجعتها البارحة وكانت الأرقام جيدة جدا"
    out = split_line(seg(text), [(0.0, 3.5, "A"), (3.5, 8.0, "B")])
    assert [p[3] for p in out] == ["A", "B"] and out[0][2].endswith("؟")


def test_backchannel_under_a_second_stays_in_the_line():
    assert split_line(seg(), [(0.0, 4.0, "A"), (4.0, 4.5, "B"), (4.5, 8.0, "A")]) == []
    assert split_line(seg(), [(0.0, 8.0, "A")]) == []                      # one speaker: whole


def test_overlapping_turns_the_latest_starter_wins():
    out = split_line(seg(), [(0.0, 8.0, "A"), (4.0, 8.0, "B")])             # B starts later, so B owns 4-8
    assert [(p[0], p[1], p[3]) for p in out] == [(0.0, 4.0, "A"), (4.0, 8.0, "B")]


def test_a_piece_needs_two_words_and_never_cuts_inside_a_word():
    assert split_line(seg("yes ok", 0, 8), [(0.0, 4.0, "A"), (4.0, 8.0, "B")]) == []
    out = split_line(seg("alpha bravo charlie delta echo foxtrot", 0, 6), [(0.0, 3.0, "A"), (3.0, 6.0, "B")])
    assert [p[2] for p in out] == ["alpha bravo charlie", "delta echo foxtrot"]


# ---------------------------------------------------------------- stored lines
INTERRUPT = [{"start": 0.0, "end": 8.0, "text": LINE}, {"start": 10.0, "end": 14.0, "text": "I agree with the numbers"}]
CUT = {"mono": [(0.0, 4.0, "A"), (4.0, 8.0, "B"), (9.8, 14.2, "B")]}


async def cut(sp, wav, segs_in=INTERRUPT, turns=CUT, **kw):
    sp.svc.speakers.engine = FakeEngine(turns)
    jid = seed(sp, wav, copy.deepcopy(segs_in), **kw)
    await run(sp, jid)
    return jid


async def test_a_line_where_the_speaker_changes_becomes_two_real_rows(sp, wav):
    jid = await cut(sp, wav)
    lines = await segs(sp, jid)
    assert [(s["idx"], s["speaker_key"], s["text"]) for s in lines] == [
        (0, "s1", HEAD), (1, "s2", LINE[len(HEAD) + 1:]), (2, "s2", "I agree with the numbers")]
    parts = sp.svc.db.all("SELECT split_part FROM segments WHERE job_id=? ORDER BY idx", (jid,))
    assert [r["split_part"] for r in parts] == [1, 2, None]
    assert sp.svc.store.row(jid)["segment_count"] == 3
    hits = (await sp.client.post("/api/search", json={"q": "quarter", "speaker": "unnamed"})).json()["hits"]
    assert [h["idx"] for h in hits] == [1]                                 # the index was rebuilt on the new rows


async def test_edits_and_candidates_follow_the_renumbering_and_edited_lines_stay_whole(sp, wav):
    sp.svc.speakers.engine = FakeEngine(CUT)
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    r = await sp.client.patch(f"/api/jobs/{jid}/segments/1", json={"text": "I agree with the numbers here"})
    assert r.status_code == 200, r.text
    sp.svc.db.execute("INSERT INTO vocab_candidates(id, term, term_key, from_term, from_key, job_id, idx, created_at,"
                      " updated_at) VALUES('c1','Sam','sam','Som','som',?,1,'x','x')", (jid,))
    sp.svc.db.execute("UPDATE segments SET text=? WHERE job_id=? AND idx=0", (LINE, jid))
    await run(sp, jid)
    assert [s["text"] for s in await segs(sp, jid)][2] == "I agree with the numbers here"
    assert sp.svc.db.one("SELECT idx FROM segment_edits WHERE job_id=?", (jid,))["idx"] == 2
    assert sp.svc.db.one("SELECT idx FROM vocab_candidates WHERE id='c1'")["idx"] == 2
    jid2 = seed(sp, wav, copy.deepcopy(INTERRUPT))                          # an edited line is never split
    await sp.client.patch(f"/api/jobs/{jid2}/segments/0", json={"text": LINE + " ok"})
    await run(sp, jid2)
    assert len(await segs(sp, jid2)) == 2


async def test_manual_filtered_and_call_you_lines_are_left_alone(sp, wav, stereo):
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 14.2, "A")]})
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    await run(sp, jid)
    sp.svc.db.execute("UPDATE segments SET speaker_manual=1 WHERE job_id=? AND idx=0", (jid,))      # a hand-set line
    sp.svc.speakers.engine = FakeEngine(CUT)
    await run(sp, jid)                                                      # the re-run keeps it whole
    assert len(await segs(sp, jid)) == 2
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    sp.svc.db.execute("UPDATE segments SET filtered=1, filter_reason='echo' WHERE job_id=? AND idx=0", (jid,))
    await run(sp, jid)
    assert len(sp.svc.db.all("SELECT 1 FROM segments WHERE job_id=?", (jid,))) == 2
    sp.svc.speakers.engine = FakeEngine({"others": [(0.0, 4.0, "A"), (4.0, 8.0, "B")]})     # you is not diarized
    mine = [dict(s, speaker="you") for s in INTERRUPT]
    jid = seed(sp, stereo, mine, channels=2)
    await run(sp, jid)
    assert len(await segs(sp, jid)) == 2


async def test_rerun_joins_back_then_splits_again_and_one_speaker_is_one_line(sp, wav):
    jid = await cut(sp, wav)
    await run(sp, jid)                                                      # same turns: the same two pieces, not four
    lines = await segs(sp, jid)
    assert len(lines) == 3 and lines[0]["text"] == HEAD
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 14.2, "A")]})
    await run(sp, jid, {"num": 1})
    lines = await segs(sp, jid)
    assert [s["text"] for s in lines] == [LINE, "I agree with the numbers"]
    assert lines[0]["speaker_key"] == lines[1]["speaker_key"]               # one speaker, one line
    assert all(r["split_part"] is None for r in sp.svc.db.all("SELECT split_part FROM segments WHERE job_id=?", (jid,)))


async def test_a_clean_up_copy_goes_stale_when_lines_are_cut(sp, wav):
    sp.svc.speakers.engine = FakeEngine(CUT)
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    sp.svc.db.execute("INSERT INTO cleanups(job_id, status, segments, created_at, updated_at) VALUES(?,?,?,?,?)",
                      (jid, "done", '[{"idx":0,"start":0,"end":8,"text":"x"}]', "x", "x"))
    await run(sp, jid)
    row = sp.svc.db.one("SELECT status, stale_reason FROM cleanups WHERE job_id=?", (jid,))
    assert (row["status"], row["stale_reason"]) == ("stale", "transcript")


async def test_realign_after_a_swap_splits(sp, wav):
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    sp.svc.speakers.engine = FakeEngine(CUT)
    await run(sp, jid)                                                      # stores the turns and speakers
    sp.svc.db.execute("DELETE FROM segments WHERE job_id=?", (jid,))        # what a swap leaves: new, unlabelled rows
    sp.svc.db.execute("INSERT INTO segments(job_id, idx, start, \"end\", text) VALUES(?,0,0,8,?)", (jid, LINE))
    sp.svc.speakers.realign(jid)
    assert [s["speaker_key"] for s in await segs(sp, jid)] == ["s1", "s2"]


async def test_the_notes_draft_owner_filter_drops_the_interrupters_piece(sp, wav):
    from whisper_app.notes_ai import _OWN, _OWN_FROM
    jid = await cut(sp, wav)
    me = sp.svc.people.create("Mo", is_me=True)["id"]
    sp.svc.db.execute("UPDATE job_speakers SET person_id=?, match='auto' WHERE job_id=? AND key='s1'", (me, jid))
    nid = (await sp.client.post("/api/notes", json={"job_id": jid})).json()["id"]
    mine = [r["idx"] for r in sp.svc.db.all("SELECT s.idx" + _OWN_FROM + _OWN, (nid,))]
    assert mine == [0]


# ---------------------------------------------------------------- review fixes
def test_a_one_second_piece_counts_despite_float_noise_and_closing_quotes_ride_the_mark():
    out = split_line(seg("one two three four five six seven eight", 0.1, 2.1), [(0.1, 1.1, "A"), (1.1, 2.1, "B")])
    assert [p[3] for p in out] == ["A", "B"]                              # 2.1 - 0.1 is 1.9999999999999998
    text = 'she said "we should go." then Sam answered the question about the plan'
    out = split_line(seg(text, 0, 8), [(0.0, 4.0, "A"), (4.0, 8.0, "B")])
    assert out[0][2].endswith('go."')
    arabic = "قال أحمد (نعم نحن جاهزون،) ثم أجاب سامي عن السؤال حول الخطة كلها"
    out = split_line(seg(arabic, 0, 8), [(0.0, 4.0, "A"), (4.0, 8.0, "B")])
    assert out[0][2].endswith("،)")


def test_a_short_interjection_of_another_speaker_in_a_long_line_is_not_cut_out():
    # 1.9 s of B inside 12 s of A: it is a piece only from 1.0 s, but then it needs >= 2 words of its own
    words = " ".join(f"w{i}" for i in range(36))
    out = split_line(seg(words, 0, 12), [(0.0, 12.0, "A"), (5.0, 6.9, "B")])
    assert [p[3] for p in out] == ["A", "B", "A"] and len(out[1][2].split()) >= 2


async def test_a_busy_job_keeps_its_idx_still(sp, wav):
    sp.svc.speakers.engine = FakeEngine(CUT)
    sp.svc.speakers.busy = lambda job_id: True                              # a refilter / clean-up is running
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    await run(sp, jid)
    assert [s["idx"] for s in await segs(sp, jid)] == [0, 1]                # keys set, no cut, no renumbering
    sp.svc.speakers.busy = lambda job_id: False
    await run(sp, jid)
    assert len(await segs(sp, jid)) == 3


async def test_the_service_says_busy_while_a_refilter_or_clean_up_runs(sp, wav):
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    assert sp.svc._lines_busy(jid) is False
    sp.svc._refiltering.add(jid)
    assert sp.svc._lines_busy(jid) is True
    sp.svc._refiltering.discard(jid)
    sp.svc.store.update(jid, cleanup_status="running")
    assert sp.svc._lines_busy(jid) is True


async def test_realign_reads_and_rewrites_under_the_db_lock(sp, wav):
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    sp.svc.speakers.engine = FakeEngine(CUT)
    await run(sp, jid)
    held = []
    real = sp.svc.store.segments
    sp.svc.store.segments = lambda *a, **k: (held.append(sp.svc.db._lock._is_owned()), real(*a, **k))[1]
    sp.svc.speakers.realign(jid)
    assert held == [True]


async def test_rerun_keeps_the_speaker_of_a_piece_whose_sibling_is_manual(sp, wav):
    jid = await cut(sp, wav)
    sp.svc.db.execute("UPDATE segments SET speaker_manual=1 WHERE job_id=? AND idx=0", (jid,))
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 4.0, "A"), (4.0, 5.0, "B"), (5.0, 8.0, "A"), (9.8, 14.2, "B")]})
    await run(sp, jid)                                  # piece 1 is not joined (its sibling is manual): it keeps s2
    lines = await segs(sp, jid)
    assert [(s["speaker_key"], s["speaker_manual"]) for s in lines[:2]] == [("s1", True), ("s2", False)]
