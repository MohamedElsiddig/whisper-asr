"""Voice (text-to-speech) models: the pinned registry, the app-side downloader and the rows the console shows
(P10 stage MT, decisions #60b: every model is downloadable by the system).

paradee-8m-v1.2   runs in the app's companion container (CPU). The app downloads the two pinned files from Hugging
                  Face into the `tts-models` volume (/tts-models), checks size + sha256 while writing, writes the
                  verified marker last, then asks the companion to `/load` them.
supertonic-3      runs in the same companion (CPU): Arabic, 18 pinned files (401 MB) from Supertone/supertonic-3, the same
                  downloader and marker (Supertonic S3). The companion's `/load`, `/unload` take `model: "supertonic"`.
LFM3-Audio is retired from the app (Supertonic S5, owner Q1 = B): there is no registry row and no worker path.

`used_by` = the text-to-speech listeners whose model is the row's id. Never logs spoken text (there is none here).

Owner rule (30 Oct): no voice model is ever downloaded unless the owner asks — only `VoiceModels.download` (POST
…/download) starts one. Rows, engine state, startup, listeners, presets, Tests, samples and speech never do
(app/tests/test_tts_no_auto_download.py).
"""
import asyncio
import hashlib
import json
import logging
import os
import shutil
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import httpx

from .events import current_origin
from .tts import SAMPLE
from .tts_paradee import MODEL_ID as PARADEE_ID
from .tts_supertonic import MODEL_ID as SUPERTONIC_ID

log = logging.getLogger(__name__)

HF_BASE = "https://huggingface.co"
MARKER = ".verified"
CHECKSUM_FAILED = "Download failed — the file didn't match its checksum."
UNREACHABLE = "Download failed — Hugging Face could not be reached."
WRITE_FAILED = "Download failed — the file could not be written."
CHUNK = 1 << 16


@dataclass(frozen=True)
class VoiceFile:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class VoiceModel:
    id: str
    engine: str
    label: str
    languages: tuple[str, ...]
    runs_on: str                    # cpu | gpu
    location: str                   # app
    licence: str
    licence_url: str
    repo: str
    revision: str
    vram_mb: int
    files: tuple[VoiceFile, ...] = field(default_factory=tuple)
    size_bytes: int | None = None

    @property
    def total(self) -> int:
        return self.size_bytes if self.size_bytes is not None else sum(f.size for f in self.files)


REGISTRY: dict[str, VoiceModel] = {
    PARADEE_ID: VoiceModel(
        id=PARADEE_ID, engine="paradee", label="Paradee", languages=("en",), runs_on="cpu", location="app",
        licence="Apache-2.0", licence_url="https://www.apache.org/licenses/LICENSE-2.0",
        repo="sahilmahendrakar/Paradee-8M-v1.2", revision="ed2934d4df8a4fd891e29584c5e1104649409765", vram_mb=0,
        files=(VoiceFile("onnx/paradee_int8.onnx", 8462119,
                         "a6989796692ac173597e15d405c971989202d5c73cfad65f22e90bd7b6c97da1"),
               VoiceFile("config.json", 1827, "002535cf8dd08a434cdddb13372da8a7b4844152bdf9b5b4e7342e12ec30bcfb"))),
    SUPERTONIC_ID: VoiceModel(
        id=SUPERTONIC_ID, engine="supertonic", label="Supertonic 3", languages=("ar",), runs_on="cpu", location="app",
        licence="OpenRAIL-M", licence_url="https://huggingface.co/Supertone/supertonic-3",
        repo="Supertone/supertonic-3", revision="724fb5abbf5502583fb520898d45929e62f02c0b", vram_mb=0,
        files=(
            VoiceFile("LICENSE", 15007,
                      "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f"),
            VoiceFile("config.json", 174,
                      "4099082b107a9d4029849ac76b89eca65e03732660969c2babe5bf308c7357f2"),
            VoiceFile("onnx/duration_predictor.onnx", 3700147,
                      "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db"),
            VoiceFile("onnx/text_encoder.onnx", 36416150,
                      "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff"),
            VoiceFile("onnx/tts.json", 8253,
                      "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09"),
            VoiceFile("onnx/unicode_indexer.json", 277676,
                      "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f"),
            VoiceFile("onnx/vector_estimator.onnx", 256534781,
                      "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c"),
            VoiceFile("onnx/vocoder.onnx", 101424195,
                      "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba"),
            VoiceFile("voice_styles/F1.json", 292046,
                      "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"),
            VoiceFile("voice_styles/F2.json", 292423,
                      "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6"),
            VoiceFile("voice_styles/F3.json", 290794,
                      "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab"),
            VoiceFile("voice_styles/F4.json", 291808,
                      "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b"),
            VoiceFile("voice_styles/F5.json", 291479,
                      "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d"),
            VoiceFile("voice_styles/M1.json", 291748,
                      "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b"),
            VoiceFile("voice_styles/M2.json", 292055,
                      "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50"),
            VoiceFile("voice_styles/M3.json", 290198,
                      "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b"),
            VoiceFile("voice_styles/M4.json", 291522,
                      "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303"),
            VoiceFile("voice_styles/M5.json", 291469,
                      "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2"))),
}
ENGINE_MODEL = {m.engine: m.id for m in REGISTRY.values()}


