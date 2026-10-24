"""P3.8 S7: meaning search (#41) — paragraph windows, the local index, the hybrid query and its routes.

The embedding model itself is **never loaded here**: `embedder_factory` takes a deterministic fake (a
bag-of-words over a handful of synonyms, so "hiring" is close to "roles" while sharing no word), and no test
touches the network or the ~240 MB ONNX files. What is covered is what makes the feature trustworthy: the
window rules, the index lifecycle (build / progress / stop / delete / rebuild), the merge and its counts, the
`via`/`score` contract, filters, and that `mode="words"` is untouched when the mode is on.
"""
import asyncio
import hashlib
import re
import threading

import numpy as np

from whisper_app.embeddings import ALLOWED_MODELS, DEFAULT_MODEL, EmbedError, ModelUnavailable, paragraphs

DIM = ALLOWED_MODELS[DEFAULT_MODEL]
# The fake's "semantic" knowledge: these words land in the same vector bucket. nothing here is a real model.
SYNONYMS = {"hiring": "recruit", "roles": "recruit", "role": "recruit", "توظيف": "recruit", "نوظف": "recruit",
            "budget": "money", "finance": "money", "المالية": "money", "الموازنة": "money"}

SEGS = [{"start": 1.0, "end": 3.0, "text": "The budget for Q4 is approved."},
        {"start": 3.0, "end": 5.0, "text": "Sami will send the numbers by Friday."}]


class FakeEmbedder:
    """Deterministic stand-in for fastembed: one hashed bag-of-words vector, L2-normalised."""

    def __init__(self, model=DEFAULT_MODEL):
        self.model = model
        self.dim = DIM
        self.calls: list[list[str]] = []

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(DIM, np.float32)
        for word in re.split(r"[^\w]+", (text or "").lower()):
            if not word:
                continue
            # a synonym bucket dominates the ordinary words, so one shared synonym is a strong "meaning" hit
            v[int(hashlib.md5(SYNONYMS.get(word, word).encode()).hexdigest(), 16) % DIM] += \
                1.0 if word in SYNONYMS else 0.15
        n = float(np.linalg.norm(v))
        return v / n if n else v

    def passages(self, texts: list[str]) -> np.ndarray:
        self.calls.append(list(texts))
        if not texts:
            return np.zeros((0, DIM), np.float32)
        return np.vstack([self._vec(t) for t in texts])

    def query(self, text: str) -> np.ndarray:
        return self._vec(text)


class GatedEmbedder(FakeEmbedder):
    """Blocks inside `passages` until `release`, so a test can see the build in progress and stop it."""

    def __init__(self, model=DEFAULT_MODEL):
        super().__init__(model)
        self.enter = threading.Event()
        self.release = threading.Event()

    def passages(self, texts):
        self.enter.set()
        self.release.wait(5)
        return super().passages(texts)


class FlakyEmbedder(FakeEmbedder):
    """Fails for one recording's text (a per-job error) and works for the rest."""

    def __init__(self, model=DEFAULT_MODEL, bad="boom"):
        super().__init__(model)
        self.bad = bad

    def passages(self, texts):
        if any(self.bad in t for t in texts):
            raise EmbedError("the local embedding model failed: fake")
        return super().passages(texts)


class BrokenEmbedder:
    """The model cannot be loaded at all (a build must stop, not skip job after job)."""

    def __init__(self, model=DEFAULT_MODEL):
        raise ModelUnavailable("the local embedding model could not be loaded: fake")


def seg(start, text, speaker=None, filtered=False, end=None, reason=None):
    return {"start": start, "end": end if end is not None else start + 1.0, "text": text, "speaker": speaker,
            "filtered": filtered, "filter_reason": reason}


def use_factory(h, factory):
    """Turn the mode on and decide how the embedder is built (`embedder_factory(model)`)."""
    h.svc.db.set_setting("search_semantic", True)
    h.svc.embeddings.embedder_factory = factory


def use(h, embedder_cls=FakeEmbedder):
    """Turn the mode on with one fake embedder instance (the model is never loaded)."""
    fake = embedder_cls()
    use_factory(h, lambda model: fake)
    return fake


def seed(h, filename="Call 1.webm", segs=SEGS, language="en", index=False, created_at=None):
    """A finished job with stored segments (the runner is not involved, so the test picks the segments)."""
    jid = h.svc.store.create(filename=filename, source="record", size_bytes=1, audio_sec=100,
                             language_req=language, prompt="", audio_path="/nonexistent",
                             audio_mime="audio/webm")
    h.svc.store.reset_chunks(jid, [0, 16000 * 100], chunks_total=1)
    h.svc.store.append_chunk(jid, [dict(s, idx=i) for i, s in enumerate(segs)], 1, 1.0, language, 0.99)
    h.svc.store.finish(jid)
    if created_at:
        h.svc.store.update(jid, created_at=created_at)
    if index:
        h.svc.search.index_job(jid)              # word hits
        h.svc.embeddings.index_job(jid)          # meaning windows (a no-op while the mode is off)
    return jid


