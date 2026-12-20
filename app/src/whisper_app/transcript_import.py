"""P5 S7: a Teams / Meet transcript file (.vtt, .docx, .txt) gives real names and times; they are lined up with the
recording and proposed as P4 speaker names (docs/plans/P5-MEETINGS-PLAN.md 5 M0, 6.3). Only names and times are used: the
Whisper text stays the transcript. The formats are written from memory of the Teams / Meet exports and are not checked
against real files (shortcut: relative clock times only, no absolute "10:02:15" stamps; upgrade when a real file needs it).
"""
import html
import io
import re
import zipfile
from bisect import bisect_left
from collections import defaultdict

from .ids import now_iso
from .meetings import MeetingError, clean, norm, pick_assignee
from .speakers import MAX_NAME as SPEAKER_NAME_MAX, SpeakerError, clean_name

MAX_FILE_BYTES = 10 << 20
MAX_XML_BYTES = 5 << 20              # decompressed word/document.xml (zip-bomb guard; the scans below are linear)
MAX_ENTRIES = 20000
MAX_TEXT = 2000
SEARCH_SEC = 120                     # offset search window (plan 6.3)
MIN_TRIGRAM_VOTES = 3
MIN_SHARE, MIN_MAPPED_SEC = 0.6, 3.0
_T = r"\d{1,3}:\d{2}(?::\d{2})?(?:\.\d{1,3})?"
_NAME = r"[^\W\d_][\w.'’\-]*(?: [\w.'’\-]+){0,4}"
_TIME = re.compile(rf"^\[?({_T})\]?$")
_HEAD_TIME_FIRST = re.compile(rf"^\[?({_T})\]?\s+({_NAME})$")
_HEAD_NAME_FIRST = re.compile(rf"^({_NAME})\s+\[?({_T})\]?$")
_INLINE = re.compile(rf"^\[?({_T})\]?\s+({_NAME}):\s*(.*)$")
_NAME_COLON = re.compile(rf"^({_NAME}):\s*(.*)$")
_VOICE = re.compile(r"<v(?:\.[^\s>]*)?\s+([^>]+)>")
_TAG = re.compile(r"<[^>]*>")
_CUE = re.compile(rf"({_T})\s*-->\s*({_T})")


def secs(t: str) -> float:
    parts = [float(p) for p in t.split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))


def _name(raw: str) -> str:
    raw = " ".join(raw.split())
    if "@" in raw:                                  # names only, never emails (same rule as calendars._person)
        raw = raw.split("@")[0]
    return (clean(raw, "name", 10 ** 6) or "")[:SPEAKER_NAME_MAX]


def parse_vtt(text: str) -> list[dict]:
    """Teams: `<v Name>text</v>` cues with times relative to the transcript start. Cues without a voice tag are skipped."""
    out = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.strip().split("\n")
        i = next((k for k, ln in enumerate(lines) if _CUE.search(ln)), None)
        if i is None:
            continue
        m = _CUE.search(lines[i])
        body = " ".join(lines[i + 1:])
        pieces = _VOICE.split(body)         # [pre, name, text, name, text, ...]
        for k in range(1, len(pieces) - 1, 2):
            out.append({"name": _name(pieces[k]), "start": secs(m[1]), "end": secs(m[2]),
                        "text": " ".join(_TAG.sub("", pieces[k + 1]).split())})
    return out


