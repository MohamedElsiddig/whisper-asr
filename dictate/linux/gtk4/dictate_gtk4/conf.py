"""dictate.conf for the GTK 4 app: the shared keys through `dictate_core.Config` (unchanged), plus the per-key writer
for the platform keys and the item 6 server keys the Mac already uses:

    AUTH=keyring|conf          where the secret lives (missing = conf: PASSWORD= in this 0600 file, as today)
    TLS_PIN=sha256/<b64>       the pinned SPKI of APP_URL's origin (empty = none)
    ALLOW_PLAIN_PASSWORD=<origin>   the owner said "Send Anyway" for the password over plain http to this origin

With AUTH=keyring, PASSWORD= stays empty in the file and `load_config()` fills `Config.password` from the keyring for
this process only; `save_config()` never writes a keyring secret back to the file.
"""
from __future__ import annotations

import contextlib
import dataclasses
import os
import re
import tempfile

import dictate_core as core

from . import server_url
from .keyring_store import SecretStore

SERVER_KEYS = ("AUTH", "TLS_PIN", "ALLOW_PLAIN_PASSWORD")
MEETING_KEYS = ("MEETING_DETECT", "MEETING_APPS", "MEETING_TAP")     # P5 S10: the calls page writes these
WRITABLE_KEYS = tuple(core.PLATFORM_KEYS) + SERVER_KEYS + MEETING_KEYS
AUTH_KEYRING = "keyring"
AUTH_CONF = "conf"
_KEY_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def read_keys(keys, path: str | None = None) -> dict:
    """The raw values of `keys` (shell-unquoted); a key that is missing is absent from the answer."""
    found = {}
    for line in core.read_config_lines(path or core.config_path()):
        match = _KEY_RE.match(line)
        if match and match.group(1) in keys:
            found[match.group(1)] = core.shell_value(match.group(2))
    return found


def server_keys(path: str | None = None) -> dict:
    values = read_keys(SERVER_KEYS, path)
    auth = str(values.get("AUTH") or "").strip().lower()
    return {"auth": AUTH_KEYRING if auth == AUTH_KEYRING else AUTH_CONF,
            "tls_pin": str(values.get("TLS_PIN") or "").strip(),
            "allow_plain_password": str(values.get("ALLOW_PLAIN_PASSWORD") or "").strip()}


def meeting_keys(path: str | None = None) -> dict:
    """{detect, apps, tap} with the Mac's Config.swift semantics: missing = on / every app / "app"; MEETING_APPS present
    but empty = every app off; unknown ids dropped (table order); MEETING_TAP is "all" or else "app"."""
    values = read_keys(MEETING_KEYS, path)
    apps = list(core.MEETING_APP_IDS)
    if "MEETING_APPS" in values:
        wanted = {part.strip() for part in values["MEETING_APPS"].split(",")}
        apps = [app for app in core.MEETING_APP_IDS if app in wanted]
    return {"detect": core.parse_bool(values.get("MEETING_DETECT"), True), "apps": apps,
            "tap": "all" if values.get("MEETING_TAP", "").strip() == "all" else "app"}


def write_key(key: str, value: str, path: str | None = None) -> None:
    """One `KEY=value` line, atomic and 0600, every other line kept (the GTK 3 app's `write_config_key`, plus the
    item 6 keys). Copied, not imported: the GTK 3 script loads Gtk 3 at import time."""
    if key not in WRITABLE_KEYS:
        raise ValueError(f"{key} is not a key this app writes on its own")
    target = path or core.config_path()
    directory = os.path.dirname(target) or "."
    lines = core.read_config_lines(target) or core.CONFIG_HEADER.splitlines()
    wanted = f"{key}={core.shell_quote(str(value))}"
    out, seen = [], False
    for line in lines:
        match = _KEY_RE.match(line)
        if match and match.group(1) == key:
            if not seen:
                out.append(wanted)
                seen = True
            continue
        out.append(line)
    if not seen:
        if out and out[-1].strip():
            out.append("")
        out.append(wanted)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=f".dictate.conf.{key.lower()}.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("\n".join(out).rstrip("\n") + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise


