"""Supervise one llama.cpp `llama-server` as a child process of the worker (stage MT, B3; reusable for L13).

The worker never talks to the GPU through this module: the child does. That is the point — a ggml allocation
failure inside llama.cpp is `abort()`, which kills the *child*, and the worker answers 502 instead of dying.

Contract:

- `start()` spawns `[binary, *args]` in its **own process group** (`start_new_session`), with stdin closed and
  stdout+stderr on one pipe, then polls `GET http://127.0.0.1:<port>/health` until it answers 200 (llama-server
  answers 503 while the model loads). `ready_timeout_s` (60 s) without a 200 stops the child and raises
  `ChildTimeout`; a child that exits first raises `ChildFailed` with its exit code and the tail of its output.
- The child's environment is an **allowlist** (`PATH`, `LD_LIBRARY_PATH`, `HOME`, `TZ`, `LANG`, `LC_*`, `CUDA_*`,
  `NVIDIA_*`): nothing else the worker carries (its token, proxies, provider settings) reaches the child.
- The child's output is read by a drain thread. Only the **last 50 lines before ready** are kept (they are the
  error reason when a start fails); after ready every line is read and dropped, so nothing a request carries
  (TTS input text, prompts) is ever retained or logged here, and the pipe can never fill and block the child.
- `stop()` first sets the **abort** event and SIGTERMs the group without waiting for the supervisor's lock (so
  a start that is sleeping a backoff or polling `/health` ends at once with `ChildAborted`), then takes the lock,
  waits 5 s, SIGKILLs, and reaps the child.
- `ensure_running()` is the crash check callers make before each use: a dead child is restarted with backoff
  (1 s, 2 s, 4 s), at most `max_restarts` (3) failures in `restart_window_s` (5 min); past that the state is
  `failed` with the reason, and every call raises `ChildFailed` until the window has passed or `reset()`.
  `backoff()` pays that delay up front, so a caller can sleep it *before* it takes a shared lock (the GPU).
- The failure history is a `FailureLog`, which a caller may share between successive `LlamaServer`s for the
  same job: replacing the supervisor (idle unload, model switch) then neither forgets a `failed` state nor
  resets the restart budget.
- The port must be free before a start: a stale process on it would otherwise answer our `/health` probe.

States: `stopped` → `starting` → `ready`; `failed` (sticky as above). `since` is when the state last changed.
"""
import collections
import http.client
import logging
import os
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

log = logging.getLogger("asr-api.llamaserver")

READY_TIMEOUT_S = 60.0
STOP_GRACE_S = 5.0
MAX_RESTARTS = 3
RESTART_WINDOW_S = 300.0
BACKOFF_S = (1.0, 2.0, 4.0)
KEEP_LINES = 50
HEALTH_POLL_S = 0.25
# The only variables the child inherits: what a CUDA binary needs to find its libraries and the card, plus
# locale/time. Everything else (the worker token, proxies, provider settings) stays in the worker.
_ENV_ALLOW = ("PATH", "LD_LIBRARY_PATH", "HOME", "TZ", "LANG", "LANGUAGE")
_ENV_ALLOW_PREFIXES = ("LC_", "CUDA_", "NVIDIA_")
# Never handed to the child, even when a caller passes it explicitly in `extra_env`.
_SECRET_ENV = ("WORKER_TOKEN",)


class ChildFailed(RuntimeError):
    """The child could not be started, crashed, or is in the `failed` state (HTTP 502)."""


class ChildTimeout(ChildFailed):
    """The child did not answer `/health` 200 within `ready_timeout_s` (HTTP 504)."""


class ChildAborted(ChildFailed):
    """`stop()` ended a start that was still in its backoff or its ready wait (not counted as a failure)."""


