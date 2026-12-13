"""P3.8 S5 + #44 stage 3: the text model card (/api/textmodel, docs/API-CONTRACT.md).

Saves on change (no Save button): a `PUT` stores the choice and answers with the same state the `GET` does.
Detection is **on demand only** — `GET /api/textmodel/models?source=` and `POST /api/textmodel/test` are the
only routes that can reach LM Studio/Ollama/a provider; opening the Wording tab (`GET /api/textmodel`) never
does, and a test is the only call that costs anything.

The **built-in** (#44) is the worker's: `GET`'s `builtin` object forwards the default worker's `/health`
`text_model` block (band, figures, models, context). The four `/builtin/*` routes are the only ones that ask
the worker to download, unload or delete — each answers with the post-action state, and the worker's own
status and numbers are passed through (409 busy/downloading, 507 VRAM, 404 absent).

#49 adds three routes for a custom GGUF from Hugging Face (`/custom/inspect`, `/custom/model` and
`/custom/model` DELETE). They are pure passthroughs: the worker parses the repository, reads the licence and
the GGUF header, enforces the caps and verifies the checksum, and the app forwards its payload, its status,
its sentence and its `code`.
"""
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt

from .client_ip import request_client_ip
from .host_api import check_origin
from .services import Services
from .text_models import (CUSTOM_FILE_CHARS, CUSTOM_REPO_CHARS, CUSTOM_REVISION_CHARS, MAX_BASE_URL_CHARS,
                          MAX_MODEL_CHARS, MODEL_KEY_CHARS, TextModelError)


class TextModelPatch(BaseModel):
    """Partial: only what the card changed. `provider_id: ""` clears the chosen cloud provider.

    #44/#47: `builtin_model` is any key the worker's registry publishes (`3.5-2b`, `3.8-9b`, ... — or an
    older `3b`/`7b`, which the service migrates) or `null` (null = the worker's default);
    `unload_whisper` `true|false|null` (null = the band's default) and `builtin_n_ctx` a context in
    8192..65536 (snapped to a 256-token step) or `null`. Nulls clear a setting.

    #49: a custom model's key is its own id (`custom-<slug>-<sha8>`, ~34 characters), so the bound is 64 —
    the old 32 refused every custom row before the service ever saw it."""
    source: str | None = None
    base_url: str | None = Field(None, max_length=MAX_BASE_URL_CHARS)
    model: str | None = Field(None, max_length=MAX_MODEL_CHARS)
    provider_id: str | None = Field(None, max_length=64)
    cloud_allowed: bool | None = None
    cleanup_auto: bool | None = None
    # "Translate with": engine text|whisper, source same|lmstudio|ollama|cloud (+ model); the service validates (422)
    translate_engine: str | None = Field(None, max_length=16)
    translate_source: str | None = Field(None, max_length=16)
    translate_model: str | None = Field(None, max_length=MAX_MODEL_CHARS)
    builtin_model: str | None = Field(None, max_length=MODEL_KEY_CHARS)
    # Strict: `"no"` is not `false` at this boundary — the worker switch must be a real boolean.
    unload_whisper: StrictBool | None = None
    builtin_n_ctx: StrictInt | None = None
    # #56n4: write-only. `""`/null clears it. Typed `Any` and unbounded on purpose: any shape reaches the service,
    # whose `_check_token` refuses it with a fixed sentence — a pydantic 422 would carry the value back.
    lmstudio_token: Any = None
    # A64: a partial `{task: level}`; typed `Any` for the same reason (the service's fixed 422 sentence, no echo).
    thinking: Any = None


class TokenCheck(BaseModel):
    """`POST /api/textmodel/lmstudio-token/check`: typed `Any` like `lmstudio_token`, so a malformed token reaches
    `_check_token` (a fixed sentence) instead of a pydantic 422 that would carry the value back."""
    token: Any = None