class Credentials:
    """Where the server secret is, and the one way the app reads and writes it."""

    def __init__(self, store: SecretStore | None = None, path: str | None = None):
        self.store = store if store is not None else SecretStore()
        self.path = path
        self.blocked = False               # the last load_config withheld a password (plain http, another machine)
        self._cache: dict[str, str] = {}   # origin → keyring secret, so a take never waits on KWallet twice

    def _path(self) -> str:
        return self.path or core.config_path()

    def where(self) -> str:
        return server_keys(self._path())["auth"]

    def note(self) -> str:
        """The Server group's one-line description (says so when libsecret is missing or the keyring refused)."""
        trouble = f" — keyring: {self.store.last_error}" if self.store.last_error else ""
        if self.where() == AUTH_KEYRING:
            return "Kept in the keyring (KWallet)" + trouble
        if not self.store.available:
            return "No keyring (libsecret) — kept in dictate.conf, readable only by you"
        return "Kept in dictate.conf (0600) — saved to the keyring on the next change" + trouble

    def secret_for(self, config: core.Config) -> str:
        if self.where() != AUTH_KEYRING:
            return config.password
        origin = server_url.origin_of(config.app_url)
        if not origin:
            return ""
        if origin not in self._cache:
            # shortcut: the first lookup per origin runs where it is asked (at start on the main loop, where KWallet
            # may prompt); move it to a worker if the laptop shows a visible stall. Only a found secret is cached, so a
            # dismissed or locked KWallet is asked again on the next call instead of signing out until a restart.
            secret = self.store.lookup(origin)
            if not secret:
                return ""
            self._cache[origin] = secret
        return self._cache[origin]

    def set_secret(self, app_url: str, secret: str) -> str:
        """Save the secret for app_url's origin. Returns 'keyring' or 'conf' (where it went). The keyring copy is read
        back and AUTH=keyring is written BEFORE the file's PASSWORD is blanked, so a failure never loses it."""
        origin = server_url.origin_of(app_url)
        path = self._path()
        self._cache.pop(origin or "", None)
        if origin and self.store.available:
            if secret and self.store.store(origin, secret, server_url.display_host(app_url)) \
                    and self.store.lookup(origin) == secret:
                write_key("AUTH", AUTH_KEYRING, path)
                _write_password(path, "")
                self._cache[origin] = secret
                return AUTH_KEYRING
            if not secret and self.store.clear(origin):
                write_key("AUTH", AUTH_KEYRING, path)
                _write_password(path, "")
                return AUTH_KEYRING
        _write_password(path, secret)
        write_key("AUTH", AUTH_CONF, path)
        return AUTH_CONF

    def forget(self, app_url: str) -> None:
        origin = server_url.origin_of(app_url)
        self._cache.pop(origin or "", None)
        if origin and self.store.available:
            self.store.clear(origin)
        _write_password(self._path(), "")

    def migrate(self, config: core.Config) -> bool:
        """Move a plain PASSWORD= into the keyring once (spec §3 Secrets). False when there was nothing to move or no
        keyring; the file keeps the password then, exactly as today."""
        if not config.exists or not config.password or self.where() == AUTH_KEYRING or not self.store.available:
            return False
        return self.set_secret(config.app_url, config.password) == AUTH_KEYRING

    def change_server(self, url: str, pin=None) -> None:
        """APP_URL → url. A new origin never inherits the old one's secret, pin or Send Anyway (the Mac's commitURL):
        PASSWORD blank, TLS_PIN = `pin` (the one just trusted) or none, ALLOW_PLAIN_PASSWORD cleared, AUTH=keyring for a
        remote server (only that origin's own keyring item is ever read) or conf for this computer — all written BEFORE
        APP_URL, so a write that fails midway leaves the old address without its secret, never the new one with it."""
        path = self._path()
        config = core.Config.load(path) if os.path.exists(path) else core.Config()
        old = server_url.origin_of(config.app_url) if config.exists else None
        new = server_url.origin_of(url)
        if old != new:
            if config.exists:
                _write_password(path, "")
            write_key("TLS_PIN", pin.pin if pin is not None else "", path)
            write_key("ALLOW_PLAIN_PASSWORD", "", path)
            write_key("AUTH", AUTH_KEYRING if server_url.is_remote(url) and self.store.available else AUTH_CONF, path)
            self._cache.pop(new or "", None)
        elif pin is not None:
            write_key("TLS_PIN", pin.pin, path)
        config = core.Config.load(path)
        config.app_url = url
        save_config(config, self, path)


def _write_password(path: str, secret: str) -> None:
    config = core.Config.load(path) if os.path.exists(path) else core.Config()
    config.password = secret
    config.save(path)


def load_config(credentials: Credentials | None = None, path: str | None = None) -> core.Config:
    """`Config.load()` + the secret from where AUTH says — the ONE gate every call goes through (takes, probe, history,
    Test, GPU sharing): a console password that would cross plain http to another machine is withheld (password = "",
    `credentials.blocked`) unless ALLOW_PLAIN_PASSWORD names this origin (the Mac's SecretGate). A key is never withheld.
    Raises core.ConfigError like Config.load."""
    config = core.Config.load(path)
    if credentials is not None and config.exists:
        secret = credentials.secret_for(config)
        allow = server_keys(path or credentials.path)["allow_plain_password"]
        credentials.blocked = server_url.password_blocked(config.app_url, server_url.credential_kind(secret), allow)
        config.password = "" if credentials.blocked else secret
    return config


def save_config(config: core.Config, credentials: Credentials | None = None, path: str | None = None) -> None:
    """`Config.save()` that never changes the secret: PASSWORD keeps what the file has (blank with AUTH=keyring). Only
    Credentials.set_secret / forget / change_server write it — so a withheld or keyring secret is never lost or leaked."""
    target = path or (credentials.path if credentials else None) or core.config_path()
    copy = dataclasses.replace(config)
    keep = core.Config.load(target).password if os.path.exists(target) else ""
    copy.password = "" if server_keys(target)["auth"] == AUTH_KEYRING else keep
    copy.save(target)
    config.exists = True


def config_loader(credentials: Credentials):
    """For `core.TakeEngine(config_loader=…)`: a Retry re-reads APP_URL and the CURRENT secret."""
    return lambda: load_config(credentials)