def parse_lines(lines: list[str]) -> list[dict]:
    """Teams .docx and Meet .txt / .docx: a header (`0:00:05 Alex Example`, `Alex Example 0:00:05`, or
    `[0:00:05] Alex Example: text`, or a time line followed by `Alex Example: text`) then the text lines."""
    out: list[dict] = []
    cur = None
    pending = None
    norm_lines = [" ".join(raw.split()) for raw in lines]
    nexts, nxt = [""] * len(norm_lines), ""         # next non-empty line, one backward pass (a slice per line is quadratic)
    for i in range(len(norm_lines) - 1, -1, -1):
        nexts[i] = nxt
        nxt = norm_lines[i] or nxt
    for i, ln in enumerate(norm_lines):
        if not ln:
            continue
        nxt = nexts[i]
        m = _INLINE.match(ln)
        t = _TIME.match(ln)
        # a header is followed by text: 'see you tomorrow at 10:30' before the next time line is speech
        h = nxt and not _TIME.match(nxt) and (_HEAD_TIME_FIRST.match(ln) or _HEAD_NAME_FIRST.match(ln))
        if m:
            cur = {"name": _name(m[2]), "start": secs(m[1]), "text": m[3]}
        elif t:
            pending, cur = secs(t[1]), None
            continue
        elif pending is not None and (n := _NAME_COLON.match(ln)):
            cur = {"name": _name(n[1]), "start": pending, "text": n[2]}
        elif h:
            time, name = (h[1], h[2]) if _HEAD_TIME_FIRST.match(ln) else (h[2], h[1])
            cur = {"name": _name(name), "start": secs(time), "text": ""}
        elif cur is not None:
            if len(cur["text"]) < MAX_TEXT:         # later text is cut anyway; stops quadratic growth
                cur["text"] = f"{cur['text']} {ln}".strip()
            continue
        else:
            continue
        pending = None
        out.append(cur)
    for i, e in enumerate(out):             # no end in these files: up to the next entry, the last one by its length
        e["end"] = out[i + 1]["start"] if i + 1 < len(out) else e["start"] + max(2.0, len(e["text"].split()) / 2.5)
    return out


def docx_lines(data: bytes) -> list[str]:
    """Paragraphs of word/document.xml by regex (no XML parser: nothing to expand, nothing to fetch)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_XML_BYTES:
                raise MeetingError(422, "that .docx is too large to read", "unreadable")
            xml = z.read(info).decode("utf-8", "replace")
    except (zipfile.BadZipFile, KeyError) as e:
        raise MeetingError(422, "that is not a Word (.docx) file", "unreadable") from e
    lines = []
    for p in xml.split("</w:p>")[:-1]:             # linear; the tail after the last close is not a paragraph
        p = re.sub(r"<w:(?:tab|br)\s*/>", "<w:t> </w:t>", p)
        lines.append(html.unescape("".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)", p))))
    return lines


def parse_file(filename: str, data: bytes) -> list[dict]:
    """Entries [{name, start, end, text}] sorted by start; MeetingError 422 `bad_type` / `unreadable` / `no_names`."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("vtt", "docx", "txt"):
        raise MeetingError(422, "send a .vtt, .docx or .txt transcript", "bad_type")
    if ext == "docx":
        entries = parse_lines(docx_lines(data))
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise MeetingError(422, "that file is not UTF-8 text", "unreadable") from e
        entries = parse_vtt(text) if ext == "vtt" else parse_lines(text.splitlines())
    if not entries:
        raise MeetingError(422, "no speaker names with times found in that file", "no_names")
    if len(entries) > MAX_ENTRIES:
        raise MeetingError(422, f"at most {MAX_ENTRIES} entries", "too_many")
    for e in entries:
        e["text"] = e["text"][:MAX_TEXT]
    return sorted(entries, key=lambda e: e["start"])


# ---------------------------------------------------------------- lining up and voting
def _trigrams(items: list[tuple[float, float, str]]) -> dict[tuple, list[float]]:
    """normalised word trigram -> times (interpolated inside each item)."""
    out: dict[tuple, list[float]] = defaultdict(list)
    for start, end, text in items:
        w = norm(text).split()
        for i in range(len(w) - 2):
            out[tuple(w[i:i + 3])].append(start + (end - start) * i / max(len(w), 1))
    return out


def estimate_offset(segments: list[dict], entries: list[dict]) -> tuple[float, bool]:
    """Seconds to add to an entry's time to get the recording's time, best in +-120 s by shared word trigrams
    (1 s bins, three bins summed). (0, False) when fewer than 3 trigrams agree. shortcut: trigrams seen more than 5
    times are skipped; fine for meetings, upgrade if long repetitive calls mis-align."""
    ours = _trigrams([(s["start"], s["end"], s["text"]) for s in segments])
    theirs = _trigrams([(e["start"], e["end"], e["text"]) for e in entries])
    bins: dict[int, int] = defaultdict(int)
    for tri, ts in theirs.items():
        us = ours.get(tri)
        if not us or len(us) > 5 or len(ts) > 5:
            continue
        for a in us:
            for b in ts:
                if abs(a - b) <= SEARCH_SEC:
                    bins[round(a - b)] += 1
    if not bins:
        return 0.0, False
    best = max(range(-SEARCH_SEC, SEARCH_SEC + 1), key=lambda d: (sum(bins.get(d + k, 0) for k in (-1, 0, 1)), bins.get(d, 0)))
    votes = sum(bins.get(best + k, 0) for k in (-1, 0, 1))
    return (float(best), True) if votes >= MIN_TRIGRAM_VOTES else (0.0, False)


