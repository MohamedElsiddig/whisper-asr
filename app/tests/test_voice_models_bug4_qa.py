"""QA for BUG-4: the LFM3 row's state must follow the CUDA worker's real `/tts/models` `download` contract
(`worker/cuda/textdownloader.py`: `{status: idle|running|done|cancelled|failed, model_id, bytes, total, error,
started_at, finished_at}`; an idle worker reports `model_id: None`). Edge cases beyond test_voice_models.py."""
import pytest

from test_voice_models import TtsWorker, models

LFM3 = "lfm3-audio-2b-q8"


class Worker(TtsWorker):
    """`/tts/models` with a caller-chosen `download` value (any shape, as a misbehaving worker might send)."""

    def __init__(self, download, installed=False):
        super().__init__(installed=installed)
        self.download = download

    async def tts_models(self):
        out = await super().tts_models()
        out["download"] = self.download
        return out


async def state_of(tmp_path, download, installed=False):
    vms, _p = models(tmp_path, workers={"w1": Worker(download, installed=installed)})
    return await vms.row(LFM3)


async def test_status_missing_is_not_downloading(tmp_path):
    row = await state_of(tmp_path, {"model_id": LFM3, "bytes": 10})
    assert row["state"] == "absent" and row["download"]["status"] is None and row["download"]["bytes"] == 10
    row = await state_of(tmp_path, {"model_id": LFM3}, installed=True)
    assert row["state"] == "present"


async def test_real_idle_snapshot_model_id_none(tmp_path):
    # the worker's IDLE_DOWNLOAD: status idle, model_id None -> this row is absent / present by `installed`
    idle = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None,
            "started_at": None, "finished_at": None}
    assert (await state_of(tmp_path, idle))["state"] == "absent"
    assert (await state_of(tmp_path, idle, installed=True))["state"] == "present"


@pytest.mark.parametrize("status", ["running", "downloading", "failed", "done"])
async def test_another_models_download_never_colours_this_row(tmp_path, status):
    row = await state_of(tmp_path, {"status": status, "model_id": "some-future-tts", "bytes": 5, "total": 9,
                                    "error": "x"})
    assert row["state"] == "absent" and row["download"] is None and row["reason"] is None


async def test_running_bytes_without_total(tmp_path):
    row = await state_of(tmp_path, {"status": "running", "model_id": LFM3, "bytes": 1_600_000_000})
    assert row["state"] == "downloading"
    assert row["download"]["bytes"] == 1_600_000_000 and row["download"]["total"] is None


async def test_running_wins_over_installed(tmp_path):
    # a re-download over an installed copy (not reachable today: the worker answers `done` for an installed
    # model) still shows the activity rather than a stale "present"
    row = await state_of(tmp_path, {"status": "running", "model_id": LFM3}, installed=True)
    assert row["state"] == "downloading"


async def test_done_but_file_absent_is_absent_not_present(tmp_path):
    # `done` from an earlier run, the model deleted since: `installed` (the worker's own check) is the truth
    row = await state_of(tmp_path, {"status": "done", "model_id": LFM3, "bytes": 2_417_083_104,
                                    "total": 2_417_083_104})
    assert row["state"] == "absent" and row["download"]["status"] == "done"


@pytest.mark.parametrize("status", ["failed", "cancelled"])
async def test_installed_wins_over_an_old_failed_or_cancelled_run(tmp_path, status):
    row = await state_of(tmp_path, {"status": status, "model_id": LFM3, "error": "boom"}, installed=True)
    assert row["state"] == "present" and row["reason"] is None


@pytest.mark.parametrize("download", [None, "running", ["running"], 7])
async def test_download_not_a_dict_is_ignored(tmp_path, download):
    row = await state_of(tmp_path, download)
    assert row["state"] == "absent" and row["download"] is None


@pytest.mark.parametrize("status", [["running"], {"s": 1}])
async def test_unhashable_status_does_not_crash_the_row(tmp_path, status):
    # `x in frozenset(...)` raises TypeError for an unhashable x; the old `== "downloading"` never did
    row = await state_of(tmp_path, {"status": status, "model_id": LFM3})
    assert row["state"] == "absent"


async def test_post_download_202_then_row_downloading(tmp_path):
    """The flow the laptop saw: POST -> worker 202 {download: running} -> the rows say `downloading`."""

    class Live(Worker):
        async def tts_download(self, model_id):
            self.download = {"status": "running", "model_id": model_id, "bytes": 0, "total": 2_417_083_104,
                             "error": None, "started_at": "t", "finished_at": None}
            return {"download": dict(self.download)}

    w = Live({"status": "idle", "model_id": None})
    vms, _p = models(tmp_path, workers={"w1": w})
    code, row = await vms.download(LFM3)
    assert code == 202 and row["state"] == "downloading"
    w.download = dict(w.download, bytes=2_090_000_000)
    assert (await vms.row(LFM3))["state"] == "downloading"
    w.download, w.installed = dict(w.download, status="done", bytes=2_417_083_104), True
    assert (await vms.row(LFM3))["state"] == "present"
