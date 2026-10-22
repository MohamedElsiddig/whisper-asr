"""In-process pub/sub for SSE (/api/events)."""
import asyncio
import json
import logging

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
                log.warning("dropping slow SSE subscriber")
                self._subs.discard(q)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(self._max)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subs)