class _Overlaps:
    """Who spoke during [a, b] in the recording: entries shifted by `offset`."""

    def __init__(self, entries: list[dict], offset: float):
        self.e = [(x["start"] + offset, x["end"] + offset, x["name"]) for x in entries]
        self.starts = [x[0] for x in self.e]
        self.max_end, hi = [], float("-inf")
        for x in self.e:
            hi = max(hi, x[1])
            self.max_end.append(hi)

    def of(self, a: float, b: float) -> dict[str, float]:
        out: dict[str, float] = defaultdict(float)
        i = bisect_left(self.starts, b) - 1
        while i >= 0 and self.max_end[i] > a:
            s, e, name = self.e[i]
            if (o := min(b, e) - max(a, s)) > 0:
                out[name] += o
            i -= 1
        return out


def propose(segments: list[dict], speakers: list[dict], entries: list[dict], attendees: list[dict]) -> dict:
    """The names review: `mapping` rows per P4 speaker (or `lines` per segment when the job has no P4 speakers),
    the offset, the file's names and the attendees who never spoke."""
    offset, aligned = estimate_offset(segments, entries)
    ov = _Overlaps(entries, offset)
    me = next((a for a in attendees if a["is_self"]), None)
    mapping, lines = [], []
    if speakers:
        votes: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for s in segments:
            if s.get("speaker_key") and s["speaker_key"] != "you":
                for n, sec in ov.of(s["start"], s["end"]).items():
                    votes[s["speaker_key"]][n] += sec
        for sp in speakers:
            key = sp["key"]
            row = {"speaker_key": key, "label": sp["name"], "name": None, "attendee_id": None, "confidence": None,
                   "share": None, "candidates": []}
            if key == "you":
                if me:
                    row.update(name=me["name"], attendee_id=me["id"], confidence="high")
            else:
                v = sorted(votes[key].items(), key=lambda kv: -kv[1])
                total = sum(sec for _, sec in v)
                if total:
                    row["candidates"] = [{"name": n, "share": round(sec / total, 2)} for n, sec in v[:3]]
                    row["share"] = row["candidates"][0]["share"]
                    if row["share"] >= MIN_SHARE and total >= MIN_MAPPED_SEC:
                        row.update(name=v[0][0], attendee_id=pick_assignee(v[0][0], attendees), confidence="high")
                    else:
                        row["confidence"] = "unsure"
            mapping.append(row)
    else:                                                       # per line: the entry it overlaps most (never the You channel)
        for s in segments:
            if s.get("speaker") != "you" and (o := ov.of(s["start"], s["end"])):
                lines.append({"idx": s["idx"], "name": max(o, key=o.get)})
    spoken = {pick_assignee(n, attendees) for n in {e["name"] for e in entries}}
    silent = [{"id": a["id"], "name": a["name"]} for a in attendees
              if not a["is_self"] and a["attended"] is not False and a["response"] != "declined" and a["id"] not in spoken]
    return {"entries": len(entries), "names": sorted({e["name"] for e in entries}), "offset_sec": offset,
            "aligned": aligned, "mapping": mapping, "lines": lines, "silent": silent}


# ---------------------------------------------------------------- the service side (routes call these)
def _meeting(svc, job_id: str) -> dict:
    if svc.store.row(job_id) is None:
        raise MeetingError(404, "job not found", "job_not_found")
    return svc.meetings.get(job_id)


