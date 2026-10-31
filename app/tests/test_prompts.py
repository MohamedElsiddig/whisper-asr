"""Editable document prompts, machine label, and long translations written in parts (mocked SDKs)."""
import asyncio
import re
from types import SimpleNamespace as NS

from mcp import Client

from whisper_app.docs_gen import parts
from whisper_app.docs_gen.parts import last_section, plan_parts
from whisper_app.docs_gen.prompts import DEFAULT_TASK, INSTRUCTIONS, LOCKED_SUFFIX
from whisper_app.providers import ProviderClients

from test_documents import FakeAnthropic, add_provider, done_job, message, wait_docs


def test_default_prompt_wording():
    for kind in ("srs", "translation"):
        text = " ".join(INSTRUCTIONS[kind].split())
        for phrase in ("any language or a mix of languages", "Arabic (any dialect), English or French",
                       "write every document in English", "trust the text itself over that label",
                       "Amara.org", "ترجمة نانسي قنقر", "which machine transcribed it"):
            assert phrase in text, (kind, phrase)
        for gone in ("Gulf", "laptop GPU", "M5 Max"):
            assert gone not in text                                   # no hardcoded dialect or machine
        assert INSTRUCTIONS[kind].endswith(LOCKED_SUFFIX[kind])
    assert "Writing in parts" in LOCKED_SUFFIX["translation"] and "Writing in parts" not in LOCKED_SUFFIX["srs"]
    assert "## Writing in parts" not in DEFAULT_TASK["translation"]  # the protocol is locked, not editable
    t = " ".join(DEFAULT_TASK["translation"].split())
    assert "Original language: English, no translation needed" in t and "Meeting Transcript — English</h1>" in t


async def test_prompt_api_versions_reset_restore(h):
    lst = (await h.client.get("/api/prompts")).json()
    assert [p["kind"] for p in lst] == ["srs", "translation"]
    assert all(p["is_default"] and p["updated_at"] is None and p["locked_suffix"] for p in lst)
    for i in range(1, 8):
        r = await h.client.put("/api/prompts/srs", json={"text": f"My SRS rules v{i}"})
        assert r.status_code == 200 and r.json()["is_default"] is False
    vs = (await h.client.get("/api/prompts/srs/versions")).json()
    assert [v["n"] for v in vs] == [7, 6, 5, 4, 3] and vs[0]["is_current"]          # last 5 kept
    r = await h.client.post("/api/prompts/srs/versions/4/restore")
    assert r.json()["text"] == "My SRS rules v4"
    assert (await h.client.get("/api/prompts/srs/versions")).json()[0]["n"] == 8
    assert (await h.client.post("/api/prompts/srs/versions/1/restore")).status_code == 404
    r = await h.client.post("/api/prompts/srs/reset")
    assert r.json()["is_default"] is True and r.json()["text"] == DEFAULT_TASK["srs"]
    assert (await h.client.put("/api/prompts/srs", json={"text": "   "})).status_code == 422
    assert (await h.client.put("/api/prompts/srs", json={"text": "x" * 50_001})).status_code == 422
    assert (await h.client.put("/api/prompts/minutes", json={"text": "x"})).status_code == 404
    assert (await h.client.get("/api/prompts/translation/versions")).json() == []


async def test_edited_prompt_reaches_providers_and_mcp(make_harness, wav):
    fake = FakeAnthropic(lambda kw: message('<!-- title: T -->\n<h1>T</h1><p>x</p>'))
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="k")
    await h.client.put("/api/prompts/translation", json={"text": "Translate into plain English, briefly."})
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    await wait_docs(h, job["id"])
    systems = {c["system"][0]["text"] for c in fake.stream_calls}
    edited = "Translate into plain English, briefly.\n\n" + LOCKED_SUFFIX["translation"]
    assert edited in systems and INSTRUCTIONS["srs"] in systems
    user = next(c for c in fake.stream_calls if c["system"][0]["text"] == edited)["messages"][0]["content"]
    assert "Transcribed by: Whisper large-v3-turbo · Apple M5 Max (MLX)" in user      # per-job machine label
    async with Client(h.app.state.mcp) as c:
        r = (await c.call_tool("get_document_instructions", {"kind": "translation"})).structured_content
    assert r["instructions"] == edited and r["parts"]["part_min"] == 60 and "save_document" in r["parts"]["rule"]