class VoiceError(Exception):
    """A refused voice-model action: `status` + stable `code` + a fixed sentence (+ extra JSON fields)."""

    def __init__(self, status: int, code: str, message: str, **extra):
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- downloader (app-side models)
class VoiceDownloader:
    """One download at a time into `<root>/<model id>/`: `.part` files, sha256 while writing, a size ceiling, the
    verified marker last. A mismatch deletes the model's folder; cancel removes the partial files."""

    def __init__(self, root: str, *, transport: httpx.AsyncBaseTransport | None = None, base_url: str = HF_BASE,
                 on_verified=None):
        self.root, self.base_url, self.on_verified = root, base_url.rstrip("/"), on_verified
        self._transport = transport
        self.state = {"status": "idle", "model_id": None, "bytes": 0, "total": 0, "error": None,
                      "started_at": None, "finished_at": None}
        self._task: asyncio.Task | None = None
        self.change_fn = None                          # #69: (topic) -> the console's change feed

    @property
    def running(self) -> bool:
        """The transfer is under way. The companion `/load` after a verified download is not part of it: the
        state is already `done` then, so a download POST answers 200 present and DELETE is not refused."""
        return self._busy() and self.state["status"] == "downloading"

    def _busy(self) -> bool:
        return self._task is not None and not self._task.done()

    def folder(self, model: VoiceModel) -> str:
        return os.path.join(self.root, model.id)

    def marker(self, model: VoiceModel) -> dict | None:
        """The verified marker, when it matches the pinned revision and every file is there with its size."""
        try:
            with open(os.path.join(self.folder(model), MARKER), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("revision") != model.revision:
            return None
        for vf in model.files:
            try:
                if os.path.getsize(os.path.join(self.folder(model), vf.name)) != vf.size:
                    return None
            except OSError:
                return None
        return data

    def present(self, model: VoiceModel) -> bool:
        return self.marker(model) is not None

    def sweep(self) -> int:
        """Startup: delete leftover `*.part` files (a download that died with the app). Returns how many."""
        n = 0
        if not os.path.isdir(self.root):
            return 0
        for dirpath, _dirs, files in os.walk(self.root):
            for name in files:
                if name.endswith(".part"):
                    try:
                        os.remove(os.path.join(dirpath, name))
                        n += 1
                    except OSError as e:
                        log.warning("tts: could not remove a partial download (%s)", type(e).__name__)
        if n:
            log.info("tts: removed %d partial download file(s)", n)
        return n

    def delete(self, model: VoiceModel) -> bool:
        d = self.folder(model)
        if not os.path.isdir(d):
            return False
        shutil.rmtree(d)
        return True

    def start(self, model: VoiceModel) -> dict:
        if self.running:
            same = self.state["model_id"] == model.id
            raise VoiceError(409, "downloading" if same else "busy",
                             "This model is already downloading." if same else "Another voice model is downloading.")
        if self._busy():                               # the previous task is still in its post-verify /load
            raise VoiceError(409, "busy", "The last voice model is still loading; try again in a moment.")
        self.state = {"status": "downloading", "model_id": model.id, "bytes": 0, "total": model.total,
                      "error": None, "started_at": _now(), "finished_at": None}
        self._task = asyncio.create_task(self._run(model), name=f"tts-download-{model.id}")
        self._changed()
        return dict(self.state)

    async def cancel(self) -> dict:
        if not self.running:
            raise VoiceError(409, "not_downloading", "Nothing is downloading.")
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        return dict(self.state)

    async def aclose(self) -> None:
        if self.running:
            await self.cancel()
        elif self._busy():                             # still in the post-verify /load
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def _finish(self, status: str, error: str | None = None) -> None:
        self.state.update(status=status, error=error, finished_at=_now())
        self._changed()

    def _changed(self) -> None:
        if self.change_fn is not None:
            self.change_fn("voices")

    async def _run(self, model: VoiceModel) -> None:
        current_origin.set(None)                       # #69: this task started inside a request; its changes are nobody's
        folder = self.folder(model)
        parts: list[str] = []
        try:
            os.makedirs(folder, exist_ok=True)
            marker = os.path.join(folder, MARKER)
            if os.path.exists(marker):
                os.remove(marker)                      # a re-download is unverified until it finishes
            async with httpx.AsyncClient(transport=self._transport, follow_redirects=True,
                                         timeout=httpx.Timeout(60.0, connect=10.0)) as client:
                for vf in model.files:
                    part = os.path.join(folder, vf.name + ".part")
                    parts.append(part)
                    if not await self._fetch(client, model, vf, part):
                        self._cleanup(folder, parts, all_files=True)
                        self._finish("failed", CHECKSUM_FAILED)
                        log.warning("tts: %s download failed its checksum (%s)", model.id, vf.name)
                        return
            for vf in model.files:
                os.replace(os.path.join(folder, vf.name + ".part"), os.path.join(folder, vf.name))
            tmp = marker + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"model_id": model.id, "revision": model.revision, "verified_at": _now(),
                           "files": [{"name": vf.name, "size": vf.size, "sha256": vf.sha256} for vf in model.files]},
                          f)
            os.replace(tmp, marker)
            self._finish("done")
            log.info("tts: %s downloaded and verified (%d bytes)", model.id, self.state["bytes"])
        except asyncio.CancelledError:
            self._cleanup(folder, parts)
            self._finish("cancelled")
            raise
        except httpx.HTTPStatusError as e:
            self._cleanup(folder, parts)
            self._finish("failed", f"Download failed — Hugging Face answered {e.response.status_code}.")
            log.warning("tts: %s download refused (%d)", model.id, e.response.status_code)
            return
        except httpx.HTTPError as e:
            self._cleanup(folder, parts)
            self._finish("failed", UNREACHABLE)
            log.warning("tts: %s download failed (%s)", model.id, type(e).__name__)
            return
        except OSError as e:
            self._cleanup(folder, parts)
            self._finish("failed", WRITE_FAILED)
            log.warning("tts: %s download could not write (%s)", model.id, type(e).__name__)
            return
        except Exception as e:                         # noqa: BLE001 - never stuck in `downloading`; type only
            self._cleanup(folder, parts)
            self._finish("failed", "Download failed.")
            log.error("tts: %s download failed unexpectedly (%s)", model.id, type(e).__name__)
            return
        if self.on_verified is not None:
            try:
                await self.on_verified(model)
            except Exception as e:                     # noqa: BLE001 - the files are good; the engine reports itself
                log.warning("tts: %s verified but not loaded (%s)", model.id, type(e).__name__)

    async def _fetch(self, client: httpx.AsyncClient, model: VoiceModel, vf: VoiceFile, part: str) -> bool:
        """Stream one file to `part`; False when it is larger than pinned or its size/sha256 differ."""
        os.makedirs(os.path.dirname(part), exist_ok=True)
        url = f"{self.base_url}/{model.repo}/resolve/{model.revision}/{vf.name}"
        h, n = hashlib.sha256(), 0
        async with client.stream("GET", url) as r:
            r.raise_for_status()
            with open(part, "wb") as f:
                async for block in r.aiter_bytes(CHUNK):
                    n += len(block)
                    if n > vf.size:                   # the size ceiling: never write past the pinned size
                        return False
                    h.update(block)
                    f.write(block)
                    self.state["bytes"] += len(block)
        return n == vf.size and h.hexdigest() == vf.sha256

    @staticmethod
    def _cleanup(folder: str, parts: list[str], all_files: bool = False) -> None:
        if all_files:
            shutil.rmtree(folder, ignore_errors=True)
            return
        for p in parts:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
            except OSError as e:
                log.warning("tts: could not remove a partial file (%s)", type(e).__name__)


