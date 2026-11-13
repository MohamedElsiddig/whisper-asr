"""P4 Speakers S1 routes: a recording's speakers, people and voiceprints (docs/API-CONTRACT.md "Speakers").

Every write also refuses a cross-site browser request (`check_origin`, 403): voiceprints are biometric.
"""
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import voices
from .host_api import check_origin
from .speakers import MAX_NAME, SpeakerError
from .uploads import UploadError, receive_upload

MAX_SAMPLE_MB = 50              # a voice sample is seconds long


def _clip(mp3: bytes) -> Response:
    return Response(mp3, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


def _svc(request: Request):
    return request.app.state.services


def _err(e: SpeakerError) -> JSONResponse:
    body = {"error": str(e), "detail": str(e)}
    if e.code:
        body["code"] = e.code
    return JSONResponse(body, status_code=e.status)


def _origin_guard(request: Request) -> None:
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        check_origin(request)


class RunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    num: int | None = None
    min: int | None = None
    max: int | None = None
    mic_multi: StrictBool | None = None


class SpeakerPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str | None = Field(None, max_length=MAX_NAME * 2)
    person_id: str | None = Field(None, max_length=64)
    person_name: str | None = Field(None, max_length=MAX_NAME * 2)


class MergeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_: list[str] = Field(..., alias="from", max_length=64)
    into: str = Field(..., max_length=64)


class LineSpeaker(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str | None = Field(..., max_length=64)


class PersonCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., max_length=MAX_NAME * 2)
    is_me: StrictBool = False


class PersonPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, max_length=MAX_NAME * 2)
    is_me: StrictBool | None = None
    recognise: StrictBool | None = None
    recognise_ha: StrictBool | None = None
    consent: StrictBool | None = None


class EnrolBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str = Field(..., max_length=64)
    key: str = Field(..., max_length=64)