# ------------------------------------------------------------------ parting
def segs_every(sec_total: int, step: int = 10, gaps: dict | None = None) -> list[dict]:
    """Segments of `step` s with a 1 s pause, plus bigger pauses at given start times."""
    out, t = [], 0.0
    gaps = gaps or {}
    while t < sec_total:
        out.append({"idx": len(out), "start": t, "end": t + step - 1, "text": f"line {len(out)}"})
        t += step + gaps.get(int(t + step), 0)
    return out


def test_short_recording_is_one_part():
    segs = segs_every(3800)
    assert plan_parts(segs, 3800) == [(0, len(segs))]


def test_parts_cut_at_largest_gap_near_each_hour():
    # 10 s segments with 1 s pauses; bigger pauses injected after given segment indexes
    pauses = {300: 120, 372: 25, 360: 8, 740: 40, 725: 15}   # 300 (next start ~3130 s) is a decoy outside +-5 min
    segs, t = [], 0.0
    for i in range(1290):                                    # ~3 h 35 min
        segs.append({"idx": i, "start": t, "end": t + 9, "text": f"line {i}"})
        t += 10 + pauses.get(i, 0)
    plan = plan_parts(segs, segs[-1]["end"])
    assert len(plan) == 4 and plan[0][0] == 0 and plan[-1][1] == len(segs)
    assert all(b == c for (_, b), (c, _) in zip(plan, plan[1:]))                   # contiguous, no overlap
    cuts = [a for a, _ in plan[1:]]
    assert cuts[0] == 373 and cuts[1] == 741                                         # after the 25 s / 40 s pauses
    for k, cut in enumerate(cuts):                                                   # brute-force check
        part_start = segs[plan[k][0]]["start"]
        window = [i for i in range(plan[k][0] + 1, len(segs))
                  if abs(segs[i]["start"] - (part_start + 3600)) <= 300]
        best = max(window, key=lambda i: segs[i]["start"] - segs[i - 1]["end"])
        assert cut == best


def test_short_tail_merged():
    segs = segs_every(3600 + 600)          # 70 min: the 10-min tail is merged -> one part (above threshold)
    assert len(plan_parts(segs, 4200)) == 1


def test_last_section_parsing():
    body = '<h2>1. Intro <span class="range">00:00 – 01:00</span></h2><p>x</p><h2>7. Budget &amp; <i>scope</i></h2>'
    assert last_section(body) == (7, "Budget &amp; scope")


