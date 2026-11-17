"""In-process pub/sub for SSE (/api/events)."""
import asyncio
import contextvars
import json
import logging
import re
import threading
import uuid

log = logging.getLogger(__name__)


class Broker:
    def __init__(self, max_queue: int = 500):
        self._subs: set[asyncio.Queue] = set()
        self._max = max_queue

    def publish(self, event: str, data) -> None:
        msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        for q in list(self._subs):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                # #69: never leave a slow console silently dead: end its stream (the close marker evicts the oldest
                # message), so EventSource reconnects and resyncs through `hello`
                log.warning("closing slow SSE subscriber")
                self._subs.discard(q)
                self._close(q)

    @staticmethod
    def _close(q: asyncio.Queue) -> None:
        """Put the close marker (`None`) in a queue; a full queue loses its oldest message so it always lands."""
        while True:
            try:
                q.put_nowait(None)
                return
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    return

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(self._max)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)

    def close_all(self) -> None:
        """End every open stream (a `None` marker each stream returns on). A full queue loses its oldest message
        so the marker always lands."""
        for q in list(self._subs):
            self._close(q)


# ---------------------------------------------------------------- #69 live screen updates
# One `change` event per topic on the same stream: a version and the setting NAMES that changed, never a value
# (the console refetches the topic's own endpoint). A new `boot` id means "refetch everything".
TOPICS = ("settings", "workers", "models", "voices", "wyoming", "lm_proxy", "gpu_share", "textmodel", "vocabulary",
          "prompts", "providers", "search_index", "dictate", "auth", "api_keys", "dictations", "people", "notes", "meetings", "calendars")
COALESCE_SEC = 0.25

TABLE_TOPIC = {"workers": "workers", "providers": "providers", "vocabulary": "vocabulary",
               "vocab_candidates": "vocabulary", "wyoming_listeners": "wyoming", "prompts": "prompts",
               "prompt_versions": "prompts", "embeddings": "search_index", "api_keys": "api_keys",
               "dictations": "dictations", "people": "people", "voiceprints": "people",
               "notes": "notes", "note_folders": "notes", "note_versions": "notes", "note_sources": "notes",
               "note_ai": "notes", "note_chats": "notes", "note_chat_messages": "notes",
               # P5: calendar_events is rewritten in bulk on every sync, so only the accounts table speaks
               "meetings": "meetings", "meeting_attendees": "meetings", "action_items": "meetings",
               "calendar_accounts": "calendars"}
# P9: names only.
# P8.1: every entry write (create, step, report, re-run, delete, clear).
# api_key_usage is deliberately not mapped: a counter moving is not a change the card needs to hear of.
# jobs, segments, segment_edits, metrics, cleanups, cleanup_runs and variants are not in the map: jobs keep their
# own events, and a job's lines are not a console topic.

SETTING_PREFIX = (("gpu_share_", "gpu_share"), ("lm_proxy_", "lm_proxy"), ("text_model_", "textmodel"),
                  ("builtin_", "textmodel"), ("lmstudio_", "textmodel"), ("wyoming_", "wyoming"))
SETTING_EXACT = {"unload_whisper": "textmodel", "worker_fallback": "workers", "access_password": "auth",
                 "api_require_key_v1": "api_keys", "api_require_key_mcp": "api_keys"}
# Bookkeeping the console never shows: writing them is not a change.
QUIET_SETTINGS = frozenset({"worker_ever_seen", "worker_restarts", "providers_seeded", "host_applied_actions",
                            "wyoming_network_pending", "wyoming_network_applied", "gpu_share_footprints"})
_SENSITIVE = re.compile(r"password|token|secret|credential|api_?key|(^|_)key(_|$)|hash|hint", re.I)
_CLIENT_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

# Runtime sources (probes, downloads, listeners, index builds) pass this as `origin`: a background task started by a
# request inherits that request's context, and its changes must never carry the caller's X-Client-Id.
NO_ORIGIN = object()

# who made the change: the console sends `X-Client-Id`, ClientIdMiddleware puts it here for the request
current_origin: contextvars.ContextVar[str | None] = contextvars.ContextVar("change_origin", default=None)


def topic_for_setting(key: str) -> str | None:
    """The topic a settings row belongs to; None for the quiet bookkeeping keys."""
    if key in QUIET_SETTINGS:
        return None
    if key in SETTING_EXACT:
        return SETTING_EXACT[key]
    for prefix, topic in SETTING_PREFIX:
        if key.startswith(prefix):
            return topic
    return "settings"