class FailureLog:
    """Failure times plus the last reason, shareable by successive supervisors of the same job."""

    def __init__(self):
        self._lock = threading.Lock()
        self._times: collections.deque[float] = collections.deque()
        self.reason: str | None = None

    def record(self, when: float, reason: str) -> None:
        with self._lock:
            self._times.append(when)
            self.reason = reason

    def count(self, cutoff: float) -> int:
        """Failures at or after `cutoff` (older ones are forgotten)."""
        with self._lock:
            while self._times and self._times[0] < cutoff:
                self._times.popleft()
            return len(self._times)

    def clear(self) -> None:
        with self._lock:
            self._times.clear()
            self.reason = None


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def port_free(host: str, port: int) -> bool:
    """Nothing is listening on `host:port`. SO_REUSEADDR, like llama-server's own bind: the TIME_WAIT
    connections a crashed child leaves behind must not look like a busy port; a live listener still does."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, int(port)))
        except OSError:
            return False
    return True


class LlamaServer:
    def __init__(self, binary: str, args, port: int, host: str = "127.0.0.1", name: str = "llama-server",
                 ready_timeout_s: float = READY_TIMEOUT_S, stop_grace_s: float = STOP_GRACE_S,
                 max_restarts: int = MAX_RESTARTS, restart_window_s: float = RESTART_WINDOW_S,
                 backoff_s=BACKOFF_S, env: dict | None = None, extra_env: dict | None = None, sleep=None,
                 clock=time.monotonic, history: FailureLog | None = None):
        self.binary = binary
        self.args = [str(a) for a in args]
        self.host = host
        self.port = int(port)
        self.name = name
        self.ready_timeout_s = float(ready_timeout_s)
        self.stop_grace_s = float(stop_grace_s)
        self.max_restarts = int(max_restarts)
        self.restart_window_s = float(restart_window_s)
        self.backoff_s = tuple(backoff_s)
        self._env = env
        self._extra_env = dict(extra_env or {})
        self._abort = threading.Event()           # set by stop(): ends a backoff or a ready wait at once
        self._sleep = sleep or self._abort.wait
        self._clock = clock
        self._backoff_paid = False                # `backoff()` already slept the delay `start()` would
        self._stop_gen = 0                        # bumped by every stop(): a backoff that spans one is aborted
        self._lock = threading.RLock()            # start/stop/ensure; never held by `state()` readers
        self._meta = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._drain: threading.Thread | None = None
        self._lines: collections.deque[str] = collections.deque(maxlen=KEEP_LINES)
        self._capture = False
        self._history = history or FailureLog()
        self._state = "stopped"
        self._since = _now_iso()
        self._reason: str | None = None
        self.restarts = 0
        # Plain urllib with no proxy handler: the child is on loopback and an `HTTP_PROXY` must never see it.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    # ---------------------------------------------------------------- state
    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _set_state(self, state: str, reason: str | None = None) -> None:
        with self._meta:
            if state != self._state:
                self._since = _now_iso()
            self._state, self._reason = state, reason

    def state(self) -> dict:
        with self._meta:
            return {"state": self._state, "since": self._since, "reason": self._reason,
                    "restarts": self.restarts}

    def running(self) -> bool:
        """Ready and the process is still alive (a cheap `poll()`, no HTTP)."""
        with self._meta:
            ready = self._state == "ready"
        proc = self._proc
        return ready and proc is not None and proc.poll() is None

    def startup_lines(self) -> list[str]:
        """The kept startup tail (empty once the child is ready)."""
        with self._meta:
            return list(self._lines)

    def pid(self) -> int | None:
        """The child's pid while its process is **alive** (a dead-but-unreaped child has no pid to report).

        Liveness, not readiness: a child that is still loading is alive and must be reported, so the TTS runtime
        never mistakes its own starting child for an untracked one (2026-10-30)."""
        proc = self._proc
        return proc.pid if proc is not None and proc.poll() is None else None

    # ---------------------------------------------------------------- output drain
    def _drain_output(self, proc: subprocess.Popen) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, b""):
                with self._meta:
                    if self._capture:
                        self._lines.append(raw.decode("utf-8", "replace").rstrip()[:500])
                # after ready: read and dropped, so the pipe never fills and nothing is retained
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    # ---------------------------------------------------------------- lifecycle
    def _child_env(self) -> dict:
        base = os.environ if self._env is None else self._env
        env = {k: v for k, v in base.items() if k in _ENV_ALLOW or k.startswith(_ENV_ALLOW_PREFIXES)}
        env.update(self._extra_env)
        for key in _SECRET_ENV:
            env.pop(key, None)
        return env

    def _tail(self, n: int = 8) -> str:
        with self._meta:
            lines = list(self._lines)[-n:]
        return " | ".join(line for line in lines if line)[-800:]

    def _health_ok(self) -> bool:
        try:
            with self._opener.open(f"{self.base_url}/health", timeout=2) as response:
                return response.status == 200
        except urllib.error.HTTPError:
            return False                          # 503 while the model loads
        except (OSError, ValueError, http.client.HTTPException):
            return False                          # not listening yet, or a half-started server's bad answer

    def _failures(self) -> int:
        return self._history.count(self._clock() - self.restart_window_s)

    def _record_failure(self, reason: str) -> None:
        """Count one failure; past `max_restarts` in the window the state becomes `failed` at once."""
        self._history.record(self._clock(), reason)
        self._set_state("failed" if self._failures() > self.max_restarts else "stopped", reason)

    def _check_aborted(self) -> None:
        if self._abort.is_set():
            raise ChildAborted(f"{self.name} start was aborted (stopping)")

    def _settle_locked(self) -> float | None:
        """Reap a dead or half-started child, then the restart delay owed (None: no failures). Holds `_lock`.

        Raises `ChildFailed` (state `failed`) when the restart budget is spent in the window.
        """
        if self._proc is not None and self._proc.poll() is None:
            self._kill_group(self._proc)          # alive but not ready: never run two children
            self._reap()
            if self._proc is not None and self._proc.poll() is None:
                reason = f"{self.name} (pid {self._proc.pid}) would not die; not starting a second child"
                self._record_failure(reason)
                raise ChildFailed(reason)
        if self._proc is not None:
            # It was running and is gone: a crash. Counted, reaped, then restarted (with backoff).
            rc = self._proc.returncode
            log.warning("%s exited with code %s; restarting", self.name, rc)
            self._reap()
            self._record_failure(f"{self.name} exited with code {rc}")
        failures = self._failures()
        if failures > self.max_restarts:
            reason = (f"{self.name} failed {failures} times in "
                      f"{self.restart_window_s / 60:g} min; last: {self._history.reason or 'unknown'}")
            self._set_state("failed", reason)
            raise ChildFailed(reason)
        if not failures:
            return None
        return self.backoff_s[min(failures, len(self.backoff_s)) - 1] if self.backoff_s else 0.0

    def backoff(self) -> None:
        """Sleep the restart delay now, outside any lock the caller is about to take (W3).

        The next `start()` then spawns at once. A no-op while the child is running or has no failures; raises
        `ChildFailed` when the budget is spent and `ChildAborted` when `stop()` cut the sleep short.
        """
        with self._lock:
            self._check_aborted()
            if self.running():
                return
            delay = self._settle_locked()
            if delay is None or self._backoff_paid:
                return
            self._backoff_paid = True
            with self._meta:
                gen = self._stop_gen
        if delay > 0:
            self._sleep(delay)
        with self._meta:
            stopped = self._stop_gen != gen
        if stopped or self._abort.is_set():
            raise ChildAborted(f"{self.name} start was aborted (stopping)")

    def start(self) -> None:
        """Start the child and wait until it is ready. Idempotent while it is running."""
        with self._lock:
            self._check_aborted()
            if self.running():
                return
            delay = self._settle_locked()
            if delay is not None:
                self.restarts += 1
                if delay > 0 and not self._backoff_paid:
                    self._sleep(delay)
                    self._check_aborted()
            self._backoff_paid = False
            self._spawn_and_wait()

    def _spawn_and_wait(self) -> None:
        if not port_free(self.host, self.port):
            reason = f"port {self.port} on {self.host} is already in use"
            self._record_failure(reason)
            raise ChildFailed(reason)
        with self._meta:
            self._lines.clear()
            self._capture = True
        self._set_state("starting")
        try:
            proc = subprocess.Popen(
                [self.binary, *self.args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, start_new_session=True, env=self._child_env(), close_fds=True,
            )
        except OSError as exc:
            reason = f"could not start {self.name}: {type(exc).__name__}"
            self._record_failure(reason)
            raise ChildFailed(reason) from exc
        self._proc = proc
        self._drain = threading.Thread(target=self._drain_output, args=(proc,), daemon=True,
                                       name=f"{self.name}-drain")
        self._drain.start()
        t0 = self._clock()
        deadline = t0 + self.ready_timeout_s
        while True:
            if self._abort.is_set():
                # stop() is running: it may already have signalled the group. Not a failure of the child.
                self._kill_group(proc)
                self._reap()
                self._set_state("stopped", None)
                log.info("%s start aborted", self.name)
                raise ChildAborted(f"{self.name} start was aborted (stopping)")
            rc = proc.poll()
            if rc is not None:
                if self._drain is not None:
                    self._drain.join(2)           # the last lines are the reason
                reason = f"{self.name} exited with code {rc} while starting"
                tail = self._tail()
                log.warning("%s; last output: %s", reason, tail or "(none)")
                self._reap()
                self._record_failure(f"{reason}: {tail}"[:1000] if tail else reason)
                raise ChildFailed(reason)
            if self._health_ok():
                break
            if self._clock() >= deadline:
                reason = f"{self.name} was not ready after {self.ready_timeout_s:g} s"
                log.warning("%s; last output: %s", reason, self._tail() or "(none)")
                self._kill_group(proc)
                self._reap()
                self._record_failure(reason)
                raise ChildTimeout(reason)
            self._abort.wait(HEALTH_POLL_S)
        with self._meta:
            self._capture = False                 # from here on output is drained and dropped
            self._lines.clear()
        self._set_state("ready")
        log.info("%s ready on %s:%d in %.1fs (pid %d)", self.name, self.host, self.port,
                 self._clock() - t0, proc.pid)

    def blocked(self) -> str | None:
        """The `failed` reason while the restart budget is spent in the window, else None."""
        with self._lock:
            if self._failures() > self.max_restarts:
                state = self.state()
                if state["state"] != "failed":    # a fresh supervisor on a shared, spent history
                    reason = (f"{self.name} failed {self._failures()} times in "
                              f"{self.restart_window_s / 60:g} min; last: {self._history.reason or 'unknown'}")
                    self._set_state("failed", reason)
                return self.state()["reason"] or f"{self.name} failed"
        return None

    def ensure_running(self) -> None:
        """Crash check before a use: restart a dead child (with backoff), or raise `ChildFailed`."""
        if self.running():
            return
        blocked = self.blocked()
        if blocked:
            raise ChildFailed(blocked)
        self.start()

    def note_crash(self) -> bool:
        """A caller saw the connection die: True when the process is really gone (and reaped)."""
        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is None:
                return False
            rc = proc.returncode
            self._reap()
            self._record_failure(f"{self.name} exited with code {rc}")
            log.warning("%s exited with code %s", self.name, rc)
            return True

    def _kill_group(self, proc: subprocess.Popen) -> bool:
        """SIGTERM the whole group, wait `stop_grace_s`, then SIGKILL it. True when the child is gone.

        False means it was still alive `stop_grace_s` after SIGKILL: callers must keep the Popen (`_reap` does)
        so a later stop/settle retries the kill instead of leaking a card-holding process (L1, BUG-11)."""
        try:
            pgid = os.getpgid(proc.pid)
        except ProcessLookupError:
            pgid = None
        if pgid is not None:
            try:
                os.killpg(pgid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=self.stop_grace_s)
        except subprocess.TimeoutExpired:
            log.warning("%s ignored SIGTERM for %gs; killing it", self.name, self.stop_grace_s)
        if pgid is not None:
            # The group may still hold grandchildren even when the leader exited on SIGTERM.
            try:
                os.killpg(pgid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        try:
            proc.wait(timeout=self.stop_grace_s)
        except subprocess.TimeoutExpired:
            log.error("%s (pid %d) survived SIGKILL; still tracked, will be retried", self.name, proc.pid)
            return False
        return True

    def _reap(self) -> None:
        """Forget the child once it is dead. A child still alive stays in `_proc` (L1): dropping the reference
        would leave an untracked process holding the card."""
        proc = self._proc
        if proc is not None:
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                log.error("%s (pid %d) is still alive; keeping it tracked", self.name, proc.pid)
                return
            self._proc = None
        drain, self._drain = self._drain, None
        if drain is not None:
            drain.join(2)

    def _signal_group(self, proc: subprocess.Popen, sig: int) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError):
            pass

    def stop(self, reason: str = "requested") -> bool:
        """Stop the child (SIGTERM → 5 s → SIGKILL) and reap it. True when one was running.

        Never queued behind a start: the abort event and the SIGTERM go out *before* `_lock` is taken, so a
        start sleeping its backoff or polling `/health` gives the lock back within one poll.
        """
        with self._meta:
            self._stop_gen += 1
        self._abort.set()
        try:
            early = self._proc
            alive = early is not None and early.poll() is None
            if alive:
                self._signal_group(early, signal.SIGTERM)
            with self._lock:
                proc = self._proc
                if proc is not None:
                    if proc.poll() is None:
                        alive = True
                        self._kill_group(proc)
                    self._reap()
                if self.state()["state"] != "failed" and self._proc is None:
                    self._set_state("stopped", None)
                self._backoff_paid = False
        finally:
            self._abort.clear()
        log.info("%s stopped (%s)", self.name, reason)
        return alive

    def reset(self) -> None:
        """Forget the failure history (an owner-driven retry after `failed`)."""
        with self._lock:
            self._history.clear()
            if self.state()["state"] == "failed":
                self._set_state("stopped", None)
