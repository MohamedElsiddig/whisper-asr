"""The server secret (paired `wak_` key or console password) in the Secret Service — KWallet on Plasma 6.

libsecret through PyGObject (`gi.repository.Secret`). One item per server origin, so pairing with a second server never
overwrites the first. When libsecret (or a running Secret Service) is missing, the secret stays in the 0600
dictate.conf as today and Settings says so — the app never silently loses a credential.
"""
from __future__ import annotations

SCHEMA_NAME = "com.whisperasr.Dictate.Server"
LABEL = "Whisper Dictate — {host}"


def _load_secret_module():
    try:
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
        return Secret
    except (ImportError, ValueError):
        return None


class SecretStore:
    """lookup / store / clear by origin. `available` is False when libsecret can't be loaded; `last_error` says why a
    call against a real service failed (no service running, KWallet disabled, locked and dismissed)."""

    def __init__(self, module=None, *, load=True):
        self._secret = module if module is not None else (_load_secret_module() if load else None)
        self.last_error = ""
        self._schema = None
        if self._secret is not None:
            try:
                self._schema = self._secret.Schema.new(
                    SCHEMA_NAME, self._secret.SchemaFlags.NONE,
                    {"origin": self._secret.SchemaAttributeType.STRING})
            except Exception as exc:                      # noqa: BLE001 — a broken typelib is "not available"
                self.last_error = exc.__class__.__name__
                self._secret = None

    @property
    def available(self) -> bool:
        return self._secret is not None and self._schema is not None

    def lookup(self, origin: str) -> str | None:
        if not self.available or not origin:
            return None
        try:
            value = self._secret.password_lookup_sync(self._schema, {"origin": origin}, None)
        except Exception as exc:                          # noqa: BLE001 — GLib.Error from the service
            self.last_error = _error_text(exc)
            return None
        self.last_error = ""
        return value or None

    def store(self, origin: str, secret: str, host: str = "") -> bool:
        if not self.available or not origin:
            return False
        try:
            ok = self._secret.password_store_sync(
                self._schema, {"origin": origin}, self._secret.COLLECTION_DEFAULT,
                LABEL.format(host=host or origin), secret, None)
        except Exception as exc:                          # noqa: BLE001
            self.last_error = _error_text(exc)
            return False
        self.last_error = "" if ok else "the keyring refused the item"
        return bool(ok)

    def clear(self, origin: str) -> bool:
        if not self.available or not origin:
            return False
        try:
            self._secret.password_clear_sync(self._schema, {"origin": origin}, None)
        except Exception as exc:                          # noqa: BLE001
            self.last_error = _error_text(exc)
            return False
        self.last_error = ""
        return True


def _error_text(exc) -> str:
    """A short reason for the UI and the log — the GLib message never contains the secret."""
    message = getattr(exc, "message", "") or str(exc) or exc.__class__.__name__
    return message.splitlines()[0][:160]