def public_key(key: str) -> str | None:
    """A setting name the console may be told about; None for anything that smells like a secret."""
    return None if _SENSITIVE.search(key) else key


class ClientIdMiddleware:
    """Raw ASGI: remember the caller's `X-Client-Id` for the length of the request (the change's `origin`)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        origin = None
        for name, value in scope.get("headers", ()):
            if name == b"x-client-id":
                text = value.decode("latin-1", "replace").strip()
                origin = text if _CLIENT_ID.match(text) else None
                break
        token = current_origin.set(origin)
        try:
            return await self.app(scope, receive, send)
        finally:
            current_origin.reset(token)


class ChangeFeed:
    """Versions per topic, a 250 ms trailing coalesce, delivery through the Broker.

    `bump()` may be called from any thread (the DB hook, `asyncio.to_thread` work): the pending state is under a
    lock and the timer is armed on the event loop with `call_soon_threadsafe`. Before a loop is known (boot,
    synchronous callers) a bump emits at once. Versions live in memory; a new `boot` is the console's cue to
    refetch every topic."""

    def __init__(self, broker: Broker, coalesce: float = COALESCE_SEC):
        self.broker = broker
        self.coalesce = coalesce
        self.boot = uuid.uuid4().hex[:12]
        self._versions = {t: 0 for t in TOPICS}
        self._pending: dict[str, dict] = {}
        self._handles: dict[str, asyncio.TimerHandle] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def attach_loop(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._loop = loop or asyncio.get_running_loop()

    def hello(self) -> dict:
        with self._lock:
            return {"boot": self.boot, "versions": dict(self._versions)}

    def bump_runtime(self, topic: str, keys=()) -> None:
        """A change no console caller made (a probe, a download, a listener): `origin` is always null."""
        self.bump(topic, keys, origin=NO_ORIGIN)

    def bump(self, topic: str, keys=(), origin=None) -> None:
        if topic not in self._versions:
            return
        origin = None if origin is NO_ORIGIN else (origin or current_origin.get())
        names = {k for k in keys if k and public_key(k)} if topic != "auth" else set()
        with self._lock:
            slot = self._pending.get(topic)
            if slot is None:
                self._pending[topic] = {"keys": names, "origin": origin}
                arm = True
            else:
                slot["keys"] |= names
                if slot["origin"] != origin:
                    slot["origin"] = None            # two callers: nobody may skip the refetch
                arm = False
        if arm:
            self._on_loop(self._arm, topic)

    def on_db_write(self, table: str, key: str | None = None) -> None:
        """`Database.on_write`: a committed write, mapped to its topic (settings rows by key; unmapped tables and
        the quiet bookkeeping keys say nothing)."""
        if table == "settings":
            topic = topic_for_setting(key or "")
            if topic is not None:
                self.bump(topic, (key,) if key else ())
            return
        topic = TABLE_TOPIC.get(table)
        if topic is not None:
            self.bump(topic)

    def flush(self, topic: str) -> None:
        """Emit a topic's pending change now (the password change: the streams close right after)."""
        self._on_loop(self._fire, topic)

    def close_all(self) -> None:
        self._on_loop(self.broker.close_all)

    def _on_loop(self, fn, *args) -> None:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        loop = self._loop
        if loop is None or loop.is_closed():
            if running is None:
                fn(*args) if fn != self._arm else self._fire(*args)
                return
            loop = self._loop = running
        if running is loop:
            fn(*args)
            return
        try:
            loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:                           # the loop closed under us
            fn(*args) if fn != self._arm else self._fire(*args)

    def _arm(self, topic: str) -> None:
        if topic in self._handles or topic not in self._pending:
            return
        loop = self._loop or asyncio.get_running_loop()
        self._handles[topic] = loop.call_later(self.coalesce, self._fire, topic)

    def _fire(self, topic: str) -> None:
        with self._lock:
            slot = self._pending.pop(topic, None)
            handle = self._handles.pop(topic, None)
            if slot is None:
                if handle is not None:
                    handle.cancel()
                return
            self._versions[topic] += 1
            v = self._versions[topic]
        if handle is not None:
            handle.cancel()
        self.broker.publish("change", {"topic": topic, "v": v, "boot": self.boot,
                                       "keys": sorted(slot["keys"]), "origin": slot["origin"]})