def chunks(h, job_id=None) -> int:
    if job_id:
        return h.svc.db.one("SELECT COUNT(*) AS n FROM embeddings WHERE job_id=?", (job_id,))["n"]
    return h.svc.db.one("SELECT COUNT(*) AS n FROM embeddings")["n"]


async def search(h, **body):
    return await h.client.post("/api/search", json=body)


async def build(h):
    """Run the background build to completion."""
    assert h.svc.embeddings.start() is True
    await asyncio.wait_for(h.svc.embeddings._task, 10)


# ---------------------------------------------------------------- windows
def test_paragraphs_are_windows_not_lines():
    windows = paragraphs([dict(s, idx=i) for i, s in enumerate(
        [seg(0.0, "hello", end=1.0), seg(1.0, "there", end=2.0), seg(4.5, "new paragraph", end=5.5)])])
    assert [w["text"] for w in windows] == ["hello there", "new paragraph"]     # 2.5 s pause closes the first
    assert [(w["start"], w["end"]) for w in windows] == [(0.0, 2.0), (4.5, 5.5)]
    assert [w["idx"] for w in windows] == [0, 2]          # the first segment's stored index


def test_paragraphs_close_on_speaker_change_and_the_90s_cap():
    segs = [dict(seg(0.0, "you speak", speaker="you", end=1.0), idx=0),
            dict(seg(1.0, "others answer", speaker="others", end=2.0), idx=1)]
    assert len(paragraphs(segs)) == 2                      # speaker change, no pause needed
    long = [dict(seg(float(i * 10), f"line {i}", end=float(i * 10 + 10)), idx=i) for i in range(20)]
    windows = paragraphs(long, max_sec=90.0)
    assert all(w["end"] - w["start"] <= 90.0 for w in windows)
    assert len(windows) > 1


def test_paragraphs_skip_empty_text():
    assert paragraphs([dict(seg(0.0, "   "), idx=0), dict(seg(1.0, "kept"), idx=1)]) == [
        {"idx": 1, "start": 1.0, "end": 2.0, "text": "kept"}]


# ---------------------------------------------------------------- the index
async def test_index_job_writes_windows_and_is_idempotent(h):
    use(h)
    jid = seed(h, segs=[seg(1.0, "We agreed to open two backend roles.", end=3.0),
                        seg(5.0, "Finance signs off first.", end=7.0)])
    assert h.svc.embeddings.index_job(jid) == 2
    assert chunks(h, jid) == 2
    row = h.svc.db.one("SELECT model, dim, length(vec) AS n, idx, start FROM embeddings WHERE job_id=?"
                       " ORDER BY chunk", (jid,))
    assert row["model"] == DEFAULT_MODEL and row["dim"] == DIM and row["n"] == DIM * 4   # float32
    assert row["idx"] == 0 and row["start"] == 1.0
    assert h.svc.store.row(jid)["embed_indexed_at"] is not None
    h.svc.embeddings.index_job(jid)                       # replaces, never duplicates
    assert chunks(h, jid) == 2
    h.svc.db.execute("UPDATE segments SET text='Pricing is settled.' WHERE job_id=? AND idx=0", (jid,))
    h.svc.embeddings.index_job(jid)
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM embeddings WHERE text LIKE 'We agreed%'")["n"] == 0


async def test_disabled_mode_writes_nothing(h):
    jid = seed(h)
    assert h.svc.embeddings.enabled is False
    assert h.svc.embeddings.index_job(jid) == 0
    assert chunks(h) == 0
    assert h.svc.search.status()["meaning"]["enabled"] is False
    assert h.svc.embeddings.start() is False


async def test_only_kept_lines_are_embedded(h):
    use(h)
    jid = seed(h, segs=[seg(1.0, "The real content.", end=2.0),
                        seg(10.0, "thank you", filtered=True, reason="filler", end=11.0)])
    h.svc.embeddings.index_job(jid)
    assert chunks(h, jid) == 1
    assert "thank you" not in h.svc.db.one("SELECT text FROM embeddings WHERE job_id=?", (jid,))["text"]


