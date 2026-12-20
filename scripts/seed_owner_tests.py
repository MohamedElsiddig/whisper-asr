#!/usr/bin/env python3
"""Seed the OWNER-TEST COPY of the app for the #84 auto-notes test page (docs/plans/p84/p84-auto-notes-test-checklist.html).

One item per step, titled `TEST sN · <what to do>`, made through the app's real API (uploads, speakers, notes).
GUARDED: refuses unless OWNERTEST_SEED=1 and --url is exactly http://127.0.0.1:9300 (never the live app on 9000).
Idempotent: an item whose title already exists is skipped; `--reseed` is not a thing, see "Reseed" below.

  OWNERTEST_SEED=1 python3 scripts/seed_owner_tests.py --url http://127.0.0.1:9300

Text model: while seeding, the app uses the stand-in scripts/ownertest_fakellm.py (compose service `fakellm`), so no
LM Studio model is loaded or unloaded; at the end the app's text model is put back to LM Studio.
Reseed from scratch: docker compose -p ownertest down -v (in the ownertest worktree), re-copy the saved base DB into
the `ownertest_whisper-data` volume, `docker compose up -d`, run this script. See the owner-test report for the commands.
Stdlib only (the host stays clean).
"""
import argparse, json, mimetypes, os, sys, time, urllib.error, urllib.request, uuid
from pathlib import Path

QA = Path.home() / "Downloads" / "Whisper-QA"
SPEECH = QA / "New Recording.m4a"               # 14 min Arabic, the owner talks ~45 s of it (matched 83 %)
PODCAST_JOB = "01M77SVE0NA2GSJ21M1V0K202J"      # LUP-692 podcast, already in the copy (the owner does not speak)
STANDIN = {"source": "lmstudio", "base_url": "http://fakellm:8000/v1", "model": "ownertest-standin"}
REAL = {"source": "lmstudio", "base_url": "http://host.docker.internal:1234/v1", "model": "nvidia-nemotron-3.5-bolt-e4b-mlx"}

# (step, title text, auto-draft on while it is processed)
UPLOADS = [
    # the app keeps only ASCII letters in a file name, so titles stay ASCII
    ("s2", "open the Speakers tab", True),
    ("s3", "open Your notes (the draft is already there)", True),
    ("s5", "press Undo, then Draft from what I said", True),
    ("s6", "edit one line, then AI Summary", True),
    ("s8", "Arabic recording, check the headings", True),
    ("s13", "unlink yourself, then Past recordings", True),
    ("s7", "your typed text, then Draft from what I said", False),
    ("s10", "setting off: no draft by itself", False),
    ("s12", "recording without a note: Add to notes", False),
]


