"""Stage MT: voice models — the pinned registry, the app-side downloader (fake Hugging Face over MockTransport, no
network) and the rows / actions of VoiceModels. LFM3 is retired from the app (Supertonic S5)."""
import asyncio
import hashlib
import json
import os

import httpx
import pytest

from tts_fakes import FakeTts
from whisper_app import voice_models as vm
from whisper_app.tts_supertonic import VOICES as SUPERTONIC_VOICES
from whisper_app.voice_models import (CHECKSUM_FAILED, MARKER, REGISTRY, VoiceDownloader, VoiceError, VoiceFile,
                                      VoiceModel, VoiceModels)

A, B = b"onnx-weights" * 100, b'{"vocab": {}}'


def fake_model(**kw) -> VoiceModel:
    files = kw.pop("files", (VoiceFile("onnx/paradee_int8.onnx", len(A), hashlib.sha256(A).hexdigest()),
                             VoiceFile("config.json", len(B), hashlib.sha256(B).hexdigest())))
    base = dict(id="paradee-8m-v1.2", engine="paradee", label="Paradee", languages=("en",), runs_on="cpu",
                location="app", licence="Apache-2.0", licence_url="https://www.apache.org/licenses/LICENSE-2.0",
                repo="sahilmahendrakar/Paradee-8M-v1.2", revision="r" * 40, vram_mb=0, files=files)
    return VoiceModel(**{**base, **kw})


class Hub:
    """A fake Hugging Face: serves `files` by path; `gate` holds a response until set."""

    def __init__(self, files=None, status=200, gate: asyncio.Event | None = None):
        self.files = files if files is not None else {"onnx/paradee_int8.onnx": A, "config.json": B}
        self.status, self.gate, self.urls = status, gate, []

    async def handler(self, request: httpx.Request) -> httpx.Response:
        self.urls.append(str(request.url))
        if self.gate is not None:
            await self.gate.wait()
        name = str(request.url).split("/resolve/", 1)[1].split("/", 1)[1]
        if self.status != 200 or name not in self.files:
            return httpx.Response(self.status if self.status != 200 else 404)
        return httpx.Response(200, content=self.files[name])

    def transport(self):
        return httpx.MockTransport(self.handler)


