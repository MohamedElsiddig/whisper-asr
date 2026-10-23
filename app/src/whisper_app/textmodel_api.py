"""P3.8 S5: the text model card (/api/textmodel, docs/API-CONTRACT.md).

Saves on change (no Save button): a `PUT` stores the choice and answers with the same state the `GET` does.
Detection is **on demand only** — `GET /api/textmodel/models?source=` and `POST /api/textmodel/test` are the
only routes that can reach LM Studio/Ollama/a provider; opening the Wording tab (`GET /api/textmodel`) never
does, and a test is the only call that costs anything.
"""
from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .services import Services
from .text_models import MAX_BASE_URL_CHARS, MAX_MODEL_CHARS, TextModelError


class TextModelPatch(BaseModel):
    """Partial: only what the card changed. `provider_id: ""` clears the chosen cloud provider."""
    source: str | None = None
    base_url: str | None = Field(None, max_length=MAX_BASE_URL_CHARS)
    model: str | None = Field(None, max_length=MAX_MODEL_CHARS)
    provider_id: str | None = Field(None, max_length=64)
    cloud_allowed: bool | None = None
    cleanup_auto: bool | None = None


class TextModelTest(BaseModel):
    """`confirm_cloud` is the per-action confirm (D3) for a cloud test: it costs money and leaves the machine."""
    confirm_cloud: bool = False


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/textmodel")

    @r.get("")
    async def get_text_model(request: Request):
        """The saved choice, whether it can work, and the four sources. No request is made to any model."""
        return _svc(request).text_models.state()

    @r.put("")
    async def put_text_model(request: Request, body: TextModelPatch):
        try:
            return _svc(request).text_models.update(body.model_dump(exclude_unset=True))
        except TextModelError as e:
            return _err(e.status, str(e))

    @r.get("/models")
    async def text_model_models(request: Request, source: str = Query(..., max_length=32), refresh: int = 0):
        """Detect one source and list its models (LM Studio/Ollama: a GET to their /models, cached 60 s; the
        built-in: the default worker's last /health; cloud: the provider's model list, which needs its key)."""
        try:
            return await _svc(request).text_models.probe(source, refresh=bool(refresh))
        except TextModelError as e:
            return _err(e.status, str(e))

    @r.post("/test")
    async def test_text_model(request: Request, body: TextModelTest | None = None):
        """One tiny call to the configured source. `{ok, source, model, sec, error}` — a failure is a result
        here (the card shows it), not an HTTP error, except when the source is not allowed at all (cloud off, or
        no `confirm_cloud` for a cloud test: it is billed and leaves the machine)."""
        try:
            return await _svc(request).text_models.test(confirm_cloud=bool(body and body.confirm_cloud))
        except TextModelError as e:
            return _err(e.status, str(e))

    return r
