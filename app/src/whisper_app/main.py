"""FastAPI app: /api (console), /v1 (OpenAI-compatible), /mcp (Streamable HTTP MCP), static web UI."""
import contextlib
import logging
import os

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from mcp.server.transport_security import TransportSecuritySettings
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import (__version__, api, api_keys_api, assistant_api, cleanup, dictate_api, dictate_remote, dictate_remote_api, dictation_tones_api, dictations_api, calendars_api, edits, gpu_share_api, host_api, imports, lm_proxy_api, meetings_api,
               connectors_api,
               notes_ai, notes_api, notes_chat, notes_export, notes_mac_api, openai_api, search_api, speakers_api, textmodel_api, tts_api, vocabulary_api, worker_dashboard, worker_setup,
               workers_api, wyoming_api)
from .auth import AccessAuthMiddleware, is_loopback
from .client_ip import ProxyTrust
from .config import Settings
from .events import ClientIdMiddleware
from .mcp_tools import LocalBackend, build_mcp
from .providers import ProviderClients
from .services import Services
from .speaker_engine import load_engine
from .worker_client import TranscriptionWorker
from .wyoming_listeners import is_loopback_host

log = logging.getLogger(__name__)

PLACEHOLDER = """<!doctype html><html lang="en"><meta charset="utf-8"><title>Whisper ASR</title>
<body style="font:15px/1.6 system-ui;max-width:640px;margin:60px auto;padding:0 20px">
<h1>Whisper ASR</h1><p>The API is running, but the web UI has not been built into this image yet
(<code>web/package.json</code> was missing at build time). Rebuild with <code>make up</code> once
<code>web/</code> exists, or use <code>make dev</code>.</p>
<ul><li><a href="/api/health">/api/health</a></li><li><a href="/docs">/docs</a> (OpenAPI)</li>
<li><code>/v1/audio/transcriptions</code> (OpenAI-compatible)</li><li><code>/mcp</code> (MCP, Streamable HTTP)</li></ul>
</body></html>"""

MCP_HOSTS = ["127.0.0.1:*", "localhost:*", "[::1]:*", "app:*", "host.docker.internal:*", "whisper-asr-app-1:*"]
MCP_ORIGINS = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]