async def wait_done(dl: VoiceDownloader, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while dl.running:
        assert asyncio.get_running_loop().time() < deadline
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------- registry
def test_registry_pins():
    p = REGISTRY["paradee-8m-v1.2"]
    assert (p.engine, p.runs_on, p.location, p.licence, p.repo) == ("paradee", "cpu", "app", "Apache-2.0",
                                                                     "sahilmahendrakar/Paradee-8M-v1.2")
    assert p.revision == "ed2934d4df8a4fd891e29584c5e1104649409765"
    assert [(f.name, f.size, f.sha256) for f in p.files] == [
        ("onnx/paradee_int8.onnx", 8462119, "a6989796692ac173597e15d405c971989202d5c73cfad65f22e90bd7b6c97da1"),
        ("config.json", 1827, "002535cf8dd08a434cdddb13372da8a7b4844152bdf9b5b4e7342e12ec30bcfb")]
    assert p.total == 8462119 + 1827
    assert set(REGISTRY) == {"paradee-8m-v1.2", "supertonic-3"}            # S5: no LFM3 row
    assert vm.ENGINE_MODEL == {"paradee": "paradee-8m-v1.2", "supertonic": "supertonic-3"}
    assert {m.location for m in REGISTRY.values()} == {"app"}


# ---------------------------------------------------------------- downloader
async def test_download_verifies_then_writes_the_marker_last(tmp_path):
    hub = Hub()
    seen = []

    async def verified(model):
        seen.append(sorted(os.listdir(tmp_path / model.id)))
    dl = VoiceDownloader(str(tmp_path), transport=hub.transport(), on_verified=verified)
    m = fake_model()
    dl.start(m)
    await wait_done(dl)
    assert dl.state["status"] == "done" and dl.state["bytes"] == dl.state["total"] == len(A) + len(B)
    assert hub.urls == [f"https://huggingface.co/sahilmahendrakar/Paradee-8M-v1.2/resolve/{'r' * 40}/{n}"
                        for n in ("onnx/paradee_int8.onnx", "config.json")]
    assert (tmp_path / m.id / "onnx" / "paradee_int8.onnx").read_bytes() == A
    marker = json.loads((tmp_path / m.id / MARKER).read_text())
    assert marker["revision"] == m.revision and [f["name"] for f in marker["files"]] == [f.name for f in m.files]
    assert seen == [[MARKER, "config.json", "onnx"]] and dl.present(m)
    assert not any(n.endswith(".part") for _d, _s, fs in os.walk(tmp_path) for n in fs)


async def test_checksum_mismatch_deletes_and_fails(tmp_path):
    hub = Hub(files={"onnx/paradee_int8.onnx": A, "config.json": b'{"vocab": 1}'})    # same size, other bytes
    dl = VoiceDownloader(str(tmp_path), transport=hub.transport())
    m = fake_model()
    dl.start(m)
    await wait_done(dl)
    assert dl.state["status"] == "failed" and dl.state["error"] == CHECKSUM_FAILED
    assert not (tmp_path / m.id).exists() and not dl.present(m)


async def test_size_ceiling(tmp_path):
    hub = Hub(files={"onnx/paradee_int8.onnx": A + b"extra", "config.json": B})
    dl = VoiceDownloader(str(tmp_path), transport=hub.transport())
    dl.start(fake_model())
    await wait_done(dl)
    assert dl.state["status"] == "failed" and dl.state["error"] == CHECKSUM_FAILED
    assert dl.state["bytes"] <= len(A)


async def test_http_error_fails_and_cleans(tmp_path):
    dl = VoiceDownloader(str(tmp_path), transport=Hub(status=403).transport())
    dl.start(fake_model())
    await wait_done(dl)
    assert dl.state["status"] == "failed" and "403" in dl.state["error"]
    assert not any(n.endswith(".part") for _d, _s, fs in os.walk(tmp_path) for n in fs)


async def test_one_at_a_time_and_cancel(tmp_path):
    gate = asyncio.Event()
    dl = VoiceDownloader(str(tmp_path), transport=Hub(gate=gate).transport())
    m = fake_model()
    dl.start(m)
    await asyncio.sleep(0.05)
    with pytest.raises(VoiceError) as e:
        dl.start(m)
    assert (e.value.status, e.value.code) == (409, "downloading")
    with pytest.raises(VoiceError) as e:
        dl.start(fake_model(id="other"))
    assert e.value.code == "busy"
    state = await dl.cancel()
    assert state["status"] == "cancelled" and not dl.running and not dl.present(m)
    with pytest.raises(VoiceError):
        await dl.cancel()


def test_sweep_removes_partials(tmp_path):
    d = tmp_path / "paradee-8m-v1.2" / "onnx"
    d.mkdir(parents=True)
    (d / "paradee_int8.onnx.part").write_bytes(b"x")
    (d / "keep.onnx").write_bytes(b"y")
    dl = VoiceDownloader(str(tmp_path))
    assert dl.sweep() == 1 and (d / "keep.onnx").exists()
    assert VoiceDownloader(str(tmp_path / "missing")).sweep() == 0


async def test_marker_of_another_revision_is_not_present(tmp_path):
    dl = VoiceDownloader(str(tmp_path), transport=Hub().transport())
    m = fake_model()
    dl.start(m)
    await wait_done(dl)
    assert dl.present(m) and not dl.present(fake_model(revision="s" * 40))
    (tmp_path / m.id / "config.json").write_bytes(b"short")
    assert not dl.present(m)


# ---------------------------------------------------------------- VoiceModels
class Listeners:
    def __init__(self, rows=()):
        self._rows = [dict(r) for r in rows]
        self.disabled = []

    def rows(self):
        return [dict(r) for r in self._rows]

    def set_enabled(self, lid, enabled):
        for r in self._rows:
            if r["id"] == lid:
                r["enabled"] = enabled
        self.disabled.append(lid)


class Manager:
    def __init__(self):
        self.applied = []

    async def apply(self, lid):
        self.applied.append(lid)


class FakeParadee(FakeTts):
    def __init__(self):
        super().__init__("paradee")
        self.loads = self.unloads = 0
        self.load_spec = None

    async def health(self):
        return {"loaded": self.loads > self.unloads}

    async def load(self):
        self.loads += 1
        return {"loaded": True}

    async def unload(self):
        self.unloads += 1

    async def state(self):
        return (True, None) if self.load_spec() else (False, "model_missing")


class FakeSupertonic(FakeParadee):
    engine, model_id = "supertonic", "supertonic-3"

    def __init__(self):
        super().__init__()
        self.engine, self.model_id = "supertonic", "supertonic-3"
        self._voices = list(SUPERTONIC_VOICES)

    def block(self, health):
        return {"loaded": False}


def models(tmp_path, *, listeners=(), hub=None):
    p = FakeParadee()
    vms = VoiceModels(str(tmp_path), paradee=p, supertonic=FakeSupertonic(), listeners=Listeners(listeners),
                      transport=(hub or Hub()).transport())
    vms.manager = Manager()
    return vms, p


SPEAK_EN = {"id": "l1", "name": "Speak EN", "type": "tts", "engine": "paradee", "model": "paradee-8m-v1.2",
            "enabled": True, "worker_id": None}


async def test_paradee_row_download_and_load(tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, "paradee-8m-v1.2", fake_model())
    vms, p = models(tmp_path, listeners=[SPEAK_EN])
    row = await vms.row("paradee-8m-v1.2")
    assert row["state"] == "absent" and row["runs_on"] == "cpu" and row["host"] == "app"
    assert row["used_by"] == [{"id": "l1", "name": "Speak EN", "enabled": True}]
    assert [v["name"] for v in row["voices"]] == ["af_heart", "am_puck", "bm_fable", "bf_isabella"]
    assert row["voices"][0]["default"] is True and row["engine_state"] == {"ready": False,
                                                                           "reason": "model_missing"}
    status, row = await vms.download("paradee-8m-v1.2")
    assert status == 202 and row["state"] == "downloading"
    await wait_done(vms.downloader)
    row = await vms.row("paradee-8m-v1.2")
    assert row["state"] == "present" and row["download"]["status"] == "done" and p.loads == 1
    assert vms.paradee_load_spec()["dir"].endswith("paradee-8m-v1.2")
    assert (await vms.download("paradee-8m-v1.2"))[0] == 200            # already there


async def test_paradee_failed_row(tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, "paradee-8m-v1.2", fake_model())
    vms, _p = models(tmp_path, hub=Hub(files={"onnx/paradee_int8.onnx": A, "config.json": b"x" * len(B)}))
    await vms.download("paradee-8m-v1.2")
    await wait_done(vms.downloader)
    row = await vms.row("paradee-8m-v1.2")
    assert row["state"] == "failed" and row["reason"] == CHECKSUM_FAILED


async def test_delete_in_use_asks_first_then_force_stops_and_disables(tmp_path, monkeypatch):
    monkeypatch.setitem(REGISTRY, "paradee-8m-v1.2", fake_model())
    vms, p = models(tmp_path, listeners=[SPEAK_EN, {**SPEAK_EN, "id": "l9", "name": "Speak Kitchen",
                                                     "enabled": False}])
    await vms.download("paradee-8m-v1.2")
    await wait_done(vms.downloader)
    with pytest.raises(VoiceError) as e:
        await vms.delete("paradee-8m-v1.2")
    assert (e.value.status, e.value.code, e.value.message) == (409, "model_in_use", "This will stop Speak EN.")
    assert e.value.extra["listeners"] == [{"id": "l1", "name": "Speak EN"}]
    out = await vms.delete("paradee-8m-v1.2", force=True)
    assert out == {"removed": True, "stopped": [{"id": "l1", "name": "Speak EN"}]}
    assert vms.listeners.disabled == ["l1"] and vms.manager.applied == ["l1"] and p.unloads == 1
    assert not (tmp_path / "paradee-8m-v1.2").exists()
    assert (await vms.row("paradee-8m-v1.2"))["state"] == "absent"


async def test_unknown_model_is_404(tmp_path):
    vms, _p = models(tmp_path)
    with pytest.raises(VoiceError) as e:
        await vms.row("piper-ar")
    assert e.value.status == 404


async def test_engines_state(tmp_path):
    vms, _p = models(tmp_path)
    st = await vms.engines_state()
    assert st["paradee"] == {"available": True, "model_present": False, "companion_up": True, "loaded": False}
    assert set(st) == {"paradee", "supertonic"}                         # S5: no lfm3 block