class App:
    def __init__(self, base):
        self.base = base

    def call(self, method, path, body=None, raw=None, ctype="application/json"):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": ctype} if data else {})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                t = r.read()
                return json.loads(t) if t else None
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path} -> {e.code} {e.read()[:300]!r}")

    def upload(self, path: Path, filename: str) -> str:
        b = uuid.uuid4().hex
        parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in (("language", "auto"), ("source", "upload"))]
        parts.append((f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                      f'Content-Type: {mimetypes.guess_type(path.name)[0] or "audio/mp4"}\r\n\r\n').encode() + path.read_bytes() + b"\r\n")
        return self.call("POST", "/api/jobs", raw=b"".join(parts) + f"--{b}--\r\n".encode(), ctype=f"multipart/form-data; boundary={b}")["id"]

    def wait(self, what, fn, timeout=1800):
        t0 = time.time()
        while time.time() - t0 < timeout:
            got = fn()
            if got:
                return got
            time.sleep(5)
        sys.exit(f"timeout waiting for {what}")

    def done(self, job):                       # transcribed AND speakers step finished
        def f():
            j = self.call("GET", f"/api/jobs/{job}")
            if j["status"] in ("failed", "error", "cancelled"):
                sys.exit(f"job {job} {j['status']}")
            return j["status"] == "done" and self.call("GET", f"/api/jobs/{job}/speakers") and j
        return self.wait(f"job {job}", f)

    def note_of(self, title):
        for n in self.call("GET", "/api/notes?limit=100")["items"]:
            if n["title"] == title:
                return n["id"]

    def note(self, nid):
        return self.call("GET", f"/api/notes/{nid}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    a = ap.parse_args()
    if os.environ.get("OWNERTEST_SEED") != "1" or a.url.rstrip("/") != "http://127.0.0.1:9300":
        sys.exit("refused: needs OWNERTEST_SEED=1 and --url http://127.0.0.1:9300 (the test copy; never the live app)")
    app = App("http://127.0.0.1:9300")
    if not SPEECH.exists():
        sys.exit(f"missing {SPEECH}")
    have = {j["filename"] for j in app.call("GET", "/api/jobs?limit=200")["items"]}
    title = lambda s, t: f"TEST {s} · {t}"
    app.call("PUT", "/api/textmodel", STANDIN)
    try:
        for auto in (True, False):
            app.call("PUT", "/api/settings", {"notes_auto_draft": auto})
            ids = {}
            for s, t, on in UPLOADS:
                if on is auto and f"{title(s, t)}.m4a" not in have:
                    ids[s] = app.upload(SPEECH, f"{title(s, t)}.m4a")
            for s, jid in ids.items():
                app.done(jid)
            for s, t, on in UPLOADS:
                if s in ids and on:             # the automatic draft finished (stand-in answers at once)
                    nid = app.wait("note", lambda: app.note_of(title(s, t)))
                    app.wait("draft", lambda: (app.note(nid).get("draft") or {}).get("status") in ("done", "error") or None)
    finally:
        app.call("PUT", "/api/settings", {"notes_auto_draft": True})
        app.call("PUT", "/api/textmodel", REAL)
    # states that need an edit / removal on top of the upload
    s7 = app.note_of(title("s7", UPLOADS[6][1]))
    n = app.note(s7)
    if not n["body"].strip():
        app.call("PATCH", f"/api/notes/{s7}", {"title": n["title"], "body": "My own notes from this call:\n- ask Khalid about the invoice\n",
                                               "base_updated_at": n["updated_at"]})
    s12 = title("s12", UPLOADS[8][1])
    nid = app.note_of(s12)
    if nid:                                    # the job stays in History, note-less, and the backfill never makes it a note
        jid = next(j["id"] for j in app.call("GET", "/api/jobs?limit=200")["items"] if j["filename"] == f"{s12}.m4a")
        app.call("DELETE", f"/api/notes/{nid}/jobs/{jid}")
    nine = "TEST s9 · podcast where you don't speak"
    if not app.note_of(nine):
        app.call("POST", "/api/notes", {"title": nine, "job_id": PODCAST_JOB})
    verify(app)


def verify(app):
    """Print each step's item and its state; exit 1 on a wrong state."""
    bad = []
    for s, t, on in UPLOADS:
        full = f"TEST {s} · {t}"
        nid = app.note_of(full)
        if nid is None:
            n, d = None, None
        else:
            n = app.note(nid)
            d = n.get("draft")
        state = {"note": nid, "ai_draft": n and n["ai_draft"], "draft": d and d["status"], "mode": d and d["mode"],
                 "counts": d and d["counts"], "body_chars": n and len(n["body"])}
        ok = {"s12": nid is None}.get(s, nid is not None and (bool(n["ai_draft"] and d and d["status"] == "done") if on else not (d and d["status"] == "done")))
        print(("OK  " if ok else "BAD ") + full, state)
        bad += [] if ok else [s]
    nine = app.note_of("TEST s9 · podcast where you don't speak")
    print("OK  " if nine else "BAD ", "s9 note", nine, app.note(nine).get("draft") if nine else None)
    print("past recordings preview:", app.call("GET", "/api/notes/draft-past"))
    print("text model:", {k: v for k, v in app.call("GET", "/api/textmodel").items() if k in ("source", "base_url", "model", "cloud_allowed", "ready")})
    if bad or not nine:
        sys.exit(1)


if __name__ == "__main__":
    main()