async def test_build_backfills_finished_jobs_and_reports_progress(h):
    use(h)
    a = seed(h, filename="A.webm")
    b = seed(h, filename="B.webm")
    await build(h)
    assert chunks(h, a) and chunks(h, b)
    st = (await h.client.get("/api/search/status")).json()["meaning"]
    assert st["state"] == "ready" and st["jobs"] == 2 and st["chunks"] == 2
    assert st["size_bytes"] > 0 and st["built_at"] and st["building"] is None
    # a second incremental build has nothing to do
    await build(h)
    assert chunks(h) == 2


async def test_build_shows_progress_and_stop_leaves_a_usable_index(h):
    fake = use(h, GatedEmbedder)
    seed(h, filename="A.webm")
    seed(h, filename="B.webm")
    assert h.svc.embeddings.start() is True
    while not fake.enter.is_set():                        # the first batch is inside the embedder
        await asyncio.sleep(0.01)
    st = (await h.client.get("/api/search/status")).json()["meaning"]
    assert st["state"] == "building" and st["building"] == {"done": 0, "total": 2}
    assert h.svc.embeddings.start() is False              # one build at a time
    assert (await h.client.post("/api/search/stop")).json()["stopped"] is True
    fake.release.set()
    await asyncio.wait_for(h.svc.embeddings._task, 10)
    assert h.svc.embeddings.building is False
    assert chunks(h) == 1                                 # the job in flight finished, the next never started


async def test_delete_index_clears_vectors_and_rebuild_refills(h):
    use(h)
    jid = seed(h, index=True)
    seed(h, filename="B.webm", index=True)
    assert chunks(h) == 2
    res = (await h.client.post("/api/search/delete")).json()
    assert res["state"] == "none" and res["chunks"] == 2
    assert chunks(h) == 0 and h.svc.store.row(jid)["embed_indexed_at"] is None
    assert (await h.client.post("/api/search/rebuild")).status_code == 202
    await asyncio.wait_for(h.svc.embeddings._task, 10)
    assert chunks(h) == 2


async def test_index_routes_refuse_while_the_mode_is_off(h):
    assert (await h.client.post("/api/search/index")).status_code == 409
    assert (await h.client.post("/api/search/rebuild")).status_code == 409
    assert (await h.client.post("/api/search/stop")).json() == {"stopped": False, "state": "none"}
    assert (await h.client.post("/api/search/delete")).status_code == 200


async def test_a_failed_model_is_reported_and_search_still_answers_words(h):
    use_factory(h, BrokenEmbedder)
    jid = seed(h)
    h.svc.search.index_job(jid)
    await build(h)
    st = (await h.client.get("/api/search/status")).json()["meaning"]
    assert st["state"] == "error" and "fake" in st["error"]
    body = (await search(h, q="budget", mode="meaning")).json()
    assert body["semantic"] == {"used": False, "reason": "error"}
    assert [h_["via"] for h_ in body["hits"]] == ["word"]
    assert body["by_meaning"] == 0


async def test_one_bad_job_does_not_stop_the_build(h):
    use(h, FlakyEmbedder)
    bad = seed(h, filename="Bad.webm", segs=[seg(0.0, "boom: this line breaks the embedder", end=2.0)])
    good = seed(h, filename="Good.webm", segs=[seg(0.0, "two backend roles", end=2.0)])
    await build(h)
    st = (await h.client.get("/api/search/status")).json()["meaning"]
    assert st["state"] == "ready" and st["error"] is None     # logged, not fatal
    assert st["jobs"] == 1 and chunks(h, good) == 1 and chunks(h, bad) == 0


async def test_a_failed_rebuild_does_not_disable_a_good_index(h):
    use(h)
    jid = seed(h, segs=[seg(0.0, "two backend roles", end=2.0)])
    h.svc.embeddings.index_job(jid)
    h.svc.embeddings.error = "the index could not be built: boom"   # a later rebuild crashed
    st = (await h.client.get("/api/search/status")).json()["meaning"]
    assert st["state"] == "error" and st["chunks"] == 1
    body = (await search(h, q="when will we start hiring", mode="meaning")).json()
    assert body["semantic"]["used"] is True and body["by_meaning"] == 1


async def test_search_never_runs_on_the_event_loop(h, monkeypatch):
    """The meaning half loads the ONNX model and scans every vector: the handler must hand it to a thread."""
    use(h)
    jid = seed(h)
    h.svc.search.index_job(jid)
    ran_in = {}
    real = h.svc.search.query

    def spy(**kwargs):
        ran_in["thread"] = threading.current_thread()
        return real(**kwargs)

    monkeypatch.setattr(h.svc.search, "query", spy)
    await search(h, q="budget", mode="meaning")
    assert ran_in["thread"] is not threading.main_thread()
    await search(h, q="budget")
    assert ran_in["thread"] is not threading.main_thread()


