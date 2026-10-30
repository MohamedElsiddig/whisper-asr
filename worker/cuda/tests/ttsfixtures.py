"""Shared helpers for the stage-MT TTS tests (not a test module: the name does not start with `test`)."""
import logging
import os
import socket
import stat
import sys
from pathlib import Path

import ttsmodels

FAKE_SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_llama_server.py")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_launcher(folder) -> str:
    """An executable `llama-server` stand-in: a shell script that execs the fake (same pid, same group)."""
    path = Path(folder) / "llama-server"
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_SERVER}" "$@"\n', encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


def install(model_id=ttsmodels.DEFAULT_ID) -> None:
    """Sparse files at the pinned sizes, so `ttsmodels.installed()` is genuinely satisfied."""
    for name, size, _sha in ttsmodels.get(model_id).files:
        dest = ttsmodels.folder(model_id) / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.touch()
        os.truncate(dest, size)


def pid_alive(pid: int) -> bool:
    """True for a live process; a zombie (nobody reaps orphans when the test runner is PID 1) counts as dead."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            state = fh.read().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state not in ("Z", "X")


class Capture(logging.Handler):
    """Every record from every logger, formatted with its args (what a log file would contain)."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:  # noqa: BLE001
            self.lines.append(str(record.msg))
        if record.exc_info:
            self.lines.append(logging.Formatter().formatException(record.exc_info))

    def __enter__(self):
        root = logging.getLogger()
        self._level = root.level
        root.setLevel(logging.DEBUG)
        root.addHandler(self)
        return self

    def __exit__(self, *exc):
        root = logging.getLogger()
        root.removeHandler(self)
        root.setLevel(self._level)
        return False

    def text(self) -> str:
        return "\n".join(self.lines)
