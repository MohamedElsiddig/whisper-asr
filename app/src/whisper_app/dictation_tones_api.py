"""P8.1 item 2: the tone-per-app settings routes (docs/API-CONTRACT.md "P8.1 — Tone per app").

  GET  /api/dictation/tones          {settings, builtin, seen}
  PUT  /api/dictation/tones          a full ToneSettings → the same shape as GET (422 bad_request, 403 cross_origin)
  POST /api/dictation/tones/resolve  {app_id?, site?, category?} → {style, tone}   (no model call)

Console routes (the access password); no `/v1` route: the clients never read the rules. A save writes the
`dictation_tone` setting, which tells every open console through the `settings` change topic.
"""
import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import dictation_tones as tones
from .dictations import MAX_APP_ID
from .host_api import check_origin

NO_STORE = {"Cache-Control": "no-store"}


def _err(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message, "code": code}, status_code=status, headers=NO_STORE)


async def _object(request: Request) -> dict:
    try:
        body = json.loads(await request.body() or b"{}")
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise tones.ToneError("the body must be a JSON object")
    return body


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/dictation/tones")

    @r.get("")
    async def get_tones(request: Request):
        return JSONResponse(tones.view(request.app.state.services.db), headers=NO_STORE)

    @r.put("")
    async def put_tones(request: Request):
        svc = request.app.state.services
        try:
            check_origin(request)
        except Exception:                                    # HTTPException 403 from the cross-site check
            return _err(403, "cross_origin", "cross-origin request refused")
        try:
            settings = tones.validate(await _object(request))
        except tones.ToneError as e:
            return _err(422, "bad_request", str(e))
        tones.save(svc.db, settings)
        return JSONResponse(tones.view(svc.db), headers=NO_STORE)

    @r.post("/resolve")
    async def resolve(request: Request):
        svc = request.app.state.services
        try:
            body = await _object(request)
            if set(body) - {"app_id", "site", "category"}:
                raise tones.ToneError("only app_id, site and category are accepted")
            app_id, site = body.get("app_id"), body.get("site")
            if app_id is not None and (not isinstance(app_id, str) or len(app_id) > MAX_APP_ID):
                raise tones.ToneError(f"app_id must be a string of at most {MAX_APP_ID} characters")
            if site is not None and (not isinstance(site, str) or site not in tones.BUILTIN_SITES):
                raise tones.ToneError(f"site must be one of: {', '.join(tones.BUILTIN_SITES)}")
            category = body.get("category")
            if category is not None and not isinstance(category, str):
                raise tones.ToneError("category must be a string")
        except tones.ToneError as e:
            return _err(422, "bad_request", str(e))
        style, tone = tones.resolve(tones.load(svc.db), app_id or None, site, category)
        return JSONResponse({"style": style, "tone": tone}, headers=NO_STORE)

    return r