# ---------------------------------------------------------------- search
async def test_mode_words_is_unchanged_even_when_the_mode_is_on(h):
    use(h)
    jid = seed(h, index=True)
    plain = (await search(h, q="budget")).json()
    assert set(plain) == {"hits", "total", "recordings", "took_ms", "next_cursor"}
    assert plain["total"] == 1 and plain["hits"][0]["job_id"] == jid
    assert "via" not in plain["hits"][0] and "chunk" not in plain["hits"][0]
    assert "<mark>budget</mark>" in plain["hits"][0]["snippet"]
    assert (await search(h, q="budget", mode="nope")).status_code == 422


async def test_meaning_finds_a_paraphrase_with_no_shared_words(h):
    use(h)
    jid = seed(h, segs=[seg(1.0, "We agreed to open two backend roles once Finance signs off.", end=6.0)])
    h.svc.embeddings.index_job(jid)
    body = (await search(h, q="when will we start hiring", mode="meaning")).json()
    assert body["mode"] == "meaning" and body["semantic"]["used"] is True
    assert body["by_meaning"] == 1 and body["total"] == 1 and body["recordings"] == 1
    hit = body["hits"][0]
    assert hit["via"] == "meaning" and hit["chunk"] == 0 and hit["idx"] == 0
    assert hit["start"] == 1.0 and hit["matched"] == 1 and 0 < hit["score"] <= 1
    assert hit["snippet"].startswith("We agreed")
    assert "<mark>" not in hit["snippet"]


async def test_meaning_reason_when_the_index_is_off_or_missing(h):
    jid = seed(h)
    h.svc.search.index_job(jid)                            # word hits only (the mode is still off)
    body = (await search(h, q="budget", mode="meaning")).json()
    assert body["semantic"] == {"used": False, "reason": "off"} and body["by_meaning"] == 0
    assert [h_["via"] for h_ in body["hits"]] == ["word"]
    use(h)                                                 # mode on, no index built yet
    body = (await search(h, q="budget", mode="meaning")).json()
    assert body["semantic"] == {"used": False, "reason": "none"}
    assert body["hits"] and body["hits"][0]["job_id"] == jid


async def test_one_ranked_list_and_the_order_of_best_match(h):
    use(h)
    word_job = seed(h, filename="Word.webm", segs=[seg(0.0, "The budget for Q4 is approved.", end=2.0)],
                    created_at="2026-10-01T10:00:00.000Z")
    meaning_job = seed(h, filename="Meaning.webm",
                       segs=[seg(0.0, "We agreed to open two backend roles once finance signs off.", end=2.0)],
                       created_at="2026-10-02T10:00:00.000Z")
    h.svc.search.index_job(word_job)
    h.svc.embeddings.index_job(word_job)
    h.svc.embeddings.index_job(meaning_job)
    # "budget" is a word match in one recording and a meaning match (its "finance" line) in the other
    body = (await search(h, q="budget", mode="meaning")).json()
    kinds = {(h_["job_id"], h_["via"]) for h_ in body["hits"]}
    assert kinds == {(word_job, "word"), (meaning_job, "meaning")}
    scores = [h_["score"] for h_ in body["hits"]]
    assert scores == sorted(scores, reverse=True)          # one list, best first
    assert body["by_meaning"] == 1 and body["total"] == 2 and body["recordings"] == 2
    assert body["hits"][0]["score"] >= 0.5                 # a word hit's floor
    # one hit per recording carries that recording's full count
    assert all(h_["matched"] == 1 for h_ in body["hits"])
    assert next(h_ for h_ in body["hits"] if h_["via"] == "word")["score"] >= 0.5


async def test_a_word_hit_inside_a_window_wins_and_is_not_shown_twice(h):
    use(h)
    jid = seed(h, segs=[seg(0.0, "The budget for Q4 is approved.", end=2.0)])
    h.svc.search.index_job(jid)
    h.svc.embeddings.index_job(jid)
    body = (await search(h, q="budget", mode="meaning")).json()
    assert [(h_["via"], h_["chunk"]) for h_ in body["hits"]] == [("word", None)]
    assert body["by_meaning"] == 0 and body["total"] == 1