class ForgetBody(BaseModel):
    """Only the JSON literal `true` confirms (as Clear all history does)."""
    model_config = ConfigDict(extra="forbid")
    confirm: StrictBool = False


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api", dependencies=[Depends(_origin_guard)])

    # ---------------- a recording's speakers
    @r.get("/jobs/{job_id}/speakers")
    async def list_speakers(request: Request, job_id: str):
        svc = _svc(request)
        if svc.store.row(job_id) is None:
            return _err(SpeakerError(404, "job not found"))
        return svc.speakers.listing(job_id)

    @r.post("/jobs/{job_id}/speakers/run", status_code=202)
    async def run_speakers(request: Request, job_id: str, body: RunBody | None = None):
        try:
            return JSONResponse(_svc(request).speakers.request_run(
                job_id, body.model_dump(exclude_none=True) if body else None), status_code=202)
        except SpeakerError as e:
            return _err(e)

    @r.post("/jobs/{job_id}/speakers/merge")
    async def merge_speakers(request: Request, job_id: str, body: MergeBody):
        try:
            return await _svc(request).speakers.merge(job_id, body.from_, body.into)
        except SpeakerError as e:
            return _err(e)

    @r.patch("/jobs/{job_id}/speakers/{key}")
    async def patch_speaker(request: Request, job_id: str, key: str, body: SpeakerPatch):
        svc = _svc(request)
        try:
            return await svc.speakers.patch_speaker(job_id, key, body.model_dump(exclude_unset=True), svc.people)
        except SpeakerError as e:
            return _err(e)

    @r.post("/jobs/{job_id}/speakers/{key}/suggestion/{action}")
    async def answer_suggestion(request: Request, job_id: str, key: str, action: Literal["accept", "dismiss"]):
        sp = _svc(request).speakers
        try:
            return await sp.accept_suggestion(job_id, key) if action == "accept" else sp.dismiss_suggestion(job_id, key)
        except SpeakerError as e:
            return _err(e)

    @r.patch("/jobs/{job_id}/segments/{idx}/speaker")
    async def reassign_line(request: Request, job_id: str, idx: int, body: LineSpeaker):
        try:
            return await _svc(request).speakers.reassign(job_id, idx, body.key)
        except SpeakerError as e:
            return _err(e)

    # ---------------- people and voices
    @r.get("/people")
    async def list_people(request: Request):
        return _svc(request).people.listing()

    @r.post("/people", status_code=201)
    async def create_person(request: Request, body: PersonCreate):
        try:
            return JSONResponse(_svc(request).people.create(body.name, body.is_me), status_code=201)
        except SpeakerError as e:
            return _err(e)

    @r.patch("/people/{person_id}")
    async def patch_person(request: Request, person_id: str, body: PersonPatch):
        try:
            return await _svc(request).people.update(person_id, body.model_dump(exclude_unset=True))
        except SpeakerError as e:
            return _err(e)

    @r.delete("/people/{person_id}", status_code=204)
    async def delete_person(request: Request, person_id: str):
        try:
            await _svc(request).people.delete(person_id)
        except SpeakerError as e:
            return _err(e)
        return Response(status_code=204)

    @r.post("/people/{person_id}/voiceprints", status_code=201)
    async def enrol(request: Request, person_id: str, body: EnrolBody):
        try:
            return JSONResponse(_svc(request).people.enrol(person_id, body.job_id, body.key), status_code=201)
        except SpeakerError as e:
            return _err(e)

    @r.delete("/people/{person_id}/voiceprints/{voiceprint_id}", status_code=204)
    async def delete_voiceprint(request: Request, person_id: str, voiceprint_id: str):
        try:
            _svc(request).people.delete_voiceprint(person_id, voiceprint_id)
        except SpeakerError as e:
            return _err(e)
        return Response(status_code=204)

    @r.post("/people/{person_id}/voiceprints/sample", status_code=201)
    async def enrol_sample(request: Request, person_id: str):
        """multipart `file`: a voice sample (>= 10 s of speech). Never stored as a job; the audio is deleted."""
        svc = _svc(request)
        try:
            voices.need_consent(svc.people._row(person_id))          # refuse before streaming the upload
            voices.need_engine(svc)
            try:
                up = await receive_upload(request, svc.tmp, MAX_SAMPLE_MB << 20)
            except UploadError as e:
                raise SpeakerError(e.status, str(e)) from e
            if up.path is None:
                raise SpeakerError(422, "send the sample as a multipart `file`")
            return JSONResponse(await voices.enrol_sample(svc, person_id, up.path), status_code=201)
        except SpeakerError as e:
            return _err(e)

    @r.post("/people/{person_id}/match")
    async def match_person(request: Request, person_id: str):
        """Suggestions only: nothing is renamed. Apply one with PATCH /jobs/{id}/speakers/{key}."""
        try:
            return {"matches": await asyncio.to_thread(voices.find_matches, _svc(request), person_id)}
        except SpeakerError as e:
            return _err(e)

    @r.get("/jobs/{job_id}/speakers/{key}/clip")
    async def speaker_clip(request: Request, job_id: str, key: str):
        try:
            return _clip(await voices.speaker_clip(_svc(request), job_id, key))
        except SpeakerError as e:
            return _err(e)

    @r.get("/people/{person_id}/voiceprints/{voiceprint_id}/clip")
    async def voiceprint_clip(request: Request, person_id: str, voiceprint_id: str):
        try:
            return _clip(await voices.voiceprint_clip(_svc(request), person_id, voiceprint_id))
        except SpeakerError as e:
            return _err(e)

    @r.post("/voices/forget")
    async def forget_voices(request: Request, body: ForgetBody):
        if not body.confirm:
            return JSONResponse({"error": "send {\"confirm\": true} to forget all voices",
                                 "detail": "send {\"confirm\": true} to forget all voices"}, status_code=400)
        return _svc(request).people.forget()

    return r
