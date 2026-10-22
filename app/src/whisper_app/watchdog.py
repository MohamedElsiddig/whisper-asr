"""Worker restart log for the watchdog (native workers).

The app can't kill a host process from Docker, so a restart is: POST /shutdown to the worker (it exits at
once) -> worker/supervisor.sh starts a fresh one. A wedged worker that can't even answer is killed by the
supervisor after 3 failed /health checks. Every new worker process (pid/started_at change seen in /health)
is recorded here, with the reason when the app asked for it.
"""
import logging
from datetime import datetime, timezone

from .db import Database
from .ids import now_iso, parse_iso

log = logging.getLogger(__name__)
KEEP = 50


class RestartLog:
    def __init__(self, db: Database):
        self.db = db
        self._seen: dict[str, tuple] = {}       # worker_id -> (pid, started_at) of the process last seen
        self._pending: dict[str, str] = {}       # worker_id -> reason of an app-requested restart

    def events(self) -> list[dict]:
        return self.db.get_setting("worker_restarts", []) or []

    def _add(self, wid: str, reason: str) -> None:
        ev = self.events() + [{"at": now_iso(), "worker_id": wid, "reason": reason}]
        self.db.set_setting("worker_restarts", ev[-KEEP:])

    def requested(self, wid: str, reason: str) -> None:
        self._pending[wid] = reason
        log.warning("watchdog: restarting worker %s: %s", wid, reason)

    def note_process(self, wid: str, health: dict) -> bool:
        """Call with each /health of a native worker. Returns True when a new process replaced the old one."""
        ident = (health.get("pid"), health.get("started_at"))
        if ident == (None, None):
            return False
        prev = self._seen.get(wid)
        self._seen[wid] = ident
        if prev is None or prev == ident:
            return False
        reason = self._pending.pop(wid, "worker process restarted (supervisor)")
        self._add(wid, reason)
        log.warning("watchdog: worker %s restarted (pid %s -> %s): %s", wid, prev[0], ident[0], reason)
        return True

    def summary(self, wid: str | None) -> dict:
        """restarts_today / last_restart_at / restart_note for Health.worker (local day of the container TZ)."""
        evs = [e for e in self.events() if wid is None or e.get("worker_id") == wid]
        today = datetime.now().astimezone().date()
        local = [parse_iso(e["at"]).astimezone() for e in evs]
        n_today = sum(1 for t in local if t.date() == today)
        last = evs[-1]["at"] if evs else None
        note = f"worker restarted {local[-1].strftime('%H:%M')}" if evs and local[-1].date() == today else None
        return {"restarts_today": n_today, "last_restart_at": last, "restart_note": note,
                "last_restart_reason": evs[-1]["reason"] if evs else None}