class TextModelTest(BaseModel):
    """`confirm_cloud` is the per-action confirm (D3) for a cloud test: it costs money and leaves the machine.
    `source` tests that panel without saving it (the card's Test button is per source; #44). `model` (and
    `provider_id` for the cloud) test one pick of the shared picker for one call, without saving it (#46c)."""
    confirm_cloud: bool = False
    source: str | None = Field(None, max_length=16)
    model: str | None = Field(None, max_length=MAX_MODEL_CHARS)
    provider_id: str | None = Field(None, max_length=64)


class BuiltinDownload(BaseModel):
    """`model` is one of the worker's registry keys (`3.5-2b`, `3.8-9b`, ...) or a custom model's id; absent =
    the saved choice (or the worker's default)."""
    model: str | None = Field(None, max_length=MODEL_KEY_CHARS)


class CustomInspect(BaseModel):
    """#49, step 2: which repository. `repo` is an id (`owner/name`) or a `huggingface.co` URL — the worker
    normalises it and pins a `/tree/<rev>`; the app only bounds the length. `source` is `hf` (the only source
    in v1); `revision` pins one branch/tag/sha instead of the repo's `main`."""
    source: str | None = Field(None, max_length=32)
    repo: str = Field(..., max_length=CUSTOM_REPO_CHARS)
    revision: str | None = Field(None, max_length=CUSTOM_REVISION_CHARS)


