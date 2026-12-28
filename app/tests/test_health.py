"""The health monitor's fast-poll switch (W6): a download keeps /health at 1 Hz only while the worker answers.

`mark_offline()` deliberately keeps the last snapshot (the card still shows what it last saw), so the download
state has to be read together with `online` — otherwise a worker that vanished mid-download left the loop
refreshing and publishing every second for as long as it stayed away.
"""
import pytest

from whisper_app.db import Database
from whisper_app.events import Broker
from whisper_app.health import HealthMonitor


@pytest.fixture
def monitor(tmp_path):
    db = Database(str(tmp_path / "app.db"))
    m = HealthMonitor(worker_fn=lambda: None, db=db, broker=Broker(),
                      settings_fn=lambda: {"model_idle_unload_min": 5},
                      counts_fn=lambda: {"waiting": 0, "running": 0}, max_upload_mb=100)
    yield m
    db.close()


def online(m, **snapshot):
    m.online, m.auth_error, m.error = True, False, None
    m.last = snapshot


def test_a_running_whisper_download_polls_fast(monitor):
    online(monitor, download={"status": "running", "model_id": "mlx-community/whisper-large-v3-turbo"})
    assert monitor.downloading is True
    online(monitor, download={"status": "done", "model_id": "mlx-community/whisper-large-v3-turbo"})
    assert monitor.downloading is False


def test_a_running_builtin_text_download_polls_fast(monitor):
    online(monitor, text_model={"download": {"status": "running", "model_id": "text-qwen2.5-3b-q4"}})
    assert monitor.downloading is True
    online(monitor, text_model={"download": {"status": "idle", "model_id": None}})
    assert monitor.downloading is False


@pytest.mark.parametrize("snapshot", [
    {"download": {"status": "running", "model_id": "mlx-community/whisper-large-v3-turbo"}},
    {"text_model": {"download": {"status": "running", "model_id": "text-qwen2.5-3b-q4"}}},
])
def test_an_offline_worker_never_polls_fast(monitor, snapshot):
    """W6: the worker went away mid-download — the last snapshot still says `running`, the loop must not."""
    online(monitor, **snapshot)
    assert monitor.downloading is True
    monitor.mark_offline("unreachable at http://worker:9001")
    # the stale snapshot is kept on purpose: it is what the guard has to ignore
    assert monitor.last == snapshot
    assert monitor.downloading is False


REMOVE_KEYS = ("disk_mb", "can_remove", "remove_blocked_reason", "remove_reason")


def test_remove_state_rides_through_health_models(monitor):
    """#48: the worker owns the remove state; `models()` forwards it verbatim and adds nothing of its own."""
    online(monitor, models=[
        {"id": "large-v3-turbo", "present": True, "loaded": True, "size_bytes": 1_614_000_000,
         "disk_mb": 1546, "can_remove": False, "remove_blocked_reason": "in_use",
         "remove_reason": "In use — it unloads after 5 minutes idle."}])
    rows = {m["key"]: m for m in monitor.models()}
    assert rows["turbo"]["disk_mb"] == 1546 and rows["turbo"]["can_remove"] is False
    assert rows["turbo"]["remove_blocked_reason"] == "in_use"
    assert rows["turbo"]["remove_reason"] == "In use — it unloads after 5 minutes idle."
    # a worker from before #48 sends none of them: no key appears (the console keeps its plain row)
    online(monitor, models=[{"id": "large-v3-turbo", "present": True, "loaded": False, "size_bytes": 1}])
    rows = {m["key"]: m for m in monitor.models()}
    assert all(k not in rows["turbo"] for k in REMOVE_KEYS)
