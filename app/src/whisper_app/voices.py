"""P4 Speakers S4: voice samples, "Find in past recordings" and voice clips (docs/API-CONTRACT.md "Speakers").

Vectors stay inside: every function returns counts, scores and ids, never a voiceprint or fingerprint. A match is a
suggestion only; applying it is the existing PATCH /jobs/{id}/speakers/{key} (the owner's click).
"""
import asyncio

import numpy as np

from . import speakers
from .audio import SAMPLE_RATE, DecodeError, _run, decode_to_pcm
from .db import SPEAKER_NAME_SQL
from .ids import now_iso, ulid
from .jobs import remove_file
from .speakers import SpeakerError

CLIP_SEC = 8.0
MAX_SAMPLE_SEC = 120      # a sample is decoded only this far in
MAX_MATCHES = 100


def need_consent(p) -> None:
    if p["consent_at"] is None:
        raise SpeakerError(409, "this person has not agreed to a voiceprint", "no_consent")


def need_engine(svc):
    if svc.speakers.engine is None:
        raise SpeakerError(409, "no voice engine is installed", "no_engine")
    return svc.speakers.engine


async def enrol_sample(svc, person_id: str, path: str) -> dict:
    """A voice sample on disk -> a voiceprint (source "sample"). The sample is never a job; `path` and its PCM
    are deleted here. 409 `no_consent` / `no_engine` / `too_short`; 422 `bad_audio`."""
    people = svc.people
    pcm_path = path + ".f32"
    gen = people.forget_gen
    try:
        engine = need_engine(svc)
        try:
            # shortcut: ffmpeg reads the sample with its default protocols, as job uploads do (no -protocol_whitelist); lock down for both if untrusted network callers appear
            await decode_to_pcm(path, pcm_path, MAX_SAMPLE_SEC)
        except DecodeError as e:
            raise SpeakerError(422, str(e), "bad_audio") from e
        emb = await svc.speakers._thread(lambda: engine.embed(np.fromfile(pcm_path, dtype="<f4")))
        if emb.speech_sec < speakers.MIN_ENROL_SEC:
            raise SpeakerError(409, f"under {speakers.MIN_ENROL_SEC:g} seconds of speech is too little", "too_short")
        vec = np.asarray(emb.vec, dtype="<f4")
        vec = (vec / (np.linalg.norm(vec) or 1.0)).astype("<f4")
        with svc.db.locked():          # consent may have been withdrawn while the audio was being embedded
            need_consent(people._row(person_id))
            if people.forget_gen != gen:        # Forget all voices ran meanwhile and wins
                raise SpeakerError(409, "all voices were forgotten while the sample was processed", "forgotten")
            svc.db.execute("INSERT INTO voiceprints(id, person_id, model, dim, vec, source, job_id, seconds, created_at)"
                           " VALUES(?,?,?,?,?,'sample',NULL,?,?)",
                           (ulid(), person_id, emb.model, emb.dim, vec.tobytes(), round(emb.speech_sec, 3), now_iso()))
        if people._row(person_id)["is_me"]:
            people.on_voice()
        return people.get(person_id)
    finally:
        remove_file(path)
        remove_file(pcm_path)


def find_matches(svc, person_id: str) -> list[dict]:
    """This person's voiceprints against every stored recording fingerprint (same model + dim), best first, at or
    above the match threshold, speakers already linked to this person left out. Suggestions only."""
    db = svc.db
    need_consent(svc.people._row(person_id))
    prints = db.all("SELECT model, dim, vec FROM voiceprints WHERE person_id=?", (person_id,))
    if not prints:
        raise SpeakerError(409, "this person has no voiceprint yet", "no_voiceprint")
    out = []
    for model, dim in {(v["model"], v["dim"]) for v in prints}:
        vp = np.stack([np.frombuffer(v["vec"], dtype="<f4") for v in prints if (v["model"], v["dim"]) == (model, dim)])
        rows = db.all("SELECT js.job_id, js.key, js.person_id, js.talk_sec, js.centroid, j.filename,"
                      f" {SPEAKER_NAME_SQL} AS name, p.name AS person_name"
                      " FROM job_speakers js JOIN jobs j ON j.id=js.job_id LEFT JOIN people p ON p.id=js.person_id"
                      " WHERE js.centroid IS NOT NULL AND js.model=? AND js.dim=?"
                      " AND (js.person_id IS NULL OR js.person_id<>?)", (model, dim, person_id))
        if not rows:
            continue
        cents = np.stack([speakers._unit(np.frombuffer(r["centroid"], dtype="<f4")) for r in rows])
        for r, score in zip(rows, (cents @ vp.T).max(axis=1)):
            if score >= speakers.VOICE_MATCH_THRESHOLD:
                out.append({"job_id": r["job_id"], "filename": r["filename"], "key": r["key"], "name": r["name"],
                            "talk_sec": r["talk_sec"], "score": round(float(score), 4),
                            "person": {"id": r["person_id"], "name": r["person_name"]} if r["person_id"] else None})
    return sorted(out, key=lambda m: -m["score"])[:MAX_MATCHES]


async def speaker_clip(svc, job_id: str, key: str) -> bytes:
    """An mp3 of the speaker's longest turn (at most 8 s) from the stored audio. 404 when there is none."""
    r = svc.store.row(job_id)
    t = svc.db.one('SELECT lane, start, "end" FROM speaker_turns WHERE job_id=? AND key=?'
                   ' ORDER BY "end"-start DESC LIMIT 1', (job_id, key))
    if r is None or t is None:
        raise SpeakerError(404, "speaker not found")
    if not svc.speakers._audio_ok(r):
        raise SpeakerError(404, "the audio of this recording is gone", "audio_gone")
    # a call's "others" lane is the right channel, "you" the left; a mono file is used as it is
    af = ({"others": "pan=mono|c0=c1", "you": "pan=mono|c0=c0"}.get(t["lane"], "anull")
          if (r["channels"] or 1) == 2 else "anull")
    code, out, _ = await _run("ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-ss", f"{t['start']:.3f}",
                              "-t", f"{min(t['end'] - t['start'], CLIP_SEC):.3f}", "-i", r["audio_path"], "-vn",
                              "-af", af, "-ar", str(SAMPLE_RATE), "-c:a", "libmp3lame", "-b:a", "48k", "-f", "mp3",
                              "pipe:1", timeout=60)
    if code != 0 or not out:
        raise SpeakerError(404, "could not cut a clip from this audio", "audio_gone")
    return out


async def voiceprint_clip(svc, person_id: str, voiceprint_id: str) -> bytes:
    """The clip a job-sourced voiceprint came from (found by its vector); 404 for a sample or when the audio is gone."""
    svc.people._row(person_id)
    v = svc.db.one("SELECT job_id, vec FROM voiceprints WHERE id=? AND person_id=?", (voiceprint_id, person_id))
    if v is None:
        raise SpeakerError(404, "voiceprint not found")
    s = (svc.db.one("SELECT key FROM job_speakers WHERE job_id=? AND centroid=?", (v["job_id"], v["vec"]))
         if v["job_id"] else None)
    if s is None:
        raise SpeakerError(404, "no source recording for this voiceprint", "no_source")
    return await speaker_clip(svc, v["job_id"], s["key"])