class CustomAdd(BaseModel):
    """#49, step 4: add the chosen file and start its download. `licence_ack` is the required tick — a real
    boolean, never `"yes"`; the licence, caps, architecture and checksum refusals are the worker's own."""
    source: str | None = Field(None, max_length=32)
    repo: str = Field(..., max_length=CUSTOM_REPO_CHARS)
    file: str = Field(..., max_length=CUSTOM_FILE_CHARS)
    revision: str | None = Field(None, max_length=CUSTOM_REVISION_CHARS)
    licence_ack: StrictBool = False


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str, payload: dict | None = None) -> JSONResponse:
    """An error the card renders: the message under both keys the API has used, plus the worker's numbers
    (#44d: a 507 carries `need_mb`/`free_mb`/`holders` so the red block can name them)."""
    body = {**(payload or {}), "error": message, "detail": message}
    return JSONResponse(body, status_code=status)


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/textmodel")

    @r.get("")
    async def get_text_model(request: Request):
        """The saved choice, whether it can work, the four sources and the built-in block. No request is made
        to any model: the built-in comes from the default worker's last /health."""
        return _svc(request).text_models.state()

    @r.put("")
    async def put_text_model(request: Request, body: TextModelPatch):
        """Save on change. `builtin_n_ctx` is pushed to the worker first (#44f), so a refusal (409 busy, 507)
        leaves nothing saved; an unreachable worker still saves it and the state says `context_pending`."""
        try:
            return await _svc(request).text_models.save(body.model_dump(exclude_unset=True))
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    @r.get("/models")
    async def text_model_models(request: Request, source: str = Query(..., max_length=32), refresh: int = 0):
        """Detect one source and list its models (LM Studio/Ollama: a GET to their /models, cached 60 s; the
        built-in: the default worker's last /health; cloud: the provider's model list, which needs its key)."""
        try:
            return await _svc(request).text_models.probe(source, refresh=bool(refresh))
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    @r.post("/lmstudio-token/check")
    async def check_lmstudio_token(request: Request, body: TokenCheck):
        """A65: the LM Studio token being typed, checked against the saved LM Studio URL (free, local, nothing
        saved). 10 per minute per client, then 429. 422 for a malformed token (never echoed)."""
        check_origin(request)
        try:
            _svc(request).text_models._check_token(body.token)        # a malformed token is a 422 and costs no check
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)
        if not _svc(request).docs.clients.check_limiter.allow("lms:" + request_client_ip(request)):
            return _err(429, "too many token checks — wait a minute")
        try:
            return await _svc(request).text_models.check_lmstudio_token(body.token)
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    @r.post("/test")
    async def test_text_model(request: Request, body: TextModelTest | None = None):
        """One tiny call to the configured source (`{source}` = that panel, without saving it; `{source, model,
        provider_id}` = one picker row, #46c). `{ok, source, model, sec, error}` — a failure is a result here
        (the card shows it), not an HTTP error, except when the source is not allowed at all (cloud off, or no
        `confirm_cloud` for a cloud test: it is billed and leaves the machine) or the request is invalid (422)."""
        body = body or TextModelTest()
        try:
            return await _svc(request).text_models.test(
                confirm_cloud=bool(body.confirm_cloud), source=body.source, model=body.model,
                provider_id=body.provider_id)
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    # --- the built-in's worker routes (#44 stage 3): each answers with the post-action state ---
    @r.post("/builtin/download")
    async def builtin_download(request: Request, body: BuiltinDownload | None = None):
        """Start (or report) the GGUF download. 202 with the state whether it started or was already installed
        (the state's `download.status` says which); 409 busy/downloading, 422 an unknown model."""
        try:
            state = await _svc(request).text_models.builtin_action(
                "download", (body.model if body else None))
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)
        return JSONResponse(state, status_code=202)

    @r.post("/builtin/download/cancel")
    async def builtin_download_cancel(request: Request):
        """Stop a running download; 409 when nothing is running (the worker's own code)."""
        try:
            return await _svc(request).text_models.builtin_action("cancel")
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    @r.post("/builtin/unload")
    async def builtin_unload(request: Request):
        """Release the GGUF and its VRAM (idempotent on the worker); 409 when the GPU stays busy."""
        try:
            return await _svc(request).text_models.builtin_action("unload")
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    @r.delete("/builtin/model")
    async def builtin_delete(request: Request, model: str | None = Query(None, max_length=MODEL_KEY_CHARS)):
        """Delete an installed GGUF (the saved choice unless `?model=<registry key>`). 409 while it is loaded
        or downloading, 404 when it is not there — the worker's code, passed through."""
        try:
            return await _svc(request).text_models.builtin_action("delete", model)
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    # --- #49: custom GGUF models from Hugging Face (the worker fetches, verifies and stores them) ---
    @r.post("/custom/inspect")
    async def custom_inspect(request: Request, body: CustomInspect):
        """Resolve a repository and list its single-file GGUFs — nothing is downloaded (49b).

        The worker's own payload is forwarded (`repo`, `repo_url`, the pinned `revision`, `licence`, `files`
        with each one's `blocked_reason`, `disk`, `warnings`). 422/404/409/502 carry its sentence; a 409
        `Custom models need a worker update …` means the worker has no `/text/custom` routes yet."""
        try:
            return await _svc(request).text_models.custom_inspect(
                repo=body.repo, revision=body.revision, source=body.source)
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    @r.post("/custom/model")
    async def custom_add(request: Request, body: CustomAdd):
        """Add the chosen file and start its download (49c/49d/49f).

        **202** with the post-action state when the worker really started a download; **200** with the same
        state when the entry already existed, another download is running, or the worker remembers refusing
        one for it — the worker's own `warning` sentence is then in `builtin.custom.warning` (e.g. `Wait for
        the download to finish.`). It never changes the saved model (49/Q3). A missing licence tick, a cap,
        an unsupported architecture or a file that moved is 422/409 with the worker's sentence."""
        try:
            status, state = await _svc(request).text_models.custom_add(
                repo=body.repo, file=body.file, revision=body.revision,
                licence_ack=body.licence_ack, source=body.source)
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)
        return JSONResponse(state, status_code=status)

    @r.delete("/custom/model")
    async def custom_delete(request: Request, model: str = Query(..., max_length=MODEL_KEY_CHARS)):
        """`Remove from list` (49e): drop the entry, never the file (`DELETE /builtin/model` does that). The
        worker refuses 409 while the model is in memory, downloading, or still on disk."""
        try:
            return await _svc(request).text_models.custom_remove(model)
        except TextModelError as e:
            return _err(e.status, str(e), e.payload)

    return r