def create_app(settings: Settings | None = None, worker: TranscriptionWorker | None = None,
               provider_clients: ProviderClients | None = None, start_background: bool = True,
               worker_transport=None, text_transport=None, tts_transport=None,
               tts_download_transport=None, lm_proxy_transport=None) -> FastAPI:
    settings = settings or Settings()
    # The container always listens on 0.0.0.0; APP_BIND is how the host publishes it (docker-compose.yml, .env).
    bind = (os.environ.get("APP_BIND") or "127.0.0.1").strip()
    if settings.auth_trust_loopback and not is_loopback(bind):
        log.warning("the app is published on %s with AUTH_TRUST_LOOPBACK on: anything reaching this container's "
                    "loopback (network_mode: host, or a process in the same network namespace) skips the access "
                    "password. Set AUTH_TRUST_LOOPBACK=0 there.", bind)
    wyoming_bind = (settings.wyoming_bind or "127.0.0.1").strip()
    if not is_loopback_host(wyoming_bind):              # strips brackets: WYOMING_BIND=[::1] is loopback
        # P10 MW2 (WYOMING-PLAN §5): Wyoming carries no password; the per-listener allowlist is the only gate.
        log.warning("Wyoming listeners are published on %s: anything on that network can reach ports %s. A listener "
                    "with an empty allowlist will not start unless 'allow any' is set for it. On a Mac (Docker "
                    "Desktop) a LAN caller arrives as Docker's gateway, so an allowlist cannot admit it by its "
                    "own address.",
                    wyoming_bind, settings.wyoming_ports)
    services = Services(settings, worker=worker, provider_clients=provider_clients, worker_transport=worker_transport,
                        text_transport=text_transport, tts_transport=tts_transport,
                        tts_download_transport=tts_download_transport, lm_proxy_transport=lm_proxy_transport,
                        speaker_engine=load_engine())   # None without the baked models: no_engine
    if not is_loopback_host(wyoming_bind) and services.lm_proxy.settings().enabled:
        # P10 MP: the proxy's port is published on the same bind; its API key is always required
        log.warning("The LM Studio proxy is published on %s:%s: its API key is required on every request, and an "
                    "empty allowlist keeps it off unless 'allow any' is set.", wyoming_bind,
                    services.lm_proxy.limits.port)
    mcp = build_mcp(LocalBackend(services))
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=MCP_HOSTS,
                                                     allowed_origins=MCP_ORIGINS))

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_background:
            await services.start()
        async with mcp.session_manager.run():
            yield
        await services.stop()

    app = FastAPI(title="Whisper ASR", version=__version__, lifespan=lifespan)
    app.state.services = services
    app.state.mcp = mcp
    # #50 S1: pairing codes and live progress for "set up a worker on another machine" (in memory, 30 min).
    app.state.worker_setup = worker_setup.WorkerSetupStore(services)
    app.include_router(worker_setup.build_router())  # /api/workers/setup, /api/worker/pair, install.sh
    app.include_router(workers_api.build_router())   # before /api/* catch-alls
    app.include_router(worker_dashboard.build_router())   # app-issued dashboard session (2026-10-27)
    app.include_router(host_api.build_router())
    app.state.dictate_pairings = dictate_remote.PairingStore(services)
    app.include_router(dictate_remote_api.build_console_router())   # item 6: /api/dictate/pairings, /api/tls (before /api/dictate)
    app.include_router(dictate_api.build_router())     # change 42i: /api/dictate (dictation setup card)
    app.include_router(dictation_tones_api.build_router())  # P8.1 item 2: /api/dictation/tones
    app.include_router(dictations_api.build_router())  # P8.1: /api/dictations (dictation history)
    app.include_router(calendars_api.build_router())   # P5 S3: /api/calendars, /api/calendar/events|now
    app.include_router(assistant_api.build_settings_router())  # P8.1 item 4: /api/dictation/assistant
    app.include_router(vocabulary_api.build_router())
    app.include_router(search_api.build_router())
    app.include_router(search_api.build_console_router())   # P3.8 S7: /api/index/* (the Search page's strip)
    app.include_router(imports.build_router())      # P3.8 S4: /api/link/resolve, /api/jobs/from-url
    app.include_router(textmodel_api.build_router())   # P3.8 S5: /api/textmodel
    app.include_router(gpu_share_api.build_router())   # GS-1: /api/gpu-share (Smart GPU sharing)
    app.include_router(wyoming_api.build_router())     # P10 MW2: /api/wyoming (Home Assistant listeners)
    app.include_router(lm_proxy_api.build_router())    # P10 MP: /api/lm-proxy (LM Studio conversation proxy)
    app.include_router(api_keys_api.build_router())    # API keys per client: /api/keys
    app.include_router(tts_api.build_router())         # stage MT: /api/tts (voice models, sample)
    for router in tts_api.build_speech_routers():      # stage MT: /v1/audio/speech (+ /openai/v1)
        app.include_router(router)
    app.include_router(cleanup.build_router())      # P3.8 S5: /api/jobs/{id}/cleanup
    app.include_router(notes_chat.build_router())    # P9 B3: /api/notes/chats (before /api/notes/{id})
    app.include_router(notes_ai.build_router())      # P9 B2a: /api/notes/{id}/summary (first: GET /notes/draft-past)
    app.include_router(notes_api.build_router())     # P9 B1: /api/notes, /api/consent
    app.include_router(connectors_api.build_router())  # P9.2: /api/connectors, /api/notes/{id}/send
    app.include_router(notes_export.build_router())  # P9 B4: /api/notes/{id}/export
    app.include_router(meetings_api.build_router())  # P5 S2: /api/jobs/{id}/meeting, /api/action-items
    app.include_router(speakers_api.build_router())  # P4 S1: /api/jobs/{id}/speakers, /api/people, /api/voices
    app.include_router(edits.build_router())        # P3.8 S6: /api/jobs/{id}/segments/{idx}, /api/jobs/{id}/edits
    app.include_router(api.build_router())
    for router in openai_api.build_routers():   # /v1 and /openai/v1 (Groq layout)
        app.include_router(router)
    for router in assistant_api.build_routers():   # P8.1 item 4: /v1/assistant (+ /openai/v1)
        app.include_router(router)
    for router in notes_mac_api.build_routers():   # P9 B5: /v1/notes/append (+ /openai/v1)
        app.include_router(router)
    for router in dictate_remote_api.build_routers():   # item 6: /v1/dictate/state, /v1/dictate/pair
        app.include_router(router)
    app.router.routes.extend(mcp_app.routes)  # POST/GET/DELETE /mcp
    # Optional access password (raw ASGI so SSE and audio streaming are never buffered).
    app.add_middleware(AccessAuthMiddleware, guard=services.auth,
                       trust_loopback=settings.auth_trust_loopback, keys=services.api_keys,
                       proxy=ProxyTrust(settings.trusted_proxy_ips))
    app.add_middleware(ClientIdMiddleware)      # #69: X-Client-Id -> the origin of a change event

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        msg = exc.detail if isinstance(exc.detail, str) else "error"
        if openai_api.is_openai_path(request.url.path):
            return openai_api.oai_error(exc.status_code, msg)
        return JSONResponse({"error": msg, "detail": msg}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errs = exc.errors()
        first = errs[0] if errs else {}
        msg = f"{'.'.join(str(x) for x in first.get('loc', [])[1:])}: {first.get('msg', 'invalid request')}"
        if request.url.path.endswith(("/text/cleanup", "/text/edit")):
            # GS-3 (review S6): the dictation clean-up keeps its own contract shape for every refusal
            return JSONResponse({"error": msg, "code": "bad_request", "detail": msg}, status_code=422)
        if openai_api.is_openai_path(request.url.path):
            return openai_api.oai_error(422, msg, ".".join(str(x) for x in first.get("loc", [])[1:]) or None)
        # #56n4 (QA): never echo what was sent — pydantic's `input` (and `ctx`, which can quote it) would repeat a
        # token, a key or a password from a body of the wrong shape. The location, message and type stay.
        safe = [{k: v for k, v in e.items() if k not in ("input", "ctx", "url")} for e in errs]
        return JSONResponse({"error": msg, "detail": jsonable_encoder(safe)}, status_code=422)

    static_root = os.path.realpath(settings.static_dir)
    index = os.path.join(static_root, "index.html")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.split("/", 1)[0] in ("api", "v1", "mcp", "openai"):
            return JSONResponse({"error": "not found", "detail": "not found"}, status_code=404)
        candidate = os.path.realpath(os.path.join(static_root, full_path))
        if full_path and candidate.startswith(static_root + os.sep) and os.path.isfile(candidate):
            cache = "public, max-age=31536000, immutable" if "/assets/" in candidate else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        if os.path.isfile(index):
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(PLACEHOLDER)

    return app


def app_factory() -> FastAPI:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return create_app()