def store_entries(svc, job_id: str, entries: list[dict]) -> None:
    """Replace the job's imported entries (a meeting row is made when the job has none, like `PUT …/meeting`)."""
    if svc.store.row(job_id) is None:
        raise MeetingError(404, "job not found", "job_not_found")
    if svc.meetings._meeting_row(job_id) is None:
        svc.meetings.update(job_id, {})
    m = svc.meetings._meeting_row(job_id)
    now = now_iso()
    svc.db.transaction(
        [("DELETE FROM meeting_transcript_entries WHERE meeting_id=?", (m["id"],))]
        + [("INSERT INTO meeting_transcript_entries VALUES(?,?,?,?,?,?)",
            (m["id"], i, e["name"], e["start"], e["end"], e["text"])) for i, e in enumerate(entries)]
        # json_set inside the statement: no read-modify-write outside the transaction
        + [("UPDATE meetings SET imported=json_set(COALESCE(NULLIF(imported,''),'{}'),'$.transcript',?), updated_at=?"
            " WHERE id=?", (now, now, m["id"]))])


def names(svc, job_id: str) -> dict:
    """The current proposal, recomputed from the stored entries and the job's present segments / speakers."""
    m = _meeting(svc, job_id)
    rows = svc.db.all("SELECT name, start_sec AS start, end_sec AS \"end\", text FROM meeting_transcript_entries"
                      " WHERE meeting_id=? ORDER BY idx", (m["id"],))
    if not rows:
        raise MeetingError(404, "no transcript file was imported for this recording", "no_transcript")
    return propose(svc.store.segments(job_id), svc.speakers.listing(job_id), [dict(r) for r in rows], m["attendees"])


async def apply_names(svc, job_id: str, mapping: list[dict]) -> dict:
    """Each row `{speaker_key, attendee_id | name}` is written as the speaker's label through P4's rename
    (one transaction, then P4's `_changed` follow-up); `name: null` clears the label (Undo). The owner's people rows are never touched.
    Returns the previous labels so the UI can undo with the same call."""
    m = _meeting(svc, job_id)
    try:
        svc.speakers._done_job(job_id)                          # P4's guard: not a child job, not mid re-run
    except SpeakerError as e:
        raise MeetingError(e.status, str(e), e.code or "job_not_found") from e
    speakers = {s["key"]: s for s in svc.speakers.listing(job_id)}
    if not speakers:
        raise MeetingError(409, "this recording has no speakers yet, use the per-line names", "speakers_missing")
    atts = {a["id"]: a for a in m["attendees"]}
    plan, seen = [], set()
    for row in mapping:
        if row["speaker_key"] in seen:
            raise MeetingError(422, "each speaker can be named once per call", "invalid")
        seen.add(row["speaker_key"])
        if row["speaker_key"] not in speakers:
            raise MeetingError(404, "speaker not found", "speaker_not_found")
        if row.get("attendee_id") is not None:
            if row["attendee_id"] not in atts:
                raise MeetingError(404, "attendee not found", "attendee_not_found")
            name = atts[row["attendee_id"]]["name"]
        else:
            name = row.get("name")
        if name is not None:
            try:
                name = clean(clean_name(name), "name", SPEAKER_NAME_MAX, required=True)
            except SpeakerError as e:
                raise MeetingError(422, str(e), "invalid") from e
        by_name = None if row.get("attendee_id") is not None or not name else next(
            (a["id"] for a in m["attendees"] if a["name"].casefold() == name.casefold()), None)
        plan.append((row["speaker_key"], name, row.get("attendee_id") or by_name))
    stmts, applied = [], []
    for key, name, att_id in plan:
        stmts.append(("UPDATE job_speakers SET label=? WHERE job_id=? AND key=?", (name, job_id, key)))
        # the attendee this name is, so documents can use talk time and silent attendees stay accurate
        stmts.append(("UPDATE meeting_attendees SET speaker_key=NULL, talk_sec=NULL WHERE meeting_id=? AND speaker_key=?",
                      (m["id"], key)))
        if att_id:
            stmts.append(("UPDATE meeting_attendees SET speaker_key=?, talk_sec=? WHERE id=?",
                          (key, svc.speakers.get(job_id, key)["talk_sec"], att_id)))
        applied.append({"speaker_key": key, "name": name, "previous_label": speakers[key]["label"]})
    svc.db.transaction(stmts)                       # all labels and links, or none
    await svc.speakers._changed(job_id)             # the same follow-up as a P4 rename, once
    return {"applied": applied}
