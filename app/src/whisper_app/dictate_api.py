"""change 42i (P8 · dictation setup card): /api/dictate — one click installs the native dictation app.

Linux: worker/dictate-install.sh (the GTK tray app). macOS (P8 G2-S1): worker/dictate-install-mac.sh (Whisper
Dictate.app in ~/Applications, Launch at login = a LaunchAgent), its own step lists (host.py MAC_STEPS), the Mac
chord rules (`mac_chord_refusal`, the #59 single keys) and `permissions` / `toolchain` / `launch_at_login` / `build`
in the state. The helper's host.json `platform` decides which rules apply.

The web UI runs in the app container, so it can never write the host's `~/.local`, `~/.config/autostart` or the
KDE application menu. Everything here is a request to the host helper (worker/host-helper.sh →
worker/dictate-install.sh), which does the work on the host and publishes the result through run/helper/.

  GET  /api/dictate                 state + the latest installer action (so Reload shows Installing…/Error/Retry)
                                    state also carries `translate_target` (the second dictate key's language,
                                    from the owner's dictate.conf, default "en") and `kde_settings` (is KDE's
                                    shortcut editor installed — the card disables Open Keyboard Settings when not)
  POST /api/dictate/actions         enable | turn_off | uninstall | set_shortcuts | set_autostart | open |
                                    open_settings → 202 {id} (422 for a bad payload, a bad chord, or the same
                                    chord on both keys — see `chords_clash` in host.py)
  GET  /api/dictate/actions/{aid}    one action's steps (GET /api/host/actions/{aid} answers the same shape)

The actions are deliberately NOT reachable through POST /api/host/actions: that endpoint is the worker install.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool

from .host import (APP_URL_RE, DICTATE_ACTIONS, DICTATE_FROM_API, SETTINGS_PANES, SHORTCUT_MODES, HostError,
                   canonical_chord, chord_error, chords_clash, clash_error, mac_chord_refusal, valid_chord)
from .host_api import check_origin
from .services import Services

FALLBACK_APP_URL = "http://127.0.0.1:8010"
SCHEMES = ("http", "https")


class Shortcuts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dictate: str
    translate: str
    edit: str | None = None            # P8.1 item 3: the optional third action (absent = keep / the default)
    assistant: str | None = None       # P8.1 item 4: the optional fourth action (absent = keep / the default)


class ActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: str
    shortcuts: Shortcuts | None = None
    autostart: bool | None = None
    # Strict: the only destructive flag in this API must not be coerced from "yes"/"1"/"on". Only the JSON
    # literal true/false (or absence) is accepted, as on /api/history/clear.
    remove_settings: StrictBool | None = None
    # Design #48 C2: who owns the two chords — "hold" (the app's own /dev/input listener) or "toggle" (KDE). On
    # enable and set_shortcuts only; absent means "keep what the host remembers".
    mode: str | None = None
    # P8 G2-S1 (macOS): open_settings opens System Settings → Privacy & Security at this pane (else the first
    # permission the app reports missing, else Privacy & Security itself). The Linux installer ignores it.
    pane: str | None = None


def _svc(request: Request) -> Services:
    return request.app.state.services


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "detail": message}, status_code=status)


def _scheme(request: Request) -> str:
    """The scheme the page was served with: the proxy's X-Forwarded-Proto, else this connection's own scheme.

    The owner reaches the app through a TLS-terminating proxy (Caddy at https://app.local), so the request
    arrives in the container as plain HTTP and the proxy's header is the only proof the page was https. Only
    http/https are accepted (the first value of a list, as a proxy chain appends), so nothing else is ever
    interpolated into the address.
    """
    forwarded = (request.headers.get("x-forwarded-proto") or "").strip().lower().split(",")[0].strip()
    if forwarded in SCHEMES:
        return forwarded
    scheme = (getattr(request.url, "scheme", "") or "").lower()
    return scheme if scheme in SCHEMES else "http"


def app_url(request: Request) -> str:
    """The address the dictation app should POST to: the page that installed it, else the local default.

    The scheme comes from the page (see _scheme), not from a hardcoded http: the address is seeded into the
    owner's dictate.conf on a first Enable, and http://app.local instead of https://app.local broke dictation
    from Caddy. The host still comes from the Host header and must match APP_URL_RE, so no other header can
    put an address there.
    """
    host = (request.headers.get("host") or "").strip()
    url = f"{_scheme(request)}://{host}" if host else ""
    return url if APP_URL_RE.fullmatch(url) else FALLBACK_APP_URL


def build_router() -> APIRouter:
    r = APIRouter(prefix="/api/dictate")

    @r.get("")
    async def dictate_info(request: Request):
        svc = _svc(request)
        info = await svc.host.dictate()
        # P8.1 item 5: the console's master switch and the app's own `PREVIEW` (None = an app without the key)
        raw = svc.host.dictate_file().get("preview")
        mine = raw.get("enabled") if isinstance(raw, dict) and isinstance(raw.get("enabled"), bool) else None
        info["assistant"] = {"enabled": svc.assistant.settings()["enabled"]}      # P8.1 item 4
        return {**info, "preview": {"master": svc.dictation_preview.enabled(), "enabled": mine}}

    @r.post("/actions", status_code=202)
    async def start_action(request: Request, body: ActionBody):
        check_origin(request)
        if body.action not in DICTATE_FROM_API:
            return _err(422, f"action must be one of {', '.join(DICTATE_FROM_API)}")
        if body.remove_settings is not None and body.action != "uninstall":
            return _err(422, "remove_settings is only for uninstall")
        if body.shortcuts is not None and body.action not in ("enable", "set_shortcuts"):
            return _err(422, "shortcuts is only for enable or set_shortcuts")
        if body.autostart is not None and body.action not in ("enable", "set_autostart"):
            return _err(422, "autostart is only for enable or set_autostart")
        if body.mode is not None and body.action not in ("enable", "set_shortcuts"):
            return _err(422, "mode is only for enable or set_shortcuts")
        if body.mode is not None and body.mode not in SHORTCUT_MODES:
            return _err(422, '"mode" must be "hold" or "toggle"')
        if body.pane is not None and body.action != "open_settings":
            return _err(422, "pane is only for open_settings")
        if body.pane is not None and body.pane not in SETTINGS_PANES:
            return _err(422, f'"pane" must be one of {", ".join(SETTINGS_PANES)}')
        if body.action == "set_shortcuts" and body.shortcuts is None and body.mode is None:
            # A pair *or* a mode: the Settings row changes the mode alone and the installer keeps the installed
            # chords (the host file is the truth). With neither there is nothing to do.
            return _err(422, "set_shortcuts needs both shortcuts (dictate and translate)")
        if body.action == "set_autostart" and body.autostart is None:
            return _err(422, "set_autostart needs autostart")
        if not _svc(request).host.online():
            # Before the chord checks: with the helper offline the platform may be stale (host.json from an earlier
            # run), and "offline" is the honest answer for any action — never a 422 about a chord (review S4).
            return _err(503, "the host helper is offline (it starts with make up)")
        shortcuts = None
        platform = _svc(request).host.platform() if body.shortcuts is not None else None
        if body.shortcuts is not None:
            # canonical_chord: `f8`/`print` are accepted, but the installer writes X-KDE-Shortcuts verbatim, so
            # send the spelling KDE expects. This is the one place a chord enters — for enable and set_shortcuts.
            shortcuts = {}
            pairs = [("dictate", body.shortcuts.dictate), ("translate", body.shortcuts.translate)]
            if body.shortcuts.edit is not None:
                pairs.append(("edit", body.shortcuts.edit))
            if body.shortcuts.assistant is not None:
                pairs.append(("assistant", body.shortcuts.assistant))
            for key, raw in pairs:
                chord = canonical_chord(raw, platform)
                if not valid_chord(chord, platform):
                    return _err(422, chord_error(chord, platform))
                why = mac_chord_refusal(chord) if platform == "darwin" else None
                if why:
                    return _err(422, why)
                shortcuts[key] = chord
            # Owner decision 2026-10-27 (A): the two chords must differ — KDE silently drops one of two identical
            # grabs, so the pair is refused here (before a request is written) and again by the installer. Checked
            # after the per-chord validation, so a malformed chord still gets the invalid-shortcut sentence.
            chosen = list(shortcuts.values())
            if any(chords_clash(a, b, platform) for i, a in enumerate(chosen) for b in chosen[i + 1:]):
                return _err(422, clash_error())
        autostart = body.autostart
        if body.action == "enable" and autostart is None:
            autostart = True                                   # decision 42i-d: on by default
        if body.action == "open":
            autostart = None
        try:
            aid = _svc(request).host.start_dictate(
                DICTATE_FROM_API[body.action], shortcuts=shortcuts, autostart=autostart,
                remove_settings=bool(body.remove_settings), app_url=app_url(request), mode=body.mode,
                pane=body.pane)
        except HostError as e:
            return _err(e.status, str(e))
        return JSONResponse({"id": aid}, status_code=202)

    @r.get("/actions/{aid}")
    async def get_action(request: Request, aid: str):
        a = _svc(request).host.action(aid)
        if a is None or a.get("action") not in DICTATE_ACTIONS:
            raise HTTPException(404, "action not found")
        return a

    return r