# ---------------------------------------------------------------- the console's rows
class VoiceModels:
    """Rows + actions for GET/POST/DELETE /api/tts/models. `manager` (WyomingManager) is set by Services."""

    def __init__(self, root: str, *, paradee, listeners, supertonic, transport=None,
                 hf_base: str = HF_BASE):
        self.root = root
        self.paradee, self.listeners = paradee, listeners
        self.supertonic = supertonic                  # the same companion as Paradee; Services owns and closes it
        self.manager = None
        self.downloader = VoiceDownloader(root, transport=transport, base_url=hf_base,
                                          on_verified=self._verified)
        self.change_fn = None                         # #69: (topic) -> the change feed; Services also sets the downloader's
        paradee.load_spec = self.paradee_load_spec
        self.supertonic.load_spec = self.supertonic_load_spec

    # --- app-side (companion) helpers ---
    def load_spec(self, model: VoiceModel) -> dict | None:
        """What the companion's `/load` is sent: the model's folder + every pinned file (None until verified)."""
        if not self.downloader.present(model):
            return None
        return {"dir": self.downloader.folder(model),
                "files": [{"name": vf.name, "sha256": vf.sha256} for vf in model.files]}

    def paradee_load_spec(self) -> dict | None:
        return self.load_spec(REGISTRY[PARADEE_ID])

    def supertonic_load_spec(self) -> dict | None:
        return self.load_spec(REGISTRY[SUPERTONIC_ID])

    def _companion_engine(self, model: VoiceModel):
        return self.supertonic if model.engine == "supertonic" else self.paradee

    async def _verified(self, model: VoiceModel) -> None:
        try:
            await self._companion_engine(model).load()
        finally:
            if self.change_fn is not None:          # the row's `loaded` / engine state moved
                self.change_fn("voices")

    async def start(self) -> None:
        await asyncio.to_thread(self.downloader.sweep)

    async def aclose(self) -> None:
        await self.downloader.aclose()

    # --- lookups ---
    @staticmethod
    def model(model_id: str) -> VoiceModel:
        m = REGISTRY.get(model_id)
        if m is None:
            raise VoiceError(404, "not_found", "No such voice model.")
        return m

    def used_by(self, model_id: str) -> list[dict]:
        m = REGISTRY.get(model_id)
        out = []
        for r in self.listeners.rows():
            if r["type"] == "tts" and (r.get("model") == model_id or (m and not r.get("model")
                                                                       and r["engine"] == m.engine)):
                out.append({"id": r["id"], "name": r["name"], "enabled": r["enabled"]})
        return out

    # --- rows ---
    async def rows(self) -> list[dict]:
        return [await self.row(mid) for mid in REGISTRY]

    def _base(self, m: VoiceModel) -> dict:
        voices = self._voices(m)
        return {"id": m.id, "engine": m.engine, "label": m.label, "languages": list(m.languages),
                "runs_on": m.runs_on, "host": "app", "size_bytes": m.total or None,
                "vram_mb": m.vram_mb, "licence": m.licence, "licence_url": m.licence_url, "repo": m.repo,
                "revision": m.revision, "voices": voices, "state": "absent", "reason": None,
                "download": None, "used_by": self.used_by(m.id), "engine_state": {"ready": False, "reason": None}}

    def _voices(self, m: VoiceModel) -> list[dict]:
        engine = self._companion_engine(m)
        return [{"name": v.name, "label": v.description, "description": v.description,
                 "languages": list(v.languages), "default": v.default} for v in engine.voices()]

    async def row(self, model_id: str) -> dict:
        m = self.model(model_id)
        out = self._base(m)
        dl = self.downloader.state if self.downloader.state["model_id"] == m.id else None
        out["download"] = dict(dl) if dl else None
        if dl and dl["status"] == "downloading":
            out["state"] = "downloading"
        elif self.downloader.present(m):
            out["state"] = "present"
        elif dl and dl["status"] == "failed":
            out["state"], out["reason"] = "failed", dl["error"]
        ready, reason = await self._companion_engine(m).state()
        out["engine_state"] = {"ready": ready, "reason": reason}
        return out

    # --- actions ---
    async def download(self, model_id: str) -> tuple[int, dict]:
        m = self.model(model_id)
        if self.downloader.present(m) and not self.downloader.running:
            return 200, await self.row(m.id)
        self.downloader.start(m)
        return 202, await self.row(m.id)

    async def cancel(self, model_id: str) -> dict:
        m = self.model(model_id)
        if self.downloader.state["model_id"] != m.id:
            raise VoiceError(409, "not_downloading", "Nothing is downloading.")
        await self.downloader.cancel()
        return await self.row(m.id)

    async def delete(self, model_id: str, force: bool = False) -> dict:
        m = self.model(model_id)
        using = [u for u in self.used_by(m.id) if u["enabled"]]
        if using and not force:
            names = " and ".join(u["name"] for u in using)
            raise VoiceError(409, "model_in_use", f"This will stop {names}.",
                             listeners=[{"id": u["id"], "name": u["name"]} for u in using])
        if self.downloader.running and self.downloader.state["model_id"] == m.id:
            raise VoiceError(409, "downloading", "Cancel the download first.")
        stopped = []
        for u in using:
            self.listeners.set_enabled(u["id"], False)
            if self.manager is not None:
                await self.manager.apply(u["id"])
            stopped.append({"id": u["id"], "name": u["name"]})
            log.info("tts: listener %s stopped and disabled to remove %s", u["id"], m.id)
        await self._companion_engine(m).unload()      # the companion's /unload {model}
        try:
            removed = await asyncio.to_thread(self.downloader.delete, m)
        except OSError as e:                       # a file that can't be removed: nothing stays stopped
            log.warning("tts: could not remove %s (%s)", m.id, type(e).__name__)
            await self._restart(stopped, m.id)
            raise VoiceError(500, "write_failed", "The voice model could not be removed.") from None
        if self.downloader.state["model_id"] == m.id and not self.downloader.running:
            self.downloader.state.update(status="idle", error=None)
        if self.change_fn is not None:
            self.change_fn("voices")
        return {"removed": removed, "stopped": stopped}

    async def _restart(self, stopped: list[dict], model_id: str) -> None:
        """The removal failed after force stopped these listeners: put them back as they were
        (all were enabled — only enabled listeners are stopped)."""
        for u in stopped:
            try:
                self.listeners.set_enabled(u["id"], True)
                if self.manager is not None:
                    await self.manager.apply(u["id"])
            except Exception as e:                     # noqa: BLE001 - the refusal is the answer; logged by type
                log.warning("tts: listener %s could not be re-enabled (%s)", u["id"], type(e).__name__)
                continue
            log.info("tts: listener %s re-enabled (%s was not removed)", u["id"], model_id)

    # --- /api/wyoming engines.tts ---
    async def engines_state(self) -> dict:
        h = await self.paradee.health()
        paradee = {"available": True, "model_present": self.downloader.present(REGISTRY[PARADEE_ID]),
                   "companion_up": h is not None, "loaded": bool(h and h.get("loaded"))}
        return {"paradee": paradee, "supertonic": await self._supertonic_state()}

    async def _supertonic_state(self) -> dict:
        """`supported` is False for an old companion image (no `supertonic` block): the console says to update it."""
        h = await self.supertonic.health()
        b = self.supertonic.block(h)
        return {"available": True, "model_present": self.downloader.present(REGISTRY[SUPERTONIC_ID]),
                "companion_up": h is not None, "supported": b is not None, "loaded": bool(b and b.get("loaded"))}


