"""P4 Speakers S1: the people the owner names, and their voiceprints (docs/plans/P4-SPEAKERS-PLAN.md 4.4).

Voiceprints are biometric: opt-in per person (a "this person agreed" consent, or "me"), local only, never
returned by any API (the views carry counts, seconds and dates, never a vector), deletable one by one, per person
or all at once (`forget`). Nobody is enrolled automatically. "Clear all history" deletes the per-recording
fingerprints with their recordings (ON DELETE CASCADE) and keeps people and voiceprints; Forget all voices is its
own action.
"""
import asyncio
import logging

from .ids import now_iso, ulid
from .speakers import MIN_ENROL_SEC, SpeakerError, clean_name

log = logging.getLogger(__name__)


class PeopleService:
    def __init__(self, db, search):
        """`search` = SearchIndex: a rename or delete changes display names, so the person's recordings are
        re-indexed."""
        self.db, self.search = db, search
        self.on_voice = lambda: None   # set by Services: the owner's voice changed (NotesAi.voice_changed)
        self.forget_gen = 0        # bumped by forget(): a speakers step that started earlier drops its fingerprints

    # --- reading ---
    def exists(self, person_id: str) -> bool:
        return self.db.one("SELECT 1 FROM people WHERE id=?", (person_id,)) is not None

    def _row(self, person_id: str):
        r = self.db.one("SELECT * FROM people WHERE id=?", (person_id,))
        if r is None:
            raise SpeakerError(404, "person not found")
        return r

    def listing(self) -> list[dict]:
        prints: dict[str, list] = {}
        for v in self.db.all("SELECT id, person_id, seconds, source, job_id, created_at FROM voiceprints"
                             " ORDER BY created_at"):
            prints.setdefault(v["person_id"], []).append(
                {"id": v["id"], "seconds": v["seconds"], "source": v["source"], "job_id": v["job_id"],
                 "created_at": v["created_at"]})
        recs = {r["person_id"]: r["n"] for r in self.db.all(
            "SELECT person_id, COUNT(DISTINCT job_id) AS n FROM job_speakers WHERE person_id IS NOT NULL"
            " GROUP BY person_id")}
        return [self._view(r, prints.get(r["id"], []), recs.get(r["id"], 0))
                for r in self.db.all("SELECT * FROM people ORDER BY name_key")]

    @staticmethod
    def _view(r, prints: list, recordings: int) -> dict:
        return {"id": r["id"], "name": r["name"], "is_me": bool(r["is_me"]), "recognise": bool(r["recognise"]),
                "recognise_ha": bool(r["recognise_ha"]), "consent_at": r["consent_at"], "voiceprints": prints,
                "recordings": recordings}

    def get(self, person_id: str) -> dict:
        self._row(person_id)
        return next(p for p in self.listing() if p["id"] == person_id)

    # --- writing ---
    def create(self, name, is_me: bool = False) -> dict:
        name = clean_name(name)
        if self._by_key(name) is not None:
            raise SpeakerError(409, "a person with this name already exists", "name_exists")
        return self.get(self._insert(name, is_me))

    def _by_key(self, name: str):
        return self.db.one("SELECT id FROM people WHERE name_key=?", (name.casefold(),))

    def _insert(self, name: str, is_me: bool = False) -> str:
        pid, at = ulid(), now_iso()
        stmts = [("UPDATE people SET is_me=0 WHERE is_me=1", ())] if is_me else []
        stmts.append(("INSERT INTO people(id, name, name_key, is_me, consent_at, created_at, updated_at)"
                      " VALUES(?,?,?,?,?,?,?)", (pid, name, name.casefold(), int(is_me), at if is_me else None, at, at)))
        self.db.transaction(stmts)
        return pid

    def find_or_create(self, name: str) -> str:
        """A typed new name makes a person without a voice (design 78-2)."""
        r = self._by_key(name)
        return r["id"] if r else self._insert(name)

    async def update(self, person_id: str, changes: dict) -> dict:
        """`name`, `is_me`, `recognise`, `recognise_ha`, `consent` (true = this person agreed; false withdraws it
        and switches recognition off). Recognition needs consent (409 `no_consent`)."""
        r = self._row(person_id)
        sets: dict = {}
        consent = r["consent_at"]
        if "consent" in changes:
            consent = (consent or now_iso()) if changes["consent"] else None
            sets["consent_at"] = consent
            if consent is None:
                sets.update(recognise=0, recognise_ha=0)
        if "name" in changes:
            name = clean_name(changes["name"])
            other = self._by_key(name)
            if other is not None and other["id"] != person_id:
                raise SpeakerError(409, "a person with this name already exists", "name_exists")
            sets.update(name=name, name_key=name.casefold())
        # shortcut: `recognise_ha` is stored and consent-gated only; Home Assistant matching is S6 (owner's choice)
        for k in ("recognise", "recognise_ha"):
            if changes.get(k):
                if consent is None and not (r["is_me"] or changes.get("is_me")):
                    raise SpeakerError(409, "this person has not agreed to be recognised", "no_consent")
                sets[k] = 1
            elif k in changes:
                sets[k] = 0
        stmts = []
        if "is_me" in changes and changes["is_me"] and not r["is_me"]:
            stmts.append(("UPDATE people SET is_me=0 WHERE is_me=1", ()))      # handover in one transaction
            sets["is_me"] = 1
            sets.setdefault("consent_at", consent or now_iso())       # "me" is my own consent
        elif "is_me" in changes and not changes["is_me"]:
            sets["is_me"] = 0
        if sets:
            sets["updated_at"] = now_iso()
            stmts.append((f"UPDATE people SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?",
                          (*sets.values(), person_id)))
            if "consent" in changes and consent is None:
                # a voiceprint exists only with consent (plan 4.4, design 78-3): withdrawing deletes them, atomically
                stmts.append(("DELETE FROM voiceprints WHERE person_id=?", (person_id,)))
            self.db.transaction(stmts)
            if "consent" in changes and consent is None:
                self._scrub()
        if "name" in sets:
            await self._reindex(person_id)
        if sets.get("is_me"):
            self.on_voice()
        return self.get(person_id)

    async def delete(self, person_id: str) -> None:
        """The person and their voiceprints go (CASCADE); recordings fall back to the rename or "Speaker N"."""
        self._row(person_id)
        jobs = self._jobs_of(person_id)
        self.db.execute("DELETE FROM people WHERE id=?", (person_id,))
        self._scrub()
        await self._reindex(person_id, jobs)

    def _scrub(self) -> None:
        """Biometric rows were deleted: fold the WAL into the file and empty it, so no copy of a vector lingers
        there (secure_delete is on for the freed pages)."""
        self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def _jobs_of(self, person_id: str) -> list[str]:
        return [r["job_id"] for r in self.db.all(
            "SELECT DISTINCT job_id FROM job_speakers WHERE person_id=?", (person_id,))]

    async def _reindex(self, person_id: str, jobs: list[str] | None = None) -> None:
        for job_id in self._jobs_of(person_id) if jobs is None else jobs:
            try:
                await asyncio.to_thread(self.search.index_job, job_id)
            except Exception:                                  # noqa: BLE001 - the rename is saved; search catches up
                log.exception("people: re-indexing %s failed", job_id)

    # --- voiceprints ---
    def enrol(self, person_id: str, job_id: str, key: str) -> dict:
        """Remember a speaker's voice from a recording: 404, 409 `no_consent` / `no_voice` / `too_short`."""
        p = self._row(person_id)
        sp = self.db.one("SELECT centroid, model, dim, talk_sec FROM job_speakers WHERE job_id=? AND key=?",
                         (job_id, key))
        if sp is None:
            raise SpeakerError(404, "speaker not found")
        if p["consent_at"] is None:
            raise SpeakerError(409, "this person has not agreed to a voiceprint", "no_consent")
        if sp["centroid"] is None:
            raise SpeakerError(409, "this speaker has no voice data (it was forgotten or never measured)", "no_voice")
        if sp["talk_sec"] < MIN_ENROL_SEC:
            raise SpeakerError(409, f"under {MIN_ENROL_SEC:g} seconds of speech is too little", "too_short")
        if self.db.one("SELECT 1 FROM voiceprints WHERE person_id=? AND job_id=? AND vec=?",
                       (person_id, job_id, sp["centroid"])):
            raise SpeakerError(409, "this voice is already remembered for this person", "already_enrolled")
        self.db.execute("INSERT INTO voiceprints(id, person_id, model, dim, vec, source, job_id, seconds, created_at)"
                        " VALUES(?,?,?,?,?,'job',?,?,?)",
                        (ulid(), person_id, sp["model"], sp["dim"], sp["centroid"], job_id, sp["talk_sec"], now_iso()))
        if p["is_me"]:
            self.on_voice()
        return self.get(person_id)

    def delete_voiceprint(self, person_id: str, voiceprint_id: str) -> None:
        self._row(person_id)
        if self.db.execute("DELETE FROM voiceprints WHERE id=? AND person_id=?", (voiceprint_id, person_id)).rowcount == 0:
            raise SpeakerError(404, "voiceprint not found")
        self._scrub()

    def forget(self) -> dict:
        """Forget all voices: every voiceprint and every per-recording fingerprint. Names stay on recordings."""
        with self.db.locked():
            self.forget_gen += 1                  # a step already running drops its fingerprints (SpeakerService._apply)
            prints = self.db.execute("DELETE FROM voiceprints").rowcount
            cents = self.db.execute("UPDATE job_speakers SET centroid=NULL, model=NULL, dim=NULL"
                                    " WHERE centroid IS NOT NULL").rowcount
        self._scrub()
        log.info("people: forgot all voices (%d voiceprint(s), %d fingerprint(s))", prints, cents)
        return {"voiceprints": prints, "centroids": cents}