async def test_meaning_respects_language_since_and_job_id(h):
    use(h)
    en = seed(h, filename="EN.webm", language="en", segs=[seg(0.0, "two backend roles", end=2.0)],
              created_at="2026-10-01T10:00:00.000Z")
    ar = seed(h, filename="AR.webm", language="ar", segs=[seg(0.0, "نوظف شخصين", end=2.0)],
              created_at="2026-10-20T10:00:00.000Z")
    for jid in (en, ar):
        h.svc.embeddings.index_job(jid)
    ar_only = (await search(h, q="hiring", mode="meaning", language="ar")).json()
    assert {h_["job_id"] for h_ in ar_only["hits"]} == {ar}
    since = (await search(h, q="hiring", mode="meaning", since="2026-10-10T00:00:00Z")).json()
    assert {h_["job_id"] for h_ in since["hits"]} == {ar}
    one = (await search(h, q="hiring", mode="meaning", job_id=en)).json()
    assert {h_["job_id"] for h_ in one["hits"]} == {en}
    assert one["recordings"] == 1


async def test_long_windows_are_clipped_and_escaped(h):
    use(h)
    jid = seed(h, segs=[seg(0.0, "roles <script>alert(1)</script> " + "roles " * 200, end=2.0)])
    h.svc.embeddings.index_job(jid)
    hit = (await search(h, q="hiring", mode="meaning")).json()["hits"][0]
    # clipped at 400 characters of the window text (escaping entities can lengthen what is returned)
    assert hit["snippet"].endswith("…") and len(hit["snippet"]) < 600
    assert "<script>" not in hit["snippet"] and "&lt;script&gt;" in hit["snippet"]


# ---------------------------------------------------------------- hooks, delete, settings
async def test_a_line_edit_refreshes_the_vectors(h):
    use(h)
    jid = seed(h, segs=[seg(1.0, "The budget for Q4 is approved.", end=2.0)])
    h.svc.search.index_job(jid)
    h.svc.embeddings.index_job(jid)
    r = await h.client.patch(f"/api/jobs/{jid}/segments/0", json={"text": "The backend roles are approved."})
    assert r.status_code == 200, r.text
    text = h.svc.db.one("SELECT text FROM embeddings WHERE job_id=?", (jid,))["text"]
    assert "backend roles" in text


async def test_delete_and_retention_remove_the_vectors(h):
    use(h)
    jid = seed(h, index=True)
    keep = seed(h, filename="Keep.webm", index=True)
    assert h.svc.delete(jid) is True
    assert chunks(h, jid) == 0 and chunks(h, keep) == 1
    # retention goes through the same funnel
    h.svc.store.update(keep, created_at="2020-01-01T00:00:00.000Z", finished_at="2020-01-01T00:00:00.000Z")
    h.svc.db.set_setting("transcript_retention_days", 1)
    h.svc.sweep_now()
    assert chunks(h, keep) == 0


async def test_the_console_path_and_its_status_shape(h):
    """The Search page's own strip talks to /api/index/* and reads `recordings`/`paragraphs`/`progress`."""
    use(h)
    seed(h)
    st = (await h.client.get("/api/index/status")).json()
    assert st["state"] == "none" and st["recordings"] == 0 and st["paragraphs"] == 0
    assert st["total"] == 0 and st["progress"] == 0 and st["enabled"] is True
    r = await h.client.post("/api/index/build")
    assert r.status_code == 202 and r.json()["state"] in ("building", "ready")
    await asyncio.wait_for(h.svc.embeddings._task, 10)
    st = (await h.client.get("/api/index/status")).json()
    assert st["state"] == "ready" and st["recordings"] == 1 and st["paragraphs"] == 1
    assert st["bytes"] > 0 and st["done"] == st["total"] == 1 and st["progress"] == 1.0
    assert st["built_at"] and st["model"] == DEFAULT_MODEL
    assert (await h.client.delete("/api/index")).status_code == 204
    assert chunks(h) == 0


async def test_by_meaning_is_the_console_spelling_of_the_mode(h):
    use(h)
    jid = seed(h, segs=[seg(0.0, "We agreed to open two backend roles.", end=2.0)])
    h.svc.embeddings.index_job(jid)
    body = (await search(h, q="when will we start hiring", by_meaning=True)).json()
    assert body["mode"] == "meaning" and body["by_meaning"] == 1
    assert "mode" not in (await search(h, q="budget")).json()


async def test_settings_validate_the_mode_and_the_model(h):
    r = await h.client.put("/api/settings", json={"search_semantic": True})
    assert r.status_code == 200 and r.json()["search_semantic"] is True
    assert r.json()["search_embed_model"] == DEFAULT_MODEL
    assert (await h.client.put("/api/settings",
                               json={"search_embed_model": "openai/text-embedding-3"})).status_code == 422
    assert (await h.client.put("/api/settings", json={"search_semantic": None})).status_code == 422
    assert (await h.client.get("/api/settings")).json()["search_semantic"] is True