# ---------------------------------------------------------------- sample cache
class SampleCache:
    """In-memory LRU of sample WAVs per (model, revision, voice): the sentence is fixed, so the audio is too."""

    def __init__(self, size: int = 16):
        self.size = size
        self._items: OrderedDict[tuple, tuple[bytes, float, int]] = OrderedDict()

    def get(self, key: tuple):
        hit = self._items.get(key)
        if hit is not None:
            self._items.move_to_end(key)
        return hit

    def put(self, key: tuple, value: tuple[bytes, float, int]) -> None:
        self._items[key] = value
        self._items.move_to_end(key)
        while len(self._items) > self.size:
            self._items.popitem(last=False)

    def clear(self, model_id: str | None = None) -> None:
        for k in [k for k in self._items if model_id is None or k[0] == model_id]:
            del self._items[k]


def sample_text(model: VoiceModel, voice=None) -> str:
    """The fixed sample sentence in the voice's language else in the model's first language."""
    lang = voice.languages[0] if voice is not None and voice.languages else model.languages[0]
    return SAMPLE.get(lang, SAMPLE["en"])


__all__ = ["REGISTRY", "ENGINE_MODEL", "VoiceModel", "VoiceFile", "VoiceDownloader", "VoiceModels", "VoiceError",
           "SampleCache", "sample_text", "MARKER", "CHECKSUM_FAILED", "SUPERTONIC_ID", "HF_BASE"]