async def test_multi_part_translation_join(make_harness, settings):
    calls = []

    def respond(kw):
        sys_text, user = kw["system"][0]["text"], kw["messages"][0]["content"]
        if "## Task: Document A" in sys_text:
            return message('<!-- title: Long SRS -->\n<div class="runhead">x</div><h1>Long SRS</h1><p>s</p>')
        calls.append(user)
        m = re.search(r"part (\d+) of (\d+).*?from (\d+);", user)
        k, n, first = int(m.group(1)), int(m.group(2)), int(m.group(3))
        body = (f"<!-- title: Three hour meeting -->\n<h1>Meeting Transcript — English Translation</h1>"
                f'<p class="subtitle">sub</p><div class="metabar"><span>m</span></div>'
                f'<div class="callout info"><b>About this translation.</b> c</div>')   # repeated on purpose
        for i in range(2):
            body += f'<h2>{first + i}. Theme {k}.{i} <span class="range">a – b</span></h2><p>part {k} text {i}</p>'
        if k == n or k == 1:
            body += '<div class="foot">Transcript — 1 Jan 2026</div>'                  # stray foot in part 1
        return message(body)

    fake = FakeAnthropic(respond)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="k")
    svc = h.svc
    job_id = svc.store.create(filename="long.m4a", source="upload", size_bytes=1, audio_sec=3 * 3600 + 1200,
                              language_req="ar", prompt="", audio_path="/nonexistent", audio_mime="audio/mp4")
    segs = [dict(s, text=f"نص {s['idx']}") for s in segs_every(3 * 3600 + 1200)]
    svc.store.reset_chunks(job_id, [0, 1])
    svc.store.append_chunk(job_id, segs, 1, 100.0, "ar", 0.99)
    svc.store.finish(job_id)
    r = await h.client.post(f"/api/jobs/{job_id}/documents")
    assert r.status_code == 200
    d = (await wait_docs(h, job_id))["documents"]
    assert d["status"] == "done", d
    assert len(calls) == 4 and len(fake.stream_calls) == 5                      # 4 parts + 1 SRS call
    assert len({c["system"][0]["text"] for c in fake.stream_calls if "## Task: Document A" not in c["system"][0]["text"]}) == 1
    assert "part 1 of 4" in calls[0] and "from 1;" in calls[0] and "previous part" not in calls[0]
    assert "part 2 of 4" in calls[1] and "from 3;" in calls[1]
    assert 'The previous part ended with section 2. "Theme 1.1".' in calls[1]
    assert "from 7;" in calls[3] and "only the last part writes the foot" in calls[3]
    assert "[00:00] نص 0" in calls[0] and "[00:00] نص 0" not in calls[1]          # each part gets its slice
    html = (await h.client.get(next(f["url"] for f in d["files"] if f["kind"] == "translation"
                                    and f["format"] == "html"))).text
    nums = [int(x) for x in re.findall(r"<h2>(\d+)\.", html)]
    assert nums == list(range(1, 9))                                             # continuous numbering
    assert html.count("<h1>") == 1 and html.count('class="callout') == 1 and html.count('class="foot"') == 1
    assert html.index("part 1 text 0") < html.index("part 4 text 1")
    srs = [c for c in fake.stream_calls if "## Task: Document A" in c["system"][0]["text"]][0]["messages"][0]["content"]
    assert "part 1 of" not in srs and f"[3:19:50]" in srs                         # SRS: one call, whole transcript


# ------------------------------------------------------------------ Document A adapts to the meeting type
import pytest  # noqa: E402

from whisper_app.docs_gen.render import extract_type  # noqa: E402


@pytest.mark.parametrize("raw, expect", [
    ("<!-- title: X -->\n<!-- type: notes -->\n<h1>X</h1>", "notes"),
    ("<!-- title: X -->\n<!--type:MIXED-->", "mixed"),
    ("<!-- title: X -->\n<!-- type: srs -->", "srs"),
    ("<!-- title: X -->\n<!-- type: minutes -->", "srs"),
    ("<!-- title: X --><h1>X</h1>", "srs"),
])
def test_extract_type(raw, expect):
    assert extract_type(raw) == expect


def test_srs_prompt_explains_classification():
    assert "<!-- type: srs -->" in LOCKED_SUFFIX["srs"] and "<!-- type:" not in LOCKED_SUFFIX["translation"]
    for word in ("Step 1, classify", "Meeting Notes", "Action items", "Software requirements", "mixed"):
        assert word in DEFAULT_TASK["srs"]


NOTES = ('<!-- title: Q4 sales planning -->\n<!-- type: {t} -->\n<div class="runhead">Meeting Notes — v0.1 DRAFT</div>'
         '<h1>Q4 sales planning</h1><h2>5. Action items</h2><div class="table-wrap"><table><tr><th>#</th>'
         '<th>Action</th><th>Owner</th><th>Due</th><th>Time</th></tr><tr><td>1</td><td>Send figures</td><td>—</td>'
         '<td>—</td><td>03:10</td></tr></table></div><div class="foot">Meeting Notes — v0.1 DRAFT</div>')


@pytest.mark.parametrize("doc_type, name_re, head", [
    ("notes", r"^Meeting-Notes-\d{4}-\d{2}-\d{2}-Q4-sales-planning\.(html|pdf)$", "Meeting Notes — v0.1 DRAFT"),
    ("mixed", r"^Meeting-Notes-\d{4}-\d{2}-\d{2}-Q4-sales-planning\.(html|pdf)$", "Meeting Notes — v0.1 DRAFT"),
    ("srs", r"^Q4-sales-planning-System-Requirements\.(html|pdf)$", "System Requirements — v0.1 DRAFT"),
    ("bogus", r"^Q4-sales-planning-System-Requirements\.(html|pdf)$", "System Requirements — v0.1 DRAFT"),
])
async def test_document_a_types_name_and_head(make_harness, wav, doc_type, name_re, head):
    def respond(kw):
        if "## Task: Document A" in kw["system"][0]["text"]:
            return message(NOTES.format(t=doc_type))
        return message("<!-- title: t -->\n<h1>Meeting Transcript — English Translation</h1><p>x</p>")
    fake = FakeAnthropic(respond)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="k")
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "done" and d["doc_type"] == ("srs" if doc_type == "bogus" else doc_type)
    a_files = [f for f in d["files"] if f["kind"] == "srs"]
    assert len(a_files) == 2 and all(re.match(name_re, f["name"]) for f in a_files), a_files
    html = (await h.client.get(next(f["url"] for f in a_files if f["format"] == "html"))).text
    assert f'content:"{head}"' in html                       # @page running header matches the type


async def test_mcp_save_document_parses_type(h, wav):
    job = await done_job(h, wav)
    async with Client(h.app.state.mcp) as c:
        ins = (await c.call_tool("get_document_instructions", {"kind": "srs"})).structured_content
        assert "type_step" in ins and "Step 1, classify" in ins["instructions"]
        r = await c.call_tool("save_document", {"job_id": job["id"], "kind": "srs", "html": NOTES.format(t="mixed")})
        assert not r.is_error
        assert r.structured_content["files"][0]["name"].startswith("Meeting-Notes-")
        # switching type replaces the old files of that kind
        r = await c.call_tool("save_document", {"job_id": job["id"], "kind": "srs",
                                                "html": "<!-- title: Tool -->\n<h1>Tool</h1><p>x</p>"})
    d = h.svc.store.public(job["id"])["documents"]
    assert d["doc_type"] == "srs" and [f["name"] for f in d["files"]] == [
        "Tool-System-Requirements.html", "Tool-System-Requirements.pdf"]


# ------------------------------------------------------------------ any source language, English output
@pytest.mark.parametrize("lang_form, detected, segs, expect_label, h1", [
    ("en", "en", [{"start": 0.0, "end": 2.0, "text": "So, um, we need the, the access report by Friday."}],
     "Language detected: English (en)", "<h1>Meeting Transcript — English</h1>"),
    ("auto", "fr", [{"start": 0.0, "end": 2.0, "text": "Il faut le rapport d'accès pour vendredi, OK, the API."}],
     "Language detected: French (fr)", "<h1>Meeting Transcript — English Translation</h1>"),
])
async def test_source_language_fixtures(make_harness, wav, lang_form, detected, segs, expect_label, h1):
    def respond(kw):
        if "## Task: Document A" in kw["system"][0]["text"]:
            return message("<!-- title: Access report -->\n<!-- type: notes -->\n<h1>Access report</h1><p>x</p>")
        callout = ("Original language: English, no translation needed" if detected == "en"
                   else "Translated from French.")
        return message(f'<!-- title: Access report -->\n{h1}<div class="callout info"><b>About this record.</b> '
                       f'{callout}</div><h2>1. Deadline <span class="range">00:00 – 00:02</span></h2>'
                       f'<p>We need the access report by Friday.</p>')
    fake = FakeAnthropic(respond)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    h.worker.detected = detected
    h.worker.segments = segs
    await add_provider(h, kind="anthropic", api_key="k")
    job = await done_job_lang(h, wav, lang_form)
    assert job["language"] == detected
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "done" and d["doc_type"] == "notes"
    for c in fake.stream_calls:
        user = c["messages"][0]["content"]
        assert expect_label in user and segs[0]["text"] in user
        assert "write every document in English" in " ".join(c["system"][0]["text"].split())
    html = (await h.client.get(next(f["url"] for f in d["files"] if f["kind"] == "translation"
                                    and f["format"] == "html"))).text
    assert h1 in html
    if detected == "en":
        assert "<title>Meeting Transcript — English — " in html and "no translation needed" in html
    else:
        assert "<title>Meeting Transcript — English Translation — " in html


async def done_job_lang(h, wav, language):
    # The /v1-style path (source "api"): Auto detects any language there. A console upload is restricted to ar/en
    # (BUG-10), so a French recording would be labelled English; this fixture is about a French source.
    job = await h.svc.ingest_path(str(wav), language=language, prompt="", source="api", vocabulary=False)
    return await h.wait_status(job["id"])
